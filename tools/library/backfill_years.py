#!/usr/bin/env python3
"""Propose (and optionally write) missing album years.

    python3 tools/library/backfill_years.py                # dry run, CSV + JSON
    python3 tools/library/backfill_years.py --limit 10     # pilot, 10 artists
    python3 tools/library/backfill_years.py --apply        # write date tags

Only albums with albums.year IS NULL are considered. Sources, in order:
MusicBrainz release-group search (via the release search), Deezer, iTunes,
then a trailing year in the folder name as a last resort.

Matching is strict: the album title must be identical after normalisation
(casefold, diacritics, punctuation, edition brackets, "YYYY - " prefix) and
the artist must match. Anything ambiguous is refused, not guessed.

Every write is preceded by a line in ~/Music-backup/year-apply-<date>.jsonl
with the old and new date value. No other tag is touched, no file is moved.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import requests
from mutagen import File

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import BACKUP_ROOT, MUSIC_ROOT, is_audio  # noqa: E402

DB_PATH = Path.home() / ".local/share/musika/library.db"
USER_AGENT = "Musika/0.1 ( https://github.com/ )"
REPORTS_DIR = BACKUP_ROOT / "reports"
CACHE_PATH = BACKUP_ROOT / "cache" / "year-lookups-v2.json"
TIMEOUT = 20
CURRENT_YEAR = date.today().year

DISC_RE = re.compile(
    r"(?:^|[\s\[\(\-])(?:cd|disc|disk)[\s_]*0?([0-9]{1,2})(?=[\s\]\)]|$)", re.I
)
LEADING_YEAR_RE = re.compile(r"^\s*(?:19|20)\d{2}\s*[-–]\s*")
TRAILING_YEAR_RE = re.compile(r"(?:^|[\s\(\[\-])((?:19|20)\d{2})\)?\s*$")
GENERIC_TITLES = {
    "greatesthits", "thegreatesthits", "bestof", "thebestof", "hits",
    "thehits", "collection", "thecollection", "anthology", "theanthology",
    "essential", "theessential", "theessentialcollection", "singles",
    "thesingles", "greatest", "ultimate",
}
NOISE_WORDS = re.compile(
    r"\b(?:remaster(?:ed)?|deluxe|bonus|expanded|anniversary|edition|"
    r"explicit|clean|special|limited|collectors?|international|"
    r"uk|us|jp|japanese|single|ep)\b", re.I
)
BRACKET_RE = re.compile(r"[\(\[\{]([^\)\]\}]*)[\)\]\}]")
PUNCT_RE = re.compile(r"[^a-z0-9]+")

# --------------------------------------------------------------------------
# normalisation
# --------------------------------------------------------------------------


def ascii_text(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    return text.encode("ascii", "ignore").decode("ascii").casefold()


def norm_title(title: str) -> str:
    """Normalised album title: no case, accents, punctuation or edition noise."""
    text = ascii_text(title).replace("&", " and ")
    text = LEADING_YEAR_RE.sub(" ", text)

    def bracket(match: re.Match) -> str:
        inner = match.group(1)
        # Keep stylised brackets such as "(O)verly (D)edicated".
        if NOISE_WORDS.search(inner) or re.fullmatch(r"(?:19|20)\d{2}", inner.strip()):
            return " "
        return " " + inner + " "

    text = BRACKET_RE.sub(bracket, text)
    text = re.sub(r"\s+[-–]\s+(?:single|ep)\s*$", " ", text, flags=re.I)
    text = PUNCT_RE.sub("", text)
    return text


def query_title(title: str, artist: str = "") -> str:
    """Readable title for API queries; matching still uses norm_title."""
    text = title
    if artist:
        text = re.sub(r"^\s*" + re.escape(artist) + r"\s*[-–:]\s*", "", text, flags=re.I)
        text = re.sub(r"^\s*" + re.escape(artist) + r"\s+", "", text, flags=re.I)
    text = BRACKET_RE.sub(
        lambda m: " " if (NOISE_WORDS.search(m.group(1)) or
                          re.fullmatch(r"(?:19|20)\d{2}", m.group(1).strip()))
        else m.group(1),
        text,
    )
    text = re.sub(r"\s+[-–]\s+(?:single|ep)\s*$", "", text, flags=re.I)
    text = re.sub(r"\s{2,}", " ", text).strip(" -–_")
    return text or title


def norm_artist(artist: str) -> str:
    text = ascii_text(artist).replace("&", " and ")
    text = re.sub(r"\b(?:feat\.?|ft\.?|featuring)\b.*$", " ", text)
    text = PUNCT_RE.sub("", text)
    if text.startswith("the") and len(text) > 3:
        text = text[3:]
    return text


def _artist_parts(artist: str) -> set[str]:
    raw = ascii_text(artist).replace("&", " and ")
    raw = re.sub(r"\b(?:feat\.?|ft\.?|featuring)\b.*$", " ", raw)
    return {
        PUNCT_RE.sub("", part)
        for part in re.split(r"\s+and\s+|\s*,\s*|\s+x\s+", raw)
        if PUNCT_RE.sub("", part)
    }


def artist_match(wanted: str, candidate: str) -> str | None:
    """Return 'exact', 'partial' or None. Partial = one act inside a credit."""
    a, b = norm_artist(wanted), norm_artist(candidate)
    if not a or not b:
        return None
    if a == b:
        return "exact"
    pa, pb = _artist_parts(wanted), _artist_parts(candidate)
    if pa and pb and (pa <= pb or pb <= pa):
        return "partial"
    return None


def year_of(value: str | None) -> int | None:
    match = re.match(r"\s*((?:19|20)\d{2})", value or "")
    if not match:
        return None
    year = int(match.group(1))
    return year if 1900 <= year <= CURRENT_YEAR + 1 else None


# --------------------------------------------------------------------------
# HTTP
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
    def __init__(self) -> None:
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept-Encoding": "gzip, deflate",
        })
        self.mb_limiter = RateLimiter(1.0)

    def get_json(self, url: str, params=None, musicbrainz: bool = False,
                 retries: int = 3):
        delay = 2.0
        for attempt in range(retries + 1):
            if musicbrainz:
                self.mb_limiter.wait()
            try:
                response = self.session.get(url, params=params, timeout=TIMEOUT)
            except requests.RequestException as exc:
                if attempt < retries:
                    time.sleep(delay)
                    delay *= 2
                    continue
                return None, f"network error: {type(exc).__name__}"
            if response.status_code == 503 and attempt < retries:
                retry_after = response.headers.get("Retry-After")
                try:
                    wait = float(retry_after) if retry_after else max(delay, 5.0)
                except ValueError:
                    wait = max(delay, 5.0)
                wait = min(max(wait, 5.0), 60.0)
                time.sleep(wait)
                if musicbrainz:
                    # Hold every subsequent MusicBrainz request back too.
                    self.mb_limiter.next_at = time.monotonic() + 1.0
                delay *= 2
                continue
            if response.status_code != 200:
                return None, f"HTTP {response.status_code}"
            try:
                return response.json(), None
            except ValueError:
                return None, "invalid JSON"
        return None, "exhausted retries"


def _mb_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _credited(entry: dict) -> str:
    return " & ".join(
        credit.get("name") or credit.get("artist", {}).get("name", "")
        for credit in entry.get("artist-credit", [])
        if isinstance(credit, dict)
    ).strip()


# --------------------------------------------------------------------------
# sources
# --------------------------------------------------------------------------


@dataclass
class Lookup:
    year: int | None = None
    source: str = ""
    matched_title: str = ""
    matched_artist: str = ""
    confidence: str = ""
    reason: str = ""
    notes: list[str] = field(default_factory=list)
    alternatives: list[str] = field(default_factory=list)
    primary_type: str = ""
    secondary_types: list[str] = field(default_factory=list)


# Years confirmed outside MusicBrainz. Only for artist/title collisions where
# the release group has an identical name but belongs to a different act.
MANUAL_YEARS = {
    ("thefirm", "firm"): (
        1997,
        "manual: hip-hop supergroup's debut album, folder named after the group",
    ),
    ("livejam120273", "bobmarley"): (
        1973,
        "manual: date in folder name (12 Feb 1973)",
    ),
    ("thefinalconcert092380", "bobmarley"): (
        1980,
        "manual: date in folder name (23 Sep 1980)",
    ),
    ("legend", "bobmarley"): (1984, "manual override approved by user"),
    ("live", "bobmarley"): (1975, "manual override approved by user"),
    ("bestofthewailers", "bobmarley"): (1971, "manual override approved by user"),
    ("kushvol2", "memphisbleek"): (2012, "manual override approved by user"),
    ("fabriclive37", "caspaandrusko"): (2007, "manual override approved by user"),
}

# Albums the user approved despite the 15-year sanity check.
WHITELIST_YEARS = {
    ("chantdownbabylon", "bobmarley"): 1999,
    ("keeponskanking", "bobmarley"): 1998,
    ("naturalmystic", "bobmarley"): 1995,
    ("rocktotherock", "bobmarley"): 1999,
    ("shakedownmarleyremixed", "bobmarley"): 2001,
}

# Release groups whose only MusicBrainz date is a re-release. Refused rather
# than written; the original year needs a human decision.
REISSUE_REFUSALS: dict[tuple[str, str], str] = {}


def mb_lookup(http: Http, album: str, artist: str, is_compilation: bool) -> Lookup:
    nt = norm_title(album)
    qt = query_title(album, artist)
    if not nt:
        return Lookup(reason="empty album title after normalisation")

    # 1. The specified release search: identifies the release group.
    query = f'release:"{_mb_escape(qt)}" AND artist:"{_mb_escape(artist)}"'
    payload, error = http.get_json(
        "https://musicbrainz.org/ws/2/release",
        {"query": query, "fmt": "json", "limit": 5},
        musicbrainz=True, retries=5,
    )
    releases = (payload or {}).get("releases", []) if payload else []
    group_refs: dict[str, dict] = {}
    title_near: list[str] = []
    artist_near: list[str] = []
    for release in releases:
        release_title = release.get("title") or ""
        group = release.get("release-group") or {}
        group_title = group.get("title") or ""
        credited = _credited(release)
        # The release-group title is the album; a release whose group has a
        # different title is a single/track release of the same-named song.
        if group_title:
            title_ok = norm_title(group_title) == nt
        else:
            title_ok = norm_title(release_title) == nt
        if not title_ok:
            if len(title_near) < 3:
                title_near.append(release_title)
            continue
        if is_compilation:
            match = "exact" if norm_artist(credited) == norm_artist(artist) else "partial"
        else:
            match = artist_match(artist, credited)
        if not match:
            if len(artist_near) < 3:
                artist_near.append(f"{release_title} — {credited}")
            continue
        group_id = group.get("id")
        if group_id:
            group_refs.setdefault(group_id, {
                "release_title": release_title,
                "release_credit": credited,
                "release_match": match,
            })

    # 2. Resolve each release group to its first-release-date. A release date
    #    alone can be a reissue, so it is never used as the album year.
    group_hits: list[dict] = []
    detail_failures = 0
    for group_id in list(group_refs)[:4]:
        detail, _ = http.get_json(
            f"https://musicbrainz.org/ws/2/release-group/{group_id}",
            {"fmt": "json", "inc": "artist-credits"},
            musicbrainz=True, retries=5,
        )
        if not detail:
            detail_failures += 1
            continue
        if norm_title(detail.get("title") or "") != nt:
            continue
        credited = _credited(detail)
        if is_compilation:
            match = "exact" if norm_artist(credited) == norm_artist(artist) else "partial"
        else:
            match = artist_match(artist, credited) or group_refs[group_id]["release_match"]
        secondary = [s for s in detail.get("secondary-types") or []]
        if any(s.casefold() in {"interview", "audiobook", "spokenword"} for s in secondary):
            continue
        year = year_of(detail.get("first-release-date"))
        if not year:
            continue
        group_hits.append({
            "title": detail.get("title") or "",
            "artist": credited or group_refs[group_id]["release_credit"],
            "year": year,
            "match": match,
            "primary_type": detail.get("primary-type") or "",
            "secondary_types": secondary,
        })

    # A missing group detail could be the original album, so do not fall back
    # to a partial (possibly reissue) answer. Let the caller retry.
    if detail_failures:
        return Lookup(
            reason=f"MusicBrainz error: {detail_failures} release-group lookup(s) failed"
        )

    # 3. If no group could be resolved, try one release-group search.
    if not group_hits:
        rg_query = f'releasegroup:"{_mb_escape(qt)}"'
        if not is_compilation:
            rg_query += f' AND artist:"{_mb_escape(artist)}"'
        rg_payload, _ = http.get_json(
            "https://musicbrainz.org/ws/2/release-group",
            {"query": rg_query, "fmt": "json", "limit": 10},
            musicbrainz=True, retries=5,
        )
        for group in (rg_payload or {}).get("release-groups", []) if rg_payload else []:
            if norm_title(group.get("title") or "") != nt:
                continue
            credited = _credited(group)
            secondary = [s for s in group.get("secondary-types") or []]
            if any(s.casefold() in {"interview", "audiobook", "spokenword"} for s in secondary):
                continue
            if is_compilation:
                match = "exact" if norm_artist(credited) == norm_artist(artist) else "partial"
            else:
                match = artist_match(artist, credited)
            if not match:
                continue
            year = year_of(group.get("first-release-date"))
            if year:
                group_hits.append({
                    "title": group.get("title") or "",
                    "artist": credited,
                    "year": year,
                    "match": match,
                    "primary_type": group.get("primary-type") or "",
                    "secondary_types": secondary,
                })

    if group_hits:
        return _pick(group_hits, "musicbrainz", nt)

    if error:
        return Lookup(reason=f"MusicBrainz error: {error}")
    if title_near:
        return Lookup(
            reason="title mismatch in MusicBrainz",
            alternatives=[f"closest titles: {', '.join(title_near)}"],
        )
    if artist_near:
        return Lookup(
            reason="artist mismatch in MusicBrainz",
            alternatives=[f"title matched but credited to: {', '.join(artist_near)}"],
        )
    return Lookup(reason="no MusicBrainz release-group match")


def _pick(hits: list[dict], source: str, nt: str) -> Lookup:
    # A folder holding an album must not take the year of a same-named single.
    rank = {"album": 0, "ep": 1, "single": 2}

    def kind(hit: dict) -> int:
        return rank.get((hit.get("primary_type") or "").casefold(), 3)

    best_kind = min(kind(hit) for hit in hits)
    hits = [hit for hit in hits if kind(hit) == best_kind]
    years = sorted({hit["year"] for hit in hits})
    earliest = years[0]
    exact = [h for h in hits if h["year"] == earliest and h["match"] == "exact"]
    chosen = (exact or [h for h in hits if h["year"] == earliest])[0]
    multiple = len(years) > 1
    generic = nt in GENERIC_TITLES
    if generic and multiple:
        return Lookup(
            reason=f"generic title with several release years ({', '.join(map(str, years))})",
            alternatives=[f"exact title matches: {', '.join(h['title'] for h in hits[:5])}"],
        )
    ambiguous_live = multiple and (nt.startswith("live") or re.search(r"\d{2}[-.]\d{2}[-.]\d{2}", nt))
    if ambiguous_live:
        return Lookup(
            reason=f"live/bootleg title with several release years ({', '.join(map(str, years))})",
        )
    confidence = "high"
    if multiple:
        confidence = "medium"
    if chosen["match"] == "partial":
        confidence = "medium" if confidence == "high" else confidence
    if source != "musicbrainz":
        confidence = "medium"
    notes = []
    if multiple:
        notes.append(f"{len(years)} release years found; used earliest {earliest}")
    if chosen["match"] == "partial":
        notes.append(f"artist credit '{chosen['artist']}' matched partially")
    return Lookup(
        year=earliest,
        source=source,
        matched_title=chosen["title"],
        matched_artist=chosen["artist"],
        confidence=confidence,
        notes=notes,
        primary_type=chosen.get("primary_type", ""),
        secondary_types=chosen.get("secondary_types", []),
    )


def deezer_lookup(http: Http, album: str, artist: str) -> Lookup:
    nt = norm_title(album)
    payload, error = http.get_json(
        "https://api.deezer.com/search/album",
        {"q": f"{artist} {query_title(album, artist)}", "limit": 10},
    )
    if payload is None:
        return Lookup(reason=f"Deezer error: {error}")
    hits = []
    near = []
    for item in payload.get("data", []) or []:
        title = item.get("title") or ""
        credited = (item.get("artist") or {}).get("name", "")
        if norm_title(title) != nt:
            if len(near) < 3:
                near.append(title)
            continue
        match = artist_match(artist, credited)
        if not match:
            if len(near) < 3:
                near.append(f"{title} — {credited}")
            continue
        year = year_of(item.get("release_date"))
        if year:
            hits.append({"title": title, "artist": credited, "year": year, "match": match})
    if hits:
        result = _pick(hits, "deezer", nt)
        return result
    if near:
        return Lookup(reason="title/artist mismatch in Deezer", alternatives=[f"near: {', '.join(near)}"])
    return Lookup(reason="no Deezer match")


def itunes_lookup(http: Http, album: str, artist: str) -> Lookup:
    nt = norm_title(album)
    payload, error = http.get_json(
        "https://itunes.apple.com/search",
        {"term": f"{artist} {query_title(album, artist)}", "entity": "album", "limit": 10},
    )
    if payload is None:
        return Lookup(reason=f"iTunes error: {error}")
    hits = []
    near = []
    for item in payload.get("results", []) or []:
        title = item.get("collectionName") or ""
        credited = item.get("artistName") or ""
        if norm_title(title) != nt:
            if len(near) < 3:
                near.append(title)
            continue
        match = artist_match(artist, credited)
        if not match:
            if len(near) < 3:
                near.append(f"{title} — {credited}")
            continue
        year = year_of(item.get("releaseDate"))
        if year:
            hits.append({"title": title, "artist": credited, "year": year, "match": match})
    if hits:
        return _pick(hits, "itunes", nt)
    if near:
        return Lookup(reason="title/artist mismatch in iTunes", alternatives=[f"near: {', '.join(near)}"])
    return Lookup(reason="no iTunes match")


def folder_year(root: Path, album: str) -> Lookup:
    name = root.name
    if re.fullmatch(r"(?:19|20)\d{2}", name.strip()):
        return Lookup(reason="folder is only a year; ambiguous with the title")
    match = TRAILING_YEAR_RE.search(name)
    if not match:
        return Lookup(reason="no trailing year in folder name")
    return Lookup(
        year=int(match.group(1)),
        source="folder-year",
        matched_title=name,
        matched_artist="",
        confidence="low",
        notes=["year taken from the folder name, not an external source"],
    )


# --------------------------------------------------------------------------
# library model
# --------------------------------------------------------------------------


@dataclass
class Album:
    album_id: int
    title: str
    artist: str
    artist_id: int | None
    is_compilation: bool
    roots: list[Path]
    baseline_year: int | None = None


def load_albums(db_path: Path) -> list[Album]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute(
        """
        SELECT a.id AS album_id, a.title, a.is_compilation, a.artist_id,
               COALESCE(ar.name, '') AS artist, t.path,
               (SELECT MIN(a2.year) FROM albums a2
                WHERE a2.artist_id = a.artist_id AND a2.year IS NOT NULL) AS baseline_year
        FROM albums a
        LEFT JOIN artists ar ON ar.id = a.artist_id
        JOIN tracks t ON t.album_id = a.id
        WHERE a.year IS NULL
        ORDER BY ar.name, a.title, t.path
        """
    ).fetchall()
    con.close()

    albums: dict[int, Album] = {}
    roots: dict[int, set[Path]] = defaultdict(set)
    for row in rows:
        album = albums.get(row["album_id"])
        if album is None:
            album = Album(
                album_id=row["album_id"],
                title=row["title"],
                artist=row["artist"] or "Unknown Artist",
                artist_id=row["artist_id"],
                is_compilation=bool(row["is_compilation"]),
                roots=[],
                baseline_year=row["baseline_year"],
            )
            albums[row["album_id"]] = album
        path = Path(row["path"])
        parent = path.parent
        disc = DISC_RE.search(parent.name)
        if disc and not parent.name[: disc.start()].strip(" -_[]()"):
            parent = parent.parent
        roots[row["album_id"]].add(parent)
    for album_id, album in albums.items():
        album.roots = sorted(roots[album_id])
    return list(albums.values())


def audio_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file() and is_audio(p))


def existing_date(path: Path) -> str:
    try:
        audio = File(path, easy=True)
        if audio and audio.tags:
            values = audio.tags.get("date") or audio.tags.get("year")
            if values:
                return str(values[0])
    except Exception:
        pass
    return ""


# --------------------------------------------------------------------------
# cache
# --------------------------------------------------------------------------


def load_cache() -> dict:
    if not CACHE_PATH.exists():
        return {}
    try:
        return json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_cache(cache: dict) -> None:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CACHE_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(CACHE_PATH)


def _transient(result: Lookup) -> bool:
    text = (result.reason or "").casefold()
    return "error" in text or "http " in text


def _sanity(album: Album, result: Lookup) -> Lookup:
    """Reject a year that is implausibly late for this artist in this library."""
    if album.is_compilation or norm_artist(album.artist) == "variousartists":
        return result
    if result.year and album.baseline_year and result.source == "musicbrainz" \
            and result.year > album.baseline_year + 15:
        return Lookup(
            reason=f"{result.year} is more than 15 years after the artist's "
                   f"earliest album in the library ({album.baseline_year}); "
                   f"likely a reissue or a same-name act",
            alternatives=[f"MusicBrainz matched {result.matched_title!r} "
                          f"({result.primary_type or '?'}"
                          f"{', ' + ', '.join(result.secondary_types) if result.secondary_types else ''})"],
        )
    return result


def lookup_album(http: Http, album: Album, cache: dict, refresh: bool) -> Lookup:
    nt = norm_title(album.title)
    na = norm_artist(album.artist)
    key = "|".join([nt, na, "comp" if album.is_compilation else "std"])
    manual = MANUAL_YEARS.get((nt, na))
    if manual:
        result = Lookup(
            year=manual[0], source="manual", matched_title=album.title,
            matched_artist=album.artist, confidence="high", notes=[manual[1]],
        )
        cache[key] = result.__dict__
        return result
    if (nt, na) in WHITELIST_YEARS:
        result = Lookup(
            year=WHITELIST_YEARS[(nt, na)], source="whitelist",
            matched_title=album.title, matched_artist=album.artist,
            confidence="high", notes=["approved by user despite the 15-year check"],
        )
        cache[key] = result.__dict__
        return result
    if (nt, na) in REISSUE_REFUSALS:
        result = Lookup(reason=REISSUE_REFUSALS[(nt, na)])
        cache[key] = result.__dict__
        return result
    if cache.get(key) and not refresh:
        return _sanity(album, Lookup(**cache[key]))

    result = Lookup()
    if album.is_compilation:
        under_compilations = all(
            root.is_relative_to(MUSIC_ROOT / "Compilations") for root in album.roots
        )
        if not under_compilations:
            result = Lookup(
                reason="Various Artists album outside Compilations/",
            )
            cache[key] = result.__dict__
            return result
        result = mb_lookup(http, album.title, album.artist, True)
        if result.year is None:
            result = Lookup(
                reason="compilation with no unique MusicBrainz release-group year",
                alternatives=result.alternatives + ([result.reason] if result.reason else []),
            )
    elif manual:
        result = Lookup(
            year=manual[0],
            source="manual",
            matched_title=album.title,
            matched_artist=album.artist,
            confidence="high",
            notes=[manual[1]],
        )
    else:
        result = mb_lookup(http, album.title, album.artist, False)
        cross_checked = False
        if result.year:
            # A release group can still be the wrong edition. If another
            # catalogue has an earlier release, the MusicBrainz match is
            # suspect, so refuse instead of writing a reissue year.
            cross_checked = True
            earlier = []
            for fallback in (deezer_lookup, itunes_lookup):
                candidate = fallback(http, album.title, album.artist)
                if candidate.year and candidate.year < result.year - 1:
                    earlier.append(f"{candidate.source} {candidate.year}")
            if earlier and result.source == "musicbrainz":
                result = Lookup(
                    reason=f"sources disagree: MusicBrainz {result.year} but "
                           f"{', '.join(earlier)}",
                    alternatives=[f"MusicBrainz matched {result.matched_title!r}"],
                )
        if result.year is None and not cross_checked:
            for fallback in (deezer_lookup, itunes_lookup):
                candidate = fallback(http, album.title, album.artist)
                if candidate.year:
                    result = candidate
                    break
        if result.year is None and not cross_checked:
            local = folder_year(album.roots[0], album.title)
            if local.year:
                result = local

    if result.year and not (1900 <= result.year <= CURRENT_YEAR + 1):
        result = Lookup(reason=f"implausible year {result.year}")
    result = _sanity(album, result)
    # Transient network failures are not cached, so a rerun retries them.
    if not _transient(result):
        cache[key] = result.__dict__
    return result


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def relative(path: Path) -> str:
    try:
        return str(path.relative_to(MUSIC_ROOT))
    except ValueError:
        return str(path)


def select_pilot(albums: list[Album], limit: int) -> list[Album]:
    """One album per artist first, so a small pilot spans the library."""
    by_artist: dict[str, list[Album]] = defaultdict(list)
    for album in sorted(albums, key=lambda a: (a.artist.casefold(), a.title.casefold())):
        by_artist[album.artist.casefold()].append(album)
    picked: list[Album] = []
    round_no = 0
    while len(picked) < limit:
        added = False
        for key in sorted(by_artist):
            if len(picked) >= limit:
                break
            if round_no < len(by_artist[key]):
                picked.append(by_artist[key][round_no])
                added = True
        if not added:
            break
        round_no += 1
    return picked


def apply_year(album: Album, year: int, manifest) -> tuple[int, list[str]]:
    files = [p for root in album.roots for p in audio_files(root)]
    errors = []
    rows = []
    for path in files:
        old = existing_date(path)
        rows.append((path, old))
    # Manifest first: every intended change is recorded before any write.
    for path, old in rows:
        manifest.write(json.dumps({
            "path": str(path),
            "album_id": album.album_id,
            "album": album.title,
            "artist": album.artist,
            "old_date": old,
            "new_date": str(year),
        }, ensure_ascii=False) + "\n")
    manifest.flush()
    written = 0
    for path, _old in rows:
        try:
            audio = File(path, easy=True)
            if audio is None:
                errors.append(f"unreadable: {path}")
                continue
            audio["date"] = [str(year)]
            audio.save()
            written += 1
        except Exception as exc:
            errors.append(f"{path}: {exc}")
    return written, errors


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DB_PATH)
    ap.add_argument("--root", type=Path, default=MUSIC_ROOT)
    ap.add_argument("--apply", action="store_true", help="write date tags (default: dry run)")
    ap.add_argument("--limit", type=int, default=0, help="only the first N albums, spread across artists")
    ap.add_argument("--only", default="", help="only this artist (case-insensitive substring)")
    ap.add_argument("--refresh", action="store_true", help="ignore the lookup cache")
    args = ap.parse_args()

    stamp = date.today().isoformat()
    albums = load_albums(args.db)
    if args.only:
        albums = [a for a in albums if args.only.casefold() in a.artist.casefold()]
    if args.limit:
        albums = select_pilot(albums, args.limit)

    http = Http()
    cache = load_cache()
    proposals: list[dict] = []
    refusals: list[dict] = []
    accepted: list[tuple[Album, Lookup]] = []

    for index, album in enumerate(albums, 1):
        print(f"[{index}/{len(albums)}] {album.artist} — {album.title}", file=sys.stderr)
        result = lookup_album(http, album, cache, args.refresh)
        # MusicBrainz search returns intermittent 503s; give a hard case a
        # few spaced-out attempts before falling back to a refusal.
        for attempt in range(3):
            if not _transient(result):
                break
            time.sleep(15 * (attempt + 1))
            print(f"  retrying after: {result.reason}", file=sys.stderr)
            result = lookup_album(http, album, cache, True)
        save_cache(cache)
        folders = [relative(root) for root in album.roots]
        if result.year:
            accepted.append((album, result))
            for folder in folders:
                proposals.append({
                    "folder": folder,
                    "album": album.title,
                    "artist": album.artist,
                    "proposed_year": result.year,
                    "source": result.source,
                    "matched_title": result.matched_title,
                    "confidence": result.confidence,
                    "reason": "; ".join(result.notes),
                })
        else:
            refusals.append({
                "album": album.title,
                "artist": album.artist,
                "folders": folders,
                "reason": result.reason or "no confident match",
                "detail": result.alternatives,
            })

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = REPORTS_DIR / f"year-proposals-{stamp}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=[
            "folder", "album", "artist", "proposed_year", "source",
            "matched_title", "confidence", "reason",
        ])
        writer.writeheader()
        writer.writerows(proposals)
        for refusal in refusals:
            for folder in refusal["folders"]:
                writer.writerow({
                    "folder": folder, "album": refusal["album"],
                    "artist": refusal["artist"], "proposed_year": "",
                    "source": "refused", "matched_title": "",
                    "confidence": "none", "reason": refusal["reason"],
                })

    summary = {
        "generated": stamp,
        "mode": "apply" if args.apply else "dry-run",
        "albums_without_year_before": len(albums),
        "albums_accepted": len(accepted),
        "albums_refused": len(refusals),
        "folders_in_csv": sum(len(a.roots) for a, _ in accepted) + sum(len(r["folders"]) for r in refusals),
        "by_confidence": dict(Counter(r.confidence for _, r in accepted)),
        "by_source": dict(Counter(r.source for _, r in accepted)),
        "csv": str(csv_path),
        "refusals": refusals,
    }

    if args.apply:
        manifest_path = BACKUP_ROOT / f"year-apply-{stamp}.jsonl"
        total_written = 0
        apply_errors: list[str] = []
        with manifest_path.open("a", encoding="utf-8") as manifest:
            for album, result in accepted:
                written, errors = apply_year(album, result.year, manifest)
                total_written += written
                apply_errors.extend(errors)
                print(f"  wrote {written} file(s): {album.artist} — {album.title} = {result.year}",
                      file=sys.stderr)
        summary["apply"] = {
            "albums": len(accepted),
            "files_written": total_written,
            "errors": apply_errors[:50],
            "manifest": str(manifest_path),
        }
        summary["albums_without_year_after_in_db"] = None
        summary["note"] = (
            "albums.year in library.db is not modified by this tool; run "
            "tools/library/rescan.py to pick up the new date tags before "
            "trusting a database count."
        )

    json.dump(summary, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
