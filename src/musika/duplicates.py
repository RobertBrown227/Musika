"""Byte-level duplicate detection for the library health page."""

from __future__ import annotations

import hashlib
import os
from typing import Iterable

from .models import Track

CHUNK = 1024 * 1024


def file_digest(path: str) -> str | None:
    """SHA-1 of a file, or None when it cannot be read."""
    digest = hashlib.sha1()
    try:
        with open(path, "rb") as handle:
            while True:
                block = handle.read(CHUNK)
                if not block:
                    break
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def duplicate_groups(tracks: Iterable[Track], *, cancel=None) -> list[list[Track]]:
    """Groups of tracks whose files are byte-identical.

    Only tracks sharing a byte size are hashed, so a normal library costs
    almost nothing. Missing files are ignored; Library Health reports those.
    """
    by_size: dict[int, list[Track]] = {}
    for track in tracks:
        if cancel is not None and cancel():
            return []
        size = int(track.size or 0)
        if size <= 0:
            continue
        if not os.path.isfile(track.path):
            continue
        by_size.setdefault(size, []).append(track)

    groups: list[list[Track]] = []
    for same_size in by_size.values():
        if len(same_size) < 2:
            continue
        by_hash: dict[str, list[Track]] = {}
        for track in same_size:
            if cancel is not None and cancel():
                return []
            digest = file_digest(track.path)
            if digest is None:
                continue
            by_hash.setdefault(digest, []).append(track)
        groups.extend(group for group in by_hash.values() if len(group) > 1)
    groups.sort(key=lambda group: (group[0].artist or "", group[0].title or ""))
    return groups
