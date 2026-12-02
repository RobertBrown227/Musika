"""Track rows and the reusable track list."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from ..models import Track, TrackItem
from .cover import Cover


def ellipsize(label: Gtk.Label, chars: int = 40) -> None:
    label.set_ellipsize(Pango.EllipsizeMode.END)
    label.set_max_width_chars(chars)
    label.set_xalign(0.0)


class TrackRow(Gtk.Box):
    __gtype_name__ = "MusikaTrackRow"

    def __init__(self, player, covers, show_cover: bool = True, show_album: bool = True):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._player = player
        self._track: Track | None = None
        self._show_album = show_album
        self.add_css_class("track-row")
        self.set_margin_start(8)
        self.set_margin_end(8)

        self.number = Gtk.Label(label="")
        self.number.set_size_request(26, -1)
        self.number.set_xalign(1.0)
        self.number.add_css_class("dim-label")
        self.number.add_css_class("caption")
        self.append(self.number)

        self.number_icon = Gtk.Image(icon_name="media-playback-start-symbolic", pixel_size=12)
        self.number_icon.set_visible(False)
        self.number_icon.set_size_request(26, -1)
        self.append(self.number_icon)

        if show_cover:
            self.cover: Cover | None = Cover(covers, 40, async_load=True)
            self.append(self.cover)
        else:
            self.cover = None

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        info.set_valign(Gtk.Align.CENTER)
        self.title = Gtk.Label(label="")
        self.title.add_css_class("body")
        ellipsize(self.title, 48)
        self.subtitle = Gtk.Label(label="")
        self.subtitle.add_css_class("dim-label")
        self.subtitle.add_css_class("caption")
        ellipsize(self.subtitle, 56)
        info.append(self.title)
        info.append(self.subtitle)
        self.append(info)

        self.album_label = Gtk.Label(label="")
        self.album_label.add_css_class("dim-label")
        self.album_label.add_css_class("caption")
        self.album_label.set_size_request(190, -1)
        self.album_label.set_visible(show_album)
        ellipsize(self.album_label, 30)
        self.append(self.album_label)

        self.favorite_icon = Gtk.Image(icon_name="emblem-favorite-symbolic", pixel_size=15)
        self.favorite_icon.add_css_class("row-favorite")
        self.favorite_icon.set_visible(False)
        self.append(self.favorite_icon)

        self.rating_icon = Gtk.Image(icon_name="starred-symbolic", pixel_size=15)
        self.rating_icon.add_css_class("row-rating")
        self.rating_icon.set_visible(False)
        self.append(self.rating_icon)

        self.duration = Gtk.Label(label="")
        self.duration.add_css_class("dim-label")
        self.duration.add_css_class("caption")
        self.duration.set_size_request(52, -1)
        self.duration.set_xalign(1.0)
        self.append(self.duration)

        self._context_cb = None
        gesture = Gtk.GestureClick()
        gesture.set_button(3)
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        gesture.connect("released", self._on_right_click)
        self.add_controller(gesture)

        player.connect("track-changed", lambda *_: self._update_playing())
        player.connect("playing-changed", lambda *_: self._update_playing())
        player.connect("queue-changed", lambda *_: self._update_playing())

    def set_context_callback(self, callback) -> None:
        self._context_cb = callback

    def set_track(self, track: Track, number: int) -> None:
        self._track = track
        self.title.set_text(track.title or "Untitled")
        parts = [track.artist] if track.artist else []
        if track.album and self._show_album:
            parts.append(track.album)
        self.subtitle.set_text(" • ".join(parts))
        self.subtitle.set_visible(bool(parts))
        self.album_label.set_text(track.album or "")
        self.duration.set_text(track.duration_text)
        self.number.set_text(str(number) if number > 0 else "")
        if self.cover is not None:
            self.cover.set_art(track.art_path)
        self.refresh_marks()
        self._update_playing()

    def refresh_marks(self) -> None:
        track = self._track
        if track is None:
            self.favorite_icon.set_visible(False)
            self.rating_icon.set_visible(False)
            return
        self.favorite_icon.set_visible(bool(track.favorite))
        rating = int(track.rating or 0)
        self.rating_icon.set_visible(rating > 0)
        if rating:
            self.rating_icon.set_tooltip_text(f"Rated {rating}/5")

    def clear(self) -> None:
        self._track = None
        self.favorite_icon.set_visible(False)
        self.rating_icon.set_visible(False)
        self.title.set_text("")
        self.subtitle.set_text("")
        self.album_label.set_text("")
        self.duration.set_text("")
        self.number.set_text("")
        self.remove_css_class("playing")
        self.number.set_visible(True)
        self.number_icon.set_visible(False)

    def _update_playing(self) -> None:
        current = self._player.current
        is_current = bool(current and self._track and current.id == self._track.id)
        if is_current:
            self.add_css_class("playing")
            self.number.set_visible(False)
            self.number_icon.set_visible(True)
        else:
            self.remove_css_class("playing")
            self.number.set_visible(True)
            self.number_icon.set_visible(False)

    def _on_right_click(self, _gesture, _n_press, x, y) -> None:
        if self._track is None or self._context_cb is None:
            return
        self._context_cb(self, self._track)


class TrackList(Gtk.Box):
    """Scrollable track list with a context menu and empty state."""

    __gtype_name__ = "MusikaTrackList"

    __gsignals__ = {
        "activate-track": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(
        self,
        window,
        library,
        player,
        *,
        show_cover: bool = True,
        show_album: bool = True,
        playlist_id: int | None = None,
        empty_title: str = "No songs",
        empty_description: str = "Songs will appear here once your library has been scanned.",
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player
        self.playlist_id = playlist_id
        self.show_cover = show_cover
        self.show_album = show_album
        self._tracks: list[Track] = []

        self.store = Gio.ListStore.new(TrackItem)
        self.factory = Gtk.SignalListItemFactory()
        self.factory.connect("setup", self._setup_row)
        self.factory.connect("bind", self._bind_row)
        self.factory.connect("unbind", self._unbind_row)

        self._multi = playlist_id is not None
        if self._multi:
            self.selection = Gtk.MultiSelection(model=self.store)
        else:
            self.selection = Gtk.NoSelection(model=self.store)
        self.view = Gtk.ListView(model=self.selection, factory=self.factory)
        # Multi-select is for editing playlists; single click should select
        # there, not immediately start a track.
        self.view.set_single_click_activate(not self._multi)
        self.view.add_css_class("track-list")
        self.view.connect("activate", self._on_activate)

        if self._multi:
            drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
            drop.connect("drop", self._on_drop)
            self.view.add_controller(drop)

        scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        scrolled.add_css_class("plain-scroll")
        scrolled.set_child(self.view)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.empty = self._build_empty(empty_title, empty_description)

        self.stack = Gtk.Stack(vexpand=True)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(scrolled, "list")
        self.stack.add_named(self.empty, "empty")
        self.append(self.stack)

    # ------------------------------------------------------------------- api

    def set_tracks(self, tracks: list[Track], *, empty_title: str | None = None,
                   empty_description: str | None = None, scroll: bool = True) -> None:
        self._tracks = list(tracks)
        items = [TrackItem(track) for track in self._tracks]
        self.store.splice(0, self.store.get_n_items(), items)
        if empty_title:
            self.empty.set_title(empty_title)
        if empty_description:
            self.empty.set_description(empty_description)
        self.stack.set_visible_child_name("list" if self._tracks else "empty")
        if self._tracks and scroll:
            self.view.scroll_to(0, Gtk.ListScrollFlags.NONE, None)

    def tracks(self) -> list[Track]:
        return list(self._tracks)

    def selected_tracks(self) -> list[Track]:
        if not self._multi:
            return []
        selection = self.selection.get_selection()
        return [
            track
            for index, track in enumerate(self._tracks)
            if selection.contains(index)
        ]

    def reload_playlist(self) -> None:
        """Re-read this playlist from the database after an edit."""
        if self.playlist_id is None:
            return
        self.set_tracks(self.library.db.playlist_tracks(self.playlist_id), scroll=False)
        self.win.refresh_playlists()

    def _build_empty(self, title: str, description: str) -> Adw.StatusPage:
        page = Adw.StatusPage(
            title=title, description=description, icon_name="folder-music-symbolic"
        )
        page.set_vexpand(True)
        if not self.library.config.music_dirs:
            button = Gtk.Button(label="Add Music Folder")
            button.add_css_class("suggested-action")
            button.add_css_class("pill")
            button.set_halign(Gtk.Align.CENTER)
            button.connect("clicked", lambda _b: self.win.add_music_folder())
            page.set_child(button)
        return page

    # -------------------------------------------------------------- factories

    def _setup_row(self, _factory, list_item: Gtk.ListItem) -> None:
        row = TrackRow(self.player, self.library.covers, self.show_cover, self.show_album)
        row.set_context_callback(self._show_context_menu)
        if self.playlist_id is not None:
            source = Gtk.DragSource()
            source.set_actions(Gdk.DragAction.MOVE)
            source.connect("prepare", self._on_drag_prepare, row)
            row.add_controller(source)
        list_item.set_child(row)

    def _bind_row(self, _factory, list_item: Gtk.ListItem) -> None:
        item = list_item.get_item()
        row = list_item.get_child()
        if item is None or row is None:
            return
        row.playlist_index = list_item.get_position()
        row.set_track(item.track, list_item.get_position() + 1)

    def _unbind_row(self, _factory, list_item: Gtk.ListItem) -> None:
        row = list_item.get_child()
        if row is not None:
            row.clear()

    def focus_index(self, index: int) -> None:
        def scroll() -> bool:
            if 0 <= index < len(self._tracks):
                self.view.scroll_to(index, Gtk.ListScrollFlags.NONE, None)
            return False

        GLib.idle_add(scroll)

    def _on_activate(self, _view, position: int) -> None:
        item = self.store.get_item(position)
        if item is not None:
            self.emit("activate-track", item.track)

    # ---------------------------------------------------------------- drag/drop

    def _on_drag_prepare(self, _source, _x, _y, row):
        index = getattr(row, "playlist_index", -1)
        if not (0 <= index < len(self._tracks)):
            return None
        payload = str(index).encode()
        return Gdk.ContentProvider.new_for_bytes(
            "text/plain", GLib.Bytes.new(payload)
        )

    def _on_drop(self, _target, value, x: float, y: float) -> bool:
        if self.playlist_id is None:
            return False
        try:
            source = int(value if isinstance(value, str) else value.get_string())
        except (TypeError, ValueError):
            return False
        widget = self.view.pick(x, y, Gtk.PickFlags.DEFAULT)
        list_item = (
            widget.get_ancestor(Gtk.ListItem) if widget is not None else None
        )
        destination = (
            list_item.get_position() if list_item is not None else len(self._tracks)
        )
        if destination > source:
            destination -= 1
        if destination == source:
            return False
        moved = self.library.db.move_playlist_track(
            self.playlist_id, source, destination
        )
        if moved:
            self.reload_playlist()
        return bool(moved)

    # ----------------------------------------------------------- context menu

    def _show_context_menu(self, row, track: Track) -> None:
        db = self.library.db
        menu = Gio.Menu()
        menu.append("Play", "ctx.play")
        menu.append("Play next", "ctx.play-next")
        menu.append("Add to queue", "ctx.enqueue")

        section = Gio.Menu()
        playlists = db.playlists()
        if playlists:
            submenu = Gio.Menu()
            for playlist in playlists:
                item = Gio.MenuItem.new(playlist.name, None)
                item.set_action_and_target_value(
                    "ctx.add-playlist", GLib.Variant("i", playlist.id)
                )
                submenu.append_item(item)
            section.append_submenu("Add to playlist", submenu)
        if self.playlist_id is not None:
            selected = self.selected_tracks()
            if len(selected) > 1:
                section.append(f"Play {len(selected)} selected", "ctx.play-selected")
                section.append(
                    f"Remove {len(selected)} selected", "ctx.remove-selected"
                )
            else:
                section.append("Remove from this playlist", "ctx.remove")
            section.append("Move up", "ctx.move-up")
            section.append("Move down", "ctx.move-down")
        if section.get_n_items():
            menu.append_section(None, section)

        marks = Gio.Menu()
        rating_menu = Gio.Menu()
        for value in range(0, 6):
            label = "No rating" if value == 0 else "★" * value
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value("ctx.rate", GLib.Variant("i", value))
            rating_menu.append_item(item)
        marks.append_submenu("Rating", rating_menu)
        marks.append(
            "Remove from favourites" if track.favorite else "Add to favourites",
            "ctx.favorite",
        )
        menu.append_section(None, marks)

        goto = Gio.Menu()
        if track.album_id:
            goto.append("Go to album", "ctx.goto-album")
        if track.artist_id:
            goto.append("Go to artist", "ctx.goto-artist")
        if goto.get_n_items():
            menu.append_section(None, goto)

        group = Gio.SimpleActionGroup()

        def add_action(name: str, callback, with_target: bool = False) -> None:
            action = Gio.SimpleAction.new(
                name, GLib.VariantType.new("i") if with_target else None
            )
            if with_target:
                action.connect("activate", lambda _a, param: callback(param.get_int32()))
            else:
                action.connect("activate", lambda _a, _p: callback())
            group.add_action(action)

        add_action("play", lambda: self.emit("activate-track", track))
        add_action("play-next", lambda: self.player.enqueue([track], next_up=True))
        add_action("enqueue", lambda: self.player.enqueue([track]))
        add_action(
            "add-playlist", lambda pid: self._add_to_playlist(pid, track), with_target=True
        )
        add_action("remove", lambda: self._remove_from_playlist(track))
        add_action("play-selected", self._play_selected)
        add_action("remove-selected", self._remove_selected)
        add_action("move-up", lambda: self._move_track(track, -1))
        add_action("move-down", lambda: self._move_track(track, 1))
        add_action("rate", lambda value: self._rate_track(row, track, value), with_target=True)
        add_action("favorite", lambda: self._toggle_favorite(row, track))
        add_action(
            "goto-album",
            lambda: self.win.open_album(track.album_id) if track.album_id else None,
        )
        add_action(
            "goto-artist",
            lambda: self.win.open_artist(track.artist_id) if track.artist_id else None,
        )

        popover = Gtk.PopoverMenu.new_from_model(menu)
        popover.set_has_arrow(True)
        popover.insert_action_group("ctx", group)
        popover.set_parent(row)
        popover.set_halign(Gtk.Align.START)

        def on_closed(_popover) -> None:
            popover.unparent()

        popover.connect("closed", on_closed)
        popover.popup()

    def _rate_track(self, row, track: Track, value: int) -> None:
        self.library.db.set_track_rating(track.id, value)
        track.rating = value
        row.refresh_marks()
        self.win.invalidate_favourites()

    def _toggle_favorite(self, row, track: Track) -> None:
        value = not bool(track.favorite)
        self.library.db.set_track_favorite(track.id, value)
        track.favorite = value
        row.refresh_marks()
        self.win.invalidate_favourites()

    def _add_to_playlist(self, playlist_id: int, track: Track) -> None:
        if self.library.db.add_to_playlist(playlist_id, track.id):
            playlist = self.library.db.playlist(playlist_id)
            name = playlist.name if playlist else "the playlist"
            self.win.toast(f"Added to {name}")
            self.win.refresh_playlists()
        else:
            self.win.toast("Already in that playlist")

    def _remove_from_playlist(self, track: Track) -> None:
        if self.playlist_id is None:
            return
        self.library.db.remove_from_playlist(self.playlist_id, track.id)
        self.reload_playlist()

    def _play_selected(self) -> None:
        tracks = self.selected_tracks()
        if tracks:
            self.win.play_tracks(tracks, 0)

    def _remove_selected(self) -> None:
        if self.playlist_id is None:
            return
        tracks = self.selected_tracks()
        if not tracks:
            return
        for track in tracks:
            self.library.db.remove_from_playlist(self.playlist_id, track.id)
        self.reload_playlist()
        self.win.toast(f"Removed {len(tracks)} songs from the playlist")

    def _move_track(self, track: Track, delta: int) -> None:
        if self.playlist_id is None:
            return
        index = next(
            (i for i, item in enumerate(self._tracks) if item.id == track.id), None
        )
        if index is None:
            return
        target = max(0, min(len(self._tracks) - 1, index + delta))
        if target == index:
            return
        if self.library.db.move_playlist_track(self.playlist_id, index, target):
            self.reload_playlist()
