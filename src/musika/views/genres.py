"""Genre browser."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..models import format_total_duration, plural
from ..widgets.track_row import TrackList
from ..widgets.global_search import GlobalSearch
from .common import dim_label, icon_text_button, scrolled_content, title_label, view_header


class GenresView(Gtk.Box):
    __gtype_name__ = "MusikaGenresView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        header, _ = view_header("Genres")
        self.count_label = dim_label("", "body")
        header.append(self.count_label)
        content.append(header)

        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.list.add_css_class("boxed-list")
        self.list.connect("row-activated", self._on_row_activated)
        content.append(self.list)

        self.append(scrolled_content(content))
        self.reload()

    def reload(self) -> None:
        while (child := self.list.get_first_child()) is not None:
            self.list.remove(child)
        genres = self.library.db.genres()
        self.count_label.set_text(plural(len(genres), "genre"))
        for genre, count in genres:
            row = Adw.ActionRow()
            # ActionRow defaults to markup; "R&B" would otherwise vanish.
            row.set_use_markup(False)
            row.set_title(genre)
            row.set_subtitle(plural(count, "song"))
            row.set_activatable(True)
            row.genre = genre
            icon = Gtk.Image(icon_name="folder-music-symbolic")
            icon.add_css_class("dim-label")
            row.add_prefix(icon)
            arrow = Gtk.Image(icon_name="go-next-symbolic")
            arrow.add_css_class("dim-label")
            row.add_suffix(arrow)
            self.list.append(row)

    def _on_row_activated(self, _list, row) -> None:
        self.win.open_genre(row.genre)


class GenrePage(Adw.NavigationPage):
    __gtype_name__ = "MusikaGenrePage"

    def __init__(self, window, library, player, genre: str):
        super().__init__(title=genre)
        self.window = window
        self.library = library
        self.player = player

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=genre, subtitle="Genre"))
        self.search_widget = GlobalSearch(window, library)
        header.pack_end(self.search_widget)
        toolbar.add_top_bar(header)

        tracks = library.db.genre_tracks(genre)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        top.set_margin_top(16)
        top.set_margin_start(24)
        top.set_margin_end(24)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        info.append(title_label(genre, "title-1"))
        total = sum((t.duration or 0) for t in tracks)
        info.append(dim_label(f"{plural(len(tracks), 'song')} • {format_total_duration(total)}", "body"))
        top.append(info)

        play_button = icon_text_button("Play", "media-playback-start-symbolic", suggested=True)
        play_button.add_css_class("pill")
        play_button.set_valign(Gtk.Align.CENTER)
        play_button.connect("clicked", lambda _b: window.play_tracks(tracks, 0))
        top.append(play_button)
        body.append(top)

        track_list = TrackList(window, library, player, show_cover=True, show_album=True)
        track_list.set_tracks(tracks, empty_title="No songs in this genre")
        track_list.set_vexpand(True)

        def on_activate(_list, track):
            index = next((i for i, t in enumerate(tracks) if t.id == track.id), 0)
            window.play_tracks(tracks, index)

        track_list.connect("activate-track", on_activate)
        body.append(track_list)
        toolbar.set_content(body)
        self.set_child(toolbar)
