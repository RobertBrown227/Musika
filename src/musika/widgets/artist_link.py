"""Inline artist links used by rows, tiles and album pages."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gtk, Pango


class ArtistLink(Gtk.Button):
    """A flat label that opens the artist page when clicked.

    The link owns its click handler once; rows are recycled, so the artist id
    changes through :meth:`set_artist` rather than reconnecting signals.
    """

    __gtype_name__ = "MusikaArtistLink"

    def __init__(
        self,
        window,
        *,
        name: str = "",
        artist_id: int | None = None,
        ellipsize_chars: int = 40,
    ) -> None:
        super().__init__()
        self.window = window
        self._artist_id: int | None = None
        self.add_css_class("flat")
        self.add_css_class("artist-link")
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.CENTER)
        self.set_focus_on_click(False)
        self.set_can_focus(False)

        self.label = Gtk.Label()
        self.label.set_xalign(0.0)
        self.label.set_ellipsize(Pango.EllipsizeMode.END)
        self.label.set_max_width_chars(ellipsize_chars)
        self.set_child(self.label)
        self.connect("clicked", self._on_clicked)
        self.set_artist(name, artist_id)

    def set_artist(self, name: str | None, artist_id: int | None) -> None:
        self._artist_id = int(artist_id) if artist_id else None
        self.label.set_text(name or "")
        self.set_visible(bool(name))
        can_open = bool(
            name
            and self._artist_id
            and self.window is not None
            and hasattr(self.window, "open_artist")
        )
        self.set_can_target(can_open)
        if can_open:
            self.remove_css_class("artist-link-static")
            self.set_tooltip_text("Go to artist")
        else:
            self.add_css_class("artist-link-static")
            self.set_tooltip_text(None)

    def _on_clicked(self, _button) -> None:
        if self._artist_id and self.window is not None:
            self.window.open_artist(self._artist_id)


class AlbumLink(Gtk.Button):
    """A flat label that opens the album page when clicked."""

    __gtype_name__ = "MusikaAlbumLink"

    def __init__(
        self,
        window,
        *,
        name: str = "",
        album_id: int | None = None,
        ellipsize_chars: int = 40,
    ) -> None:
        super().__init__()
        self.window = window
        self._album_id: int | None = None
        self.add_css_class("flat")
        self.add_css_class("album-link")
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.CENTER)
        self.set_focus_on_click(False)
        self.set_can_focus(False)

        self.label = Gtk.Label()
        self.label.set_xalign(0.0)
        self.label.set_ellipsize(Pango.EllipsizeMode.END)
        self.label.set_max_width_chars(ellipsize_chars)
        self.set_child(self.label)
        self.connect("clicked", self._on_clicked)
        self.set_album(name, album_id)

    def set_album(self, name: str | None, album_id: int | None) -> None:
        self._album_id = int(album_id) if album_id else None
        self.label.set_text(name or "")
        self.set_visible(bool(name))
        can_open = bool(
            name
            and self._album_id
            and self.window is not None
            and hasattr(self.window, "open_album")
        )
        self.set_can_target(can_open)
        if can_open:
            self.remove_css_class("album-link-static")
            self.set_tooltip_text("Go to album")
        else:
            self.add_css_class("album-link-static")
            self.set_tooltip_text(None)

    def _on_clicked(self, _button) -> None:
        if self._album_id and self.window is not None:
            self.window.open_album(self._album_id)
