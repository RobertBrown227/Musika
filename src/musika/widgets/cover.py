"""Square album-art widget with a graceful placeholder."""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk


class Cover(Gtk.Box):
    """Fixed-size, cropped album art (or a placeholder icon)."""

    __gtype_name__ = "MusikaCover"

    def __init__(
        self,
        covers,
        size: int,
        circular: bool = False,
        icon: str = "audio-x-generic-symbolic",
        async_load: bool = False,
    ):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._covers = covers
        self._size = size
        self._path: str | None = None
        self._async = async_load
        self._token = 0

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
        # a tile keeps its square shape even inside a FlowBox cell. Cairo mode
        # uses a DrawingArea with a cached pixbuf: Gtk.Picture's texture path
        # re-downloads large covers on every window repaint and is far too slow.
        self._image_mode = bool(os.environ.get("MUSIKA_COVER_IMAGE")) or (
            os.environ.get("GSK_RENDERER") == "cairo"
        )
        self._cover_pixbuf = None
        if self._image_mode:
            self._picture = Gtk.DrawingArea()
            self._picture.set_size_request(size, size)
            self._picture.set_halign(Gtk.Align.CENTER)
            self._picture.set_valign(Gtk.Align.CENTER)
            self._picture.set_visible(False)
            self._picture.set_draw_func(self._draw_pixbuf)
        else:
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
        self._token += 1
        token = self._token

        if not art_path:
            self._show_placeholder()
            return
        if self._image_mode:
            if self._async:
                self._show_placeholder()
                self._covers.pixbuf_async(
                    art_path,
                    self._size,
                    lambda pixbuf, token=token, path=art_path: self._apply_pixbuf(
                        pixbuf, token, path
                    ),
                )
                return
            pixbuf = self._covers.pixbuf(art_path, self._size)
            self._apply_pixbuf(pixbuf, None, art_path)
            return
        if self._async:
            # Show the placeholder until the background decode finishes; the
            # token makes a late result for a rebound row harmless.
            self._show_placeholder()
            self._covers.texture_async(
                art_path,
                self._size,
                lambda texture, token=token, path=art_path: self._apply(
                    texture, token, path
                ),
            )
            return
        self._apply(self._covers.texture(art_path, self._size), None, art_path)

    def _apply(self, texture, token: int | None, path: str) -> None:
        if token is not None and (token != self._token or path != self._path):
            return
        if texture is not None:
            self._picture.set_paintable(texture)
            self._picture.set_visible(True)
            self._placeholder.set_visible(False)
        else:
            self._show_placeholder()

    def _show_placeholder(self) -> None:
        self._picture.set_visible(False)
        self._placeholder.set_visible(True)

    def _draw_pixbuf(self, _area, context, width: int, height: int) -> None:
        pixbuf = self._cover_pixbuf
        if pixbuf is None:
            return
        x = (width - pixbuf.get_width()) // 2
        y = (height - pixbuf.get_height()) // 2
        Gdk.cairo_set_source_pixbuf(context, pixbuf, x, y)
        context.paint()

    def _apply_pixbuf(self, pixbuf, token: int | None, path: str) -> None:
        if token is not None and (token != self._token or path != self._path):
            return
        if pixbuf is not None:
            self._cover_pixbuf = pixbuf
            self._picture.queue_draw()
            self._picture.set_visible(True)
            self._placeholder.set_visible(False)
        else:
            self._show_placeholder()


class IconTile(Gtk.Image):
    """Rounded colour tile with a symbolic icon — used for playlists/genres."""

    __gtype_name__ = "MusikaIconTile"

    def __init__(self, icon_name: str, size: int = 40, css: str = "icon-tile"):
        super().__init__(icon_name=icon_name, pixel_size=int(size * 0.45))
        self.set_size_request(size, size)
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.add_css_class(css)
