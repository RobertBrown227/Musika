"""Seek bar that actually seeks, with a little glow when you reach for it.

Gtk.Scale swallowed the click before the bar's gesture saw it, so the old
scrubber did nothing. This draws its own track and handles pointer input
directly, which also makes clicking anywhere on the bar jump to that point.
"""

from __future__ import annotations

import math

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GObject, Gtk

# The app icon's neon signature, used when the artwork offers no colour of its
# own.
CYAN = (0.22, 0.85, 1.0)
MAGENTA = (1.0, 0.32, 0.82)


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
        "preview": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
    }

    def __init__(self) -> None:
        super().__init__()
        self._fraction = 0.0
        self._hover = False
        self._dragging = False
        self._hover_amount = 0.0
        self._hover_target = 0.0
        self._hover_source = 0
        self._last_frame = 0.0
        self._start_x = 0.0
        self._colors = (CYAN, MAGENTA)
        self.set_hexpand(True)
        self.set_size_request(-1, 30)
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
        drag.connect("drag-end", self._on_drag_end)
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

    def set_colors(self, colors) -> None:
        """Tint the fill from the cover; ``None`` restores the brand pair."""
        colors = colors or (CYAN, MAGENTA)
        if colors == self._colors:
            return
        self._colors = colors
        self.queue_draw()

    # ----------------------------------------------------------------- events

    def _preview(self, x: float) -> None:
        width = self.get_width()
        if width >= 2:
            self.emit("preview", max(0.0, min(1.0, x / width)))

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
        self._dragging = True
        self.grab_focus()
        self._set_hover_target(1.0)
        self._preview(x)
        self._seek(x)

    def _on_drag_update(self, _gesture, offset_x: float, _offset_y: float) -> None:
        x = self._start_x + offset_x
        self._preview(x)
        self._seek(x)

    def _on_drag_end(self, _gesture, _offset_x: float, _offset_y: float) -> None:
        self._dragging = False
        self._set_hover_target(1.0 if self._hover else 0.0)

    def _on_motion(self, _controller, x: float, _y: float) -> None:
        self._hover = True
        self._set_hover_target(1.0)
        self._preview(x)

    def _on_leave(self, _controller) -> None:
        self._hover = False
        if not self._dragging:
            self._set_hover_target(0.0)
        self.emit("preview", -1.0)

    def _on_key(self, _controller, keyval, _keycode, _state) -> bool:
        step = 0.02
        if keyval == Gdk.KEY_Left:
            self._seek(max(0.0, self._fraction - step) * self.get_width())
            return True
        if keyval == Gdk.KEY_Right:
            self._seek(min(1.0, self._fraction + step) * self.get_width())
            return True
        return False

    # --------------------------------------------------------------- hover lift

    def _set_hover_target(self, target: float) -> None:
        self._hover_target = target
        settings = Gtk.Settings.get_default()
        if settings is not None and not settings.get_property("gtk-enable-animations"):
            self._hover_amount = target
            self.queue_draw()
            return
        if not self._hover_source and abs(self._hover_amount - target) > 0.001:
            self._last_frame = 0.0
            self._hover_source = self.add_tick_callback(self._on_tick)

    def _on_tick(self, _widget, frame_clock) -> bool:
        now = frame_clock.get_frame_time() / 1_000_000
        if not self._last_frame:
            self._last_frame = now
        delta = min(0.05, max(1 / 240, now - self._last_frame))
        self._last_frame = now
        amount = self._hover_amount + (self._hover_target - self._hover_amount) * (
            1.0 - math.exp(-16.0 * delta)
        )
        if abs(amount - self._hover_target) < 0.004:
            amount = self._hover_target
        self._hover_amount = amount
        self.queue_draw()
        if amount == self._hover_target:
            self._hover_source = 0
            return False
        return True

    # ---------------------------------------------------------------- drawing

    def _colour(self, name: str, fallback: tuple[float, float, float, float]):
        ok, rgba = self.get_style_context().lookup_color(name)
        if ok:
            return rgba
        rgba = Gdk.RGBA()
        rgba.parse(f"rgba({fallback[0]}, {fallback[1]}, {fallback[2]}, {fallback[3]})")
        return rgba

    def _gradient(self, width: float):
        first, second = self._colors
        gradient = cairo.LinearGradient(0, 0, max(width, 1), 0)
        gradient.add_color_stop_rgba(0.0, *first, 0.98)
        gradient.add_color_stop_rgba(1.0, *second, 0.98)
        return gradient

    def _draw(self, _area, context, width: int, height: int) -> None:
        if width < 2:
            return
        background = self._colour("window_fg_color", (1.0, 1.0, 1.0, 0.18))
        lift = self._hover_amount

        track_height = 4.0 + 2.0 * lift
        top = (height - track_height) / 2
        filled = max(track_height, width * self._fraction)

        # Unfilled groove: quiet, with a hairline highlight on top.
        context.set_source_rgba(background.red, background.green, background.blue, 0.14)
        _rounded(context, 0, top, width, track_height, track_height / 2)
        context.fill()
        context.set_source_rgba(1.0, 1.0, 1.0, 0.055)
        _rounded(context, 0, top + 0.5, width, max(1.0, track_height * 0.32), track_height * 0.16)
        context.fill()

        if self._fraction > 0:
            glow = 0.10 + 0.16 * lift
            second = self._colors[1]
            context.set_source_rgba(second[0], second[1], second[2], glow)
            _rounded(
                context,
                0,
                top - 2.0,
                filled,
                track_height + 4.0,
                (track_height + 4.0) / 2,
            )
            context.fill()
            context.set_source(self._gradient(filled))
            _rounded(context, 0, top, filled, track_height, track_height / 2)
            context.fill()

        radius = 5.5 + 2.0 * lift
        cx = width * self._fraction
        cy = height / 2

        if lift > 0.01:
            second = self._colors[1]
            context.set_source_rgba(second[0], second[1], second[2], 0.20 * lift)
            context.arc(cx, cy, radius + 5.0, 0, math.pi * 2)
            context.fill()

        # White core with a coloured ring reads on both light and dark themes.
        context.set_source_rgba(1.0, 1.0, 1.0, 1.0)
        context.arc(cx, cy, radius, 0, math.pi * 2)
        context.fill()
        context.set_line_width(1.8)
        context.set_source(self._gradient(max(cx, 1.0)))
        context.arc(cx, cy, radius, 0, math.pi * 2)
        context.stroke()
