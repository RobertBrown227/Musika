"""Album cover tile used in grids and strips."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from ..models import Album
from .actions import HoverActions
from .artist_link import ArtistLink
from .cover import Cover
from .menus import album_menu, present_entity_menu


def album_artist_name(album: Album) -> str:
    if album.is_compilation:
        return "Various Artists"
    return album.artist or "Unknown Artist"


def compilation_badge() -> Gtk.Label:
    badge = Gtk.Label(label="Compilation")
    badge.add_css_class("compilation-badge")
    badge.set_halign(Gtk.Align.START)
    badge.set_valign(Gtk.Align.CENTER)
    return badge


def rating_badge(rating: int) -> Gtk.Box:
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
    box.add_css_class("album-rating")
    box.append(Gtk.Image(icon_name="starred-symbolic", pixel_size=11))
    box.append(Gtk.Label(label=str(rating)))
    return box


def favorite_badge() -> Gtk.Image:
    icon = Gtk.Image(icon_name="emblem-favorite-symbolic", pixel_size=11)
    icon.add_css_class("album-favorite")
    return icon


def _focus_within(widget: Gtk.Widget) -> bool:
    current = widget
    while current is not None:
        if current.has_focus():
            return True
        current = current.get_focus_child()
    return False


class AlbumTile(Gtk.Box):
    __gtype_name__ = "MusikaAlbumTile"

    def __init__(
        self,
        album: Album,
        covers,
        on_activate,
        size: int = 168,
        *,
        window=None,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.album = album
        self.window = window
        self.on_activate = on_activate
        self._size = size
        self.add_css_class("album-tile")
        self.set_size_request(size, -1)
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.set_tooltip_text(f"{album.title}\n{album_artist_name(album)}")
        self.set_focusable(True)

        self.cover = Cover(covers, size, async_load=True)

        overlay = Gtk.Overlay()
        overlay.set_child(self.cover)

        self.play_button = Gtk.Button(icon_name="media-playback-start-symbolic")
        self.play_button.add_css_class("album-play")
        self.play_button.set_halign(Gtk.Align.CENTER)
        self.play_button.set_valign(Gtk.Align.CENTER)
        self.play_button.set_can_target(False)
        self.play_button.connect("clicked", lambda _b: self._activate())
        overlay.add_overlay(self.play_button)

        # Cover art leads: keep the tile free of permanent chrome. The compact
        # heart + menu appear only on hover/focus; rating stays on the badge
        # below and in the tile menu.
        self.actions = HoverActions(
            12,
            show_rating=False,
            auto_show_marks=False,
            compact=True,
            hide_when_idle=True,
        )
        self.actions.set_halign(Gtk.Align.END)
        self.actions.set_valign(Gtk.Align.START)
        self.actions.set_margin_top(6)
        self.actions.set_margin_end(6)

        scrim = Gtk.Box()
        scrim.add_css_class("album-actions")
        scrim.set_halign(Gtk.Align.END)
        scrim.set_valign(Gtk.Align.START)
        scrim.set_margin_top(6)
        scrim.set_margin_end(6)
        scrim.set_can_target(False)
        scrim.append(self.actions)
        self.scrim = scrim
        overlay.add_overlay(scrim)
        self.append(overlay)

        self.title = Gtk.Label(label=album.title)
        self.title.add_css_class("body")
        self.title.set_xalign(0.0)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        self.title.set_max_width_chars(18)
        self.append(self.title)

        self.subtitle = ArtistLink(
            window,
            name=album_artist_name(album),
            artist_id=album.artist_id,
            ellipsize_chars=18,
        )
        self.subtitle.add_css_class("caption")
        self.append(self.subtitle)

        self.badges = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.append(self.badges)
        self._rebuild_badges()

        self.cover.set_art(album.art_path)

        if window is not None:
            self.actions.set_menu_factory(
                lambda: album_menu(self.album, window, window.library, window.player)
            )
            if self.actions.favorite is not None:
                self.actions.favorite.connect("clicked", self._on_favorite)
            self.actions.set_state(favorite=album.favorite)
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

        # Right-click is the expected route to the album menu; it reuses the
        # same shared menu as the overflow button and keyboard shortcut.
        secondary = Gtk.GestureClick()
        secondary.set_button(Gdk.BUTTON_SECONDARY)
        secondary.connect("pressed", self._on_secondary_pressed)
        self.add_controller(secondary)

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

    def _rebuild_badges(self) -> None:
        child = self.badges.get_first_child()
        while child is not None:
            following = child.get_next_sibling()
            self.badges.remove(child)
            child = following
        if self.album.is_compilation:
            self.badges.append(compilation_badge())
        if self.album.rating:
            self.badges.append(rating_badge(self.album.rating))
        if self.album.favorite:
            self.badges.append(favorite_badge())
        self.badges.set_visible(self.badges.get_first_child() is not None)

    # -- activation ------------------------------------------------------

    def _activate(self) -> None:
        self.on_activate(self.album.id)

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

    def _present_menu(self, x=None, y=None) -> bool:
        if self.window is None:
            return False
        menu, group = album_menu(
            self.album, self.window, self.window.library, self.window.player
        )
        present_entity_menu(self, menu, group, x=x, y=y)
        return True

    def _on_secondary_pressed(self, _gesture, _n, x, y) -> None:
        self._present_menu(x, y)

    # -- write-through ---------------------------------------------------

    def _on_favorite(self, button) -> None:
        favorite = bool(button.get_active())
        self.window.library.db.set_album_favorite(self.album.id, favorite)
        self.album.favorite = favorite
        self.actions.set_state(favorite=favorite)
        self._rebuild_badges()
        self.window.invalidate_favourites()

    def update(self, album: Album) -> None:
        self.album = album
        self.cover.set_art(album.art_path)
        self.title.set_label(album.title)
        self.subtitle.set_artist(album_artist_name(album), album.artist_id)
        self.set_tooltip_text(f"{album.title}\n{album_artist_name(album)}")
        self._rebuild_badges()
        self.actions.set_state(favorite=album.favorite)


class CompactAlbumTile(Gtk.Box):
    """Horizontal art + text tile, used in the search strip."""

    __gtype_name__ = "MusikaCompactAlbumTile"

    def __init__(
        self,
        album: Album,
        covers,
        on_activate,
        *,
        width: int | None = None,
        cover_size: int | None = None,
        window=None,
    ):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.album = album
        self.window = window
        self.on_activate = on_activate
        if width is None:
            width = 220
        if cover_size is None:
            cover_size = 56
        self.add_css_class("compact-album-tile")
        self.set_size_request(width, 64)
        self.set_focusable(True)

        self.cover = Cover(covers, cover_size, async_load=True)
        self.cover.set_art(album.art_path)
        self.append(self.cover)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        box.set_valign(Gtk.Align.CENTER)
        title = Gtk.Label(label=album.title)
        title.add_css_class("body")
        title.set_xalign(0.0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(18)
        subtitle = ArtistLink(
            window,
            name=album_artist_name(album),
            artist_id=album.artist_id,
            ellipsize_chars=18,
        )
        subtitle.add_css_class("caption")
        box.append(title)
        box.append(subtitle)
        self.append(box)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)

        gesture = Gtk.GestureClick()
        gesture.connect("released", self._on_clicked)
        self.add_controller(gesture)

        secondary = Gtk.GestureClick()
        secondary.set_button(Gdk.BUTTON_SECONDARY)
        secondary.connect("pressed", self._on_secondary_pressed)
        self.add_controller(secondary)

    def _on_clicked(self, _gesture, _n, x, y) -> None:
        widget = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        while widget is not None and widget is not self:
            if isinstance(widget, (Gtk.Button, Gtk.MenuButton)):
                return
            widget = widget.get_parent()
        self._activate()

    def _on_secondary_pressed(self, _gesture, _n, x, y) -> None:
        self._present_menu(x, y)

    def _present_menu(self, x=None, y=None) -> bool:
        window = self.window
        library = getattr(window, "library", None)
        player = getattr(window, "player", None)
        if window is None or library is None or player is None:
            return False
        menu, group = album_menu(self.album, window, library, player)
        present_entity_menu(self, menu, group, x=x, y=y)
        return True

    def _activate(self) -> None:
        self.on_activate(self.album.id)

    def _on_key_pressed(self, _controller, keyval, _keycode, state) -> bool:
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            self._activate()
            return True
        if keyval == Gdk.KEY_Menu or (
            keyval == Gdk.KEY_F10 and state & Gdk.ModifierType.SHIFT_MASK
        ):
            return self._present_menu()
        return False
