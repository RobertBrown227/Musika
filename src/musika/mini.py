"""Compact always-available mini player window."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, GLib, Gtk, Pango

from . import APP_ICON
from .models import format_duration
from .widgets.cover import Cover


class MiniPlayer(Gtk.Window):
    __gtype_name__ = "MusikaMiniPlayer"

    def __init__(self, main_window, library, player):
        super().__init__(application=main_window.get_application())
        self.main = main_window
        self.library = library
        self.player = player
        self._dragging = False
        self._duration = 0.0
        self._handlers: list[int] = []

        self.set_title("Musika")
        self.set_icon_name(APP_ICON)
        self.set_decorated(False)
        self.set_resizable(False)
        self.set_default_size(380, 164)
        self.add_css_class("mini-player-window")

        handle = Gtk.WindowHandle()
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        card.add_css_class("mini-player-card")
        handle.set_child(card)
        self.set_child(handle)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.cover = Cover(library.covers, 54, async_load=True)
        top.append(self.cover)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        info.set_valign(Gtk.Align.CENTER)
        info.set_hexpand(True)
        self.title = Gtk.Label(label="Nothing playing")
        self.title.add_css_class("heading")
        self.title.set_xalign(0.0)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        self.title.set_max_width_chars(28)
        self.artist = Gtk.Label(label="")
        self.artist.add_css_class("caption")
        self.artist.add_css_class("dim-label")
        self.artist.set_xalign(0.0)
        self.artist.set_ellipsize(Pango.EllipsizeMode.END)
        self.artist.set_max_width_chars(28)
        info.append(self.title)
        info.append(self.artist)
        top.append(info)

        expand = Gtk.Button(icon_name="view-restore-symbolic")
        expand.add_css_class("flat")
        expand.add_css_class("circular")
        expand.set_tooltip_text("Back to the full window")
        expand.connect("clicked", lambda _b: self.main.show_main())
        top.append(expand)

        close = Gtk.Button(icon_name="window-close-symbolic")
        close.add_css_class("flat")
        close.add_css_class("circular")
        close.set_tooltip_text("Close mini player")
        close.connect("clicked", lambda _b: self.main.show_main())
        top.append(close)
        card.append(top)

        seek_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.elapsed = Gtk.Label(label="0:00")
        self.elapsed.add_css_class("caption")
        self.elapsed.add_css_class("dim-label")
        self.elapsed.set_size_request(38, -1)
        self.elapsed.set_xalign(1.0)
        self.total = Gtk.Label(label="0:00")
        self.total.add_css_class("caption")
        self.total.add_css_class("dim-label")
        self.total.set_size_request(38, -1)
        self.total.set_xalign(0.0)
        self.seek = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL)
        self.seek.set_adjustment(Gtk.Adjustment(lower=0.0, upper=1.0, value=0.0))
        self.seek.set_draw_value(False)
        self.seek.set_hexpand(True)
        self.seek.set_sensitive(False)
        gesture = Gtk.GestureClick()
        gesture.connect("pressed", self._on_seek_pressed)
        gesture.connect("released", self._on_seek_released)
        self.seek.add_controller(gesture)
        seek_row.append(self.elapsed)
        seek_row.append(self.seek)
        seek_row.append(self.total)
        card.append(seek_row)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        controls.set_halign(Gtk.Align.CENTER)
        self.prev_button = self._button("media-skip-backward-symbolic", "Previous")
        self.prev_button.connect("clicked", lambda _b: self.player.previous())
        self.play_button = Gtk.Button()
        self.play_button.add_css_class("circular")
        self.play_button.add_css_class("suggested")
        self.play_button.set_size_request(38, 38)
        self.play_icon = Gtk.Image(icon_name="media-playback-start-symbolic", pixel_size=16)
        self.play_button.set_child(self.play_icon)
        self.play_button.connect("clicked", lambda _b: self.player.toggle())
        self.next_button = self._button("media-skip-forward-symbolic", "Next")
        self.next_button.connect("clicked", lambda _b: self.player.next())
        controls.append(self.prev_button)
        controls.append(self.play_button)
        controls.append(self.next_button)
        card.append(controls)

        for signal, handler in (
            ("track-changed", self._on_track_changed),
            ("playing-changed", self._on_playing_changed),
            ("position-changed", self._on_position_changed),
        ):
            self._handlers.append(player.connect(signal, handler))

        self.connect("close-request", self._on_close_request)
        self.connect("destroy", self._on_destroy)
        self._on_track_changed(self.player)
        self._on_playing_changed(self.player, self.player.playing)

    @staticmethod
    def _button(icon: str, tooltip: str) -> Gtk.Button:
        button = Gtk.Button(icon_name=icon)
        button.add_css_class("flat")
        button.add_css_class("circular")
        button.set_tooltip_text(tooltip)
        return button

    # ------------------------------------------------------------------ signals

    def _on_track_changed(self, _player) -> None:
        track = self.player.current
        if track is None:
            self.title.set_text("Nothing playing")
            self.artist.set_text("")
            self.cover.set_art(None)
            self.seek.set_sensitive(False)
            self.elapsed.set_text("0:00")
            self.total.set_text("0:00")
            self.seek.set_value(0.0)
            self._duration = 0.0
            return
        self.title.set_text(track.title or "Untitled")
        self.artist.set_text(track.artist or "")
        self.cover.set_art(track.art_path)
        if track.is_radio:
            self._duration = 0.0
            self.total.set_text(track.artist or "Radio")
            self.elapsed.set_text("LIVE")
            self.seek.set_sensitive(False)
            self.seek.set_value(0.0)
            return
        self._duration = float(track.duration or 0.0)
        self.total.set_text(format_duration(self._duration))
        self.elapsed.set_text("0:00")
        self.seek.set_sensitive(self._duration > 0)
        self.seek.set_value(0.0)

    def _on_playing_changed(self, _player, playing: bool) -> None:
        self.play_icon.set_from_icon_name(
            "media-playback-pause-symbolic" if playing else "media-playback-start-symbolic"
        )

    def _on_position_changed(self, _player, position: float, duration: float) -> None:
        if duration > 0 and abs(duration - self._duration) > 0.5:
            self._duration = duration
            self.total.set_text(format_duration(duration))
        self.elapsed.set_text(format_duration(position))
        if not self._dragging and self._duration > 0:
            self.seek.set_value(max(0.0, min(1.0, position / self._duration)))

    def _on_seek_pressed(self, _gesture, _n, _x, _y) -> None:
        self._dragging = True

    def _on_seek_released(self, _gesture, _n, _x, _y) -> None:
        self._dragging = False
        self.player.seek_fraction(self.seek.get_value())

    def _on_close_request(self, *_args) -> bool:
        GLib.idle_add(self.main.show_main)
        return True

    def _on_destroy(self, _window) -> None:
        for handler in self._handlers:
            try:
                self.player.disconnect(handler)
            except Exception:
                pass
        self._handlers.clear()
