"""Devices page: empty state, device cards, selection payload and removal.

The GTK tree is built under Xvfb like the other view tests. The database is a
small in-memory stand-in, so no real library, network socket or sync run is
touched.
"""

from __future__ import annotations

import os
import time
import unittest
from types import SimpleNamespace

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import GLib, Gtk

from musika import window as window_module
from musika.sync.selection import Selection
from musika.views.devices import (
    DevicesView,
    format_bytes,
    is_online,
    relative_time,
    storage_numbers,
)


def setUpModule() -> None:
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        try:
            Gtk.init()
        except Exception:
            pass


def pump_until(predicate, timeout: float = 3.0) -> bool:
    context = GLib.MainContext.default()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def labels_in(widget) -> list[str]:
    texts: list[str] = []
    child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
    if isinstance(widget, Gtk.Label):
        texts.append(widget.get_text())
    if isinstance(widget, Gtk.CheckButton):
        texts.append(widget.get_label() or "")
    while child is not None:
        texts.extend(labels_in(child))
        child = child.get_next_sibling()
    return texts


class FakeServer:
    def __init__(self, running: bool = True) -> None:
        self.running = running
        self.starts = 0
        self.cancel_calls = 0
        self.name = "Studio"
        self.address = ("127.0.0.1", 8731)
        self.port = 8731

    def start(self):
        self.starts += 1
        self.running = True
        return self.address

    def cancel(self) -> None:
        self.cancel_calls += 1


class FakeDB:
    def __init__(self, devices=()) -> None:
        self.devices = [dict(device) for device in devices]
        self.selections: dict[str, dict] = {}
        self.selection_writes: list[tuple[str, dict]] = []
        self.settings_writes: list[tuple[str, dict]] = []
        self.deleted: list[str] = []
        self.removed_tracks = 0
        self.playlists_data = [
            SimpleNamespace(id=11, name="Evening", track_count=4),
            SimpleNamespace(id=12, name="Sunday drive", track_count=7),
        ]
        self.albums_data = [
            SimpleNamespace(id=21, title="By the Way", artist="RHCP", year=2002),
            SimpleNamespace(id=22, title="Low Tide", artist="Aurora Fields", year=2020),
        ]
        self.artists_data = [
            SimpleNamespace(id=31, name="Red Hot Chili Peppers", track_count=9),
        ]

    def sync_devices(self):
        return [dict(device) for device in self.devices]

    def sync_device(self, device_id):
        for device in self.devices:
            if device["id"] == device_id:
                return dict(device)
        return None

    def sync_selection(self, device_id):
        return dict(self.selections.get(device_id) or {})

    def set_sync_selection(self, device_id, selection):
        selection = dict(selection)
        self.selections[device_id] = selection
        self.selection_writes.append((device_id, selection))

    def update_sync_device(self, device_id, **fields):
        for device in self.devices:
            if device["id"] != device_id:
                continue
            if "settings" in fields:
                self.settings_writes.append((device_id, dict(fields["settings"])))
            device.update(fields)
            return
        raise ValueError("unknown device")

    def delete_sync_device(self, device_id):
        self.deleted.append(device_id)
        self.devices = [d for d in self.devices if d["id"] != device_id]

    def playlists(self):
        return list(self.playlists_data)

    def albums(self):
        return list(self.albums_data)

    def artists(self):
        return list(self.artists_data)

    def tracks(self):
        return []


class FakeLibrary:
    def __init__(self, db) -> None:
        self.db = db
        self.config = None


class FakePlayer:
    pass


class FakeWindow:
    def __init__(self, library, server=None) -> None:
        self.library = library
        self.player = FakePlayer()
        self.server = server or FakeServer()
        self.toasts: list[str] = []

    def toast(self, message: str) -> None:
        self.toasts.append(message)

    def sync_server_running(self) -> bool:
        return bool(self.server.running)

    def start_sync_server(self):
        return self.server.start()

    def ensure_sync_server(self, on_ready=None):
        if on_ready is not None:
            on_ready(self.server, None)


