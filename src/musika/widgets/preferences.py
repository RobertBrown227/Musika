"""Preferences: library folders, playback, visualiser, streaming, appearance."""

from __future__ import annotations

import os

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from .. import theme
from .. import stream
from ..ui_scale import Metrics

REPLAYGAIN_MODES = (
    ("off", "Off"),
    ("track", "Per track"),
    ("album", "Per album"),
)
THEMES = (("system", "System"), ("light", "Light"), ("dark", "Dark"))


def _short_path(path: str) -> str:
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home) else path


def _human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


class PreferencesDialog(Adw.PreferencesDialog):
    __gtype_name__ = "MusikaPreferencesDialog"

    def __init__(self, window, library, player):
        super().__init__(title="Preferences")
        self.win = window
        self.library = library
        self.player = player
        self.config = library.config
        self._syncing_grid = False

        self.add(self._library_page())
        self.add(self._playback_page())
        self.add(self._visualiser_page())
        self.add(self._streaming_page())
        self.add(self._appearance_page())

    # ------------------------------------------------------------------ pages

    def _library_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title="Library", icon_name="folder-music-symbolic")
        self._folders_group = Adw.PreferencesGroup(
            title="Music folders",
            description="Musika never deletes audio files when a folder is removed.",
        )
        page.add(self._folders_group)

        actions = Adw.PreferencesGroup()
        add_row = Adw.ActionRow(title="Add music folder…")
        add_row.set_activatable(True)
        add_row.add_prefix(Gtk.Image(icon_name="folder-new-symbolic"))
        add_row.connect("activated", lambda _row: self.win.add_music_folder())
        actions.add(add_row)

        rescan_row = Adw.ActionRow(title="Rescan library")
        rescan_row.set_activatable(True)
        rescan_row.add_prefix(Gtk.Image(icon_name="view-refresh-symbolic"))
        rescan_row.connect("activated", lambda _row: self.win.rescan())
        actions.add(rescan_row)

        health_row = Adw.ActionRow(
            title="Library health",
            subtitle="Missing files and possible duplicates",
        )
        health_row.set_activatable(True)
        health_row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
        health_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        health_row.connect("activated", self._open_health)
        actions.add(health_row)
        page.add(actions)

        self._folders_page = page
        self._reload_folders()
        return page

    def _playback_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title="Playback", icon_name="media-playback-start-symbolic")
        group = Adw.PreferencesGroup(title="Loudness and continuity")

        self._replaygain = Adw.ComboRow(
            title="ReplayGain",
            subtitle="Match volume between tracks or whole albums",
            model=Gtk.StringList.new([label for _key, label in REPLAYGAIN_MODES]),
        )
        mode = self.player.replaygain_mode
        self._replaygain.set_selected(next(
            (index for index, (key, _label) in enumerate(REPLAYGAIN_MODES) if key == mode),
            0,
        ))
        self._replaygain.connect("notify::selected", self._on_replaygain_changed)
        group.add(self._replaygain)

        self._gapless = Adw.SwitchRow(
            title="Gapless playback",
            subtitle="Start the next local track without a silent gap",
        )
        self._gapless.set_active(self.player.gapless)
        self._gapless.connect("notify::active", self._on_gapless_toggled)
        group.add(self._gapless)

        eq_row = Adw.ActionRow(title="Equalizer", subtitle="Open the 10-band equalizer")
        eq_row.set_activatable(True)
        eq_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        eq_row.connect("activated", lambda _row: self.win.open_equalizer())
        group.add(eq_row)

        history_row = Adw.ActionRow(
            title="Listening history",
            subtitle="Clear play counts and recently played tracks",
        )
        history_button = Gtk.Button(label="Clear")
        history_button.add_css_class("destructive-action")
        history_button.set_valign(Gtk.Align.CENTER)
        history_button.connect("clicked", self._on_clear_history)
        history_row.add_suffix(history_button)
        group.add(history_row)
        page.add(group)
        return page

    def _visualiser_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title="Visualiser", icon_name="view-media-visualization-symbolic")
        group = Adw.PreferencesGroup(title="Presets")

        self._auto_advance = Adw.SpinRow.new_with_range(0, 120, 1)
        self._auto_advance.set_title("Auto-advance")
        self._auto_advance.set_subtitle("Minutes between presets — 0 turns it off")
        self._auto_advance.set_value(float(self.config.get("visualizer_auto_advance") or 0))
        self._auto_advance.connect("notify::value", self._on_auto_advance_changed)
        group.add(self._auto_advance)

        clear_row = Adw.ActionRow(
            title="Clear favourite visualisers",
            subtitle="Does not change the preset you are watching",
        )
        clear_button = Gtk.Button(label="Clear")
        clear_button.add_css_class("destructive-action")
        clear_button.set_valign(Gtk.Align.CENTER)
        clear_button.connect("clicked", self._on_clear_favourites)
        clear_row.add_suffix(clear_button)
        group.add(clear_row)
        page.add(group)
        return page

    def _streaming_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title="Streaming", icon_name="network-transmit-symbolic")
        group = Adw.PreferencesGroup(title="YouTube cache")

        self._cache_size = Adw.SpinRow.new_with_range(128, 10240, 128)
        self._cache_size.set_title("Cache limit")
        self._cache_size.set_subtitle("Megabytes of downloaded audio to keep")
        self._cache_size.set_value(float(self.config.get("stream_cache_mb") or 2048))
        self._cache_size.connect("notify::value", self._on_cache_limit_changed)
        group.add(self._cache_size)

        self._cache_row = Adw.ActionRow(title="Clear cache")
        self._cache_row.set_subtitle(f"{_human_size(stream.cache_size_bytes())} in use")
        self._cache_button = Gtk.Button(label="Clear")
        self._cache_button.add_css_class("destructive-action")
        self._cache_button.set_valign(Gtk.Align.CENTER)
        self._cache_button.connect("clicked", self._on_clear_cache)
        self._cache_row.add_suffix(self._cache_button)
        group.add(self._cache_row)
        page.add(group)
        return page

    def _appearance_page(self) -> Adw.PreferencesPage:
        page = Adw.PreferencesPage(title="Appearance", icon_name="applications-graphics-symbolic")
        group = Adw.PreferencesGroup(title="Window")

        self._theme = Adw.ComboRow(
            title="Theme",
            model=Gtk.StringList.new([label for _key, label in THEMES]),
        )
        current = theme.current()
        self._theme.set_selected(next(
            (index for index, (key, _label) in enumerate(THEMES) if key == current),
            0,
        ))
        self._theme.connect("notify::selected", self._on_theme_changed)
        group.add(self._theme)

        self._tray = Adw.SwitchRow(
            title="Close to tray",
            subtitle="Keep playing when the window is closed",
        )
        self._tray.set_active(bool(self.config.get("close_to_tray", True)))
        self._tray.connect("notify::active", self._on_close_to_tray)
        group.add(self._tray)
        page.add(group)

        content = Adw.PreferencesGroup(title="Content")
        self._grid_size = Adw.SpinRow.new_with_range(80, 140, 10)
        self._grid_size.set_title("Grid size")
        self._grid_size.set_subtitle(
            "Scales covers, tiles and rows. The Big Grid stays fixed."
        )
        self._grid_size.set_digits(0)
        self._grid_size.set_value(float(Metrics.from_config(self.config).percent))
        self._grid_size.connect("notify::value", self._on_grid_size_changed)
        content.add(self._grid_size)
        page.add(content)
        return page

    # ---------------------------------------------------------------- folders

    def _reload_folders(self) -> None:
        group = self._folders_group
        for row in getattr(self, "_folder_rows", []):
            group.remove(row)
        self._folder_rows = []
        folders = self.config.music_dirs
        if not folders:
            empty = Adw.ActionRow(title="No music folders yet")
            empty.add_prefix(Gtk.Image(icon_name="folder-symbolic"))
            group.add(empty)
            self._folder_rows.append(empty)
            return
        counts: dict[str, int] = {folder: 0 for folder in folders}
        for track in self.library.db.tracks():
            for folder in folders:
                if track.path == folder or track.path.startswith(folder.rstrip("/") + "/"):
                    counts[folder] += 1
                    break
        for folder in folders:
            row = Adw.ActionRow(
                title=_short_path(folder),
                subtitle=f"{counts.get(folder, 0):,} songs",
            )
            row.set_tooltip_text(folder)
            row.add_prefix(Gtk.Image(icon_name="folder-music-symbolic"))
            button = Gtk.Button(icon_name="user-trash-symbolic")
            button.add_css_class("flat")
            button.set_tooltip_text("Remove folder from Musika")
            button.set_valign(Gtk.Align.CENTER)
            button.connect("clicked", lambda _b, path=folder: self._confirm_remove(path))
            row.add_suffix(button)
            group.add(row)
            self._folder_rows.append(row)

    def _confirm_remove(self, path: str) -> None:
        dialog = Adw.AlertDialog(
            heading="Remove this folder?",
            body=f"{_short_path(path)} will be removed from Musika. "
            "The audio files stay where they are.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.connect("response", self._on_remove_response, path)
        dialog.present(self)

    def _on_remove_response(self, _dialog, response: str, path: str) -> None:
        if response != "remove":
            return
        self.library.remove_folder(path)
        self._reload_folders()
        self.win.toast(f"Removed {_short_path(path)}")

    def _open_health(self, _row) -> None:
        self.close()
        self.win.show_view("health")

    # --------------------------------------------------------------- playback

    def _on_replaygain_changed(self, row, _param) -> None:
        mode = REPLAYGAIN_MODES[row.get_selected()][0]
        self.player.set_replaygain_mode(mode)
        self.config.set("replaygain_mode", mode)

    def _on_gapless_toggled(self, row, _param) -> None:
        self.player.set_gapless(row.get_active())
        self.config.set("gapless_enabled", row.get_active())

    def _on_clear_history(self, _button) -> None:
        self.library.db.clear_history()
        view = getattr(self.win, "history_view", None)
        if view is not None:
            view.reload()
        self.win.toast("Listening history cleared")

    # ------------------------------------------------------------- visualiser

    def _on_auto_advance_changed(self, row, _param) -> None:
        minutes = int(row.get_value())
        self.config.set("visualizer_auto_advance", minutes)
        if hasattr(self.win, "apply_auto_advance"):
            self.win.apply_auto_advance()

    def _on_clear_favourites(self, _button) -> None:
        self.config.set("milkdrop_favourites", [])
        view = getattr(self.win, "visualizer_view", None)
        if view is not None and hasattr(view, "reload_favourites"):
            view.reload_favourites()
        self.win.toast("Favourite visualisers cleared")

    # -------------------------------------------------------------- streaming

    def _on_cache_limit_changed(self, row, _param) -> None:
        self.config.set("stream_cache_mb", int(row.get_value()))

    def _on_clear_cache(self, _button) -> None:
        freed = stream.clear_cache()
        self._cache_row.set_subtitle(f"{_human_size(stream.cache_size_bytes())} in use")
        self.win.toast(f"Cleared {_human_size(freed)} of cached audio")

    # ------------------------------------------------------------- appearance

    def _on_theme_changed(self, row, _param) -> None:
        key = THEMES[row.get_selected()][0]
        theme.apply(key)
        self.config.set("color_scheme", key)
        action = getattr(self.win, "_color_action", None)
        if action is not None:
            action.set_state(GLib.Variant.new_string(key))

    def _on_close_to_tray(self, row, _param) -> None:
        value = row.get_active()
        self.config.set("close_to_tray", value)
        action = getattr(self.win, "_close_to_tray_action", None)
        if action is not None:
            action.set_state(GLib.Variant.new_boolean(value))

    def _on_grid_size_changed(self, row, _param) -> None:
        if self._syncing_grid:
            return
        self.config.set("grid_scale", row.get_value() / 100.0)
        self.win.apply_grid_scale()

    def sync_grid_scale(self, scale: float) -> None:
        row = getattr(self, "_grid_size", None)
        if row is None:
            return
        self._syncing_grid = True
        row.set_value(round(scale * 100))
        self._syncing_grid = False
