"""Streaming SHA-256 with a path + mtime + size cache.

Tracks are identified by the SHA-256 of the original file, so hashing is on the
sync hot path. ``sync_hashes`` caches ``(mtime_ns, size) -> digest`` per path;
a file only needs reading again when either changes.

Nothing here reads a whole file into memory, and cancellation leaves the cache
untouched.
"""

from __future__ import annotations

import hashlib
import os
import stat
import threading
from typing import Optional

from . import SyncCancelled

CHUNK_SIZE = 1024 * 1024


def _check_cancel(cancel: Optional[threading.Event]) -> None:
    if cancel is not None and cancel.is_set():
        raise SyncCancelled("sync cancelled")


def _regular_stat(path: str | os.PathLike[str]) -> tuple[str, os.stat_result]:
    """Resolve *path* and return it only when it is a regular file."""
    real = os.path.realpath(os.fspath(path))
    try:
        info = os.stat(real)
    except FileNotFoundError:
        raise
    except OSError:
        raise
    if stat.S_ISDIR(info.st_mode):
        raise IsADirectoryError(f"not a regular file: {real!r}")
    if not stat.S_ISREG(info.st_mode):
        raise OSError(f"not a regular file: {real!r}")
    return real, info


def _hash_open_file(
    real: str,
    chunk_size: int = CHUNK_SIZE,
    cancel: Optional[threading.Event] = None,
) -> str:
    digest = hashlib.sha256()
    _check_cancel(cancel)
    with open(real, "rb") as handle:
        while True:
            _check_cancel(cancel)
            block = handle.read(chunk_size)
            if not block:
                break
            digest.update(block)
    _check_cancel(cancel)
    return digest.hexdigest()


def sha256_file(
    path: str | os.PathLike[str],
    chunk_size: int = CHUNK_SIZE,
    *,
    cancel: Optional[threading.Event] = None,
) -> str:
    """Return the SHA-256 of *path*, read in chunks.

    Symlinks are resolved. Missing, directory and other non-regular targets are
    refused with ``FileNotFoundError``, ``IsADirectoryError`` or ``OSError``.
    A set *cancel* event raises :class:`SyncCancelled` before or between reads.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    real, _info = _regular_stat(path)
    return _hash_open_file(real, chunk_size, cancel)


def hash_for_track(
    db,
    path: str | os.PathLike[str],
    *,
    cancel: Optional[threading.Event] = None,
) -> str:
    """Return the cached digest for *path*, hashing only when it changed.

    The cache key is ``(mtime_ns, size)``. A cancelled call raises
    :class:`SyncCancelled` and stores nothing.
    """
    real, info = _regular_stat(path)
    mtime_ns = int(info.st_mtime_ns)
    size = int(info.st_size)

    _check_cancel(cancel)
    cached = db.sync_hashes().get(real)
    if cached is not None and int(cached[0]) == mtime_ns and int(cached[1]) == size:
        return str(cached[2])

    digest = _hash_open_file(real, CHUNK_SIZE, cancel)
    # Re-check before writing: a cancellation that arrives after the last
    # chunk must not leave a new cache row behind.
    _check_cancel(cancel)
    db.set_sync_hash(real, mtime_ns, size, digest)
    return digest
