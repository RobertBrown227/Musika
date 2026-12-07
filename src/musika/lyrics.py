"""Lyrics lookup: embedded tags first, then a same-name .lrc file."""

from __future__ import annotations

import bisect
import os
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import mutagen

TIMESTAMP = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
OFFSET = re.compile(r"\[offset:\s*([+-]?\d+)\]", re.IGNORECASE)
LOCAL_CACHE_LIMIT = 64
_LOCAL_CACHE: "OrderedDict[tuple, Lyrics]" = OrderedDict()

EMBEDDED_KEYS = (
    "LYRICS",
    "UNSYNCEDLYRICS",
    "USLT",
    "\xa9lyr",
    "unsyncedlyrics",
)


@dataclass
class LyricLine:
    time: Optional[float]
    text: str


@dataclass
class Lyrics:
    lines: list[LyricLine] = field(default_factory=list)
    synced: bool = False
    source: str = ""
    _times: list[float] = field(default_factory=list, init=False, repr=False)

    def __post_init__(self) -> None:
        self._times = [
            float(line.time) for line in self.lines if line.time is not None
        ]

    def __bool__(self) -> bool:
        return bool(self.lines)

    def index_at(self, position: float) -> int:
        """Index of the line that should be highlighted, or -1."""
        if not self.synced or not self._times:
            return -1
        index = bisect.bisect_right(self._times, position + 0.05) - 1
        return max(0, index)


def parse_lrc(text: str) -> Lyrics:
    """Parse LRC or plain lyrics into timestamped lines."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    offset = 0.0
    offset_match = OFFSET.search(text)
    if offset_match:
        try:
            offset = int(offset_match.group(1)) / 1000.0
        except ValueError:
            offset = 0.0

    lines: list[LyricLine] = []
    plain: list[str] = []
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            if plain and plain[-1] != "":
                plain.append("")
            continue
        stamps = list(TIMESTAMP.finditer(line))
        if not stamps:
            if line.startswith("[") and line.endswith("]"):
                continue  # metadata such as [ar:…]
            plain.append(line)
            continue
        content = TIMESTAMP.sub("", line).strip()
        if not content:
            continue
        for stamp in stamps:
            minutes = int(stamp.group(1))
            seconds = int(stamp.group(2))
            fraction = stamp.group(3) or "0"
            fraction = float(f"0.{fraction}") if fraction else 0.0
            lines.append(
                LyricLine(minutes * 60 + seconds + fraction + offset, content)
            )

    if lines:
        lines.sort(key=lambda item: item.time or 0.0)
        return Lyrics(lines=lines, synced=True, source="timed")

    plain_lines = [LyricLine(None, line) for line in plain if line.strip()]
    return Lyrics(lines=plain_lines, synced=False, source="plain")


def _embedded_text(path: str) -> str:
    try:
        audio = mutagen.File(path)
    except Exception:
        return ""
    tags = getattr(audio, "tags", None)
    if tags is None:
        return ""
    try:
        if hasattr(tags, "getall"):  # ID3
            for frame in tags.getall("USLT"):
                text = getattr(frame, "text", "")
                if text:
                    return str(text)
    except Exception:
        pass
    for key in EMBEDDED_KEYS:
        try:
            value = tags.get(key)
        except Exception:
            continue
        if not value:
            continue
        if isinstance(value, list):
            value = value[0] if value else ""
        if isinstance(value, bytes):
            value = value.decode("utf-8", "replace")
        text = str(value).strip()
        if text:
            return text
    return ""


def _lrc_path(path: str) -> Optional[Path]:
    media = Path(path)
    for suffix in (".lrc", ".LRC"):
        candidate = media.with_suffix(suffix)
        if candidate.is_file():
            return candidate
    return None


def _cache_key(path: str) -> Optional[tuple]:
    if not path:
        return None
    try:
        media = os.stat(path)
        media_key = (media.st_mtime_ns, media.st_size)
    except OSError:
        media_key = (0, 0)
    lrc = _lrc_path(path)
    lrc_key = (0, 0)
    if lrc is not None:
        try:
            stat = lrc.stat()
            lrc_key = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            pass
    return (path, *media_key, *lrc_key)


def _remember(key: Optional[tuple], value: Lyrics) -> None:
    if key is None:
        return
    _LOCAL_CACHE[key] = value
    _LOCAL_CACHE.move_to_end(key)
    while len(_LOCAL_CACHE) > LOCAL_CACHE_LIMIT:
        _LOCAL_CACHE.popitem(last=False)


def _load_lyrics_uncached(path: str) -> Lyrics:
    lrc = _lrc_path(path) if path else None
    if lrc is not None:
        try:
            text = lrc.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            text = lrc.read_text(encoding="latin-1")
        except OSError:
            text = ""
        if text.strip():
            parsed = parse_lrc(text)
            parsed.source = "lrc"
            return parsed
    if path and os.path.isfile(path):
        embedded = _embedded_text(path)
        if embedded.strip():
            parsed = parse_lrc(embedded)
            parsed.source = "tag"
            return parsed
    return Lyrics()


def load_lyrics(path: str) -> Lyrics:
    """Load lyrics for a media file, preferring timed .lrc files."""
    key = _cache_key(path)
    if key is not None:
        cached = _LOCAL_CACHE.get(key)
        if cached is not None:
            _LOCAL_CACHE.move_to_end(key)
            return cached
    lyrics = _load_lyrics_uncached(path)
    _remember(key, lyrics)
    return lyrics
