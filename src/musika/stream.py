"""YouTube search and in-app playback, backed by yt-dlp.

Search and playlist listing are metadata only. Playing a link downloads the
audio track into the player cache and then plays that file: YouTube's DASH
streams cannot be seeked through GStreamer (m4a refuses the seek, webm jumps to
the end), and direct stream URLs start returning 403 after a short while. A
cached file seeks instantly and can be replayed without hitting YouTube again.

Nothing here touches the user's music folders; the cache lives in
``~/.cache/musika/streams`` and is pruned to a size limit.
"""

from __future__ import annotations

import itertools
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote_plus

from .config import cache_dir
from .models import Track

PLAYLIST_SEARCH_URL = (
    "https://www.youtube.com/results?search_query={query}&sp=EgIQAw%3D%3D"
)
SEARCH_TTL = 15 * 60
META_TTL = 24 * 60 * 60
DEFAULT_CACHE_MB = 2048
MAX_PLAYLIST_TRACKS = 100

CANDIDATES = (
    "~/.local/bin/yt-dlp",
    "~/.bin/yt-dlp",
    "~/.local/share/yt-dlp/bin/yt-dlp",
    "/usr/local/bin/yt-dlp",
    "/usr/bin/yt-dlp",
)

_ids = itertools.count(-1, -1)
_id_lock = threading.Lock()


class StreamError(Exception):
    """A user-facing streaming error."""


def find_ytdlp(config=None) -> Optional[str]:
    configured = ""
    if config is not None:
        configured = (config.get("ytdlp_bin") or "").strip()
    configured = os.environ.get("MUSIKA_YTDLP", "").strip() or configured
    if configured:
        path = Path(os.path.expanduser(configured))
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    found = shutil.which("yt-dlp")
    if found:
        return found
    for candidate in CANDIDATES:
        path = Path(os.path.expanduser(candidate))
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def cache_root() -> Path:
    return cache_dir() / "streams"


def art_root() -> Path:
    return cache_dir() / "youtube"


AUDIO_EXTENSIONS = (".m4a", ".webm", ".opus", ".mp3", ".ogg", ".oga", ".aac", ".mp4", ".flac")


def cache_size_bytes() -> int:
    """Disk used by cached stream audio (not thumbnails or metadata)."""
    total = 0
    root = cache_root()
    if not root.is_dir():
        return 0
    for path in root.glob("*"):
        if path.suffix.lower() not in AUDIO_EXTENSIONS:
            continue
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def clear_cache() -> int:
    """Delete cached stream audio and thumbnails; return bytes freed."""
    freed = 0
    audio_root = cache_root()
    if audio_root.is_dir():
        for path in audio_root.iterdir():
            if path.suffix.lower() not in AUDIO_EXTENSIONS:
                continue
            try:
                if path.is_file():
                    freed += path.stat().st_size
                    path.unlink()
            except OSError:
                continue
    art = art_root()
    if art.is_dir():
        for path in art.iterdir():
            try:
                if path.is_file():
                    freed += path.stat().st_size
                    path.unlink()
            except OSError:
                continue
    return freed


# --------------------------------------------------------------------- cache