def make_device(device_id="dev-one", *, last_seen=None, last_sync=None,
                settings=None, name="Rob’s Pixel 8") -> dict:
    return {
        "id": device_id,
        "name": name,
        "token_hash": "hash",
        "created_at": time.time() - 3600,
        "last_seen": last_seen,
        "last_sync": last_sync,
        "settings": dict(settings or {}),
    }


def make_view(db, server=None) -> tuple[DevicesView, FakeWindow]:
    library = FakeLibrary(db)
    win = FakeWindow(library, server)
    view = DevicesView(win, library, win.player)
    return view, win


class HelperTest(unittest.TestCase):
    def test_format_bytes(self):
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(1536), "1.5 KB")
        self.assertEqual(format_bytes(int(23.4 * 1000 ** 3)), "23.4 GB")

    def test_relative_time(self):
        now = 1_700_000_000.0
        self.assertEqual(relative_time(None, now), "never")
        self.assertEqual(relative_time(now - 10, now), "just now")
        self.assertEqual(relative_time(now - 120, now), "2 min ago")
        self.assertEqual(relative_time(now - 7200, now), "2 hr ago")

    def test_online_requires_server_and_recent_seen(self):
        now = 1_700_000_000.0
        self.assertTrue(is_online({"last_seen": now - 30}, True, now))
        self.assertFalse(is_online({"last_seen": now - 300}, True, now))
        self.assertFalse(is_online({"last_seen": now - 30}, False, now))
        self.assertFalse(is_online({"last_seen": None}, True, now))

    def test_storage_numbers_accepts_state_and_installed(self):
        numbers = storage_numbers(
            {
                "state": {
                    "installed": [{"size": 100}, {"size": 50}],
                    "storage": {
                        "used_bytes": 150,
                        "free_bytes": 850,
                        "total_bytes": 1000,
                    },
                }
            }
        )
        self.assertEqual(numbers, {"used": 150, "free": 850, "total": 1000, "installed": 2})
        fallback = storage_numbers({"installed": [{"size": 7}, {"size": 3}]})
        self.assertEqual(fallback["used"], 10)


