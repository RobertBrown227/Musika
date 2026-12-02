"""Scanner file-walk tests (no display or audio device needed)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from musika.scanner import Scanner


class FakeConfig:
    def __init__(self, music_dirs: list[str]) -> None:
        self.music_dirs = music_dirs


class FakeDatabase:
    def __init__(self) -> None:
        self.records: dict[str, dict] = {}
        self.removed_calls: list[list[str]] = []

    def existing_tracks(self) -> dict[str, tuple[float, int]]:
        return {path: (record["mtime"], record["size"]) for path, record in self.records.items()}

    def upsert_track(self, record: dict) -> None:
        self.records[record["path"]] = record

    def upsert_tracks(self, records: list[dict]) -> int:
        for record in records:
            self.upsert_track(record)
        return len(records)

    def writer(self):
        return self

    def close(self) -> None:
        pass

    def remove_missing_tracks(self, seen: list[str]) -> int:
        self.removed_calls.append(list(seen))
        return 0


class FakeLibrary:
    def __init__(self, root: Path, cover_dir: Path, db: FakeDatabase) -> None:
        self.config = FakeConfig([str(root)])
        self.cover_dir = str(cover_dir)
        self.db = db


class ScannerTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "music"
        self.root.mkdir()
        self.db = FakeDatabase()
        self.library = FakeLibrary(self.root, Path(self.tmp.name) / "covers", self.db)
        self.scanner = Scanner(self.library)

        (self.root / "01 Real Track.mp3").write_bytes(b"\x00" * 4096)
        (self.root / "._01 Real Track.mp3").write_bytes(b"\x00" * 4096)
        (self.root / ".DS_Store").write_bytes(b"\x00" * 32)
        (self.root / "notes.txt").write_text("not audio")

        album = self.root / "Artist" / "Album"
        album.mkdir(parents=True)
        (album / "02 Upper.MP3").write_bytes(b"\x00" * 4096)
        (album / "cover.jpg").write_bytes(b"\x00" * 32)

        apple_double = self.root / "._Album"
        apple_double.mkdir()
        (apple_double / "03 Ghost.mp3").write_bytes(b"\x00" * 4096)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_collect_skips_apple_double_and_non_audio_files(self):
        names = {Path(path).name for path in self.scanner._collect()}
        self.assertEqual(names, {"01 Real Track.mp3", "02 Upper.MP3"})

        for path in self.scanner._collect():
            self.assertFalse(path.startswith("._"), path)
            self.assertNotIn("/._", path)

    def test_collect_prunes_dotted_directories(self):
        candidates = self.scanner._collect()
        self.assertFalse(any("._Album" in path for path in candidates))

        (self.root / "._Album" / "04 Deep.mp3").write_bytes(b"\x00" * 4096)
        self.assertNotIn(
            str(self.root / "._Album" / "04 Deep.mp3"), self.scanner._collect()
        )

    def test_collect_does_not_follow_directory_symlinks(self):
        (self.root / "loop").symlink_to(self.root, target_is_directory=True)
        candidates = self.scanner._collect()
        self.assertEqual(len(candidates), 2)

    def test_scan_indexes_only_real_audio(self):
        self.scanner._scan(force=False)
        indexed = set(self.db.records)
        self.assertEqual(
            indexed,
            {
                str(self.root / "01 Real Track.mp3"),
                str(self.root / "Artist" / "Album" / "02 Upper.MP3"),
            },
        )
        self.assertEqual(len(self.db.removed_calls), 1)


class ReplayGainParsingTest(unittest.TestCase):
    def test_gain_values(self):
        from musika.scanner import _gain

        self.assertAlmostEqual(_gain("-7.23 dB"), -7.23)
        self.assertAlmostEqual(_gain("+3,5 db"), 3.5)
        self.assertAlmostEqual(_gain("0.00"), 0.0)
        self.assertIsNone(_gain(""))
        self.assertIsNone(_gain("loud"))
        self.assertIsNone(_gain("999 dB"))

    def test_peak_values(self):
        from musika.scanner import _peak

        self.assertAlmostEqual(_peak("0.987"), 0.987)
        self.assertIsNone(_peak("0"))
        self.assertIsNone(_peak("nope"))


if __name__ == "__main__":
    unittest.main()
