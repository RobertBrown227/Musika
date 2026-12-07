"""Lyrics dialog with optional synced highlighting."""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, GLib, Gtk

from .. import lrclib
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
        self._fetching = False
        self._lrclib_id = 0
        self._source = ""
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

        self.web_button = Gtk.MenuButton()
        self.web_button.set_icon_name("globe-symbolic")
        self.web_button.set_tooltip_text("Fetch lyrics from LRCLIB")
        self.web_button.add_css_class("flat")
        web_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        web_box.set_margin_top(8)
        web_box.set_margin_bottom(8)
        web_box.set_margin_start(8)
        web_box.set_margin_end(8)
        fetch = Gtk.Button(label="Fetch for this track")
        fetch.add_css_class("flat")
        fetch.set_halign(Gtk.Align.START)
        fetch.connect("clicked", lambda _b: self._fetch_metadata())
        link = Gtk.Button(label="Fetch LRCLIB link…")
        link.add_css_class("flat")
        link.set_halign(Gtk.Align.START)
        link.connect("clicked", lambda _b: self._ask_link())
        web_box.append(fetch)
        web_box.append(link)
        web_popover = Gtk.Popover()
        web_popover.set_child(web_box)
        self.web_button.set_popover(web_popover)
        header.pack_end(self.web_button)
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
        self._lrclib_id = 0
        self._source = ""
        local = (
            load_lyrics(track.path)
            if not track.is_stream and track.path
            else Lyrics()
        )
        if local:
            label = "Local .lrc" if local.source == "lrc" else "Embedded tags"
            self._show_lyrics(local, label)
            return
        cached = (
            lrclib.load_cache(track)
            if not track.is_stream and track.path
            else None
        )
        if cached is not None:
            self._apply_record(cached, cached=True)
            return
        self._show_empty(
            "No local lyrics found. Fetch synced lyrics from LRCLIB, or add a "
            ".lrc file next to the audio file.",
            offer_fetch=self._can_fetch(track),
        )

    @staticmethod
    def _can_fetch(track) -> bool:
        return bool(
            track is not None
            and not track.is_stream
            and not track.is_radio
            and (track.title or "").strip()
            and (track.artist or "").strip()
        )

    def _set_subtitle(self, label: str) -> None:
        track = self.player.current
        artist = (track.artist or "") if track is not None else ""
        self.window_title.set_subtitle(
            f"{artist} · {label}" if artist else label
        )

    def _show_lyrics(self, lyrics: Lyrics, label: str) -> None:
        self._clear()
        self._lyrics = lyrics
        self._source = lyrics.source
        for line in lyrics.lines:
            widget = Gtk.Label(label=line.text)
            widget.set_wrap(True)
            widget.set_xalign(0.0)
            widget.set_justify(Gtk.Justification.LEFT)
            widget.add_css_class("lyrics-line")
            self.body.append(widget)
            self._labels.append(widget)
        self._current = -1
        self._set_subtitle(label)
        self._update_highlight(self.player.position)

    def _show_empty(
        self, message: str, *, offer_fetch: bool = False
    ) -> None:
        self._clear()
        self._lyrics = Lyrics()
        label = Gtk.Label(label=message)
        label.set_wrap(True)
        label.set_xalign(0.0)
        label.add_css_class("dim-label")
        label.add_css_class("lyrics-empty")
        self.body.append(label)
        self._labels = [label]
        if not offer_fetch:
            return
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_margin_top(8)
        fetch = Gtk.Button(label="Fetch from LRCLIB")
        fetch.add_css_class("suggested-action")
        fetch.add_css_class("pill")
        fetch.connect("clicked", lambda _b: self._fetch_metadata())
        link = Gtk.Button(label="Paste LRCLIB link…")
        link.add_css_class("flat")
        link.add_css_class("pill")
        link.connect("clicked", lambda _b: self._ask_link())
        actions.append(fetch)
        actions.append(link)
        self.body.append(actions)

    # ------------------------------------------------------------- LRCLIB

    def _apply_record(self, record, *, cached: bool = False) -> None:
        self._lrclib_id = int(record.id or 0)
        if record.instrumental:
            self._show_empty("LRCLIB marks this track as instrumental.")
            self._set_subtitle("LRCLIB · instrumental")
            return
        lyrics = lrclib.to_lyrics(record)
        if not lyrics:
            self._show_empty("LRCLIB has no lyrics text for this track.")
            self._set_subtitle("LRCLIB · no lyrics")
            return
        label = "LRCLIB · cached" if cached else "LRCLIB"
        if lyrics.synced:
            label += " · synced"
        self._show_lyrics(lyrics, label)

    def _fetch_metadata(self) -> None:
        track = self.player.current
        if not self._can_fetch(track):
            return
        popover = self.web_button.get_popover()
        if popover is not None:
            popover.popdown()
        self._start_fetch(track, None)

    def _ask_link(self) -> None:
        popover = self.web_button.get_popover()
        if popover is not None:
            popover.popdown()
        entry = Gtk.Entry()
        entry.set_placeholder_text("https://lrclib.net/tracks/2730063")
        dialog = Adw.AlertDialog(
            heading="Fetch lyrics from LRCLIB",
            body="Paste an LRCLIB track link, or its numeric track id.",
        )
        dialog.set_extra_child(entry)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("fetch", "Fetch")
        dialog.set_response_appearance(
            "fetch", Adw.ResponseAppearance.SUGGESTED
        )
        dialog.set_default_response("fetch")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_link_response, entry)
        dialog.present(self)

    def _on_link_response(self, _dialog, response: str, entry: Gtk.Entry) -> None:
        if response != "fetch":
            return
        track = self.player.current
        if not self._can_fetch(track):
            return
        value = entry.get_text().strip()
        if not value:
            return
        self._start_fetch(track, value)

    def _start_fetch(self, track, reference: str | None) -> None:
        if self._fetching:
            return
        self._fetching = True
        self.web_button.set_sensitive(False)
        self._set_subtitle("Searching LRCLIB…")

        def work() -> None:
            record = None
            error = ""
            try:
                record = (
                    lrclib.fetch_by_id(reference)
                    if reference
                    else lrclib.fetch_for_track(track)
                )
                if record is not None:
                    lrclib.save_cache(track, record)
            except Exception as exc:  # network/API failure is not fatal
                error = str(exc) or "LRCLIB lookup failed"
            GLib.idle_add(self._on_fetch_done, track, record, error)

        threading.Thread(
            target=work, name="musika-lrclib", daemon=True
        ).start()

    def _on_fetch_done(self, track, record, error: str) -> bool:
        self._fetching = False
        self.web_button.set_sensitive(True)
        current = self.player.current
        if (
            current is None
            or current.id != track.id
            or current.path != track.path
        ):
            return False
        if error or record is None:
            if not self._lyrics:
                self._show_empty(
                    error or "No LRCLIB lyrics matched this track.",
                    offer_fetch=True,
                )
            self._set_subtitle(
                "LRCLIB lookup failed" if error else "No LRCLIB match"
            )
            return False
        self._apply_record(record)
        return False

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
