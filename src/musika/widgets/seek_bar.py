"""Seek bar that actually seeks.

Gtk.Scale swallowed the click before the bar's gesture saw it, so the old
scrubber did nothing. This draws its own track and handles pointer input
directly, which also makes clicking anywhere on the bar jump to that point.
"""

from __future__ import annotations

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GObject, Gtk


def _rounded(context, x: float, y: float, width: float, height: float, radius: float) -> None:
    radius = min(radius, height / 2, width / 2)
    context.new_sub_path()
    context.arc(x + width - radius, y + radius, radius, -math.pi / 2, 0)
    context.arc(x + width - radius, y + height - radius, radius, 0, math.pi / 2)
    context.arc(x + radius, y + height - radius, radius, math.pi / 2, math.pi)
    context.arc(x + radius, y + radius, radius, math.pi, math.pi * 1.5)
    context.close_path()


class SeekBar(Gtk.DrawingArea):
    __gtype_name__ = "MusikaSeekBar"

    __gsignals__ = {
        "seek": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
    }

    def __init__(self) -> None:
        super().__init__()
        self._fraction = 0.0
        self._hover = False
        self._start_x = 0.0
        self.set_hexpand(True)
        self.set_size_request(-1, 26)
        self.set_can_focus(True)
        self.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        self.set_draw_func(self._draw)

        click = Gtk.GestureClick()
        click.set_button(Gdk.BUTTON_PRIMARY)
        click.connect("released", self._on_click)
        self.add_controller(click)

        drag = Gtk.GestureDrag()
        drag.set_button(Gdk.BUTTON_PRIMARY)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        self.add_controller(drag)

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)

    # ------------------------------------------------------------------ state

    def set_fraction(self, fraction: float) -> None:
        fraction = max(0.0, min(1.0, float(fraction)))
        if abs(fraction - self._fraction) > 0.0005:
            self._fraction = fraction
            self.queue_draw()

    def get_fraction(self) -> float:
        return self._fraction

    # ----------------------------------------------------------------- events

    def _seek(self, x: float) -> None:
        width = self.get_width()
        if width < 2:
            return
        self._fraction = max(0.0, min(1.0, x / width))
        self.queue_draw()
        self.emit("seek", self._fraction)

    def _on_click(self, _gesture, _n_press, x: float, _y: float) -> None:
        self._seek(x)

    def _on_drag_begin(self, _gesture, x: float, _y: float) -> None:
        self._start_x = x
        self.grab_focus()
        self._seek(x)

    def _on_drag_update(self, _gesture, offset_x: float, _offset_y: float) -> None:
        self._seek(self._start_x + offset_x)

    def _on_motion(self, _controller, _x: float, _y: float) -> None:
        if not self._hover:
            self._hover = True
            self.queue_draw()

    def _on_leave(self, _controller) -> None:
        if self._hover:
            self._hover = False
            self.queue_draw()

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        step = 0.02
        if keyval == Gdk.KEY_Left:
            self._seek(max(0.0, self._fraction - step) * self.get_width())
            return True
        if keyval == Gdk.KEY_Right:
            self._seek(min(1.0, self._fraction + step) * self.get_width())
            return True
        return False

    # ---------------------------------------------------------------- drawing

    def _colour(self, name: str, fallback: tuple[float, float, float, float]):
        ok, rgba = self.get_style_context().lookup_color(name)
        if ok:
            return rgba
        rgba = Gdk.RGBA()
        rgba.parse(f"rgba({fallback[0]}, {fallback[1]}, {fallback[2]}, {fallback[3]})")
        return rgba

    def _draw(self, _area, context, width: int, height: int) -> None:
        if width < 2:
            return
        background = self._colour("window_fg_color", (1.0, 1.0, 1.0, 0.18))
        accent = self._colour("accent_bg_color", (0.35, 0.6, 1.0, 0.95))

        track_height = 4.0
        top = (height - track_height) / 2
        context.set_source_rgba(background.red, background.green, background.blue, 0.20)
        _rounded(context, 0, top, width, track_height, track_height / 2)
        context.fill()

        filled = max(track_height, width * self._fraction)
        context.set_source_rgba(accent.red, accent.green, accent.blue, 0.95)
        _rounded(context, 0, top, filled, track_height, track_height / 2)
        context.fill()

        radius = 7.0 if self._hover else 5.5
        context.set_source_rgba(accent.red, accent.green, accent.blue, 1.0)
        context.arc(width * self._fraction, height / 2, radius, 0, math.pi * 2)
        context.fill()
