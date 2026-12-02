"""Square album-art widget with a graceful placeholder."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk


class Cover(Gtk.Box):
    """Fixed-size, cropped album art (or a placeholder icon)."""

    __gtype_name__ = "MusikaCover"

    def __init__(self, covers, size: int, circular: bool = False, icon: str = "audio-x-generic-symbolic"):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._covers = covers
        self._size = size
        self._path: str | None = None

        self.add_css_class("cover-art")
        if circular:
            self.add_css_class("circular")
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_hexpand(False)
        self.set_vexpand(False)
        self.set_overflow(Gtk.Overflow.HIDDEN)

        # Gtk.Picture reports the paintable's exact size as its natural size, so
        # a tile keeps its square shape even inside a FlowBox cell.
        self._picture = Gtk.Picture(can_shrink=True)
        self._picture.set_content_fit(Gtk.ContentFit.COVER)
        self._picture.set_size_request(size, size)
        self._picture.set_halign(Gtk.Align.CENTER)
        self._picture.set_valign(Gtk.Align.CENTER)
        self._picture.set_visible(False)
        self.append(self._picture)

        self._placeholder = Gtk.Image(icon_name=icon, pixel_size=max(16, int(size * 0.36)))
        self._placeholder.add_css_class("dim-label")
        self._placeholder.set_halign(Gtk.Align.CENTER)
        self._placeholder.set_valign(Gtk.Align.CENTER)
        self._placeholder.set_vexpand(True)
        self._placeholder.set_hexpand(True)
        self.append(self._placeholder)

    def set_art(self, art_path: str | None) -> None:
        if art_path == self._path:
            return
        self._path = art_path
        texture = self._covers.texture(art_path, self._size)
        if texture is not None:
            self._picture.set_paintable(texture)
            self._picture.set_visible(True)
            self._placeholder.set_visible(False)
        else:
            self._picture.set_visible(False)
            self._placeholder.set_visible(True)


class IconTile(Gtk.Image):
    """Rounded colour tile with a symbolic icon — used for playlists/genres."""

    __gtype_name__ = "MusikaIconTile"

    def __init__(self, icon_name: str, size: int = 40, css: str = "icon-tile"):
        super().__init__(icon_name=icon_name, pixel_size=int(size * 0.45))
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.add_css_class(css)
