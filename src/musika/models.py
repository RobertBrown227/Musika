"""Plain data objects plus the GObject wrappers used by list models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import gi

gi.require_version("GObject", "2.0")
from gi.repository import GObject


def format_duration(seconds: Optional[float]) -> str:
    if not seconds or seconds <= 0:
        return "—"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def format_total_duration(seconds: Optional[float]) -> str:
    if not seconds:
        return "0 min"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes = rem // 60
    if hours:
        return f"{hours} hr {minutes} min"
    return f"{minutes} min"


def plural(n: int, singular: str, plural_form: Optional[str] = None) -> str:
    word = singular if n == 1 else (plural_form or singular + "s")
    return f"{n} {word}"


@dataclass
class Track:
    id: int
    path: str
    title: str
    artist: Optional[str] = None
    artist_id: Optional[int] = None
    album: Optional[str] = None
    album_id: Optional[int] = None
    art_path: Optional[str] = None
    track_no: Optional[int] = None
    disc_no: Optional[int] = None
    genre: Optional[str] = None
    subgenre: Optional[str] = None
    rating: int = 0
    favorite: bool = False
    year: Optional[int] = None
    duration: Optional[float] = None
    bitrate: Optional[int] = None
    samplerate: Optional[int] = None
    channels: Optional[int] = None
    size: Optional[int] = None
    mtime: Optional[float] = None
    added_at: Optional[float] = None
    # ReplayGain tags in dB (track/album) and the track peak (0..1+).
    rg_track_gain: Optional[float] = None
    rg_track_peak: Optional[float] = None
    rg_album_gain: Optional[float] = None
    play_count: int = 0
    last_played: Optional[float] = None
    # Set for streamed (YouTube) tracks: the page URL the player resolves.
    stream_url: Optional[str] = None
    # Radio stations use stream_url directly (MP3/HLS), not yt-dlp.
    radio: bool = False

    @property
    def is_stream(self) -> bool:
        return bool(self.stream_url)

    @property
    def is_radio(self) -> bool:
        return bool(self.radio)

    @property
    def duration_text(self) -> str:
        return format_duration(self.duration)

    @property
    def subtitle(self) -> str:
        parts = [p for p in (self.artist, self.album) if p]
        return " • ".join(parts)


@dataclass
class Album:
    id: int
    title: str
    artist: Optional[str] = None
    artist_id: Optional[int] = None
    year: Optional[int] = None
    art_path: Optional[str] = None
    track_count: int = 0
    duration: float = 0.0
    is_compilation: bool = False
    release_type: Optional[str] = None
    rating: int = 0
    favorite: bool = False


@dataclass
class Artist:
    id: int
    name: str
    album_count: int = 0
    track_count: int = 0
    image_path: Optional[str] = None
    favorite: bool = False


@dataclass
class Playlist:
    id: int
    name: str
    created_at: float = 0.0
    track_count: int = 0
    duration: float = 0.0
    smart: bool = False
    rules: Optional[str] = None


class TrackItem(GObject.Object):
    __gtype_name__ = "MusikaTrackItem"

    def __init__(self, track: Track) -> None:
        super().__init__()
        self.track = track


class AlbumItem(GObject.Object):
    __gtype_name__ = "MusikaAlbumItem"

    def __init__(self, album: Album) -> None:
        super().__init__()
        self.album = album


class ArtistItem(GObject.Object):
    __gtype_name__ = "MusikaArtistItem"

    def __init__(self, artist: Artist) -> None:
        super().__init__()
        self.artist = artist


class PlaylistItem(GObject.Object):
    __gtype_name__ = "MusikaPlaylistItem"

    def __init__(self, playlist: Playlist) -> None:
        super().__init__()
        self.playlist = playlist
