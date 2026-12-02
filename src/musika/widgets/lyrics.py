"""Lyrics dialog with optional synced highlighting."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, GLib, Gtk

from ..lyrics import Lyrics, load_lyrics


class LyricsDialog(Adw.Dialog):
    __gtype_name__ = "MusikaLyricsDialog"

    def __init__(self, window, library, player) -> None:
        super().__init__(title="Lyrics")
        self.win = window
        self.library = library
        self.player = player
        self._lyrics = Lyrics()
        self._labels: list[Gtk.Label] = []
        self._current = -1
        self._offset = float(library.config.get("lyrics_offset") or 0.0)
        self.set_content_width(560)
        self.set_content_height(620)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        self.window_title = Adw.WindowTitle(title="Lyrics", subtitle="Lyrics stay on this device")
        header.set_title_widget(self.window_title)
        self.offset_label = Gtk.Label(label=self._offset_text())
        self.offset_label.add_css_class("dim-label")
        self.offset_label.add_css_class("caption")
        earlier = Gtk.Button(icon_name="go-previous-symbolic")
        earlier.add_css_class("flat")
        earlier.set_tooltip_text("Lyrics 0.5 s earlier")
        earlier.connect("clicked", lambda _b: self._nudge(-0.5))
        later = Gtk.Button(icon_name="go-next-symbolic")
        later.add_css_class("flat")
        later.set_tooltip_text("Lyrics 0.5 s later")
        later.connect("clicked", lambda _b: self._nudge(0.5))
        header.pack_start(earlier)
        header.pack_start(self.offset_label)
        header.pack_start(later)
        toolbar.add_top_bar(header)

        self.scrolled = Gtk.ScrolledWindow(vexpand=True)
        self.scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.body.set_margin_top(20)
        self.body.set_margin_bottom(40)
        self.body.set_margin_start(28)
        self.body.set_margin_end(28)
        self.scrolled.set_child(self.body)
        toolbar.set_content(self.scrolled)
        self.set_child(toolbar)

        player.connect("track-changed", self._on_track_changed)
        player.connect("position-changed", self._on_position_changed)
        self._render_track()

    # ------------------------------------------------------------------ state

    def _offset_text(self) -> str:
        return f"{self._offset:+.1f} s" if self._offset else "0.0 s"

    def _nudge(self, delta: float) -> None:
        self._offset = round(max(-30.0, min(30.0, self._offset + delta)), 1)
        self.library.config.set("lyrics_offset", self._offset)
        self.offset_label.set_text(self._offset_text())
        self._current = -1
        self._update_highlight(self.player.position)

    # ------------------------------------------------------------------ render

    def _clear(self) -> None:
        while (child := self.body.get_first_child()) is not None:
            self.body.remove(child)
        self._labels = []
        self._current = -1

    def _on_track_changed(self, _player) -> None:
        self._render_track()

    def _render_track(self) -> None:
        self._clear()
        track = self.player.current
        if track is None or track.is_radio:
            self.window_title.set_title("Lyrics")
            self.window_title.set_subtitle("Nothing playing")
            self._show_empty("Play a track to see its lyrics.")
            return
        self.window_title.set_title(track.title or "Untitled")
        self.window_title.set_subtitle(track.artist or "")
        self._lyrics = load_lyrics(track.path) if not track.is_stream else Lyrics()
        if not self._lyrics:
            self._show_empty(
                "No lyrics found. Add a .lrc file next to the audio file, or embed "
                "lyrics in the tags."
            )
            return
        for line in self._lyrics.lines:
            label = Gtk.Label(label=line.text)
            label.set_wrap(True)
            label.set_xalign(0.0)
            label.set_justify(Gtk.Justification.LEFT)
            label.add_css_class("lyrics-line")
            self.body.append(label)
            self._labels.append(label)
        self._current = -1
        self._update_highlight(self.player.position)

    def _show_empty(self, message: str) -> None:
        label = Gtk.Label(label=message)
        label.set_wrap(True)
        label.set_xalign(0.0)
        label.add_css_class("dim-label")
        label.add_css_class("lyrics-empty")
        self.body.append(label)
        self._labels = [label]

    # --------------------------------------------------------------- highlight

    def _on_position_changed(self, _player, position: float, _duration: float) -> None:
        self._update_highlight(position)

    def _update_highlight(self, position: float) -> None:
        if not self._lyrics.synced or not self._labels:
            return
        index = self._lyrics.index_at(position + self._offset)
        if index == self._current:
            return
        previous = self._current
        self._current = index
        if 0 <= previous < len(self._labels):
            self._labels[previous].remove_css_class("lyrics-current")
        if 0 <= index < len(self._labels):
            label = self._labels[index]
            label.add_css_class("lyrics-current")
            GLib.idle_add(self._scroll_to, label)

    def _scroll_to(self, label: Gtk.Label) -> bool:
        allocation = label.get_allocation()
        if allocation.height <= 0:
            return False
        adjustment = self.scrolled.get_vadjustment()
        viewport = self.scrolled.get_height()
        adjustment.set_value(max(0.0, allocation.y - viewport * 0.35))
        return False
