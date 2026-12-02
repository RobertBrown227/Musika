"""Album-art tinted background for the album page."""

from __future__ import annotations

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk

from ..palette import dominant_color, theme_color


class ArtworkBackdrop(Gtk.DrawingArea):
    """A vertical wash in the album's dominant colour, fading into the page.

    Drawn rather than styled with CSS so the colour can follow the artwork and
    the light/dark scheme without generating a stylesheet per album.
    """

    __gtype_name__ = "MusikaArtworkBackdrop"

    def __init__(self) -> None:
        super().__init__()
        self._rgb: tuple[float, float, float] | None = None
        self._dark = Adw.StyleManager.get_default().get_dark()
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_can_target(False)
        self.set_can_focus(False)
        self.set_draw_func(self._draw)
        Adw.StyleManager.get_default().connect("notify::dark", self._on_theme_changed)

    def _on_theme_changed(self, *_args) -> None:
        self._dark = Adw.StyleManager.get_default().get_dark()
        self.queue_draw()

    def set_from_art(self, covers, art_path: str | None) -> None:
        pixbuf = covers.pixbuf(art_path, 64) if art_path else None
        self._rgb = dominant_color(pixbuf)
        self.queue_draw()

    def set_color(self, rgb: tuple[float, float, float] | None) -> None:
        self._rgb = rgb
        self.queue_draw()

    def _draw(self, _area, context, width: int, height: int) -> None:
        if self._rgb is None or width <= 0 or height <= 0:
            return

        r, g, b, alpha = theme_color(self._rgb, self._dark)
        gradient = cairo.LinearGradient(0, 0, 0, height * 0.82)
        gradient.add_color_stop_rgba(0.0, r, g, b, alpha)
        gradient.add_color_stop_rgba(0.45, r, g, b, alpha * 0.45)
        gradient.add_color_stop_rgba(1.0, r, g, b, 0.0)
        context.set_source(gradient)
        context.rectangle(0, 0, width, height)
        context.fill()
