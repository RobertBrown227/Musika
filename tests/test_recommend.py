"""Recommendation engine tests against a real temporary SQLite library."""

from __future__ import annotations

import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path

from musika.db import Database
from musika.recommend import (
    MIN_MIX_TRACKS,
    Mix,
    available_mixes,
    mix_tracks,
    more_like,
    queue_suggestions,
    recent_seeds,
)

ARTISTS = [
    ("Aurora Fields", "Northern Lights", "Electronic", 2021),
    ("Vela", "Static Bloom", "Ambient", 2019),
    ("Kite Season", "Paper Weather", "Indie", 2023),
    ("Harbour Lights", "Tidal", "Electronic", 2020),
    ("Moss & Fern", "Understory", "Ambient", 2022),
    ("Juniper Row", "Long Way Home", "Indie", 2024),
]

TRACKS_PER_ALBUM = 5


def make_record(path: str, *, title: str, artist: str, album: str, genre: str, year: int,
                track_no: int) -> dict:
    return {
        "path": path,
        "title": title,
        "artist": artist,
        "albumartist": artist,
        "album": album,
        "track_no": track_no,
        "disc_no": 1,
        "genre": genre,
        "year": year,
        "duration": 180.0,
        "bitrate": 320000,
        "samplerate": 44100,
        "channels": 2,
        "size": 1000,
        "mtime": 10.0,
        "art_path": None,
    }


class RecommendTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.paths: list[str] = []
        self.by_key: dict[tuple[str, int], object] = {}
        for artist, album, genre, year in ARTISTS:
            for number in range(1, TRACKS_PER_ALBUM + 1):
                title = f"{artist} {number:02d}"
                path = f"/music/{artist}/{album}/{number:02d} {title}.mp3"
                self.db.upsert_track(
                    make_record(
                        path,
                        title=title,
                        artist=artist,
                        album=album,
                        genre=genre,
                        year=year,
                        track_no=number,
                    )
                )
                self.paths.append(path)
                self.by_key[(artist, number)] = path

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    # ------------------------------------------------------------- helpers

    def track(self, artist: str, number: int):
        return self.db.track_by_path(self.by_key[(artist, number)])

    def play(self, artist: str, number: int, skipped: bool = False) -> object:
        track = self.track(artist, number)
        self.db.record_play(track.id, 20.0, completed=not skipped, skipped=skipped)
        return track

    def play_many(self, keys, skipped: bool = False) -> list:
        return [self.play(artist, number, skipped=skipped) for artist, number in keys]

    def recent_ids(self, limit: int) -> set[int]:
        return {t.id for t in self.db.recently_played(limit)}

    # -------------------------------------------------------------- seeds

    def test_recent_seeds_are_newest_first_and_limited(self):
        first = self.play("Aurora Fields", 1)
        second = self.play("Vela", 2)
        third = self.play("Kite Season", 3)

        seeds = recent_seeds(self.db, 2)
        self.assertEqual([t.id for t in seeds], [third.id, second.id])
        self.assertEqual(len(recent_seeds(self.db, 30)), 3)
        self.assertNotIn(first.id, [t.id for t in seeds])
        self.assertEqual(recent_seeds(self.db, 0), [])

    # ---------------------------------------------------------- more like

    def test_more_like_excludes_seed_exclude_ids_and_last_plays(self):
        seed = self.play("Aurora Fields", 1)
        recent_one = self.play("Vela", 1)
        recent_two = self.play("Kite Season", 1)
        excluded = self.track("Harbour Lights", 1)

        result = more_like(self.db, seed, limit=10, exclude_ids={excluded.id})

        ids = [t.id for t in result]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn(seed.id, ids)
        self.assertNotIn(excluded.id, ids)
        self.assertNotIn(recent_one.id, ids)
        self.assertNotIn(recent_two.id, ids)
        self.assertLessEqual(len(result), 10)

    def test_more_like_respects_artist_and_album_caps(self):
        seed = self.play("Aurora Fields", 1)
        result = more_like(self.db, seed, limit=10)

        self.assertLessEqual(len(result), 10)
        artists = Counter(t.artist_id for t in result)
        albums = Counter(t.album_id for t in result)
        self.assertTrue(artists)
        self.assertLessEqual(max(artists.values()), 2)
        self.assertLessEqual(max(albums.values()), 3)

    def test_more_like_is_deterministic(self):
        seed = self.play("Aurora Fields", 1)
        self.play("Vela", 2)
        one = [t.id for t in more_like(self.db, seed, limit=10)]
        two = [t.id for t in more_like(self.db, seed, limit=10)]
        self.assertEqual(one, two)
        self.assertTrue(one)

    def test_more_like_handles_no_seed(self):
        self.play("Aurora Fields", 1)
        result = more_like(self.db, None, limit=5)
        self.assertLessEqual(len(result), 5)
        self.assertEqual(len({t.id for t in result}), len(result))

    # ---------------------------------------------------- queue suggestions

    def test_queue_suggestions_excludes_queue_recent_plays_and_skips(self):
        current = self.play("Aurora Fields", 1)
        queued = self.track("Vela", 1)
        recent_one = self.play("Kite Season", 1)
        recent_two = self.play("Harbour Lights", 1)
        skipped = self.play("Moss & Fern", 1, skipped=True)

        result = queue_suggestions(
            self.db, limit=5, exclude_ids={current.id, queued.id}
        )
        ids = [t.id for t in result]
        caps = {current.id, queued.id, recent_one.id, recent_two.id, skipped.id}

        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(ids)
        self.assertLessEqual(len(ids), 5)
        self.assertTrue(caps.isdisjoint(ids))

    def test_queue_suggestions_is_deterministic(self):
        self.play("Aurora Fields", 1)
        self.play("Vela", 2)
        one = [t.id for t in queue_suggestions(self.db, limit=5)]
        two = [t.id for t in queue_suggestions(self.db, limit=5)]
        self.assertEqual(one, two)

    # ------------------------------------------------------------- mixes

    def test_forgotten_mix_keeps_old_favourites_and_drops_recent_plays(self):
        old = self.play("Aurora Fields", 1)
        self.db._conn.execute(
            "UPDATE tracks SET last_played = ?, favorite = 1, rating = 5 WHERE id = ?",
            (time.time() - 90 * 86400, old.id),
        )
        self.db._conn.commit()

        recent = self.play("Vela", 1)
        self.db.set_track_favorite(recent.id, True)
        self.db.set_track_rating(recent.id, 5)

        forgotten = mix_tracks(self.db, "forgotten")
        ids = [t.id for t in forgotten]
        self.assertIn(old.id, ids)
        self.assertNotIn(recent.id, ids)

    def test_available_mixes_omits_thin_mixes_and_orders_them(self):
        self.play_many(
            [("Aurora Fields", n) for n in range(1, 6)]
            + [("Harbour Lights", n) for n in range(1, 6)]
        )

        mixes = available_mixes(self.db)
        keys = [mix.key for mix in mixes]

        self.assertIn("on_repeat", keys)
        self.assertIn("decade", keys)
        self.assertIn("genre", keys)
        self.assertNotIn("forgotten", keys)
        self.assertEqual(keys[:2], ["on_repeat", "decade"])

        for mix in mixes:
            self.assertIsInstance(mix, Mix)
            self.assertGreaterEqual(len(mix.tracks), MIN_MIX_TRACKS)
            self.assertIsInstance(mix.tracks, tuple)
            self.assertTrue(mix.title)
            self.assertTrue(mix.subtitle)

    def test_library_fallback_mix_on_a_fresh_library(self):
        mixes = available_mixes(self.db)
        keys = [mix.key for mix in mixes]
        self.assertIn("library", keys)
        library = next(mix for mix in mixes if mix.key == "library")
        self.assertGreaterEqual(len(library.tracks), MIN_MIX_TRACKS)
        self.assertEqual(library.title, "Your library")

    def test_decade_and_genre_mixes_follow_recent_plays(self):
        self.play_many(
            [("Aurora Fields", n) for n in range(1, 6)]
            + [("Harbour Lights", n) for n in range(1, 6)]
        )

        decade_tracks = mix_tracks(self.db, "decade", limit=30)
        genre_tracks = mix_tracks(self.db, "genre", limit=30)

        self.assertGreaterEqual(len(decade_tracks), MIN_MIX_TRACKS)
        self.assertTrue(all(2020 <= t.year <= 2029 for t in decade_tracks))
        self.assertGreaterEqual(len(genre_tracks), MIN_MIX_TRACKS)
        self.assertTrue(all(t.genre == "Electronic" for t in genre_tracks))

    def test_mix_tracks_unknown_kind_is_empty(self):
        self.play("Aurora Fields", 1)
        self.assertEqual(mix_tracks(self.db, "nonsense"), [])
        self.assertEqual(mix_tracks(self.db, ""), [])
        self.assertEqual(mix_tracks(self.db, "on_repeat", limit=0), [])

    def test_mix_tracks_honours_limit(self):
        self.play_many(
            [("Aurora Fields", n) for n in range(1, 6)]
            + [("Harbour Lights", n) for n in range(1, 6)]
        )
        self.assertEqual(len(mix_tracks(self.db, "genre", limit=3)), 3)
        self.assertLessEqual(len(mix_tracks(self.db, "decade", limit=4)), 4)

    # ------------------------------------------------------- empty library

    def test_empty_library_returns_nothing(self):
        self.db.close()
        empty = Database(Path(self.tmp.name) / "empty.db")
        try:
            self.assertEqual(recent_seeds(empty), [])
            self.assertEqual(more_like(empty, None), [])
            self.assertEqual(queue_suggestions(empty), [])
            self.assertEqual(available_mixes(empty), [])
            for kind in ("on_repeat", "forgotten", "decade", "genre"):
                self.assertEqual(mix_tracks(empty, kind), [])
        finally:
            empty.close()


if __name__ == "__main__":
    unittest.main()
