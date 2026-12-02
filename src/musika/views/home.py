"""Home — the local-first front door built from the library's own data.

Every shelf is a query against the SQLite library: recent listening, recent
albums, generated mixes, playlists and favourite artists. Nothing here talks to
a network or invents editorial content, and nothing starts playback until the
user asks for it.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from .. import radio, recommend
from ..models import format_duration, plural
from ..ui_scale import Metrics
from ..widgets.album_tile import AlbumTile
from ..widgets.artist_avatar import ArtistAvatar
from ..widgets.collection_card import CollectionCard
from ..widgets.cover import Cover
from .common import dim_label, icon_text_button, scrolled_content, title_label
from .radio import RadioTile

RECENT_LIMIT = 8
PLAYLIST_LIMIT = 8
MIX_LIMIT = 4
ART_LIMIT = 4


def _art_paths(tracks, limit: int = ART_LIMIT) -> list[str]:
    """The first distinct cover paths, in track order, for a mosaic."""
    paths: list[str] = []
    for track in tracks:
        path = getattr(track, "art_path", None)
        if path and path not in paths:
            paths.append(path)
        if len(paths) >= limit:
            break
    return paths


def _focus_within(widget: Gtk.Widget) -> bool:
    current = widget
    while current is not None:
        if current.has_focus():
            return True
        current = current.get_focus_child()
    return False


class HomeArtistCard(Gtk.Box):
    """Circular portrait plus name; click or Enter opens the artist page."""

    __gtype_name__ = "MusikaHomeArtistCard"

    def __init__(self, artist, covers, on_activate, *, size: int = 112):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.artist = artist
        self.on_activate = on_activate
        self.add_css_class("artist-card")
        self.set_size_request(size + 20, -1)
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.set_focusable(True)
        self.set_tooltip_text(artist.name)

        self.avatar = ArtistAvatar(covers, size)
        self.avatar.set_artist(artist.name, artist.image_path)
        self.append(self.avatar)

        self.name = Gtk.Label(label=artist.name)
        self.name.add_css_class("body")
        self.name.set_xalign(0.5)
        self.name.set_ellipsize(Pango.EllipsizeMode.END)
        self.name.set_max_width_chars(16)
        self.append(self.name)

        count = dim_label(plural(artist.track_count, "song"), "caption")
        count.set_xalign(0.5)
        self.append(count)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_a: self.add_css_class("hovered"))
        motion.connect("leave", lambda *_a: self._on_leave())
        self.add_controller(motion)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)

        gesture = Gtk.GestureClick()
        gesture.connect("released", self._on_clicked)
        self.add_controller(gesture)

    def _on_leave(self) -> None:
        if not _focus_within(self):
            self.remove_css_class("hovered")

    def _activate(self) -> None:
        self.on_activate()

    def _on_clicked(self, _gesture, _n, x, y) -> None:
        widget = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        while widget is not None and widget is not self:
            if isinstance(widget, (Gtk.Button, Gtk.MenuButton)):
                return
            widget = widget.get_parent()
        self._activate()

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            self._activate()
            return True
        return False


class HomeView(Gtk.Box):
    """Shelves of local listening, mixes, playlists and favourites."""

    __gtype_name__ = "MusikaHomeView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.window = window
        self.library = library
        self.player = player
        self.metrics = Metrics.from_config(library.config)
        self.section_titles: list[str] = []

        self.content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=24)
        self.scroller = scrolled_content(self.content, maximum_size=1180)
        self.empty_page = self._build_empty_page()

        self.stack = Gtk.Stack()
        self.stack.set_vexpand(True)
        self.stack.add_named(self.scroller, "shelves")
        self.stack.add_named(self.empty_page, "empty")
        self.append(self.stack)
        self.reload()

    # -- construction ----------------------------------------------------

    def _build_empty_page(self) -> Adw.StatusPage:
        page = Adw.StatusPage(
            title="Welcome to Musika",
            description="Point Musika at a folder of audio files and it will read "
            "the tags, build your library and keep home filled with your listening.",
            icon_name="audio-x-generic-symbolic",
        )
        page.set_vexpand(True)
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_halign(Gtk.Align.CENTER)
        add = icon_text_button(
            "Add Music Folder", "folder-new-symbolic", suggested=True
        )
        add.add_css_class("pill")
        add.connect("clicked", lambda _b: self.window.add_music_folder())
        box.append(add)
        page.set_child(box)
        return page

    @staticmethod
    def _clear(box: Gtk.Box) -> None:
        while (child := box.get_first_child()) is not None:
            box.remove(child)

    def _header(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.append(title_label("Home", "title-1"))
        return box

    def _add_section(self, title, children, *, see_all=None, shelf=True) -> None:
        if not children:
            return
        self.section_titles.append(title)

        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        section.add_css_class("home-section")

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.append(title_label(title, "home-section-title"))
        header.append(Gtk.Box(hexpand=True))
        if see_all:
            button = Gtk.Button(label="See all")
            button.add_css_class("flat")
            button.set_valign(Gtk.Align.CENTER)
            button.connect(
                "clicked", lambda _b, name=see_all: self.window.show_view(name)
            )
            header.append(button)
        section.append(header)

        if shelf:
            scroller = Gtk.ScrolledWindow()
            scroller.add_css_class("home-scroller")
            scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
            scroller.set_propagate_natural_height(True)
            strip = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL,
                spacing=self.metrics.gap_x,
            )
            strip.add_css_class("home-shelf")
            for child in children:
                strip.append(child)
            scroller.set_child(strip)
            section.append(scroller)
        else:
            for child in children:
                section.append(child)

        self.content.append(section)

    # -- reload ----------------------------------------------------------

    def reload(self) -> None:
        self._clear(self.content)
        self.section_titles = []

        total = self.library.db.stats().get("tracks", 0)
        if not total:
            self.stack.set_visible_child_name("empty")
            return
        self.stack.set_visible_child_name("shelves")

        self.content.append(self._header())

        resume = self._resume_card()
        if resume is not None:
            self._add_section("Continue listening", [resume], shelf=False)

        recent = self.library.db.recent_albums(RECENT_LIMIT)
        if recent:
            self._add_section(
                "Jump back in", self._album_tiles(recent), see_all="albums"
            )

        mixes = recommend.available_mixes(self.library.db, limit=MIX_LIMIT)
        if mixes:
            self._add_section("Made for you", self._mix_cards(mixes))

        playlists = self.library.db.playlists()[:PLAYLIST_LIMIT]
        if playlists:
            self._add_section(
                "Your playlists",
                self._playlist_cards(playlists),
                see_all="playlists",
            )

        favorite_radio = [
            station
            for station in radio.stations()
            if station.id in self.library.db.radio_favorite_ids()
        ]
        if favorite_radio:
            self._add_section(
                "Favourite radio",
                self._radio_tiles(favorite_radio),
                see_all="radio",
            )

        added = self.library.db.recently_added_albums(RECENT_LIMIT)
        if added:
            self._add_section("Recently added", self._album_tiles(added))

        artists = self.library.db.favorite_artists()
        if artists:
            self._add_section(
                "Favourite artists",
                self._artist_cards(artists),
                see_all="artists",
            )

    # -- cards -----------------------------------------------------------

    def _radio_tiles(self, stations):
        return [
            RadioTile(
                station,
                self.library.covers,
                self.window.play_radio,
                size=self.metrics.tile,
                favorite=True,
                on_favorite=self._toggle_radio,
            )
            for station in stations
        ]

    def _toggle_radio(self, station, favorite: bool) -> None:
        self.library.db.set_radio_favorite(station.id, favorite)
        self.window.invalidate_favourites()
        GLib.idle_add(self.reload)
        self.window.toast(
            f"Added {station.name} to favourites"
            if favorite
            else f"Removed {station.name} from favourites"
        )

    def _resume_card(self):
        current = self.player.current
        if current is None:
            return None

        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        card.add_css_class("resume-card")
        card.set_hexpand(True)

        art_size = self.metrics.scaled(84)
        cover = Cover(self.library.covers, art_size, async_load=True)
        cover.add_css_class("resume-art")
        cover.set_art(current.art_path)
        cover.set_valign(Gtk.Align.CENTER)
        card.append(cover)

        info = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=4, hexpand=True
        )
        info.set_valign(Gtk.Align.CENTER)

        title = Gtk.Label(label=current.title)
        title.add_css_class("resume-title")
        title.set_xalign(0.0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        info.append(title)

        artist = Gtk.Label(label=current.artist or "Unknown artist")
        artist.add_css_class("resume-artist")
        artist.set_xalign(0.0)
        artist.set_ellipsize(Pango.EllipsizeMode.END)
        info.append(artist)

        queue = list(self.player.queue)
        duration = float(current.duration or 0.0)
        if duration <= 0:
            try:
                duration = float(self.player.duration)
            except Exception:
                duration = 0.0
        try:
            position = max(0.0, float(self.player.position))
        except Exception:
            position = 0.0

        meta_parts: list[str] = []
        if len(queue) > 1:
            meta_parts.append(
                f"Song {min(self.player.current_index, len(queue) - 1) + 1} of {len(queue)}"
            )
        if duration > 0:
            meta_parts.append(
                f"{format_duration(position)} / {format_duration(duration)}"
            )
        if meta_parts:
            info.append(dim_label(" • ".join(meta_parts), "resume-meta"))

        if duration > 0:
            progress = Gtk.ProgressBar()
            progress.add_css_class("resume-progress")
            progress.set_fraction(max(0.0, min(1.0, position / duration)))
            progress.set_valign(Gtk.Align.CENTER)
            info.append(progress)

        card.append(info)

        controls = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        controls.set_valign(Gtk.Align.CENTER)
        resume = icon_text_button(
            "Resume", "media-playback-start-symbolic", suggested=True
        )
        resume.add_css_class("pill")
        resume.connect("clicked", lambda _b: self.player.play())
        controls.append(resume)

        if current.album_id is not None:
            open_album = Gtk.Button(label="Open album")
            open_album.add_css_class("flat")
            open_album.connect(
                "clicked", lambda _b, album_id=current.album_id: self.window.open_album(album_id)
            )
            controls.append(open_album)

        card.append(controls)
        return card

    def _album_tiles(self, albums) -> list[Gtk.Widget]:
        return [
            AlbumTile(
                album,
                self.library.covers,
                self.window.open_album,
                size=self.metrics.tile,
                window=self.window,
            )
            for album in albums
        ]

    def _mix_cards(self, mixes) -> list[Gtk.Widget]:
        cards: list[Gtk.Widget] = []
        for mix in mixes:
            tracks = list(mix.tracks)
            cards.append(
                CollectionCard(
                    mix.title,
                    mix.subtitle,
                    self.library.covers,
                    _art_paths(tracks),
                    lambda tracks=tracks: self.window.play_tracks(tracks, 0),
                    size=self.metrics.tile,
                    window=self.window,
                    tracks=tuple(tracks),
                    saveable=True,
                )
            )
        return cards

    def _playlist_cards(self, playlists) -> list[Gtk.Widget]:
        cards: list[Gtk.Widget] = []
        for playlist in playlists:
            tracks = list(self.library.db.playlist_tracks(playlist.id))
            count = playlist.track_count or len(tracks)
            subtitle = ("Smart • " if playlist.smart else "") + plural(
                count, "song"
            )
            cards.append(
                CollectionCard(
                    playlist.name,
                    subtitle,
                    self.library.covers,
                    _art_paths(tracks),
                    lambda playlist_id=playlist.id: self.window.open_playlist(
                        playlist_id
                    ),
                    size=self.metrics.tile,
                    window=self.window,
                    tracks=tuple(tracks),
                )
            )
        return cards

    def _artist_cards(self, artists) -> list[Gtk.Widget]:
        avatar_size = max(72, self.metrics.scaled(112))
        return [
            HomeArtistCard(
                artist,
                self.library.covers,
                lambda artist_id=artist.id: self.window.open_artist(artist_id),
                size=avatar_size,
            )
            for artist in artists
        ]
