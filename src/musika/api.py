"""Shared API for the CLI and MCP server.

Library changes go straight to SQLite; playback and UI refresh go through the
running app over D-Bus (session bus).
"""

from __future__ import annotations

import json
from typing import Any, Optional, Sequence

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib

from . import APP_ID
from .config import Config
from .db import Database
from .models import Album, Artist, Playlist, Track, format_duration, format_total_duration
from . import theme as theme_module

BUS_NAME = APP_ID
OBJECT_PATH = "/io/github/musika/Musika"
INTERFACE = "io.github.musika.Musika.Controller"


class MusikaError(Exception):
    """A user-facing error from the API."""


class PlayerClient:
    """Thin proxy for the running app's D-Bus controller."""

    def __init__(self, timeout_ms: int = 5000) -> None:
        self._timeout = timeout_ms
        try:
            self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error as exc:
            raise MusikaError(f"Cannot connect to the session bus: {exc.message}") from exc

    def available(self) -> bool:
        bus = self._bus
        try:
            result = bus.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "NameHasOwner",
                GLib.Variant("(s)", (BUS_NAME,)),
                GLib.VariantType.new("(b)"),
                Gio.DBusCallFlags.NONE,
                2000,
                None,
            )
            return bool(result.unpack()[0])
        except GLib.Error:
            return False

    def call(self, method: str, params: GLib.Variant | None = None, reply_type: str | None = None):
        try:
            result = self._bus.call_sync(
                BUS_NAME,
                OBJECT_PATH,
                INTERFACE,
                method,
                params,
                GLib.VariantType.new(reply_type) if reply_type else None,
                Gio.DBusCallFlags.NONE,
                self._timeout,
                None,
            )
        except GLib.Error as exc:
            if "ServiceUnknown" in exc.message or "not provided by any .service" in exc.message:
                raise MusikaError(
                    "Musika is not running. Start the app to control playback."
                ) from exc
            raise MusikaError(exc.message.strip()) from exc
        if result is None:
            return None
        return result.unpack()

    # convenience wrappers ------------------------------------------------

    def status(self) -> dict:
        payload = self.call("GetStatus", None, "(s)")
        return json.loads(payload[0])

    def void(self, method: str, params: GLib.Variant | None = None) -> None:
        self.call(method, params)


def track_payload(track: Track) -> dict:
    return {
        "id": track.id,
        "title": track.title,
        "artist": track.artist,
        "artist_id": track.artist_id,
        "album": track.album,
        "album_id": track.album_id,
        "track_no": track.track_no,
        "disc_no": track.disc_no,
        "genre": track.genre,
        "year": track.year,
        "duration": round(track.duration or 0.0, 1),
        "duration_text": format_duration(track.duration),
        "path": track.path,
    }


def album_payload(album: Album) -> dict:
    return {
        "id": album.id,
        "title": album.title,
        "artist": album.artist,
        "artist_id": album.artist_id,
        "year": album.year,
        "track_count": album.track_count,
        "is_compilation": album.is_compilation,
        "release_type": album.release_type,
        "duration": round(album.duration or 0.0, 1),
        "duration_text": format_total_duration(album.duration),
    }


def artist_payload(artist: Artist) -> dict:
    return {
        "id": artist.id,
        "name": artist.name,
        "album_count": artist.album_count,
        "track_count": artist.track_count,
        "image_path": artist.image_path,
    }


def playlist_payload(playlist: Playlist) -> dict:
    return {
        "id": playlist.id,
        "name": playlist.name,
        "track_count": playlist.track_count,
        "duration": round(playlist.duration or 0.0, 1),
        "duration_text": format_total_duration(playlist.duration),
        "smart": bool(playlist.smart),
        "rules": _rules(playlist.rules),
    }


def _rules(raw):
    if not raw:
        return None
    try:
        import json

        return json.loads(raw)
    except (TypeError, ValueError):
        return None


