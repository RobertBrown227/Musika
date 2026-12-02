"""M3U import/export behaviour."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from musika.m3u import default_export_name, read_m3u, write_m3u


@dataclass
class FakeTrack:
    path: str
    title: str = "Song"
    artist: str = "Artist"
    duration: float = 42.0


class M3UTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "Music"
        self.root.mkdir()
        self.album = self.root / "Album"
        self.album.mkdir()
        self.first = self.album / "01 First.mp3"
        self.second = self.album / "02 Second.mp3"
        self.first.write_bytes(b"one")
        self.second.write_bytes(b"two")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_round_trip_with_relative_paths(self):
        playlist = Path(self.tmp.name) / "Night.m3u8"
        written = write_m3u(
            playlist,
            [FakeTrack(str(self.first)), FakeTrack(str(self.second), title="Second")],
        )
        self.assertEqual(written, 2)
        text = playlist.read_text(encoding="utf-8")
        self.assertIn("#EXTM3U", text)
        self.assertIn("Music/Album/01 First.mp3", text)
        self.assertEqual(
            read_m3u(playlist), [str(self.first), str(self.second)]
        )

    def test_missing_files_are_skipped(self):
        playlist = Path(self.tmp.name) / "Partial.m3u"
        written = write_m3u(
            playlist,
            [FakeTrack(str(self.first)), FakeTrack(str(self.album / "gone.mp3"))],
        )
        self.assertEqual(written, 1)
        self.assertEqual(read_m3u(playlist), [str(self.first)])

    def test_reads_absolute_paths_and_comments(self):
        playlist = Path(self.tmp.name) / "Absolute.m3u"
        playlist.write_text(
            f"#EXTM3U\n#EXTINF:10,Artist - Song\n{self.first}\n\n{self.second}\n",
            encoding="utf-8",
        )
        self.assertEqual(read_m3u(playlist), [str(self.first), str(self.second)])

    def test_default_export_name_strips_path_characters(self):
        self.assertEqual(default_export_name("A/B: C"), "AB C.m3u8")
        self.assertEqual(default_export_name(""), "playlist.m3u8")


if __name__ == "__main__":
    unittest.main()
