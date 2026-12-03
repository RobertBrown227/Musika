"""Albums grid and album detail page."""

from __future__ import annotations

import time

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from ..models import Album, format_total_duration, plural
from ..ui_scale import Metrics
from ..widgets.actions import HoverActions
from ..widgets.album_tile import AlbumTile, album_artist_name, compilation_badge
from ..widgets.artist_link import ArtistLink
from ..widgets.artwork_backdrop import ArtworkBackdrop
from ..widgets.global_search import GlobalSearch
from ..widgets.cover import Cover
from ..widgets.menus import album_menu, present_entity_menu
from ..widgets.stream_dialog import present_stream_search
from ..widgets.track_row import TrackList
from .common import dim_label, icon_text_button, scrolled_content, title_label, view_header

# The flow is filled in pages as the user scrolls. Building all 600+ tiles up
# front costs a second of layout work even when only the first rows are seen.
INITIAL_TILES = 96
LOAD_BATCH = 96
PREFETCH_PX = 600


def compilation_summary(albums: list[Album]) -> str:
    tracks = sum(album.track_count for album in albums)
    duration = sum(album.duration for album in albums)
    return (
        f"{plural(len(albums), 'compilation')} • {plural(tracks, 'song')} • "
        f"{format_total_duration(duration)}"
    )


