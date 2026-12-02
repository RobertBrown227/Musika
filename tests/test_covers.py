"""CoverStore thumbnail-cache helpers (no GTK display needed)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

from musika.covers import CoverStore


class ThumbnailCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = CoverStore(Path(self.tmp.name) / "covers")

    def tearDown(self):
        self.tmp.cleanup()

    def test_thumb_path_is_stable_and_mtime_aware(self):
        a = self.store._thumb_path(("/music/a.jpg", 168, 10.0), 168)
        b = self.store._thumb_path(("/music/a.jpg", 168, 10.0), 168)
        c = self.store._thumb_path(("/music/a.jpg", 168, 11.0), 168)
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)
        self.assertEqual(a.parent.name, "168")
        self.assertEqual(a.suffix, ".jpg")

    def test_write_and_read_round_trip(self):
        source = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 8, 8)
        source.fill(0x3366CCFF)
        key = ("/music/a.jpg", 8, 10.0)
        self.store._write_thumb(key, 8, source)
        cached = self.store._read_thumb(key, 8)
        self.assertIsNotNone(cached)
        self.assertEqual((cached.get_width(), cached.get_height()), (8, 8))

    def test_missing_thumb_returns_none(self):
        self.assertIsNone(self.store._read_thumb(("/music/none.jpg", 8, 1.0), 8))


if __name__ == "__main__":
    unittest.main()
