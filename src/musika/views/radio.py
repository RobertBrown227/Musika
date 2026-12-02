"""Live radio stations, grouped by network."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from .. import radio
from ..ui_scale import Metrics
from ..widgets.cover import Cover
from ..widgets.rating import FavoriteButton
from .common import available_icon, dim_label, scrolled_content, title_label


class RadioTile(Gtk.Box):
    __gtype_name__ = "MusikaRadioTile"

    def __init__(
        self,
        station: radio.RadioStation,
        covers,
        on_activate,
        size: int = 168,
        *,
        favorite: bool = False,
        on_favorite=None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.station = station
        self.on_activate = on_activate
        self.on_favorite = on_favorite
        self.add_css_class("radio-tile")
        self.set_size_request(size, -1)
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.set_tooltip_text(f"{station.name}\n{station.network}")
        self.set_focusable(True)

        self.cover = Cover(
            covers,
            size,
            async_load=True,
            icon=available_icon("audio-radio-symbolic", "radio-symbolic"),
        )
        self.cover.add_css_class("radio-logo")

        self.favorite_button = FavoriteButton(16)
        self.favorite_button.add_css_class("radio-favorite")
        self.favorite_button.set_halign(Gtk.Align.END)
        self.favorite_button.set_valign(Gtk.Align.START)
        self.favorite_button.set_margin_top(6)
        self.favorite_button.set_margin_end(6)
        self.favorite_button.set_favorite(bool(favorite))
        self.favorite_button.set_visible(bool(favorite))
        self.favorite_button.connect("clicked", self._on_favorite_clicked)
        self._favorite = bool(favorite)

        overlay = Gtk.Overlay()
        overlay.set_child(self.cover)
        overlay.add_overlay(self.favorite_button)
        self.append(overlay)
        self.cover.set_art(station.logo)

        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_a: self.favorite_button.set_visible(True))
        motion.connect("leave", lambda *_a: self._hide_favorite_if_idle())
        self.add_controller(motion)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda *_a: self.favorite_button.set_visible(True))
        focus.connect("leave", lambda *_a: self._hide_favorite_if_idle())
        self.add_controller(focus)

        name = Gtk.Label(label=station.name)
        name.add_css_class("body")
        name.set_xalign(0.0)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_max_width_chars(18)
        self.append(name)

        network = Gtk.Label(label=station.network)
        network.add_css_class("caption")
        network.add_css_class("dim-label")
        network.set_xalign(0.0)
        network.set_ellipsize(Pango.EllipsizeMode.END)
        network.set_max_width_chars(18)
        self.append(network)

        gesture = Gtk.GestureClick()
        gesture.connect("released", self._on_clicked)
        self.add_controller(gesture)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)

    def _on_clicked(self, _gesture, _n_press, x, y) -> None:
        widget = self.pick(x, y, Gtk.PickFlags.DEFAULT)
        while widget is not None and widget is not self:
            if isinstance(widget, (Gtk.Button, Gtk.MenuButton)):
                return
            widget = widget.get_parent()
        self.on_activate(self.station)

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            self.on_activate(self.station)
            return True
        return False

    def _on_favorite_clicked(self, button) -> None:
        self._favorite = bool(button.get_active())
        self.favorite_button.set_visible(True)
        if self.on_favorite is not None:
            self.on_favorite(self.station, self._favorite)

    def _hide_favorite_if_idle(self) -> None:
        if self._favorite:
            self.favorite_button.set_visible(True)
            return
        if self.favorite_button.has_focus():
            return
        self.favorite_button.set_visible(False)

    def set_favorite(self, favorite: bool) -> None:
        self._favorite = bool(favorite)
        self.favorite_button.set_favorite(self._favorite)

    def set_playing(self, playing: bool) -> None:
        if playing:
            self.add_css_class("playing")
        else:
            self.remove_css_class("playing")


class RadioView(Gtk.Box):
    __gtype_name__ = "MusikaRadioView"

    def __init__(self, window, library, player) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player
        self._source = 0
        self._tiles: dict[str, RadioTile] = {}

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        titles.append(title_label("Radio", "title-1"))
        self.count_label = dim_label("", "body")
        titles.append(self.count_label)
        header.append(titles)

        self.search = Gtk.SearchEntry()
        self.search.set_placeholder_text("Filter stations")
        self.search.set_size_request(260, -1)
        self.search.set_valign(Gtk.Align.CENTER)
        self.search.connect("search-changed", self._on_search_changed)
        header.append(self.search)
        content.append(header)

        self.sections = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        content.append(self.sections)
        self.append(scrolled_content(content, maximum_size=1180))
        self.player.connect("track-changed", self._on_track_changed)
        self.reload()

    # ------------------------------------------------------------------ build

    def _on_search_changed(self, _entry) -> None:
        if self._source:
            GLib.source_remove(self._source)
        self._source = GLib.timeout_add(120, self._refresh)

    def _refresh(self) -> bool:
        self._source = 0
        self.reload()
        return False

    def reload(self) -> None:
        while (child := self.sections.get_first_child()) is not None:
            self.sections.remove(child)
        self._tiles.clear()

        metrics = Metrics.from_config(self.library.config)

        query = self.search.get_text().strip()
        groups = radio.grouped()
        favorites = self.library.db.radio_favorite_ids()
        shown = 0
        matches = {station.id for station in radio.filter_stations(query)} if query else None
        for network, stations in groups:
            if matches is not None:
                stations = [station for station in stations if station.id in matches]
            if not stations:
                continue
            self.sections.append(self._heading(network, len(stations)))
            flow = self._flow(metrics)
            for station in stations:
                tile = RadioTile(
                    station,
                    self.library.covers,
                    self._play,
                    size=metrics.tile,
                    favorite=station.id in favorites,
                    on_favorite=self._toggle_favorite,
                )
                self._tiles[station.id] = tile
                flow.append(tile)
            self.sections.append(flow)
            shown += len(stations)

        if not shown:
            empty = dim_label(f"No stations match “{query}”", "body")
            empty.set_margin_top(8)
            self.sections.append(empty)

        total = len(radio.stations())
        self.count_label.set_text(
            f"{total} live stations"
            if not query
            else f"{shown} of {total} stations"
        )
        self._sync_playing()

    @staticmethod
    def _heading(network: str, count: int) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_top(4)
        label = title_label(network, "title-4")
        box.append(label)
        badge = Gtk.Label(label=str(count))
        badge.add_css_class("caption")
        badge.add_css_class("dim-label")
        box.append(badge)
        return box

    @staticmethod
    def _flow(metrics: Metrics) -> Gtk.FlowBox:
        flow = Gtk.FlowBox()
        flow.set_selection_mode(Gtk.SelectionMode.NONE)
        flow.set_homogeneous(False)
        flow.set_column_spacing(metrics.gap_x)
        flow.set_row_spacing(metrics.gap_y)
        flow.set_min_children_per_line(2)
        flow.set_max_children_per_line(14)
        flow.set_valign(Gtk.Align.START)
        return flow

    # ----------------------------------------------------------------- action

    def _play(self, station: radio.RadioStation) -> None:
        self.win.play_radio(station)

    def _toggle_favorite(self, station: radio.RadioStation, favorite: bool) -> None:
        self.library.db.set_radio_favorite(station.id, favorite)
        self.win.invalidate_favourites()
        if hasattr(self.win, "invalidate_home"):
            self.win.invalidate_home()
        self.win.toast(
            f"Added {station.name} to favourites"
            if favorite
            else f"Removed {station.name} from favourites"
        )

    def _on_track_changed(self, _player) -> None:
        self._sync_playing()

    def _sync_playing(self) -> None:
        current = self.player.current
        active = ""
        if current is not None and current.is_radio:
            for station in radio.stations():
                if radio.station_track_id(station.id) == current.id:
                    active = station.id
                    break
        for station_id, tile in self._tiles.items():
            tile.set_playing(station_id == active)
