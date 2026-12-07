"""Track selection for a device and storage estimates.

A selection is a frozen union of sources: the whole library, explicit
playlists (regular and smart, materialised by the database), albums and
artists. Tracks are deduplicated by id and returned in a stable album order.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from typing import Iterable, Mapping, Optional

from ..models import Track


@dataclass(frozen=True)
class Selection:
    """What a device should carry. Tuples keep the value hashable and stable."""

    all_tracks: bool = False
    playlist_ids: tuple[int, ...] = ()
    album_ids: tuple[int, ...] = ()
    artist_ids: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "all_tracks", bool(self.all_tracks))
        object.__setattr__(
            self, "playlist_ids", tuple(int(value) for value in self.playlist_ids)
        )
        object.__setattr__(
            self, "album_ids", tuple(int(value) for value in self.album_ids)
        )
        object.__setattr__(
            self, "artist_ids", tuple(int(value) for value in self.artist_ids)
        )

    @classmethod
    def from_mapping(cls, data: Optional[Mapping[str, object]]) -> "Selection":
        """Build from JSON ready data (``sync_profiles.selection``)."""
        data = data or {}
        return cls(
            all_tracks=bool(data.get("all_tracks", False)),
            playlist_ids=tuple(data.get("playlist_ids") or ()),
            album_ids=tuple(data.get("album_ids") or ()),
            artist_ids=tuple(data.get("artist_ids") or ()),
        )

    def as_dict(self) -> dict:
        return {
            "all_tracks": self.all_tracks,
            "playlist_ids": list(self.playlist_ids),
            "album_ids": list(self.album_ids),
            "artist_ids": list(self.artist_ids),
        }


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


def _sort_key(track: Track, album_artists: Mapping[int, str]):
    album_artist = album_artists.get(int(track.album_id or 0)) or track.artist or ""
    return (
        album_artist.casefold(),
        (track.album or "").casefold(),
        int(track.disc_no or 0),
        int(track.track_no or 0),
        (track.title or "").casefold(),
        int(track.id),
    )


def select_tracks(db, selection: Selection) -> list[Track]:
    """Return the deduplicated union of the selected sources.

    Smart playlists are materialised by ``Database.playlist_tracks``. Order is
    deterministic: album artist, album, disc, track number, title, then id.
    """
    selected: dict[int, Track] = {}

    def add(tracks: Iterable[Track]) -> None:
        for track in tracks:
            selected.setdefault(int(track.id), track)

    if selection.all_tracks:
        add(db.tracks())
    for playlist_id in selection.playlist_ids:
        add(db.playlist_tracks(playlist_id))
    for album_id in selection.album_ids:
        add(db.album_tracks(album_id))
    for artist_id in selection.artist_ids:
        add(db.artist_tracks(artist_id))

    if not selected:
        return []
    album_artists = _album_artists(db)
    return sorted(selected.values(), key=lambda track: _sort_key(track, album_artists))


def _path_of(item) -> Optional[str]:
    if isinstance(item, (str, os.PathLike)):
        return os.fspath(item)
    return getattr(item, "path", None) or None


def storage_estimate(tracks: Iterable[object]) -> dict:
    """Summarise the disk cost of *tracks* for the Devices UI.

    ``files`` and ``bytes`` count unique existing regular files. ``missing``
    counts entries whose file is absent or not a regular file. ``duplicates``
    counts repeated entries — the same track id or the same resolved path
    reached more than once — which are not counted twice in the totals.
    """
    files = 0
    total = 0
    missing = 0
    duplicates = 0
    seen_paths: set[str] = set()
    seen_ids: set[int] = set()

    for item in tracks:
        path = _path_of(item)
        track_id = getattr(item, "id", None)
        if track_id is not None:
            try:
                track_id = int(track_id)
            except (TypeError, ValueError):
                track_id = None
        if track_id is not None and track_id in seen_ids:
            duplicates += 1
            continue
        if track_id is not None:
            seen_ids.add(track_id)

        if not path:
            missing += 1
            continue
        real = os.path.realpath(path)
        if real in seen_paths:
            duplicates += 1
            continue
        seen_paths.add(real)
        try:
            info = os.stat(real)
        except OSError:
            missing += 1
            continue
        if not stat.S_ISREG(info.st_mode):
            missing += 1
            continue
        files += 1
        total += int(info.st_size)

    return {
        "files": files,
        "bytes": total,
        "missing": missing,
        "duplicates": duplicates,
    }
