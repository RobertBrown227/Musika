"""API-level tests: payloads, playlists and validation (no D-Bus needed)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from musika.api import MusicAPI, MusikaError
from musika.config import Config
from musika.db import Database


def record(path: str, **overrides) -> dict:
    values = {
        "path": path,
        "title": Path(path).stem,
        "artist": "Aurora Fields",
        "albumartist": "Aurora Fields",
        "album": "Northern Lights",
        "track_no": 1,
        "disc_no": 1,
        "genre": "Electronic",
        "year": 2021,
        "duration": 180.0,
        "bitrate": 320000,
        "samplerate": 44100,
        "channels": 2,
        "size": 1000,
        "mtime": 10.0,
        "art_path": None,
    }
    values.update(overrides)
    return values


class ApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        config = Config(root / "config.json")
        db = Database(root / "library.db")
        db.upsert_track(record("/music/01 First Light.mp3", title="First Light"))
        db.upsert_track(
            record("/music/02 Polaris.mp3", title="Polaris", track_no=2, duration=200.0)
        )
        db.upsert_track(
            record(
                "/music/03 Drift.mp3",
                title="Drift",
                album="Static Bloom",
                artist="Vela",
                albumartist="Vela",
                genre="Ambient",
                year=2023,
            )
        )
        self.api = MusicAPI(config, db)

    def tearDown(self) -> None:
        self.api.close()
        self.tmp.cleanup()

    def test_stats_payload(self):
        stats = self.api.stats()
        self.assertEqual(stats["tracks"], 3)
        self.assertEqual(stats["albums"], 2)
        self.assertEqual(stats["artists"], 2)
        self.assertEqual(stats["duration_text"], "9 min")

    def test_tracks_pagination_and_shape(self):
        page = self.api.tracks("title", limit=2, offset=1)
        self.assertEqual(len(page), 2)
        self.assertEqual(page[0]["title"], "First Light")
        self.assertIn("duration_text", page[0])
        self.assertIn("album_id", page[0])

    def test_playlist_lifecycle(self):
        created = self.api.create_playlist("Evening")
        playlist_id = created["playlist"]["id"]
        ids = [t["id"] for t in self.api.tracks("title")[:2]]

        result = self.api.add_to_playlist(playlist_id, ids)
        self.assertEqual(result["added"], ids)
        self.assertEqual(result["already_present"], [])

        again = self.api.add_to_playlist(playlist_id, [ids[0]])
        self.assertEqual(again["added"], [])
        self.assertEqual(again["already_present"], [ids[0]])

        playlist = self.api.playlist(playlist_id)
        self.assertEqual(playlist["playlist"]["track_count"], 2)
        self.assertEqual([t["id"] for t in playlist["tracks"]], ids)

        self.api.rename_playlist(playlist_id, "Late Night")
        self.assertEqual(self.api.playlist(playlist_id)["playlist"]["name"], "Late Night")

        removed = self.api.remove_from_playlist(playlist_id, [ids[0]])
        self.assertEqual(removed["removed"], [ids[0]])
        self.assertEqual(self.api.playlist(playlist_id)["playlist"]["track_count"], 1)

        self.api.delete_playlist(playlist_id)
        self.assertEqual(self.api.playlists(), [])

    def test_unknown_ids_raise(self):
        with self.assertRaises(MusikaError):
            self.api.album(9999)
        with self.assertRaises(MusikaError):
            self.api.playlist(9999)
        with self.assertRaises(MusikaError):
            self.api.create_playlist("   ")
        with self.assertRaises(MusikaError):
            self.api.set_repeat("sometimes")

    def test_search_shape(self):
        result = self.api.search("aurora")
        self.assertEqual([t["title"] for t in result["tracks"]], ["First Light", "Polaris"])
        self.assertEqual(len(result["albums"]), 1)
        self.assertEqual(len(result["artists"]), 1)

    def test_search_rejects_empty_query(self):
        with self.assertRaises(MusikaError):
            self.api.search("  ")


if __name__ == "__main__":
    unittest.main()
