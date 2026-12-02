"""Byte-level duplicate grouping."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from musika.duplicates import duplicate_groups, file_digest
from musika.models import Track


def track(path: Path, title: str, size: int | None = None) -> Track:
    return Track(
        id=hash(str(path)) & 0xFFFF,
        path=str(path),
        title=title,
        size=path.stat().st_size if size is None and path.exists() else size,
    )


class DuplicateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.a = self.root / "a.mp3"
        self.b = self.root / "b.mp3"
        self.c = self.root / "c.mp3"
        self.a.write_bytes(b"same-bytes")
        self.b.write_bytes(b"same-bytes")
        self.c.write_bytes(b"different!")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_digest(self):
        self.assertEqual(file_digest(str(self.a)), file_digest(str(self.b)))
        self.assertNotEqual(file_digest(str(self.a)), file_digest(str(self.c)))
        self.assertIsNone(file_digest(str(self.root / "missing")))

    def test_only_identical_files_group(self):
        groups = duplicate_groups([track(self.a, "A"), track(self.b, "B"), track(self.c, "C")])
        self.assertEqual(len(groups), 1)
        self.assertEqual({item.title for item in groups[0]}, {"A", "B"})

    def test_missing_files_are_ignored(self):
        groups = duplicate_groups(
            [track(self.a, "A"), track(self.root / "gone.mp3", "Gone", size=10)]
        )
        self.assertEqual(groups, [])

    def test_same_size_different_content_does_not_group(self):
        d = self.root / "d.mp3"
        d.write_bytes(b"same-bytez")
        groups = duplicate_groups([track(self.a, "A"), track(d, "D")])
        self.assertEqual(groups, [])


if __name__ == "__main__":
    unittest.main()
