"""Album cover tile used in grids and strips."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gtk, Pango

from ..models import Album
from .cover import Cover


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


class AlbumTile(Gtk.Box):
    __gtype_name__ = "MusikaAlbumTile"

    def __init__(self, album: Album, covers, on_activate, size: int = 168):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.album = album
        self.add_css_class("album-tile")
        self.set_size_request(size, -1)
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.set_tooltip_text(f"{album.title}\n{album_artist_name(album)}")

        self.cover = Cover(covers, size, async_load=True)
        self.append(self.cover)

        title = Gtk.Label(label=album.title)
        title.add_css_class("body")
        title.set_xalign(0.0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(18)
        self.append(title)

        subtitle = Gtk.Label(label=album_artist_name(album))
        subtitle.add_css_class("dim-label")
        subtitle.add_css_class("caption")
        subtitle.set_xalign(0.0)
        subtitle.set_ellipsize(Pango.EllipsizeMode.END)
        subtitle.set_max_width_chars(18)
        self.append(subtitle)

        badges = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        if album.is_compilation:
            badges.append(compilation_badge())
        if album.rating:
            badges.append(rating_badge(album.rating))
        if album.favorite:
            badges.append(favorite_badge())
        if badges.get_first_child() is not None:
            self.append(badges)

        self.cover.set_art(album.art_path)

        gesture = Gtk.GestureClick()
        gesture.connect("released", lambda *_a: on_activate(self.album.id))
        self.add_controller(gesture)

    def update(self, album: Album) -> None:
        self.album = album
        self.cover.set_art(album.art_path)


class CompactAlbumTile(Gtk.Box):
    """Horizontal art + text tile, used in the search strip."""

    __gtype_name__ = "MusikaCompactAlbumTile"

    def __init__(self, album: Album, covers, on_activate):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.album = album
        self.add_css_class("compact-album-tile")
        self.set_size_request(220, 64)

        self.cover = Cover(covers, 56, async_load=True)
        self.cover.set_art(album.art_path)
        self.append(self.cover)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        box.set_valign(Gtk.Align.CENTER)
        title = Gtk.Label(label=album.title)
        title.add_css_class("body")
        title.set_xalign(0.0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(18)
        subtitle = Gtk.Label(label=album_artist_name(album))
        subtitle.add_css_class("dim-label")
        subtitle.add_css_class("caption")
        subtitle.set_xalign(0.0)
        subtitle.set_ellipsize(Pango.EllipsizeMode.END)
        subtitle.set_max_width_chars(18)
        box.append(title)
        box.append(subtitle)
        self.append(box)

        gesture = Gtk.GestureClick()
        gesture.connect("released", lambda *_a: on_activate(self.album.id))
        self.add_controller(gesture)
