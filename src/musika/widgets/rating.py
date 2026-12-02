"""Star rating and favourite controls."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GObject, Gtk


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
        self.update_property([Gtk.AccessibleProperty.LABEL], ["Rating"])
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
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)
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

    def _focused_index(self) -> int:
        focus = self.get_focus_child()
        for index, button in enumerate(self._buttons):
            if button is focus:
                return index
        return max(0, min(len(self._buttons) - 1, self._rating - 1))

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_Left:
            target = self._focused_index() - 1
        elif keyval == Gdk.KEY_Right:
            target = self._focused_index() + 1
        elif keyval == Gdk.KEY_Home:
            target = 0
        elif keyval == Gdk.KEY_End:
            target = len(self._buttons) - 1
        else:
            return False
        target = max(0, min(len(self._buttons) - 1, target))
        self._buttons[target].grab_focus()
        return True

    def _refresh(self) -> None:
        shown = self._preview or self._rating
        for index, button in enumerate(self._buttons, start=1):
            label = f"Rate {index} of 5"
            button.set_tooltip_text(label)
            button.update_property([Gtk.AccessibleProperty.LABEL], [label])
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
            label = "Remove from favourites"
        else:
            self.remove_css_class("active")
            label = "Add to favourites"
        self.set_tooltip_text(label)
        self.update_property([Gtk.AccessibleProperty.LABEL], [label])
