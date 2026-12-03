#!/usr/bin/env python3
"""Propose and apply metadata fixes for the whole library.

    python3 tools/library/tags.py                 # report only (CSV + summary)
    python3 tools/library/tags.py --apply         # write tags
    python3 tools/library/tags.py --only "Jay Z"  # one artist folder
    python3 tools/library/tags.py --limit 20      # first N album folders

What it fixes:
  * albumartist (the field that stops compilations splitting into one album
    per track), with "Various Artists" for detected compilations
  * artist spelling variants from artist-aliases.yml
  * album title and year from the folder name when tags are missing
  * track/disc numbers from filenames and Disc N/CD N folders
  * genre + subgenre from genre-map.yml, with album/artist-level fallback
  * titles stripped of track-number prefixes and rip-site suffixes

Every write is preceded by a line in ~/Music-backup/tags-apply-<date>.jsonl
containing the old and new values. The full pre-change tag dump from
dump_tags.py is the deeper undo log.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml
from mutagen import File

from common import BACKUP_ROOT, MUSIC_ROOT, is_audio

TOOLS_DIR = Path(__file__).resolve().parent

DISC_RE = re.compile(
    r"(?:^|[\s\[\(\-])(?:cd|disc|disk)[\s_]*0?([0-9]{1,2})(?=[\s\]\)]|$)", re.I
)
TRACK_PREFIX_RE = re.compile(r"^\s*(?:0?([0-9]{1,2})|([0-9]{1,2})-([0-9]{2}))\s*[-.\)]?\s+")
YEAR_PREFIX_RE = re.compile(r"^\s*(19[0-9]{2}|20[0-9]{2})\s*[-–]\s*")
YEAR_PAREN_RE = re.compile(r"\((19[0-9]{2}|20[0-9]{2})\)")

# Release-name noise produced by scene rips and download sites.
JUNK_SUFFIX_RE = re.compile(
    r"""(?ix)
    \s*(?:
        \[[^\]]*(?:320|kbps|vbr|cbr|mp3|flac|album|mixtape|leak|deluxe|retail|explicit|itunes|web|cdq)[^\]]*\]
      | \([^)]*(?:320|kbps|vbr|cbr|mp3|leak|deluxe|retail|explicit|itunes|datpiff|silverrg|nimitmak)[^)]*\)
      | \b(?:www\.[^\s\]]+|https?://\S+)
      | -(?:rgf|eXe|j91|vx)\b
    )\s*$
    """,
)

FEAT_RE = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.I)
# Label/station/promo names that are really Various Artists collections.
COMPILATION_ARTISTS = {
    "maybachmusicforever", "goodmusic", "gooodmusic", "grandtheftauto",
    "ukgaragethealbum", "various", "variousartists", "crossingallover",
}

MULTI_ARTIST_RE = re.compile(r"\s*(?:;|/|\bfeat\.?\b|\bft\.?\b|\bfeaturing\b)\s*", re.I)


def norm(text: str) -> str:
    text = text.casefold().strip()
    text = re.sub(r"[^a-z0-9]+", "", text)
    return text


DISC_TOKEN_RE = re.compile(r"\s*[\[\(](?:cd|disc|disk)\s*0?[0-9]{1,2}[\]\)]\s*$", re.I)
YEAR_TOKEN_RE = re.compile(r"\s*[\(]\s*(?:19|20)[0-9]{2}\s*[\)]\s*$")


def clean_album(title: str, albumartist: str = "") -> str:
    """Strip edition noise from an album title without losing real words."""
    text = clean_name(title)
    if albumartist:
        text = re.sub(r"^" + re.escape(albumartist) + r"\s*[-–]\s*", "", text, flags=re.I)
    text = YEAR_PREFIX_RE.sub("", text)
    for _ in range(2):
        text = DISC_TOKEN_RE.sub("", text)
        text = YEAR_TOKEN_RE.sub("", text)
    return clean_name(text) or clean_name(title)


def clean_name(text: str) -> str:
    text = JUNK_SUFFIX_RE.sub("", text or "").strip()
    return re.sub(r"\s{2,}", " ", text).strip(" -_")


def load_maps() -> tuple[dict[str, str], dict[str, dict], dict[str, dict]]:
    aliases: dict[str, str] = {}
    alias_path = TOOLS_DIR / "artist-aliases.yml"
    if alias_path.exists():
        data = yaml.safe_load(alias_path.read_text()) or {}
        for canonical, variants in (data.get("canonical") or {}).items():
            if not norm(canonical):
                continue
            for variant in variants or []:
                key = norm(variant)
                if key:
                    aliases[key] = canonical

    genres: dict[str, dict] = {}
    album_genres: dict[str, dict] = {}
    genre_path = TOOLS_DIR / "genre-map.yml"
    if genre_path.exists():
        data = yaml.safe_load(genre_path.read_text()) or {}
        for raw, target in (data.get("map") or {}).items():
            if isinstance(target, dict) and norm(raw):
                genres[norm(raw)] = {
                    "genre": target.get("genre") or None,
                    "subgenre": target.get("subgenre") or None,
                }
        for album, target in (data.get("by_album") or {}).items():
            if isinstance(target, dict) and norm(album):
                album_genres[norm(album)] = {
                    "genre": target.get("genre") or None,
                    "subgenre": target.get("subgenre") or None,
                }
    return aliases, genres, album_genres


@dataclass
class TrackInfo:
    path: Path
    tags: dict[str, str]
    title: str = ""
    artist: str = ""
    album: str = ""
    albumartist: str = ""
    year: str = ""
    track_no: str = ""
    disc_no: str = ""
    genre: str = ""
    subgenre: str = ""
    proposed_album: str = ""
    proposed_albumartist: str = ""
    proposed_year: str = ""

    @property
    def is_tagged_title(self) -> bool:
        return bool(self.tags.get("title"))


@dataclass
class AlbumPlan:
    root: Path
    tracks: list[TrackInfo] = field(default_factory=list)
    album: str = ""
    albumartist: str = ""
    year: str = ""
    is_compilation: bool = False
    genre: str = ""
    subgenre: str = ""
    disc: str = ""
    notes: list[str] = field(default_factory=list)


def easy_tags(path: Path) -> dict[str, str]:
    try:
        audio = File(path, easy=True)
    except Exception:
        return {}
    if not audio or not audio.tags:
        return {}
    out = {}
    for key, value in audio.tags.items():
        text = value[0] if isinstance(value, list) and value else value
        if isinstance(text, str):
            out[key.lower()] = text
    return out


def split_artist(value: str) -> str:
    return FEAT_RE.sub("", value or "").strip()


def folder_artist(root: Path, music_root: Path | None = None) -> str:
    """The artist folder above ``root``, when the tree has one."""
    base = music_root or MUSIC_ROOT
    try:
        rel = root.relative_to(base)
    except ValueError:
        return ""
    return rel.parts[0] if len(rel.parts) > 1 else ""


def album_folder(root: Path, music_root: Path | None = None) -> tuple[Path, str]:
    """Return (album root, disc number) handling 'Disc 2' / 'CD1' folders.

    Two shapes exist in the library:
      Album/CD 1        -> the parent folder is the album
      Live Lounge 3 [Disc 1] -> the folder itself is the album, plus a disc tag
    """
    base = music_root or MUSIC_ROOT
    match = DISC_RE.search(root.name)
    if not match:
        return root, ""
    prefix = root.name[: match.start()].strip(" -_[]()")
    if prefix:
        return root, str(int(match.group(1)))
    if root.parent != base:
        return root.parent, str(int(match.group(1)))
    return root, ""


def parse_track_name(stem: str, fallback_artist: str) -> tuple[str, str, str]:
    """Return (title, artist, track_no) from a filename stem."""
    track_no = ""
    rest = stem.strip()
    match = TRACK_PREFIX_RE.match(rest)
    if match:
        if match.group(2):
            track_no = str(int(match.group(2)))
        else:
            track_no = str(int(match.group(1)))
        rest = rest[match.end():].strip()

    artist = ""
    if " - " in rest:
        head, tail = rest.split(" - ", 1)
        # "Artist - Title" only when the head does not look like a title.
        if len(head) < 40 and tail:
            artist, rest = head.strip(), tail.strip()
    return rest.strip(), artist, track_no


def build_plan(
    root: Path,
    files: list[Path],
    aliases,
    genres,
    album_genres=None,
    music_root: Path | None = None,
) -> AlbumPlan:
    album_genres = album_genres or {}
    base = music_root or MUSIC_ROOT
    root, disc = album_folder(root, base)
    plan = AlbumPlan(root=root, disc=disc)
    if disc:
        plan.notes.append(f"multi-disc folder, disc {disc}")

    infos = []
    for path in files:
        tags = easy_tags(path)
        info = TrackInfo(path=path, tags=tags)
        info.title = clean_name(tags.get("title", ""))
        info.artist = clean_name(split_artist(tags.get("artist", "")))
        info.album = clean_name(tags.get("album", ""))
        info.albumartist = clean_name(tags.get("albumartist", ""))
        info.year = (tags.get("date") or tags.get("year") or "").strip()[:4]
        info.track_no = (tags.get("tracknumber") or "").split("/")[0].strip()
        info.disc_no = (tags.get("discnumber") or "").split("/")[0].strip()
        info.genre = (tags.get("genre") or "").strip()
        info.subgenre = (tags.get("subgenre") or "").strip()

        title, artist, track_no = parse_track_name(path.stem, info.artist)
        if not info.title:
            info.title = clean_name(title)
        if not info.artist:
            info.artist = clean_name(artist)
        if not info.track_no:
            info.track_no = track_no
        infos.append(info)

    plan.tracks = infos

    # ---- album-level identity ------------------------------------------------
    try:
        rel = root.relative_to(base)
    except ValueError:
        rel = Path(".")
    top = rel.parts[0] if rel.parts else ""
    folder_name = root.name
    album_artist_tag = next((t.albumartist for t in infos if t.albumartist), "")
    album_tag = next((t.album for t in infos if t.album), "")

    year = next((t.year for t in infos if t.year), "")
    if not year:
        m = YEAR_PREFIX_RE.match(folder_name) or YEAR_PAREN_RE.search(folder_name)
        if m:
            year = m.group(1)
    plan.year = year

    artist_hint = (
        album_artist_tag
        or (infos[0].artist if infos and len({norm(t.artist) for t in infos if t.artist}) == 1 else "")
        or clean_name(folder_artist(root, base))
        or (infos[0].artist if infos else "")
    )
    folder_album = YEAR_PREFIX_RE.sub("", folder_name)
    if disc:
        folder_album = DISC_RE.sub("", folder_album).strip(" -_[]()")
        # Some rips write the disc number into the album title ("… (1)") as
        # well as the disc tag. Treat those two discs as one album.
        if album_tag:
            album_tag = re.sub(r"\s*\(\s*\d+\s*\)\s*$", "", album_tag)
    album = clean_album(album_tag or folder_album, artist_hint)
    plan.album = album or folder_name

    distinct_artists = {norm(t.artist) for t in infos if t.artist}
    common_artist = infos[0].artist if infos and len(distinct_artists) == 1 else ""
    looks_va = bool(re.match(r"(?i)^(va|v\.a\.|various)", clean_name(folder_name)))
    under_compilations = top.lower() == "compilations"
    tagged_va = "various" in album_artist_tag.casefold()

    if (under_compilations or looks_va or tagged_va
            or norm(folder_artist(root, base)) in COMPILATION_ARTISTS):
        plan.is_compilation = True
    elif not album_artist_tag and len(infos) >= 4 and len(distinct_artists) >= max(4, int(len(infos) * 0.6)):
        plan.is_compilation = True
        plan.notes.append("probable compilation (many artists, no albumartist)")

    if plan.is_compilation:
        plan.albumartist = "Various Artists"
    elif album_artist_tag:
        plan.albumartist = aliases.get(norm(album_artist_tag), album_artist_tag)
    else:
        candidate = common_artist or clean_name(folder_artist(root, base)) or (
            infos[0].artist if infos else ""
        )
        plan.albumartist = aliases.get(norm(candidate), candidate) or "Unknown Artist"
        if len(distinct_artists) > 1:
            plan.notes.append(f"{len(distinct_artists)} distinct track artists")

    # Some compilations tag every track with the album name and put
    # "Title - Artist" in the title. Recover the real track artist.
    suspect_names = {norm(x) for x in (album_tag, album_artist_tag, "Various Artists") if x}
    for info in infos:
        if not info.artist or norm(info.artist) in suspect_names:
            match = re.match(r"^(.+?)\s+-\s+([^-]+)$", info.title or "")
            if match:
                info.title, info.artist = match.group(1).strip(), match.group(2).strip()
                plan.notes.append("track artist recovered from title")

    for info in infos:
        if info.artist:
            info.artist = aliases.get(norm(info.artist), info.artist)

    # ---- genre: track tag -> album majority -> artist majority --------------
    mapped: list[dict] = []
    for info in infos:
        target = genres.get(norm(info.genre)) if info.genre else None
        mapped.append(target or {})

    hint = album_genres.get(norm(plan.album))
    if hint and hint.get("genre"):
        for index, target in enumerate(mapped):
            if not target.get("genre"):
                mapped[index] = hint
    known = [m["genre"] for m in mapped if m.get("genre")]
    album_genre = Counter(known).most_common(1)[0][0] if known else ""
    for info, target in zip(infos, mapped):
        if target.get("genre"):
            info.genre = target["genre"]
            info.subgenre = target.get("subgenre") or ""
        elif album_genre:
            info.genre = album_genre
            info.subgenre = ""
        else:
            info.genre = ""
            info.subgenre = ""
    plan.genre = album_genre

    # ---- per-track identity -------------------------------------------------
    # A folder holding unrelated tracks with their own album tags (e.g. a
    # "New Shit" dumping ground) must not be flattened into one album.
    album_tags = {norm(t.album) for t in infos if t.album}
    mixed = len(album_tags) > 1
    if mixed:
        plan.notes.append(f"mixed folder: {len(album_tags)} distinct albums, per-track tagging")
        for info in infos:
            info.proposed_album = info.album or plan.album
            if plan.is_compilation:
                info.proposed_albumartist = "Various Artists"
            else:
                own = info.albumartist or info.artist or plan.albumartist
                info.proposed_albumartist = aliases.get(norm(own), own)
            info.proposed_year = info.year or plan.year
    else:
        for info in infos:
            info.proposed_album = plan.album
            info.proposed_albumartist = plan.albumartist
            info.proposed_year = plan.year
    return plan


def walk_album_folders(root: Path) -> list[tuple[Path, list[Path]]]:
    groups: dict[Path, list[Path]] = defaultdict(list)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if is_audio(path):
                groups[Path(dirpath)].append(path)
    return sorted(groups.items())


def _same(key: str, old: str, new: str) -> bool:
    """Compare proposed values without churning on '1/12' vs '1' styles."""
    old = (old or "").strip()
    if key in {"tracknumber", "discnumber"}:
        return old.split("/")[0].strip() == new
    if key == "date":
        return old[:4] == new
    return old == new


def changes_for(plan: AlbumPlan) -> list[dict]:
    rows = []
    for info in plan.tracks:
        proposed = {
            "title": info.title,
            "artist": info.artist,
            "album": info.proposed_album,
            "albumartist": info.proposed_albumartist,
            "date": info.proposed_year,
            "tracknumber": info.track_no,
            "discnumber": info.disc_no or plan.disc,
            "genre": info.genre,
            "subgenre": info.subgenre,
        }
        changed = {
            key: value
            for key, value in proposed.items()
            if value and not _same(key, info.tags.get(key, ""), value)
        }
        if changed:
            rows.append({"path": info.path, "changed": changed, "old": info.tags})
    return rows


def write_id3_subgenre(path: Path, value: str) -> None:
    from mutagen.id3 import TXXX
    audio = File(path)
    if audio is None or not hasattr(audio, "tags"):
        return
    if audio.tags is None:
        return
    audio.tags.delall("TXXX:SUBGENRE")
    audio.tags.add(TXXX(encoding=3, desc="SUBGENRE", text=[value]))
    audio.save()


def write_mp4_subgenre(path: Path, value: str) -> None:
    from mutagen.mp4 import MP4FreeForm
    audio = File(path)
    if audio is None or not hasattr(audio, "tags"):
        return
    audio.tags["----:com.apple.iTunes:SUBGENRE"] = [MP4FreeForm(value.encode("utf-8"))]
    audio.save()


def write_vorbis_subgenre(path: Path, value: str) -> None:
    audio = File(path)
    if audio is None or not hasattr(audio, "tags"):
        return
    audio["SUBGENRE"] = [value]
    audio.save()


def apply_changes(rows: list[dict], manifest) -> tuple[int, list[str]]:
    written = 0
    errors = []
    for row in rows:
        path: Path = row["path"]
        try:
            audio = File(path, easy=True)
            if audio is None:
                errors.append(f"unreadable: {path}")
                continue
            for key, value in row["changed"].items():
                if key == "subgenre":
                    continue
                audio[key] = [value]
            audio.save()
            if row["changed"].get("subgenre"):
                suffix = path.suffix.lower()
                if suffix == ".mp3":
                    write_id3_subgenre(path, row["changed"]["subgenre"])
                elif suffix in {".m4a", ".m4b", ".mp4"}:
                    write_mp4_subgenre(path, row["changed"]["subgenre"])
                elif suffix in {".flac", ".ogg", ".oga", ".opus"}:
                    write_vorbis_subgenre(path, row["changed"]["subgenre"])
            manifest.write(json.dumps({
                "path": str(path),
                "old": row["old"],
                "new": row["changed"],
            }, ensure_ascii=False) + "\n")
            written += 1
        except Exception as exc:
            errors.append(f"{path}: {exc}")
    return written, errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=MUSIC_ROOT)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    aliases, genres, album_genres = load_maps()
    print(f"# aliases: {len(aliases)}  genre mappings: {len(genres)}", file=sys.stderr)

    groups = walk_album_folders(args.root)
    if args.only:
        needle = norm(args.only)
        groups = [(d, f) for d, f in groups if needle in norm(d.name) or needle in norm(str(d.relative_to(args.root)))]
    if args.limit:
        groups = groups[: args.limit]

    plans = [build_plan(dirpath, files, aliases, genres, album_genres) for dirpath, files in groups]

    # Tracks still without a genre inherit the artist's dominant genre.
    artist_genres: dict[str, Counter] = defaultdict(Counter)
    for plan in plans:
        for info in plan.tracks:
            if info.genre:
                key = norm(info.proposed_albumartist if info.proposed_albumartist != "Various Artists" else info.artist)
                artist_genres[key][info.genre] += 1
    for plan in plans:
        for info in plan.tracks:
            if not info.genre:
                key = norm(info.proposed_albumartist if info.proposed_albumartist != "Various Artists" else info.artist)
                counter = artist_genres.get(key)
                if counter:
                    info.genre = counter.most_common(1)[0][0]

    report_dir = BACKUP_ROOT / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = date.today().isoformat()
    csv_path = report_dir / f"tag-proposals-{stamp}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["album_root", "compilation", "albumartist", "album", "year",
                         "tracks", "genre", "subgenre", "changes", "notes"])
        all_rows = []
        for plan in plans:
            rows = changes_for(plan)
            all_rows.extend(rows)
            writer.writerow([
                str(plan.root.relative_to(args.root)), int(plan.is_compilation),
                plan.albumartist, plan.album, plan.year, len(plan.tracks),
                plan.genre, plan.subgenre, len(rows), "; ".join(plan.notes),
            ])

    summary = {
        "album_folders": len(plans),
        "files": sum(len(p.tracks) for p in plans),
        "files_with_changes": len(all_rows),
        "changes_by_field": dict(Counter(k for r in all_rows for k in r["changed"])),
        "compilations": sum(1 for p in plans if p.is_compilation),
        "no_albumartist_tag": sum(1 for p in plans for t in p.tracks if not t.tags.get("albumartist")),
        "genre_unmapped": sum(1 for p in plans for t in p.tracks if not t.genre),
        "report": str(csv_path),
        "applied": False,
    }

    if args.apply and all_rows:
        manifest_path = BACKUP_ROOT / f"tags-apply-{stamp}.jsonl"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        with manifest_path.open("w", encoding="utf-8") as manifest:
            written, errors = apply_changes(all_rows, manifest)
        summary.update(applied=True, written=written, errors=errors[:50], manifest=str(manifest_path))

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
