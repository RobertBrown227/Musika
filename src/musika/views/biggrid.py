"""A pannable wall of album art.

The whole library sits on a large gap-free grid. The wall only moves while the
pointer is near an edge of the view, so the centre is a stable place to hover
and click. Tiles are drawn into the snapshot rather than being widgets, and
covers are pre-scaled off the main thread, so panning costs no image work.
"""

from __future__ import annotations

import math
import os
import random
import time
from collections import OrderedDict

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gdk, GLib, Graphene, Gsk, Gtk, Pango

from ..models import Album, plural
from .common import dim_label, icon_text_button, title_label

TILE = 168
COLS = 48
ROWS = 36
EDGE_FRACTION = 0.12
EDGE_MIN = 56.0
MAX_SPEED = 1250.0
HOVER_SCALE = 1.07
MAX_TEXTURES = 96


class AlbumWall(Gtk.Widget):
    """A large, gap-free grid of album art that pans from the edges."""

    __gtype_name__ = "MusikaAlbumWall"

    def __init__(self, window, library) -> None:
        super().__init__()
        self.win = window
        self.library = library
        self._albums: list[Album] = []
        self._cells: list[int] = []
        self._textures: OrderedDict[int, Gdk.Texture] = OrderedDict()
        self._covers = library.covers
        self._requested: set[int] = set()
        self._generation = 0
        self._placed = False
        self._ready = False
        self._offset = [0.0, 0.0]
        self._velocity = [0.0, 0.0]
        self._pointer = (0.0, 0.0)
        self._hover: tuple[int, int, int, Album] | None = None
        self._tick_id = 0
        self._last_frame = 0.0
        self._dragging = False
        self._drag_start = [0.0, 0.0]
        self._drag_sample = (0.0, 0.0, 0.0)
        self._inertia = [0.0, 0.0]
        self._check_source = 0
        self._size = (0, 0)

        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_overflow(Gtk.Overflow.HIDDEN)

        self._shadow_color = Gdk.RGBA()
        self._shadow_color.parse("rgba(0, 0, 0, 0.52)")
        self._label_background = Gdk.RGBA()
        self._label_background.parse("rgba(0.05, 0.05, 0.06, 0.92)")
        self._label_color = Gdk.RGBA()
        self._label_color.parse("rgb(255, 255, 255)")
        self._placeholder_color = Gdk.RGBA()
        self._placeholder_color.parse("rgba(0.55, 0.55, 0.60, 0.10)")

        motion = Gtk.EventControllerMotion()
        motion.connect("motion", self._on_motion)
        motion.connect("leave", self._on_leave)
        self.add_controller(motion)

        scroll = Gtk.EventControllerScroll(
            flags=Gtk.EventControllerScrollFlags.BOTH_AXES
            | Gtk.EventControllerScrollFlags.KINETIC
        )
        scroll.connect("scroll", self._on_scroll)
        self.add_controller(scroll)

        click = Gtk.GestureClick()
        click.connect("released", self._on_clicked)
        self.add_controller(click)

        context = Gtk.GestureClick()
        context.set_button(3)
        context.connect("released", self._on_context_menu)
        self.add_controller(context)

        drag = Gtk.GestureDrag()
        drag.set_button(Gdk.BUTTON_MIDDLE)
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-update", self._on_drag_update)
        drag.connect("drag-end", self._on_drag_end)
        self.add_controller(drag)

        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)

    # ------------------------------------------------------------------- data

    def set_albums(self, albums: list[Album], *, shuffle: bool = False) -> None:
        self._generation += 1
        self._albums = list(albums)
        self._textures.clear()
        self._requested.clear()
        self._cells = []
        self._hover = None
        if self._albums:
            self._build_cells(seed=None if shuffle else 20261201)
        self.queue_draw()

    def shuffle(self) -> None:
        if not self._albums:
            return
        self._generation += 1
        self._requested.clear()
        self._build_cells(seed=time.time_ns())
        self._hover = None
        self.queue_draw()

    def _build_cells(self, seed) -> None:
        rng = random.Random(seed)
        total = COLS * ROWS
        self._cells = []
        while len(self._cells) < total:
            deck = list(range(len(self._albums)))
            rng.shuffle(deck)
            self._cells.extend(deck)
        del self._cells[total:]

    # -------------------------------------------------------------- geometry

    def _world(self) -> tuple[int, int]:
        return COLS * TILE, ROWS * TILE

    def _clamp_offset(self) -> None:
        world_w, world_h = self._world()
        max_x = max(0, world_w - self.get_width())
        max_y = max(0, world_h - self.get_height())
        self._offset[0] = min(max(self._offset[0], 0.0), float(max_x))
        self._offset[1] = min(max(self._offset[1], 0.0), float(max_y))

    @staticmethod
    def _edge_speed(position: float, size: float) -> float:
        if size < 1:
            return 0.0
        band = max(EDGE_MIN, size * EDGE_FRACTION)
        if position < band:
            return -MAX_SPEED * ((band - position) / band) ** 2
        if position > size - band:
            return MAX_SPEED * ((position - (size - band)) / band) ** 2
        return 0.0

    def _edge_velocity(self) -> list[float]:
        if self._dragging or self.get_width() < 2:
            return [0.0, 0.0]
        x, y = self._pointer
        return [
            self._edge_speed(x, self.get_width()),
            self._edge_speed(y, self.get_height()),
        ]

    def _on_drag_begin(self, _gesture, _x: float, _y: float) -> None:
        self._dragging = True
        self._drag_start = list(self._offset)
        self._drag_sample = (time.monotonic(), 0.0, 0.0)
        self._last_move_time = time.monotonic()
        self._inertia = [0.0, 0.0]
        self._velocity = [0.0, 0.0]

    def _on_drag_update(self, _gesture, dx: float, dy: float) -> None:
        if not self._dragging:
            return
        self._offset = [self._drag_start[0] - dx, self._drag_start[1] - dy]
        self._clamp_offset()
        now = time.monotonic()
        previous_time, previous_x, previous_y = self._drag_sample
        moved_x = dx - previous_x
        moved_y = dy - previous_y
        if abs(moved_x) > 0.5 or abs(moved_y) > 0.5:
            delta = max(now - previous_time, 0.001)
            self._inertia = [-moved_x / delta, -moved_y / delta]
            self._last_move_time = now
        self._drag_sample = (now, dx, dy)
        self._update_hover()
        self.queue_draw()

    def _on_drag_end(self, _gesture, _dx: float, _dy: float) -> None:
        self._dragging = False
        # A pause before letting go should not fling the wall.
        if time.monotonic() - self._last_move_time > 0.12:
            self._inertia = [0.0, 0.0]
            return
        speed = math.hypot(*self._inertia)
        if speed < 60:
            self._inertia = [0.0, 0.0]
            return
        limit = 3200.0
        if speed > limit:
            scale = limit / speed
            self._inertia = [self._inertia[0] * scale, self._inertia[1] * scale]
        self._start_tick()

    def _on_motion(self, _controller, x: float, y: float) -> None:
        self._pointer = (x, y)
        if not self._dragging and not any(self._inertia):
            self._velocity = self._edge_velocity()
        self._update_hover()
        if self._velocity[0] or self._velocity[1]:
            self._start_tick()

    def _on_leave(self, *_args) -> None:
        self._velocity = [0.0, 0.0]
        if self._hover is not None:
            self._hover = None
            self.queue_draw()

    def _on_scroll(self, _controller, dx: float, dy: float) -> bool:
        self._offset[0] += dx * TILE
        self._offset[1] += dy * TILE
        self._clamp_offset()
        self._update_hover()
        self.queue_draw()
        return True

    def _album_at(self, x: float, y: float) -> Album | None:
        if not self._cells:
            return None
        world_x = x + self._offset[0]
        world_y = y + self._offset[1]
        col = int(world_x // TILE) % COLS
        row = int(world_y // TILE) % ROWS
        return self._albums[self._cells[row * COLS + col]]

    def _on_clicked(self, _gesture, _n_press, x: float, y: float) -> None:
        album = self._album_at(x, y)
        if album is None:
            return
        self.win.open_album(album.id)

    def _on_context_menu(self, _gesture, _n_press, x: float, y: float) -> None:
        album = self._album_at(x, y)
        if album is None:
            return
        from ..widgets.menus import album_menu, present_entity_menu

        menu, group = album_menu(album, self.win, self.library, self.win.player)
        present_entity_menu(self, menu, group, x=x, y=y)

    # ------------------------------------------------------------- animation

    def _start_tick(self) -> None:
        if self._tick_id or not self.get_mapped():
            return
        self._last_frame = 0.0
        self._tick_id = self.add_tick_callback(self._on_frame)

    def _on_frame(self, _widget, frame_clock) -> bool:
        # Frame-clock timing keeps panning locked to the compositor instead of
        # a free-running 16 ms timeout, so motion stays smooth under load.
        now = frame_clock.get_frame_time() / 1_000_000
        if not self._last_frame:
            self._last_frame = now
        delta = min(0.05, max(1 / 240, now - self._last_frame))
        self._last_frame = now

        if self._dragging:
            self._tick_id = 0
            return False

        if any(self._inertia):
            self._offset[0] += self._inertia[0] * delta
            self._offset[1] += self._inertia[1] * delta
            before_x, before_y = self._offset
            self._clamp_offset()
            if self._offset[0] != before_x:
                self._inertia[0] = 0.0
            if self._offset[1] != before_y:
                self._inertia[1] = 0.0
            damping = math.exp(-4.5 * delta)
            self._inertia = [self._inertia[0] * damping, self._inertia[1] * damping]
            if math.hypot(*self._inertia) < 12:
                self._inertia = [0.0, 0.0]
                self._velocity = self._edge_velocity()
            self._update_hover()
            self.queue_draw()
            return True

        if self._velocity[0] or self._velocity[1]:
            self._offset[0] += self._velocity[0] * delta
            self._offset[1] += self._velocity[1] * delta
            self._clamp_offset()
            self._update_hover()
            self.queue_draw()
            return True

        self._tick_id = 0
        return False

    def _update_hover(self) -> None:
        if not self._cells:
            return
        x, y = self._pointer
        world_x = x + self._offset[0]
        world_y = y + self._offset[1]
        col = int(world_x // TILE)
        row = int(world_y // TILE)
        cell = (row % ROWS) * COLS + (col % COLS)
        album = self._albums[self._cells[cell]]
        hover = (col, row, cell, album)
        if self._hover is None or (self._hover[0], self._hover[1], self._hover[2]) != (col, row, cell):
            self._hover = hover
            self.queue_draw()

    # --------------------------------------------------------------- drawing

    def _texture(self, album: Album) -> Gdk.Texture | None:
        texture = self._textures.get(album.id)
        if texture is not None:
            self._textures.move_to_end(album.id)
        return texture

    def _request(self, album: Album) -> None:
        """Decode this album's art in the background, once per generation."""
        if album.id in self._textures or album.id in self._requested:
            return
        self._requested.add(album.id)
        generation = self._generation

        def loaded(texture) -> None:
            if generation != self._generation:
                return
            if texture is None:
                return
            self._textures[album.id] = texture
            self._textures.move_to_end(album.id)
            while len(self._textures) > MAX_TEXTURES:
                old_id, _old = self._textures.popitem(last=False)
                self._requested.discard(old_id)
            self.queue_draw()

        self._covers.texture_async(album.art_path, TILE, loaded)

    def _request_visible(self) -> None:
        """Prefetch the viewport plus one tile of margin on every side."""
        if not self._cells:
            return
        width = self.get_width()
        height = self.get_height()
        if width < 2 or height < 2:
            return
        ox, oy = self._offset
        first_col = int(ox // TILE) - 1
        first_row = int(oy // TILE) - 1
        last_col = int((ox + width) // TILE) + 1
        last_row = int((oy + height) // TILE) + 1
        for row in range(first_row, last_row + 1):
            for col in range(first_col, last_col + 1):
                cell = (row % ROWS) * COLS + (col % COLS)
                self._request(self._albums[self._cells[cell]])

    def _draw_tile(self, snapshot, album: Album, x: float, y: float, size: float) -> None:
        rect = Graphene.Rect()
        rect.init(x, y, size, size)
        texture = self._texture(album)
        if texture is None:
            # A quiet block keeps the wall from looking like it has holes
            # while the background decode is still running.
            snapshot.append_color(self._placeholder_color, rect)
            return
        snapshot.append_texture(texture, rect)

    def _draw_hover(self, snapshot) -> None:
        if self._hover is None:
            return
        col, row, _cell, album = self._hover
        texture = self._texture(album)
        if texture is None:
            self._request(album)
            return

        size = TILE * HOVER_SCALE
        x = col * TILE - self._offset[0] - (size - TILE) / 2
        y = row * TILE - self._offset[1] - (size - TILE) / 2

        shadow = Gsk.Shadow()
        shadow.color = self._shadow_color
        shadow.dx = 0
        shadow.dy = 10
        shadow.radius = 22
        snapshot.push_shadow([shadow])
        rect = Graphene.Rect()
        rect.init(x, y, size, size)
        snapshot.append_texture(texture, rect)
        snapshot.pop()

        # Caption under the tile: title, then year and artist.
        meta = str(album.year) if album.year else ""
        artist = "Various Artists" if album.is_compilation else (album.artist or "Unknown Artist")
        meta = f"{meta} • {artist}" if meta else artist
        markup = (
            f"<b>{GLib.markup_escape_text(album.title or 'Untitled')}</b>"
            f"\n<span size='smaller'>{GLib.markup_escape_text(meta)}</span>"
        )
        layout = self.create_pango_layout()
        layout.set_markup(markup)
        max_width = int(max(TILE * 1.8, 220))
        layout.set_width(max_width * Pango.SCALE)
        layout.set_wrap(Pango.WrapMode.WORD_CHAR)
        layout.set_ellipsize(Pango.EllipsizeMode.END)
        text_width, text_height = layout.get_pixel_size()

        pad = 10
        box_width = text_width + pad * 2
        box_height = text_height + pad * 2
        box_x = min(max(x + (size - box_width) / 2, 6.0), self.get_width() - box_width - 6)
        box_y = y + size + 10
        if box_y + box_height > self.get_height() - 6:
            box_y = y - box_height - 10

        background = Graphene.Rect()
        background.init(box_x, box_y, box_width, box_height)
        snapshot.append_color(self._label_background, background)
        point = Graphene.Point()
        point.init(box_x + pad, box_y + pad)
        snapshot.save()
        snapshot.translate(point)
        snapshot.append_layout(layout, self._label_color)
        snapshot.restore()

    def do_snapshot(self, snapshot) -> None:
        if not self._cells:
            return
        if not self._ready:
            self._initial_offset()
            if not self._ready:
                return
        width = self.get_width()
        height = self.get_height()
        if width < 2 or height < 2:
            return

        self._request_visible()
        ox, oy = self._offset
        first_col = int(ox // TILE)
        first_row = int(oy // TILE)
        last_col = int((ox + width) // TILE)
        last_row = int((oy + height) // TILE)
        hover_key = (self._hover[0], self._hover[1]) if self._hover else None

        for row in range(first_row, last_row + 1):
            for col in range(first_col, last_col + 1):
                if hover_key == (col, row):
                    continue
                cell = (row % ROWS) * COLS + (col % COLS)
                album = self._albums[self._cells[cell]]
                self._draw_tile(snapshot, album, col * TILE - ox, row * TILE - oy, TILE)

        self._draw_hover(snapshot)

    # ------------------------------------------------------------- lifecycle

    def _on_map(self, *_args) -> None:
        if not self._placed:
            self._placed = True
            if self.get_width() >= 2 and self.get_height() >= 2:
                self._initial_offset()
            else:
                GLib.idle_add(self._initial_offset)
        if not self._check_source:
            self._check_source = GLib.timeout_add(250, self._check_size)

    def _on_unmap(self, *_args) -> None:
        if self._tick_id:
            self.remove_tick_callback(self._tick_id)
            self._tick_id = 0
        if self._check_source:
            GLib.source_remove(self._check_source)
            self._check_source = 0
        self._velocity = [0.0, 0.0]
        self._inertia = [0.0, 0.0]

    def _initial_offset(self) -> bool:
        width, height = self.get_width(), self.get_height()
        if width < 2 or height < 2:
            GLib.timeout_add(50, self._initial_offset)
            return False
        self._offset[0] = max(0.0, (COLS * TILE - width) / 2)
        self._offset[1] = max(0.0, (ROWS * TILE - height) / 2)
        self._ready = True
        self.queue_draw()
        return False

    def _check_size(self) -> bool:
        size = (self.get_width(), self.get_height())
        if size != self._size:
            self._size = size
            self._clamp_offset()
            self.queue_draw()
        return True


class BigGridView(Gtk.Box):
    __gtype_name__ = "MusikaBigGridView"

    def __init__(self, window, library, player) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.set_margin_top(18)
        header.set_margin_start(24)
        header.set_margin_end(24)
        header.set_margin_bottom(0)

        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        titles.set_hexpand(True)
        titles.append(title_label("Big Grid", "title-1"))
        self.count = dim_label("", "body")
        titles.append(self.count)
        header.append(titles)

        shuffle_button = icon_text_button("Shuffle", "media-playlist-shuffle-symbolic")
        shuffle_button.add_css_class("pill")
        shuffle_button.set_valign(Gtk.Align.CENTER)
        shuffle_button.connect("clicked", lambda _b: self.wall.shuffle())
        header.append(shuffle_button)
        self.append(header)

        self.wall = AlbumWall(window, library)
        self.append(self.wall)
        self.reload()

    def reload(self) -> None:
        # Albums without a usable cover would leave holes in the wall.
        albums = [
            album
            for album in self.library.db.albums()
            if album.art_path and os.path.exists(album.art_path)
        ]
        self.count.set_text(
            f"{plural(len(albums), 'album')} • move to an edge to pan"
        )
        self.wall.set_albums(albums)