class MusicAPI:
    def __init__(self, config: Optional[Config] = None, db: Optional[Database] = None) -> None:
        self.config = config or Config()
        self.db = db or Database()
        self._client: Optional[PlayerClient] = None

    def close(self) -> None:
        self.db.close()

    @property
    def client(self) -> PlayerClient:
        if self._client is None:
            self._client = PlayerClient()
        return self._client

    def app_running(self) -> bool:
        try:
            return self.client.available()
        except MusikaError:
            return False

    # ------------------------------------------------------------------ library

    def stats(self) -> dict:
        stats = self.db.stats()
        return {
            "tracks": stats["tracks"],
            "albums": stats["albums"],
            "artists": stats["artists"],
            "duration": round(stats["duration"], 1),
            "duration_text": format_total_duration(stats["duration"]),
            "size_bytes": stats["size"],
            "music_dirs": self.config.music_dirs,
        }

    def albums(self) -> list[dict]:
        return [album_payload(album) for album in self.db.albums()]

    def artists(self) -> list[dict]:
        return [artist_payload(artist) for artist in self.db.artists()]

    def compilations(self) -> list[dict]:
        return [album_payload(album) for album in self.db.compilation_albums()]

    def tracks(self, order: str = "title", limit: Optional[int] = None, offset: int = 0) -> list[dict]:
        tracks = self.db.tracks(order)
        if offset:
            tracks = tracks[offset:]
        if limit is not None:
            tracks = tracks[:limit]
        return [track_payload(track) for track in tracks]

    def album(self, album_id: int) -> dict:
        album = self.db.album(album_id)
        if album is None:
            raise MusikaError(f"No album with id {album_id}")
        return {
            "album": album_payload(album),
            "tracks": [track_payload(t) for t in self.db.album_tracks(album_id)],
        }

    def artist(self, artist_id: int) -> dict:
        artist = self.db.artist(artist_id)
        if artist is None:
            raise MusikaError(f"No artist with id {artist_id}")
        return {
            "artist": artist_payload(artist),
            "albums": [album_payload(a) for a in self.db.artist_albums(artist_id)],
            "tracks": [track_payload(t) for t in self.db.artist_tracks(artist_id)],
        }

    def genres(self) -> list[dict]:
        return [
            {"name": name, "track_count": count} for name, count in self.db.genres()
        ]

    def search(self, query: str, limit: int = 50) -> dict:
        query = query.strip()
        if not query:
            raise MusikaError("Search query is empty")
        return {
            "query": query,
            "tracks": [track_payload(t) for t in self.db.search_tracks(query, limit=limit)],
            "albums": [album_payload(a) for a in self.db.search_albums(query, limit=limit)],
            "artists": [artist_payload(a) for a in self.db.search_artists(query, limit=limit)],
        }

    def recent_plays(self, limit: int = 20) -> dict:
        """Recently played songs, newest first, plus ids of songs skipped lately."""
        try:
            wanted = int(20 if limit is None else limit)
        except (TypeError, ValueError):
            raise MusikaError("Recent plays limit must be a whole number") from None
        wanted = max(1, min(50, wanted))
        tracks = []
        for track in self.db.recently_played(wanted):
            payload = track_payload(track)
            payload["play_count"] = track.play_count
            payload["last_played"] = track.last_played
            tracks.append(payload)
        return {"tracks": tracks, "skipped": self._recent_skipped_ids(wanted)}

    def _recent_skipped_ids(self, limit: int) -> list[int]:
        getter = getattr(self.db, "recent_skipped_ids", None)
        if not callable(getter):
            return []
        try:
            ids = getter(limit=limit)
        except TypeError:
            ids = getter()
        except Exception:
            return []
        return [int(track_id) for track_id in ids]

    # ---------------------------------------------------------------- playlists

    def playlists(self) -> list[dict]:
        return [playlist_payload(p) for p in self.db.playlists()]

    def playlist(self, playlist_id: int) -> dict:
        playlist = self.db.playlist(playlist_id)
        if playlist is None:
            raise MusikaError(f"No playlist with id {playlist_id}")
        return {
            "playlist": playlist_payload(playlist),
            "tracks": [track_payload(t) for t in self.db.playlist_tracks(playlist_id)],
        }

    def create_playlist(self, name: str) -> dict:
        name = name.strip()
        if not name:
            raise MusikaError("Playlist name is empty")
        playlist_id = self.db.create_playlist(name)
        self.notify_changed()
        return self.playlist(playlist_id)

    def create_smart_playlist(self, name: str, rules) -> dict:
        name = name.strip()
        if not name:
            raise MusikaError("Playlist name is empty")
        playlist_id = self.db.create_smart_playlist(name, rules)
        self.notify_changed()
        return self.playlist(playlist_id)

    def rename_playlist(self, playlist_id: int, name: str) -> dict:
        if self.db.playlist(playlist_id) is None:
            raise MusikaError(f"No playlist with id {playlist_id}")
        name = name.strip()
        if not name:
            raise MusikaError("Playlist name is empty")
        self.db.rename_playlist(playlist_id, name)
        self.notify_changed()
        return self.playlist(playlist_id)

    def delete_playlist(self, playlist_id: int) -> dict:
        if self.db.playlist(playlist_id) is None:
            raise MusikaError(f"No playlist with id {playlist_id}")
        self.db.delete_playlist(playlist_id)
        self.notify_changed()
        return {"deleted": playlist_id}

    def add_to_playlist(self, playlist_id: int, track_ids: Sequence[int]) -> dict:
        if self.db.playlist(playlist_id) is None:
            raise MusikaError(f"No playlist with id {playlist_id}")
        known = {track.id for track in self.db.tracks("title")}
        added, skipped = [], []
        for track_id in track_ids:
            if track_id not in known:
                raise MusikaError(f"No track with id {track_id}")
            if self.db.add_to_playlist(playlist_id, track_id):
                added.append(track_id)
            else:
                skipped.append(track_id)
        self.notify_changed()
        return {"playlist_id": playlist_id, "added": added, "already_present": skipped}

    def remove_from_playlist(self, playlist_id: int, track_ids: Sequence[int]) -> dict:
        if self.db.playlist(playlist_id) is None:
            raise MusikaError(f"No playlist with id {playlist_id}")
        removed = []
        existing = set(self.db.playlist_track_ids(playlist_id))
        for track_id in track_ids:
            if track_id in existing:
                self.db.remove_from_playlist(playlist_id, track_id)
                removed.append(track_id)
        self.notify_changed()
        return {"playlist_id": playlist_id, "removed": removed}

    # --------------------------------------------------------------- playback

    def status(self) -> dict:
        return self.client.status()

    def play_album(self, album_id: int, shuffle: bool = False) -> dict:
        tracks = self.db.album_tracks(album_id)
        if not tracks:
            raise MusikaError(f"Album {album_id} has no tracks")
        return self._play(tracks, shuffle)

    def play_artist(self, artist_id: int, shuffle: bool = False) -> dict:
        tracks = self.db.artist_tracks(artist_id)
        if not tracks:
            raise MusikaError(f"Artist {artist_id} has no tracks")
        return self._play(tracks, shuffle)

    def play_playlist(self, playlist_id: int, shuffle: bool = False) -> dict:
        tracks = self.db.playlist_tracks(playlist_id)
        if not tracks:
            raise MusikaError(f"Playlist {playlist_id} is empty")
        return self._play(tracks, shuffle)

    def play_track(self, track_id: int) -> dict:
        track = self.db.track(track_id)
        if track is None:
            raise MusikaError(f"No track with id {track_id}")
        return self._play([track], False)

    def play_tracks(self, track_ids: Sequence[int], shuffle: bool = False) -> dict:
        tracks = self.db.tracks_by_ids(list(track_ids))
        if not tracks:
            raise MusikaError("No valid track ids given")
        return self._play(tracks, shuffle)

    def _play(self, tracks: Sequence[Track], shuffle: bool) -> dict:
        client = self.client
        if shuffle:
            client.void("PlayTracksShuffled", GLib.Variant("(ai)", ([t.id for t in tracks],)))
        else:
            client.void("PlayTracks", GLib.Variant("(ai)", ([t.id for t in tracks],)))
        return {
            "playing": True,
            "count": len(tracks),
            "shuffled": shuffle,
            "first_track": tracks[0].title,
        }

    def enqueue(self, track_ids: Sequence[int], next_up: bool = False) -> dict:
        tracks = self.db.tracks_by_ids(list(track_ids))
        if not tracks:
            raise MusikaError("No valid track ids given")
        self.client.void(
            "Enqueue", GLib.Variant("(aib)", ([t.id for t in tracks], next_up))
        )
        return {"queued": len(tracks), "next": next_up}

    def clear_queue(self) -> dict:
        self.client.void("ClearQueue")
        return {"queue": "cleared"}

    def play_stream(self, url: str) -> dict:
        """Play a YouTube video or playlist link through the running app."""
        url = (url or "").strip()
        if not url.startswith(("http://", "https://")):
            raise MusikaError("A stream needs an http(s) link")
        self.client.void("PlayStream", GLib.Variant("(s)", (url,)))
        return {"streaming": True, "url": url}

    def pause(self) -> dict:
        self.client.void("Pause")
        return {"playing": False}

    def resume(self) -> dict:
        self.client.void("Resume")
        return {"playing": True}

    def toggle(self) -> dict:
        self.client.void("Toggle")
        return self.client.status()

    def stop(self) -> dict:
        self.client.void("Stop")
        return {"stopped": True}

    def next(self) -> dict:
        self.client.void("Next")
        return self.client.status()

    def previous(self) -> dict:
        self.client.void("Previous")
        return self.client.status()

    def seek(self, seconds: float) -> dict:
        if seconds < 0:
            raise MusikaError("Seek position must be zero or positive")
        self.client.void("Seek", GLib.Variant("(d)", (float(seconds),)))
        return {"position": float(seconds)}

    def set_volume(self, volume: float) -> dict:
        if not 0.0 <= volume <= 1.0:
            raise MusikaError("Volume must be between 0 and 1")
        self.client.void("SetVolume", GLib.Variant("(d)", (float(volume),)))
        return {"volume": float(volume)}

    def set_shuffle(self, enabled: bool) -> dict:
        self.client.void("SetShuffle", GLib.Variant("(b)", (bool(enabled),)))
        return {"shuffle": bool(enabled)}

    def set_repeat(self, mode: str) -> dict:
        if mode not in ("off", "all", "one"):
            raise MusikaError("Repeat mode must be off, all or one")
        self.client.void("SetRepeat", GLib.Variant("(s)", (mode,)))
        return {"repeat": mode}

    # ------------------------------------------------------------------ system

    def scan(self, force: bool = False) -> dict:
        if self.app_running():
            self.client.void("Scan", GLib.Variant("(b)", (force,)))
            return {"started": True, "force": force, "source": "app"}
        return self._local_scan(force)

    def _local_scan(self, force: bool) -> dict:
        from .library import Library

        library = Library(self.config)
        loop = GLib.MainLoop()
        result: dict[str, Any] = {}

        def finished(_lib, updated: int, added: int, removed: int) -> None:
            result.update(updated=updated, added=added, removed=removed)
            loop.quit()

        def failed(_lib, message: str) -> None:
            result["error"] = message
            loop.quit()

        library.connect("scan-finished", finished)
        library.connect("error", failed)
        if not library.start_scan(force=force):
            raise MusikaError("A scan is already running")
        GLib.timeout_add_seconds(300, lambda: (loop.quit(), False)[1])
        loop.run()
        if "error" in result:
            raise MusikaError(result["error"])
        result["source"] = "cli"
        return result

    def add_folder(self, path: str) -> dict:
        if not self.config.add_music_dir(path):
            raise MusikaError(f"Not a folder, or already added: {path}")
        return {"added": path, "music_dirs": self.config.music_dirs}

    def set_theme(self, scheme: str) -> dict:
        scheme = scheme.lower()
        if scheme not in theme_module.SCHEMES:
            raise MusikaError("Theme must be system, light or dark")
        self.config.set("color_scheme", scheme)
        if self.app_running():
            applied = self.client.call("SetTheme", GLib.Variant("(s)", (scheme,)), "(s)")
            return {"theme": applied[0], "applied": True}
        return {"theme": scheme, "applied": False}

    def notify_changed(self) -> bool:
        """Ask a running app to reload views after external DB writes."""
        try:
            if self.client.available():
                self.client.void("NotifyChanged")
                return True
        except MusikaError:
            pass
        return False
