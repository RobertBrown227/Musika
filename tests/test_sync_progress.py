"""Sync progress widget: labels, fraction, bytes, cancel and results.

The GTK tree is built under Xvfb like the other widget tests. A fake clock
drives elapsed time without sleeping, and no real network or database is used.
"""

from __future__ import annotations

import os
import time
import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gtk

from musika.widgets.sync_progress import (
    ProgressCoalescer,
    SyncProgressView,
    format_bytes,
    format_duration,
    progress_fraction,
    relative_file,
    stage_title,
    summary_text,
)


def setUpModule() -> None:
    if os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        try:
            Gtk.init()
        except Exception:
            pass


class FormatterTest(unittest.TestCase):
    def test_bytes_and_duration(self):
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(1536), "1.5 KB")
        self.assertEqual(format_bytes(2_000_000), "2.0 MB")
        self.assertEqual(format_duration(0), "0:00")
        self.assertEqual(format_duration(65), "1:05")
        self.assertEqual(format_duration(3661), "1:01:01")

    def test_progress_fraction_is_clamped(self):
        self.assertEqual(progress_fraction({"files_done": 5, "files_total": 10}), 0.5)
        self.assertEqual(progress_fraction({"files_done": 0, "files_total": 0}), 0.0)
        self.assertEqual(progress_fraction({"files_done": 30, "files_total": 10}), 1.0)
        self.assertEqual(progress_fraction({}), 0.0)

    def test_relative_file_and_stage_title(self):
        self.assertEqual(
            relative_file("/music/Artist/Album/song.mp3", "/music"),
            "Artist/Album/song.mp3",
        )
        self.assertEqual(relative_file("/elsewhere/song.mp3", "/music"), "song.mp3")
        self.assertEqual(relative_file("", "/music"), "")
        self.assertEqual(stage_title("hashing"), "Checking files")
        self.assertEqual(stage_title("transfer"), "Transferring")
        self.assertEqual(stage_title("merge"), "Merging curation")
        self.assertEqual(stage_title("done"), "Sync complete")

    def test_summary_text_includes_counts_and_bytes(self):
        text = summary_text(
            {
                "counts": {"add": 3, "remove": 1, "noop": 5, "conflict": 1},
                "bytes_sent": 2048,
            }
        )
        self.assertIn("3 added", text)
        self.assertIn("1 removed", text)
        self.assertIn("5 unchanged", text)
        self.assertIn("1 conflict", text)
        self.assertIn("2.0 KB", text)
        self.assertEqual(summary_text({"tracks": 2, "bytes": 1000}), "2 files • 1.0 KB")


class CoalescerTest(unittest.TestCase):
    def test_offers_are_throttled_and_latest_wins(self):
        now = [100.0]
        coalescer = ProgressCoalescer(interval=0.1, clock=lambda: now[0])
        self.assertTrue(coalescer.offer({"files_done": 1}))
        self.assertFalse(coalescer.offer({"files_done": 2}))
        now[0] += 0.05
        self.assertFalse(coalescer.offer({"files_done": 3}))
        self.assertEqual(coalescer.take(), {"files_done": 3})
        self.assertIsNone(coalescer.take())
        now[0] += 0.2
        self.assertTrue(coalescer.offer({"files_done": 4}))

    def test_clear_forgets_pending(self):
        coalescer = ProgressCoalescer(clock=lambda: 0.0)
        coalescer.offer({"stage": "hashing"})
        coalescer.clear()
        self.assertIsNone(coalescer.take())


