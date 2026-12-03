#!/usr/bin/env python3
"""Import an album folder into the Musika library, safely and reversibly.

    python3 tools/library/ingest.py ~/Downloads/Album            # dry run
    python3 tools/library/ingest.py ~/Downloads/Album --apply    # do it
    python3 tools/library/ingest.py --rollback ~/Music-backup/ingest/<batch>

The pipeline is deliberately conservative:

  * preview first, write only with ``--apply``;
  * tags come from the files and the folder tree, with a MusicBrainz release
    match only when the local tags cannot identify the release;
  * the existing ``tags.py`` proposal rules decide the tag fixes, and every
    write is logged with the old values before it happens;
  * files are moved with a destination temp file so a failed copy never
    destroys the source;
  * duplicate or review-needed files are left in the source or quarantined,
    never deleted;
  * empty source folders are pruned only after the audio has moved.

Layout and naming are the library's existing rules::

    <Artist>/<Year> - <Album>/[Disc N/]NN - <Title>.<ext>
    Compilations/<Year> - <Album>/[Disc N/]NN - <Artist> - <Title>.<ext>

Nothing here reads or writes the Musika database directly; the final scan is
delegated to the app or ``rescan.py``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Iterable

from mutagen import File

from common import BACKUP_ROOT, MUSIC_ROOT, is_audio
from organise import Move, copy_album_extras, plan_moves, resolve_collisions
from tags import (
    AlbumPlan,
    TrackInfo,
    apply_changes,
    build_plan,
    changes_for,
    easy_tags,
    load_maps,
    norm,
    walk_album_folders,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

WRITABLE_EXTENSIONS = {
    ".mp3", ".flac", ".m4a", ".m4b", ".mp4", ".ogg", ".oga", ".opus",
}
COVER_STEMS = ("cover", "folder", "front", "album", "albumart", "artwork")
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
JUNK_DIRS = {"__MACOSX", "$RECYCLE.BIN", "System Volume Information"}

DEFAULT_THRESHOLD = 0.82
MATCH_MARGIN = 0.06
MB_ROOT = "https://musicbrainz.org/ws/2"
CAA_ROOT = "https://coverartarchive.org"
USER_AGENT = "musikaIngest/1.0 (Musika local library tool)"
REQUEST_INTERVAL = 1.1

_last_request = 0.0


# --------------------------------------------------------------------- helpers


def log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _atomic_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _write_jsonl(handle, record: dict) -> None:
    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    handle.flush()
    os.fsync(handle.fileno())


def _fsync_dir(path: Path) -> None:
    try:
        handle = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


def _quick_hash(path: Path) -> str:
    digest = hashlib.blake2b(digest_size=16)
    with path.open("rb") as handle:
        digest.update(handle.read(512 * 1024))
        try:
            handle.seek(-512 * 1024, 2)
            digest.update(handle.read())
        except OSError:
            pass
    return digest.hexdigest()


def _move_file(src: Path, dst: Path) -> None:
    """Move without ever destroying the source before the destination is whole."""
    if dst.exists():
        raise FileExistsError(str(dst))
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        same_device = src.stat().st_dev == dst.parent.stat().st_dev
    except OSError:
        same_device = False
    if same_device:
        os.replace(src, dst)
    else:
        tmp = dst.with_name(f".{dst.name}.musika-ingest-{os.getpid()}")
        try:
            shutil.copy2(src, tmp)
            with open(tmp, "rb+") as handle:
                os.fsync(handle.fileno())
            os.replace(tmp, dst)
            src.unlink()
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
    _fsync_dir(dst.parent)


def _has_art(folder: Path) -> bool:
    try:
        names = {entry.name.casefold() for entry in folder.iterdir()}
    except OSError:
        return False
    return any(
        (stem + extension) in names
        for stem in COVER_STEMS
        for extension in IMAGE_EXTENSIONS
    )


def _write_cover(folder: Path, data: bytes) -> Path | None:
    """Write cover.jpg/png only when the folder has no art yet."""
    if _has_art(folder):
        return None
    extension = ".png" if data.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg"
    target = folder / f"cover{extension}"
    tmp = folder / f".cover-{os.getpid()}{extension}.tmp"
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
    _fsync_dir(folder)
    return target


def _raw_tags(path: Path) -> dict[str, Any]:
    try:
        audio = File(path)
    except Exception:
        return {}
    if audio is None or getattr(audio, "tags", None) is None:
        return {}
    out: dict[str, Any] = {}
    for key, value in audio.tags.items():
        try:
            out[str(key)] = [str(item) for item in value] if isinstance(value, list) else str(value)
        except Exception:
            out[str(key)] = str(value)
    return out


def _similarity(left: str, right: str) -> float:
    left, right = norm(left or ""), norm(right or "")
    if not left or not right:
        return 0.0
    return SequenceMatcher(None, left, right).ratio()


def _artist_name(entity: dict) -> str:
    credits = entity.get("artist-credit") or []
    return "".join(
        str(credit.get("name") or (credit.get("artist") or {}).get("name") or "")
        + str(credit.get("joinphrase") or "")
        for credit in credits
    ).strip()


def _year(value: Any) -> str:
    match = re.match(r"(\d{4})", str(value or ""))
    return match.group(1) if match else ""


def _cache_path(kind: str, key: str) -> Path:
    digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
    return BACKUP_ROOT / "ingest-cache" / kind / digest


def _throttle() -> None:
    global _last_request
    wait = REQUEST_INTERVAL - (time.monotonic() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.monotonic()


def _http(url: str, *, cache: Path | None, refresh: bool, binary: bool) -> Any:
    if cache is not None and not refresh and cache.exists():
        try:
            data = cache.read_bytes()
            return data if binary else json.loads(data.decode("utf-8"))
        except (OSError, ValueError):
            pass

    _throttle()
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        if exc.code in (429, 503):
            time.sleep(2.0)
            _throttle()
            with urllib.request.urlopen(request, timeout=30) as response:
                data = response.read()
        else:
            raise
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(f".{cache.name}.{os.getpid()}.tmp")
        try:
            with open(tmp, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, cache)
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
    return data if binary else json.loads(data.decode("utf-8"))


def _search_releases(album: str, artist: str, *, refresh: bool) -> list[dict]:
    if not album:
        return []
    terms = [f'release:"{album.replace(chr(34), "")}"']
    if artist:
        terms.append(f'artist:"{artist.replace(chr(34), "")}"')
    query = " AND ".join(terms)
    url = f"{MB_ROOT}/release/?query={urllib.parse.quote(query)}&fmt=json&limit=8"
    key = f"search|{album}|{artist}"
    try:
        payload = _http(url, cache=_cache_path("mb", key), refresh=refresh, binary=False)
    except Exception as exc:
        log(f"  ! MusicBrainz search failed: {exc}")
        return []
    return list((payload or {}).get("releases") or [])


def _release_detail(mbid: str, *, refresh: bool) -> dict | None:
    url = (
        f"{MB_ROOT}/release/{mbid}"
        "?inc=recordings+artist-credits+release-groups+genres&fmt=json"
    )
    try:
        return _http(
            url,
            cache=_cache_path("mb-release", mbid),
            refresh=refresh,
            binary=False,
        )
    except Exception as exc:
        log(f"  ! MusicBrainz release {mbid} failed: {exc}")
        return None


def _release_genre(detail: dict) -> str:
    genres = list(detail.get("genres") or [])
    group = detail.get("release-group") or {}
    genres.extend(group.get("genres") or [])
    if not genres:
        return ""
    genres.sort(key=lambda item: int(item.get("count") or 0), reverse=True)
    return str(genres[0].get("name") or "").strip()


def _release_tracks(detail: dict) -> list[dict]:
    rows = []
    for medium in detail.get("media") or []:
        disc = int(medium.get("position") or 1)
        for track in medium.get("tracks") or []:
            number = track.get("position")
            if number is None:
                text = str(track.get("number") or "")
                number = int(text) if text.isdigit() else 0
            rows.append(
                {
                    "disc": disc,
                    "number": int(number or 0),
                    "title": str(track.get("title") or "").strip(),
                    "artist": _artist_name(track),
                }
            )
    return rows


def _count_similarity(local: int, remote: int) -> float:
    if not local or not remote:
        return 0.0
    return max(0.0, 1.0 - abs(local - remote) / max(local, remote))


def _score(job: "AlbumJob", release: dict) -> tuple[float, dict]:
    local_album = job.plan.album or job.source_dir.name
    local_artist = job.plan.albumartist
    if norm(local_artist) in ("", "unknownartist"):
        local_artist = next(
            (track.artist for track in job.plan.tracks if track.artist), ""
        )
    remote_album = str(release.get("title") or "")
    remote_artist = _artist_name(release)
    title_score = max(
        _similarity(local_album, remote_album),
        _similarity(job.source_dir.name, remote_album),
    )
    artist_score = _similarity(local_artist, remote_artist) if local_artist else 0.0
    count_score = _count_similarity(
        len(job.plan.tracks), int(release.get("track-count") or 0)
    )
    local_year = str(job.plan.year or "")[:4]
    remote_year = _year(release.get("date"))
    year_score = 0.0
    if local_year and remote_year:
        year_score = 1.0 if local_year == remote_year else (
            0.5 if abs(int(local_year) - int(remote_year)) <= 1 else 0.0
        )
    if artist_score:
        score = (
            0.50 * title_score
            + 0.30 * artist_score
            + 0.15 * count_score
            + 0.05 * year_score
        )
    else:
        score = 0.75 * title_score + 0.20 * count_score + 0.05 * year_score
    return score, {
        "title": round(title_score, 3),
        "artist": round(artist_score, 3),
        "tracks": round(count_score, 3),
        "year": round(year_score, 3),
    }


def _find_match(job: "AlbumJob", threshold: float, refresh: bool) -> tuple["Match | None", str]:
    album = job.plan.album or job.source_dir.name
    artist = job.plan.albumartist
    if norm(artist) in ("", "unknownartist"):
        artist = ""
    queries = [(album, artist)]
    if norm(album) != norm(job.source_dir.name):
        queries.append((job.source_dir.name, artist))

    candidates: list[tuple[float, dict, dict]] = []
    local_count = len(job.plan.tracks)
    for query_album, query_artist in queries:
        releases = _search_releases(query_album, query_artist, refresh=refresh)
        releases.sort(key=lambda item: int(item.get("score") or 0), reverse=True)
        # Prefer releases whose length is close; a deluxe edition with twice
        # the tracks should not win just because its title matches.
        likely = [
            release for release in releases
            if abs(int(release.get("track-count") or 0) - local_count) <= 2
        ]
        for release in (likely or releases)[:6]:
            mbid = str(release.get("id") or "")
            if not mbid or any(item[2].get("id") == mbid for item in candidates):
                continue
            detail = _release_detail(mbid, refresh=refresh)
            if not detail:
                continue
            score, parts = _score(job, release)
            candidates.append((score, parts, detail))
        if candidates:
            break

    if not candidates:
        return None, "no MusicBrainz release matched the folder or tags"

    local_year = str(job.plan.year or "")[:4]

    def detail_count(detail: dict) -> int:
        return sum(
            int(medium.get("track-count") or len(medium.get("tracks") or []))
            for medium in detail.get("media") or []
        )

    def rank(item: tuple[float, dict, dict]) -> tuple:
        score, _parts, detail = item
        year = _year(detail.get("date"))
        distance = abs(int(year) - int(local_year)) if local_year and year else 0
        return (
            -score,
            abs(detail_count(detail) - local_count),
            distance,
            year or "9999",
        )

    candidates.sort(key=rank)
    best_score, parts, detail = candidates[0]
    if best_score < threshold:
        return None, (
            f"best MusicBrainz match scored {best_score:.2f} "
            f"(threshold {threshold:.2f})"
        )
    rivals = [
        item for item in candidates[1:]
        if best_score - item[0] < MATCH_MARGIN
    ]
    best_artist = _artist_name(detail)
    best_title = str(detail.get("title") or "")
    if any(
        norm(str(item[2].get("title") or "")) != norm(best_title)
        or norm(_artist_name(item[2])) != norm(best_artist)
        for item in rivals
    ):
        return None, (
            f"MusicBrainz matches are too close ({best_score:.2f} vs "
            f"{rivals[0][0]:.2f})"
        )

    group = detail.get("release-group") or {}
    secondary = {str(item).casefold() for item in group.get("secondary-types") or []}
    match = Match(
        mbid=str(detail.get("id") or ""),
        title=str(detail.get("title") or ""),
        artist=_artist_name(detail),
        year=_year(detail.get("date")),
        score=best_score,
        track_count=len(_release_tracks(detail)),
        cover=None,
        genre=_release_genre(detail),
        compilation=(
            "compilation" in secondary
            or norm(_artist_name(detail)) == "variousartists"
            or bool(job.plan.is_compilation)
        ),
        parts=parts,
        tracks=_release_tracks(detail),
    )
    return match, ""


def _map_tracks(plan: AlbumPlan, rows: list[dict]) -> dict[int, dict]:
    """Map local TrackInfo objects (by id) to MusicBrainz track rows."""
    used: set[int] = set()
    mapping: dict[int, dict] = {}
    for info in plan.tracks:
        index = None
        if str(info.track_no).isdigit():
            wanted_disc = int(info.disc_no or plan.disc or 1)
            wanted_no = int(info.track_no)
            for position, row in enumerate(rows):
                if (
                    position not in used
                    and row["disc"] == wanted_disc
                    and row["number"] == wanted_no
                ):
                    index = position
                    break
            if index is None:
                same_number = [
                    position
                    for position, row in enumerate(rows)
                    if position not in used and row["number"] == wanted_no
                ]
                if len(same_number) == 1:
                    index = same_number[0]
        if index is None and info.title:
            scored = [
                (_similarity(info.title, row["title"]), position)
                for position, row in enumerate(rows)
                if position not in used
            ]
            if scored:
                best_score, best_position = max(scored)
                if best_score >= 0.75:
                    index = best_position
        if index is None and len(rows) == len(plan.tracks) and len(used) < len(rows):
            remaining = [position for position in range(len(rows)) if position not in used]
            if remaining:
                index = remaining[0]
        if index is not None:
            used.add(index)
            mapping[id(info)] = rows[index]
    return mapping


def _apply_match(plan: AlbumPlan, match: "Match") -> None:
    if match.compilation:
        plan.is_compilation = True
        plan.albumartist = "Various Artists"
    elif match.artist:
        plan.albumartist = match.artist
    if match.title:
        plan.album = match.title
    if match.year:
        plan.year = match.year
    if match.genre and not plan.genre:
        plan.genre = match.genre

    mapping = _map_tracks(plan, match.tracks)
    for info in plan.tracks:
        info.proposed_album = plan.album
        info.proposed_albumartist = plan.albumartist
        info.proposed_year = plan.year
        row = mapping.get(id(info))
        if row is None:
            continue
        if not info.title:
            info.title = row["title"]
        if not info.artist and row["artist"]:
            info.artist = row["artist"]
        if not info.track_no and row["number"]:
            info.track_no = str(row["number"])
        if not info.disc_no and row["disc"] and len({item["disc"] for item in match.tracks}) > 1:
            info.disc_no = str(row["disc"])
        if match.genre and not info.genre:
            info.genre = match.genre


def _needs_online(plan: AlbumPlan) -> bool:
    if any("mixed folder" in note for note in plan.notes):
        return False
    tagged_artist = any(
        track.artist and norm(track.artist) not in ("unknownartist",)
        for track in plan.tracks
    )
    tagged_album = any(track.album for track in plan.tracks)
    if not tagged_artist or norm(plan.albumartist) in ("", "unknownartist"):
        return True
    if not tagged_album and norm(plan.album) in ("", "unknownalbum"):
        return True
    return False


# ---------------------------------------------------------------------- model


@dataclass
class Match:
    mbid: str
    title: str
    artist: str
    year: str
    score: float
    track_count: int
    genre: str = ""
    compilation: bool = False
    parts: dict = field(default_factory=dict)
    tracks: list[dict] = field(default_factory=list)
    cover: bytes | None = None


@dataclass
class AlbumJob:
    plan: AlbumPlan
    source_dir: Path
    status: str = "ready"
    reason: str = ""
    match: Match | None = None
    changes: list[dict] = field(default_factory=list)
    moves: list[Move] = field(default_factory=list)
    duplicates: list[Move] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


# ------------------------------------------------------------------ discovery


def _discover(source: Path, *, online: bool, threshold: float, refresh: bool,
              limit: int = 0, album_renames: dict[str, str] | None = None) -> tuple[list[AlbumJob], dict]:
    aliases, genres, album_genres = load_maps()
    groups = []
    for dirpath, dirnames, filenames in os.walk(source):
        dirnames[:] = sorted(
            name for name in dirnames
            if not name.startswith(".") and name not in JUNK_DIRS
        )
        files = [
            Path(dirpath) / name for name in sorted(filenames)
            if is_audio(Path(dirpath) / name)
        ]
        if files:
            groups.append((Path(dirpath), files))
    if limit:
        groups = groups[:limit]

    jobs: list[AlbumJob] = []
    stats = {"files": 0, "read_only": 0, "online_checked": 0, "online_matched": 0}
    for source_dir, files in groups:
        plan = build_plan(
            source_dir, files, aliases, genres, album_genres, music_root=source
        )
        renamed = (album_renames or {}).get(norm(plan.album))
        if renamed:
            plan.album = renamed
            if not any("mixed folder" in note for note in plan.notes):
                for track in plan.tracks:
                    track.proposed_album = renamed
        job = AlbumJob(plan=plan, source_dir=source_dir)
        stats["files"] += len(files)
        stats["read_only"] += sum(
            1 for path in files if path.suffix.lower() not in WRITABLE_EXTENSIONS
        )
        if _needs_online(plan):
            if not online:
                job.status = "review"
                job.reason = "tags are incomplete and online matching is disabled"
            else:
                stats["online_checked"] += 1
                log(f"  ? matching {source_dir.relative_to(source)}")
                match, reason = _find_match(job, threshold, refresh)
                if match is None:
                    job.status = "review"
                    job.reason = reason
                else:
                    _apply_match(plan, match)
                    job.match = match
                    stats["online_matched"] += 1
                    log(
                        f"    → {match.artist} — {match.title} "
                        f"({match.year or 'no year'}, {match.score:.2f})"
                    )
        job.changes = [
            row for row in changes_for(plan)
            if row["path"].suffix.lower() in WRITABLE_EXTENSIONS
        ]
        jobs.append(job)
    return jobs, stats


def _same_content(left: Path, right: Path) -> bool:
    try:
        if left.stat().st_size != right.stat().st_size:
            return False
        return _quick_hash(left) == _quick_hash(right)
    except OSError:
        return False


def _resolve_duplicates(
    accepted: list[Move], duplicates: list[Move]
) -> tuple[list[Move], list[Move]]:
    """Only quarantine true duplicates; give same-size strangers a new name."""
    by_dst = {move.dst: move for move in accepted}
    used = {move.dst for move in accepted}
    kept: list[Move] = []
    for move in duplicates:
        original = by_dst.get(move.dst)
        same = False
        if original is not None:
            same = _same_content(move.src, original.src)
        elif move.dst.exists():
            same = _same_content(move.src, move.dst)
        if same:
            kept.append(move)
            continue
        stem, suffix = move.dst.stem, move.dst.suffix
        number = 2
        while True:
            candidate = move.dst.with_name(f"{stem} ({number}){suffix}")
            if candidate not in used and not candidate.exists():
                break
            number += 1
        move.dst = candidate
        used.add(candidate)
        accepted.append(move)
    return accepted, kept


def _plan_moves(jobs: list[AlbumJob], dest: Path) -> tuple[list[Move], list[Move]]:
    ready = [job.plan for job in jobs if job.status == "ready"]
    if not ready:
        return [], []
    moves, _ = plan_moves(dest, ready)
    accepted, duplicates = resolve_collisions(moves)
    accepted, duplicates = _resolve_duplicates(accepted, duplicates)
    by_path = {move.src: move for move in accepted}
    duplicate_by_path = {move.src: move for move in duplicates}
    for job in jobs:
        job.moves = [
            move for path, move in by_path.items()
            if path.parent == job.source_dir
        ]
        job.duplicates = [
            move for path, move in duplicate_by_path.items()
            if path.parent == job.source_dir
        ]
    return accepted, duplicates


def _review_payload(jobs: Iterable[AlbumJob], source: Path) -> list[dict]:
    rows = []
    for job in jobs:
        if job.status == "ready":
            continue
        rows.append(
            {
                "source": str(job.source_dir.relative_to(source)),
                "album": job.plan.album,
                "artist": job.plan.albumartist,
                "files": len(job.plan.tracks),
                "reason": job.reason,
            }
        )
    return rows


def _job_payload(job: AlbumJob, source: Path) -> dict:
    payload = {
        "source": str(job.source_dir.relative_to(source)),
        "album": job.plan.album,
        "artist": job.plan.albumartist,
        "year": job.plan.year,
        "compilation": job.plan.is_compilation,
        "files": len(job.plan.tracks),
        "status": job.status,
        "reason": job.reason,
        "tag_changes": len(job.changes),
        "moves": [
            {"from": str(move.src), "to": str(move.dst)} for move in job.moves
        ],
        "duplicates": [str(move.src) for move in job.duplicates],
    }
    if job.match is not None:
        payload["online"] = {
            "mbid": job.match.mbid,
            "title": job.match.title,
            "artist": job.match.artist,
            "year": job.match.year,
            "score": round(job.match.score, 3),
            "parts": job.match.parts,
        }
    if job.errors:
        payload["errors"] = job.errors
    return payload


# ----------------------------------------------------------------------- apply


def _quarantine(path: Path, source: Path, batch: Path, reason: str) -> Path | None:
    try:
        relative = path.relative_to(source)
    except ValueError:
        relative = Path(path.name)
    target = batch / "skipped" / reason / relative
    try:
        _move_file(path, target)
        return target
    except Exception as exc:
        log(f"  ! could not quarantine {path}: {exc}")
        return None


def _apply_jobs(
    jobs: list[AlbumJob],
    *,
    source: Path,
    dest: Path,
    batch: Path,
    skip_covers: bool,
) -> dict:
    batch.mkdir(parents=True, exist_ok=True)
    stats = {
        "tag_files": 0,
        "moved": 0,
        "quarantined": 0,
        "covers": 0,
        "pruned_dirs": 0,
        "errors": [],
    }
    ready = [job for job in jobs if job.status == "ready"]

    # A full tag snapshot before the first edit. The per-file old values in
    # tags.jsonl are enough to undo the changes, but this is the safety net.
    with open(batch / "source-tags.jsonl", "w", encoding="utf-8") as handle:
        for job in ready:
            for track in job.plan.tracks:
                if track.path.suffix.lower() not in WRITABLE_EXTENSIONS:
                    continue
                _write_jsonl(
                    handle,
                    {"path": str(track.path), "tags": _raw_tags(track.path)},
                )

    tag_manifest_path = batch / "tags.jsonl"
    with open(tag_manifest_path, "a", encoding="utf-8") as tag_manifest:
        for job in ready:
            if not job.changes:
                continue
            written, errors = apply_changes(job.changes, tag_manifest)
            stats["tag_files"] += written
            for error in errors:
                stats["errors"].append(f"tags: {error}")
                job.errors.append(error)

    move_manifest_path = batch / "moves.jsonl"
    with open(move_manifest_path, "a", encoding="utf-8") as move_manifest:
        for job in ready:
            src_dirs: set[Path] = set()
            for move in job.moves:
                if not move.src.exists():
                    job.errors.append(f"missing before move: {move.src}")
                    stats["errors"].append(f"missing before move: {move.src}")
                    continue
                try:
                    if move.dst.exists():
                        target = _quarantine(
                            move.src, source, batch, "duplicates"
                        )
                        if target is not None:
                            stats["quarantined"] += 1
                            job.duplicates.append(move)
                        continue
                    record = {
                        "from": str(move.src),
                        "to": str(move.dst),
                        "size": move.src.stat().st_size,
                        "hash": _quick_hash(move.src),
                    }
                    _move_file(move.src, move.dst)
                    _write_jsonl(move_manifest, record)
                    stats["moved"] += 1
                    src_dirs.add(move.src.parent)
                except Exception as exc:
                    message = f"move {move.src}: {exc}"
                    job.errors.append(message)
                    stats["errors"].append(message)

            for source_dir in src_dirs:
                album_dir = next(
                    (
                        move.album_dir for move in job.moves
                        if move.src.parent == source_dir and move.dst.exists()
                    ),
                    None,
                )
                if album_dir is not None:
                    try:
                        copy_album_extras(source_dir, album_dir)
                        if _copy_source_art(source_dir, album_dir) is not None:
                            stats["covers"] += 1
                    except Exception as exc:
                        stats["errors"].append(f"extras {source_dir}: {exc}")

            if job.match is not None and not skip_covers:
                if job.match.cover is None:
                    job.match.cover = _fetch_cover(job.match.mbid)
                if job.match.cover:
                    for album_dir in {
                        move.album_dir for move in job.moves if move.dst.exists()
                    }:
                        try:
                            if _write_cover(album_dir, job.match.cover) is not None:
                                stats["covers"] += 1
                        except Exception as exc:
                            stats["errors"].append(f"cover {album_dir}: {exc}")

    # Files whose destination already exists byte-for-byte are moved aside,
    # not deleted, so the source can still end up empty.
    for job in ready:
        for move in job.duplicates:
            if not move.src.exists():
                continue
            target = _quarantine(move.src, source, batch, "duplicates")
            if target is not None:
                stats["quarantined"] += 1

    # Anything still in the source is review material or a failed move.
    for dirpath, dirnames, filenames in os.walk(source, topdown=False):
        directory = Path(dirpath)
        if directory == source:
            continue
        try:
            if not os.listdir(directory):
                os.rmdir(directory)
                stats["pruned_dirs"] += 1
        except OSError:
            pass
    return stats


def _fetch_cover(mbid: str) -> bytes | None:
    if not mbid:
        return None
    key = mbid
    try:
        return _http(
            f"{CAA_ROOT}/release/{mbid}/front-500",
            cache=_cache_path("caa", key),
            refresh=False,
            binary=True,
        )
    except Exception as exc:
        log(f"  ! cover lookup failed for {mbid}: {exc}")
        return None


def _fetch_missing_covers(directories: Iterable[Path], dest: Path) -> dict:
    script = REPO_ROOT / "tools" / "library" / "fetch_album_art.py"
    if not script.exists():
        return {"ok": False, "error": "fetch_album_art.py not found", "fetched": 0}
    fetched = 0
    errors = []
    seen = set()
    for directory in directories:
        if directory in seen or _has_art(directory) or not directory.is_dir():
            continue
        seen.add(directory)
        try:
            result = subprocess.run(
                [
                    sys.executable, str(script),
                    "--apply",
                    "--music-dir", str(dest),
                    "--only", str(directory),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=180,
            )
            if result.returncode != 0:
                errors.append(f"{directory}: exit {result.returncode}")
            elif _has_art(directory):
                fetched += 1
        except Exception as exc:
            errors.append(f"{directory}: {exc}")
    return {"ok": not errors, "fetched": fetched, "errors": errors[:20]}


def _rescan(force: bool) -> dict:
    cli = shutil.which("musika-cli")
    if cli:
        try:
            status = subprocess.run(
                [cli, "status"], capture_output=True, text=True, timeout=15
            )
            if status.returncode == 0:
                scan = subprocess.run(
                    [cli, "scan"] + (["--force"] if force else []),
                    capture_output=True,
                    text=True,
                    timeout=900,
                )
                return {
                    "mode": "app",
                    "ok": scan.returncode == 0,
                    "output": (scan.stdout or scan.stderr).strip()[-2000:],
                    "note": "the running app was asked to scan",
                }
        except Exception as exc:
            log(f"  ! app scan failed: {exc}")

    script = REPO_ROOT / "tools" / "library" / "rescan.py"
    if not script.exists():
        return {"mode": "none", "ok": False, "error": "rescan.py not found"}
    try:
        result = subprocess.run(
            [sys.executable, str(script)] + (["--force"] if force else []),
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=3600,
        )
        lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
        payload = {}
        for line in reversed(lines):
            if line.startswith("{"):
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                break
        return {
            "mode": "rescan",
            "ok": result.returncode == 0,
            "result": payload,
            "output": (result.stderr or "")[-2000:],
        }
    except Exception as exc:
        return {"mode": "rescan", "ok": False, "error": str(exc)}


# -------------------------------------------------------------------- rollback


def _find_front_art(root: Path) -> Path | None:
    """Find the best front-cover image in an album source tree."""
    candidates: list[tuple[int, Path]] = []
    preferred = {"cover", "folder", "front", "album", "albumart", "artwork"}
    ignored = ("back", "cd", "inside", "disc", "label", "spectr", "безымян")
    try:
        paths = [path for path in root.rglob("*") if path.is_file()]
    except OSError:
        return None
    for path in paths:
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        stem = path.stem.casefold()
        if any(word in stem for word in ignored):
            continue
        if path.stat().st_size < 5000:
            continue
        if stem in preferred:
            rank = 0 if path.parent == root else 1
            candidates.append((rank, path))
        elif "front" in stem:
            candidates.append((2, path))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (item[0], len(item[1].parts), str(item[1])))
    return candidates[0][1]


def _copy_source_art(source_dir: Path, album_dir: Path) -> Path | None:
    if _has_art(album_dir):
        return None
    source = _find_front_art(source_dir)
    if source is None and source_dir.parent != source_dir:
        source = _find_front_art(source_dir.parent)
    if source is None:
        return None
    target = album_dir / f"cover{source.suffix.lower()}"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    _fsync_dir(album_dir)
    return target


def finish_batch(batch: Path) -> dict:
    """Complete a batch after a partial apply: art, leftovers and empty dirs."""
    plan_path = batch / "plan.json"
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    source = Path(plan["source"])
    pairs: dict[Path, Path] = {}
    for album in plan.get("albums_detail") or []:
        for move in album.get("moves") or []:
            source_dir = Path(move["from"]).parent
            album_dir = Path(move["to"]).parent
            if album_dir.name.startswith("Disc "):
                album_dir = album_dir.parent
            pairs.setdefault(album_dir, source_dir)

    covers = 0
    for album_dir, source_dir in pairs.items():
        try:
            if _copy_source_art(source_dir, album_dir) is not None:
                covers += 1
        except OSError:
            continue

    leftovers = batch / "leftovers"
    moved = 0
    for dirpath, _dirnames, filenames in os.walk(source, topdown=False):
        directory = Path(dirpath)
        for name in filenames:
            path = directory / name
            relative = path.relative_to(source)
            target = leftovers / relative
            number = 2
            while target.exists():
                target = leftovers / relative.with_name(
                    f"{relative.stem} ({number}){relative.suffix}"
                )
                number += 1
            try:
                _move_file(path, target)
                moved += 1
            except OSError:
                continue
        if directory != source:
            try:
                directory.rmdir()
            except OSError:
                pass
    return {
        "batch": str(batch),
        "covers_copied": covers,
        "leftovers_moved": moved,
        "leftovers": str(leftovers),
    }


def rollback(batch: Path) -> dict:
    moves_path = batch / "moves.jsonl"
    if not moves_path.exists():
        raise ValueError(f"no moves.jsonl in {batch}")
    records = []
    for line in moves_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                records.append(json.loads(line))
            except ValueError:
                continue

    restored = skipped = missing = modified = 0
    restored_paths: set[str] = set()
    for record in reversed(records):
        src = Path(record["from"])
        dst = Path(record["to"])
        if not dst.exists():
            missing += 1
            continue
        if src.exists():
            skipped += 1
            continue
        expected = record.get("hash")
        if expected and _quick_hash(dst) != expected:
            modified += 1
            continue
        try:
            _move_file(dst, src)
            restored += 1
            restored_paths.add(str(src))
        except Exception:
            skipped += 1

    # Remove only the album folders this batch created and left empty.
    for parent in {Path(record["to"]).parent for record in records}:
        try:
            parent.rmdir()
        except OSError:
            pass

    tag_restored = 0
    tag_errors = []
    tags_path = batch / "tags.jsonl"
    if tags_path.exists():
        rows = []
        for line in tags_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            path = Path(record.get("path") or "")
            if not path.exists() or str(path) not in restored_paths:
                continue
            old = record.get("old") or {}
            new = record.get("new") or {}
            changed = {key: old.get(key, "") for key in new}
            if changed:
                rows.append({"path": path, "changed": changed, "old": easy_tags(path)})
        if rows:
            with open(batch / "rollback-tags.jsonl", "w", encoding="utf-8") as handle:
                tag_restored, tag_errors = apply_changes(rows, handle)

    return {
        "batch": str(batch),
        "moves_restored": restored,
        "moves_skipped": skipped,
        "moves_missing": missing,
        "moves_modified": modified,
        "tags_restored": tag_restored,
        "tag_errors": tag_errors[:20],
    }


# ------------------------------------------------------------------------ main


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Import a folder into the Musika library (dry run by default)."
    )
    parser.add_argument("source", nargs="?", type=Path, help="folder to ingest")
    parser.add_argument(
        "--apply", action="store_true", help="write tags and move files"
    )
    parser.add_argument(
        "--dest", type=Path, default=MUSIC_ROOT, help="library root"
    )
    parser.add_argument(
        "--no-online", action="store_true", help="do not query MusicBrainz"
    )
    parser.add_argument(
        "--threshold", type=float, default=DEFAULT_THRESHOLD,
        help=f"minimum match score (default {DEFAULT_THRESHOLD})",
    )
    parser.add_argument(
        "--refresh", action="store_true", help="ignore cached MusicBrainz responses"
    )
    parser.add_argument(
        "--skip-covers", action="store_true", help="do not fetch missing covers"
    )
    parser.add_argument(
        "--no-rescan", action="store_true", help="do not scan after moving"
    )
    parser.add_argument(
        "--force-scan", action="store_true", help="re-read every file after moving"
    )
    parser.add_argument(
        "--limit", type=int, default=0, help="only the first N album folders"
    )
    parser.add_argument(
        "--rename-album", action="append", default=[], metavar="OLD=NEW",
        help="correct an album title before planning (repeatable)",
    )
    parser.add_argument(
        "--report", type=Path, default=None, help="JSON report path"
    )
    parser.add_argument(
        "--rollback", type=Path, default=None, help="reverse an ingest batch"
    )
    parser.add_argument(
        "--finish-batch", type=Path, default=None,
        help="copy source art, quarantine leftovers and prune an applied batch",
    )
    return parser


def run(args: argparse.Namespace) -> dict:
    if args.finish_batch is not None:
        return finish_batch(args.finish_batch)
    if args.rollback is not None:
        return rollback(args.rollback)
    if args.source is None:
        raise ValueError("a source folder is required")
    source = args.source.expanduser().resolve()
    dest = args.dest.expanduser().resolve()
    if not source.is_dir():
        raise ValueError(f"source folder not found: {source}")
    if not dest.is_dir():
        raise ValueError(f"library folder not found: {dest}")
    if source == dest:
        raise ValueError("source and library are the same folder")
    if source.is_relative_to(dest):
        raise ValueError("source is already inside the library; use organise.py")
    if dest.is_relative_to(source):
        raise ValueError("the library cannot be inside the source folder")

    album_renames: dict[str, str] = {}
    for spec in args.rename_album:
        if "=" not in spec:
            raise ValueError(f"--rename-album needs OLD=NEW, got {spec!r}")
        old, new = (part.strip() for part in spec.split("=", 1))
        if not old or not new:
            raise ValueError(f"--rename-album needs OLD=NEW, got {spec!r}")
        album_renames[norm(old)] = new

    jobs, discovery = _discover(
        source,
        online=not args.no_online,
        threshold=args.threshold,
        refresh=args.refresh,
        limit=args.limit,
        album_renames=album_renames,
    )
    accepted, duplicates = _plan_moves(jobs, dest)
    ready = [job for job in jobs if job.status == "ready"]

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    report_path = args.report or (
        BACKUP_ROOT / "reports" / f"ingest-{'apply' if args.apply else 'plan'}-{stamp}.json"
    )
    payload = {
        "ok": True,
        "dry_run": not args.apply,
        "source": str(source),
        "dest": str(dest),
        "albums": len(jobs),
        "files": discovery["files"],
        "read_only_files": discovery["read_only"],
        "ready": len(ready),
        "needs_review": len(jobs) - len(ready),
        "online_checked": discovery["online_checked"],
        "online_matched": discovery["online_matched"],
        "planned_moves": len(accepted),
        "planned_duplicates": len(duplicates),
        "review": _review_payload(jobs, source),
        "albums_detail": [_job_payload(job, source) for job in jobs],
    }

    if args.apply:
        batch = BACKUP_ROOT / "ingest" / f"{stamp}-{os.getpid()}"
        _atomic_json(batch / "plan.json", payload)
        stats = _apply_jobs(
            jobs,
            source=source,
            dest=dest,
            batch=batch,
            skip_covers=args.skip_covers,
        )
        payload.update(
            {
                "applied": True,
                "batch": str(batch),
                "tag_files": stats["tag_files"],
                "moved": stats["moved"],
                "quarantined": stats["quarantined"],
                "covers_written": stats["covers"],
                "pruned_dirs": stats["pruned_dirs"],
                "errors": stats["errors"][:50],
            }
        )
        if not args.skip_covers:
            cover_dirs = [
                move.album_dir
                for job in ready for move in job.moves
                if move.dst.exists()
            ]
            payload["cover_fetch"] = _fetch_missing_covers(cover_dirs, dest)
        if not args.no_rescan:
            payload["scan"] = _rescan(args.force_scan)
        # Plan details are large; keep the applied report to the outcome.
        payload.pop("albums_detail", None)
    else:
        payload["applied"] = False

    _atomic_json(report_path, payload)
    payload["report"] = str(report_path)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        payload = run(args)
    except ValueError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 2
    print(json.dumps(payload, indent=2, ensure_ascii=False))
    return 0 if payload.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
