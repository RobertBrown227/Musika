"""Listening history: recently played and most played tracks."""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..models import plural
from ..widgets.track_row import TrackList
from .common import dim_label, title_label


class HistoryView(Gtk.Box):
    __gtype_name__ = "MusikaHistoryView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        header.set_margin_top(18)
        header.set_margin_start(24)
        header.set_margin_end(24)
        header.append(title_label("History", "title-1"))
        self.summary = dim_label("", "body")
        header.append(self.summary)
        self.append(header)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)
        switcher = Gtk.StackSwitcher()
        switcher.set_stack(self.stack)
        switcher.set_halign(Gtk.Align.START)
        switcher.set_margin_top(6)
        switcher.set_margin_start(24)
        switcher.set_margin_bottom(4)
        self.append(switcher)

        self.recent = self._build_list("Nothing played yet", "Tracks you play will appear here.")
        self.most = self._build_list(
            "No play counts yet", "Play something twice and it will show up here."
        )
        self.stack.add_titled(self.recent, "recent", "Recently played")
        self.stack.add_titled(self.most, "most", "Most played")
        self.append(self.stack)
        self._last_refresh = 0.0
        player.connect("track-changed", self._on_playback_event)
        player.connect("stopped", self._on_playback_event)
        player.connect("position-changed", self._on_position)
        self.reload()

    def _on_playback_event(self, *_args) -> None:
        if self.get_mapped():
            self.reload()

    def _on_position(self, *_args) -> None:
        # A play is written when the threshold is crossed; refresh occasionally
        # so an open History page follows along.
        now = time.monotonic()
        if self.get_mapped() and now - self._last_refresh > 5.0:
            self._last_refresh = now
            self.reload()

    def _build_list(self, title: str, description: str) -> Gtk.Widget:
        listing = TrackList(
            self.win,
            self.library,
            self.player,
            empty_title=title,
            empty_description=description,
        )
        listing.connect("activate-track", self._on_activate)
        return listing

    def _on_activate(self, _list, track) -> None:
        listing = self.stack.get_visible_child()
        tracks = listing.tracks()
        index = next((i for i, item in enumerate(tracks) if item.id == track.id), 0)
        self.win.play_tracks(tracks, index)

    def reload(self) -> None:
        recent = self.library.db.recently_played(200)
        most = self.library.db.most_played(200)
        self.recent.set_tracks(
            recent,
            empty_title="Nothing played yet",
            empty_description="Tracks you play will appear here.",
        )
        self.most.set_tracks(
            most,
            empty_title="No play counts yet",
            empty_description="Play something twice and it will show up here.",
        )
        total = len(recent)
        plays = sum(track.play_count for track in most)
        self.summary.set_text(
            f"{plural(total, 'track')} played • {plural(plays, 'play')} recorded"
            if total
            else "Playback history stays on this device"
        )
