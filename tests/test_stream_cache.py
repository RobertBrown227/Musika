"""Streaming cache size and clearing (no network needed)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musika import stream


class StreamCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.audio = self.root / "streams"
        self.audio.mkdir()
        self.art = self.root / "youtube"
        self.art.mkdir()
        self.song = self.audio / "abc.m4a"
        self.song.write_bytes(b"x" * 128)
        self.thumb = self.art / "abc.img"
        self.thumb.write_bytes(b"y" * 32)
        self.keep = self.audio / "notes.txt"
        self.keep.write_text("keep me")
        self.patch = mock.patch.dict(
            os.environ, {"MUSIKA_CACHE_DIR": str(self.root)}
        )
        self.patch.start()

    def tearDown(self) -> None:
        self.patch.stop()
        self.tmp.cleanup()

    def test_size_counts_only_audio(self):
        self.assertEqual(stream.cache_size_bytes(), 128)

    def test_clear_removes_audio_and_thumbnails_but_not_metadata(self):
        freed = stream.clear_cache()
        self.assertGreaterEqual(freed, 160)
        self.assertFalse(self.song.exists())
        self.assertFalse(self.thumb.exists())
        self.assertTrue(self.keep.exists())
        self.assertEqual(stream.cache_size_bytes(), 0)


if __name__ == "__main__":
    unittest.main()
