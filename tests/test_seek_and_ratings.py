"""Seek bar input and rating persistence."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from musika.db import Database
from musika.widgets.rating import StarRating
from musika.widgets.seek_bar import SeekBar


class SeekBarTest(unittest.TestCase):
    def setUp(self):
        self.bar = SeekBar()
        self.seen: list[float] = []
        self.bar.connect("seek", lambda _b, value: self.seen.append(value))
        # An unmapped widget has no allocation; pretend it is 200 px wide.
        self.bar.get_width = lambda: 200

    def test_click_maps_to_fraction(self):
        self.bar._seek(100)
        self.assertEqual(self.seen, [0.5])
        self.assertAlmostEqual(self.bar.get_fraction(), 0.5)

    def test_click_clamps_at_edges(self):
        self.bar._seek(-20)
        self.bar._seek(260)
        self.assertEqual(self.seen, [0.0, 1.0])

    def test_programmatic_fraction_does_not_emit(self):
        self.bar.set_fraction(0.25)
        self.assertEqual(self.seen, [])
        self.assertAlmostEqual(self.bar.get_fraction(), 0.25)

    def test_preview_signal_maps_pointer_to_fraction(self):
        seen: list[float] = []
        self.bar.connect("preview", lambda _b, value: seen.append(value))
        self.bar._preview(100)
        self.bar._on_leave(None)
        self.assertEqual(seen, [0.5, -1.0])


class StarRatingWidgetTest(unittest.TestCase):
    def setUp(self):
        self.rating = StarRating()
        self.changes: list[int] = []
        self.rating.connect("changed", lambda _w, value: self.changes.append(value))

    def test_clicking_same_star_clears(self):
        self.rating._on_star_clicked(None, 3)
        self.rating._on_star_clicked(None, 3)
        self.assertEqual(self.rating.get_rating(), 0)
        self.assertEqual(self.changes, [3, 0])

    def test_set_rating_clamps_and_emits_nothing(self):
        self.rating.set_rating(9)
        self.assertEqual(self.rating.get_rating(), 5)
        self.assertEqual(self.changes, [])

    def test_tooltip_reflects_state_after_set_rating(self):
        self.rating.set_rating(3)
        self.assertEqual(
            [b.get_tooltip_text() for b in self.rating._buttons],
            [f"Rate {n} of 5" for n in range(1, 6)],
        )
        self.assertTrue(self.rating._buttons[2].has_css_class("active"))
        self.assertFalse(self.rating._buttons[3].has_css_class("active"))


class RatingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "test.db")
        self.db.upsert_track({
            "path": "/music/song.mp3", "title": "Song", "artist": "Artist",
            "album": "Album", "albumartist": "Artist", "duration": 120.0,
        })

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def test_track_rating_round_trip(self):
        track = self.db.tracks(limit=1)[0]
        self.db.set_track_rating(track.id, 4)
        self.assertEqual(self.db.track(track.id).rating, 4)
        self.db.set_track_rating(track.id, 9)
        self.assertEqual(self.db.track(track.id).rating, 5)
        self.db.set_track_rating(track.id, -2)
        self.assertEqual(self.db.track(track.id).rating, 0)

    def test_track_favourite_filter(self):
        track = self.db.tracks(limit=1)[0]
        self.db.set_track_favorite(track.id, True)
        self.assertEqual([t.id for t in self.db.favorite_tracks()], [track.id])
        self.db.set_track_favorite(track.id, False)
        self.assertEqual(self.db.favorite_tracks(), [])

    def test_album_rating_and_favourite(self):
        album = self.db.albums()[0]
        self.db.set_album_rating(album.id, 3)
        self.db.set_album_favorite(album.id, True)
        updated = self.db.album(album.id)
        self.assertEqual(updated.rating, 3)
        self.assertTrue(updated.favorite)
        self.assertEqual([a.id for a in self.db.favorite_albums()], [album.id])


if __name__ == "__main__":
    unittest.main()
