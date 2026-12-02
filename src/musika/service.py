"""D-Bus controller exported by the running app.

CLI and MCP clients use this to control playback, trigger scans and refresh the
UI after they change the SQLite library directly.
"""

from __future__ import annotations

import json
import sys
from typing import Sequence

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib

from . import theme
from .api import INTERFACE, OBJECT_PATH, track_payload

XML = f"""<node>
  <interface name="{INTERFACE}">
    <method name="GetStatus"><arg type="s" direction="out" name="json"/></method>
    <method name="Pause"/>
    <method name="Resume"/>
    <method name="Toggle"/>
    <method name="Stop"/>
    <method name="Next"/>
    <method name="Previous"/>
    <method name="Seek"><arg type="d" direction="in" name="seconds"/></method>
    <method name="SetVolume"><arg type="d" direction="in" name="volume"/></method>
    <method name="SetShuffle"><arg type="b" direction="in" name="shuffle"/></method>
    <method name="SetRepeat"><arg type="s" direction="in" name="mode"/></method>
    <method name="PlayAlbum"><arg type="i" direction="in" name="album_id"/></method>
    <method name="PlayArtist"><arg type="i" direction="in" name="artist_id"/></method>
    <method name="PlayPlaylist"><arg type="i" direction="in" name="playlist_id"/></method>
    <method name="PlayTrack"><arg type="i" direction="in" name="track_id"/></method>
    <method name="PlayTracks"><arg type="ai" direction="in" name="track_ids"/></method>
    <method name="PlayTracksShuffled"><arg type="ai" direction="in" name="track_ids"/></method>
    <method name="Enqueue">
      <arg type="ai" direction="in" name="track_ids"/>
      <arg type="b" direction="in" name="next_up"/>
    </method>
    <method name="ClearQueue"/>
    <method name="PlayStream"><arg type="s" direction="in" name="url"/></method>
    <method name="Scan"><arg type="b" direction="in" name="force"/></method>
    <method name="NotifyChanged"/>
    <method name="SetTheme"><arg type="s" direction="in" name="scheme"/><arg type="s" direction="out" name="applied"/></method>
  </interface>
</node>"""


class MusikaService:
    def __init__(self, library, player, window, connection=None) -> None:
        self.library = library
        self.player = player
        self.window = window
        self._bus = connection
        self._registration = None
        if self._bus is None:
            try:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            except GLib.Error as exc:
                print(
                    f"Musika: no session bus, controller disabled: {exc.message}",
                    file=sys.stderr,
                )
                return

        node = Gio.DBusNodeInfo.new_for_xml(XML)
        try:
            self._registration = self._bus.register_object(
                OBJECT_PATH, node.interfaces[0], self._on_method_call, None, None
            )
        except GLib.Error as exc:
            print(f"Musika: could not register controller: {exc.message}", file=sys.stderr)
            self._registration = None

    def close(self) -> None:
        if self._registration is not None:
            self._bus.unregister_object(self._registration)
            self._registration = None

    # ------------------------------------------------------------------ status

    def status(self) -> dict:
        player = self.player
        current = player.current
        return {
            "running": True,
            "playing": player.playing,
            "position": round(player.position, 2),
            "duration": round(player.duration, 2),
            "volume": round(player.volume, 3),
            "muted": player.muted,
            "shuffle": player.shuffle,
            "repeat": player.repeat,
            "theme": theme.current(),
            "track": track_payload(current) if current else None,
            "queue_index": player.current_index,
            "queue": [
                {
                    "id": t.id,
                    "title": t.title,
                    "artist": t.artist,
                    "album": t.album,
                    "duration": round(t.duration or 0.0, 1),
                }
                for t in player.queue
            ],
        }

    # ------------------------------------------------------------------- calls

    def _on_method_call(
        self,
        _connection,
        _sender,
        _object_path,
        _interface_name,
        method_name,
        parameters,
        invocation,
    ) -> None:
        try:
            args = parameters.unpack() if parameters is not None else ()
            result = self._dispatch(method_name, args)
            if result is None:
                invocation.return_value(None)
            elif isinstance(result, str):
                invocation.return_value(GLib.Variant("(s)", (result,)))
            else:
                invocation.return_value(result)
        except Exception as exc:  # report library/busy errors to the caller
            invocation.return_dbus_error(
                "io.github.musika.Musika.Error", str(exc)
            )

    def _dispatch(self, method: str, args: Sequence):
        db = self.library.db
        player = self.player

        if method == "GetStatus":
            return json.dumps(self.status())

        if method == "Pause":
            player.pause()
            return None
        if method == "Resume":
            player.play()
            return None
        if method == "Toggle":
            player.toggle()
            return None
        if method == "Stop":
            player.stop()
            return None
        if method == "Next":
            player.next()
            return None
        if method == "Previous":
            player.previous()
            return None
        if method == "Seek":
            player.seek(float(args[0]))
            return None
        if method == "SetVolume":
            player.set_volume(float(args[0]))
            return None
        if method == "SetShuffle":
            player.set_shuffle(bool(args[0]))
            return None
        if method == "SetRepeat":
            player.set_repeat(str(args[0]))
            return None

        if method == "PlayAlbum":
            tracks = db.album_tracks(int(args[0]))
            if not tracks:
                raise ValueError(f"Album {args[0]} has no tracks")
            self.window.play_tracks(tracks, 0)
            return None
        if method == "PlayArtist":
            tracks = db.artist_tracks(int(args[0]))
            if not tracks:
                raise ValueError(f"Artist {args[0]} has no tracks")
            self.window.play_tracks(tracks, 0)
            return None
        if method == "PlayPlaylist":
            tracks = db.playlist_tracks(int(args[0]))
            if not tracks:
                raise ValueError(f"Playlist {args[0]} is empty")
            self.window.play_tracks(tracks, 0)
            return None
        if method == "PlayTrack":
            track = db.track(int(args[0]))
            if track is None:
                raise ValueError(f"No track with id {args[0]}")
            self.window.play_tracks([track], 0)
            return None
        if method in ("PlayTracks", "PlayTracksShuffled"):
            tracks = db.tracks_by_ids([int(i) for i in args[0]])
            if not tracks:
                raise ValueError("No valid track ids given")
            if method == "PlayTracksShuffled":
                self.window.play_shuffled(tracks)
            else:
                self.window.play_tracks(tracks, 0)
            return None

        if method == "Enqueue":
            tracks = db.tracks_by_ids([int(i) for i in args[0]])
            if not tracks:
                raise ValueError("No valid track ids given")
            player.enqueue(tracks, next_up=bool(args[1]))
            return None
        if method == "ClearQueue":
            player.clear_queue()
            return None
        if method == "PlayStream":
            self.window.play_online(str(args[0]))
            return None

        if method == "Scan":
            if not self.library.start_scan(force=bool(args[0])):
                raise ValueError("A scan is already running")
            return None
        if method == "NotifyChanged":
            self.library.emit("changed")
            return None
        if method == "SetTheme":
            return self.window.apply_theme(str(args[0]))

        raise ValueError(f"Unknown method {method}")
