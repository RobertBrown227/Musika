"""Build a ``musika-sync/1`` manifest for a device.

The manifest is a pure function of the library state and the selection, apart
from ``generated_at``. Only selected tracks are hashed. Streams, radio,
missing files and unsupported or empty files are left out and listed under
``excluded``; a missing cover or lyrics never fails a track.
"""

from __future__ import annotations

import json
import os
import stat
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .. import APP_NAME, APP_VERSION
from ..models import Track
from . import SyncCancelled
from .hashes import hash_for_track, sha256_file
from .selection import Selection, select_tracks

SCHEMA = "musika-sync/1"

# Keep in step with scanner.AUDIO_EXTENSIONS; importing the scanner would pull
# mutagen and GLib into every headless sync operation.
AUDIO_EXTENSIONS = {
    ".mp3",
    ".m4a",
    ".m4b",
    ".mp4",
    ".flac",
    ".ogg",
    ".oga",
    ".opus",
    ".wav",
    ".wave",
    ".wma",
    ".aac",
    ".aiff",
    ".aif",
    ".ape",
    ".wv",
}


def _check_cancel(cancel: Optional[threading.Event]) -> None:
    if cancel is not None and cancel.is_set():
        raise SyncCancelled("sync cancelled")


def _clean_component(value: object, fallback: str) -> str:
    text = str(value or "")
    text = text.replace("\x00", "").replace("/", "-").replace("\\", "-")
    text = "".join(ch for ch in text if ch >= " " and ch != "\x7f").strip()
    text = text.strip(".")
    if not text or text in (".", ".."):
        return fallback
    return text


def _extension(path: Optional[str]) -> str:
    suffix = os.path.splitext(path or "")[1].lower()
    if not suffix:
        return ""
    body = suffix[1:]
    if 1 <= len(body) <= 8 and body.isalnum():
        return suffix
    return ""


def _display_path(track: Track, album_artist: str) -> str:
    """Build a safe, relative, metadata-based path for display only."""
    artist = _clean_component(album_artist or track.artist, "Unknown Artist")
    album = _clean_component(track.album, "Unknown Album")
    if track.year:
        album_dir = f"{int(track.year)} - {album}"
    else:
        album_dir = album

    title = _clean_component(track.title or Path(track.path or "").stem, "Unknown Track")
    if track.track_no is not None:
        try:
            stem = f"{int(track.track_no):02d} - {title}"
        except (TypeError, ValueError):
            stem = title
    else:
        stem = title

    parts = [artist, album_dir]
    if track.disc_no is not None:
        try:
            if int(track.disc_no) > 1:
                parts.append(f"Disc {int(track.disc_no)}")
        except (TypeError, ValueError):
            pass
    parts.append(stem + _extension(track.path))
    return "/".join(parts)


def _unique_path(path: str, used: set[str]) -> str:
    if path not in used:
        used.add(path)
        return path
    stem, dot, suffix = path.rpartition(".")
    if not dot:
        stem, suffix = path, ""
    counter = 2
    while True:
        candidate = f"{stem} ({counter})" + (f".{suffix}" if suffix else "")
        if candidate not in used:
            used.add(candidate)
            return candidate
        counter += 1


def _album_artists(db) -> dict[int, str]:
    artists: dict[int, str] = {}
    try:
        albums = db.albums()
    except Exception:
        return artists
    for album in albums:
        if album.artist:
            artists[int(album.id)] = album.artist
    return artists


def _curation_timestamps(db, ids: list[int]) -> dict[int, float]:
    """Read per-track curation times without adding a Database method.

    T1.1 owns ``db.py``; the manifest needs a read-only column it does not
    expose on ``Track`` yet. Access stays inside the database lock.
    """
    if not ids:
        return {}
    placeholders = ",".join("?" for _ in ids)
    try:
        with db._lock:  # noqa: SLF001 - read-only, guarded by the DB lock
            rows = db._conn.execute(
                f"SELECT id, curation_updated_at FROM tracks WHERE id IN ({placeholders})",
                tuple(ids),
            ).fetchall()
    except Exception:
        return {}
    values: dict[int, float] = {}
    for row in rows:
        try:
            values[int(row[0])] = float(row[1] or 0.0)
        except (TypeError, ValueError, IndexError):
            continue
    return values


