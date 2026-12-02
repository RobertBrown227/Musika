"""Search results view."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk

from ..models import plural
from ..widgets.album_tile import CompactAlbumTile
from ..widgets.track_row import TrackList
from .common import dim_label, title_label


class SearchView(Gtk.Box):
    __gtype_name__ = "MusikaSearchView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.win = window
        self.library = library
        self.player = player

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
        self.album_scroll.set_size_request(-1, 70)
        self.album_scroll.set_margin_start(24)
        self.album_scroll.set_margin_end(24)
        self.album_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.album_scroll.set_child(self.album_strip)
        self.append(self.album_scroll)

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
            return

        tracks = self.library.db.search_tracks(query)
        albums = self.library.db.search_albums(query)

        self.heading.set_text(f"Results for “{query}”")
        self.count.set_text(
            f"{plural(len(tracks), 'song')} • {plural(len(albums), 'album')}"
        )
        self.track_list.set_tracks(tracks, empty_title="No matching songs")

        while (child := self.album_strip.get_first_child()) is not None:
            self.album_strip.remove(child)
        for album in albums:
            self.album_strip.append(
                CompactAlbumTile(album, self.library.covers, self.win.open_album)
            )
        self.album_scroll.set_visible(bool(albums))

    def _on_activate(self, _list, track) -> None:
        tracks = self.track_list.tracks()
        index = next((i for i, t in enumerate(tracks) if t.id == track.id), 0)
        self.win.play_tracks(tracks, index)
