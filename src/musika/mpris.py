"""MPRIS v2 service: media keys, desktop media widgets and playerctl."""

from __future__ import annotations

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib

from .models import Track

BUS_NAME = "org.mpris.MediaPlayer2.musika"
OBJECT_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
ROOT_IFACE = "org.mpris.MediaPlayer2"

XML = """<node>
  <interface name="org.mpris.MediaPlayer2">
    <method name="Raise"/>
    <method name="Quit"/>
    <property name="CanQuit" type="b" access="read"/>
    <property name="CanRaise" type="b" access="read"/>
    <property name="HasTrackList" type="b" access="read"/>
    <property name="Identity" type="s" access="read"/>
    <property name="DesktopEntry" type="s" access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes" type="as" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Next"/>
    <method name="Previous"/>
    <method name="Pause"/>
    <method name="PlayPause"/>
    <method name="Stop"/>
    <method name="Play"/>
    <method name="Seek"><arg type="x" direction="in"/></method>
    <method name="SetPosition"><arg type="o" direction="in"/><arg type="x" direction="in"/></method>
    <method name="OpenUri"><arg type="s" direction="in"/></method>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="LoopStatus" type="s" access="readwrite"/>
    <property name="Rate" type="d" access="readwrite"/>
    <property name="Shuffle" type="b" access="readwrite"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Volume" type="d" access="readwrite"/>
    <property name="Position" type="x" access="read"/>
    <property name="MinimumRate" type="d" access="read"/>
    <property name="MaximumRate" type="d" access="read"/>
    <property name="CanGoNext" type="b" access="read"/>
    <property name="CanGoPrevious" type="b" access="read"/>
    <property name="CanPlay" type="b" access="read"/>
    <property name="CanPause" type="b" access="read"/>
    <property name="CanSeek" type="b" access="read"/>
    <property name="CanControl" type="b" access="read"/>
  </interface>
</node>"""

LOOP_TO_MODE = {"None": "off", "Track": "one", "Playlist": "all"}
MODE_TO_LOOP = {"off": "None", "one": "Track", "all": "Playlist"}


