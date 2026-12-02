"""Large-letter overlay shown while a long list is being scrolled."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import GLib, Gtk

HIDE_AFTER_MS = 700


def initial_for(value, fallback: str = "#") -> str:
    """Return the alphabetic bucket for an artist/title/album string."""
    text = (value or "").strip()
    if not text:
        return fallback
    letter = text[0].upper()
    return letter if letter.isalpha() else fallback


def index_for_scroll(value: float, row_height: int, count: int) -> int:
    """Approximate the first visible item from a vertical adjustment."""
    if count <= 0 or row_height <= 0:
        return 0
    return max(0, min(count - 1, int(max(0.0, value) / row_height)))


class LetterPopup(Gtk.Box):
    """A non-interactive centred letter that fades away after a scroll."""

    __gtype_name__ = "MusikaLetterPopup"

    def __init__(self) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.add_css_class("letter-popup")
        self.set_halign(Gtk.Align.CENTER)
        self.set_valign(Gtk.Align.CENTER)
        self.set_can_target(False)
        self.set_can_focus(False)
        self.set_visible(False)

        self.label = Gtk.Label(label="")
        self.label.add_css_class("letter-popup-label")
        self.append(self.label)
        self._hide_source = 0

    def show_letter(self, letter: str) -> None:
        text = (letter or "").strip().upper()
        if not text:
            self.hide()
            return
        self.label.set_text(text)
        self.set_visible(True)
        if self._hide_source:
            GLib.source_remove(self._hide_source)
        self._hide_source = GLib.timeout_add(HIDE_AFTER_MS, self._hide)

    def hide(self) -> None:
        if self._hide_source:
            GLib.source_remove(self._hide_source)
            self._hide_source = 0
        self.set_visible(False)

    def _hide(self) -> bool:
        self._hide_source = 0
        self.set_visible(False)
        return False