class _Cache:
    def __init__(self) -> None:
        self.path = cache_dir() / "streams.json"
        self._lock = threading.Lock()
        self._data: dict[str, dict] = {}
        try:
            with open(self.path, encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                self._data = stored
        except (OSError, ValueError):
            self._data = {}

    def get(self, key: str) -> Any:
        with self._lock:
            entry = self._data.get(key)
        if not isinstance(entry, dict):
            return None
        if entry.get("expires", 0) < time.time():
            return None
        return entry.get("value")

    def set(self, key: str, value: Any, ttl: int) -> None:
        with self._lock:
            self._data[key] = {"expires": time.time() + ttl, "value": value}
            # Keep the file from growing forever.
            if len(self._data) > 400:
                self._data = {
                    k: v
                    for k, v in self._data.items()
                    if isinstance(v, dict) and v.get("expires", 0) >= time.time()
                }
            snapshot = dict(self._data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".json.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(snapshot, fh)
            tmp.replace(self.path)
        except OSError:
            pass


_cache = _Cache()


# ---------------------------------------------------------------- yt-dlp calls


def _binary(config) -> str:
    binary = find_ytdlp(config)
    if binary is None:
        raise StreamError(
            "yt-dlp is not installed. Install it (pipx install yt-dlp) to search "
            "and stream from YouTube."
        )
    return binary


def _run(args: list[str], timeout: Optional[int] = 40) -> str:
    try:
        result = subprocess.run(
            args,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as exc:
        raise StreamError("YouTube took too long to respond. Try again.") from exc
    except OSError as exc:
        raise StreamError(f"Could not run yt-dlp: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or "").strip().splitlines()
        message = detail[-1] if detail else f"yt-dlp exited with {result.returncode}"
        raise StreamError(message.strip())
    return result.stdout


def _dump(args: list[str], timeout: int = 40) -> dict:
    out = _run(args, timeout=timeout)
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise StreamError("YouTube returned no results.")


def _duration_text(seconds: Any) -> str:
    try:
        total = int(seconds)
    except (TypeError, ValueError):
        return ""
    if total <= 0:
        return ""
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _views_text(count: Any) -> str:
    try:
        value = int(count)
    except (TypeError, ValueError):
        return ""
    if value >= 1_000_000_000:
        return f"{value / 1_000_000_000:.1f}B views"
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M views"
    if value >= 1_000:
        return f"{value / 1_000:.0f}K views"
    return f"{value} views"


def _thumbnail(entry: dict) -> str:
    thumbs = entry.get("thumbnails") or []
    if isinstance(thumbs, list) and thumbs:
        ordered = [t for t in thumbs if isinstance(t, dict) and t.get("url")]
        for want in (180, 360, 480, 120):
            for thumb in ordered:
                height = int(thumb.get("height") or 0)
                if 60 < height <= want:
                    return str(thumb["url"])
        if ordered:
            return str(ordered[-1]["url"])
    return str(entry.get("thumbnail") or "")


def _video_item(entry: dict) -> dict:
    video_id = entry.get("id") or ""
    url = entry.get("url") or ""
    if not url and video_id:
        url = f"https://www.youtube.com/watch?v={video_id}"
    return {
        "kind": "video",
        "title": entry.get("title") or "Untitled",
        "channel": entry.get("uploader") or entry.get("channel") or "",
        "duration_text": _duration_text(entry.get("duration")),
        "views_text": _views_text(entry.get("view_count")),
        "url": url,
        "thumbnail": _thumbnail(entry),
    }


def _playlist_item(entry: dict) -> dict:
    playlist_id = entry.get("id") or ""
    url = entry.get("url") or ""
    if "playlist?list=" not in url and playlist_id:
        url = f"https://www.youtube.com/playlist?list={playlist_id}"
    return {
        "kind": "playlist",
        "title": entry.get("title") or "Untitled playlist",
        "channel": entry.get("uploader") or entry.get("channel") or "",
        "duration_text": "",
        "views_text": _views_text(entry.get("view_count")),
        "url": url,
        "thumbnail": _thumbnail(entry),
    }


# --------------------------------------------------------------------- search


def search(
    query: str,
    limit: int = 6,
    include_playlists: bool = True,
    config=None,
) -> list[dict]:
    """Search YouTube. Returns video items first, then matching playlists."""
    query = (query or "").strip()
    if not query:
        raise StreamError("Nothing to search for.")
    limit = max(1, min(int(limit or 6), 15))
    key = f"search-v3:{limit}:{int(include_playlists)}:{query.lower()}"
    cached = _cache.get(key)
    if cached is not None:
        return cached

    binary = _binary(config)
    items: list[dict] = []
    seen: set[str] = set()
    payload = _dump(
        [
            binary,
            "--flat-playlist",
            "--dump-single-json",
            "--no-warnings",
            "--no-progress",
            "--socket-timeout",
            "10",
            f"ytsearch{limit}:{query}",
        ]
    )
    for entry in payload.get("entries") or []:
        if isinstance(entry, dict) and entry.get("title"):
            item = _video_item(entry)
            if item["url"] not in seen:
                seen.add(item["url"])
                items.append(item)

    if include_playlists:
        try:
            payload = _dump(
                [
                    binary,
                    "--flat-playlist",
                    "--dump-single-json",
                    "--no-warnings",
                    "--no-progress",
                    "--socket-timeout",
                    "10",
                    PLAYLIST_SEARCH_URL.format(query=quote_plus(query)),
                ]
            )
            # The results page ignores a size hint, so take the first few only.
            for entry in (payload.get("entries") or [])[: min(4, limit)]:
                if not isinstance(entry, dict) or not entry.get("title"):
                    continue
                item = _playlist_item(entry)
                if item["url"] not in seen:
                    seen.add(item["url"])
                    items.append(item)
        except StreamError:
            # Playlist results are a bonus; a failure here should not hide videos.
            pass

    _cache.set(key, items, SEARCH_TTL)
    return items


# ------------------------------------------------------------------- playback


def metadata(url: str, config=None) -> dict:
    """Title, artist, duration and id for a video, without downloading it."""
    url = (url or "").strip()
    if not url:
        raise StreamError("No link to play.")
    key = f"meta-v3:{url}"
    cached = _cache.get(key)
    if cached is not None:
        return cached

    binary = _binary(config)
    data = _dump(
        [
            binary,
            "-j",
            "--no-warnings",
            "--no-progress",
            "--no-playlist",
            "--socket-timeout",
            "15",
            url,
        ],
        timeout=60,
    )
    info = {
        "id": data.get("id") or "",
        "webpage_url": data.get("webpage_url") or url,
        "title": data.get("title") or "YouTube",
        "artist": data.get("uploader") or data.get("channel") or "",
        "duration": float(data.get("duration") or 0.0),
        "thumbnail": data.get("thumbnail") or _thumbnail(data),
    }
    if not info["id"]:
        raise StreamError("YouTube did not recognise that link.")
    _cache.set(key, info, META_TTL)
    return info


def _cached_file(video_id: str) -> Optional[Path]:
    root = cache_root()
    if not root.is_dir():
        return None
    for path in sorted(root.glob(f"{video_id}.*")):
        if path.suffix.lower() not in AUDIO_EXTENSIONS:
            continue
        try:
            if path.is_file() and path.stat().st_size > 0:
                return path
        except OSError:
            continue
    return None


def _prune_cache(limit_mb: int) -> None:
    root = cache_root()
    if limit_mb <= 0 or not root.is_dir():
        return
    limit = limit_mb * 1024 * 1024
    total = 0
    try:
        files = sorted(root.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    for path in files:
        if path.suffix.lower() not in AUDIO_EXTENSIONS:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        total += size
        if total > limit:
            try:
                path.unlink()
            except OSError:
                pass


def _cache_limit_mb(config) -> int:
    try:
        return int(config.get("stream_cache_mb") or DEFAULT_CACHE_MB)
    except (TypeError, ValueError, AttributeError):
        return DEFAULT_CACHE_MB


def _cached_thumbnail(info: dict) -> str:
    url = info.get("thumbnail") or ""
    if not url or not info.get("id"):
        return ""
    path = art_root() / f"{info['id']}.img"
    if path.is_file():
        return str(path)
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0 (Musika)"}
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            data = response.read(4_000_000)
        art_root().mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return str(path)
    except Exception:
        return ""


def prepare(url: str, config=None) -> dict:
    """Download the audio for a video into the cache and return info + path."""
    meta = metadata(url, config)
    cached = _cached_file(meta["id"])
    if cached is None:
        binary = _binary(config)
        cache_root().mkdir(parents=True, exist_ok=True)
        template = str(cache_root() / f"{meta['id']}.%(ext)s")
        out = _run(
            [
                binary,
                "-f",
                "bestaudio[ext=m4a]/bestaudio/best",
                "--no-playlist",
                "--no-progress",
                "--no-warnings",
                "--retries",
                "3",
                "--socket-timeout",
                "15",
                "-o",
                template,
                "--print",
                "after_move:filepath",
                meta["webpage_url"],
            ],
            timeout=None,
        )
        written = ""
        for line in reversed(out.strip().splitlines()):
            line = line.strip()
            if line and os.path.isfile(line):
                written = line
                break
        if not written:
            cached = _cached_file(meta["id"])
            if cached is None:
                raise StreamError("Could not fetch the audio for that link.")
            written = str(cached)
        cached = Path(written)

    _prune_cache(_cache_limit_mb(config))
    return {
        **meta,
        "path": str(cached),
        "art_path": _cached_thumbnail(meta),
    }


def _next_id() -> int:
    with _id_lock:
        return next(_ids)


def track_for(info: dict) -> Track:
    """Wrap video metadata as a Track the player can queue and stream."""
    return Track(
        id=_next_id(),
        path=info.get("webpage_url") or "",
        title=info.get("title") or "YouTube",
        artist=info.get("artist") or "YouTube",
        duration=info.get("duration") or None,
        stream_url=info.get("webpage_url") or "",
    )


def tracks_for(url: str, config=None, limit: int = MAX_PLAYLIST_TRACKS) -> list[Track]:
    """Tracks to queue for a video, playlist or channel URL.

    Playlist entries are not fetched up front: the player downloads each one
    when it starts, so the first track plays quickly.
    """
    url = (url or "").strip()
    if not url:
        raise StreamError("No URL to play.")
    binary = _binary(config)

    if "list=" not in url and "/@" not in url and "/playlist" not in url and "/channel/" not in url:
        return [track_for(metadata(url, config))]

    data = _dump(
        [
            binary,
            "--flat-playlist",
            "--dump-single-json",
            "--no-warnings",
            "--no-progress",
            "--socket-timeout",
            "15",
            "--playlist-end",
            str(limit),
            url,
        ],
        timeout=60,
    )
    tracks: list[Track] = []
    for entry in data.get("entries") or []:
        if not isinstance(entry, dict):
            continue
        entry_url = entry.get("url") or ""
        if not entry_url and entry.get("id"):
            entry_url = f"https://www.youtube.com/watch?v={entry['id']}"
        if not entry_url:
            continue
        tracks.append(
            Track(
                id=_next_id(),
                path=entry_url,
                title=entry.get("title") or "YouTube",
                artist=data.get("uploader") or data.get("title") or "YouTube",
                duration=entry.get("duration") or None,
                stream_url=entry_url,
            )
        )
    if not tracks:
        raise StreamError("That link has nothing to play.")
    return tracks
