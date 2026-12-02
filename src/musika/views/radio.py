"""Live radio stations, grouped by network."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import GLib, Gtk, Pango

from .. import radio
from ..ui_scale import Metrics
from ..widgets.cover import Cover
from .common import available_icon, dim_label, scrolled_content, title_label


class RadioTile(Gtk.Box):
    __gtype_name__ = "MusikaRadioTile"

    def __init__(
        self,
        station: radio.RadioStation,
        covers,
        on_activate,
        size: int = 168,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.station = station
        self.add_css_class("radio-tile")
        self.set_size_request(size, -1)
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.START)
        self.set_tooltip_text(f"{station.name}\n{station.network}")

        self.cover = Cover(
            covers,
            size,
            async_load=True,
            icon=available_icon("audio-radio-symbolic", "radio-symbolic"),
        )
        self.cover.add_css_class("radio-logo")
        self.append(self.cover)
        self.cover.set_art(station.logo)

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
        gesture.connect("released", lambda *_a: on_activate(station))
        self.add_controller(gesture)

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
                    station, self.library.covers, self._play, size=metrics.tile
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
