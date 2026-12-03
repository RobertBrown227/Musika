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
from ..ui_scale import Metrics
from .actions import HoverActions
from .artist_link import AlbumLink, ArtistLink
from .cover import Cover
from .letter_popup import LetterPopup, index_for_scroll, initial_for
from .menus import present_entity_menu, track_menu

LOCAL_ONLY_TOOLTIP = "Only local files can be edited"


def ellipsize(label: Gtk.Label, chars: int = 40) -> None:
    label.set_ellipsize(Pango.EllipsizeMode.END)
    label.set_max_width_chars(chars)
    label.set_xalign(0.0)


class TrackRow(Gtk.Box):
    __gtype_name__ = "MusikaTrackRow"

    def __init__(self, player, covers, show_cover: bool = True, show_album: bool = True,
                 *, window=None, library=None):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._player = player
        self._win = window
        self._library = library
        self._track: Track | None = None
        self._show_album = show_album
        metrics = (
            Metrics.from_config(library.config) if library is not None else Metrics()
        )
        self.add_css_class("track-row")
        self.set_margin_start(8)
        self.set_margin_end(8)
        self.set_size_request(-1, metrics.row_height)

        self.check = Gtk.CheckButton()
        self.check.set_visible(False)
        self.check.set_tooltip_text("Select")
        self.check.connect("toggled", self._on_check_toggled)
        self.append(self.check)
        self._check_cb = None
        self._checking = False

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
            self.cover: Cover | None = Cover(covers, metrics.row_cover, async_load=True)
            self.append(self.cover)
        else:
            self.cover = None

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        info.set_valign(Gtk.Align.CENTER)
        self.title = Gtk.Label(label="")
        self.title.add_css_class("body")
        ellipsize(self.title, 48)
        self.subtitle = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.artist_link = ArtistLink(window, ellipsize_chars=40)
        self.artist_link.add_css_class("caption")
        self.subtitle.append(self.artist_link)
        self.subtitle_sep = Gtk.Label(label="•")
        self.subtitle_sep.add_css_class("dim-label")
        self.subtitle_sep.add_css_class("caption")
        self.subtitle.append(self.subtitle_sep)
        self.subtitle_album = AlbumLink(window, ellipsize_chars=56)
        self.subtitle_album.add_css_class("caption")
        self.subtitle.append(self.subtitle_album)
        info.append(self.title)
        info.append(self.subtitle)
        self.append(info)

        self.album_label = AlbumLink(window, ellipsize_chars=30)
        self.album_label.add_css_class("caption")
        self.album_label.set_size_request(metrics.album_column, -1)
        self.album_label.set_visible(show_album)
        self.append(self.album_label)

        self.actions = HoverActions(14)
        self.actions.set_valign(Gtk.Align.CENTER)
        self.append(self.actions)
        self.actions.attach(self)
        self.actions.rating.connect("changed", self._on_rating)
        self.actions.favorite.connect("clicked", self._on_favorite)

        self.plays_label = Gtk.Label(label="")
        self.plays_label.add_css_class("dim-label")
        self.plays_label.add_css_class("caption")
        self.plays_label.set_visible(False)
        self.plays_label.set_width_chars(4)
        self.append(self.plays_label)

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

        self._menu_extras = None
        self._play_callback = None
        self.actions.set_menu_factory(self._menu_factory)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)
        self.set_focusable(True)

        player.connect("track-changed", lambda *_: self._update_playing())
        player.connect("playing-changed", lambda *_: self._update_playing())
        player.connect("queue-changed", lambda *_: self._update_playing())

        # GtkWidget does not notify on ::width, and a row is normally bound
        # before it is allocated. Poll the allocation once per frame while the
        # row is mapped; GTK removes tick callbacks automatically on unmap.
        self._density_width = -1
        self.add_tick_callback(self._density_tick)

    def _density_tick(self, _widget, _clock) -> bool:
        width = self.get_width()
        if width != self._density_width:
            self._density_width = width
            self._update_density(width)
        return True

    def _update_density(self, width: int | None = None) -> None:
        width = self.get_width() if width is None else width
        self.album_label.set_visible(self._show_album and width >= 820)
        self.plays_label.set_visible(
            bool(self._track and self._track.play_count) and width >= 820
        )

    def set_context_callback(self, callback) -> None:
        self._context_cb = callback

    def set_menu_extras(self, callback) -> None:
        self._menu_extras = callback

    def set_play_callback(self, callback) -> None:
        self._play_callback = callback

    def _menu_factory(self):
        if self._track is None or self._win is None:
            return Gio.Menu(), Gio.SimpleActionGroup()
        from .menus import track_menu

        menu, group = track_menu(
            self._track, self._win, self._library, self._player,
            play_callback=self._play_callback,
        )
        if self._menu_extras is not None:
            self._menu_extras(menu, group, self._track)
        return menu, group

    def _on_key_pressed(self, _controller, keyval, _keycode, state) -> bool:
        menu_key = keyval == Gdk.KEY_Menu
        shift_f10 = keyval == Gdk.KEY_F10 and bool(
            state & Gdk.ModifierType.SHIFT_MASK
        )
        if not (menu_key or shift_f10):
            return False
        if self._track is None or self._context_cb is None:
            return False
        self._context_cb(self, self._track)
        return True

    def set_check_mode(self, enabled: bool) -> None:
        self.check.set_visible(enabled)

    def set_check_callback(self, callback) -> None:
        self._check_cb = callback

    def set_checked(self, checked: bool) -> None:
        self._checking = True
        self.check.set_active(bool(checked))
        self._checking = False

    def _on_check_toggled(self, button) -> None:
        if self._checking or self._check_cb is None:
            return
        self._check_cb(self, button.get_active())

    def set_track(self, track: Track, number: int) -> None:
        self._track = track
        self.title.set_text(track.title or "Untitled")
        self.artist_link.set_artist(track.artist, track.artist_id)
        show_album = bool(track.album and self._show_album)
        self.subtitle_album.set_album(track.album, track.album_id)
        self.subtitle_album.set_visible(show_album)
        self.subtitle_sep.set_visible(bool(track.artist and show_album))
        self.subtitle.set_visible(bool(track.artist or show_album))
        self.album_label.set_album(track.album, track.album_id)
        self.duration.set_text(track.duration_text)
        plays = int(track.play_count or 0)
        self.plays_label.set_text(f"{plays}×" if plays else "")
        self.plays_label.set_tooltip_text(f"Played {plays} times" if plays else None)
        self.number.set_text(str(number) if number > 0 else "")
        if self.cover is not None:
            self.cover.set_art(track.art_path)
        self.refresh_marks()
        self._update_playing()
        self._update_density()

    def refresh_marks(self) -> None:
        track = self._track
        self.actions.set_state(
            rating=int(track.rating or 0) if track else 0,
            favorite=bool(track.favorite) if track else False,
        )

    def _on_rating(self, _trigger, value: int) -> None:
        if self._track is None or self._library is None:
            return
        self._library.db.set_track_rating(self._track.id, value)
        self._track.rating = value
        self.refresh_marks()
        if self._win is not None:
            self._win.invalidate_favourites()

    def _on_favorite(self, button) -> None:
        if self._track is None or self._library is None:
            return
        value = bool(button.get_active())
        self._library.db.set_track_favorite(self._track.id, value)
        self._track.favorite = value
        self.refresh_marks()
        if self._win is not None:
            self._win.invalidate_favourites()

    def clear(self) -> None:
        self._track = None
        self.actions.set_state(rating=0, favorite=False)
        self.actions.set_revealed(False)
        self.plays_label.set_visible(False)
        self.title.set_text("")
        self.artist_link.set_artist("", None)
        self.subtitle_album.set_album("", None)
        self.subtitle_album.set_visible(False)
        self.subtitle_sep.set_visible(False)
        self.subtitle.set_visible(False)
        self.album_label.set_album("", None)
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
        selectable: bool = False,
        empty_title: str = "No songs",
        empty_description: str = "Songs will appear here once your library has been scanned.",
        letter_key: str | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player
        self.playlist_id = playlist_id
        self.show_cover = show_cover
        self.show_album = show_album
        self.letter_key = letter_key
        self._tracks: list[Track] = []

        self.store = Gio.ListStore.new(TrackItem)
        self.factory = Gtk.SignalListItemFactory()
        self.factory.connect("setup", self._setup_row)
        self.factory.connect("bind", self._bind_row)
        self.factory.connect("unbind", self._unbind_row)

        self._multi = selectable or playlist_id is not None
        if self._multi:
            self.selection = Gtk.MultiSelection(model=self.store)
        else:
            self.selection = Gtk.NoSelection(model=self.store)
        self.view = Gtk.ListView(model=self.selection, factory=self.factory)
        # Playlist editing selects on a single click; normal song lists keep
        # one-click playback while the checkboxes handle multi-select.
        self.view.set_single_click_activate(self.playlist_id is None)
        self.view.add_css_class("track-list")
        self.view.connect("activate", self._on_activate)

        if self._multi:
            drop = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
            drop.connect("drop", self._on_drop)
            self.view.add_controller(drop)

        self.scrolled = Gtk.ScrolledWindow(vexpand=True, hexpand=True)
        self.scrolled.add_css_class("plain-scroll")
        self.scrolled.set_child(self.view)
        self.scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self.empty = self._build_empty(empty_title, empty_description)

        self.stack = Gtk.Stack(vexpand=True)
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self.scrolled, "list")
        self.stack.add_named(self.empty, "empty")

        self.letter_popup = LetterPopup()
        self._list_overlay = Gtk.Overlay(vexpand=True, hexpand=True)
        self._list_overlay.set_child(self.stack)
        self._list_overlay.add_overlay(self.letter_popup)

        self._checked: set[int] = set()
        if self._multi:
            self._selection_bar = self._build_selection_bar()
            self.append(self._selection_bar)
        self.append(self._list_overlay)
        self.scrolled.get_vadjustment().connect("value-changed", self._on_letter_scroll)

    # ---------------------------------------------------------- selection bar

    def _build_selection_bar(self) -> Gtk.Revealer:
        revealer = Gtk.Revealer()
        revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bar.add_css_class("selection-bar")
        bar.set_margin_start(16)
        bar.set_margin_end(16)
        bar.set_margin_top(6)
        bar.set_margin_bottom(6)
        self._selection_label = Gtk.Label(label="")
        self._selection_label.add_css_class("caption")
        bar.append(self._selection_label)
        spacer = Gtk.Box(hexpand=True)
        bar.append(spacer)

        play = Gtk.Button(label="Play")
        play.add_css_class("flat")
        play.connect("clicked", lambda _b: self._play_selected())
        bar.append(play)

        queue = Gtk.Button(label="Queue")
        queue.add_css_class("flat")
        queue.connect("clicked", lambda _b: self._queue_selected())
        bar.append(queue)

        self._edit_button = Gtk.Button(label="Edit tags…")
        self._edit_button.add_css_class("flat")
        self._edit_button.set_sensitive(False)
        self._edit_button.set_tooltip_text(LOCAL_ONLY_TOOLTIP)
        self._edit_button.connect("clicked", lambda _b: self._edit_selected())
        bar.append(self._edit_button)

        if self.playlist_id is not None:
            remove = Gtk.Button(label="Remove")
            remove.add_css_class("flat")
            remove.connect("clicked", lambda _b: self._remove_selected())
            bar.append(remove)
        else:
            menu = Gio.Menu()
            group = Gio.SimpleActionGroup()
            for playlist in self.library.db.playlists():
                if playlist.smart:
                    continue
                item = Gio.MenuItem.new(playlist.name, None)
                item.set_action_and_target_value(
                    "sel.add-playlist", GLib.Variant("i", playlist.id)
                )
                menu.append_item(item)
            add_action = Gio.SimpleAction.new(
                "add-playlist", GLib.VariantType.new("i")
            )
            add_action.connect(
                "activate",
                lambda _a, param: self._add_selected_to_playlist(param.get_int32()),
            )
            group.add_action(add_action)
            self.insert_action_group("sel", group)
            add_button = Gtk.MenuButton(label="Add to playlist")
            add_button.add_css_class("flat")
            add_button.set_menu_model(menu)
            add_button.set_sensitive(menu.get_n_items() > 0)
            bar.append(add_button)

        clear = Gtk.Button(icon_name="window-close-symbolic")
        clear.add_css_class("flat")
        clear.set_tooltip_text("Clear selection")
        clear.connect("clicked", self._clear_selection)
        bar.append(clear)

        revealer.set_child(bar)
        revealer.set_reveal_child(False)
        return revealer

    def _on_check_toggled(self, row, active: bool) -> None:
        index = getattr(row, "playlist_index", None)
        if index is None or not (0 <= index < len(self._tracks)):
            return
        track_id = self._tracks[index].id
        if active:
            self._checked.add(track_id)
        else:
            self._checked.discard(track_id)
        count = len(self.selected_tracks())
        if hasattr(self, "_selection_bar"):
            if count:
                self._selection_label.set_text(f"{count} selected")
            self._selection_bar.set_reveal_child(count > 0)
            self._refresh_edit_button()

    def _selected_are_local(self, tracks=None) -> bool:
        selected = self.selected_tracks() if tracks is None else list(tracks)
        if not selected:
            return False
        return all(not track.is_stream and not track.is_radio for track in selected)

    def _refresh_edit_button(self) -> None:
        if not hasattr(self, "_edit_button"):
            return
        local = self._selected_are_local()
        self._edit_button.set_sensitive(local)
        self._edit_button.set_tooltip_text(None if local else LOCAL_ONLY_TOOLTIP)

    def _edit_selected(self) -> None:
        tracks = self.selected_tracks()
        if not tracks or not self._selected_are_local(tracks):
            return
        callback = getattr(self.win, "edit_tracks_tags", None)
        if callable(callback):
            callback(tracks)

    def _play_selected(self) -> None:
        tracks = self.selected_tracks()
        if tracks:
            self.win.play_tracks(tracks, 0)

    def _queue_selected(self) -> None:
        tracks = self.selected_tracks()
        if tracks:
            self.player.enqueue(tracks)
            self.win.toast(f"Queued {len(tracks)} songs")

    def _add_selected_to_playlist(self, playlist_id: int) -> None:
        tracks = self.selected_tracks()
        added = 0
        for track in tracks:
            if self.library.db.add_to_playlist(playlist_id, track.id):
                added += 1
        playlist = self.library.db.playlist(playlist_id)
        name = playlist.name if playlist else "the playlist"
        self.win.toast(f"Added {added} songs to {name}")
        self.win.refresh_playlists()

    # ------------------------------------------------------------------- api

    def set_letter_key(self, key: str | None) -> None:
        """Group the letter bubble by ``title``, ``artist`` or ``album``."""
        self.letter_key = key
        if hasattr(self, "letter_popup"):
            self.letter_popup.hide()

    def _on_letter_scroll(self, adjustment) -> None:
        if not self.letter_key or not self._tracks:
            self.letter_popup.hide()
            return
        row_height = Metrics.from_config(self.library.config).row_height + 10
        index = index_for_scroll(
            adjustment.get_value(), row_height, len(self._tracks)
        )
        track = self._tracks[index]
        value = getattr(track, self.letter_key, None)
        self.letter_popup.show_letter(initial_for(value))

    def set_tracks(self, tracks: list[Track], *, empty_title: str | None = None,
                   empty_description: str | None = None, scroll: bool = True) -> None:
        self._tracks = list(tracks)
        if hasattr(self, "letter_popup"):
            self.letter_popup.hide()
        self._checked.clear()
        if hasattr(self, "_selection_bar"):
            self._selection_bar.set_reveal_child(False)
            self._refresh_edit_button()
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
        return [track for track in self._tracks if track.id in self._checked]

    def _clear_selection(self) -> None:
        self._checked.clear()
        if hasattr(self, "_selection_bar"):
            self._selection_bar.set_reveal_child(False)
        self.set_tracks(self._tracks, scroll=False)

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
        row = TrackRow(
            self.player,
            self.library.covers,
            self.show_cover,
            self.show_album,
            window=self.win,
            library=self.library,
        )
        row.set_context_callback(self._show_context_menu)
        row.set_menu_extras(self._augment_menu)
        row.set_play_callback(lambda track: self.emit("activate-track", track))
        row.set_check_mode(self._multi)
        row.set_check_callback(self._on_check_toggled)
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
        row.set_checked(item.track.id in self._checked)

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

    def _row_index_at(self, x: float, y: float):
        widget = self.view.pick(x, y, Gtk.PickFlags.DEFAULT)
        while widget is not None and not isinstance(widget, TrackRow):
            widget = widget.get_parent()
        if widget is None:
            return None
        return getattr(widget, "playlist_index", None)

    def _on_drop(self, _target, value, x: float, y: float) -> bool:
        if self.playlist_id is None:
            return False
        try:
            source = int(value if isinstance(value, str) else value.get_string())
        except (TypeError, ValueError):
            return False
        destination = self._row_index_at(x, y)
        if destination is None:
            destination = len(self._tracks)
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
        menu, group = track_menu(
            track, self.win, self.library, self.player,
            play_callback=lambda t: self.emit("activate-track", t),
        )
        self._augment_menu(menu, group, track)
        present_entity_menu(row, menu, group)

    def _augment_menu(self, menu, group, track: Track) -> None:
        if self.playlist_id is None:
            return
        section = Gio.Menu()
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
        menu.append_section(None, section)

        actions = (
            ("play-selected", lambda: self._play_selected(), False),
            ("remove-selected", lambda: self._remove_selected(), False),
            ("remove", lambda: self._remove_from_playlist(track), False),
            ("move-up", lambda: self._move_track(track, -1), False),
            ("move-down", lambda: self._move_track(track, 1), False),
        )
        for name, callback, with_target in actions:
            action = Gio.SimpleAction.new(
                name, GLib.VariantType.new("i") if with_target else None
            )
            action.connect("activate", lambda _a, _p, cb=callback: cb())
            group.add_action(action)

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