class DevicesViewTest(unittest.TestCase):
    def test_empty_state_offers_pairing_and_local_network_note(self):
        db = FakeDB()
        view, _win = make_view(db)
        self.assertTrue(pump_until(lambda: view.empty_state is not None))
        self.assertIsNotNone(view.pair_button)
        texts = " ".join(labels_in(view.empty_state))
        self.assertIn("Pair a phone", texts)
        self.assertIn("home Wi-Fi", texts)
        self.assertIn("nothing leaves your local network", texts.lower())
        self.assertIn("No phones paired yet", view.subtitle.get_text())

    def test_device_card_labels_storage_and_switch_defaults(self):
        now = time.time()
        settings = {
            "model": "Pixel 8",
            "storage": {"used_bytes": 23_400_000_000, "total_bytes": 128_000_000_000},
        }
        db = FakeDB(
            [
                make_device(
                    last_seen=now - 20,
                    last_sync=now - 120,
                    settings=settings,
                )
            ]
        )
        view, _win = make_view(db)
        self.assertTrue(pump_until(lambda: "dev-one" in view._cards))
        card = view._cards["dev-one"]
        self.assertEqual(card.name_label.get_text(), "Rob’s Pixel 8")
        self.assertEqual(card.model_label.get_text(), "Pixel 8")
        self.assertEqual(card.status_label.get_text(), "Connected")
        self.assertEqual(card.last_sync_label.get_text(), "Last sync: 2 min ago")
        self.assertEqual(card.storage_label, "23.4 GB of 128 GB")
        self.assertFalse(card.auto_switch.get_active())
        self.assertTrue(card.lyrics_switch.get_active())
        self.assertEqual(card.summary_label.get_text(), "Entire library")
        self.assertTrue(card.sync_button.get_sensitive())

    def test_offline_device_disables_sync(self):
        old = time.time() - 900
        db = FakeDB([make_device(last_seen=old, last_sync=old)])
        view, _win = make_view(db)
        self.assertTrue(pump_until(lambda: "dev-one" in view._cards))
        card = view._cards["dev-one"]
        self.assertEqual(card.status_label.get_text(), "Offline")
        self.assertFalse(card.sync_button.get_sensitive())

    def test_selection_payload_persists_playlists_albums_and_artists(self):
        db = FakeDB([make_device(last_seen=time.time())])
        view, _win = make_view(db)
        self.assertTrue(pump_until(lambda: "dev-one" in view._cards))
        card = view._cards["dev-one"]

        card.set_mode("selected")
        card.playlists_list.toggle(11, True)
        card.albums_list.toggle(21, True)
        card.artists_list.toggle(31, True)
        card.flush_pending()

        payload = db.selections["dev-one"]
        self.assertEqual(
            payload,
            {
                "all_tracks": False,
                "playlist_ids": [11],
                "album_ids": [21],
                "artist_ids": [31],
            },
        )
        self.assertEqual(card.summary_label.get_text(), "1 playlist • 1 album • 1 artist")

        card.set_mode("all")
        card.flush_pending()
        self.assertEqual(db.selections["dev-one"]["all_tracks"], True)

    def test_device_flag_is_saved_to_settings(self):
        db = FakeDB([make_device(last_seen=time.time())])
        view, _win = make_view(db)
        self.assertTrue(pump_until(lambda: "dev-one" in view._cards))
        card = view._cards["dev-one"]
        card.auto_switch.set_active(True)
        card.art_switch.set_active(False)
        card.flush_pending()
        saved = db.devices[0]["settings"]
        self.assertTrue(saved.get("auto_sync"))
        self.assertFalse(saved.get("include_art"))

    def test_remove_cancel_keeps_device_and_remove_deletes_only_the_record(self):
        db = FakeDB([make_device(last_seen=time.time())])
        view, win = make_view(db)
        self.assertTrue(pump_until(lambda: "dev-one" in view._cards))

        view._on_remove_response(None, "cancel", "dev-one")
        self.assertEqual([d["id"] for d in db.devices], ["dev-one"])

        view._on_remove_response(None, "remove", "dev-one")
        self.assertEqual(db.deleted, ["dev-one"])
        self.assertEqual(db.devices, [])
        self.assertEqual(db.removed_tracks, 0)
        self.assertTrue(any("Removed" in message for message in win.toasts))
        self.assertTrue(pump_until(lambda: view.empty_state is not None))

    def test_estimate_uses_selected_files_on_a_worker(self):
        db = FakeDB([make_device(last_seen=time.time())])
        view, _win = make_view(db)
        self.assertTrue(pump_until(lambda: "dev-one" in view._cards))
        card = view._cards["dev-one"]
        self.assertTrue(
            pump_until(lambda: "0 files" in card.estimate_label.get_text())
        )
        self.assertIn("0 B", card.estimate_label.get_text())


class WindowWiringTest(unittest.TestCase):
    def test_devices_nav_sits_between_playlists_and_health(self):
        tags = [tag for tag, _label, _icon in window_module.NAV_ITEMS]
        self.assertIn("devices", tags)
        self.assertLess(tags.index("playlists"), tags.index("devices"))
        self.assertLess(tags.index("devices"), tags.index("health"))
        labels = {tag: label for tag, label, _icon in window_module.NAV_ITEMS}
        self.assertEqual(labels["devices"], "Devices")

    def test_window_route_and_sync_server_hooks_exist(self):
        cls = window_module.MusikaWindow
        for name in (
            "open_devices",
            "get_sync_server",
            "sync_server_running",
            "start_sync_server",
            "stop_sync_server",
            "ensure_sync_server",
        ):
            self.assertTrue(callable(getattr(cls, name, None)), name)

    def test_route_and_action_names_are_registered(self):
        import inspect

        source = inspect.getsource(window_module.MusikaWindow._install_actions)
        self.assertIn('"devices": self.open_devices', source)
        menu_source = inspect.getsource(window_module.MusikaWindow._build_sidebar)
        self.assertIn('win.devices', menu_source)
        factory_source = inspect.getsource(window_module.MusikaWindow._build_root_page)
        self.assertIn('"devices": lambda: DevicesView', factory_source)


if __name__ == "__main__":
    unittest.main()
