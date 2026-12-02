"""Shared contextual controls for rows, tiles and heroes."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk

from .rating import FavoriteButton, StarRating


def _focus_within(widget: Gtk.Widget) -> bool:
    current = widget
    while current is not None:
        if current.has_focus():
            return True
        current = current.get_focus_child()
    return False


class RatingTrigger(Gtk.MenuButton):
    """One star + value; opens a StarRating popover. Emits changed(int)."""

    __gtype_name__ = "MusikaRatingTrigger"
    __gsignals__ = {"changed": (GObject.SignalFlags.RUN_FIRST, None, (int,))}

    def __init__(self, size: int = 14) -> None:
        super().__init__()
        self.add_css_class("flat")
        self.add_css_class("rating-trigger")
        self.set_always_show_arrow(False)
        self._size = size
        self._rating = 0
        self._image = Gtk.Image(icon_name="non-starred-symbolic", pixel_size=size)
        self._value = Gtk.Label(label="")
        self._value.add_css_class("rating-trigger-value")
        child = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        child.append(self._image)
        child.append(self._value)
        self.set_child(child)

        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        box.set_margin_start(10)
        box.set_margin_end(10)
        self._stars = StarRating(18)
        self._stars.connect("changed", self._on_stars_changed)
        clear = Gtk.Button(label="Clear")
        clear.add_css_class("flat")
        clear.connect("clicked", lambda _b: self._clear())
        box.append(self._stars)
        box.append(clear)
        popover.set_child(box)
        self.set_popover(popover)
        self._refresh()

    def set_rating(self, rating: int) -> None:
        self._apply(rating, emit=False)

    def get_rating(self) -> int:
        return self._rating

    def _apply(self, value: int, emit: bool) -> None:
        value = max(0, min(5, int(value or 0)))
        self._rating = value
        self._stars.set_rating(value)
        self._refresh()
        if emit:
            self.emit("changed", value)

    def _refresh(self) -> None:
        has_rating = self._rating > 0
        self._image.set_from_icon_name(
            "starred-symbolic" if has_rating else "non-starred-symbolic"
        )
        self._value.set_label(str(self._rating) if has_rating else "")
        self._value.set_visible(has_rating)
        if has_rating:
            self.add_css_class("has-rating")
        else:
            self.remove_css_class("has-rating")
        text = f"Rating: {self._rating} of 5" if has_rating else "Set rating"
        self.set_tooltip_text(text)
        self.update_property([Gtk.AccessibleProperty.LABEL], [text])

    def _on_stars_changed(self, _stars, value: int) -> None:
        self._apply(value, emit=True)
        self.popdown()

    def _clear(self) -> None:
        self._apply(0, emit=True)
        self.popdown()


class HoverActions(Gtk.Box):
    """Rating + favourite (revealed) and an always-visible overflow menu."""

    def __init__(
        self,
        size: int = 14,
        *,
        show_rating: bool = True,
        show_favorite: bool = True,
        auto_show_marks: bool = True,
        compact: bool = False,
        hide_when_idle: bool = False,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.add_css_class("row-actions")
        if compact:
            self.add_css_class("compact-actions")
        self.set_size_request(64 if compact else 92, -1)
        self.set_valign(Gtk.Align.CENTER)
        self._revealed = False
        self._has_marks = False
        self._auto_show_marks = auto_show_marks
        self._hide_when_idle = hide_when_idle
        self._extras: list[Gtk.Widget] = []
        self._factory = None
        self._group = None

        self.reveal = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.reveal.add_css_class("reveal-controls")
        self.reveal.set_size_request(30 if compact else 60, -1)
        self.rating = RatingTrigger(size) if show_rating else None
        self.favorite = FavoriteButton(size + 2) if show_favorite else None
        if self.rating is not None:
            self.reveal.append(self.rating)
        if self.favorite is not None:
            self.reveal.append(self.favorite)

        self.overflow = Gtk.MenuButton()
        self.overflow.add_css_class("flat")
        self.overflow.add_css_class("overflow-button")
        self.overflow.set_icon_name("view-more-symbolic")
        self.overflow.set_tooltip_text("More actions")
        self.overflow.set_size_request(26 if compact else 28, 26 if compact else 28)
        self.overflow.set_create_popup_func(self._create_menu)

        self.append(self.reveal)
        self.append(self.overflow)
        self._apply_visibility()

    def set_menu_factory(self, factory) -> None:
        """factory() -> (Gio.Menu, Gio.SimpleActionGroup); called at popup time."""
        self._factory = factory

    def set_state(self, *, rating: int = 0, favorite: bool = False) -> None:
        rating = int(rating or 0)
        favorite = bool(favorite)
        if self.rating is not None:
            self.rating.set_rating(rating)
        if self.favorite is not None:
            self.favorite.set_favorite(favorite)
        self._has_marks = bool(rating or favorite)
        self._apply_visibility()

    def set_revealed(self, revealed: bool) -> None:
        self._revealed = bool(revealed)
        self._apply_visibility()

    def attach(self, host: Gtk.Widget, extras=()) -> None:
        """Reveal on host hover/focus; `extras` (e.g. play/shuffle buttons)
        get the same reveal treatment but always hide when not revealed."""
        self._extras = list(extras)
        motion = Gtk.EventControllerMotion()
        # ListView rows sit inside a scrolling widget that can consume motion;
        # capture guarantees the row still sees hover for its actions.
        motion.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        motion.connect("enter", lambda *_a: self.set_revealed(True))
        motion.connect("leave", lambda *_a: self._on_leave(host))
        host.add_controller(motion)

        focus = Gtk.EventControllerFocus()
        focus.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        focus.connect("enter", lambda *_a: self.set_revealed(True))
        focus.connect("leave", lambda *_a: GLib.idle_add(self._leave_if_outside, host))
        host.add_controller(focus)
        self._apply_visibility()

    def _on_leave(self, host: Gtk.Widget) -> None:
        if _focus_within(host):
            self.set_revealed(True)
        else:
            self.set_revealed(False)

    def _leave_if_outside(self, host: Gtk.Widget) -> bool:
        if not _focus_within(host):
            self.set_revealed(False)
        return False

    def _create_menu(self, button: Gtk.MenuButton) -> None:
        if self._group is not None:
            button.insert_action_group("ctx", None)
            self._group = None
        if self._factory is None:
            return
        result = self._factory()
        if result is None:
            return
        menu, group = result
        self._group = group
        button.set_menu_model(menu)
        button.insert_action_group("ctx", group)

    def _apply_visibility(self) -> None:
        shown = self._revealed or (self._auto_show_marks and self._has_marks)
        if shown:
            self.reveal.remove_css_class("actions-hidden")
        else:
            self.reveal.add_css_class("actions-hidden")
        self.reveal.set_can_target(shown)
        if self.rating is not None:
            self.rating.set_can_target(shown)
        if self.favorite is not None:
            self.favorite.set_can_target(shown)
        if self._hide_when_idle:
            if self._revealed:
                self.remove_css_class("actions-hidden")
            else:
                self.add_css_class("actions-hidden")
            self.set_can_target(self._revealed)
        for extra in self._extras:
            if self._revealed:
                extra.remove_css_class("actions-hidden")
            else:
                extra.add_css_class("actions-hidden")
            extra.set_can_target(self._revealed)
