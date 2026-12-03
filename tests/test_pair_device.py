"""Pairing dialog: QR payload, countdown, address choice and one-shot pairing.

The pure helpers are tested without a display; the dialog is constructed under
Xvfb like the other widget tests. No server binds a port and no real network
interface is used.
"""

from __future__ import annotations

import os
import socket
import struct
import time
import unittest
from unittest import mock

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import GLib, Gtk

from musika.sync.pairing import PairCode, pair_uri
from musika.widgets import pair_device
from musika.widgets.pair_device import (
    PairDeviceDialog,
    PairingSession,
    countdown_state,
    countdown_text,
    format_remaining,
    lan_address,
    qr_png,
    server_host,
)


def setUpModule() -> None:
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        try:
            Gtk.init()
        except Exception:
            pass


class FakeServer:
    """Small stand-in for SyncServer; start() flips running without a socket."""

    def __init__(self, running: bool = True, port: int = 8731) -> None:
        self.running = running
        self.address = ("127.0.0.1", port) if running else None
        self.port = port
        self.name = "Studio Mac"
        self.started = 0

    def start(self):
        self.started += 1
        self.running = True
        self.address = ("0.0.0.0", self.port)
        return self.address


class FakeDB:
    def __init__(self, devices=()) -> None:
        self.devices = list(devices)
        self.calls = 0

    def sync_devices(self):
        self.calls += 1
        return list(self.devices)


def png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def pump_until(predicate, timeout: float = 3.0) -> bool:
    context = GLib.MainContext.default()
    deadline = time.time() + timeout
    while time.time() < deadline:
        while context.pending():
            context.iteration(False)
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


class QrPayloadTest(unittest.TestCase):
    def test_session_builds_protocol_uri(self):
        session = PairingSession("192.168.1.20", 8731, name="Studio Mac")
        payload = session.payload
        self.assertEqual(payload["v"], 1)
        self.assertEqual(payload["url"], "http://192.168.1.20:8731")
        self.assertRegex(payload["code"], r"^[A-Z2-9]{4}-[A-Z2-9]{4}$")
        self.assertEqual(payload["name"], "Studio Mac")
        self.assertTrue(session.uri.startswith("musika://pair?v=1&"))
        self.assertEqual(session.uri, pair_uri(payload))
        self.assertIn("code=" + payload["code"], session.uri)
        self.assertEqual(session.fallback_url, payload["url"])
        self.assertEqual(session.code_text, payload["code"])

    def test_refresh_replaces_code(self):
        session = PairingSession("10.0.0.5", 9000)
        first = session.code_text
        session.refresh()
        self.assertNotEqual(session.code_text, first)
        self.assertIn(session.code_text, session.uri)

    def test_qr_png_is_square_and_about_target(self):
        session = PairingSession("10.0.0.5", 9000)
        data = qr_png(session.uri, size=240)
        width, height = png_size(data)
        self.assertEqual(width, height)
        self.assertGreaterEqual(width, 200)
        self.assertLessEqual(width, 320)

    def test_qr_texture_matches_png(self):
        data = qr_png("musika://pair?v=1", size=240)
        texture = pair_device.qr_texture("musika://pair?v=1")
        self.assertGreater(texture.get_width(), 0)
        self.assertEqual(texture.get_width(), png_size(data)[0])


class CountdownTest(unittest.TestCase):
    def test_format_remaining(self):
        self.assertEqual(format_remaining(120), "2:00")
        self.assertEqual(format_remaining(119.2), "2:00")
        self.assertEqual(format_remaining(61), "1:01")
        self.assertEqual(format_remaining(0), "0:00")
        self.assertEqual(format_remaining(-4), "0:00")

    def test_state_and_text(self):
        self.assertEqual(countdown_state(0.5), "live")
        self.assertEqual(countdown_state(0), "expired")
        self.assertEqual(countdown_state(-1), "expired")
        self.assertEqual(countdown_text(30), "Code expires in 0:30")
        self.assertEqual(countdown_text(0), "This code has expired")

    def test_session_remaining(self):
        session = PairingSession("10.0.0.5", 9000)
        now = session.code.expires_at - 30
        self.assertAlmostEqual(session.remaining(now), 30.0)
        self.assertFalse(session.expired(now))
        self.assertTrue(session.expired(session.code.expires_at + 1))


