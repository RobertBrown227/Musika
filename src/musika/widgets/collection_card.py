"""Collection card — a mix or playlist tile built from track art."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango

from .actions import HoverActions
from .cover import Cover
from .menus import present_entity_menu


def _focus_within(widget: Gtk.Widget) -> bool:
    current = widget
    while current is not None:
        if current.has_focus():
            return True
        current = current.get_focus_child()
    return False


class CollectionCard(Gtk.Box):
    """A 2×2 art mosaic for a generated mix or a playlist.

    Clicking the card calls ``on_activate()``; the centred play overlay plays
    ``tracks``. The only permanent chrome is the ``⋯`` button, which is hidden
    until the card is hovered or focused.
    """

    __gtype_name__ = "MusikaCollectionCard"

    def __init__(
        self,
        title: str,
        subtitle: str,
        covers,
        art_paths,
        on_activate,
        *,
        size: int = 168,
        window=None,
        tracks=(),
        saveable: bool = False,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.window = window
        self.covers = covers
        self.on_activate = on_activate
        self.saveable = bool(saveable)
        self._size = int(size)
        self._tracks: tuple = tuple(tracks or ())
        self.art_paths: tuple[str, ...] = ()

        # `album-tile` carries the shared padding/hover chrome until the
        # collection CSS lands; `collection-card` is the hook for it.
        self.add_css_class("collection-card")
        self.add_css_class("album-tile")
        self.set_size_request(self._size, -1)
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.set_focusable(True)
        self.set_tooltip_text(f"{title}\n{subtitle}")

        self.mosaic = Gtk.Grid()
        self.mosaic.add_css_class("collection-art")
        self.mosaic.set_row_spacing(2)
        self.mosaic.set_column_spacing(2)
        self.mosaic.set_size_request(self._size, self._size)
        self.mosaic.set_halign(Gtk.Align.CENTER)
        self.mosaic.set_valign(Gtk.Align.CENTER)
        self.mosaic.set_overflow(Gtk.Overflow.HIDDEN)

        overlay = Gtk.Overlay()
        overlay.set_child(self.mosaic)

        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_button.add_css_class("collection-play")
        self.play_button.add_css_class("album-play")
        self.play_button.set_halign(Gtk.Align.CENTER)
        self.play_button.set_valign(Gtk.Align.CENTER)
        self.play_button.set_tooltip_text("Play")
        self.play_button.set_can_target(False)
        self.play_button.connect("clicked", lambda _b: self._play())
        overlay.add_overlay(self.play_button)

        # Collection cards have no rating or favourite: the overflow menu is
        # the only control, and it stays out of the way until hover/focus.
        self.actions = HoverActions(
            14,
            show_rating=False,
            show_favorite=False,
            compact=True,
            hide_when_idle=True,
        )
        self.actions.set_halign(Gtk.Align.END)
        self.actions.set_valign(Gtk.Align.START)
        self.actions.set_margin_top(6)
        self.actions.set_margin_end(6)

        scrim = Gtk.Box()
        scrim.add_css_class("album-actions")
        scrim.add_css_class("collection-actions")
        scrim.set_halign(Gtk.Align.END)
        scrim.set_valign(Gtk.Align.START)
        scrim.set_margin_top(6)
        scrim.set_margin_end(6)
        scrim.set_can_target(False)
        scrim.append(self.actions)
        self.scrim = scrim
        overlay.add_overlay(scrim)

        self.append(overlay)

        self.title = Gtk.Label(label=title)
        self.title.add_css_class("body")
        self.title.set_xalign(0.0)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        self.title.set_max_width_chars(18)
        self.append(self.title)

        self.subtitle = Gtk.Label(label=subtitle)
        self.subtitle.add_css_class("dim-label")
        self.subtitle.add_css_class("caption")
        self.subtitle.set_xalign(0.0)
        self.subtitle.set_ellipsize(Pango.EllipsizeMode.END)
        self.subtitle.set_max_width_chars(18)
        self.append(self.subtitle)

        self._rebuild_art(art_paths)

        if window is not None:
            self.actions.set_menu_factory(self._build_menu)
        else:
            self.actions.set_visible(False)

        self.actions.attach(self)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_a: self._set_hovered(True))
        motion.connect("leave", lambda *_a: self._on_leave())
        self.add_controller(motion)

        focus = Gtk.EventControllerFocus()
        focus.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        focus.connect("enter", lambda *_a: self._set_hovered(True))
        focus.connect("leave", lambda *_a: GLib.idle_add(self._leave_if_outside))
        self.add_controller(focus)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)

        gesture = Gtk.GestureClick()
        gesture.connect("released", self._on_clicked)
        self.add_controller(gesture)

    # -- art -------------------------------------------------------------

    def _clear_mosaic(self) -> None:
        child = self.mosaic.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.mosaic.remove(child)
            child = following

    def _rebuild_art(self, art_paths) -> None:
        paths = tuple(path for path in (art_paths or ()) if path)
        self.art_paths = paths
        self._clear_mosaic()
        if len(paths) <= 1:
            cover = Cover(self.covers, self._size, async_load=True)
            cover.set_art(paths[0] if paths else None)
            self.mosaic.attach(cover, 0, 0, 1, 1)
            return
        cell = max(24, (self._size - 2) // 2)
        for index, path in enumerate(paths[:4]):
            cover = Cover(self.covers, cell, async_load=True)
            cover.set_art(path)
            self.mosaic.attach(cover, index % 2, index // 2, 1, 1)

    # -- state -----------------------------------------------------------

    def _set_hovered(self, value: bool) -> None:
        if value:
            self.add_css_class("hovered")
        else:
            self.remove_css_class("hovered")
        self.play_button.set_can_target(value)
        self.scrim.set_can_target(value)

    def _on_leave(self) -> None:
        self._set_hovered(_focus_within(self))

    def _leave_if_outside(self) -> bool:
        if not _focus_within(self):
            self._set_hovered(False)
        return False

    # -- activation ------------------------------------------------------

    def _activate(self) -> None:
        self.on_activate()

    def _play(self) -> None:
        if self.window is None or not self._tracks:
            return
        self.window.play_tracks(list(self._tracks))

    def _on_clicked(self, _gesture, _n, x, y) -> None:
        widget = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        while widget is not None and widget is not self:
            if isinstance(widget, (Gtk.Button, Gtk.MenuButton)):
                return
            widget = widget.get_parent()
        self._activate()

    def _on_key_pressed(self, _controller, keyval, _keycode, state) -> bool:
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            self._activate()
            return True
        if keyval == Gdk.KEY_Menu or (
            keyval == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK
        ):
            return self._present_menu()
        return False

    def _present_menu(self) -> bool:
        if self.window is None:
            return False
        result = self._build_menu()
        if result is None:
            return False
        menu, group = result
        present_entity_menu(self, menu, group)
        return True

    # -- menu ------------------------------------------------------------

    def _build_menu(self):
        if self.window is None:
            return None
        menu = Gio.Menu()
        group = Gio.SimpleActionGroup()
        has_tracks = bool(self._tracks)

        play = Gio.SimpleAction.new("play", None)
        play.set_enabled(has_tracks)
        play.connect("activate", lambda *_a: self._play())
        group.add_action(play)
        menu.append("Play", "ctx.play")

        queue = Gio.SimpleAction.new("queue", None)
        queue.set_enabled(has_tracks)
        queue.connect("activate", lambda *_a: self._queue())
        group.add_action(queue)
        menu.append("Queue", "ctx.queue")

        if self.saveable:
            save = Gio.SimpleAction.new("save-playlist", None)
            save.set_enabled(has_tracks)
            save.connect("activate", lambda *_a: self._save_as_playlist())
            group.add_action(save)
            menu.append("Save as playlist", "ctx.save-playlist")

        return menu, group

    def _queue(self) -> None:
        if self.window is None or not self._tracks:
            return
        self.window.player.enqueue(list(self._tracks))

    def _save_as_playlist(self) -> None:
        if self.window is None or not self._tracks:
            return
        name = (self.title.get_label() or "").strip() or "New Playlist"
        library = self.window.library
        playlist_id = library.db.create_playlist(name)
        added = 0
        for track in self._tracks:
            if library.db.add_to_playlist(playlist_id, track.id):
                added += 1
        if added:
            self.window.toast(f"Saved {added} songs to {name}")
        else:
            self.window.toast(f"Created playlist {name}")
        self.window.refresh_playlists()

    # -- update ----------------------------------------------------------

    def update(self, title, subtitle, art_paths, tracks=()) -> None:
        self.title.set_label(title)
        self.subtitle.set_label(subtitle)
        self.set_tooltip_text(f"{title}\n{subtitle}")
        self._tracks = tuple(tracks or ())
        paths = tuple(path for path in (art_paths or ()) if path)
        if paths != self.art_paths:
            self._rebuild_art(paths)
