"""LRCLIB lookup, URL parsing and cache (no network in tests)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from musika import lrclib
from musika.models import Track


def track(**kwargs) -> Track:
    data = {
        "id": 1,
        "path": "/music/song.mp3",
        "title": "Paper Boats",
        "artist": "Nova",
        "album": "Harbour",
        "duration": 212.0,
    }
    data.update(kwargs)
    return Track(**data)


def payload(**kwargs) -> dict:
    data = {
        "id": 2730063,
        "trackName": "Paper Boats",
        "artistName": "Nova",
        "albumName": "Harbour",
        "duration": 212,
        "instrumental": False,
        "syncedLyrics": "[00:01.00]First line\n[00:05.00]Second line",
        "plainLyrics": "First line\nSecond line",
    }
    data.update(kwargs)
    return data


class LrclibTest(unittest.TestCase):
    def test_reference_parsing(self):
        self.assertEqual(lrclib.parse_track_reference("2730063"), 2730063)
        self.assertEqual(
            lrclib.parse_track_reference("https://lrclib.net/tracks/2730063"),
            2730063,
        )
        self.assertEqual(
            lrclib.parse_track_reference("https://lrclib.net/api/get/2730063"),
            2730063,
        )
        self.assertIsNone(lrclib.parse_track_reference("not an id"))

    def test_fetch_by_metadata(self):
        with patch("musika.lrclib._request_json", return_value=payload()) as request:
            record = lrclib.fetch_for_track(track())
        self.assertIsNotNone(record)
        self.assertEqual(record.id, 2730063)
        self.assertTrue(record.synced_lyrics)
        path, params = request.call_args.args
        self.assertEqual(path, "/api/get")
        self.assertEqual(params["track_name"], "Paper Boats")
        self.assertEqual(params["artist_name"], "Nova")
        self.assertEqual(params["duration"], 212)

    def test_search_fallback_prefers_the_best_match(self):
        wrong = payload(
            id=1,
            trackName="Completely Different",
            artistName="Someone Else",
            albumName="Other",
            duration=90,
        )
        right = payload(id=2)

        def fake(path, params=None):
            return None if path == "/api/get" else [wrong, right]

        with patch("musika.lrclib._request_json", side_effect=fake):
            record = lrclib.fetch_for_track(track())
        self.assertIsNotNone(record)
        self.assertEqual(record.id, 2)

    def test_fetch_by_lrclib_link(self):
        with patch("musika.lrclib._request_json", return_value=payload()) as request:
            record = lrclib.fetch_by_id("https://lrclib.net/tracks/2730063")
        self.assertEqual(record.id, 2730063)
        request.assert_called_once_with("/api/get/2730063")

    def test_synced_lyrics_parse(self):
        lyrics = lrclib.to_lyrics(lrclib._record(payload()))
        self.assertTrue(lyrics.synced)
        self.assertEqual(lyrics.source, "lrclib")
        self.assertEqual(lyrics.lines[0].text, "First line")

    def test_instrumental_record_has_no_lines(self):
        lyrics = lrclib.to_lyrics(
            lrclib._record(payload(instrumental=True, syncedLyrics=None, plainLyrics=None))
        )
        self.assertFalse(lyrics)
        self.assertEqual(lyrics.source, "lrclib-instrumental")

    def test_cache_round_trip_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"MUSIKA_CACHE_DIR": tmp}):
                item = track()
                record = lrclib._record(payload())
                lrclib.save_cache(item, record)
                restored = lrclib.load_cache(item)
                self.assertIsNotNone(restored)
                self.assertEqual(restored.id, record.id)
                self.assertEqual(restored.synced_lyrics, record.synced_lyrics)
                self.assertEqual(lrclib.clear_cache(), 1)
                self.assertIsNone(lrclib.load_cache(item))

    def test_cache_is_invalidated_when_the_file_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "song.mp3"
            media.write_bytes(b"one")
            with patch.dict(
                os.environ, {"MUSIKA_CACHE_DIR": str(Path(tmp) / "cache")}
            ):
                item = track(path=str(media))
                lrclib.save_cache(item, lrclib._record(payload()))
                self.assertIsNotNone(lrclib.load_cache(item))
                media.write_bytes(b"two")
                self.assertIsNone(lrclib.load_cache(item))


if __name__ == "__main__":
    unittest.main()
