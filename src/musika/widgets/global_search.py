"""Global search entry with live, grouped suggestions.

One instance sits in every page header so search is available from any screen.
Typing queries the library directly (debounced) and shows artists, albums,
songs, genres and playlists; Enter opens the full results view.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Graphene, Gtk, Pango

from .. import radio
from ..models import plural
from .album_tile import album_artist_name
from .cover import Cover

# Long enough that suggestions appear when typing pauses, not between keys.
DEBOUNCE_MS = 190
LIMITS = {"artists": 3, "albums": 4, "songs": 5, "genres": 3, "playlists": 3, "radio": 4}


class GlobalSearch(Gtk.Box):
    __gtype_name__ = "MusikaGlobalSearch"

    def __init__(self, window, library) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL)
        self.win = window
        self.library = library
        self._source = 0
        self._silent = False
        self.add_css_class("global-search")

        self.entry = Gtk.SearchEntry()
        self.entry.set_placeholder_text("Search songs, albums, artists, radio")
        self.entry.set_size_request(300, -1)
        self.entry.connect("search-changed", self._on_changed)
        self.entry.connect("activate", self._on_activate)
        self.entry.connect("stop-search", self._on_stop)
        self.append(self.entry)

        self.popover = Gtk.Popover()
        # Parent to the container, not the composite SearchEntry: parenting a
        # popover into a Gtk.SearchEntry disturbs its internal allocation.
        self.popover.set_parent(self)
        self.popover.set_position(Gtk.PositionType.BOTTOM)
        self.popover.set_has_arrow(False)
        self.popover.set_can_focus(False)
        # A modal popover grabs the keyboard, which would take typing away from
        # the entry as soon as suggestions appear. Stay non-modal so the entry
        # keeps focus; dismissal is handled explicitly instead.
        self.popover.set_autohide(False)
        self.popover.add_css_class("search-popover")

        self.results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_max_content_height(430)
        self.scroller.set_propagate_natural_height(True)
        self.scroller.set_can_focus(False)
        self.results.set_can_focus(False)
        self.scroller.set_child(self.results)
        self.popover.set_child(self.scroller)

        focus = Gtk.EventControllerFocus()
        focus.connect("leave", self._on_focus_leave)
        self.entry.add_controller(focus)

        # Non-modal popovers do not dismiss themselves, so close on any click
        # in the window outside this widget.
        self._press = Gtk.GestureClick()
        self._press.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        self._press.connect("pressed", self._on_press)
        self._press_root = None
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)

        self.connect("destroy", self._on_destroy)

    # ------------------------------------------------------------------ state

    def text(self) -> str:
        return self.entry.get_text()

    def clear(self) -> None:
        self.set_text("")
        self.popover.popdown()

    def set_text(self, text: str) -> None:
        # Programmatic changes (e.g. opening the results view) must not pop
        # the suggestion list open again.
        self._silent = True
        self.entry.set_text(text)
        self._silent = False

    def focus(self) -> None:
        self.entry.grab_focus()

    def _on_destroy(self, *_args) -> None:
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0
        self._detach_press()
        self.popover.unparent()

    def _on_map(self, _widget) -> None:
        root = self.get_root()
        if root is None or root is self._press_root:
            return
        self._detach_press()
        root.add_controller(self._press)
        self._press_root = root

    def _on_unmap(self, _widget) -> None:
        self._detach_press()

    def _detach_press(self) -> None:
        if self._press_root is not None:
            self._press_root.remove_controller(self._press)
            self._press_root = None

    def _on_press(self, _gesture, _n_press, x: float, y: float) -> None:
        if not self.popover.get_visible():
            return
        root = self._press_root
        ok, bounds = self.compute_bounds(root) if root is not None else (False, None)
        if ok and bounds.contains_point(Graphene.Point().init(x, y)):
            return
        self.popover.popdown()

    def _on_focus_leave(self, _controller) -> None:
        if self.popover.get_visible():
            self.popover.popdown()

    def _refocus_entry(self) -> bool:
        if self.get_mapped():
            self.entry.grab_focus()
        return False

    def _on_stop(self, _entry) -> None:
        self.popover.popdown()

    # ----------------------------------------------------------------- search

    def _on_changed(self, _entry) -> None:
        if self._silent:
            return
        if self._source:
            GLib.source_remove(self._source)
            self._source = 0
        query = self.entry.get_text().strip()
        if not query:
            self.popover.popdown()
            return
        self._source = GLib.timeout_add(DEBOUNCE_MS, self._run, query)

    def _run(self, query: str) -> bool:
        self._source = 0
        db = self.library.db
        artists = db.search_artists(query, LIMITS["artists"])
        albums = db.search_albums(query, LIMITS["albums"])
        tracks = db.search_tracks(query, LIMITS["songs"])
        genres = db.search_genres(query, LIMITS["genres"])
        playlists = db.search_playlists(query, LIMITS["playlists"])
        stations = radio.search(query, LIMITS["radio"])

        self._clear_results()
        self.scroller.get_vadjustment().set_value(0)
        shown = 0
        if stations:
            self._section("Radio")
            for station in stations:
                self._row(
                    title=station.name,
                    subtitle=f"{station.network} · LIVE",
                    art=station.logo,
                    action=lambda s=station: self._play_radio(s),
                )
                shown += 1
        if artists:
            self._section("Artists")
            for artist in artists:
                self._row(
                    icon="avatar-default-symbolic",
                    title=artist.name,
                    subtitle=f"{plural(artist.album_count, 'album')} • "
                    f"{plural(artist.track_count, 'song')}",
                    action=lambda a=artist: self._open_artist(a.id),
                )
                shown += 1
        if albums:
            self._section("Albums")
            for album in albums:
                subtitle = album_artist_name(album)
                if album.year:
                    subtitle = f"{subtitle} • {album.year}"
                self._row(
                    title=album.title,
                    subtitle=subtitle,
                    art=album.art_path,
                    action=lambda a=album: self._open_album(a.id),
                )
                shown += 1
        if tracks:
            self._section("Songs")
            for track in tracks:
                subtitle = track.artist or ""
                if track.album:
                    subtitle = f"{subtitle} • {track.album}" if subtitle else track.album
                self._row(
                    icon="audio-x-generic-symbolic",
                    title=track.title,
                    subtitle=subtitle,
                    action=lambda t=track: self._play(t),
                )
                shown += 1
        if genres:
            self._section("Genres")
            for name, count in genres:
                self._row(
                    icon="emblem-music-symbolic",
                    title=name,
                    subtitle=plural(count, "song"),
                    action=lambda n=name: self._open_genre(n),
                )
                shown += 1
        if playlists:
            self._section("Playlists")
            for playlist in playlists:
                self._row(
                    icon="view-list-symbolic",
                    title=playlist.name,
                    subtitle=plural(playlist.track_count, "song"),
                    action=lambda p=playlist: self._open_playlist(p.id),
                )
                shown += 1

        if not shown:
            empty = Gtk.Label(label=f"No matches for “{query}”")
            empty.add_css_class("dim-label")
            empty.add_css_class("search-empty")
            empty.set_xalign(0.0)
            self.results.append(empty)

        if not self.popover.get_visible():
            self.popover.popup()
        return False

    # ------------------------------------------------------------------ rows

    def _clear_results(self) -> None:
        while (child := self.results.get_first_child()) is not None:
            self.results.remove(child)

    def _section(self, title: str) -> None:
        label = Gtk.Label(label=title)
        label.add_css_class("search-section")
        label.set_xalign(0.0)
        self.results.append(label)

    def _row(self, *, title: str, subtitle: str = "", icon: str | None = None,
             art: str | None = None, action) -> None:
        button = Gtk.Button()
        button.add_css_class("flat")
        button.add_css_class("search-row")
        button.set_hexpand(True)
        button.set_can_focus(False)
        button.set_tooltip_text(title)

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        content.set_valign(Gtk.Align.CENTER)

        if art is not None:
            cover = Cover(self.library.covers, 34, async_load=True)
            cover.set_art(art)
            content.append(cover)
        elif icon:
            image = Gtk.Image(icon_name=icon, pixel_size=18)
            image.add_css_class("dim-label")
            image.set_size_request(34, -1)
            content.append(image)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        text.set_valign(Gtk.Align.CENTER)
        text.set_hexpand(True)
        title_label = Gtk.Label(label=title)
        title_label.add_css_class("search-row-title")
        title_label.set_xalign(0.0)
        title_label.set_ellipsize(Pango.EllipsizeMode.END)
        title_label.set_max_width_chars(42)
        text.append(title_label)
        if subtitle:
            subtitle_label = Gtk.Label(label=subtitle)
            subtitle_label.add_css_class("dim-label")
            subtitle_label.add_css_class("caption")
            subtitle_label.set_xalign(0.0)
            subtitle_label.set_ellipsize(Pango.EllipsizeMode.END)
            subtitle_label.set_max_width_chars(48)
            text.append(subtitle_label)
        content.append(text)
        button.set_child(content)

        def on_clicked(_button) -> None:
            self.popover.popdown()
            self.entry.set_text("")
            # Clicking the popover can leave its surface holding the keyboard;
            # make sure typing continues in the entry afterwards.
            GLib.idle_add(self._refocus_entry)
            action()

        button.connect("clicked", on_clicked)
        self.results.append(button)

    # --------------------------------------------------------------- actions

    def _open_artist(self, artist_id: int) -> None:
        self.win.open_artist(artist_id)

    def _open_album(self, album_id: int) -> None:
        self.win.open_album(album_id)

    def _open_genre(self, genre: str) -> None:
        self.win.open_genre(genre)

    def _open_playlist(self, playlist_id: int) -> None:
        self.win.open_playlist(playlist_id)

    def _play(self, track) -> None:
        self.win.play_tracks([track], 0)

    def _play_radio(self, station) -> None:
        self.win.play_radio(station)

    def _on_activate(self, _entry) -> None:
        query = self.entry.get_text().strip()
        if not query:
            return
        self.popover.popdown()
        self.win.show_search(query)
