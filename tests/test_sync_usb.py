"""USB pairing plumbing: tunnel preparation, transport tagging and reconnect."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from musika.config import Config
from musika.sync import adb as usb
from musika import window as window_module
from musika.window import MusikaWindow


class FakeServer:
    def __init__(self, port: int) -> None:
        self.port = port
        self.running = True

    def start(self, *args, **kwargs):
        return ("0.0.0.0", self.port)


class FakeWindow:
    prepare_usb_tunnel = MusikaWindow.prepare_usb_tunnel
    stop_usb_tunnel = MusikaWindow.stop_usb_tunnel
    has_usb_paired_device = MusikaWindow.has_usb_paired_device
    usb_tunnel_active = MusikaWindow.usb_tunnel_active

    def __init__(self, devices=None, port=8765) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup = self.tmp.cleanup
        self.library = SimpleNamespace(config=Config(Path(self.tmp.name) / "config.json"))
        self._usb_tunnel = None
        self._usb_serial = ""
        self._usb_port = 0
        self.server = FakeServer(port)
        self.database = SimpleNamespace(sync_devices=lambda: list(devices or []))
        self.library.db = self.database

    def start_sync_server(self, host=None):
        self.server.bound_host = host
        return self.server

    def make_db(self):
        return self.database


class HasUsbDeviceTest(unittest.TestCase):
    def test_a_usb_tagged_device_counts(self):
        window = FakeWindow(
            [{"id": "dev_1", "settings": {"transport": "usb", "usb_port": 8765}}]
        )
        self.assertTrue(window.has_usb_paired_device())

    def test_plain_lan_pairings_do_not_count(self):
        window = FakeWindow(
            [{"id": "dev_1", "settings": {"name": "Pixel"}}, {"id": "dev_2"}]
        )
        self.assertFalse(window.has_usb_paired_device())

    def test_a_database_error_is_not_fatal(self):
        window = FakeWindow()

        def boom():
            raise RuntimeError("database is locked")

        window.database = SimpleNamespace(sync_devices=boom)
        window.library.db = window.database
        self.assertFalse(window.has_usb_paired_device())


class PrepareTunnelTest(unittest.TestCase):
    def setUp(self):
        self.window = FakeWindow()
        self.addCleanup(self.window.tmp.cleanup)

    def test_missing_adb_is_a_clear_error(self):
        with mock.patch.object(usb, "find_adb", return_value=None):
            with self.assertRaises(usb.AdbError) as caught:
                self.window.prepare_usb_tunnel()
        self.assertIn("platform-tools", str(caught.exception))

    def test_no_phone_plugged_in(self):
        with mock.patch.object(usb, "find_adb", return_value="/opt/adb"):
            with mock.patch.object(usb, "adb_devices", return_value=[]):
                with self.assertRaises(usb.AdbError):
                    self.window.prepare_usb_tunnel()

    def test_preferred_port_is_persisted_and_tunnelled(self):
        opened = {}

        class Tunnel:
            def __init__(self, adb, serial, port, runner=None):
                opened.update(adb=adb, serial=serial, port=port)

            def open(self):
                self.active = True
                opened["active"] = True
                return self

            def close(self):
                self.active = False
                opened["closed"] = True

        with mock.patch.object(usb, "find_adb", return_value="/opt/adb"):
            with mock.patch.object(
                usb,
                "adb_devices",
                return_value=[{"serial": "pixel", "state": "device"}],
            ):
                with mock.patch.object(usb, "free_port", return_value=8765):
                    with mock.patch.object(usb, "UsbTunnel", Tunnel):
                        server, serial, port = self.window.prepare_usb_tunnel()

        self.assertIs(server, self.window.server)
        self.assertEqual((serial, port), ("pixel", 8765))
        self.assertEqual(opened["serial"], "pixel")
        self.assertEqual(opened["port"], 8765)
        self.assertTrue(self.window.usb_tunnel_active())
        self.assertEqual(self.window.library.config.get("sync_port"), 8765)

        self.window.stop_usb_tunnel()
        self.assertTrue(opened.get("closed"))
        self.assertFalse(self.window.usb_tunnel_active())

    def test_an_already_running_server_port_wins(self):
        self.window.server = FakeServer(9001)
        opened = {}

        class Tunnel:
            def __init__(self, adb, serial, port, runner=None):
                opened["port"] = port

            def open(self):
                self.active = True
                return self

            def close(self):
                self.active = False

        with mock.patch.object(usb, "find_adb", return_value="/opt/adb"):
            with mock.patch.object(
                usb,
                "adb_devices",
                return_value=[{"serial": "pixel", "state": "device"}],
            ):
                with mock.patch.object(usb, "free_port", return_value=8765):
                    with mock.patch.object(usb, "UsbTunnel", Tunnel):
                        _server, _serial, port = self.window.prepare_usb_tunnel()

        self.assertEqual(port, 9001)
        self.assertEqual(opened["port"], 9001)


if __name__ == "__main__":
    unittest.main()


class LaunchTunnelTest(unittest.TestCase):
    """A paired phone gets a tunnel attempt on launch, before any LAN server."""

    def make_stub(self, devices, *, opt_in=False):
        calls = []
        stub = SimpleNamespace(
            _sync_launch_attempted=False,
            _quitting=False,
            library=SimpleNamespace(
                config={"sync_start_on_launch": opt_in},
                db=SimpleNamespace(sync_devices=lambda: list(devices)),
            ),
        )
        stub.usb_pairing_async = lambda cb, **options: calls.append(("usb", options))
        stub.start_sync_server_async = lambda cb=None: calls.append(("lan", cb))
        stub._on_launch_usb_ready = lambda *_a: None
        stub._on_launch_sync_ready = lambda *_a: None
        stub.sync_start_on_launch_wanted = lambda: window_module.should_start_sync_on_launch(
            stub.library.config, len(stub.library.db.sync_devices())
        )
        return stub, calls

    def test_a_paired_phone_tries_the_cable_first(self):
        stub, calls = self.make_stub([{"id": "dev_1"}])
        MusikaWindow._maybe_start_sync_on_launch(stub)
        self.assertEqual([call[0] for call in calls], ["usb"])

    def test_the_launch_tunnel_keeps_the_server_off_the_lan(self):
        stub, calls = self.make_stub([{"id": "dev_1"}])
        MusikaWindow._maybe_start_sync_on_launch(stub)
        self.assertTrue(calls[0][1].get("loopback_only"))

    def test_the_launch_tunnel_uses_the_lan_server_when_opted_in(self):
        stub, calls = self.make_stub([{"id": "dev_1"}], opt_in=True)
        MusikaWindow._maybe_start_sync_on_launch(stub)
        self.assertFalse(calls[0][1].get("loopback_only"))

    def test_no_devices_means_no_tunnel(self):
        stub, calls = self.make_stub([])
        MusikaWindow._maybe_start_sync_on_launch(stub)
        self.assertEqual(calls, [])

    def test_a_failed_tunnel_falls_back_to_the_lan_server_when_opted_in(self):
        stub, calls = self.make_stub([{"id": "dev_1"}], opt_in=True)
        MusikaWindow._on_launch_usb_ready(stub, None, "", 0, "No phone is connected")
        self.assertEqual([call[0] for call in calls], ["lan"])

    def test_a_failed_tunnel_stays_quiet_when_not_opted_in(self):
        stub, calls = self.make_stub([{"id": "dev_1"}], opt_in=False)
        MusikaWindow._on_launch_usb_ready(stub, None, "", 0, "No phone is connected")
        self.assertEqual(calls, [])
