"""Devices: the iTunes/iPod surface for Musika Mobile sync.

The page owns no network code. Device rows come from ``sync_devices``, the
selection from ``sync_profiles``, and a sync is a worker thread around
:class:`musika.sync.manager.SyncManager`. Everything that can touch a file or
the network runs off the GTK main loop; widgets are only built and updated from
``GLib.idle_add`` callbacks.
"""

from __future__ import annotations

import threading
import time
from typing import Iterable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GObject", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gio, GLib, GObject, Gtk, Pango

from ..models import plural
from ..sync import SyncCancelled
from ..sync.selection import Selection, select_tracks, storage_estimate
from ..widgets.sync_progress import (
    ProgressCoalescer,
    SyncProgressView,
    format_bytes,
)
from .common import (
    available_icon,
    dim_label,
    icon_text_button,
    scrolled_content,
    title_label,
)

# A phone counts as connected while the server is up and it checked in during
# the last two minutes. The Android app posts /v1/state after every sync.
ONLINE_WINDOW = 120.0

EMPTY = "empty"
ERROR = "error"

DEFAULT_FLAGS = {
    "include_lyrics": True,
    "include_art": True,
    "remove_missing": True,
    "auto_sync": False,
}


# ------------------------------------------------------------------ helpers


def relative_time(timestamp: Optional[float], now: Optional[float] = None) -> str:
    """A short, friendly age for ``last_sync``/``last_seen``."""
    if not timestamp:
        return "never"
    now = time.time() if now is None else float(now)
    seconds = max(0.0, now - float(timestamp))
    if seconds < 45:
        return "just now"
    minutes = int(seconds // 60)
    if minutes < 60:
        return f"{minutes} min ago"
    hours = int(seconds // 3600)
    if hours < 24:
        return f"{hours} hr ago"
    days = int(seconds // 86400)
    if days < 7:
        return f"{days} day{'s' if days != 1 else ''} ago"
    weeks = days // 7
    if weeks < 5:
        return f"{weeks} week{'s' if weeks != 1 else ''} ago"
    months = days // 30
    return f"{months} month{'s' if months != 1 else ''} ago"


def is_online(device: dict, server_running: bool, now: Optional[float] = None) -> bool:
    """Connected means the local server is listening *and* the phone checked in."""
    if not server_running:
        return False
    last_seen = device.get("last_seen") if isinstance(device, dict) else None
    if not last_seen:
        return False
    now = time.time() if now is None else float(now)
    return max(0.0, now - float(last_seen)) <= ONLINE_WINDOW


def storage_numbers(settings: dict) -> dict:
    """Read storage out of either ``settings["storage"]`` or the last state.

    The protocol reports ``used_bytes``/``free_bytes``/``total_bytes``. Older
    state written by the server keeps the whole payload at the top level, and a
    device that never posted state only has ``installed`` entries.
    """
    settings = settings if isinstance(settings, dict) else {}
    state = settings.get("state") if isinstance(settings.get("state"), dict) else {}
    storage = settings.get("storage")
    if not isinstance(storage, dict):
        storage = state.get("storage")
    storage = storage if isinstance(storage, dict) else {}

    def number(mapping: dict, *keys: str) -> int:
        for key in keys:
            try:
                value = int(mapping.get(key) or 0)
            except (TypeError, ValueError):
                value = 0
            if value:
                return max(0, value)
        return 0

    installed = state.get("installed")
    if not isinstance(installed, list):
        installed = settings.get("installed")
    installed = installed if isinstance(installed, list) else []

    used = number(storage, "used_bytes", "bytes")
    if not used:
        for entry in installed:
            if isinstance(entry, dict):
                try:
                    used += max(0, int(entry.get("size") or 0))
                except (TypeError, ValueError):
                    pass
    free = number(storage, "free_bytes")
    total = number(storage, "total_bytes")
    if not total and free:
        total = used + free
    return {"used": used, "free": free, "total": total, "installed": len(installed)}


def selection_summary(selection: Selection) -> str:
    if selection.all_tracks:
        return "Entire library"
    parts = []
    if selection.playlist_ids:
        parts.append(plural(len(selection.playlist_ids), "playlist"))
    if selection.album_ids:
        parts.append(plural(len(selection.album_ids), "album"))
    if selection.artist_ids:
        parts.append(plural(len(selection.artist_ids), "artist"))
    return " • ".join(parts) if parts else "Nothing selected"


def selection_key(selection: Selection) -> tuple:
    return (
        bool(selection.all_tracks),
        tuple(selection.playlist_ids),
        tuple(selection.album_ids),
        tuple(selection.artist_ids),
    )


def _selection_from_settings(raw: object) -> Selection:
    if isinstance(raw, dict) and raw:
        return Selection.from_mapping(raw)
    return Selection(all_tracks=True)


# ------------------------------------------------------------ selectable list


class _Choice(GObject.Object):
    __gtype_name__ = "MusikaSyncChoice"

    item_id = GObject.Property(type=int, default=0)
    label = GObject.Property(type=str, default="")
    detail = GObject.Property(type=str, default="")

    def __init__(self, item_id: int, label: str, detail: str = "") -> None:
        super().__init__()
        self.item_id = int(item_id)
        self.label = str(label)
        self.detail = str(detail)


class SelectionList(Gtk.Box):
    """Virtualised checklist for playlists, albums or artists.

    Rows are created only for the visible viewport, so a library with thousands
    of albums costs a list model rather than thousands of widgets. The caller
    receives ``on_changed`` after every toggle and persists the full set.
    """

    __gtype_name__ = "MusikaSyncSelectionList"

    def __init__(self, choices: Iterable[tuple], selected_ids: Iterable[int],
                 on_changed=None, empty_text: str = "Nothing here yet") -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._on_changed = on_changed
        self.selected: set[int] = {int(value) for value in selected_ids}
        choices = list(choices)
        self._rows = {int(item[0]): item for item in choices}

        self.store = Gio.ListStore.new(_Choice)
        for item in choices:
            try:
                item_id, label = int(item[0]), str(item[1])
                detail = str(item[2]) if len(item) > 2 else ""
            except (TypeError, ValueError, IndexError):
                continue
            self.store.append(_Choice(item_id, label, detail))

        if not choices:
            self.append(dim_label(empty_text, "caption"))
            self.view = None
            self.search = None
            return

        self.search = None
        if len(choices) > 12:
            self.search = Gtk.SearchEntry()
            self.search.set_placeholder_text("Filter…")
            self.search.connect("search-changed", self._on_search)
            self.append(self.search)

        self.filter = Gtk.CustomFilter.new(self._matches)
        self.filter_model = Gtk.FilterListModel(model=self.store, filter=self.filter)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup)
        factory.connect("bind", self._bind)
        model = Gtk.NoSelection(model=self.filter_model)
        self.view = Gtk.ListView(model=model, factory=factory)
        self.view.set_show_separators(False)
        self.view.add_css_class("sync-choice-list")

        height = max(72, min(220, 42 * len(choices) + 8))
        self.scroller = Gtk.ScrolledWindow()
        self.scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroller.set_min_content_height(height)
        self.scroller.set_max_content_height(220)
        self.scroller.set_propagate_natural_height(True)
        self.scroller.set_child(self.view)
        self.append(self.scroller)

    # ------------------------------------------------------------ filtering

    def _matches(self, item) -> bool:
        query = (self.search.get_text() if self.search is not None else "").strip()
        if not query:
            return True
        needle = query.casefold()
        return needle in str(item.label).casefold() or needle in str(item.detail).casefold()

    def _on_search(self, _entry) -> None:
        if getattr(self, "filter", None) is not None:
            self.filter.changed(Gtk.FilterChange.DIFFERENT)

    # ------------------------------------------------------------- factories

    def _setup(self, _factory, list_item) -> None:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_margin_top(2)
        row.set_margin_bottom(2)
        check = Gtk.CheckButton()
        check.set_valign(Gtk.Align.CENTER)
        row.append(check)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True)
        name = Gtk.Label(label="")
        name.set_xalign(0.0)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        detail = Gtk.Label(label="")
        detail.add_css_class("caption")
        detail.add_css_class("dim-label")
        detail.set_xalign(0.0)
        detail.set_ellipsize(Pango.EllipsizeMode.END)
        text.append(name)
        text.append(detail)
        row.append(text)
        row._check = check
        row._name = name
        row._detail = detail
        row._item_id = None
        row._updating = False
        check.connect("toggled", lambda button: self._toggle_row(row, button))
        list_item.set_child(row)

    def _bind(self, _factory, list_item) -> None:
        item = list_item.get_item()
        row = list_item.get_child()
        row._item_id = int(item.item_id)
        row._name.set_text(str(item.label))
        row._detail.set_text(str(item.detail))
        row._detail.set_visible(bool(str(item.detail)))
        row._updating = True
        row._check.set_active(row._item_id in self.selected)
        row._updating = False
        row._check.set_tooltip_text(f"Sync {item.label}")

    def _toggle_row(self, row, button) -> None:
        if row._updating or row._item_id is None:
            return
        item_id = int(row._item_id)
        if button.get_active():
            self.selected.add(item_id)
        else:
            self.selected.discard(item_id)
        if self._on_changed is not None:
            self._on_changed()

    # ---------------------------------------------------------------- public

    def toggle(self, item_id: int, selected: Optional[bool] = None) -> None:
        item_id = int(item_id)
        if selected is None:
            selected = item_id not in self.selected
        if selected:
            self.selected.add(item_id)
        else:
            self.selected.discard(item_id)
        if self._on_changed is not None:
            self._on_changed()

    def selected_ids(self) -> tuple[int, ...]:
        return tuple(sorted(self.selected))


# ----------------------------------------------------------------- device card


class DeviceCard(Gtk.Box):
    """One paired phone: state, storage, selection and sync actions."""

    __gtype_name__ = "MusikaDeviceCard"

    PERSIST_DELAY_MS = 400

    def __init__(self, view, device: dict, options: dict, selection: Selection,
                 last_run: Optional[dict] = None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.view = view
        self.library = view.library
        self.device = device
        self.device_id = str(device.get("id") or "")
        self.settings = dict(device.get("settings") or {})
        self.selection = selection
        self.last_run = last_run
        self.online = is_online(device, view.server_running())
        self._persisting = True
        self._persist_source = 0
        self._pending_selection: Optional[Selection] = None
        self._pending_settings: Optional[dict] = None

        self.add_css_class("card")
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        body.set_margin_top(18)
        body.set_margin_bottom(18)
        body.set_margin_start(18)
        body.set_margin_end(18)
        self.append(body)

        body.append(self._build_header())
        self.storage_bar, self.storage_label = self._build_storage()
        if self.storage_bar is not None:
            body.append(self._build_storage_box(self.storage_bar, self.storage_label))

        self.last_sync_label = dim_label("", "caption")
        body.append(self.last_sync_label)
        self.last_run_label = dim_label("", "caption")
        body.append(self.last_run_label)
        self._update_last_sync()

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.sync_button = Gtk.Button()
        self.sync_button.add_css_class("suggested-action")
        self.sync_button.add_css_class("pill")
        button_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.sync_icon = Gtk.Image(
            icon_name=available_icon(
                "emblem-synchronizing-symbolic", "view-refresh-symbolic"
            )
        )
        self.sync_label = Gtk.Label(label="Sync now")
        button_box.append(self.sync_icon)
        button_box.append(self.sync_label)
        self.sync_button.set_child(button_box)
        self.sync_button.connect("clicked", lambda _b: self.view.start_sync(self))
        actions.append(self.sync_button)

        self.remove_button = Gtk.Button(label="Remove…")
        self.remove_button.add_css_class("pill")
        self.remove_button.add_css_class("destructive-action")
        self.remove_button.connect("clicked", lambda _b: self.view.confirm_remove(self.device))
        actions.append(self.remove_button)
        body.append(actions)

        self.progress = SyncProgressView(
            on_cancel=lambda: self.view.cancel_sync(self.device_id)
        )
        root = _music_root(self.library)
        if root:
            self.progress.set_root(root)
        body.append(self.progress)
        self._update_sync_button()

        self.flags_box = self._build_flags()
        body.append(self.flags_box)
        body.append(self._build_selection(options))

        self._persisting = True
        if selection.all_tracks:
            self.all_radio.set_active(True)
        else:
            self.selected_radio.set_active(True)
        self._persisting = False
        self._update_mode_sensitivity()
        self._update_summary()
        self.view.request_estimate(self, selection)

    def _music_root(self) -> Optional[str]:
        return _music_root(self.library)

    # ------------------------------------------------------------- construction

    def _build_header(self) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)

        icon = Gtk.Image(
            icon_name=available_icon("phone-symbolic", "phone-old-symbolic", "device-phone-symbolic")
        )
        icon.set_pixel_size(40)
        icon.set_valign(Gtk.Align.CENTER)
        row.append(icon)

        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        self.name_label = title_label(str(self.device.get("name") or "Device"), "title-3")
        text.append(self.name_label)
        model = str(self.settings.get("model") or "").strip()
        self.model_label = dim_label(model, "caption")
        self.model_label.set_visible(bool(model))
        text.append(self.model_label)
        row.append(text)

        status = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        status.set_valign(Gtk.Align.CENTER)
        self.status_dot = Gtk.Label(label="●")
        self.status_dot.add_css_class("caption")
        if self.online:
            self.status_dot.add_css_class("accent")
        self.status_label = Gtk.Label(label="Connected" if self.online else "Offline")
        self.status_label.add_css_class("caption")
        self.status_label.add_css_class("dim-label" if not self.online else "accent")
        status.append(self.status_dot)
        status.append(self.status_label)
        row.append(status)
        return row

    def _build_storage(self):
        numbers = storage_numbers(self.settings)
        used, total = numbers["used"], numbers["total"]
        if not used and not total:
            return None, None
        bar = Gtk.ProgressBar()
        bar.set_show_text(False)
        bar.set_hexpand(True)
        if total > 0:
            bar.set_fraction(min(1.0, max(0.0, used / total)))
            text = f"{format_bytes(used)} of {format_bytes(total)}"
        else:
            bar.set_fraction(0.0)
            text = f"{format_bytes(used)} used"
        bar.set_tooltip_text(f"Phone storage: {text}")
        return bar, text

    @staticmethod
    def _build_storage_box(bar: Gtk.ProgressBar, text: str) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        box.append(bar)
        label = dim_label(text, "caption")
        box.append(label)
        return box

    def _build_flags(self) -> Gtk.Widget:
        listing = Gtk.ListBox()
        listing.set_selection_mode(Gtk.SelectionMode.NONE)
        listing.add_css_class("boxed-list")

        self.auto_switch = Adw.SwitchRow(title="Sync automatically when connected")
        self.auto_switch.set_active(bool(self.settings.get("auto_sync", DEFAULT_FLAGS["auto_sync"])))
        self.auto_switch.connect(
            "notify::active", lambda row, _p: self._save_flag("auto_sync", row.get_active())
        )
        listing.append(self.auto_switch)

        self.lyrics_switch = Adw.SwitchRow(title="Include lyrics")
        self.lyrics_switch.set_active(
            bool(self.settings.get("include_lyrics", DEFAULT_FLAGS["include_lyrics"]))
        )
        self.lyrics_switch.connect(
            "notify::active", lambda row, _p: self._save_flag("include_lyrics", row.get_active())
        )
        listing.append(self.lyrics_switch)

        self.art_switch = Adw.SwitchRow(title="Include artwork")
        self.art_switch.set_active(
            bool(self.settings.get("include_art", DEFAULT_FLAGS["include_art"]))
        )
        self.art_switch.connect(
            "notify::active", lambda row, _p: self._save_flag("include_art", row.get_active())
        )
        listing.append(self.art_switch)

        self.remove_missing_switch = Adw.SwitchRow(
            title="Remove phone copies no longer selected"
        )
        self.remove_missing_switch.set_active(
            bool(self.settings.get("remove_missing", DEFAULT_FLAGS["remove_missing"]))
        )
        self.remove_missing_switch.connect(
            "notify::active",
            lambda row, _p: self._save_flag("remove_missing", row.get_active()),
        )
        listing.append(self.remove_missing_switch)
        return listing

    def _build_selection(self, options: dict) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(title_label("What to sync", "title-4"))

        self.all_radio = Gtk.CheckButton(label="Entire library")
        self.selected_radio = Gtk.CheckButton(
            label="Selected playlists, albums and artists"
        )
        self.selected_radio.set_group(self.all_radio)
        self.all_radio.connect("toggled", self._on_mode_toggled)
        self.selected_radio.connect("toggled", self._on_mode_toggled)
        box.append(self.all_radio)
        box.append(self.selected_radio)

        self.summary_label = dim_label("", "caption")
        box.append(self.summary_label)
        self.estimate_label = dim_label("", "caption")
        box.append(self.estimate_label)
        self.removal_label = dim_label("", "caption")
        self.removal_label.set_wrap(True)
        box.append(self.removal_label)

        self.sections = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.playlists_list = SelectionList(
            options.get("playlists") or (),
            self.selection.playlist_ids,
            self._on_choices_changed,
            empty_text="No playlists yet",
        )
        self.albums_list = SelectionList(
            options.get("albums") or (),
            self.selection.album_ids,
            self._on_choices_changed,
            empty_text="No albums in the library yet",
        )
        self.artists_list = SelectionList(
            options.get("artists") or (),
            self.selection.artist_ids,
            self._on_choices_changed,
            empty_text="No artists in the library yet",
        )
        for title, widget in (
            ("Playlists", self.playlists_list),
            ("Albums", self.albums_list),
            ("Artists", self.artists_list),
        ):
            expander = Gtk.Expander(label=title)
            expander.set_child(widget)
            expander.set_margin_top(2)
            self.sections.append(expander)
        box.append(self.sections)
        return box

    # ------------------------------------------------------------------ state

    def _update_last_sync(self) -> None:
        last_sync = self.device.get("last_sync")
        text = f"Last sync: {relative_time(last_sync)}" if last_sync else "Never synced"
        if self.last_run and self.last_run.get("status") == "failed":
            error = str(self.last_run.get("error") or "unknown error")
            text += f" • Last attempt failed: {error}"
        self.last_sync_label.set_text(text)
        self._update_last_report()

    def _update_last_report(self) -> None:
        """Render the ``sync_runs`` row: relative time, status, size."""
        run = self.last_run
        if not isinstance(run, dict) or not run:
            self.last_run_label.set_text("No sync runs yet")
            return
        status = str(run.get("status") or "unknown").lower()
        status_text = {
            "ok": "succeeded",
            "failed": "failed",
            "cancelled": "cancelled",
            "running": "running",
        }.get(status, status)
        when = run.get("finished_at") or run.get("started_at")
        pieces = [f"Last run: {status_text} {relative_time(when)}"]
        tracks = int(run.get("tracks") or 0)
        if tracks:
            pieces.append(plural(tracks, "file"))
        size = int(run.get("bytes") or 0)
        if size:
            pieces.append(format_bytes(size))
        error = str(run.get("error") or "").strip()
        if error and status != "ok":
            pieces.append(error)
        self.last_run_label.set_text(" • ".join(pieces))

    def set_last_run(self, run: Optional[dict]) -> None:
        self.last_run = run
        self._update_last_report()

    def note_sync_complete(self, result: dict) -> None:
        """Update the card from a successful run without rebuilding the page."""
        now = time.time()
        self.device["last_sync"] = now
        self._update_last_sync()
        self.set_last_run(
            {
                "status": "ok",
                "started_at": self.progress._started_at,
                "finished_at": now,
                "bytes": int(result.get("bytes_sent") or 0),
                "tracks": int(result.get("tracks") or 0),
                "error": None,
            }
        )

    def _update_sync_button(self, syncing: bool = False) -> None:
        enabled = self.online and not syncing
        self.sync_button.set_sensitive(enabled)
        if syncing:
            self.sync_label.set_text("Syncing…")
            self.sync_button.set_tooltip_text("A sync is running")
        else:
            self.sync_label.set_text("Sync now")
            if not self.online:
                self.sync_button.set_tooltip_text(
                    "Connect the phone to the same Wi-Fi network to sync"
                )
            else:
                self.sync_button.set_tooltip_text("Send the selected music to this phone")

    def set_syncing(self, syncing: bool) -> None:
        self._update_sync_button(syncing)
        # Nothing that changes what is being sent may be touched mid-run.
        self.remove_button.set_sensitive(not syncing)
        self.flags_box.set_sensitive(not syncing)
        self.sections.set_sensitive(not syncing and self.selected_radio.get_active())
        self.all_radio.set_sensitive(not syncing)
        self.selected_radio.set_sensitive(not syncing)
        if syncing:
            self.flush_pending()
            self.progress.reset()
            self.progress.set_visible(True)

    def begin_progress(self, plan: Optional[dict] = None) -> None:
        """Seed the progress totals from a plan before transfer starts."""
        if not isinstance(plan, dict):
            return
        storage = plan.get("storage") if isinstance(plan.get("storage"), dict) else {}
        try:
            total = int(storage.get("add_bytes") or 0)
        except (TypeError, ValueError):
            total = 0
        self.progress.set_totals(bytes_total=total)
        self.set_removal_preview(plan)

    def _update_mode_sensitivity(self) -> None:
        selected = self.selected_radio.get_active()
        self.sections.set_sensitive(selected)
        self.summary_label.set_visible(not selected)
        self.estimate_label.set_visible(selected)

    def _update_summary(self) -> None:
        self.summary_label.set_text(selection_summary(self.selection))

    # -------------------------------------------------------------- selection

    def _current_selection(self) -> Selection:
        if self.all_radio.get_active():
            return Selection(all_tracks=True)
        return Selection(
            all_tracks=False,
            playlist_ids=self.playlists_list.selected_ids(),
            album_ids=self.albums_list.selected_ids(),
            artist_ids=self.artists_list.selected_ids(),
        )

    def _on_mode_toggled(self, _button) -> None:
        if self._persisting:
            return
        self._update_mode_sensitivity()
        self._queue_selection()

    def _on_choices_changed(self) -> None:
        if self._persisting:
            return
        self._queue_selection()

    def _queue_selection(self) -> None:
        """Merge checkbox changes and write once after the debounce."""
        self.selection = self._current_selection()
        self._update_summary()
        self._pending_selection = self.selection
        self._schedule_persist()

    def _schedule_persist(self) -> None:
        if self._persisting:
            return
        if self._persist_source:
            try:
                GLib.source_remove(self._persist_source)
            except Exception:
                pass
        self._persist_source = GLib.timeout_add(
            DeviceCard.PERSIST_DELAY_MS, self._flush_pending_source
        )

    def _flush_pending_source(self) -> bool:
        self._persist_source = 0
        self.flush_pending()
        return False

    def flush_pending(self) -> None:
        """Write any selection/settings change immediately."""
        if self._persist_source:
            try:
                GLib.source_remove(self._persist_source)
            except Exception:
                pass
            self._persist_source = 0
        selection, settings = self._pending_selection, self._pending_settings
        self._pending_selection = None
        self._pending_settings = None
        if selection is not None:
            try:
                self.library.db.set_sync_selection(
                    self.device_id, selection.as_dict()
                )
            except Exception as exc:  # a failed save must not break the page
                self.view.win.toast(f"Could not save the selection: {exc}")
        if settings is not None:
            try:
                self.library.db.update_sync_device(
                    self.device_id, settings=settings
                )
            except Exception as exc:
                self.view.win.toast(f"Could not save device settings: {exc}")
        if selection is not None or settings is not None:
            self.view.request_estimate(self, self.selection)
            self.view.request_plan(self, self.selection)

    def _persist_selection(self) -> None:
        """Compatibility path: save the current selection synchronously."""
        self.selection = self._current_selection()
        self._update_summary()
        self._pending_selection = self.selection
        self.flush_pending()

    def set_mode(self, mode: str) -> None:
        """Switch between ``all`` and ``selected``; used by the UI and tests."""
        button = self.all_radio if mode == "all" else self.selected_radio
        if button.get_active():
            self._update_mode_sensitivity()
            self._queue_selection()
        else:
            button.set_active(True)

    # ------------------------------------------------------------------ flags

    def _save_flag(self, key: str, value: bool) -> None:
        if self._persisting:
            return
        self.settings[key] = bool(value)
        self._pending_settings = dict(self.settings)
        self._schedule_persist()

    # --------------------------------------------------------------- estimate

    def set_estimate(self, stats: Optional[dict]) -> None:
        if stats is None:
            self.estimate_label.set_text("Estimating…")
            return
        files = int(stats.get("files") or 0)
        size = int(stats.get("bytes") or 0)
        text = f"{plural(files, 'file')} • {format_bytes(size)}"
        missing = int(stats.get("missing") or 0)
        if missing:
            text += f" • {plural(missing, 'missing file')}"
        self.estimate_label.set_text(text)
        if self.storage_bar is not None:
            numbers = storage_numbers(self.settings)
            if numbers["total"] > 0:
                projected = numbers["used"] + size
                self.storage_bar.set_fraction(
                    min(1.0, max(0.0, projected / numbers["total"]))
                )

    # --------------------------------------------------------------- preview

    def set_removal_preview(self, plan: Optional[dict]) -> None:
        """Show what a sync would delete from the phone, from ``plan()``."""
        if not isinstance(plan, dict):
            self.removal_label.set_text("Checking what will change…")
            return
        counts = plan.get("counts") if isinstance(plan.get("counts"), dict) else {}
        storage = plan.get("storage") if isinstance(plan.get("storage"), dict) else {}
        remove = int(counts.get("remove") or 0)
        try:
            remove_bytes = int(storage.get("remove_bytes") or 0)
        except (TypeError, ValueError):
            remove_bytes = 0
        if remove:
            text = (
                f"Will remove {plural(remove, 'file')} • "
                f"{format_bytes(remove_bytes)} from the phone"
            )
        else:
            text = "Nothing will be removed from the phone"
        conflicts = int(counts.get("conflict") or 0)
        if conflicts:
            text += f" • {plural(conflicts, 'conflict')}"
        self.removal_label.set_text(text)

    # ---------------------------------------------------------------- progress

    def update_progress(self, progress: dict) -> None:
        self.progress.update_from_main(progress)

    def set_result(self, report: Optional[dict]) -> None:
        self.progress.set_result(report)


# ------------------------------------------------------------------ the page


class DevicesView(Gtk.Box):
    __gtype_name__ = "MusikaDevicesView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player

        self._generation = 0
        self._loading = False
        self._pending = False
        self._syncing: set[str] = set()
        self._managers: dict[str, object] = {}
        self._estimate_tokens: dict[str, int] = {}
        self._estimate_cache: dict[tuple, dict] = {}
        self._plan_tokens: dict[str, int] = {}
        self._plan_cache: dict[tuple, dict] = {}
        self._cancels: dict[str, threading.Event] = {}
        self._coalescers: dict[str, ProgressCoalescer] = {}
        self._cards: dict[str, DeviceCard] = {}
        self.empty_state = None
        self.pair_button = None

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.set_margin_top(18)
        header.set_margin_start(24)
        header.set_margin_end(24)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        titles.append(title_label("Devices", "title-1"))
        self.subtitle = dim_label("Phones paired with this computer", "body")
        titles.append(self.subtitle)
        header.append(titles)
        self.header_pair = icon_text_button(
            "Pair a phone", available_icon("phone-symbolic", "list-add-symbolic")
        )
        self.header_pair.add_css_class("pill")
        self.header_pair.connect("clicked", lambda _b: self.open_pair_dialog())
        header.append(self.header_pair)
        self.header_usb = icon_text_button(
            "Pair over USB",
            available_icon("drive-harddisk-usb-symbolic", "phone-symbolic"),
        )
        self.header_usb.add_css_class("pill")
        self.header_usb.set_tooltip_text(
            "Pair with the phone that is plugged in; syncs travel over the cable "
            "with adb reverse."
        )
        self.header_usb.connect("clicked", lambda _b: self.open_usb_pair_dialog())
        header.append(self.header_usb)
        self.append(header)

        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.append(scrolled_content(self.body))
        self.reload()

    # ------------------------------------------------------------ server state

    def server_running(self) -> bool:
        checker = getattr(self.win, "sync_server_running", None)
        if callable(checker):
            try:
                return bool(checker())
            except Exception:
                return False
        server = getattr(self.win, "_sync_server", None)
        return bool(server is not None and getattr(server, "running", False))

    # ------------------------------------------------------------------ loading

    def reload(self) -> None:
        self._generation += 1
        generation = self._generation
        if self._loading:
            self._pending = True
            return
        self._loading = True
        self._show_loading()
        threading.Thread(
            target=self._load_worker,
            args=(generation,),
            name="musika-devices-load",
            daemon=True,
        ).start()

    def _show_loading(self) -> None:
        if self._cards:
            return
        self._clear_body()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        spinner = Gtk.Spinner()
        spinner.set_size_request(28, 28)
        spinner.start()
        box.append(spinner)
        box.append(dim_label("Looking for paired phones…", "body"))
        self.body.append(box)

    def _load_worker(self, generation: int) -> None:
        try:
            db = self.library.db
            devices = db.sync_devices()
            options = {
                "playlists": _playlist_choices(_safe_list(db, "playlists")),
                "albums": _album_choices(_safe_list(db, "albums")),
                "artists": _artist_choices(_safe_list(db, "artists")),
            }
            selections = {}
            runs = {}
            from ..sync.manager import SyncManager

            manager = SyncManager(db, getattr(self.library, "config", None))
            for device in devices:
                device_id = str(device.get("id") or "")
                try:
                    raw = db.sync_selection(device_id)
                except Exception:
                    raw = {}
                selections[device_id] = _selection_from_settings(raw)
                if not raw:
                    # A fresh pairing has no profile row yet. Persist the
                    # default so plan() and the next launch agree with the UI.
                    try:
                        db.set_sync_selection(
                            device_id, selections[device_id].as_dict()
                        )
                    except Exception:
                        pass
                try:
                    runs[device_id] = manager.last_run(device_id)
                except Exception:
                    runs[device_id] = None
            GLib.idle_add(
                self._apply, generation, devices, options, selections, runs, ""
            )
        except Exception as exc:
            GLib.idle_add(self._apply, generation, [], {}, {}, {}, str(exc) or "Load failed")

    def _apply(self, generation, devices, options, selections, runs, error) -> bool:
        if generation != self._generation:
            return False
        self._loading = False
        self._cards = {}
        self.empty_state = None
        self._clear_body()
        if error:
            page = Adw.StatusPage(
                title="Could not load devices",
                description=error,
                icon_name="dialog-warning-symbolic",
            )
            page.set_vexpand(True)
            self.body.append(page)
            self.subtitle.set_text("Devices could not be loaded")
        elif not devices:
            self.subtitle.set_text("No phones paired yet")
            self._build_empty_state()
        else:
            self.subtitle.set_text(plural(len(devices), "paired phone"))
            for device in devices:
                device_id = str(device.get("id") or "")
                selection = selections.get(device_id) or Selection(all_tracks=True)
                card = DeviceCard(self, device, options, selection, runs.get(device_id))
                self._cards[device_id] = card
                self.body.append(card)
                self.request_plan(card, selection)
        if self._pending:
            self._pending = False
            self.reload()
        return False

    def _clear_body(self) -> None:
        while (child := self.body.get_first_child()) is not None:
            self.body.remove(child)

    def _build_empty_state(self) -> None:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        card.add_css_class("card")
        inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        inner.set_margin_top(28)
        inner.set_margin_bottom(28)
        inner.set_margin_start(28)
        inner.set_margin_end(28)
        inner.set_halign(Gtk.Align.CENTER)

        icon = Gtk.Image(
            icon_name=available_icon("phone-symbolic", "phone-old-symbolic")
        )
        icon.set_pixel_size(64)
        icon.set_halign(Gtk.Align.CENTER)
        inner.append(icon)

        heading = title_label("Pair a phone", "title-2")
        heading.set_halign(Gtk.Align.CENTER)
        inner.append(heading)
        description = dim_label(
            "Musika works like an iPod: this computer is the library and the "
            "phone is a device you fill with music. Pair once, choose what the "
            "phone should carry, then press Sync.",
            "body",
        )
        description.set_wrap(True)
        description.set_justify(Gtk.Justification.CENTER)
        description.set_max_width_chars(64)
        description.set_halign(Gtk.Align.CENTER)
        inner.append(description)

        note = dim_label(
            "Sync runs over your home Wi-Fi. Nothing is uploaded to a cloud "
            "service, and nothing leaves your local network.",
            "caption",
        )
        note.set_wrap(True)
        note.set_justify(Gtk.Justification.CENTER)
        note.set_max_width_chars(64)
        note.set_halign(Gtk.Align.CENTER)
        inner.append(note)

        self.pair_button = icon_text_button(
            "Pair a phone", available_icon("phone-symbolic", "list-add-symbolic"),
            suggested=True,
        )
        self.pair_button.add_css_class("pill")
        self.pair_button.set_halign(Gtk.Align.CENTER)
        self.pair_button.connect("clicked", lambda _b: self.open_pair_dialog())
        inner.append(self.pair_button)
        card.append(inner)
        self.empty_state = card
        self.body.append(card)

    # ----------------------------------------------------------------- pairing

    def open_pair_dialog(self) -> None:
        self._pairing_transport = ""
        self._pairing_port = 0

        def ready(server, error) -> bool:
            if error:
                self.win.toast(f"Could not start the sync server: {error}")
                return False
            from ..widgets.pair_device import PairDeviceDialog

            dialog = PairDeviceDialog(
                server,
                self.library.db,
                on_paired=self._on_paired,
                parent=self.win,
            )
            dialog.present(self.win)
            return False

        ensure = getattr(self.win, "ensure_sync_server", None)
        if callable(ensure):
            ensure(ready)
            return
        self.win.toast("The sync server is not available in this window")

    def open_usb_pair_dialog(self) -> None:
        """Prepare an adb reverse tunnel, then show the usual QR dialog."""
        starter = getattr(self.win, "usb_pairing_async", None)
        if not callable(starter):
            self.win.toast("USB sync is not available in this window")
            return
        self.win.toast("Connecting over USB…")

        def ready(server, _serial, port, error) -> bool:
            if error or server is None:
                self.win.toast(f"USB sync: {error or 'could not open the tunnel'}")
                return False
            from ..widgets.pair_device import PairDeviceDialog

            self._pairing_transport = "usb"
            self._pairing_port = int(port or 0)
            dialog = PairDeviceDialog(
                server,
                self.library.db,
                on_paired=self._on_paired,
                parent=self.win,
                host="127.0.0.1",
                usb=True,
            )
            dialog.present(self.win)
            return False

        starter(ready)

    def _on_paired(self, device) -> None:
        device_id = str((device or {}).get("id") or "")
        transport = str(getattr(self, "_pairing_transport", "") or "")
        if device_id:
            try:
                update = {"last_seen": time.time()}
                if transport:
                    settings = dict((device or {}).get("settings") or {})
                    settings["transport"] = transport
                    if transport == "usb":
                        settings["usb_port"] = int(
                            getattr(self, "_pairing_port", 0) or 0
                        )
                    update["settings"] = settings
                # Pairing proves the phone is here right now, even before the
                # first /v1/state report arrives.
                self.library.db.update_sync_device(device_id, **update)
            except Exception:
                pass
        self._pairing_transport = ""
        self._pairing_port = 0
        self.win.toast(f"Paired {(device or {}).get('name') or 'phone'}")
        self.reload()

    # ---------------------------------------------------------------- estimate

    def request_estimate(self, card: DeviceCard, selection: Selection) -> None:
        key = (card.device_id,) + selection_key(selection)
        cached = self._estimate_cache.get(key)
        if cached is not None:
            card.set_estimate(cached)
            return
        token = self._estimate_tokens.get(card.device_id, 0) + 1
        self._estimate_tokens[card.device_id] = token
        card.set_estimate(None)

        def work() -> None:
            try:
                tracks = select_tracks(self.library.db, selection)
                stats = storage_estimate(tracks)
            except Exception:
                stats = {"files": 0, "bytes": 0, "missing": 0, "duplicates": 0}
            GLib.idle_add(self._estimate_ready, card.device_id, token, key, stats)

        threading.Thread(
            target=work,
            name="musika-devices-estimate",
            daemon=True,
        ).start()

    def _estimate_ready(self, device_id, token, key, stats) -> bool:
        if self._estimate_tokens.get(device_id) != token:
            return False
        card = self._cards.get(device_id)
        if card is None:
            return False
        self._estimate_cache[key] = stats
        card.set_estimate(stats)
        return False

    # -------------------------------------------------------------------- plan

    def _manager(self, device_id: str):
        manager = self._managers.get(device_id)
        if manager is None:
            from ..sync.manager import SyncManager

            manager = SyncManager(
                self.library.db, getattr(self.library, "config", None)
            )
            self._managers[device_id] = manager
        return manager

    def request_plan(self, card: DeviceCard, selection: Selection) -> None:
        """Ask ``SyncManager.plan`` on a worker what a sync would remove.

        The plan is read-only and may hash new files, so it never runs on the
        GTK loop. The selection must already be persisted by the caller.
        """
        key = (card.device_id,) + selection_key(selection)
        cached = self._plan_cache.get(key)
        if cached is not None:
            card.set_removal_preview(cached)
            return
        token = self._plan_tokens.get(card.device_id, 0) + 1
        self._plan_tokens[card.device_id] = token
        card.set_removal_preview(None)

        def work() -> None:
            try:
                plan = self._manager(card.device_id).plan(card.device_id)
            except Exception:
                plan = None
            GLib.idle_add(self._plan_ready, card.device_id, token, key, plan)

        threading.Thread(
            target=work,
            name="musika-devices-plan",
            daemon=True,
        ).start()

    def _plan_ready(self, device_id, token, key, plan) -> bool:
        if self._plan_tokens.get(device_id) != token:
            return False
        card = self._cards.get(device_id)
        if card is None:
            return False
        if isinstance(plan, dict):
            self._plan_cache[key] = plan
        card.set_removal_preview(plan)
        return False

    # -------------------------------------------------------------------- sync

    def start_sync(self, card: DeviceCard) -> None:
        device_id = card.device_id
        if device_id in self._syncing:
            return
        card.flush_pending()
        self._syncing.add(device_id)
        cancel = threading.Event()
        self._cancels[device_id] = cancel
        coalescer = ProgressCoalescer()
        self._coalescers[device_id] = coalescer
        card.set_syncing(True)

        def on_progress(progress: dict) -> None:
            # Worker thread: only the coalescer and GLib.idle_add are touched.
            if coalescer.offer(progress):
                GLib.idle_add(self._progress_ready, device_id, coalescer)

        def work() -> None:
            try:
                start = getattr(self.win, "start_sync_server", None)
                if callable(start):
                    start()
                manager = self._manager(device_id)
                try:
                    plan = manager.plan(device_id)
                except Exception:
                    plan = None
                if isinstance(plan, dict):
                    GLib.idle_add(self._sync_plan_ready, device_id, plan)
                result = manager.run(
                    device_id, cancel=cancel, progress=on_progress
                )
            except SyncCancelled as exc:
                GLib.idle_add(
                    self._sync_done, device_id, None,
                    str(exc) or "Sync cancelled", True, False,
                )
            except Exception as exc:
                GLib.idle_add(
                    self._sync_done, device_id, None,
                    str(exc) or "Sync failed", False, True,
                )
            else:
                GLib.idle_add(
                    self._sync_done, device_id, result, "", False, False
                )

        threading.Thread(
            target=work,
            name=f"musika-devices-sync-{device_id[:8]}",
            daemon=True,
        ).start()

    def _sync_plan_ready(self, device_id: str, plan: dict) -> bool:
        card = self._cards.get(device_id)
        if card is not None:
            card.begin_progress(plan)
        return False

    def _progress_ready(self, device_id: str, coalescer: ProgressCoalescer) -> bool:
        card = self._cards.get(device_id)
        if card is None:
            return False
        progress = coalescer.take()
        if progress:
            card.update_progress(progress)
        return False

    def cancel_sync(self, device_id: str) -> None:
        """Ask the worker to stop; the phone rolls back to its last good state."""
        event = self._cancels.get(device_id)
        if event is not None:
            event.set()
        server = None
        getter = getattr(self.win, "get_sync_server", None)
        if callable(getter):
            try:
                server = getter()
            except Exception:
                server = None
        if server is None:
            server = getattr(self.win, "_sync_server", None)
        cancel = getattr(server, "cancel", None) if server is not None else None
        if callable(cancel):
            try:
                cancel()
            except Exception:
                pass
        card = self._cards.get(device_id)
        if card is not None:
            card.progress.mark_cancelling()

    def _sync_done(self, device_id: str, result, error: str,
                   cancelled: bool = False, failed: bool = False) -> bool:
        self._syncing.discard(device_id)
        self._cancels.pop(device_id, None)
        coalescer = self._coalescers.pop(device_id, None)
        if coalescer is not None:
            last = coalescer.take()
            card = self._cards.get(device_id)
            if card is not None and last:
                card.update_progress(last)
        card = self._cards.get(device_id)
        if card is not None:
            card.set_syncing(False)
        name = str((card.device.get("name") if card else "") or "Phone")
        ok = (
            not error
            and not cancelled
            and not failed
            and isinstance(result, dict)
            and result.get("status") == "ok"
        )
        if ok:
            if card is not None:
                card.set_result(result)
                card.note_sync_complete(result)
            counts = result.get("counts") or {}
            added = int(counts.get("add") or 0)
            removed = int(counts.get("remove") or 0)
            self.win.toast(f"Synced {name}: {added} added, {removed} removed")
            return False

        if cancelled:
            detail = error or "Sync cancelled"
            status = "cancelled"
            self.win.toast(
                f"Sync cancelled for {name}. The phone keeps its previous state"
            )
        else:
            detail = error or str((result or {}).get("error") or "unknown error")
            status = "failed"
            self.win.toast(f"Sync failed for {name}: {detail}")
        if card is not None:
            report = dict(result) if isinstance(result, dict) else {}
            report.update({"status": status, "error": detail})
            card.set_result(report)
        # A failed or cancelled run leaves the last good store/report on screen.
        return False

    # ------------------------------------------------------------------ remove

    def confirm_remove(self, device: dict) -> None:
        device_id = str((device or {}).get("id") or "")
        name = str((device or {}).get("name") or "this phone")
        dialog = Adw.AlertDialog(
            heading=f"Remove “{name}”?",
            body="This forgets the pairing on this computer. Music files on both "
            "the computer and the phone are left untouched.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("remove", "Remove")
        dialog.set_response_appearance("remove", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_remove_response, device_id)
        dialog.present(self.win)

    def _on_remove_response(self, _dialog, response: str, device_id: str) -> None:
        if response != "remove":
            return
        card = self._cards.get(device_id)
        name = str(card.device.get("name") if card else "Phone")
        if card is not None and card._persist_source:
            try:
                GLib.source_remove(card._persist_source)
            except Exception:
                pass
            card._persist_source = 0
            card._pending_selection = None
            card._pending_settings = None
        try:
            self.library.db.delete_sync_device(device_id)
        except Exception as exc:
            self.win.toast(f"Could not remove the device: {exc}")
            return
        self._cards.pop(device_id, None)
        self._managers.pop(device_id, None)
        self._estimate_tokens.pop(device_id, None)
        self._plan_tokens.pop(device_id, None)
        self._cancels.pop(device_id, None)
        self._coalescers.pop(device_id, None)
        self.win.toast(f"Removed {name}. Your library is unchanged")
        self.reload()


# ------------------------------------------------------------------- options


def _music_root(library) -> Optional[str]:
    """First configured music folder, used only to shorten progress paths."""
    config = getattr(library, "config", None)
    if config is None:
        return None
    try:
        dirs = list(config.music_dirs or ())
    except Exception:
        return None
    return str(dirs[0]) if dirs else None


def _safe_list(db, name: str) -> list:
    method = getattr(db, name, None)
    if not callable(method):
        return []
    try:
        return list(method() or ())
    except Exception:
        return []


def _playlist_choices(playlists) -> list[tuple]:
    choices = []
    for playlist in playlists or ():
        try:
            count = int(getattr(playlist, "track_count", 0) or 0)
        except (TypeError, ValueError):
            count = 0
        choices.append((int(playlist.id), str(playlist.name), plural(count, "song")))
    return choices


def _album_choices(albums) -> list[tuple]:
    choices = []
    for album in albums or ():
        detail = " · ".join(
            str(value)
            for value in (getattr(album, "artist", ""), getattr(album, "year", ""))
            if value
        )
        choices.append((int(album.id), str(album.title), detail))
    return choices


def _artist_choices(artists) -> list[tuple]:
    choices = []
    for artist in artists or ():
        try:
            count = int(getattr(artist, "track_count", 0) or 0)
        except (TypeError, ValueError):
            count = 0
        choices.append((int(artist.id), str(artist.name), plural(count, "song")))
    return choices