class ProgressViewTest(unittest.TestCase):
    def make_view(self, now=None):
        now = now or [0.0]
        view = SyncProgressView(clock=lambda: now[0])
        view._now = now
        return view

    def test_reset_renders_idle_widget(self):
        view = self.make_view()
        view.reset()
        self.assertTrue(view.get_visible())
        self.assertEqual(view.stage_label.get_text(), "Preparing…")
        self.assertEqual(view.files_label.get_text(), "0 of 0 files")
        self.assertEqual(view.bytes_label.get_text(), "0 B transferred")
        self.assertEqual(view.bar.get_fraction(), 0.0)
        self.assertTrue(view.cancel_button.get_visible())
        view.stop_ticker()

    def test_update_shows_fraction_counts_file_and_elapsed(self):
        view = self.make_view()
        view.set_root("/music")
        view.reset()
        view.set_totals(bytes_total=3000)
        view._now[0] = 65.0
        view.update_from_main(
            {
                "stage": "transfer",
                "files_done": 5,
                "files_total": 10,
                "bytes_sent": 1500,
                "current": "/music/Artist/Album/song.mp3",
            }
        )
        self.assertEqual(view.stage_label.get_text(), "Transferring")
        self.assertEqual(view.bar.get_fraction(), 0.5)
        self.assertEqual(view.files_label.get_text(), "5 of 10 files")
        self.assertEqual(view.bytes_label.get_text(), "1.5 KB of 3.0 KB")
        self.assertEqual(view.current_label.get_text(), "Artist/Album/song.mp3")
        self.assertTrue(view.current_label.get_visible())
        self.assertEqual(view.elapsed_label.get_text(), "1:05")
        view.stop_ticker()

    def test_cancel_button_fires_callback_once(self):
        calls = []
        view = SyncProgressView(on_cancel=lambda: calls.append(1))
        view.reset()
        view.cancel_button.emit("clicked")
        self.assertEqual(calls, [1])
        self.assertEqual(view.stage_label.get_text(), "Cancelling…")
        self.assertFalse(view.cancel_button.get_sensitive())
        view.stop_ticker()

    def test_success_result_renders_report(self):
        view = self.make_view()
        view.reset()
        view._now[0] = 12.0
        view.set_result(
            {
                "status": "ok",
                "counts": {"add": 3, "remove": 1, "noop": 5, "conflict": 1},
                "bytes_sent": 2048,
                "tracks": 3,
                "started_at": 100.0,
                "finished_at": 112.0,
            }
        )
        self.assertEqual(view.stage_label.get_text(), "Sync complete")
        self.assertEqual(view.bar.get_fraction(), 1.0)
        self.assertTrue(view.result_label.get_visible())
        self.assertIn("3 added", view.result_label.get_text())
        self.assertIn("2.0 KB", view.result_label.get_text())
        self.assertFalse(view.error_label.get_visible())
        self.assertFalse(view.cancel_button.get_visible())
        self.assertEqual(view.elapsed_label.get_text(), "0:12")

    def test_failed_result_shows_error_and_keeps_progress(self):
        view = self.make_view()
        view.reset()
        view.update_from_main(
            {"stage": "transfer", "files_done": 2, "files_total": 10}
        )
        view.set_result({"status": "failed", "error": "disk full"})
        self.assertEqual(view.stage_label.get_text(), "Sync failed")
        self.assertEqual(view.bar.get_fraction(), 0.2)
        self.assertTrue(view.error_label.get_visible())
        self.assertEqual(view.error_label.get_text(), "disk full")
        self.assertFalse(view.result_label.get_visible())

    def test_cancelled_result_is_distinct(self):
        view = self.make_view()
        view.reset()
        view.set_result({"status": "cancelled"})
        self.assertEqual(view.stage_label.get_text(), "Sync cancelled")
        self.assertIn("cancelled", view.error_label.get_text().lower())

    def test_run_row_from_last_run_renders(self):
        view = self.make_view()
        view.set_result(
            {"status": "ok", "tracks": 4, "bytes": 4096,
             "started_at": 100.0, "finished_at": 103.0}
        )
        self.assertIn("4 files", view.result_label.get_text())
        self.assertIn("4.1 KB", view.result_label.get_text())
        self.assertEqual(view.elapsed_label.get_text(), "0:03")


if __name__ == "__main__":
    unittest.main()
