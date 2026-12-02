#!/usr/bin/env python3
"""Find and save cover art for album folders that lack it.

Walks the music library, works out album / artist from audio tags (falling
back to folder names, since tags are not always complete), and tries
(1) Cover Art Archive via MusicBrainz, (2) Deezer, (3) iTunes.  Matching is
strict: a wrong cover is worse than none, so every rejected candidate is
recorded in the report.

Audio files are only ever read, never written.

    python3 tools/library/fetch_album_art.py --limit 15      # dry run
    python3 tools/library/fetch_album_art.py --apply         # download

Outputs, per run:
    ~/Music-backup/reports/album-art-<date>.json   full accounting
    ~/Music-backup/reports/album-art-<date>.html   contact sheet to eyeball
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import signal
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

import requests
from mutagen import File as MutagenFile

MUSIC_DIR = Path("/home/rob/Documents/Music")
REPORTS_DIR = Path.home() / "Music-backup" / "reports"

AUDIO_EXTS = {
    ".mp3", ".m4a", ".mp4", ".flac", ".wma", ".aac", ".ogg",
    ".opus", ".wav", ".aiff", ".aif", ".ape", ".wv",
}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
ART_STEMS = {"cover", "folder", "front", "album", "artwork", "albumart", "album art"}

USER_AGENT = "Musika/0.1 ( https://github.com/ )"
TIMEOUT = 10
MIN_BYTES = 5 * 1024
MAX_DOWNLOAD = 25 * 1024 * 1024

# Words inside brackets that mark a re-release or a regional pressing rather
# than a different album.
JUNK_BRACKET_PHRASES = (
    "deluxe", "edition", "remaster", "explicit", "bonus", "anniversary",
    "expanded", "special", "limited", "digital", "clean", "reissue",
    "collector", "exclusive", "disc", "cd", "vinyl", "lp", "ep", "single",
    "hi-res", "hires", "mqa", "320", "vbr", "leak", "scene", "retail",
    "bonus track", "album version", "album",
)
JUNK_BRACKET_REGIONS = {
    "uk", "us", "usa", "eu", "europe", "jp", "japan", "import",
    "canada", "australia", "nz", "asia", "international",
}
# Trailing suffixes providers like to append to album names.
JUNK_TITLE_SUFFIXES = (
    "deluxe edition", "deluxe", "special edition", "expanded edition",
    "remastered", "remaster", "anniversary edition", "bonus track version",
    "single", "ep", "lp", "- single", "- ep", "uk version", "us version",
    "international version", "explicit version",
)
COMPILATION_ARTISTS = {"various artists", "various", "va", "v a", "unknown artist"}
COMPILATION_DIRS = {"compilations", "various artists", "soundtracks", "soundtrack"}

DISC_ONLY = re.compile(r"^(?:cd|disc|disk|volume|vol)\s*[-_.]?\s*\d+$", re.I)
LEADING_YEAR = re.compile(r"^[\s\-–_.\[\(]*(?:19|20)\d{2}[\s\-–_.\]\)]*")


# --------------------------------------------------------------------------
# text normalisation / matching
# --------------------------------------------------------------------------

_QUOTES = str.maketrans({
    "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"',
    "\u00b4": "'", "\u2032": "'",
})


def strip_diacritics(text: str) -> str:
    text = text.translate(_QUOTES)
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _bracket_is_junk(content: str) -> bool:
    cleaned = _squash(content)
    if not cleaned:
        return True
    if re.fullmatch(r"(?:19|20)\d{2}", cleaned):
        return True
    if any(word in cleaned for word in
           (_squash(p) for p in JUNK_BRACKET_PHRASES)):
        return True
    return any(token in JUNK_BRACKET_REGIONS for token in cleaned.split())


def _drop_junk_brackets(text: str) -> str:
    def repl(match: re.Match) -> str:
        return " " if _bracket_is_junk(match.group(1)) else match.group(0)

    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"[\(\[]([^\)\]]*)[\)\]]", repl, text)
    return text


def _squash(text: str) -> str:
    text = strip_diacritics(text).casefold()
    text = text.replace("&", " and ")
    text = re.sub(r"[^0-9a-z]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def norm_title(title: str) -> str:
    if not title:
        return ""
    text = LEADING_YEAR.sub(" ", title)
    text = _drop_junk_brackets(text)
    # "Album - Remastered 2011", "Album - UK Version", "Album - Single"
    text = re.sub(
        r"\s+[-–]\s+(?:remaster(?:ed)?|deluxe|bonus|expanded|"
        r"uk|us|eu|japan(?:ese)?|international)\b.*$",
        " ", text, flags=re.I)
    text = _squash(text)
    changed = True
    while changed:
        changed = False
        for suffix in JUNK_TITLE_SUFFIXES:
            suffix = _squash(suffix)
            if suffix and text.endswith(" " + suffix):
                text = text[: -(len(suffix) + 1)].strip()
                changed = True
    return text


def norm_artist(artist: str) -> str:
    if not artist:
        return ""
    text = _drop_junk_brackets(artist)
    text = re.sub(r"\s+(feat\.?|ft\.?|featuring)\s+.*$", " ", text, flags=re.I)
    text = _squash(text)
    if text.startswith("the "):
        text = text[4:]
    return text


def _artist_parts(norm: str) -> set[str]:
    parts = re.split(r"\s+(?:and|with|x)\s+|\s*,\s*", norm)
    return {p for p in parts if p}


def artist_matches(a: str, b: str) -> bool:
    na, nb = norm_artist(a), norm_artist(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    # "Jay-Z & Kanye West" vs "Jay-Z": accept if one side is entirely one act.
    pa, pb = _artist_parts(na), _artist_parts(nb)
    if na in pb or nb in pa:
        return True
    ta, tb = set(na.split()), set(nb.split())
    small, large = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if len(small) >= 2 and small <= large and len(small) / len(large) >= 0.5:
        return True
    return False


def title_matches(a: str, b: str) -> bool:
    na, nb = norm_title(a), norm_title(b)
    if not na or not nb:
        return False
    return na == nb


def clean_folder_name(name: str) -> str:
    """Turn a folder name into something close to an album title."""
    name = name.replace("_", " ")
    name = re.sub(r"^\s*\d{4}\s*[-–.]\s*", " ", name)               # "1976 - "
    name = re.sub(r"[\(\[]\s*(?:19|20)\d{2}\s*[\)\]]", " ", name)   # "(1999)"
    name = re.sub(r"\s*[-–]\s*(?:19|20)\d{2}\s*$", " ", name)       # "- 1995"
    name = _drop_junk_brackets(name)
    name = re.sub(r"[\(\[]\s*(?:320|128|192|256|v0|v2)\s*kbps?[^\)\]]*[\)\]]",
                  " ", name, flags=re.I)
    name = re.sub(r"[\(\[]\s*(?:album|mp3|flac|web|cd|vinyl|retail)\s*[\)\]]",
                  " ", name, flags=re.I)
    name = re.sub(r"\s*[-–]\s*(?:album|mp3|flac|web|cd|vinyl|retail)\s*$",
                  " ", name, flags=re.I)
    name = re.sub(r"\s{2,}", " ", name)
    return name.strip(" -–_.:")


def album_from_folder(folder: Path, artist: str) -> str | None:
    """Best-effort album title from the folder (parent for disc folders)."""
    stem = folder
    if DISC_ONLY.match(stem.name) and stem.parent != stem:
        stem = stem.parent
    name = clean_folder_name(stem.name)
    parent_name = stem.parent.name if stem.parent != stem else ""
    for prefix in (artist, parent_name):
        if prefix and name.casefold().startswith(prefix.casefold()):
            remainder = name[len(prefix):].lstrip(" -–_.")
            name = clean_folder_name(remainder)
            break
    name = clean_folder_name(name)
    if not name or not re.search(r"[A-Za-z0-9]", name):
        return None
    return name


def looks_like_compilation(folder: Path, artist: str) -> bool:
    if norm_artist(artist) in {norm_artist(x) for x in COMPILATION_ARTISTS}:
        return True
    for part in folder.parts[-4:]:
        if strip_diacritics(part).casefold() in COMPILATION_DIRS:
            return True
    return False


# --------------------------------------------------------------------------
# tag + art reading (read-only)
# --------------------------------------------------------------------------

def _first(tags, key: str):
    try:
        value = tags.get(key)
    except Exception:
        return None
    if not value:
        return None
    if isinstance(value, (list, tuple)):
        return str(value[0]) if value else None
    return str(value)


def read_folder_tags(folder: Path, audio_files: list[Path]) -> dict:
    """Merge easy=True tags from a few files (first usable wins per field)."""
    info = {"album": None, "albumartist": None, "artist": None,
            "date": None, "title": None}
    for path in audio_files[:3]:
        try:
            audio = MutagenFile(path, easy=True)
        except Exception:
            continue
        tags = getattr(audio, "tags", None)
        if not tags:
            continue
        for key in info:
            if not info[key]:
                info[key] = _first(tags, key)
        if all(info.values()):
            break
    return info


def has_embedded_art(path: Path) -> bool:
    try:
        audio = MutagenFile(path)
    except Exception:
        return False
    tags = getattr(audio, "tags", None)
    if tags is None:
        return False
    # FLAC / Ogg / MP4
    if getattr(audio, "pictures", None):
        return True
    if getattr(audio, "covr", None):
        return True
    try:
        keys = list(tags.keys())
    except Exception:
        keys = []
    for key in keys:
        name = str(key)
        if name.startswith("APIC") or name == "covr":
            return True
        if "picture" in name.casefold():
            return True
    for attr in ("metadata_block_picture", "coverart", "metadata_block_pictures"):
        if getattr(audio, attr, None):
            return True
    return False


def find_existing_art(folder: Path) -> Path | None:
    try:
        entries = sorted(folder.iterdir())
    except OSError:
        return None
    for path in entries:
        if not path.is_file():
            continue
        stem = path.stem.casefold().strip()
        if path.suffix.casefold() in IMAGE_EXTS and stem in ART_STEMS:
            return path
    return None


# --------------------------------------------------------------------------
# HTTP with global rate limiting
# --------------------------------------------------------------------------

class RateLimiter:
    def __init__(self, min_interval: float = 1.0) -> None:
        self.min_interval = min_interval
        self.next_at = 0.0

    def wait(self) -> None:
        now = time.monotonic()
        if self.next_at > now:
            time.sleep(self.next_at - now)
            now = time.monotonic()
        self.next_at = now + self.min_interval


class Http:
    def __init__(self, limiter: RateLimiter) -> None:
        self.limiter = limiter
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "gzip, deflate",
        })

    def get(self, url: str, params=None, retries: int = 1) -> requests.Response | None:
        """GET with one retry; returns the last response or None on network error."""
        last_error = None
        for attempt in range(retries + 1):
            self.limiter.wait()
            try:
                response = self.session.get(url, params=params, timeout=TIMEOUT,
                                            allow_redirects=True)
            except requests.RequestException as exc:
                last_error = exc
                if attempt < retries:
                    time.sleep(1.0)
                    continue
                log(f"    ! network error: {type(exc).__name__}")
                return None
            if response.status_code == 503 and attempt < retries:
                delay = 5.0
                header = response.headers.get("Retry-After")
                if header:
                    try:
                        delay = float(header)
                    except ValueError:
                        delay = 5.0
                time.sleep(min(max(delay, 2.0), 30.0))
                continue
            if response.status_code >= 500 and attempt < retries:
                time.sleep(1.0)
                continue
            return response
        if last_error:
            log(f"    ! network error: {type(last_error).__name__}")
        return None


def get_json(http: Http, url: str, params=None, retries: int = 1):
    response = http.get(url, params=params, retries=retries)
    if response is None:
        return None, "network error"
    if response.status_code == 404:
        return None, "not found"
    if response.status_code != 200:
        return None, f"http {response.status_code}"
    try:
        return response.json(), None
    except ValueError:
        return None, "bad json"


def get_image(http: Http, url: str):
    """Download and validate an image.  Returns (bytes, ext) or (None, reason)."""
    response = http.get(url)
    if response is None:
        return None, "network error"
    if response.status_code == 404:
        return None, "no image (404)"
    if response.status_code != 200:
        return None, f"http {response.status_code}"
    data = response.content
    if not data:
        return None, "empty response"
    if len(data) > MAX_DOWNLOAD:
        return None, "image too large"
    if len(data) < MIN_BYTES:
        return None, f"image too small ({len(data)} bytes)"
    ext = image_ext(data)
    if not ext:
        return None, "not a valid image"
    return data, ext


def image_ext(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    return None


# --------------------------------------------------------------------------
# providers
# --------------------------------------------------------------------------

def _escape_mb(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def mb_candidates(http: Http, album: str, artists: list[str]):
    query = f'release:"{_escape_mb(album)}" AND artist:"{_escape_mb(artists[0])}"'
    payload, error = get_json(http, "https://musicbrainz.org/ws/2/release",
                              params={"query": query, "fmt": "json", "limit": 5},
                              retries=2)
    if payload is None:
        return [], [{"source": "musicbrainz", "reason": error}]
    accepted, rejections = [], []
    for release in payload.get("releases", [])[:5]:
        title = release.get("title") or ""
        credited = " & ".join(
            credit.get("name") or credit.get("artist", {}).get("name", "")
            for credit in release.get("artist-credit", [])
            if isinstance(credit, dict)
        ).strip()
        reason = None
        if not title_matches(album, title):
            reason = "title mismatch"
        elif not any(artist_matches(a, credited) for a in artists):
            reason = "artist mismatch"
        entry = {"source": "musicbrainz", "title": title, "artist": credited,
                 "year": _release_year(release)}
        if reason:
            rejections.append({**entry, "reason": reason})
            continue
        mbid = release.get("id")
        if not mbid:
            rejections.append({**entry, "reason": "no release id"})
            continue
        accepted.append({
            "source": "musicbrainz",
            "title": title,
            "artist": credited,
            "url": f"https://coverartarchive.org/release/{mbid}/front-500",
            "detail": f"mbid {mbid}",
        })
    return accepted, rejections


def _release_year(release: dict) -> str | None:
    date = release.get("date") or ""
    return date[:4] if date else None


def deezer_candidates(http: Http, album: str, artists: list[str]):
    query = f"{artists[0]} {album}".strip()
    payload, error = get_json(http, "https://api.deezer.com/search/album",
                              params={"q": query, "limit": 5})
    if payload is None:
        return [], [{"source": "deezer", "reason": error}]
    if payload.get("error"):
        message = payload["error"].get("message", "api error")
        return [], [{"source": "deezer", "reason": message}]
    accepted, rejections = [], []
    for item in payload.get("data", [])[:5]:
        title = item.get("title") or ""
        credited = (item.get("artist") or {}).get("name") or ""
        reason = None
        if not title_matches(album, title):
            reason = "title mismatch"
        elif not any(artist_matches(a, credited) for a in artists):
            reason = "artist mismatch"
        entry = {"source": "deezer", "title": title, "artist": credited}
        if reason:
            rejections.append({**entry, "reason": reason})
            continue
        url = item.get("cover_xl") or item.get("cover_big") or item.get("cover")
        if not url:
            rejections.append({**entry, "reason": "no cover url"})
            continue
        accepted.append({"source": "deezer", "title": title, "artist": credited,
                         "url": url, "detail": f"album {item.get('id')}"})
    return accepted, rejections


def itunes_candidates(http: Http, album: str, artists: list[str]):
    query = f"{artists[0]} {album}".strip()
    payload, error = get_json(http, "https://itunes.apple.com/search",
                              params={"term": query, "entity": "album", "limit": 5})
    if payload is None:
        return [], [{"source": "itunes", "reason": error}]
    accepted, rejections = [], []
    for item in payload.get("results", [])[:5]:
        title = item.get("collectionName") or ""
        credited = item.get("artistName") or ""
        reason = None
        if not title_matches(album, title):
            reason = "title mismatch"
        elif not any(artist_matches(a, credited) for a in artists):
            reason = "artist mismatch"
        entry = {"source": "itunes", "title": title, "artist": credited}
        if reason:
            rejections.append({**entry, "reason": reason})
            continue
        url = item.get("artworkUrl100")
        if not url:
            rejections.append({**entry, "reason": "no cover url"})
            continue
        url = re.sub(r"/\d+x\d+(bb)?\.", "/1200x1200bb.", url)
        accepted.append({"source": "itunes", "title": title, "artist": credited,
                         "url": url, "detail": f"collection {item.get('collectionId')}"})
    return accepted, rejections


PROVIDERS = (mb_candidates, deezer_candidates, itunes_candidates)


def lookup_art(http: Http, albums: list[tuple[str, str]], artists: list[str],
               record: dict):
    """Try each album spelling and provider in order.

    Returns (bytes, ext, candidate) on success, else (None, None, None).
    """
    for album, album_from in albums:
        for provider in PROVIDERS:
            candidates, rejections = provider(http, album, artists)
            for rejection in rejections:
                rejection["album_tried"] = album
                rejection["album_from"] = album_from
            record["rejections"].extend(rejections)
            for candidate in candidates:
                data, ext = get_image(http, candidate["url"])
                if data:
                    candidate["album_used"] = album
                    candidate["album_from"] = album_from
                    return data, ext, candidate
                record["rejections"].append({
                    "source": candidate["source"],
                    "title": candidate["title"],
                    "artist": candidate["artist"],
                    "album_tried": album,
                    "album_from": album_from,
                    "reason": f"download failed: {ext}",
                })
    return None, None, None


# --------------------------------------------------------------------------
# folder discovery
# --------------------------------------------------------------------------

def audio_files_in(folder: Path) -> list[Path]:
    files = []
    try:
        entries = os.scandir(folder)
    except OSError:
        return files
    with entries:
        for entry in entries:
            if entry.name.startswith("."):
                continue
            try:
                if entry.is_file() and Path(entry.name).suffix.casefold() in AUDIO_EXTS:
                    files.append(Path(entry.path))
            except OSError:
                continue
    files.sort(key=lambda p: p.name.casefold())
    return files


def discover_folders(root: Path, only: str | None = None) -> list[Path]:
    folders = []
    for current, dirs, _files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        path = Path(current)
        if only and only.casefold() not in str(path).casefold():
            continue
        if audio_files_in(path):
            folders.append(path)
    return folders


# --------------------------------------------------------------------------
# writing
# --------------------------------------------------------------------------

def save_art(folder: Path, data: bytes, ext: str) -> Path:
    """Atomic write of cover.<ext>; never overwrites existing art."""
    target = folder / f"cover.{ext}"
    if target.exists() or find_existing_art(folder):
        raise FileExistsError("art appeared while processing")
    tmp = folder / f".cover-{os.getpid()}.{ext}.tmp"
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return target


def thumb_data_uri(data: bytes, width: int = 320) -> str | None:
    try:
        from PIL import Image
    except Exception:
        return None
    try:
        image = Image.open(io.BytesIO(data))
        image.load()
        if image.mode not in ("RGB", "L"):
            image = image.convert("RGB")
        if image.width > width:
            height = max(1, round(image.height * width / image.width))
            image = image.resize((width, height), Image.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=72, optimize=True)
        encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
        return f"data:image/jpeg;base64,{encoded}"
    except Exception:
        return None


# --------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------

def esc(text) -> str:
    return (str(text if text is not None else "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def build_html(summary: dict, records: list[dict]) -> str:
    with_image = [r for r in records if r.get("_thumb")]
    others = [r for r in records if not r.get("_thumb")]
    totals = summary["totals"]
    cards = []
    for record in with_image:
        label = record.get("matched_title") or record.get("album") or ""
        detail = record.get("matched_artist") or record.get("artist") or ""
        folder = record.get("folder", "")
        source = record.get("source") or record.get("status")
        cards.append(f"""
    <figure class="card {esc(record['status'])}">
      <img src="{record['_thumb']}" alt="{esc(label)}" loading="lazy">
      <figcaption>
        <strong>{esc(label)}</strong>
        <span class="artist">{esc(detail)}</span>
        <span class="folder" title="{esc(folder)}">{esc(folder)}</span>
        <span class="tags"><span class="badge">{esc(record['status'])}</span><span class="badge src">{esc(source)}</span></span>
      </figcaption>
    </figure>""")
    rows = []
    for record in others:
        reason = record.get("reason") or record.get("error") or ""
        if not reason and record.get("rejections"):
            reason = "; ".join(
                f"{r.get('source')}: {r.get('reason')}" for r in record["rejections"][-3:]
            )
        rows.append(
            "<tr>"
            f"<td>{esc(record.get('folder'))}</td>"
            f"<td>{esc(record.get('album'))}</td>"
            f"<td>{esc(record.get('artist'))}</td>"
            f"<td>{esc(record.get('status'))}</td>"
            f"<td>{esc(reason)}</td>"
            "</tr>"
        )
    generated = summary["generated_at"]
    mode = "APPLY" if not summary["dry_run"] else "DRY RUN"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Album art {esc(generated)}</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ font: 15px/1.45 system-ui, -apple-system, Segoe UI, sans-serif;
         margin: 0 auto; max-width: 1400px; padding: 24px; background: #14151a; color: #e8e8ee; }}
  h1 {{ font-size: 22px; margin: 0 0 6px; }}
  .meta {{ color: #9aa0ae; margin-bottom: 18px; }}
  .meta b {{ color: #e8e8ee; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 14px; }}
  .card {{ margin: 0; background: #1d1f27; border-radius: 10px; overflow: hidden;
           border: 1px solid #2a2d38; display: flex; flex-direction: column; }}
  .card img {{ width: 100%; aspect-ratio: 1; object-fit: cover; background: #0f1014; display: block; }}
  figcaption {{ padding: 8px 10px 10px; display: flex; flex-direction: column; gap: 2px; font-size: 13px; }}
  .artist {{ color: #b9bfcc; }}
  .folder {{ color: #7c8496; font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .tags {{ margin-top: 5px; display: flex; gap: 4px; flex-wrap: wrap; }}
  .badge {{ font-size: 10px; text-transform: uppercase; letter-spacing: .04em;
            background: #2b3040; color: #cdd3e3; border-radius: 999px; padding: 2px 7px; }}
  .badge.src {{ background: #243a2e; color: #a8e6c1; }}
  .card.downloaded .badge:first-child {{ background: #1f4a30; color: #b6f0cd; }}
  .card.existing .badge:first-child {{ background: #2b3040; color: #a9b2c7; }}
  h2 {{ font-size: 16px; margin: 28px 0 10px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ text-align: left; padding: 6px 8px; border-bottom: 1px solid #262a34; vertical-align: top; }}
  th {{ color: #8f96a6; font-weight: 600; text-transform: uppercase; font-size: 10.5px; letter-spacing: .05em; }}
  td:nth-child(4) {{ white-space: nowrap; }}
  code {{ color: #9aa0ae; }}
</style>
</head>
<body>
<h1>Album art — {esc(generated)} <span class="badge">{mode}</span></h1>
<div class="meta">
  Folders scanned <b>{totals.get('folders', 0)}</b> ·
  existing <b>{totals.get('existing', 0)}</b> ·
  downloaded <b>{totals.get('downloaded', 0)}</b> ·
  would download <b>{totals.get('would_download', 0)}</b> ·
  failed <b>{totals.get('failed', 0)}</b> ·
  skipped <b>{totals.get('skipped', 0)}</b>
</div>
<div class="grid">{''.join(cards)}</div>
<h2>No image — skipped / failed ({len(others)})</h2>
<table>
<thead><tr><th>Folder</th><th>Album</th><th>Artist</th><th>Status</th><th>Detail</th></tr></thead>
<tbody>{''.join(rows)}</tbody>
</table>
</body>
</html>
"""


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def process_folder(folder: Path, root: Path, http: Http, apply: bool) -> dict:
    audio = audio_files_in(folder)
    tags = read_folder_tags(folder, audio)
    tag_album = (tags.get("album") or "").strip()
    artist = (tags.get("albumartist") or tags.get("artist") or "").strip()
    parent_name = folder.parent.name if folder.parent != root else ""
    if not artist:
        artist = parent_name
    artist_candidates: list[str] = []
    for candidate in (tags.get("albumartist"), tags.get("artist"), parent_name, artist):
        candidate = (candidate or "").strip()
        if candidate and candidate.casefold() not in {c.casefold() for c in artist_candidates}:
            artist_candidates.append(candidate)
    if not artist_candidates:
        artist_candidates = [""]

    albums: list[tuple[str, str]] = []
    if tag_album:
        albums.append((tag_album, "tags"))
    guess = album_from_folder(folder, artist_candidates[0])
    if guess and norm_title(guess) != norm_title(tag_album):
        albums.append((guess, "folder"))

    record = {
        "folder": str(folder.relative_to(root)),
        "album": tag_album or (albums[0][0] if albums else None),
        "artist": artist or None,
        "album_from": albums[0][1] if albums else None,
        "tracks": len(audio),
        "status": None,
        "source": None,
        "matched_title": None,
        "matched_artist": None,
        "year": (tags.get("date") or "")[:4] or None,
        "file": None,
        "reason": None,
        "error": None,
        "rejections": [],
    }

    existing = find_existing_art(folder)
    if existing:
        record["status"] = "existing"
        record["file"] = str(existing)
        try:
            record["_thumb"] = thumb_data_uri(existing.read_bytes())
        except OSError:
            pass
        return record

    embedded = None
    for path in audio:
        if has_embedded_art(path):
            embedded = path
            break
    if embedded:
        record["status"] = "existing"
        record["source"] = "embedded"
        record["file"] = str(embedded)
        try:
            audio_file = MutagenFile(embedded)
            pictures = getattr(audio_file, "pictures", None)
            if pictures and pictures[0].data:
                record["_thumb"] = thumb_data_uri(pictures[0].data)
            else:
                covr = getattr(audio_file, "covr", None)
                if covr:
                    record["_thumb"] = thumb_data_uri(bytes(covr[0]))
                else:
                    for key in audio_file.tags.keys():
                        if str(key).startswith("APIC"):
                            record["_thumb"] = thumb_data_uri(audio_file.tags[key].data)
                            break
        except Exception:
            pass
        return record

    if not albums:
        record["status"] = "skipped"
        record["reason"] = "no album tag and nothing usable in the folder name"
        return record
    if not artist_candidates[0]:
        record["status"] = "skipped"
        record["reason"] = "no artist tag"
        return record

    record["album"] = albums[0][0]
    record["album_from"] = albums[0][1]
    record["artist"] = artist_candidates[0]

    if looks_like_compilation(folder, artist_candidates[0]):
        record["status"] = "skipped"
        record["reason"] = "compilation / various artists"
        return record

    if len(audio) == 1:
        title = tags.get("title") or ""
        if title and title_matches(albums[0][0], title):
            record["status"] = "skipped"
            record["reason"] = "loose single (1 track, album == title)"
            return record
    lowered = albums[0][0].casefold()
    if ("soundtrack" in lowered or re.search(r"\bost\b", lowered)) and \
            norm_artist(artist_candidates[0]) in {norm_artist(x) for x in COMPILATION_ARTISTS}:
        record["status"] = "skipped"
        record["reason"] = "soundtrack with unknown artist"
        return record

    log(f"  ? {record['folder']}  --  {record['artist']} / {record['album']}")
    data, ext, candidate = lookup_art(http, albums, artist_candidates, record)
    if not data:
        record["status"] = "failed"
        record["reason"] = "no strict match"
        return record

    record["matched_title"] = candidate["title"]
    record["matched_artist"] = candidate["artist"]
    record["source"] = candidate["source"]
    record["album_used"] = candidate.get("album_used")
    record["album_from"] = candidate.get("album_from") or record["album_from"]
    record["detail"] = candidate.get("detail")
    record["_thumb"] = thumb_data_uri(data)

    if not apply:
        record["status"] = "would_download"
        record["bytes"] = len(data)
        return record

    try:
        target = save_art(folder, data, ext)
    except FileExistsError:
        record["status"] = "existing"
        record["reason"] = "art already present"
        return record
    except OSError as exc:
        record["status"] = "failed"
        record["error"] = f"write failed: {exc}"
        return record
    record["status"] = "downloaded"
    record["file"] = str(target)
    record["bytes"] = len(data)
    log(f"    + cover.{ext} from {candidate['source']}")
    return record


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Fetch missing album cover art (dry run by default).")
    parser.add_argument("--apply", action="store_true",
                        help="download and write cover files (default: dry run)")
    parser.add_argument("--limit", type=int, default=None,
                        help="stop after N album folders")
    parser.add_argument("--only", default=None,
                        help="only folders whose path contains this text")
    parser.add_argument("--music-dir", default=str(MUSIC_DIR))
    parser.add_argument("--reports-dir", default=str(REPORTS_DIR))
    parser.add_argument("--min-interval", type=float, default=1.0,
                        help="seconds between HTTP requests (default 1.0)")
    args = parser.parse_args(argv)

    root = Path(args.music_dir).expanduser().resolve()
    reports_dir = Path(args.reports_dir).expanduser()
    if not root.is_dir():
        log(f"music dir not found: {root}")
        return 2

    # SIGTERM (background shell killed) must still write a report.
    signal.signal(signal.SIGTERM, _raise_interrupt)

    started = time.time()
    started_at = datetime.now().isoformat(timespec="seconds")
    limiter = RateLimiter(max(args.min_interval, 0.0))
    http = Http(limiter)
    folders = discover_folders(root, args.only)
    log(f"found {len(folders)} album folders under {root}")

    records: list[dict] = []
    interrupted = False
    considered = 0
    try:
        for folder in folders:
            if args.limit is not None and considered >= args.limit:
                break
            considered += 1
            try:
                record = process_folder(folder, root, http, args.apply)
            except KeyboardInterrupt:
                raise
            except Exception as exc:  # one bad folder must not kill the run
                log(f"  ! {folder}: {type(exc).__name__}: {exc}")
                record = {
                    "folder": str(folder.relative_to(root)), "album": None,
                    "artist": None, "album_from": None, "tracks": 0,
                    "status": "failed", "source": None, "matched_title": None,
                    "matched_artist": None, "year": None, "file": None,
                    "reason": None, "error": f"{type(exc).__name__}: {exc}",
                    "rejections": [],
                }
            records.append(record)
            if record["status"] in ("downloaded", "would_download"):
                log(f"  [{considered}/{args.limit or len(folders)}] "
                    f"{record['status']}: {record['folder']}")
    except KeyboardInterrupt:
        interrupted = True
        log("\ninterrupted — writing partial report")

    totals = {
        "folders": len(records),
        "existing": sum(r["status"] == "existing" for r in records),
        "downloaded": sum(r["status"] == "downloaded" for r in records),
        "would_download": sum(r["status"] == "would_download" for r in records),
        "failed": sum(r["status"] == "failed" for r in records),
        "skipped": sum(r["status"] == "skipped" for r in records),
    }
    by_source: dict[str, int] = {}
    for record in records:
        if record["status"] in ("downloaded", "would_download") and record["source"]:
            by_source[record["source"]] = by_source.get(record["source"], 0) + 1

    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "started_at": started_at,
        "duration_s": round(time.time() - started, 1),
        "dry_run": not args.apply,
        "interrupted": interrupted,
        "music_dir": str(root),
        "limited_to": args.limit,
        "only": args.only,
        "totals": totals,
        "by_source": by_source,
    }

    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    json_path = reports_dir / f"album-art-{stamp}.json"
    html_path = reports_dir / f"album-art-{stamp}.html"

    public_records = [{k: v for k, v in r.items() if not k.startswith("_")}
                      for r in records]
    json_path.write_text(json.dumps({**summary, "albums": public_records},
                                    indent=2, ensure_ascii=False), encoding="utf-8")
    html_path.write_text(build_html(summary, records), encoding="utf-8")

    summary["reports"] = {"json": str(json_path), "html": str(html_path)}
    summary["suspect"] = [
        {"folder": r["folder"], "album": r["album"],
         "album_from": r.get("album_from"), "matched": r["matched_title"],
         "artist": r["artist"], "matched_artist": r["matched_artist"]}
        for r in records
        if r["status"] in ("downloaded", "would_download")
        and norm_title(r["album"] or "") != norm_title(r["matched_title"] or "")
    ]
    summary["from_folder"] = sum(
        1 for r in records
        if r["status"] in ("downloaded", "would_download")
        and r.get("album_from") == "folder"
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 130 if interrupted else 0


if __name__ == "__main__":
    sys.exit(main())
