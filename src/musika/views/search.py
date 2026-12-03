"""Search results view."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
from gi.repository import Gtk, Pango

from .. import radio
from ..models import plural
from ..ui_scale import Metrics
from ..widgets.album_tile import CompactAlbumTile
from ..widgets.cover import Cover
from ..widgets.track_row import TrackList
from .common import available_icon, dim_label, title_label


class SearchView(Gtk.Box):
    __gtype_name__ = "MusikaSearchView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.win = window
        self.library = library
        self.player = player
        self.metrics = Metrics.from_config(library.config)

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        header.set_margin_top(18)
        header.set_margin_start(24)
        header.set_margin_end(24)
        self.heading = title_label("Search", "title-1")
        self.count = dim_label("", "body")
        header.append(self.heading)
        header.append(self.count)
        self.append(header)

        self.album_scroll = Gtk.ScrolledWindow()
        self.album_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self.album_scroll.set_size_request(-1, self.metrics.compact_height)
        self.album_scroll.set_margin_start(24)
        self.album_scroll.set_margin_end(24)
        self.album_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.album_scroll.set_child(self.album_strip)
        self.append(self.album_scroll)

        self.radio_scroll = Gtk.ScrolledWindow()
        self.radio_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self.radio_scroll.set_size_request(-1, 68)
        self.radio_scroll.set_margin_start(24)
        self.radio_scroll.set_margin_end(24)
        self.radio_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.radio_scroll.set_child(self.radio_strip)
        self.append(self.radio_scroll)

        self.track_list = TrackList(window, library, player)
        self.track_list.connect("activate-track", self._on_activate)
        self.track_list.set_vexpand(True)
        self.append(self.track_list)

    def set_query(self, query: str) -> None:
        query = query.strip()
        if not query:
            self.heading.set_text("Search")
            self.count.set_text("")
            self.track_list.set_tracks([], empty_title="No results")
            self.album_scroll.set_visible(False)
            self.radio_scroll.set_visible(False)
            return

        tracks = self.library.db.search_tracks(query)
        albums = self.library.db.search_albums(query)
        stations = radio.search(query, 8)

        self.heading.set_text(f"Results for “{query}”")
        self.count.set_text(
            f"{plural(len(tracks), 'song')} • {plural(len(albums), 'album')} • "
            f"{plural(len(stations), 'station')}"
        )
        self.track_list.set_tracks(tracks, empty_title="No matching songs")

        while (child := self.album_strip.get_first_child()) is not None:
            self.album_strip.remove(child)
        for album in albums:
            self.album_strip.append(
                CompactAlbumTile(
                    album,
                    self.library.covers,
                    self.win.open_album,
                    width=self.metrics.compact_width,
                    cover_size=self.metrics.compact_cover,
                    window=self.win,
                )
            )
        self.album_scroll.set_visible(bool(albums))

        while (child := self.radio_strip.get_first_child()) is not None:
            self.radio_strip.remove(child)
        for station in stations:
            self.radio_strip.append(self._radio_tile(station))
        self.radio_scroll.set_visible(bool(stations))

    def _radio_tile(self, station) -> Gtk.Button:
        button = Gtk.Button()
        button.add_css_class("flat")
        button.add_css_class("compact-album-tile")
        button.set_tooltip_text(f"Play {station.name} live")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_valign(Gtk.Align.CENTER)
        cover = Cover(
            self.library.covers,
            44,
            async_load=True,
            icon=available_icon("audio-radio-symbolic", "radio-symbolic"),
        )
        cover.set_art(station.logo)
        box.append(cover)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        text.set_valign(Gtk.Align.CENTER)
        name = Gtk.Label(label=station.name)
        name.add_css_class("body")
        name.set_xalign(0.0)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_max_width_chars(18)
        network = Gtk.Label(label=f"{station.network} · LIVE")
        network.add_css_class("caption")
        network.add_css_class("dim-label")
        network.set_xalign(0.0)
        network.set_ellipsize(Pango.EllipsizeMode.END)
        network.set_max_width_chars(18)
        text.append(name)
        text.append(network)
        box.append(text)
        button.set_child(box)
        button.connect("clicked", lambda _b, s=station: self.win.play_radio(s))
        return button

    def _on_activate(self, _list, track) -> None:
        tracks = self.track_list.tracks()
        index = next((i for i, t in enumerate(tracks) if t.id == track.id), 0)
        self.win.play_tracks(tracks, index)
