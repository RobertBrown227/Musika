"""LRC parsing and lyric lookup."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from musika.lyrics import load_lyrics, parse_lrc


class LrcTest(unittest.TestCase):
    def test_timed_lines_sort_and_highlight(self):
        lyrics = parse_lrc(
            "[00:12.50]Second line\n[00:01.00]First line\n[00:30]Third line\n"
        )
        self.assertTrue(lyrics.synced)
        self.assertEqual(
            [line.text for line in lyrics.lines],
            ["First line", "Second line", "Third line"],
        )
        self.assertEqual(lyrics.index_at(0.0), 0)
        self.assertEqual(lyrics.index_at(13.0), 1)
        self.assertEqual(lyrics.index_at(31.0), 2)

    def test_offset_and_multiple_timestamps(self):
        lyrics = parse_lrc("[offset:500]\n[00:01.00][00:05.00]Chorus\n")
        self.assertEqual(len(lyrics.lines), 2)
        self.assertAlmostEqual(lyrics.lines[0].time, 1.5)
        self.assertAlmostEqual(lyrics.lines[1].time, 5.5)

    def test_plain_lyrics_and_metadata(self):
        lyrics = parse_lrc("[ar:Someone]\n\nFirst line\nSecond line\n")
        self.assertFalse(lyrics.synced)
        self.assertEqual([line.text for line in lyrics.lines], ["First line", "Second line"])
        self.assertEqual(lyrics.index_at(5.0), -1)

    def test_empty_input(self):
        lyrics = parse_lrc("")
        self.assertFalse(lyrics)
        self.assertEqual(lyrics.lines, [])


class LyricsFileTest(unittest.TestCase):
    def test_lrc_beside_the_track_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "song.mp3"
            media.write_bytes(b"not audio")
            media.with_suffix(".lrc").write_text("[00:01.00]Hello\n", encoding="utf-8")
            lyrics = load_lyrics(str(media))
            self.assertTrue(lyrics.synced)
            self.assertEqual(lyrics.lines[0].text, "Hello")
            self.assertEqual(lyrics.source, "lrc")

    def test_repeated_lookup_uses_the_parsed_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "song.mp3"
            media.write_bytes(b"not audio")
            media.with_suffix(".lrc").write_text("[00:01.00]Hello\n", encoding="utf-8")
            first = load_lyrics(str(media))
            second = load_lyrics(str(media))
            self.assertIs(first, second)

    def test_missing_lyrics_is_not_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "song.mp3"
            media.write_bytes(b"not audio")
            self.assertFalse(load_lyrics(str(media)))


if __name__ == "__main__":
    unittest.main()