class AddressTest(unittest.TestCase):
    class FakeSocket:
        def __init__(self, address, error=None):
            self.address = address
            self.error = error
            self.closed = False

        def connect(self, _target):
            if self.error:
                raise self.error

        def getsockname(self):
            return (self.address, 54321)

        def close(self):
            self.closed = True

    def test_uses_udp_source_address(self):
        sock = self.FakeSocket("192.168.0.42")
        self.assertEqual(lan_address(lambda *a: sock), "192.168.0.42")
        self.assertTrue(sock.closed)

    def test_falls_back_to_hostname_lookup(self):
        sock = self.FakeSocket("127.0.0.1")
        with mock.patch("socket.gethostbyname", return_value="10.1.2.3"):
            self.assertEqual(lan_address(lambda *a: sock), "10.1.2.3")

    def test_falls_back_to_loopback(self):
        def broken(*_args):
            raise OSError("no network")

        with mock.patch("socket.gethostbyname", side_effect=socket.error("no dns")):
            self.assertEqual(lan_address(broken), "127.0.0.1")

    def test_server_host_prefers_bound_address(self):
        self.assertEqual(server_host(("192.168.1.20", 8731)), "192.168.1.20")
        with mock.patch.object(pair_device, "lan_address", return_value="10.0.0.7"):
            self.assertEqual(server_host(("0.0.0.0", 8731)), "10.0.0.7")
            self.assertEqual(server_host(None), "10.0.0.7")


class ObserveTest(unittest.TestCase):
    def test_new_device_reported_once(self):
        session = PairingSession("10.0.0.5", 9000, baseline=["old"])
        self.assertIsNone(session.observe([{"id": "old", "name": "Old"}]))
        self.assertIsNone(session.observe([{"id": "old"}]))
        device = {"id": "new", "name": "Pixel"}
        self.assertEqual(session.observe([device, {"id": "old"}])["id"], "new")
        self.assertIsNone(session.observe([device, {"id": "another"}]))
        self.assertEqual(session.paired_id, "new")

    def test_ignores_unusable_rows(self):
        session = PairingSession("10.0.0.5", 9000)
        self.assertIsNone(session.observe([None, {}, {"id": ""}]))
        self.assertIsNone(session.observe("not a list"))


class DialogTest(unittest.TestCase):
    def make(self, *, running=True, devices=(), on_paired=None):
        dialog = PairDeviceDialog(
            FakeServer(running=running), FakeDB(devices), on_paired=on_paired
        )
        self.addCleanup(dialog._on_closed)
        return dialog

    def test_server_down_shows_error_state(self):
        dialog = self.make(running=False)
        self.assertEqual(dialog._stack.get_visible_child_name(), "error")
        self.assertEqual(dialog._error_page.get_title(), "Sync server is not running")
        self.assertEqual(dialog._start_button.get_label(), "Start sync server")
        self.assertIsNone(dialog._session)

    def test_starting_server_switches_to_qr(self):
        dialog = self.make(running=False)
        dialog._start_server()
        self.assertTrue(
            pump_until(lambda: dialog._stack.get_visible_child_name() == "pair"),
            "dialog did not switch to the QR page",
        )
        self.assertIsNotNone(dialog._session)
        self.assertIsNotNone(dialog._qr_picture.get_paintable())
        self.assertTrue(dialog._code_label.get_text())
        self.assertIn("http://", dialog._url_label.get_text())

    def test_dialog_shows_fallback_url_and_code(self):
        dialog = self.make()
        self.assertEqual(dialog._stack.get_visible_child_name(), "pair")
        session = dialog._session
        self.assertIn(f":{dialog.server.port}", dialog._url_label.get_text())
        self.assertEqual(dialog._code_label.get_text(), session.code_text)
        self.assertTrue(dialog._copy_button.get_tooltip_text())

    def test_on_paired_fires_once_for_new_device(self):
        old = {"id": "old", "name": "Old phone"}
        seen: list[dict] = []
        dialog = self.make(devices=[old], on_paired=seen.append)
        dialog._poll()
        self.assertEqual(seen, [])

        new = {"id": "new", "name": "Pixel 8"}
        dialog.database.devices.insert(0, new)
        with mock.patch.object(dialog, "close") as close:
            self.assertEqual(dialog._poll(), GLib.SOURCE_REMOVE)
            dialog._poll()
        self.assertEqual([d["id"] for d in seen], ["new"])
        self.assertEqual(close.call_count, 1)
        self.assertTrue(dialog._paired)

    def test_expiry_greys_qr_and_new_code_restores_it(self):
        dialog = self.make()
        session = dialog._session
        first = session.code_text
        session.code = PairCode(
            code=session.code_text,
            expires_at=time.time() - 1,
            payload=session.payload,
        )
        dialog._update_countdown()
        self.assertTrue(dialog._expired)
        self.assertTrue(dialog._new_button.get_visible())
        self.assertEqual(dialog._countdown_label.get_text(), "This code has expired")
        self.assertTrue(dialog._qr_frame.has_css_class("pair-qr-expired"))

        dialog._new_code()
        self.assertFalse(dialog._expired)
        self.assertFalse(dialog._new_button.get_visible())
        self.assertNotEqual(dialog._session.code_text, first)
        self.assertFalse(dialog._qr_frame.has_css_class("pair-qr-expired"))

    def test_close_clears_timers(self):
        dialog = self.make()
        self.assertTrue(dialog._countdown_source)
        self.assertTrue(dialog._poll_source)
        dialog._on_closed()
        self.assertEqual(dialog._countdown_source, 0)
        self.assertEqual(dialog._poll_source, 0)
        self.assertIsNone(dialog._session)


if __name__ == "__main__":
    unittest.main()
