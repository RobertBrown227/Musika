"""Sync preferences and desktop server lifecycle.

The preference group is built without a real library or window: a small
``SimpleNamespace`` pair supplies the config and a fake server. GTK is
initialised under Xvfb like the other widget tests.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk

from musika import window as window_module
from musika.config import Config
from musika.sync.pairing import current_pair_code, new_pair_code
from musika.widgets.preferences import (
    PreferencesDialog,
    sync_status_text,
    validate_sync_port,
)


def setUpModule() -> None:
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        try:
            Gtk.init()
        except Exception:
            pass


def labels_in(widget) -> list[str]:
    texts: list[str] = []
    child = widget.get_first_child() if hasattr(widget, "get_first_child") else None
    if isinstance(widget, Gtk.Label):
        texts.append(widget.get_text())
    while child is not None:
        texts.extend(labels_in(child))
        child = child.get_next_sibling()
    return texts


class FakeServer:
    def __init__(self, running: bool = False, address=("0.0.0.0", 8731)) -> None:
        self.running = running
        self.address = address
        self.port = address[1] if address else 0
        self.starts = 0
        self.stops = 0

    def start(self, host: str = "0.0.0.0", port: int = 0):
        self.starts += 1
        self.last_host = host
        self.last_port = port
        self.running = True
        return (host, port or 8731)

    def stop(self) -> None:
        self.stops += 1
        self.running = False


class FakeDB:
    def __init__(self, devices=()) -> None:
        self.devices = [dict(device) for device in devices]

    def sync_devices(self):
        return [dict(device) for device in self.devices]


class FakeWindow:
    def __init__(self, server=None, devices=()) -> None:
        self._sync_server = server
        self.library = SimpleNamespace(db=FakeDB(devices))
        self.toasts: list[str] = []
        self.start_called = 0
        self.stop_called = 0

    def toast(self, message: str) -> None:
        self.toasts.append(message)

    def sync_server_running(self) -> bool:
        return bool(self._sync_server is not None and self._sync_server.running)

    def get_sync_server(self):
        return self._sync_server

    def start_sync_server_async(self, on_ready=None):
        self.start_called += 1
        if self._sync_server is not None:
            self._sync_server.start()
        if on_ready is not None:
            on_ready(self._sync_server, None)

    def stop_sync_server_async(self, on_done=None):
        self.stop_called += 1
        if self._sync_server is not None:
            self._sync_server.stop()
        if on_done is not None:
            on_done()


def make_prefs(server=None, devices=(), config_values=None):
    tmp = tempfile.TemporaryDirectory()
    config = Config(Path(tmp.name) / "config.json")
    for key, value in (config_values or {}).items():
        config.set(key, value)
    win = FakeWindow(server, devices)
    prefs = PreferencesDialog.__new__(PreferencesDialog)
    prefs.win = win
    prefs.library = win.library
    prefs.config = config
    prefs._syncing_sync_port = False
    group = prefs._sync_group()
    return prefs, win, config, tmp, group


class ConfigDefaultsTest(unittest.TestCase):
    def test_sync_defaults_and_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            config = Config(path)
            self.assertFalse(config.get("sync_start_on_launch"))
            self.assertTrue(config.get("sync_allow_pairing"))
            self.assertEqual(config.get("sync_port"), 0)

            config.set("sync_start_on_launch", True)
            config.set("sync_allow_pairing", False)
            config.set("sync_port", 8731)

            reloaded = Config(path)
            self.assertTrue(reloaded.get("sync_start_on_launch"))
            self.assertFalse(reloaded.get("sync_allow_pairing"))
            self.assertEqual(reloaded.get("sync_port"), 8731)


class PortValidationTest(unittest.TestCase):
    def test_valid_ports(self):
        for value in (0, 1024, 8080, 65535, "0", "8731"):
            self.assertEqual(validate_sync_port(value), int(value))

    def test_invalid_ports(self):
        for value in (-1, 1, 80, 1023, 65536, "not-a-port", None):
            with self.assertRaises(ValueError, msg=repr(value)):
                validate_sync_port(value)

    def test_configured_port_falls_back_to_random(self):
        self.assertEqual(
            window_module.configured_sync_port({"sync_port": 8731}), 8731
        )
        for value in (1, 80, 65536, "bad", None):
            self.assertEqual(
                window_module.configured_sync_port({"sync_port": value}), 0,
                msg=repr(value),
            )


class LaunchDecisionTest(unittest.TestCase):
    def test_only_starts_when_enabled_and_a_device_exists(self):
        enabled = {"sync_start_on_launch": True}
        disabled = {"sync_start_on_launch": False}
        self.assertFalse(window_module.should_start_sync_on_launch(enabled, 0))
        self.assertFalse(window_module.should_start_sync_on_launch(disabled, 3))
        self.assertTrue(window_module.should_start_sync_on_launch(enabled, 1))
        self.assertTrue(window_module.should_start_sync_on_launch({}, 0) is False)

    def make_stub(self, enabled: bool, devices=()):
        config = {"sync_start_on_launch": enabled, "sync_port": 8731}
        stub = SimpleNamespace(
            library=SimpleNamespace(config=config, db=FakeDB(devices)),
            _sync_launch_attempted=False,
            _quitting=False,
            starts=0,
        )

        def start_async(on_ready=None):
            stub.starts += 1

        stub.start_sync_server_async = start_async
        stub._on_launch_sync_ready = lambda _server, _error: None
        return stub, config

    def test_idle_launch_starts_once_after_a_pairing_exists(self):
        stub, _config = self.make_stub(True, ({"id": "dev-one"},))
        window_module.MusikaWindow._maybe_start_sync_on_launch(stub)
        self.assertEqual(stub.starts, 1)
        # A second realise/map signal must not start a second server.
        window_module.MusikaWindow._maybe_start_sync_on_launch(stub)
        self.assertEqual(stub.starts, 1)

    def test_idle_launch_does_nothing_without_opt_in_or_devices(self):
        for enabled, devices in ((False, ({"id": "dev-one"},)), (True, ())):
            stub, _config = self.make_stub(enabled, devices)
            window_module.MusikaWindow._maybe_start_sync_on_launch(stub)
            self.assertEqual(stub.starts, 0, msg=f"{enabled} {devices}")

    def test_start_uses_the_configured_port(self):
        server = FakeServer()
        stub = SimpleNamespace(
            library=SimpleNamespace(config={"sync_port": 8731}),
            _sync_server=server,
        )
        stub.get_sync_server = lambda: server
        stub._warm_sync_hashes = lambda: None
        window_module.MusikaWindow.start_sync_server(stub)
        self.assertEqual(server.last_port, 8731)
        self.assertEqual(server.starts, 1)


class SyncGroupTest(unittest.TestCase):
    def test_defaults_and_stopped_status(self):
        prefs, _win, config, tmp, group = make_prefs()
        self.addCleanup(tmp.cleanup)
        self.assertFalse(prefs._sync_start_on_launch.get_active())
        self.assertTrue(prefs._sync_allow_pairing.get_active())
        self.assertEqual(prefs._sync_port_row.get_value(), 0)
        self.assertEqual(prefs._sync_status_label.get_text(), "Stopped")
        self.assertTrue(prefs._sync_start_button.get_sensitive())
        self.assertFalse(prefs._sync_stop_button.get_sensitive())
        texts = " ".join(labels_in(group))
        self.assertIn("Local sync server", texts)
        self.assertIn("Allow new pairing", texts)
        # The trusted-network hint is part of the group description.
        self.assertIn("never expose this port", group.get_description())

    def test_running_status_and_button_state(self):
        server = FakeServer(running=True, address=("192.168.1.20", 8731))
        prefs, _win, _config, tmp, _group = make_prefs(server=server)
        self.addCleanup(tmp.cleanup)
        self.assertEqual(
            prefs._sync_status_label.get_text(), "Running on 192.168.1.20:8731"
        )
        self.assertFalse(prefs._sync_start_button.get_sensitive())
        self.assertTrue(prefs._sync_stop_button.get_sensitive())

    def test_status_text(self):
        self.assertEqual(sync_status_text(None), "Stopped")
        self.assertEqual(sync_status_text(FakeServer(False)), "Stopped")
        self.assertEqual(
            sync_status_text(FakeServer(True, ("127.0.0.1", 9000))),
            "Running on 127.0.0.1:9000",
        )

    def test_port_persists_and_rejects_privileged_port(self):
        prefs, _win, config, tmp, _group = make_prefs(
            config_values={"sync_port": 8731}
        )
        self.addCleanup(tmp.cleanup)
        self.assertEqual(prefs._sync_port_row.get_value(), 8731)

        prefs._sync_port_row.set_value(9000)
        self.assertEqual(config.get("sync_port"), 9000)

        prefs._sync_port_row.set_value(80)
        self.assertEqual(config.get("sync_port"), 9000)
        self.assertTrue(prefs._sync_port_row.has_css_class("error"))

    def test_switches_persist(self):
        prefs, _win, config, tmp, _group = make_prefs(
            devices=({"id": "dev-one"},)
        )
        self.addCleanup(tmp.cleanup)
        prefs._sync_start_on_launch.set_active(True)
        prefs._sync_allow_pairing.set_active(False)
        self.assertTrue(config.get("sync_start_on_launch"))
        self.assertFalse(config.get("sync_allow_pairing"))

    def test_start_and_stop_buttons_marshal_through_the_window(self):
        server = FakeServer()
        prefs, win, _config, tmp, _group = make_prefs(server=server)
        self.addCleanup(tmp.cleanup)
        prefs._on_sync_start()
        self.assertEqual(win.start_called, 1)
        prefs.refresh_sync_status()
        self.assertEqual(prefs._sync_status_label.get_text(), "Running on 0.0.0.0:8731")

        prefs._on_sync_stop()
        self.assertEqual(win.stop_called, 1)
        self.assertFalse(server.running)


class PairingGuardTest(unittest.TestCase):
    def make_stub(self, allow: bool):
        server = FakeServer()
        stub = SimpleNamespace(
            library=SimpleNamespace(
                config={"sync_allow_pairing": allow, "sync_port": 0}
            ),
            _sync_server=server,
            started=0,
            toasts=[],
        )

        def start_async(on_ready=None):
            stub.started += 1
            if on_ready is not None:
                on_ready(server, None)

        stub.sync_allow_pairing = lambda: allow
        stub.start_sync_server_async = start_async
        stub.toast = stub.toasts.append

        def server_ready(on_ready, server, error):
            if on_ready is not None:
                on_ready(server, error)
            return False

        stub._sync_server_ready = server_ready
        return stub, server

    def test_pairing_off_refuses_before_opening_a_dialog(self):
        stub, _server = self.make_stub(allow=False)
        results = []
        window_module.MusikaWindow.ensure_sync_server(
            stub, lambda server, error: results.append((server, error))
        )
        self.assertEqual(stub.started, 0)
        self.assertEqual(len(results), 1)
        self.assertIsNone(results[0][0])
        self.assertIn("pairing is turned off", results[0][1])

    def test_pairing_on_starts_the_server(self):
        stub, _server = self.make_stub(allow=True)
        results = []
        window_module.MusikaWindow.ensure_sync_server(
            stub, lambda server, error: results.append((server, error))
        )
        self.assertEqual(stub.started, 1)
        self.assertEqual(len(results), 1)
        self.assertIsNone(results[0][1])


class StopIdempotenceTest(unittest.TestCase):
    def test_stop_on_close_runs_once(self):
        server = FakeServer(running=True)
        stub = SimpleNamespace(_sync_server=server)
        window_module.MusikaWindow.stop_sync_server(stub)
        window_module.MusikaWindow.stop_sync_server(stub)
        self.assertEqual(server.stops, 1)
        self.assertFalse(server.running)

    def test_stop_without_a_server_is_a_no_op(self):
        stub = SimpleNamespace(_sync_server=None)
        window_module.MusikaWindow.stop_sync_server(stub)


if __name__ == "__main__":
    unittest.main()
