"""Preferences: library folders, playback, visualiser, streaming, appearance."""

from __future__ import annotations

import os
from datetime import date

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk

from .. import backup
from .. import theme
from .. import stream
from ..ui_scale import Metrics

REPLAYGAIN_MODES = (
    ("off", "Off"),
    ("track", "Per track"),
    ("album", "Per album"),
)
THEMES = (("system", "System"), ("light", "Light"), ("dark", "Dark"))

SYNC_PORT_HINT = "0 picks a random port. A fixed port must be between 1024 and 65535."


def _short_path(path: str) -> str:
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home) else path


def _human_size(size: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def validate_sync_port(value) -> int:
    """Return a usable sync port or raise ``ValueError``.

    ``0`` means "let the OS choose a random port". Anything else must be in
    the unprivileged range so the desktop never needs root to bind it.
    """
    try:
        port = int(value)
    except (TypeError, ValueError):
        raise ValueError("Port must be a whole number") from None
    if port != 0 and not 1024 <= port <= 65535:
        raise ValueError("Port must be 0 or between 1024 and 65535")
    return port


def sync_status_text(server) -> str:
    """One-line server status for the Preferences row."""
    running = bool(server is not None and getattr(server, "running", False))
    if not running:
        return "Stopped"
    address = getattr(server, "address", None)
    if isinstance(address, (tuple, list)) and len(address) >= 2:
        host, port = address[0], address[1]
    else:
        host = getattr(server, "_host", "") or ""
        port = getattr(server, "port", 0) or 0
    if host:
        return f"Running on {host}:{port}"
    return f"Running on port {port}"


class PreferencesDialog(Adw.PreferencesDialog):
    __gtype_name__ = "MusikaPreferencesDialog"

    def __init__(self, window, library, player):
        super().__init__(title="Preferences")
        self.win = window
        self.library = library
        self.player = player
        self.config = library.config
        self._syncing_grid = False
        self._syncing_sync_port = False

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

        page.add(self._sync_group())
        page.add(self._backup_group())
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

        self._low_memory = Adw.SwitchRow(
            title="Low-memory rendering",
            subtitle="Uses Cairo instead of GL. Restart Musika to apply.",
        )
        self._low_memory.set_active(bool(self.config.get("low_memory", True)))
        self._low_memory.connect("notify::active", self._on_low_memory_changed)
        group.add(self._low_memory)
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

    # ---------------------------------------------------------------- sync

    def _sync_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title="Sync",
            description="Phones on the same Wi-Fi can sync while the server runs. "
            "Only use on a network you trust; never expose this port to the internet.",
        )

        status_row = Adw.ActionRow(
            title="Local sync server",
            subtitle="Starts only while Musika is open",
        )
        status_row.add_prefix(Gtk.Image(icon_name="network-transmit-receive-symbolic"))
        self._sync_status_label = Gtk.Label()
        self._sync_status_label.add_css_class("dim-label")
        status_row.add_suffix(self._sync_status_label)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        buttons.set_valign(Gtk.Align.CENTER)
        self._sync_start_button = Gtk.Button(label="Start server")
        self._sync_start_button.add_css_class("pill")
        self._sync_start_button.connect("clicked", self._on_sync_start)
        buttons.append(self._sync_start_button)
        self._sync_stop_button = Gtk.Button(label="Stop server")
        self._sync_stop_button.add_css_class("pill")
        self._sync_stop_button.connect("clicked", self._on_sync_stop)
        buttons.append(self._sync_stop_button)
        status_row.add_suffix(buttons)
        group.add(status_row)

        self._sync_port_row = Adw.SpinRow.new_with_range(0, 65535, 1)
        self._sync_port_row.set_title("Port")
        self._sync_port_row.set_subtitle(SYNC_PORT_HINT)
        self._sync_port_row.set_digits(0)
        self._syncing_sync_port = True
        self._sync_port_row.set_value(float(self.config.get("sync_port", 0) or 0))
        self._syncing_sync_port = False
        self._sync_port_row.connect("notify::value", self._on_sync_port_changed)
        group.add(self._sync_port_row)

        self._sync_start_on_launch = Adw.SwitchRow(
            title="Start sync server on launch",
            subtitle="Only starts automatically once a phone has been paired",
        )
        self._sync_start_on_launch.set_active(
            bool(self.config.get("sync_start_on_launch", False))
        )
        self._sync_start_on_launch.connect(
            "notify::active", self._on_sync_start_on_launch_changed
        )
        group.add(self._sync_start_on_launch)

        self._sync_allow_pairing = Adw.SwitchRow(
            title="Allow new pairing",
            subtitle="Turn this off after pairing. Existing phones keep working.",
        )
        self._sync_allow_pairing.set_active(
            bool(self.config.get("sync_allow_pairing", True))
        )
        self._sync_allow_pairing.connect(
            "notify::active", self._on_sync_allow_pairing_changed
        )
        group.add(self._sync_allow_pairing)

        self.refresh_sync_status()
        return group

    def _sync_server(self):
        server = getattr(self.win, "_sync_server", None)
        if server is not None:
            return server
        checker = getattr(self.win, "sync_server_running", None)
        try:
            running = bool(checker()) if callable(checker) else False
        except Exception:
            running = False
        if not running:
            return None
        getter = getattr(self.win, "get_sync_server", None)
        if callable(getter):
            try:
                return getter()
            except Exception:
                return None
        return None

    def refresh_sync_status(self) -> None:
        label = getattr(self, "_sync_status_label", None)
        if label is None:
            return
        server = self._sync_server()
        running = bool(server is not None and getattr(server, "running", False))
        if not running:
            checker = getattr(self.win, "sync_server_running", None)
            try:
                running = bool(checker()) if callable(checker) else False
            except Exception:
                running = False
        label.set_text(sync_status_text(server) if running else "Stopped")
        start = getattr(self, "_sync_start_button", None)
        stop = getattr(self, "_sync_stop_button", None)
        if start is not None:
            start.set_sensitive(not running)
        if stop is not None:
            stop.set_sensitive(running)

    def _set_sync_busy(self, busy: bool) -> None:
        for button in (
            getattr(self, "_sync_start_button", None),
            getattr(self, "_sync_stop_button", None),
        ):
            if button is not None:
                button.set_sensitive(not busy)

    def _on_sync_start(self, _button=None) -> None:
        self._set_sync_busy(True)
        label = getattr(self, "_sync_status_label", None)
        if label is not None:
            label.set_text("Starting…")
        starter = getattr(self.win, "start_sync_server_async", None)
        if callable(starter):
            starter(self._on_sync_started)
            return
        self._on_sync_started(None, "The sync server is not available in this window")

    def _on_sync_started(self, _server, error: str) -> bool:
        self._set_sync_busy(False)
        if error:
            self.win.toast(f"Could not start the sync server: {error}")
        self.refresh_sync_status()
        return False

    def _on_sync_stop(self, _button=None) -> None:
        self._set_sync_busy(True)
        label = getattr(self, "_sync_status_label", None)
        if label is not None:
            label.set_text("Stopping…")
        stopper = getattr(self.win, "stop_sync_server_async", None)
        if callable(stopper):
            stopper(self._on_sync_stopped)
            return
        self.win.stop_sync_server()
        self._on_sync_stopped()

    def _on_sync_stopped(self) -> bool:
        self._set_sync_busy(False)
        self.refresh_sync_status()
        return False

    def _on_sync_port_changed(self, row, _param) -> None:
        if self._syncing_sync_port:
            return
        try:
            port = validate_sync_port(int(row.get_value()))
        except ValueError as exc:
            row.add_css_class("error")
            row.set_subtitle(str(exc))
            return
        row.remove_css_class("error")
        row.set_subtitle(SYNC_PORT_HINT)
        self.config.set("sync_port", port)
        server = self._sync_server()
        if server is not None and getattr(server, "running", False):
            self.win.toast("Restart the sync server to use the new port")

    def _on_sync_start_on_launch_changed(self, row, _param) -> None:
        value = bool(row.get_active())
        self.config.set("sync_start_on_launch", value)
        if value and not self._has_sync_devices():
            self.win.toast("The server starts on launch after a phone is paired")

    def _on_sync_allow_pairing_changed(self, row, _param) -> None:
        allow = bool(row.get_active())
        self.config.set("sync_allow_pairing", allow)
        if not allow:
            # The server has no pairing switch of its own; dropping the live
            # one-time code makes an in-flight POST /v1/pair fail closed while
            # every already-paired device keeps its secret.
            try:
                from ..sync.pairing import clear_pair_code

                clear_pair_code()
            except Exception:
                pass

    def _has_sync_devices(self) -> bool:
        try:
            return bool(self.library.db.sync_devices())
        except Exception:
            return False

    # --------------------------------------------------------- backup/restore

    def _backup_group(self) -> Adw.PreferencesGroup:
        group = Adw.PreferencesGroup(
            title="Backup and restore",
            description="Ratings, favourites, playlists, history and safe settings. "
            "Audio files are never changed.",
        )

        backup_row = Adw.ActionRow(
            title="Back up library data…",
            subtitle="Save curation to a JSON file",
        )
        backup_row.set_activatable(True)
        backup_row.add_prefix(Gtk.Image(icon_name="document-save-symbolic"))
        backup_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        backup_row.connect("activated", self._back_up_library)
        group.add(backup_row)

        restore_row = Adw.ActionRow(
            title="Restore library data…",
            subtitle="Preview a backup, then merge it or replace curation",
        )
        restore_row.set_activatable(True)
        restore_row.add_prefix(Gtk.Image(icon_name="document-open-symbolic"))
        restore_row.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
        restore_row.connect("activated", self._restore_library)
        group.add(restore_row)

        self._undo_row = Adw.ActionRow(title="Undo last tag edit")
        self._undo_row.add_prefix(Gtk.Image(icon_name="edit-undo-symbolic"))
        self._undo_arrow = Gtk.Image(icon_name="go-next-symbolic")
        self._undo_row.add_suffix(self._undo_arrow)
        self._undo_row.connect("activated", self._confirm_undo_tags)
        self._update_undo_row()
        group.add(self._undo_row)
        return group

    def _update_undo_row(self) -> None:
        row = getattr(self, "_undo_row", None)
        if row is None:
            return
        available = bool(self.config.get("last_tag_undo"))
        row.set_sensitive(available)
        row.set_activatable(available)
        row.set_subtitle(
            "Restore the tags changed by the most recent edit"
            if available
            else "No tag edit to undo yet"
        )
        self._undo_arrow.set_visible(available)

    def _back_up_library(self, _row) -> None:
        dialog = Gtk.FileDialog(
            title="Back up library data",
            initial_name=f"musika-curation-{date.today().isoformat()}.json",
        )
        filters = Gio.ListStore.new(Gtk.FileFilter)
        backup_filter = Gtk.FileFilter()
        backup_filter.set_name("Musika curation backup (JSON)")
        backup_filter.add_suffix("json")
        backup_filter.add_mime_type("application/json")
        filters.append(backup_filter)
        dialog.set_filters(filters)
        dialog.set_default_filter(backup_filter)
        dialog.save(self, None, self._on_backup_chosen)

    def _on_backup_chosen(self, dialog: Gtk.FileDialog, result) -> None:
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return
        if file is None or file.get_path() is None:
            return
        path = file.get_path()
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            payload = self.win.export_curation(path)
        except Exception as exc:
            self.win.toast(f"Backup failed: {exc}")
            return
        if payload is None:
            return  # window.export_curation already reported the failure
        counts = payload.get("counts") if isinstance(payload, dict) else None
        if not isinstance(counts, dict):
            counts = {
                "tracks": len(self.library.db.tracks()),
                "playlists": len(self.library.db.playlists()),
            }
        tracks = int(counts.get("tracks") or 0)
        playlists = int(counts.get("playlists") or 0)
        self.win.toast(
            f"Backed up {tracks:,} track{'' if tracks == 1 else 's'} and "
            f"{playlists:,} playlist{'' if playlists == 1 else 's'}"
        )

    def _restore_library(self, _row) -> None:
        dialog = Gtk.FileDialog(title="Restore library data")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        backup_filter = Gtk.FileFilter()
        backup_filter.set_name("Musika curation backup (JSON)")
        backup_filter.add_suffix("json")
        backup_filter.add_mime_type("application/json")
        filters.append(backup_filter)
        dialog.set_filters(filters)
        dialog.set_default_filter(backup_filter)
        dialog.open(self, None, self._on_restore_chosen)

    def _on_restore_chosen(self, dialog: Gtk.FileDialog, result) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        if file is None or file.get_path() is None:
            return
        path = file.get_path()
        try:
            preview = backup.preview_import(
                path, db=self.library.db, config=self.config
            )
        except Exception as exc:
            self.win.toast(f"Could not read the backup: {exc}")
            return
        self._present_restore_preview(path, preview)

    def _present_restore_preview(self, path: str, preview: dict) -> None:
        would = preview.get("would_match") or {}
        tracks = would.get("tracks") or {}
        playlists = would.get("playlists") or {}
        existing = playlists.get("existing") or []
        new = playlists.get("new") or []

        total = int(tracks.get("total") or 0)
        matched = int(tracks.get("matched") or 0)
        unmatched = int(tracks.get("unmatched") or 0)
        ambiguous = int(tracks.get("ambiguous") or 0)
        body = (
            f"{matched:,} of {total:,} tracks matched\n"
            f"{unmatched:,} unmatched · {ambiguous:,} ambiguous\n"
            f"Playlists: {len(existing):,} existing, {len(new):,} new\n\n"
            "Merge keeps your current ratings, favourites and playlists and only "
            "fills in gaps. Replace overwrites curation with the backup.\n\n"
            "Audio files are never changed."
        )

        dialog = Adw.AlertDialog(heading="Restore library data?", body=body)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("merge", "Merge")
        dialog.add_response("replace", "Replace")
        dialog.set_response_appearance("replace", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("merge")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_restore_response, path)
        dialog.present(self)

    def _on_restore_response(self, _dialog, response: str, path: str) -> None:
        if response not in ("merge", "replace"):
            return
        replace = response == "replace"
        try:
            report = self.win.import_curation(path, replace=replace)
        except Exception as exc:
            self.win.toast(f"Restore failed: {exc}")
            return
        if report is None:
            return  # window.import_curation already reported the failure
        self._reload_folders()
        self._present_restore_report(report, replace)

    def _present_restore_report(self, report, replace: bool) -> None:
        def value(key: str, default=0):
            if isinstance(report, dict):
                return report.get(key, default)
            return getattr(report, key, default)

        body = "Library data restored."
        if report is not None:
            matched = int(value("matched", 0) or 0)
            unmatched = int(value("unmatched", 0) or 0)
            skipped = int(value("skipped", 0) or 0)
            created = int(value("playlists_created", 0) or 0)
            updated = int(value("playlists_updated", 0) or 0)
            history = int(value("history_imported", 0) or 0)
            ambiguous = len(value("ambiguous_tracks", []) or [])
            warnings = value("warnings", []) or []

            lines = [
                f"Tracks: {matched:,} matched, {unmatched:,} unmatched, "
                f"{skipped:,} skipped.",
                f"Playlists: {created:,} created, {updated:,} updated.",
            ]
            if history:
                lines.append(f"History: {history:,} track(s) restored.")
            if ambiguous:
                lines.append(
                    f"Ambiguous tracks: {ambiguous:,} (not guessed)."
                )
            if warnings:
                lines.append("")
                lines.extend(f"• {warning}" for warning in warnings)
            body = "\n".join(lines)
        heading = "Restore complete (replace)" if replace else "Restore complete (merge)"

        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("close", "Close")
        dialog.set_default_response("close")
        dialog.set_close_response("close")
        dialog.present(self)

    def _confirm_undo_tags(self, _row) -> None:
        if not self.config.get("last_tag_undo"):
            return
        dialog = Adw.AlertDialog(
            heading="Undo the last tag edit?",
            body="The tag values from the most recent edit will be written back to "
            "the audio files. Audio files are not deleted.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("undo", "Undo")
        dialog.set_response_appearance("undo", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_undo_tags_response)
        dialog.present(self)

    def _on_undo_tags_response(self, _dialog, response: str) -> None:
        if response != "undo":
            return
        try:
            self.win.undo_last_tag_edit()
        except Exception as exc:
            self.win.toast(f"Undo failed: {exc}")
            return
        self._update_undo_row()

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

    def _on_low_memory_changed(self, row, _param) -> None:
        self.config.set("low_memory", bool(row.get_active()))
        self.win.toast("Restart Musika to apply low-memory rendering")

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
