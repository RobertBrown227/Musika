"""Star rating and favourite controls."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GObject, Gtk


class StarRating(Gtk.Box):
    """Five clickable stars; click the same star again to clear the rating."""

    __gtype_name__ = "MusikaStarRating"

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, (int,)),
    }

    def __init__(self, size: int = 16) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self._rating = 0
        self._preview = 0
        self._buttons: list[Gtk.Button] = []
        self.add_css_class("star-rating")
        for index in range(5):
            button = Gtk.Button()
            button.add_css_class("flat")
            button.add_css_class("star-button")
            button.set_child(Gtk.Image(icon_name="non-starred-symbolic", pixel_size=size))
            button.connect("clicked", self._on_star_clicked, index + 1)
            motion = Gtk.EventControllerMotion()
            motion.connect("enter", self._on_star_enter, index + 1)
            motion.connect("leave", self._on_star_leave)
            button.add_controller(motion)
            self.append(button)
            self._buttons.append(button)
        self._refresh()

    def set_rating(self, rating: int) -> None:
        self._rating = max(0, min(5, int(rating or 0)))
        self._preview = 0
        self._refresh()

    def get_rating(self) -> int:
        return self._rating

    def _on_star_clicked(self, _button, value: int) -> None:
        self._rating = 0 if value == self._rating else value
        self._preview = 0
        self._refresh()
        self.emit("changed", self._rating)

    def _on_star_enter(self, _controller, _x, _y, value: int) -> None:
        self._preview = value
        self._refresh()

    def _on_star_leave(self, _controller) -> None:
        self._preview = 0
        self._refresh()

    def _refresh(self) -> None:
        shown = self._preview or self._rating
        for index, button in enumerate(self._buttons, start=1):
            image = button.get_child()
            if image is not None:
                image.set_from_icon_name(
                    "starred-symbolic" if index <= shown else "non-starred-symbolic"
                )
            if index <= shown:
                button.add_css_class("active")
            else:
                button.remove_css_class("active")


class FavoriteButton(Gtk.ToggleButton):
    __gtype_name__ = "MusikaFavoriteButton"

    def __init__(self, size: int = 18) -> None:
        super().__init__()
        self.add_css_class("flat")
        self.add_css_class("favorite-button")
        self.set_child(Gtk.Image(icon_name="emblem-favorite-symbolic", pixel_size=size))
        self.set_tooltip_text("Favourite")
        self.connect("toggled", self._sync_style)
        self._sync_style()

    def set_favorite(self, favorite: bool) -> None:
        self.set_active(bool(favorite))
        self._sync_style()

    def _sync_style(self, *_args) -> None:
        if self.get_active():
            self.add_css_class("active")
            self.set_tooltip_text("Remove from favourites")
        else:
            self.remove_css_class("active")
            self.set_tooltip_text("Add to favourites")
