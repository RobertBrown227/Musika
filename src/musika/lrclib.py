"""LRCLIB lookup and cache for synced lyrics.

The public API needs no key. Keep requests sequential, identify the client,
and honour retry hints; callers run :func:`fetch_for_track` on a worker.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Optional

from . import APP_VERSION
from .config import cache_dir
from .lyrics import Lyrics, parse_lrc

BASE_URL = "https://lrclib.net"
USER_AGENT = os.environ.get(
    "MUSIKA_LRCLIB_USER_AGENT",
    f"Musika/{APP_VERSION} (local music player)",
)
TIMEOUT = 12.0
CACHE_LIMIT = 256


class LrclibError(Exception):
    """A lookup failed for a reason the UI should show."""


@dataclass
class LrclibRecord:
    id: int
    track_name: str
    artist_name: str
    album_name: str
    duration: float
    instrumental: bool
    synced_lyrics: Optional[str] = None
    plain_lyrics: Optional[str] = None
    has_word_sync: bool = False


def _cache_root() -> Path:
    return cache_dir() / "lyrics"


def _norm(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _similarity(left: Any, right: Any) -> float:
    a, b = _norm(left), _norm(right)
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a, b).ratio()


def _track_key(track) -> str:
    path = getattr(track, "path", "") or ""
    if path:
        try:
            stat = os.stat(path)
        except OSError:
            pass
        else:
            return f"path|{os.path.realpath(path)}|{stat.st_mtime_ns}|{stat.st_size}"
    return "meta|{}|{}|{}|{}".format(
        _norm(getattr(track, "title", "")),
        _norm(getattr(track, "artist", "")),
        _norm(getattr(track, "album", "")),
        round(float(getattr(track, "duration", 0) or 0)),
    )


def _cache_path(track) -> Path:
    digest = hashlib.sha1(_track_key(track).encode("utf-8")).hexdigest()
    return _cache_root() / f"{digest}.json"


def _request_json(path: str, params: Optional[dict] = None):
    query = urllib.parse.urlencode(
        {key: value for key, value in (params or {}).items() if value not in (None, "")}
    )
    url = f"{BASE_URL}{path}" + (f"?{query}" if query else "")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            data = response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        if exc.code in (429, 503):
            delay = 1.0
            try:
                delay = max(0.0, min(5.0, float(exc.headers.get("Retry-After", 1))))
            except (TypeError, ValueError):
                pass
            time.sleep(delay + min(0.3, delay * 0.3))
            try:
                with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                    data = response.read()
            except urllib.error.HTTPError as retry:
                raise LrclibError(f"LRCLIB is rate-limiting requests ({retry.code})") from retry
            except OSError as retry:
                raise LrclibError(f"LRCLIB request failed: {retry}") from retry
        else:
            raise LrclibError(f"LRCLIB returned HTTP {exc.code}") from exc
    except OSError as exc:
        raise LrclibError(f"LRCLIB request failed: {exc}") from exc
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise LrclibError("LRCLIB returned an invalid response") from exc


def _record(payload: dict) -> LrclibRecord:
    return LrclibRecord(
        id=int(payload.get("id") or 0),
        track_name=str(payload.get("trackName") or payload.get("name") or ""),
        artist_name=str(payload.get("artistName") or ""),
        album_name=str(payload.get("albumName") or ""),
        duration=float(payload.get("duration") or 0.0),
        instrumental=bool(payload.get("instrumental")),
        synced_lyrics=payload.get("syncedLyrics"),
        plain_lyrics=payload.get("plainLyrics"),
        has_word_sync=bool(payload.get("hasWordSync")),
    )


def _score(record: LrclibRecord, track) -> float:
    title = _similarity(record.track_name, getattr(track, "title", ""))
    artist = _similarity(record.artist_name, getattr(track, "artist", ""))
    album = _similarity(record.album_name, getattr(track, "album", ""))
    duration = float(getattr(track, "duration", 0) or 0)
    if duration and record.duration:
        delta = abs(duration - record.duration)
        duration_score = 1.0 if delta <= 2 else max(0.0, 1.0 - delta / 30.0)
    else:
        duration_score = 0.5
    return 0.45 * title + 0.30 * artist + 0.10 * album + 0.15 * duration_score


def fetch_for_track(track) -> Optional[LrclibRecord]:
    """Return the best LRCLIB record for a local track, or None."""
    title = str(getattr(track, "title", "") or "").strip()
    artist = str(getattr(track, "artist", "") or "").strip()
    if not title or not artist:
        return None
    duration = float(getattr(track, "duration", 0) or 0)
    params = {
        "track_name": title,
        "artist_name": artist,
        "album_name": str(getattr(track, "album", "") or "").strip(),
    }
    if 1 <= duration <= 3600:
        params["duration"] = int(round(duration))
    payload = _request_json("/api/get", params)
    if isinstance(payload, dict):
        return _record(payload)

    results = _request_json(
        "/api/search",
        {
            "track_name": title,
            "artist_name": artist,
            "album_name": params["album_name"],
        },
    )
    if not isinstance(results, list) or not results:
        return None
    records = [_record(item) for item in results if isinstance(item, dict)]
    records = [record for record in records if record.id]
    if not records:
        return None
    best = max(records, key=lambda record: _score(record, track))
    return best if _score(best, track) >= 0.45 else None


def parse_track_reference(value: str | int) -> Optional[int]:
    """Accept a numeric id, an /api/get/<id> URL or an /tracks/<id> URL."""
    text = str(value or "").strip()
    match = re.search(r"(?:/tracks/|/api/get/)(\d+)", text)
    if match:
        return int(match.group(1))
    if text.isdigit():
        return int(text)
    return None


def fetch_by_id(value: str | int) -> Optional[LrclibRecord]:
    track_id = parse_track_reference(value)
    if not track_id:
        raise ValueError("Paste an LRCLIB track URL or numeric track id")
    payload = _request_json(f"/api/get/{track_id}")
    return _record(payload) if isinstance(payload, dict) else None


def to_lyrics(record: LrclibRecord) -> Lyrics:
    if record.instrumental:
        return Lyrics(source="lrclib-instrumental")
    text = record.synced_lyrics or record.plain_lyrics or ""
    parsed = parse_lrc(text)
    parsed.source = "lrclib" if record.synced_lyrics else "lrclib-plain"
    return parsed


def _prune_cache() -> None:
    root = _cache_root()
    try:
        entries = [
            (entry.stat().st_mtime, entry)
            for entry in root.glob("*.json")
        ]
    except OSError:
        return
    for _mtime, entry in sorted(entries, reverse=True)[CACHE_LIMIT:]:
        try:
            entry.unlink()
        except OSError:
            pass


def save_cache(track, record: LrclibRecord) -> None:
    path = _cache_path(track)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema": "musika-lrclib/1",
        "fetched_at": time.time(),
        "id": record.id,
        "track_name": record.track_name,
        "artist_name": record.artist_name,
        "album_name": record.album_name,
        "duration": record.duration,
        "instrumental": record.instrumental,
        "synced_lyrics": record.synced_lyrics,
        "plain_lyrics": record.plain_lyrics,
        "has_word_sync": record.has_word_sync,
    }
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=1)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return
    _prune_cache()


def load_cache(track) -> Optional[LrclibRecord]:
    path = _cache_path(track)
    try:
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != "musika-lrclib/1":
        return None
    try:
        return LrclibRecord(
            id=int(data.get("id") or 0),
            track_name=str(data.get("track_name") or ""),
            artist_name=str(data.get("artist_name") or ""),
            album_name=str(data.get("album_name") or ""),
            duration=float(data.get("duration") or 0.0),
            instrumental=bool(data.get("instrumental")),
            synced_lyrics=data.get("synced_lyrics"),
            plain_lyrics=data.get("plain_lyrics"),
            has_word_sync=bool(data.get("has_word_sync")),
        )
    except (TypeError, ValueError):
        return None


def clear_cache() -> int:
    root = _cache_root()
    removed = 0
    try:
        entries = list(root.glob("*.json"))
    except OSError:
        return 0
    for entry in entries:
        try:
            entry.unlink()
            removed += 1
        except OSError:
            pass
    return removed
