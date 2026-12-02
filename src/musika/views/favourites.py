"""Favourites and ratings, in one place."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from .. import radio
from ..models import Album, Artist, plural
from ..ui_scale import Metrics
from ..widgets.album_tile import AlbumTile
from ..widgets.artist_avatar import ArtistAvatar
from ..widgets.track_row import TrackList
from .common import dim_label, scrolled_content, title_label
from .radio import RadioTile

EMPTY_STYLE = "dim-label"


class FavouritesView(Gtk.Box):
    __gtype_name__ = "MusikaFavouritesView"

    def __init__(self, window, library, player) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player
        self.metrics = Metrics.from_config(library.config)

        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        header.set_margin_top(18)
        header.set_margin_start(24)
        header.set_margin_end(24)
        header.set_margin_bottom(8)
        header.append(title_label("Favourites", "title-1"))
        self.count = dim_label("", "body")
        header.append(self.count)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(140)

        switcher = Gtk.StackSwitcher()
        switcher.set_stack(self.stack)
        switcher.set_halign(Gtk.Align.START)
        header.append(switcher)
        self.append(header)

        self.stack.add_titled(self._build_albums(), "albums", "Albums")
        self.stack.add_titled(self._build_artists(), "artists", "Artists")
        self.stack.add_titled(self._build_radio(), "radio", "Radio")
        self.stack.add_titled(self._build_songs(), "songs", "Songs")
        self.append(self.stack)

        self._song_mode = "favourites"
        self.reload()

    # ---------------------------------------------------------------- albums

    def _build_albums(self) -> Gtk.Widget:
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)

        self.favourite_heading = title_label("Favourite albums", "title-4")
        content.append(self.favourite_heading)
        self.favourite_flow = self._flow()
        content.append(self.favourite_flow)
        self.favourite_empty = dim_label(
            "No favourite albums yet. Open an album and tap the heart.", "body"
        )
        content.append(self.favourite_empty)

        self.rated_heading = title_label("Best rated", "title-4")
        content.append(self.rated_heading)
        self.rated_flow = self._flow()
        content.append(self.rated_flow)
        self.rated_empty = dim_label(
            "Nothing rated yet. Tap the stars on an album or a song.", "body"
        )
        content.append(self.rated_empty)

        return scrolled_content(content)

    def _flow(self) -> Gtk.FlowBox:
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_homogeneous(False)
        flow.set_column_spacing(self.metrics.gap_x)
        flow.set_row_spacing(self.metrics.gap_y)
        flow.set_min_children_per_line(2)
        flow.set_max_children_per_line(14)
        flow.set_valign(Gtk.Align.START)
        return flow

    # --------------------------------------------------------------- artists

    def _build_artists(self) -> Gtk.Widget:
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)

        content.append(title_label("Favourite artists", "title-4"))
        self.artist_flow = self._flow()
        content.append(self.artist_flow)
        self.artists_empty = dim_label(
            "No favourite artists yet. Tap the heart on an artist.", "body"
        )
        content.append(self.artists_empty)

        return scrolled_content(content)

    # ----------------------------------------------------------------- radio

    def _build_radio(self) -> Gtk.Widget:
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.append(title_label("Favourite radio", "title-4"))
        self.radio_flow = self._flow()
        content.append(self.radio_flow)
        self.radio_empty = dim_label(
            "No favourite stations yet. Tap the heart on a station.", "body"
        )
        content.append(self.radio_empty)
        return scrolled_content(content)

    def _reload_radio(self) -> None:
        favorite_ids = self.library.db.radio_favorite_ids()
        stations = [
            station for station in radio.stations() if station.id in favorite_ids
        ]
        self._clear(self.radio_flow)
        for station in stations:
            self.radio_flow.append(
                RadioTile(
                    station,
                    self.library.covers,
                    self.win.play_radio,
                    size=self.metrics.tile,
                    favorite=True,
                    on_favorite=self._toggle_radio,
                )
            )
        self.radio_flow.set_visible(bool(stations))
        self.radio_empty.set_visible(not stations)

    def _toggle_radio(self, station: radio.RadioStation, favorite: bool) -> None:
        self.library.db.set_radio_favorite(station.id, favorite)
        if hasattr(self.win, "invalidate_home"):
            self.win.invalidate_home()
        self._reload_radio()
        self._reload_counts()
        self.win.toast(
            f"Added {station.name} to favourites"
            if favorite
            else f"Removed {station.name} from favourites"
        )

    # ----------------------------------------------------------------- songs

    def _build_songs(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        filters = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        filters.set_margin_start(24)
        filters.set_margin_end(24)
        filters.add_css_class("linked")
        self.favourites_button = Gtk.ToggleButton(label="Favourites")
        self.favourites_button.set_active(True)
        self.rated_button = Gtk.ToggleButton(label="Best rated")
        self.favourites_button.connect("toggled", self._on_filter_toggled, "favourites")
        self.rated_button.connect("toggled", self._on_filter_toggled, "rated")
        self.rated_button.set_group(self.favourites_button)
        filters.append(self.favourites_button)
        filters.append(self.rated_button)
        page.append(filters)

        self.track_list = TrackList(
            self.win,
            self.library,
            self.player,
            show_cover=True,
            show_album=True,
            selectable=True,
            empty_title="No favourite songs yet",
            empty_description="Hover a song and tap the heart.",
        )
        self.track_list.connect("activate-track", self._on_activate)
        self.track_list.set_vexpand(True)
        page.append(self.track_list)
        return page

    def _on_filter_toggled(self, button: Gtk.ToggleButton, mode: str) -> None:
        if not button.get_active():
            return
        self._song_mode = mode
        self._reload_songs()

    def _on_activate(self, _list, track) -> None:
        tracks = self.track_list.tracks()
        index = next((i for i, t in enumerate(tracks) if t.id == track.id), 0)
        self.win.play_tracks(tracks, index)

    # ----------------------------------------------------------------- reload

    def reload(self) -> None:
        self._reload_albums()
        self._reload_artists()
        self._reload_radio()
        self._reload_songs()
        self._reload_counts()

    def _reload_counts(self) -> None:
        albums = self.library.db.favorite_albums()
        artists = self.library.db.favorite_artists()
        tracks = self.library.db.favorite_tracks()
        stations = self.library.db.radio_favorite_ids()
        self.count.set_text(
            f"{plural(len(albums), 'album')} • "
            f"{plural(len(artists), 'artist')} • "
            f"{plural(len(stations), 'station')} • "
            f"{plural(len(tracks), 'song')} • "
            f"{plural(len(self.library.db.rated_albums()), 'rated album')}"
        )

    def _clear(self, flow: Gtk.FlowBox) -> None:
        while (child := flow.get_first_child()) is not None:
            flow.remove(child)

    def _fill(self, flow: Gtk.FlowBox, albums: list[Album]) -> None:
        for album in albums:
            flow.append(
                AlbumTile(
                    album,
                    self.library.covers,
                    self.win.open_album,
                    size=self.metrics.tile,
                    window=self.win,
                )
            )

    def _reload_albums(self) -> None:
        favourites = self.library.db.favorite_albums()
        rated = [a for a in self.library.db.rated_albums() if not a.favorite]

        self._clear(self.favourite_flow)
        self._clear(self.rated_flow)
        self._fill(self.favourite_flow, favourites)
        self._fill(self.rated_flow, rated)

        self.favourite_flow.set_visible(bool(favourites))
        self.favourite_empty.set_visible(not favourites)
        self.favourite_heading.set_visible(bool(favourites))
        self.rated_flow.set_visible(bool(rated))
        self.rated_empty.set_visible(not rated)
        self.rated_heading.set_visible(bool(rated))

    def _artist_card(self, artist: Artist) -> Gtk.Button:
        card = Gtk.Button()
        card.add_css_class("artist-card")
        card.set_has_frame(False)
        card.set_tooltip_text(f"Open {artist.name}")
        card.connect("clicked", lambda _b: self.win.open_artist(artist.id))

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        avatar = ArtistAvatar(self.library.covers, self.metrics.artist_card)
        avatar.set_artist(artist.name, artist.image_path)
        row.append(avatar)
        name = Gtk.Label(label=artist.name)
        name.set_xalign(0.0)
        row.append(name)
        card.set_child(row)
        return card

    def _reload_artists(self) -> None:
        artists = self.library.db.favorite_artists()

        self._clear(self.artist_flow)
        for artist in artists:
            self.artist_flow.append(self._artist_card(artist))

        self.artist_flow.set_visible(bool(artists))
        self.artists_empty.set_visible(not artists)

    def _reload_songs(self) -> None:
        if self._song_mode == "rated":
            tracks = self.library.db.rated_tracks()
            self.track_list.set_tracks(
                tracks, empty_title="Nothing rated yet",
                empty_description="Tap the stars on a song to rate it.",
            )
        else:
            tracks = self.library.db.favorite_tracks()
            self.track_list.set_tracks(
                tracks, empty_title="No favourite songs yet",
                empty_description="Hover a song and tap the heart.",
            )
