"""Artists list and artist detail page."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, Gio, Gtk, Pango

from ..models import ArtistItem, format_total_duration, plural
from ..widgets.actions import HoverActions
from ..widgets.album_tile import AlbumTile
from ..widgets.artist_avatar import ArtistAvatar
from ..widgets.global_search import GlobalSearch
from ..widgets.letter_popup import LetterPopup, index_for_scroll, initial_for
from ..widgets.menus import artist_menu, present_entity_menu
from ..ui_scale import Metrics
from ..widgets.track_row import TrackList
from .common import dim_label, icon_text_button, title_label, view_header


class ArtistRow(Gtk.Box):
    __gtype_name__ = "MusikaArtistRow"

    def __init__(self, window, library, covers, metrics=None):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.window = window
        self.library = library
        self.metrics = metrics or Metrics.from_config(library.config)
        self._artist = None
        self.add_css_class("artist-row")
        self.set_focusable(True)
        self.set_margin_start(10)
        self.set_margin_end(10)
        self.set_margin_top(4)
        self.set_margin_bottom(4)
        self.set_size_request(-1, self.metrics.row_height)

        self.avatar = ArtistAvatar(covers, self.metrics.row_cover)
        self.append(self.avatar)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True)
        info.set_valign(Gtk.Align.CENTER)
        self.name = Gtk.Label(label="")
        self.name.add_css_class("body")
        self.name.set_xalign(0.0)
        self.name.set_ellipsize(Pango.EllipsizeMode.END)
        self.subtitle = Gtk.Label(label="")
        self.subtitle.add_css_class("caption")
        self.subtitle.add_css_class("dim-label")
        self.subtitle.set_xalign(0.0)
        info.append(self.name)
        info.append(self.subtitle)
        self.append(info)

        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_button.add_css_class("flat")
        self.play_button.add_css_class("circular")
        self.play_button.set_size_request(28, 28)
        self.play_button.set_valign(Gtk.Align.CENTER)
        self.play_button.connect("clicked", self._on_play)
        self.append(self.play_button)

        self.shuffle_button = Gtk.Button(icon_name="media-playlist-shuffle-symbolic")
        self.shuffle_button.add_css_class("flat")
        self.shuffle_button.add_css_class("circular")
        self.shuffle_button.set_size_request(28, 28)
        self.shuffle_button.set_valign(Gtk.Align.CENTER)
        self.shuffle_button.connect("clicked", self._on_shuffle)
        self.append(self.shuffle_button)

        self.actions = HoverActions(14, show_rating=False)
        self.actions.set_valign(Gtk.Align.CENTER)
        self.append(self.actions)
        self.actions.attach(self, extras=(self.play_button, self.shuffle_button))
        if self.actions.favorite is not None:
            self.actions.favorite.connect("clicked", self._on_favorite)
        self.actions.set_menu_factory(self._menu_factory)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)

    def set_artist(self, artist) -> None:
        self._artist = artist
        self.avatar.set_artist(artist.name, artist.image_path)
        self.name.set_text(artist.name)
        parts = [plural(artist.album_count, "album"), plural(artist.track_count, "song")]
        self.subtitle.set_text(" • ".join(parts))
        self.play_button.set_tooltip_text(f"Play {artist.name}")
        self.shuffle_button.set_tooltip_text(f"Shuffle {artist.name}")
        self.actions.set_state(rating=0, favorite=artist.favorite)

    def _artist_tracks(self):
        if self._artist is None:
            return []
        return self.library.db.artist_tracks(self._artist.id)

    def _on_play(self, _button) -> None:
        tracks = self._artist_tracks()
        if tracks:
            self.window.play_tracks(tracks, 0)

    def _on_shuffle(self, _button) -> None:
        tracks = self._artist_tracks()
        if tracks:
            self.window.play_shuffled(tracks)

    def _on_favorite(self, button) -> None:
        if self._artist is None:
            return
        value = button.get_active()
        self.library.db.set_artist_favorite(self._artist.id, value)
        self._artist.favorite = value
        self.actions.set_state(rating=0, favorite=value)
        if value:
            self.window.toast(f"Added {self._artist.name} to favourites")
        else:
            self.window.toast("Removed from favourites")
        self.window.invalidate_favourites()

    def _menu_factory(self):
        if self._artist is None:
            return Gio.Menu(), Gio.SimpleActionGroup()
        return artist_menu(
            self._artist, self.window, self.library, self.window.player
        )

    def _on_key_pressed(self, _controller, keyval, _keycode, state) -> bool:
        if self._artist is None:
            return False
        if keyval != Gdk.KEY_Menu and not (
            keyval == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK
        ):
            return False
        menu, group = self._menu_factory()
        present_entity_menu(self, menu, group)
        return True


class ArtistsView(Gtk.Box):
    __gtype_name__ = "MusikaArtistsView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player
        self.metrics = Metrics.from_config(library.config)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        header, _ = view_header("Artists")
        self.count_label = dim_label("", "body")
        header.append(self.count_label)
        content.append(header)

        self.store = Gio.ListStore.new(ArtistItem)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup)
        factory.connect("bind", self._bind)
        self.view = Gtk.ListView(model=Gtk.NoSelection(model=self.store), factory=factory)
        self.view.set_single_click_activate(True)
        self.view.add_css_class("artist-list")
        self.view.connect("activate", self._on_activate)
        self.view.set_vexpand(True)

        # The old layout nested this ListView inside the page ScrolledWindow,
        # which stopped the virtualised list from scrolling past its first
        # viewport. Give the list its own scroller, like TrackList.
        self.scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.scrolled.add_css_class("plain-scroll")
        self.scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scrolled.set_child(self.view)
        self.letter_popup = LetterPopup()
        overlay = Gtk.Overlay(vexpand=True, hexpand=True)
        overlay.set_child(self.scrolled)
        overlay.add_overlay(self.letter_popup)
        content.append(overlay)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(1100)
        clamp.set_tightening_threshold(980)
        clamp.set_margin_top(18)
        clamp.set_margin_bottom(18)
        clamp.set_margin_start(24)
        clamp.set_margin_end(24)
        clamp.set_vexpand(True)
        clamp.set_child(content)
        self.append(clamp)
        self.artists = []
        self.scrolled.get_vadjustment().connect("value-changed", self._on_scroll)
        self.reload()

    def reload(self) -> None:
        artists = self.library.db.artists()
        self.artists = artists
        self.store.splice(
            0, self.store.get_n_items(), [ArtistItem(artist) for artist in artists]
        )
        self.count_label.set_text(plural(len(artists), "artist"))

    def _on_scroll(self, adjustment) -> None:
        if not self.artists:
            return
        index = index_for_scroll(
            adjustment.get_value(),
            self.metrics.row_height + 4,
            len(self.artists),
        )
        self.letter_popup.show_letter(initial_for(self.artists[index].name))

    def _setup(self, _factory, list_item: Gtk.ListItem) -> None:
        list_item.set_child(
            ArtistRow(self.win, self.library, self.library.covers, self.metrics)
        )

    def _bind(self, _factory, list_item: Gtk.ListItem) -> None:
        item = list_item.get_item()
        row = list_item.get_child()
        if item is not None and row is not None:
            row.set_artist(item.artist)

    def _on_activate(self, _view, position: int) -> None:
        item = self.store.get_item(position)
        if item is not None:
            self.win.open_artist(item.artist.id)


class ArtistPage(Adw.NavigationPage):
    __gtype_name__ = "MusikaArtistPage"

    def __init__(self, window, library, player, artist_id: int):
        artist = library.db.artist(artist_id)
        name = artist.name if artist else "Artist"
        super().__init__(title=name)
        self.window = window
        self.library = library
        self.player = player
        self.artist = artist
        metrics = Metrics.from_config(library.config)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=name))
        self.search_widget = GlobalSearch(window, library)
        header.pack_end(self.search_widget)
        toolbar.add_top_bar(header)

        if artist is None:
            toolbar.set_content(
                Adw.StatusPage(title="Artist not found", icon_name="dialog-question-symbolic", vexpand=True)
            )
            self.set_child(toolbar)
            return

        # db.artist_albums also matches albums that only contain a track by this
        # artist, which would leak compilations onto artist pages.
        albums = [
            album
            for album in library.db.artist_albums(artist_id)
            if not album.is_compilation
        ]
        tracks = library.db.artist_tracks(artist_id)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        body.set_margin_top(18)
        body.set_margin_start(24)
        body.set_margin_end(24)
        body.set_margin_bottom(8)

        hero = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=22)
        avatar = ArtistAvatar(library.covers, 160)
        avatar.set_artist(artist.name, artist.image_path)
        avatar.set_valign(Gtk.Align.START)
        hero.append(avatar)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        info.set_valign(Gtk.Align.CENTER)
        info.append(title_label(artist.name, "title-1"))
        info.append(
            dim_label(
                f"{plural(len(albums), 'album')} • "
                f"{plural(artist.track_count, 'song')} • "
                f"{format_total_duration(sum((t.duration or 0) for t in tracks))}",
                "body",
            )
        )
        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        buttons.set_margin_top(4)
        play_button = icon_text_button("Play", "media-playback-start-symbolic", suggested=True)
        play_button.add_css_class("pill")
        play_button.connect("clicked", lambda _b: window.play_tracks(tracks, 0))
        shuffle_button = icon_text_button("Shuffle", "media-playlist-shuffle-symbolic")
        shuffle_button.add_css_class("pill")
        shuffle_button.connect("clicked", lambda _b: window.play_shuffled(tracks))
        buttons.append(play_button)
        buttons.append(shuffle_button)

        self.actions = HoverActions(16, show_rating=False)
        self.actions.set_revealed(True)
        self.actions.set_state(rating=0, favorite=artist.favorite)
        self.actions.set_menu_factory(self._menu_factory)
        if self.actions.favorite is not None:
            self.actions.favorite.connect("clicked", self._on_favorite)
        buttons.append(self.actions)

        info.append(buttons)
        hero.append(info)
        body.append(hero)

        if albums:
            album_scroll = Gtk.ScrolledWindow()
            album_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
            album_scroll.set_size_request(-1, 190)
            strip = Gtk.Box(
                orientation=Gtk.Orientation.HORIZONTAL, spacing=metrics.gap_x
            )
            for album in albums:
                strip.append(
                    AlbumTile(
                        album,
                        library.covers,
                        window.open_album,
                        size=metrics.strip_tile,
                        window=window,
                    )
                )
            album_scroll.set_child(strip)
            body.append(album_scroll)

        track_list = TrackList(
            window,
            library,
            player,
            show_cover=False,
            show_album=True,
            empty_title="No songs by this artist",
        )
        track_list.set_tracks(tracks)

        def on_activate(_list, track):
            index = next((i for i, t in enumerate(tracks) if t.id == track.id), 0)
            window.play_tracks(tracks, index)

        track_list.connect("activate-track", on_activate)
        track_list.set_vexpand(True)
        body.append(track_list)

        toolbar.set_content(body)
        self.set_child(toolbar)

    def _menu_factory(self):
        return artist_menu(self.artist, self.window, self.library, self.player)

    def _on_favorite(self, button) -> None:
        artist = self.artist
        if artist is None:
            return
        value = button.get_active()
        self.library.db.set_artist_favorite(artist.id, value)
        artist.favorite = value
        self.actions.set_state(rating=0, favorite=value)
        if value:
            self.window.toast(f"Added {artist.name} to favourites")
        else:
            self.window.toast("Removed from favourites")
        self.window.invalidate_favourites()