def _lrc_text(lines) -> str:
    out = []
    for line in lines:
        if line.time is None:
            continue
        seconds = max(0.0, float(line.time))
        minutes = int(seconds // 60)
        remainder = seconds - minutes * 60
        out.append(f"[{minutes:02d}:{remainder:05.2f}]{line.text}")
    return "\n".join(out) + ("\n" if out else "")


def _lyrics_payload(
    db, track: Track, cache: Optional[dict[str, tuple[int, int, str]]] = None
) -> Optional[dict]:
    """Lyrics for *track*, from a sidecar file, the embedded tags, or lrclib.

    Reading embedded tags means opening the audio file with mutagen, which is
    the expensive part of a manifest for a large library. The result is cached
    in ``sync_lyrics`` by ``(mtime, size)`` so a file is only parsed once.
    """
    path = track.path or ""
    real = os.path.realpath(path) if path else ""
    info = None
    if real:
        try:
            info = os.stat(real)
        except OSError:
            info = None
    if cache is not None and info is not None:
        hit = cache.get(real)
        if (
            hit is not None
            and int(hit[0]) == int(info.st_mtime_ns)
            and int(hit[1]) == int(info.st_size)
        ):
            return json.loads(hit[2]) if hit[2] else None

    payload = _compute_lyrics_payload(track)
    if cache is not None and info is not None:
        text = json.dumps(payload) if payload else ""
        db.set_sync_lyric(real, int(info.st_mtime_ns), int(info.st_size), text)
        cache[real] = (int(info.st_mtime_ns), int(info.st_size), text)
    return payload


def _compute_lyrics_payload(track: Track) -> Optional[dict]:
    try:
        from ..lyrics import load_lyrics

        local = load_lyrics(track.path)
    except Exception:
        local = None
    if local:
        lines = list(local.lines)
        synced = _lrc_text(lines) if local.synced else ""
        plain = "\n".join(line.text for line in lines)
        if synced or plain:
            return {
                "synced": synced,
                "plain": plain,
                "source": local.source or "lrc",
            }

    try:
        from ..lrclib import load_cache

        record = load_cache(track)
    except Exception:
        record = None
    if record is not None:
        synced = record.synced_lyrics or ""
        plain = record.plain_lyrics or ""
        if synced or plain:
            return {"synced": synced, "plain": plain, "source": "lrclib"}
    return None


def _exclusion(track: Track, album_artists: dict[int, str], reason: str) -> dict:
    album_artist = album_artists.get(int(track.album_id or 0)) or track.artist or ""
    return {"path": _display_path(track, album_artist), "reason": reason}


def _classify(track: Track, album_artists: dict[int, str]) -> Optional[dict]:
    """Return an exclusion entry when the track cannot be synced."""
    if track.is_stream:
        return _exclusion(track, album_artists, "stream")
    if track.is_radio:
        return _exclusion(track, album_artists, "radio")

    path = track.path or ""
    if not path:
        return _exclusion(track, album_artists, "missing")
    real = os.path.realpath(path)
    try:
        info = os.stat(real)
    except OSError:
        return _exclusion(track, album_artists, "missing")
    if not stat.S_ISREG(info.st_mode):
        return _exclusion(track, album_artists, "unsupported")
    if _extension(path) not in AUDIO_EXTENSIONS:
        return _exclusion(track, album_artists, "unsupported")
    if info.st_size <= 0:
        return _exclusion(track, album_artists, "zero_size")
    return None


def _track_payload(
    db,
    track: Track,
    album_artists: dict[int, str],
    curation: dict[int, float],
    *,
    include_art: bool,
    include_lyrics: bool,
    cancel: Optional[threading.Event],
    art_hashes: dict[str, Optional[str]],
    lyrics_cache: Optional[dict[str, tuple[int, int, str]]] = None,
) -> dict:
    album_artist = album_artists.get(int(track.album_id or 0)) or track.artist or ""
    album_artist = album_artist or "Unknown Artist"

    digest = hash_for_track(db, track.path, cancel=cancel)
    info = os.stat(os.path.realpath(track.path))

    payload = {
        "id": int(track.id),
        "sha256": digest,
        "size": int(info.st_size),
        "path": _display_path(track, album_artist),
        "title": track.title or Path(track.path).stem or "Unknown Track",
        "artist": track.artist or "Unknown Artist",
        "album": track.album or "Unknown Album",
        "album_artist": album_artist,
        "track_no": int(track.track_no) if track.track_no is not None else None,
        "disc_no": int(track.disc_no) if track.disc_no is not None else None,
        "year": int(track.year) if track.year is not None else None,
        "genre": track.genre or "",
        "duration": max(0.0, float(track.duration or 0.0)),
        "rating": max(0, min(5, int(track.rating or 0))),
        "favorite": bool(track.favorite),
        "curation_updated_at": float(curation.get(int(track.id), 0.0)),
    }

    if include_art and track.art_path:
        art_path = os.path.realpath(track.art_path)
        if art_path not in art_hashes:
            try:
                art_hashes[art_path] = sha256_file(art_path, cancel=cancel)
            except SyncCancelled:
                raise
            except OSError:
                art_hashes[art_path] = None
        art_digest = art_hashes[art_path]
        if art_digest:
            payload["art_sha256"] = art_digest

    if include_lyrics:
        lyrics = _lyrics_payload(db, track, lyrics_cache)
        if lyrics:
            payload["lyrics"] = lyrics

    return payload


def _playlists(db, track_hashes: dict[int, str]) -> list[dict]:
    playlists = []
    used_names: set[str] = set()
    for playlist in db.playlists():
        name = (playlist.name or "").strip() or "Playlist"
        if name in used_names:
            counter = 2
            while f"{name} ({counter})" in used_names:
                counter += 1
            name = f"{name} ({counter})"
        used_names.add(name)

        hashes = []
        for track in db.playlist_tracks(playlist.id):
            digest = track_hashes.get(int(track.id))
            if digest:
                hashes.append(digest)
        # Smart rules are evaluated here, once; the phone receives a static
        # snapshot and never sees the rules. The wire payload always says
        # smart: false, whether or not the desktop playlist is smart.
        playlists.append({"name": name, "smart": False, "hashes": hashes})
    return playlists


def _artist_images(
    db,
    included: list[dict],
    art_hashes: dict[str, Optional[str]],
    *,
    cancel: Optional[threading.Event] = None,
) -> list[dict]:
    """Portraits for every artist named in the manifest.

    The phone shows artist photos as page headers and in the artist grid, so
    they travel with the manifest like album art. Only artists with a cached
    portrait are listed; the rest fall back to a monogram on the phone.
    """
    names: set[str] = set()
    for payload in included:
        for key in ("artist", "album_artist"):
            value = str(payload.get(key) or "").strip()
            if value and value != "Unknown Artist":
                names.add(value)
    if not names:
        return []

    try:
        rows = db.artists()
    except Exception:
        return []

    entries: list[dict] = []
    for artist in rows:
        name = str(getattr(artist, "name", "") or "").strip()
        path = getattr(artist, "image_path", None)
        if not name or name not in names or not path:
            continue
        _check_cancel(cancel)
        real = os.path.realpath(path)
        if real not in art_hashes:
            try:
                art_hashes[real] = sha256_file(real, cancel=cancel)
            except SyncCancelled:
                raise
            except OSError:
                art_hashes[real] = None
        digest = art_hashes[real]
        if not digest:
            continue
        try:
            size = int(os.stat(real).st_size)
        except OSError:
            continue
        entries.append({
            "name": name,
            "art_sha256": digest,
            "size": size,
            "file": os.path.basename(real),
        })
    entries.sort(key=lambda item: (item["name"].casefold(), item["name"]))
    return entries


def build_manifest(
    db,
    device_id: str,
    selection: Selection,
    *,
    include_art: bool = True,
    include_lyrics: bool = True,
    cancel: Optional[threading.Event] = None,
) -> dict:
    """Build the ``musika-sync/1`` payload for *device_id* and *selection*."""
    _check_cancel(cancel)
    tracks = select_tracks(db, selection)
    album_artists = _album_artists(db)
    curation = _curation_timestamps(db, [int(track.id) for track in tracks])

    included: list[dict] = []
    excluded: list[dict] = []
    used_paths: set[str] = set()
    seen_hashes: dict[str, str] = {}
    art_hashes: dict[str, Optional[str]] = {}
    lyrics_cache = db.sync_lyrics() if include_lyrics else None

    for track in tracks:
        _check_cancel(cancel)
        exclusion = _classify(track, album_artists)
        if exclusion is not None:
            excluded.append(exclusion)
            continue
        try:
            payload = _track_payload(
                db,
                track,
                album_artists,
                curation,
                include_art=include_art,
                include_lyrics=include_lyrics,
                cancel=cancel,
                art_hashes=art_hashes,
                lyrics_cache=lyrics_cache,
            )
        except SyncCancelled:
            raise
        except OSError:
            excluded.append(_exclusion(track, album_artists, "unreadable"))
            continue

        digest = payload["sha256"]
        if digest in seen_hashes:
            # Tracks are identified by content. Keep the first in stable order
            # and skip the duplicate rather than sending the same bytes twice.
            # `duplicate` is not one of the pinned exclusion reasons, so this
            # is not an error report entry.
            continue

        payload["path"] = _unique_path(payload["path"], used_paths)
        seen_hashes[digest] = payload["path"]
        included.append(payload)

    included.sort(key=lambda item: (item["path"].casefold(), item["path"], item["id"]))
    excluded.sort(key=lambda item: (item["path"].casefold(), item["path"], item["reason"]))

    counts: dict[str, int] = {}
    for entry in excluded:
        counts[entry["reason"]] = counts.get(entry["reason"], 0) + 1

    track_hashes = {int(item["id"]): item["sha256"] for item in included}

    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "device_id": device_id,
        "library": {"name": APP_NAME, "version": APP_VERSION},
        "settings": {
            "include_lyrics": bool(include_lyrics),
            "include_art": bool(include_art),
            "remove_missing": True,
        },
        "tracks": included,
        "artists": _artist_images(db, included, art_hashes, cancel=cancel)
        if include_art
        else [],
        "playlists": _playlists(db, track_hashes),
        "excluded": excluded,
        "exclusions": {
            "total": len(excluded),
            "by_reason": {key: counts[key] for key in sorted(counts)},
        },
    }


def warm_hash_cache(db, *, cancel: Optional[threading.Event] = None) -> int:
    """Hash every syncable track so the first manifest does not pay for it.

    The digest cache makes this a one-off per file until it changes on disk.
    The desktop runs it on a background thread when the sync server starts, so
    a phone asking for a manifest straight after pairing is not left waiting on
    hours of hashing (or a read timeout). Returns the number hashed.
    """
    tracks = select_tracks(db, Selection(all_tracks=True))
    album_artists = _album_artists(db)
    hashed = 0
    for track in tracks:
        _check_cancel(cancel)
        if _classify(track, album_artists) is not None:
            continue
        try:
            hash_for_track(db, track.path, cancel=cancel)
        except SyncCancelled:
            raise
        except (OSError, ValueError):
            continue
        hashed += 1
    return hashed