class AlbumsView(Gtk.Box):
    __gtype_name__ = "MusikaAlbumsView"

    def __init__(
        self,
        window,
        library,
        player,
        *,
        title: str = "Albums",
        albums_source=None,
        summary=None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player
        self.metrics = Metrics.from_config(library.config)
        self._albums_source = albums_source or library.db.albums
        self._summary = summary or self._library_summary

        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.header, _heading = view_header(title)
        self.count_label = dim_label("", "body")
        self.header.append(self.count_label)
        self.content.append(self.header)

        self.flow = Gtk.FlowBox()
        self.flow.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.flow.set_activate_on_single_click(False)
        self.flow.connect("child-activated", self._on_child_activated)
        self.flow.set_homogeneous(False)
        self.flow.set_column_spacing(self.metrics.gap_x)
        self.flow.set_row_spacing(self.metrics.gap_y)
        self.flow.set_min_children_per_line(2)
        self.flow.set_max_children_per_line(14)
        self.flow.set_valign(Gtk.Align.START)
        self.content.append(self.flow)

        self.scroller = scrolled_content(self.content)
        self.scroller.get_vadjustment().connect("value-changed", self._on_scroll)
        self.append(self.scroller)
        self._generation = 0
        self._albums: list[Album] = []
        self._next = 0
        self._fill_target = 0
        self._fill_source = 0
        self.reload()

    def reload(self) -> None:
        self._generation += 1
        if self._fill_source:
            GLib.source_remove(self._fill_source)
            self._fill_source = 0
        while (child := self.flow.get_first_child()) is not None:
            self.flow.remove(child)
        albums = self._albums_source()
        self.count_label.set_text(self._summary(albums))
        self._albums = list(albums)
        self._next = 0
        self._fill_target = min(len(self._albums), INITIAL_TILES)
        self._fill(self._generation)

    def _on_child_activated(self, _flow, child) -> None:
        tile = child.get_child()
        album = getattr(tile, "album", None)
        if album is not None:
            self.win.open_album(album.id)

    def _near_bottom(self) -> bool:
        adjustment = self.scroller.get_vadjustment()
        upper = adjustment.get_upper()
        if upper <= 0:
            return False
        return (
            adjustment.get_value() + adjustment.get_page_size()
            >= upper - PREFETCH_PX
        )

    def _on_scroll(self, _adjustment) -> None:
        if self._next >= len(self._albums) or not self._near_bottom():
            return
        self._fill_target = min(len(self._albums), self._next + LOAD_BATCH)
        if not self._fill_source:
            self._fill_source = GLib.idle_add(self._fill, self._generation)

    def _fill(self, generation: int) -> bool:
        """Add tiles in time-boxed idle slices so the window keeps painting."""
        self._fill_source = 0
        if generation != self._generation:
            return False
        deadline = time.monotonic() + 0.008
        while self._next < self._fill_target and time.monotonic() < deadline:
            album = self._albums[self._next]
            self._next += 1
            self.flow.append(
                AlbumTile(
                    album,
                    self.library.covers,
                    self.win.open_album,
                    size=self.metrics.tile,
                    window=self.win,
                )
            )
        if self._next < self._fill_target:
            self._fill_source = GLib.idle_add(self._fill, generation)
        elif self._next < len(self._albums) and self._near_bottom():
            # A tall window may reveal the next page without a scroll event.
            self._fill_target = min(len(self._albums), self._next + LOAD_BATCH)
            self._fill_source = GLib.idle_add(self._fill, generation)
        return False

    def _library_summary(self, albums: list[Album]) -> str:
        stats = self.library.db.stats()
        return (
            f"{plural(len(albums), 'album')} • {plural(stats['tracks'], 'song')} • "
            f"{format_total_duration(stats['duration'])}"
        )


class AlbumPage(Adw.NavigationPage):
    __gtype_name__ = "MusikaAlbumPage"

    def __init__(self, window, library, player, album_id: int, focus_track_id: int | None = None):
        self.window = window
        self.library = library
        self.player = player
        album = library.db.album(album_id)
        title = album.title if album else "Album"
        super().__init__(title=title)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(
                title=title, subtitle=album_artist_name(album) if album else ""
            )
        )
        toolbar.add_top_bar(header)
        self.search_widget = GlobalSearch(window, library)
        header.pack_end(self.search_widget)

        if album is None:
            toolbar.set_content(
                Adw.StatusPage(
                    title="Album not found",
                    icon_name="dialog-question-symbolic",
                    vexpand=True,
                )
            )
            self.set_child(toolbar)
            return

        tracks = library.db.album_tracks(album_id)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        body.set_margin_top(22)
        body.set_margin_start(26)
        body.set_margin_end(26)
        body.set_margin_bottom(8)
        body.set_hexpand(True)
        body.set_vexpand(True)

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=26)
        cover = Cover(library.covers, 190, async_load=True)
        cover.set_art(album.art_path)
        cover.add_css_class("album-hero-cover")
        cover.set_valign(Gtk.Align.START)
        hero.append(cover)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        info.set_valign(Gtk.Align.CENTER)
        info.set_hexpand(True)

        album_title = title_label(album.title, "album-title")
        album_title.set_ellipsize(Pango.EllipsizeMode.NONE)
        album_title.set_wrap(True)
        album_title.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        album_title.set_max_width_chars(26)
        album_title.set_lines(3)
        info.append(album_title)

        artist_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        artist_link = ArtistLink(
            self.window,
            name=album_artist_name(album),
            artist_id=album.artist_id,
            ellipsize_chars=48,
        )
        artist_link.add_css_class("title-3")
        artist_row.append(artist_link)
        if album.is_compilation:
            artist_row.append(compilation_badge())
        info.append(artist_row)

        meta_parts = []
        if album.year:
            meta_parts.append(str(album.year))
        meta_parts.append(plural(album.track_count, "song"))
        meta_parts.append(format_total_duration(album.duration))
        info.append(dim_label("  •  ".join(meta_parts), "album-meta"))

        self.album = album
        self.actions = HoverActions(16)
        self.actions.set_state(rating=album.rating or 0, favorite=bool(album.favorite))
        self.actions.set_revealed(True)
        self.actions.set_menu_factory(lambda: album_menu(album, window, library, player))
        if self.actions.rating is not None:
            self.actions.rating.connect("changed", self._on_rating_changed)
        if self.actions.favorite is not None:
            self.actions.favorite.connect("clicked", self._on_favorite_toggled)
        info.append(self.actions)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        buttons.set_margin_top(10)
        play_button = icon_text_button("Play", "media-playback-start-symbolic", suggested=True)
        play_button.add_css_class("pill")
        play_button.connect("clicked", lambda _b: window.play_tracks(tracks, 0))
        shuffle_button = icon_text_button("Shuffle", "media-playlist-shuffle-symbolic")
        shuffle_button.add_css_class("pill")
        shuffle_button.connect("clicked", lambda _b: window.play_shuffled(tracks))
        buttons.append(play_button)
        buttons.append(shuffle_button)
        info.append(buttons)
        hero.append(info)
        body.append(hero)

        # Right-clicking the hero opens the same shared album menu as the
        # overflow button, so the edit entry is reachable without hunting.
        secondary = Gtk.GestureClick()
        secondary.set_button(Gdk.BUTTON_SECONDARY)
        secondary.connect("pressed", self._on_secondary_pressed)
        hero.add_controller(secondary)

        divider = Gtk.Box()
        divider.add_css_class("album-divider")
        body.append(divider)

        track_list = TrackList(
            window,
            library,
            player,
            show_cover=False,
            show_album=False,
            empty_title="This album has no tracks",
        )
        track_list.set_tracks(tracks)

        def on_activate(_list, track):
            index = next((i for i, t in enumerate(tracks) if t.id == track.id), 0)
            window.play_tracks(tracks, index)

        track_list.connect("activate-track", on_activate)
        body.append(track_list)
        track_list.set_vexpand(True)

        lookup = album_artist_name(album) or "Various Artists"
        find_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        find_row.set_margin_top(4)
        covers_button = icon_text_button("Find covers", "media-optical-symbolic")
        covers_button.add_css_class("pill")
        covers_button.set_tooltip_text(f"YouTube: covers of {album.title}")
        covers_button.connect(
            "clicked",
            lambda _b: present_stream_search(
                window,
                library,
                f"{lookup} {album.title} covers",
                heading="Find covers",
            ),
        )
        live_button = icon_text_button(
            "Find live versions", "audio-input-microphone-symbolic"
        )
        live_button.add_css_class("pill")
        live_button.set_tooltip_text(f"YouTube: live versions from {album.title}")
        live_button.connect(
            "clicked",
            lambda _b: present_stream_search(
                window,
                library,
                f"{lookup} {album.title} live",
                heading="Find live versions",
            ),
        )
        find_row.append(covers_button)
        find_row.append(live_button)
        body.append(find_row)

        if focus_track_id is not None:
            index = next((i for i, t in enumerate(tracks) if t.id == focus_track_id), None)
            if index is not None:
                track_list.focus_index(index)

        # The wash sits behind the whole page, including the track list, and
        # fades out before the rows start so text never sits on colour.
        backdrop = ArtworkBackdrop()
        backdrop.set_from_art(library.covers, album.art_path)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(1180)
        clamp.set_tightening_threshold(1060)
        clamp.set_hexpand(True)
        clamp.set_vexpand(True)
        clamp.set_child(body)

        overlay = Gtk.Overlay()
        overlay.set_child(backdrop)
        overlay.add_overlay(clamp)
        overlay.set_vexpand(True)
        toolbar.set_content(overlay)
        self.set_child(toolbar)

    def _on_secondary_pressed(self, _gesture, _n, x, y) -> None:
        menu, group = album_menu(self.album, self.window, self.library, self.player)
        present_entity_menu(self, menu, group, x=x, y=y)

    def _on_rating_changed(self, _trigger, value: int) -> None:
        album = self.album
        self.library.db.set_album_rating(album.id, value)
        album.rating = value
        if self.actions.rating is not None:
            self.actions.set_state(rating=value, favorite=bool(album.favorite))
        self.window.invalidate_favourites()

    def _on_favorite_toggled(self, button) -> None:
        album = self.album
        favorite = bool(button.get_active())
        self.library.db.set_album_favorite(album.id, favorite)
        album.favorite = favorite
        self.actions.set_state(rating=album.rating or 0, favorite=favorite)
        self.window.invalidate_favourites()
