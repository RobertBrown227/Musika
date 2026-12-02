"""M3U playlists: read and write the small subset Musika cares about."""

from __future__ import annotations

import os
from pathlib import Path


def read_m3u(path: str | os.PathLike) -> list[str]:
    """Return absolute media paths from an M3U/M3U8 file, in order."""
    source = Path(path).expanduser()
    base = source.parent
    try:
        text = source.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        text = source.read_text(encoding="latin-1")
    except OSError:
        return []
    paths: list[str] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        candidate = Path(os.path.expanduser(line))
        if not candidate.is_absolute():
            candidate = base / candidate
        paths.append(str(candidate.resolve()))
    return paths


def write_m3u(path: str | os.PathLike, tracks) -> int:
    """Write tracks to an M3U file, with paths relative to the playlist.

    ``tracks`` only needs ``path``, ``duration``, ``artist`` and ``title``.
    Returns the number of entries written.
    """
    destination = Path(path).expanduser()
    base = destination.parent
    lines = ["#EXTM3U"]
    written = 0
    for track in tracks:
        media = Path(getattr(track, "path", "") or "")
        if not media.is_file():
            continue
        try:
            target = media.relative_to(base)
        except ValueError:
            target = media
        duration = int(round(float(getattr(track, "duration", 0) or 0)))
        artist = getattr(track, "artist", "") or ""
        title = getattr(track, "title", "") or media.stem
        label = f"{artist} - {title}" if artist else title
        lines.append(f"#EXTINF:{duration},{label}")
        lines.append(str(target))
        written += 1
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        return 0
    return written


def default_export_name(name: str) -> str:
    cleaned = "".join(c for c in name if c not in '/\\:*?"<>|').strip() or "playlist"
    return f"{cleaned}.m3u8"
