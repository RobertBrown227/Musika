"""10-band graphic equalizer dialog with presets and custom curves."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, GLib, Gtk

from ..player import EQ_BANDS, EQ_MAX_DB, EQ_MIN_DB
from ..views.common import prompt_text

FREQUENCIES = ("31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k")
CUSTOM = "Custom"

PRESETS: dict[str, list[float]] = {
    "Flat": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "Rock": [5, 4, 2, 0, -1, -1, 0, 2, 3, 4],
    "Pop": [2, 1, 0, 2, 4, 4, 2, 0, 1, 2],
    "Jazz": [4, 3, 2, 2, -1, -1, 0, 1, 2, 3],
    "Classical": [4, 3, 2, 1, -1, -1, 0, 2, 3, 4],
    "Electronic": [5, 4, 1, 0, -2, -1, 1, 2, 4, 5],
    "Hip-Hop": [6, 5, 2, 1, -1, -2, 0, 1, 2, 3],
    "Acoustic": [3, 2, 1, 1, 2, 2, 3, 3, 2, 1],
    "Vocal": [-2, -1, 0, 2, 4, 4, 2, 1, 0, -1],
    "Bass Boost": [8, 7, 5, 2, 0, 0, 0, 0, 0, 0],
    "Treble Boost": [0, 0, 0, 0, 0, 1, 3, 5, 7, 8],
    "Loudness": [6, 4, 1, -1, -2, -1, 1, 3, 5, 6],
    "Late Night": [-6, -3, 0, 2, 3, 3, 1, -1, -3, -5],
}


def format_db(value: float) -> str:
    rounded = round(float(value))
    return "0 dB" if rounded == 0 else f"{rounded:+d} dB"


def _clean_bands(values) -> list[float]:
    bands: list[float] = []
    if isinstance(values, (list, tuple)):
        for value in list(values)[:EQ_BANDS]:
            try:
                bands.append(max(EQ_MIN_DB, min(EQ_MAX_DB, float(value))))
            except (TypeError, ValueError):
                bands.append(0.0)
    bands.extend([0.0] * (EQ_BANDS - len(bands)))
    return bands


class EqualizerDialog(Adw.Dialog):
    __gtype_name__ = "MusikaEqualizerDialog"

    def __init__(self, window, library, player) -> None:
        super().__init__(title="Equalizer")
        self.win = window
        self.library = library
        self.player = player
        self._applying = False
        self._syncing = False
        self._save_source = 0
        self._eq_handler = 0

        self.set_content_width(720)
        self.set_content_height(560)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_title_widget(
            Adw.WindowTitle(title="Equalizer", subtitle="10-band graphic EQ")
        )

        self.enable_switch = Gtk.Switch()
        self.enable_switch.set_valign(Gtk.Align.CENTER)
        self.enable_switch.set_active(bool(player.equalizer_enabled))
        self.enable_switch.set_sensitive(player.equalizer_available)
        self.enable_switch.connect("notify::active", self._on_enable_toggled)
        header.pack_end(self.enable_switch)
        header.pack_end(self._caption("Off / On"))
        toolbar.add_top_bar(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        content.set_margin_top(16)
        content.set_margin_bottom(18)
        content.set_margin_start(22)
        content.set_margin_end(22)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        top.append(self._caption("Preset"))
        self._names: list[str] = []
        self._model = Gtk.StringList.new(["Flat"])
        self.preset_dropdown = Gtk.DropDown(model=self._model)
        self.preset_dropdown.set_hexpand(True)
        self.preset_dropdown.connect("notify::selected", self._on_preset_selected)
        top.append(self.preset_dropdown)

        save_button = Gtk.Button(label="Save preset")
        save_button.add_css_class("pill")
        save_button.connect("clicked", lambda _b: self._save_preset())
        top.append(save_button)

        reset_button = Gtk.Button(label="Reset")
        reset_button.add_css_class("pill")
        reset_button.connect("clicked", lambda _b: self._reset())
        top.append(reset_button)
        content.append(top)

        self.sliders: list[Gtk.Scale] = []
        self.value_labels: list[Gtk.Label] = []
        bands_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        bands_box.set_homogeneous(True)
        bands_box.set_margin_top(6)
        current = player.equalizer_bands
        for index in range(EQ_BANDS):
            column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            column.set_halign(Gtk.Align.CENTER)

            value = Gtk.Label(label=format_db(current[index]))
            value.add_css_class("caption")
            value.add_css_class("dim-label")
            value.set_size_request(58, -1)
            column.append(value)

            scale = Gtk.Scale.new_with_range(
                Gtk.Orientation.VERTICAL, EQ_MIN_DB, EQ_MAX_DB, 1.0
            )
            scale.set_draw_value(False)
            scale.set_inverted(False)
            scale.set_hexpand(True)
            scale.set_size_request(44, 230)
            scale.set_tooltip_text(f"{FREQUENCIES[index]} Hz")
            scale.set_value(current[index])
            scale.connect("value-changed", self._on_band_changed, index)
            column.append(scale)

            freq = Gtk.Label(label=FREQUENCIES[index])
            freq.add_css_class("caption")
            freq.add_css_class("dim-label")
            column.append(freq)

            self.sliders.append(scale)
            self.value_labels.append(value)
            bands_box.append(column)
        content.append(bands_box)

        note = Gtk.Label(
            label="Drag a band to make a custom curve. It is saved automatically; "
            "use Save preset to name it.",
            xalign=0.0,
            wrap=True,
        )
        note.add_css_class("caption")
        note.add_css_class("dim-label")
        content.append(note)

        if not player.equalizer_available:
            missing = Gtk.Label(
                label="The GStreamer equalizer-10bands plugin is not installed, "
                "so the equalizer is unavailable.",
                xalign=0.0,
                wrap=True,
            )
            missing.add_css_class("caption")
            missing.add_css_class("error")
            content.append(missing)

        toolbar.set_content(content)
        self.set_child(toolbar)

        self._rebuild_presets()
        self._select_current_preset()
        self._eq_handler = player.connect("equalizer-changed", self._on_player_changed)
        self.connect("closed", self._on_closed)

    # ------------------------------------------------------------------ setup

    @staticmethod
    def _caption(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text)
        label.add_css_class("caption")
        label.add_css_class("dim-label")
        return label

    def _preset_map(self) -> dict[str, list[float]]:
        presets = {name: _clean_bands(bands) for name, bands in PRESETS.items()}
        stored = self.library.config.get("equalizer_user_presets") or {}
        if isinstance(stored, dict):
            for name, bands in stored.items():
                if isinstance(name, str) and name.strip():
                    presets[name] = _clean_bands(bands)
        return presets

    def _rebuild_presets(self) -> None:
        custom = self.library.config.get("equalizer_preset") == CUSTOM
        self._names = list(self._preset_map().keys()) + [CUSTOM]
        display = self._names
        self._syncing = True
        self._model.splice(0, self._model.get_n_items(), display)
        self.preset_dropdown.set_selected(
            self._names.index(CUSTOM) if custom else 0
        )
        self._syncing = False

    def _select_current_preset(self) -> None:
        current = self.library.config.get("equalizer_preset") or "Flat"
        bands = [round(value, 1) for value in self.player.equalizer_bands]
        preset_map = self._preset_map()
        matches = (
            current in preset_map
            and [round(value, 1) for value in preset_map[current]] == bands
        )
        name = current if matches else CUSTOM
        if name not in self._names:
            name = CUSTOM
        self._set_selected(name)

    def _set_selected(self, name: str) -> None:
        self._syncing = True
        try:
            self.preset_dropdown.set_selected(self._names.index(name))
        except ValueError:
            pass
        self._syncing = False

    # ---------------------------------------------------------------- changes

    def _on_enable_toggled(self, switch: Gtk.Switch, _param) -> None:
        if self._syncing:
            return
        enabled = switch.get_active() and self.player.equalizer_available
        self.player.set_equalizer_enabled(enabled)
        self.library.config.set("equalizer_enabled", enabled)

    def _on_player_changed(self, _player) -> None:
        self._syncing = True
        self.enable_switch.set_active(bool(self.player.equalizer_enabled))
        self._syncing = False

    def _on_preset_selected(self, dropdown: Gtk.DropDown, _param) -> None:
        if self._syncing:
            return
        index = dropdown.get_selected()
        if not 0 <= index < len(self._names):
            return
        name = self._names[index]
        if name == CUSTOM:
            return
        preset_map = self._preset_map()
        bands = preset_map.get(name)
        if bands is None:
            return
        self._apply_bands(bands)
        self.library.config.set("equalizer_preset", name, save=False)
        self._schedule_save()

    def _apply_bands(self, bands) -> None:
        cleaned = _clean_bands(bands)
        self._applying = True
        for index, scale in enumerate(self.sliders):
            scale.set_value(cleaned[index])
            self.value_labels[index].set_text(format_db(cleaned[index]))
        self._applying = False
        self.player.set_equalizer_bands(cleaned)

    def _on_band_changed(self, scale: Gtk.Scale, index: int) -> None:
        value = float(scale.get_value())
        self.value_labels[index].set_text(format_db(value))
        if self._applying:
            return
        self.player.set_equalizer_bands(
            [slider.get_value() for slider in self.sliders]
        )
        # Do not write config.json for every pixel of a drag; flush once the
        # slider settles.
        self.library.config.set("equalizer_preset", CUSTOM, save=False)
        self._set_selected(CUSTOM)
        self._schedule_save()

    def _current_bands(self) -> list[float]:
        return _clean_bands([slider.get_value() for slider in self.sliders])

    def _schedule_save(self) -> None:
        if self._save_source:
            GLib.source_remove(self._save_source)
        self._save_source = GLib.timeout_add(250, self._flush_save)

    def _flush_save(self) -> bool:
        self._save_source = 0
        self.library.config.set(
            "equalizer_bands",
            [round(value, 1) for value in self._current_bands()],
            save=False,
        )
        self.library.config.save()
        return False

    def _reset(self) -> None:
        self._apply_bands(PRESETS["Flat"])
        self._set_selected("Flat")
        self.library.config.set("equalizer_preset", "Flat")
        self._schedule_save()

    def _save_preset(self) -> None:
        def save(name: str) -> None:
            name = (name or "").strip()
            if not name:
                return
            if name in PRESETS:
                name = f"{name} (custom)"
            stored = dict(self.library.config.get("equalizer_user_presets") or {})
            stored[name] = [round(value, 1) for value in self._current_bands()]
            self.library.config.set("equalizer_user_presets", stored)
            self.library.config.set("equalizer_preset", name)
            self._rebuild_presets()
            if name in self._names:
                self._set_selected(name)
            self.win.toast(f"Saved EQ preset “{name}”")

        prompt_text(
            self.win,
            heading="Save EQ preset",
            body="Name this equalizer curve.",
            value="My preset",
            action="Save",
            on_accept=save,
        )

    # --------------------------------------------------------------- lifecycle

    def _on_closed(self, *_args) -> None:
        if self._eq_handler:
            self.player.disconnect(self._eq_handler)
            self._eq_handler = 0
        if self._save_source:
            GLib.source_remove(self._save_source)
            self._save_source = 0
        self._flush_save()