class MprisService:
    def __init__(self, connection, library, player, window) -> None:
        self._conn = connection
        self._library = library
        self._player = player
        self._window = window
        self._registrations: list[int] = []
        self._name_id = 0
        self._handlers: list[int] = []

        node = Gio.DBusNodeInfo.new_for_xml(XML)
        for interface in node.interfaces:
            registration = connection.register_object(
                OBJECT_PATH,
                interface,
                self._on_method_call,
                self._get_property,
                self._set_property,
            )
            self._registrations.append(registration)
        self._name_id = Gio.bus_own_name_on_connection(
            connection, BUS_NAME, Gio.BusNameOwnerFlags.NONE, None, None
        )
        self._connect_player()

    # ------------------------------------------------------------------ player

    def _connect_player(self) -> None:
        player = self._player
        self._handlers.append(
            player.connect("playing-changed", lambda *_: self._emit_playing())
        )
        self._handlers.append(
            player.connect("track-changed", lambda *_: self._emit_track())
        )
        self._handlers.append(
            player.connect("queue-changed", lambda *_: self._emit_queue())
        )
        self._handlers.append(
            player.connect("volume-changed", self._on_volume_changed)
        )
        self._handlers.append(
            player.connect("shuffle-changed", self._on_shuffle_changed)
        )
        self._handlers.append(
            player.connect("repeat-changed", self._on_repeat_changed)
        )

    def _on_volume_changed(self, _player, volume: float) -> None:
        self._emit(PLAYER_IFACE, {"Volume": GLib.Variant("d", float(volume))})

    def _on_shuffle_changed(self, _player, shuffle: bool) -> None:
        self._emit(PLAYER_IFACE, {"Shuffle": GLib.Variant("b", bool(shuffle))})

    def _on_repeat_changed(self, _player, mode: str) -> None:
        self._emit(
            PLAYER_IFACE,
            {"LoopStatus": GLib.Variant("s", MODE_TO_LOOP.get(mode, "None"))},
        )

    def _emit_playing(self) -> None:
        self._emit(
            PLAYER_IFACE,
            {
                "PlaybackStatus": GLib.Variant("s", self._playback_status()),
                "Position": GLib.Variant("x", self._position_us()),
            },
        )

    def _emit_track(self) -> None:
        self._emit(
            PLAYER_IFACE,
            {
                "Metadata": self._metadata(),
                "PlaybackStatus": GLib.Variant("s", self._playback_status()),
                "Position": GLib.Variant("x", self._position_us()),
                "CanGoNext": GLib.Variant("b", self._can_skip()),
                "CanGoPrevious": GLib.Variant("b", self._can_skip()),
            },
        )

    def _emit_queue(self) -> None:
        self._emit(
            PLAYER_IFACE,
            {
                "CanGoNext": GLib.Variant("b", self._can_skip()),
                "CanGoPrevious": GLib.Variant("b", self._can_skip()),
            },
        )

    def _emit(self, interface: str, changed: dict[str, GLib.Variant]) -> None:
        self._conn.emit_signal(
            None,
            OBJECT_PATH,
            "org.freedesktop.DBus.Properties",
            "PropertiesChanged",
            GLib.Variant("(sa{sv}as)", (interface, changed, [])),
        )

    # ----------------------------------------------------------------- helpers

    def _playback_status(self) -> str:
        if self._player.playing:
            return "Playing"
        if self._player.current is not None:
            return "Paused"
        return "Stopped"

    def _position_us(self) -> int:
        return int(max(0.0, self._player.position) * 1_000_000)

    def _can_skip(self) -> bool:
        return bool(self._player.queue)

    def _track_path(self, track: Track | None) -> str:
        if track is None:
            return "/org/mpris/MediaPlayer2/TrackList/NoTrack"
        return f"/io/github/musika/Musika/track/{track.id}"

    def _metadata(self) -> GLib.Variant:
        track = self._player.current
        if track is None:
            return GLib.Variant(
                "a{sv}",
                {"mpris:trackid": GLib.Variant("o", self._track_path(None))},
            )
        data: dict[str, GLib.Variant] = {
            "mpris:trackid": GLib.Variant("o", self._track_path(track)),
            "mpris:length": GLib.Variant("x", int((track.duration or 0.0) * 1_000_000)),
            "xesam:title": GLib.Variant("s", track.title or "Untitled"),
            "xesam:url": GLib.Variant("s", GLib.filename_to_uri(track.path, None)),
        }
        if track.artist:
            data["xesam:artist"] = GLib.Variant("as", [track.artist])
        if track.album:
            data["xesam:album"] = GLib.Variant("s", track.album)
        if track.genre:
            data["xesam:genre"] = GLib.Variant("as", [track.genre])
        if track.track_no:
            data["xesam:trackNumber"] = GLib.Variant("i", track.track_no)
        if track.disc_no:
            data["xesam:discNumber"] = GLib.Variant("i", track.disc_no)
        if track.art_path:
            data["mpris:artUrl"] = GLib.Variant(
                "s", GLib.filename_to_uri(track.art_path, None)
            )
        return GLib.Variant("a{sv}", data)

    # ----------------------------------------------------------------- methods

    def _on_method_call(
        self,
        _conn,
        _sender,
        _path,
        interface,
        method,
        params,
        invocation,
    ) -> None:
        try:
            args = params.unpack() if params is not None else ()
            if interface == ROOT_IFACE:
                if method == "Raise":
                    self._window.show_main()
                elif method == "Quit":
                    self._window.quit_app()
            elif interface == PLAYER_IFACE:
                self._player_method(method, args)
            invocation.return_value(None)
        except Exception as exc:
            invocation.return_dbus_error("io.github.musika.Musika.Error", str(exc))

    def _player_method(self, method: str, args) -> None:
        player = self._player
        if method == "Play":
            player.play()
        elif method == "Pause":
            player.pause()
        elif method == "PlayPause":
            player.toggle()
        elif method == "Stop":
            player.stop()
        elif method == "Next":
            player.next()
        elif method == "Previous":
            player.previous()
        elif method == "Seek":
            offset = int(args[0]) / 1_000_000
            player.seek(player.position + offset)
            self._emit(PLAYER_IFACE, {"Position": GLib.Variant("x", self._position_us())})
        elif method == "SetPosition":
            track_path, position = args[0], int(args[1])
            current = player.current
            if current is not None and track_path == self._track_path(current):
                player.seek(position / 1_000_000)
                self._emit(
                    PLAYER_IFACE, {"Position": GLib.Variant("x", self._position_us())}
                )
        elif method == "OpenUri":
            self._open_uri(str(args[0]))
        else:
            raise ValueError(f"Unknown method {method}")

    def _open_uri(self, uri: str) -> None:
        if not uri.startswith("file://"):
            raise ValueError("Only file:// URIs are supported")
        path = GLib.filename_from_uri(uri)[0]
        track = self._library.db.track_by_path(path)
        if track is None:
            raise ValueError("That file is not in the Musika library")
        self._window.play_tracks([track], 0)

    # -------------------------------------------------------------- properties

    def _get_property(self, _conn, _sender, _path, interface, name):
        player = self._player
        if interface == ROOT_IFACE:
            values = {
                "CanQuit": True,
                "CanRaise": True,
                "HasTrackList": False,
                "Identity": "Musika",
                "DesktopEntry": "musika",
                "SupportedUriSchemes": ["file"],
                "SupportedMimeTypes": [
                    "audio/mpeg",
                    "audio/flac",
                    "audio/ogg",
                    "audio/mp4",
                    "audio/x-wav",
                ],
            }
            if name in values:
                return GLib.Variant(
                    {"CanQuit": "b", "CanRaise": "b", "HasTrackList": "b",
                     "Identity": "s", "DesktopEntry": "s",
                     "SupportedUriSchemes": "as", "SupportedMimeTypes": "as"}[name],
                    values[name],
                )
            return None

        if interface != PLAYER_IFACE:
            return None

        if name == "PlaybackStatus":
            return GLib.Variant("s", self._playback_status())
        if name == "LoopStatus":
            return GLib.Variant("s", MODE_TO_LOOP.get(player.repeat, "None"))
        if name == "Rate":
            return GLib.Variant("d", 1.0)
        if name == "MinimumRate":
            return GLib.Variant("d", 1.0)
        if name == "MaximumRate":
            return GLib.Variant("d", 1.0)
        if name == "Shuffle":
            return GLib.Variant("b", player.shuffle)
        if name == "Metadata":
            return self._metadata()
        if name == "Volume":
            return GLib.Variant("d", float(player.volume if not player.muted else 0.0))
        if name == "Position":
            return GLib.Variant("x", self._position_us())
        if name in ("CanGoNext", "CanGoPrevious"):
            return GLib.Variant("b", self._can_skip())
        if name in ("CanPlay", "CanPause", "CanSeek", "CanControl"):
            return GLib.Variant("b", True)
        return None

    def _set_property(self, _conn, _sender, _path, interface, name, value):
        if interface != PLAYER_IFACE:
            return False
        player = self._player
        if name == "LoopStatus":
            player.set_repeat(LOOP_TO_MODE.get(value.get_string(), "off"))
            return True
        if name == "Shuffle":
            player.set_shuffle(value.get_boolean())
            return True
        if name == "Volume":
            player.set_volume(float(value.get_double()))
            return True
        if name == "Rate":
            return True
        return False

    # ----------------------------------------------------------------- shutdown

    def close(self) -> None:
        for handler in self._handlers:
            try:
                self._player.disconnect(handler)
            except Exception:
                pass
        self._handlers.clear()
        for registration in self._registrations:
            try:
                self._conn.unregister_object(registration)
            except Exception:
                pass
        self._registrations.clear()
        if self._name_id:
            Gio.bus_unown_name(self._name_id)
            self._name_id = 0
