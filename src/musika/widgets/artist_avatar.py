"""Circular artist portrait with an initials fallback."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk


class ArtistAvatar(Gtk.Box):
    """Fixed-size circular image, or the artist's initial when there is no image."""

    __gtype_name__ = "MusikaArtistAvatar"

    def __init__(self, covers, size: int = 38):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._covers = covers
        self._size = size
        self._image_path: str | None = None
        self._token = 0

        self.add_css_class("avatar-circle")
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_hexpand(False)
        self.set_vexpand(False)
        self.set_overflow(Gtk.Overflow.HIDDEN)

        self._picture = Gtk.Picture(can_shrink=True)
        self._picture.set_content_fit(Gtk.ContentFit.COVER)
        self._picture.set_size_request(size, size)
        self._picture.set_halign(Gtk.Align.CENTER)
        self._picture.set_valign(Gtk.Align.CENTER)
        self._picture.set_visible(False)
        self.append(self._picture)

        self._initials = Gtk.Label()
        self._initials.add_css_class("avatar-initials")
        if size >= 80:
            self._initials.add_css_class("avatar-initials-large")
        self._initials.set_halign(Gtk.Align.CENTER)
        self._initials.set_valign(Gtk.Align.CENTER)
        self._initials.set_hexpand(True)
        self._initials.set_vexpand(True)
        self.append(self._initials)

    def set_artist(self, name: str, image_path: str | None = None) -> None:
        self._initials.set_text((name or "?")[:1].upper())
        if image_path == self._image_path:
            return
        self._image_path = image_path
        self._token += 1
        token = self._token

        if not image_path:
            self._show_initials()
            return
        self._show_initials()
        self._covers.texture_async(
            image_path,
            self._size,
            lambda texture, token=token, path=image_path: self._apply(
                texture, token, path
            ),
        )

    def _apply(self, texture, token: int, path: str) -> None:
        if token != self._token or path != self._image_path:
            return
        if texture is not None:
            self._picture.set_paintable(texture)
            self._picture.set_visible(True)
            self._initials.set_visible(False)
        else:
            self._show_initials()

    def _show_initials(self) -> None:
        self._picture.set_visible(False)
        self._initials.set_visible(True)
