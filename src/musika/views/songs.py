"""All-songs view with a sort menu."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, Gtk

from ..models import format_total_duration, plural
from ..widgets.track_row import TrackList
from .common import dim_label, title_label

SORTS = (
    ("title", "Title"),
    ("artist", "Artist"),
    ("album", "Album"),
    ("added", "Recently added"),
    ("duration", "Longest first"),
    ("year", "Year"),
)
LETTER_SORTS = {"title", "artist", "album"}


class SongsView(Gtk.Box):
    __gtype_name__ = "MusikaSongsView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.win = window
        self.library = library
        self.player = player
        self.sort_key = library.config.get("songs_sort") or "title"
        if self.sort_key not in dict(SORTS):
            self.sort_key = "title"

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.set_margin_top(18)
        header.set_margin_start(24)
        header.set_margin_end(24)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        titles.append(title_label("Songs", "title-1"))
        self.count_label = dim_label("", "body")
        titles.append(self.count_label)
        header.append(titles)

        group = Gio.SimpleActionGroup()
        for key, _label in SORTS:
            action = Gio.SimpleAction.new(f"sort-{key}", None)
            action.connect("activate", lambda _a, _p, k=key: self._set_sort(k))
            group.add_action(action)
        self.insert_action_group("songs", group)

        menu = Gio.Menu()
        for key, label in SORTS:
            menu.append(label, f"songs.sort-{key}")
        self.sort_button = Gtk.MenuButton()
        self.sort_button.set_icon_name("view-sort-descending-symbolic")
        self.sort_button.set_tooltip_text("Sort songs")
        self.sort_button.add_css_class("flat")
        self.sort_button.set_menu_model(menu)
        header.append(self.sort_button)
        self.append(header)

        self.track_list = TrackList(
            window,
            library,
            player,
            show_cover=True,
            show_album=True,
            selectable=True,
            letter_key=self.sort_key if self.sort_key in LETTER_SORTS else None,
        )
        self.track_list.connect("activate-track", self._on_activate)
        self.append(self.track_list)
        self.reload()

    def reload(self) -> None:
        tracks = self.library.db.tracks(self.sort_key)
        self.track_list.set_tracks(tracks, empty_title="No songs in your library")
        total = sum((t.duration or 0) for t in tracks)
        self.count_label.set_text(
            f"{plural(len(tracks), 'song')} • {format_total_duration(total)}"
        )

    def _set_sort(self, key: str) -> None:
        self.sort_key = key
        self.library.config.set("songs_sort", key)
        self.track_list.set_letter_key(key if key in LETTER_SORTS else None)
        self.reload()

    def _on_activate(self, _list, track) -> None:
        tracks = self.track_list.tracks()
        index = next((i for i, t in enumerate(tracks) if t.id == track.id), 0)
        self.win.play_tracks(tracks, index)
