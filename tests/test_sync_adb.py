"""USB transport helpers: adb discovery, device choice and the reverse tunnel."""

from __future__ import annotations

import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

from musika.sync import adb as usb


def completed(cmd, *, code=0, out="", err=""):
    return subprocess.CompletedProcess(list(cmd), code, out, err)


class ParseDevicesTest(unittest.TestCase):
    def test_parses_serials_states_and_model_attributes(self):
        rows = usb.parse_devices(
            "List of devices attached\n"
            "48111FDKD00004          device usb:1-2 product:comet_beta "
            "model:Pixel_9_Pro_Fold device:comet transport_id:4\n"
            "\n"
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["serial"], "48111FDKD00004")
        self.assertEqual(rows[0]["state"], "device")
        self.assertEqual(rows[0]["model"], "Pixel_9_Pro_Fold")
        self.assertEqual(rows[0]["product"], "comet_beta")

    def test_ignores_warnings_before_the_header(self):
        rows = usb.parse_devices(
            "adb server version (41) doesn't match this client (39); killing...\n"
            "* daemon started successfully\n"
            "List of devices attached\n"
            "emulator-5554\tdevice\n"
        )
        self.assertEqual([row["serial"] for row in rows], ["emulator-5554"])

    def test_empty_output_is_no_devices(self):
        self.assertEqual(usb.parse_devices(""), [])
        self.assertEqual(usb.parse_devices("List of devices attached\n"), [])

    def test_unauthorised_device_is_kept_with_its_state(self):
        rows = usb.parse_devices("List of devices attached\nabc123\tunauthorized\n")
        self.assertEqual(rows[0]["state"], "unauthorized")


class ChooseDeviceTest(unittest.TestCase):
    def test_one_ready_phone(self):
        row = usb.choose_device([{"serial": "abc", "state": "device"}])
        self.assertEqual(row["serial"], "abc")

    def test_no_phone(self):
        with self.assertRaises(usb.AdbError) as caught:
            usb.choose_device([])
        self.assertIn("No phone", str(caught.exception))

    def test_unauthorised_phone_has_its_own_message(self):
        with self.assertRaises(usb.AdbError) as caught:
            usb.choose_device([{"serial": "abc", "state": "unauthorized"}])
        self.assertIn("USB debugging", str(caught.exception))

    def test_two_ready_phones_names_them(self):
        with self.assertRaises(usb.AdbError) as caught:
            usb.choose_device(
                [
                    {"serial": "one", "state": "device"},
                    {"serial": "two", "state": "device"},
                ]
            )
        self.assertIn("one", str(caught.exception))
        self.assertIn("two", str(caught.exception))

    def test_offline_devices_do_not_count(self):
        with self.assertRaises(usb.AdbError):
            usb.choose_device([{"serial": "abc", "state": "offline"}])


class FindAdbTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def make_adb(self, relative="platform-tools/adb"):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n")
        path.chmod(0o755)
        return path

    def test_configured_path_wins(self):
        path = self.make_adb()
        found = usb.find_adb({"adb_path": str(path)}, env={}, which=lambda _n: None)
        self.assertEqual(found, str(path))

    def test_missing_configured_path_is_not_silently_replaced(self):
        self.assertIsNone(
            usb.find_adb({"adb_path": "/nope/adb"}, env={}, which=lambda _n: "/usr/bin/adb")
        )

    def test_android_home_and_sdk_root(self):
        path = self.make_adb()
        found = usb.find_adb(
            None,
            env={"ANDROID_HOME": str(self.root)},
            which=lambda _n: None,
        )
        self.assertEqual(found, str(path))

    def test_musika_adb_override(self):
        path = self.make_adb()
        found = usb.find_adb(
            None,
            env={"MUSIKA_ADB": str(path)},
            which=lambda _n: None,
        )
        self.assertEqual(found, str(path))

    def test_falls_back_to_path(self):
        found = usb.find_adb(None, env={"HOME": str(self.root)}, which=lambda _n: "/usr/bin/adb")
        self.assertEqual(found, "/usr/bin/adb")

    def test_nothing_anywhere(self):
        self.assertIsNone(usb.find_adb(None, env={"HOME": str(self.root)}, which=lambda _n: None))


class PortTest(unittest.TestCase):
    def test_preferred_port_when_free(self):
        sock = socket.socket()
        sock.bind(("", 0))
        port = sock.getsockname()[1]
        sock.close()
        self.assertEqual(usb.free_port(port), port)

    def test_busy_port_falls_back_to_another(self):
        sock = socket.socket()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("", 0))
        sock.listen(1)
        busy = sock.getsockname()[1]
        try:
            chosen = usb.free_port(busy)
            self.assertNotEqual(chosen, busy)
            self.assertGreater(chosen, 0)
        finally:
            sock.close()

    def test_zero_preferred_chooses_a_port(self):
        self.assertGreater(usb.free_port(0), 0)


class UsbTunnelTest(unittest.TestCase):
    def setUp(self):
        self.calls = []

    def runner(self, code=0, out="", err=""):
        def run(cmd):
            self.calls.append(list(cmd))
            return completed(cmd, code=code, out=out, err=err)

        return run

    def test_open_and_close_use_the_same_port_on_both_ends(self):
        tunnel = usb.UsbTunnel("/opt/adb", "serial1", 8765, runner=self.runner())
        tunnel.open()
        self.assertTrue(tunnel.active)
        tunnel.close()
        self.assertFalse(tunnel.active)
        self.assertEqual(
            self.calls,
            [
                ["/opt/adb", "-s", "serial1", "reverse", "tcp:8765", "tcp:8765"],
                [
                    "/opt/adb",
                    "-s",
                    "serial1",
                    "reverse",
                    "--remove",
                    "tcp:8765",
                ],
            ],
        )

    def test_close_is_idempotent(self):
        tunnel = usb.UsbTunnel("/opt/adb", "serial1", 8765, runner=self.runner())
        tunnel.close()
        self.assertEqual(self.calls, [])

    def test_failure_raises_adb_error_with_clean_stderr(self):
        tunnel = usb.UsbTunnel(
            "/opt/adb",
            "serial1",
            8765,
            runner=self.runner(code=1, err="adb: error: more than one device\n"),
        )
        with self.assertRaises(usb.AdbError) as caught:
            tunnel.open()
        self.assertEqual(str(caught.exception), "error: more than one device")
        self.assertFalse(tunnel.active)

    def test_a_failed_remove_does_not_mask_the_close(self):
        def runner(cmd):
            self.calls.append(list(cmd))
            return completed(cmd, code=1, err="adb: device not found")

        tunnel = usb.UsbTunnel("/opt/adb", "gone", 8765, runner=runner)
        tunnel.active = True
        tunnel.close()
        self.assertFalse(tunnel.active)

    def test_context_manager(self):
        with usb.UsbTunnel("/opt/adb", "serial1", 9000, runner=self.runner()) as tunnel:
            self.assertTrue(tunnel.active)
        self.assertFalse(tunnel.active)
        self.assertEqual(len(self.calls), 2)


class AdbDevicesTest(unittest.TestCase):
    def test_runs_devices_l_and_parses(self):
        calls = []

        def runner(cmd):
            calls.append(list(cmd))
            return completed(cmd, out="List of devices attached\nabc\tdevice\n")

        rows = usb.adb_devices("/opt/adb", runner=runner)
        self.assertEqual(calls[0], ["/opt/adb", "devices", "-l"])
        self.assertEqual(rows[0]["serial"], "abc")


if __name__ == "__main__":
    unittest.main()
