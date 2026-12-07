"""Database and playlist behaviour tests (no display or GStreamer needed)."""

from __future__ import annotations

import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from musika.db import Database


def make_record(path: str, **overrides) -> dict:
    record = {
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
    record.update(overrides)
    return record


class DatabaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_track(make_record("/music/01 First Light.mp3", title="First Light"))
        self.db.upsert_track(
            make_record("/music/02 Polaris.mp3", title="Polaris", track_no=2, duration=200.0)
        )
        self.db.upsert_track(
            make_record(
                "/music/03 Drift.mp3",
                title="Drift",
                album="Static Bloom",
                genre="Ambient",
                year=2023,
                duration=240.0,
                artist="Vela",
                albumartist="Vela",
            )
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_stats_and_album_rollup(self):
        stats = self.db.stats()
        self.assertEqual(stats["tracks"], 3)
        self.assertEqual(stats["albums"], 2)
        self.assertEqual(stats["artists"], 2)

        albums = {album.title: album for album in self.db.albums()}
        self.assertEqual(albums["Northern Lights"].track_count, 2)
        self.assertAlmostEqual(albums["Northern Lights"].duration, 380.0)
        self.assertEqual(albums["Northern Lights"].artist, "Aurora Fields")

    def test_track_fields_round_trip_in_column_order(self):
        # db.TRACK_COLUMNS is positional; this catches a column/dataclass drift.
        track = self.db.tracks("title")[0]
        self.assertEqual(track.title, "Drift")
        self.assertEqual(track.artist, "Vela")
        self.assertEqual(track.album, "Static Bloom")
        self.assertEqual(track.genre, "Ambient")
        self.assertEqual(track.year, 2023)
        self.assertEqual(track.track_no, 1)
        self.assertEqual(track.disc_no, 1)
        self.assertAlmostEqual(track.duration, 240.0)
        self.assertEqual(track.bitrate, 320000)
        self.assertEqual(track.samplerate, 44100)
        self.assertEqual(track.channels, 2)
        self.assertEqual(track.size, 1000)
        self.assertAlmostEqual(track.mtime, 10.0)

    def test_album_track_order(self):
        album = next(a for a in self.db.albums() if a.title == "Northern Lights")
        titles = [track.title for track in self.db.album_tracks(album.id)]
        self.assertEqual(titles, ["First Light", "Polaris"])

    def test_search_matches_album_artist_and_genre(self):
        self.assertEqual(
            [t.title for t in self.db.search_tracks("aurora")], ["First Light", "Polaris"]
        )
        self.assertEqual([t.title for t in self.db.search_tracks("ambient")], ["Drift"])
        self.assertEqual([a.title for a in self.db.search_albums("bloom")], ["Static Bloom"])

    def test_upsert_updates_in_place(self):
        self.db.upsert_track(
            make_record("/music/01 First Light.mp3", title="First Light", duration=181.0)
        )
        album = next(a for a in self.db.albums() if a.title == "Northern Lights")
        self.assertEqual(album.track_count, 2)
        track = self.db.album_tracks(album.id)[0]
        self.assertAlmostEqual(track.duration, 181.0)

    def test_remove_missing_tracks(self):
        removed = self.db.remove_missing_tracks(["/music/01 First Light.mp3"])
        self.assertEqual(removed, 2)
        self.assertEqual(self.db.stats()["tracks"], 1)

    def test_playlists(self):
        playlist_id = self.db.create_playlist("Driving")
        track = self.db.tracks("title")[0]
        self.assertTrue(self.db.add_to_playlist(playlist_id, track.id))
        self.assertFalse(self.db.add_to_playlist(playlist_id, track.id))
        self.assertEqual(self.db.playlist(playlist_id).track_count, 1)
        self.assertEqual([t.id for t in self.db.playlist_tracks(playlist_id)], [track.id])

        self.db.rename_playlist(playlist_id, "Evening")
        self.assertEqual(self.db.playlist(playlist_id).name, "Evening")

        self.db.remove_from_playlist(playlist_id, track.id)
        self.assertEqual(self.db.playlist_tracks(playlist_id), [])

        self.db.delete_playlist(playlist_id)
        self.assertEqual(self.db.playlists(), [])

    def test_playlist_reorder(self):
        playlist_id = self.db.create_playlist("Order")
        ids = [track.id for track in self.db.tracks("title")]
        for track_id in ids:
            self.db.add_to_playlist(playlist_id, track_id)
        self.assertTrue(self.db.move_playlist_track(playlist_id, 0, 2))
        self.assertEqual(
            [track.id for track in self.db.playlist_tracks(playlist_id)],
            [ids[1], ids[2], ids[0]],
        )
        self.assertFalse(self.db.move_playlist_track(playlist_id, 9, 0))
        self.assertFalse(self.db.move_playlist_track(playlist_id, 1, 1))

    def test_clear_library_keeps_playlists(self):
        playlist_id = self.db.create_playlist("Keep me")
        self.db.add_to_playlist(playlist_id, self.db.tracks()[0].id)
        removed = self.db.clear_library()
        self.assertEqual(removed, 3)
        self.assertEqual(self.db.stats()["tracks"], 0)
        self.assertEqual(len(self.db.playlists()), 1)
        self.assertEqual(self.db.playlist_tracks(playlist_id), [])

    def test_duplicate_detection_groups_same_recording(self):
        self.db.upsert_track(
            make_record(
                "/music/01 First Light (copy).mp3",
                title="First Light",
                duration=180.0,
            )
        )
        groups = self.db.duplicate_tracks()
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 2)
        self.assertEqual({track.title for track in groups[0]}, {"First Light"})

    def test_missing_tracks_reports_paths_that_do_not_exist(self):
        missing = self.db.missing_tracks()
        self.assertEqual(len(missing), 3)
        real = Path(self.tmp.name) / "exists.mp3"
        real.write_bytes(b"audio")
        self.db.upsert_track(make_record(str(real), title="Exists", duration=30.0))
        self.assertEqual(len(self.db.missing_tracks()), 3)

    def test_delete_track_only_removes_the_row(self):
        track = self.db.tracks()[0]
        self.db.delete_track(track.id)
        self.assertEqual(self.db.stats()["tracks"], 2)
        self.assertIsNone(self.db.track(track.id))





class HistoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_tracks(
            [
                make_record("/music/one.mp3", title="One", duration=100.0),
                make_record("/music/two.mp3", title="Two", duration=200.0),
            ]
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_recorded_play_updates_counts(self):
        track = self.db.tracks()[0]
        self.db.record_play(track.id, 90.0, completed=True)
        updated = self.db.track(track.id)
        self.assertEqual(updated.play_count, 1)
        self.assertIsNotNone(updated.last_played)
        self.assertEqual([t.id for t in self.db.recently_played()], [track.id])
        self.assertEqual([t.id for t in self.db.most_played()], [track.id])

    def test_skips_do_not_count_as_plays(self):
        track = self.db.tracks()[0]
        self.db.record_play(track.id, 8.0, skipped=True)
        self.assertEqual(self.db.track(track.id).play_count, 0)
        self.assertEqual(self.db.most_played(), [])
        self.assertEqual(self.db.recently_played(), [])
        self.assertEqual(self.db.clear_history(), 1)

    def test_clear_history_resets_everything(self):
        for track in self.db.tracks():
            self.db.record_play(track.id, 50.0)
        self.db.clear_history()
        self.assertEqual(self.db.most_played(), [])
        self.assertEqual(self.db.recently_played(), [])
        self.assertTrue(all(t.play_count == 0 for t in self.db.tracks()))


class SmartPlaylistTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_tracks(
            [
                make_record("/music/one.mp3", title="First Light", genre="Electronic", year=2021),
                make_record("/music/two.mp3", title="Polaris", genre="Electronic", year=2021, duration=200.0),
                make_record(
                    "/music/three.mp3",
                    title="Drift",
                    artist="Vela",
                    albumartist="Vela",
                    album="Static Bloom",
                    genre="Ambient",
                    year=2023,
                    duration=240.0,
                ),
            ]
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def _titles(self, playlist_id: int) -> list[str]:
        return [track.title for track in self.db.playlist_tracks(playlist_id)]

    def test_genre_rule_and_counts(self):
        playlist_id = self.db.create_smart_playlist(
            "Electronic",
            {"match": "all", "rules": [{"field": "genre", "op": "is", "value": "Electronic"}]},
        )
        self.assertEqual(self._titles(playlist_id), ["First Light", "Polaris"])
        playlist = self.db.playlist(playlist_id)
        self.assertTrue(playlist.smart)
        self.assertEqual(playlist.track_count, 2)

    def test_any_match_and_rating(self):
        drift = next(t for t in self.db.tracks("title") if t.title == "Drift")
        self.db.set_track_rating(drift.id, 5)
        playlist_id = self.db.create_smart_playlist(
            "Loved or old",
            {
                "match": "any",
                "rules": [
                    {"field": "rating", "op": "at_least", "value": 4},
                    {"field": "year", "op": "at_most", "value": 2021},
                ],
            },
        )
        self.assertEqual(self._titles(playlist_id), ["Drift", "First Light", "Polaris"])

    def test_unknown_fields_are_ignored(self):
        playlist_id = self.db.create_smart_playlist(
            "Everything",
            {"rules": [{"field": "sql", "op": "is", "value": "drop table"}]},
        )
        self.assertEqual(len(self._titles(playlist_id)), 3)

    def test_update_rules_changes_results(self):
        playlist_id = self.db.create_smart_playlist(
            "Electronic",
            {"rules": [{"field": "genre", "op": "is", "value": "Electronic"}]},
        )
        self.db.update_smart_playlist(
            playlist_id, {"rules": [{"field": "genre", "op": "is", "value": "Ambient"}]}
        )
        self.assertEqual(self._titles(playlist_id), ["Drift"])

    def test_smart_playlists_reject_added_tracks(self):
        playlist_id = self.db.create_smart_playlist("All", {})
        self.assertFalse(self.db.add_to_playlist(playlist_id, 1))


class RelinkTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_track(make_record("/music/gone.mp3", title="Gone"))

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_relink_keeps_id_and_updates_path(self):
        track = self.db.tracks()[0]
        moved = Path(self.tmp.name) / "moved.mp3"
        moved.write_bytes(b"music")
        self.assertTrue(self.db.update_track_path(track.id, str(moved)))
        updated = self.db.track(track.id)
        self.assertEqual(updated.path, str(moved))
        self.assertEqual(updated.size, 5)

    def test_relink_rejects_missing_or_duplicate_paths(self):
        track = self.db.tracks()[0]
        other = Path(self.tmp.name) / "other.mp3"
        other.write_bytes(b"x")
        self.db.upsert_track(make_record(str(other), title="Other"))
        self.assertFalse(
            self.db.update_track_path(track.id, str(Path(self.tmp.name) / "nope.mp3"))
        )
        self.assertFalse(self.db.update_track_path(track.id, str(other)))

if __name__ == "__main__":
    unittest.main()


class TrackFieldMappingTest(unittest.TestCase):
    def test_replaygain_and_stats_stay_out_of_stream_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "library.db")
            db.upsert_track(
                make_record(
                    "/music/tagged.mp3",
                    title="Tagged",
                    rg_track_gain=-6.5,
                    rg_track_peak=0.98,
                    rg_album_gain=-5.0,
                )
            )
            track = db.tracks()[0]
            self.assertAlmostEqual(track.rg_track_gain, -6.5)
            self.assertAlmostEqual(track.rg_track_peak, 0.98)
            self.assertAlmostEqual(track.rg_album_gain, -5.0)
            self.assertFalse(track.is_stream)
            self.assertFalse(track.is_radio)
            self.assertEqual(track.play_count, 0)
            self.assertIsNone(track.last_played)
            db.close()


class ArtistFavoriteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_track(make_record("/music/01 First Light.mp3", title="First Light"))
        self.db.upsert_track(
            make_record(
                "/music/02 Drift.mp3",
                title="Drift",
                album="Static Bloom",
                artist="Vela",
                albumartist="Vela",
            )
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def _artist(self, name: str):
        return next(artist for artist in self.db.artists() if artist.name == name)

    def test_set_artist_favorite_round_trip(self):
        artist = self._artist("Aurora Fields")
        self.assertFalse(artist.favorite)
        self.db.set_artist_favorite(artist.id, True)
        self.assertTrue(self.db.artist(artist.id).favorite)
        favourites = self.db.favorite_artists()
        self.assertEqual([a.name for a in favourites], ["Aurora Fields"])
        self.assertTrue(favourites[0].favorite)
        self.assertEqual(favourites[0].track_count, 1)
        self.assertEqual(favourites[0].album_count, 1)

        self.db.set_artist_favorite(artist.id, False)
        self.assertEqual(self.db.favorite_artists(), [])
        self.assertFalse(self.db.artist(artist.id).favorite)

    def test_artists_are_not_favourite_by_default(self):
        self.assertTrue(all(artist.favorite is False for artist in self.db.artists()))

    def test_migration_adds_favorite_to_existing_artists_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            conn = sqlite3.connect(path)
            conn.executescript(
                """
                CREATE TABLE artists (
                    id         INTEGER PRIMARY KEY,
                    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    image_path TEXT
                );
                INSERT INTO artists (id, name) VALUES (1, 'Old Artist');
                """
            )
            conn.commit()
            conn.close()

            db = Database(path)
            artist = db.artist(1)
            db.close()

            self.assertIsNotNone(artist)
            self.assertIs(artist.favorite, False)

            conn = sqlite3.connect(path)
            columns = {row[1] for row in conn.execute("PRAGMA table_info(artists)")}
            conn.close()
            self.assertIn("favorite", columns)


class PlaybackStateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_tracks(
            [
                make_record("/music/one.mp3", title="One"),
                make_record("/music/two.mp3", title="Two"),
            ]
        )
        self.ids = [track.id for track in self.db.tracks("title")]

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_empty_state_loads_as_none(self):
        self.assertIsNone(self.db.load_playback_state())

    def test_round_trip(self):
        self.db.save_playback_state(self.ids, 1, 42.5)
        state = self.db.load_playback_state()
        self.assertIsNotNone(state)
        self.assertEqual(state["track_ids"], self.ids)
        self.assertEqual(state["index"], 1)
        self.assertAlmostEqual(state["position"], 42.5)
        self.assertGreater(state["updated_at"], 0)

    def test_replacement_keeps_a_single_row(self):
        self.db.save_playback_state(self.ids, 0, 5.0)
        first = self.db.load_playback_state()
        self.db.save_playback_state([self.ids[1]], 0, 9.0)
        second = self.db.load_playback_state()
        self.assertEqual(second["track_ids"], [self.ids[1]])
        self.assertAlmostEqual(second["position"], 9.0)
        self.assertGreaterEqual(second["updated_at"], first["updated_at"])

    def test_index_and_position_are_clamped(self):
        self.db.save_playback_state(self.ids, 99, -3.0)
        state = self.db.load_playback_state()
        self.assertEqual(state["index"], len(self.ids) - 1)
        self.assertAlmostEqual(state["position"], 0.0)

        self.db.save_playback_state([], 5, 10.0)
        state = self.db.load_playback_state()
        self.assertEqual(state["track_ids"], [])
        self.assertEqual(state["index"], 0)

    def test_clear_removes_the_state(self):
        self.db.save_playback_state(self.ids, 0, 1.0)
        self.db.clear_playback_state()
        self.assertIsNone(self.db.load_playback_state())


class RecentAlbumsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_tracks(
            [
                make_record("/music/first.mp3", title="First Light", duration=180.0),
                make_record("/music/polaris.mp3", title="Polaris", track_no=2, duration=200.0),
            ]
        )
        time.sleep(0.01)
        self.db.upsert_tracks(
            [
                make_record(
                    "/music/drift.mp3",
                    title="Drift",
                    album="Static Bloom",
                    artist="Vela",
                    albumartist="Vela",
                    duration=240.0,
                )
            ]
        )
        self.by_title = {track.title: track for track in self.db.tracks("title")}

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_recent_albums_are_ordered_by_last_played(self):
        self.db.record_play(self.by_title["First Light"].id, 100.0, completed=True)
        time.sleep(0.01)
        self.db.record_play(self.by_title["Drift"].id, 100.0, completed=True)

        albums = self.db.recent_albums()
        self.assertEqual([album.title for album in albums], ["Static Bloom", "Northern Lights"])
        self.assertEqual(albums[0].artist, "Vela")
        self.assertEqual(albums[0].track_count, 1)
        self.assertAlmostEqual(albums[0].duration, 240.0)

        northern = albums[1]
        self.assertEqual(northern.artist, "Aurora Fields")
        self.assertEqual(northern.track_count, 2)
        self.assertAlmostEqual(northern.duration, 380.0)

        self.assertEqual([album.title for album in self.db.recent_albums(limit=1)],
                         ["Static Bloom"])

    def test_recent_albums_ignore_unplayed_albums(self):
        self.assertEqual(self.db.recent_albums(), [])
        self.db.record_play(self.by_title["Polaris"].id, 100.0, completed=True)
        self.assertEqual([album.title for album in self.db.recent_albums()],
                         ["Northern Lights"])

    def test_recently_added_albums_are_newest_first(self):
        albums = self.db.recently_added_albums()
        self.assertEqual([album.title for album in albums], ["Static Bloom", "Northern Lights"])
        self.assertEqual([album.title for album in self.db.recently_added_albums(limit=1)],
                         ["Static Bloom"])

    def test_recent_skipped_ids_exclude_completed_plays(self):
        self.db.record_play(self.by_title["First Light"].id, 3.0, skipped=True)
        time.sleep(0.01)
        self.db.record_play(self.by_title["Polaris"].id, 100.0, completed=True)
        time.sleep(0.01)
        self.db.record_play(self.by_title["Drift"].id, 3.0, skipped=True)

        skipped = self.db.recent_skipped_ids()
        self.assertEqual(
            skipped, {self.by_title["First Light"].id, self.by_title["Drift"].id}
        )
        self.assertNotIn(self.by_title["Polaris"].id, skipped)
        self.assertEqual(self.db.recent_skipped_ids(limit=1), {self.by_title["Drift"].id})


class YearRangeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_tracks(
            [
                make_record("/music/old.mp3", title="Old", year=2019),
                make_record("/music/mid.mp3", title="Mid", year=2021),
                make_record("/music/new.mp3", title="New", year=2023),
                make_record("/music/none.mp3", title="Undated", year=None),
            ]
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_year_range_is_inclusive_and_title_ordered(self):
        self.assertEqual(
            [track.title for track in self.db.tracks_for_years(2021, 2023)],
            ["Mid", "New"],
        )
        self.assertEqual(
            [track.title for track in self.db.tracks_for_years(2019, 2021)],
            ["Mid", "Old"],
        )
        self.assertEqual(
            [track.title for track in self.db.tracks_for_years(2020, 2022)],
            ["Mid"],
        )
        self.assertEqual(self.db.tracks_for_years(2024, 2030), [])

    def test_year_range_limit(self):
        self.assertEqual(
            [track.title for track in self.db.tracks_for_years(2000, 2030, limit=2)],
            ["Mid", "New"],
        )


class RadioFavoriteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_radio_favourite_round_trip(self):
        self.assertEqual(self.db.radio_favorite_ids(), set())
        self.db.set_radio_favorite("bbc-radio-1", True)
        self.db.set_radio_favorite("bbc-radio-2", True)
        self.assertEqual(
            self.db.radio_favorite_ids(), {"bbc-radio-1", "bbc-radio-2"}
        )
        self.db.set_radio_favorite("bbc-radio-1", False)
        self.assertEqual(self.db.radio_favorite_ids(), {"bbc-radio-2"})

    def test_radio_favourite_rejects_an_empty_id(self):
        self.db.set_radio_favorite("", True)
        self.assertEqual(self.db.radio_favorite_ids(), set())


class MetadataSyncTest(unittest.TestCase):
    """Metadata edits address tracks by id and leave curation untouched."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.db.upsert_tracks(
            [
                make_record("/music/01 First Light.mp3", title="First Light"),
                make_record(
                    "/music/02 Polaris.mp3", title="Polaris", track_no=2, duration=200.0
                ),
                make_record(
                    "/music/03 Drift.mp3",
                    title="Drift",
                    album="Static Bloom",
                    artist="Vela",
                    albumartist="Vela",
                    genre="Ambient",
                    year=2023,
                    duration=240.0,
                ),
            ]
        )
        self.by_title = {track.title: track for track in self.db.tracks("title")}

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def _album(self, title: str):
        return next(album for album in self.db.albums() if album.title == title)

    def test_track_edit_keeps_id_curation_and_history(self):
        track = self.by_title["First Light"]
        playlist_id = self.db.create_playlist("Keep me")
        self.db.add_to_playlist(playlist_id, track.id)
        self.db.set_track_rating(track.id, 4)
        self.db.set_track_favorite(track.id, True)
        self.db.record_play(track.id, 200.0, completed=True)

        updated = self.db.update_track_metadata(
            track.id,
            {
                "title": "First Light (Edit)",
                "artist": "Nova",
                "album_artist": "Nova",
                "album": "New Sky",
                "track_no": 7,
                "disc_no": 2,
                "year": 2024,
                "genre": "Synthwave",
                "subgenre": "Retro",
            },
        )

        self.assertEqual(updated.id, track.id)
        self.assertEqual(updated.path, track.path)
        self.assertEqual(updated.rating, 4)
        self.assertTrue(updated.favorite)
        self.assertEqual(updated.title, "First Light (Edit)")
        self.assertEqual(updated.artist, "Nova")
        self.assertEqual(updated.album, "New Sky")
        self.assertEqual(updated.track_no, 7)
        self.assertEqual(updated.disc_no, 2)
        self.assertEqual(updated.year, 2024)
        self.assertEqual(updated.genre, "Synthwave")
        self.assertEqual(updated.subgenre, "Retro")
        self.assertEqual(updated.play_count, 1)
        self.assertEqual(self.db.playlist_tracks(playlist_id)[0].id, track.id)
        self.assertEqual([t.id for t in self.db.recently_played()], [track.id])

    def test_album_change_moves_only_the_edited_track(self):
        first = self.by_title["First Light"]
        polaris = self.by_title["Polaris"]

        moved = self.db.update_track_metadata(polaris.id, {"album": "Southern Lights"})

        self.assertEqual(moved.id, polaris.id)
        self.assertEqual(moved.album, "Southern Lights")
        self.assertNotEqual(moved.album_id, first.album_id)
        old = self.db.album(first.album_id)
        self.assertEqual(old.title, "Northern Lights")
        self.assertEqual(old.track_count, 1)
        self.assertEqual([t.title for t in self.db.album_tracks(first.album_id)],
                         ["First Light"])

        credited = self.db.update_track_metadata(polaris.id, {"album_artist": "Vela"})
        self.assertEqual(credited.album, "Southern Lights")
        self.assertEqual(self.db.album(credited.album_id).artist, "Vela")
        self.assertIsNone(self.db.album(moved.album_id))

    def test_album_metadata_updates_every_track_in_place(self):
        album = self._album("Northern Lights")
        self.db.set_album_rating(album.id, 5)
        self.db.set_album_favorite(album.id, True)

        affected = self.db.update_album_metadata(
            album.id,
            {
                "album": "Aurora Nights",
                "year": 2024,
                "genre": "Dream Pop",
                "subgenre": "Shoegaze",
            },
        )

        self.assertEqual(affected, 2)
        refreshed = self.db.album(album.id)
        self.assertEqual(refreshed.title, "Aurora Nights")
        self.assertEqual(refreshed.rating, 5)
        self.assertTrue(refreshed.favorite)
        self.assertEqual(refreshed.year, 2024)
        tracks = self.db.album_tracks(album.id)
        self.assertEqual([t.title for t in tracks], ["First Light", "Polaris"])
        self.assertTrue(
            all(t.year == 2024 and t.genre == "Dream Pop" for t in tracks)
        )
        self.assertTrue(all(t.subgenre == "Shoegaze" for t in tracks))

    def test_album_metadata_merges_into_an_existing_album(self):
        northern = self._album("Northern Lights")
        static = self._album("Static Bloom")
        self.db.set_album_rating(northern.id, 5)
        self.db.set_album_rating(static.id, 2)
        self.db.set_album_favorite(northern.id, True)

        affected = self.db.update_album_metadata(
            northern.id, {"album": "Static Bloom", "album_artist": "Vela"}
        )

        self.assertEqual(affected, 2)
        self.assertIsNone(self.db.album(northern.id))
        merged = self.db.album(static.id)
        self.assertEqual(merged.title, "Static Bloom")
        self.assertEqual(merged.track_count, 3)
        self.assertEqual(merged.rating, 5)
        self.assertTrue(merged.favorite)
        self.assertEqual(merged.year, 2023)
        self.assertEqual(
            {t.title for t in self.db.album_tracks(static.id)},
            {"First Light", "Polaris", "Drift"},
        )

        self.db.upsert_track(
            make_record(
                "/music/05 New.mp3",
                title="New",
                album="Static Bloom",
                artist="Vela",
                albumartist="Vela",
            )
        )
        self.assertEqual(self.db.album(static.id).track_count, 4)

    def test_empty_values_clear_and_none_leaves_alone(self):
        track = self.by_title["First Light"]

        updated = self.db.update_track_metadata(
            track.id,
            {
                "title": None,
                "artist": None,
                "album": None,
                "album_artist": None,
                "genre": "",
                "subgenre": "",
                "year": 0,
                "track_no": 0,
            },
        )

        self.assertIsNone(updated.genre)
        self.assertIsNone(updated.subgenre)
        self.assertIsNone(updated.year)
        self.assertIsNone(updated.track_no)
        self.assertEqual(updated.title, "First Light")
        self.assertEqual(updated.artist, "Aurora Fields")
        self.assertEqual(updated.album, "Northern Lights")
        self.assertIsNone(self.db.album(updated.album_id).year)

        album_id = updated.album_id
        self.db.update_album_metadata(album_id, {"art_path": "/covers/aurora.jpg"})
        self.assertEqual(self.db.album(album_id).art_path, "/covers/aurora.jpg")
        self.db.update_album_metadata(album_id, {"art_path": ""})
        self.assertIsNone(self.db.album(album_id).art_path)

    def test_orphan_cleanup_removes_unused_rows_and_is_idempotent(self):
        vela = next(artist for artist in self.db.artists() if artist.name == "Vela")
        static = self._album("Static Bloom")

        self.db.update_track_metadata(
            self.by_title["Drift"].id,
            {
                "artist": "Aurora Fields",
                "album_artist": "Aurora Fields",
                "album": "Northern Lights",
            },
        )
        self.assertIsNone(self.db.album(static.id))
        self.assertIsNone(self.db.artist(vela.id))
        self.assertEqual(self._album("Northern Lights").track_count, 3)

        conn = sqlite3.connect(self.db.path)
        conn.execute("INSERT INTO artists(name) VALUES('Ghost Artist')")
        ghost_artist = conn.execute(
            "SELECT id FROM artists WHERE name = 'Ghost Artist'"
        ).fetchone()[0]
        conn.execute("INSERT INTO albums(title, artist_id) VALUES('Ghost Album', NULL)")
        ghost_album = conn.execute(
            "SELECT id FROM albums WHERE title = 'Ghost Album'"
        ).fetchone()[0]
        conn.commit()
        conn.close()

        self.db.orphan_cleanup()
        self.assertIsNone(self.db.artist(ghost_artist))
        self.assertIsNone(self.db.album(ghost_album))
        self.assertEqual([a.name for a in self.db.artists()], ["Aurora Fields"])

        before = self.db.stats()
        self.db.orphan_cleanup()
        self.assertEqual(self.db.stats(), before)
        self.assertEqual([a.name for a in self.db.artists()], ["Aurora Fields"])

    def test_compilation_flags_follow_album_and_track_artists(self):
        self.db.upsert_track(
            make_record(
                "/music/04 Guest.mp3",
                title="Guest",
                album="Guest Mix",
                artist="Someone",
                albumartist="Various Artists",
            )
        )
        self.db.recompute_compilations()
        self.assertFalse(self._album("Northern Lights").is_compilation)
        self.assertTrue(self._album("Guest Mix").is_compilation)

        self.db.update_track_metadata(self.by_title["Polaris"].id, {"artist": "Vela"})
        self.assertTrue(self._album("Northern Lights").is_compilation)
        self.assertTrue(self._album("Guest Mix").is_compilation)

        self.db.update_track_metadata(
            self.by_title["Polaris"].id, {"artist": "Aurora Fields"}
        )
        self.assertFalse(self._album("Northern Lights").is_compilation)
        self.assertTrue(self._album("Guest Mix").is_compilation)

    def test_upsert_after_edits_uses_fresh_caches(self):
        northern = self._album("Northern Lights")
        self.db.update_album_metadata(northern.id, {"album": "Aurora Nights"})

        self.db.upsert_track(
            make_record("/music/05 New.mp3", title="New", album="Aurora Nights")
        )
        self.assertEqual(self._album("Aurora Nights").track_count, 3)
        self.assertEqual(
            len([a for a in self.db.albums() if a.title == "Aurora Nights"]), 1
        )

        self.db.upsert_track(
            make_record("/music/01 First Light.mp3", title="First Light")
        )
        self.assertEqual(self._album("Northern Lights").track_count, 1)
        self.assertEqual(self._album("Aurora Nights").track_count, 2)


class SyncDeviceTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "library.db"
        self.db = Database(self.path)
        self.db.upsert_track(make_record("/music/01 First Light.mp3", title="First Light"))
        self.db.upsert_track(
            make_record("/music/02 Polaris.mp3", title="Polaris", track_no=2)
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_device_crud_round_trip(self):
        device_id = self.db.create_sync_device("Pixel 8", "hash-1")
        self.assertRegex(device_id, r"^dev_[0-9a-f]{16}$")
        self.assertNotEqual(self.db.create_sync_device("Tablet", "hash-2"), device_id)

        device = self.db.sync_device(device_id)
        self.assertIsNotNone(device)
        self.assertEqual(device["name"], "Pixel 8")
        self.assertEqual(device["token_hash"], "hash-1")
        self.assertEqual(device["settings"], {})
        self.assertIsNone(device["last_seen"])
        self.assertIsNone(device["last_sync"])
        self.assertIsNone(self.db.sync_device("missing"))

        self.db.update_sync_device(
            device_id, name="Pixel 9", last_seen=123.0, settings={"wifi": False}
        )
        device = self.db.sync_device(device_id)
        self.assertEqual(device["name"], "Pixel 9")
        self.assertAlmostEqual(device["last_seen"], 123.0)
        self.assertEqual(device["settings"], {"wifi": False})

        devices = self.db.sync_devices()
        self.assertEqual(len(devices), 2)
        self.assertEqual(devices[0]["name"], "Tablet")

        with self.assertRaises(ValueError):
            self.db.update_sync_device(device_id, secret="nope")

        self.db.delete_sync_device(device_id)
        self.assertIsNone(self.db.sync_device(device_id))
        self.assertEqual([d["name"] for d in self.db.sync_devices()], ["Tablet"])

    def test_delete_device_cascades_profiles_reports_and_runs(self):
        device_id = self.db.create_sync_device("Pixel", "hash")
        tracks = self.db.tracks("title")
        self.db.set_sync_selection(device_id, {"all_tracks": True})
        self.db.save_sync_report(
            device_id,
            [{"track_id": tracks[0].id, "play_count": 2, "last_played": 10.0}],
        )
        self.db.record_sync_run(device_id, "ok", bytes_sent=100, tracks=1)

        self.db.delete_sync_device(device_id)

        counts = {
            table: self.db._conn.execute(
                f"SELECT COUNT(*) AS n FROM {table} WHERE device_id = ?", (device_id,)
            ).fetchone()["n"]
            for table in ("sync_profiles", "sync_reports", "sync_runs")
        }
        self.assertEqual(counts, {"sync_profiles": 0, "sync_reports": 0, "sync_runs": 0})

    def test_selection_round_trip(self):
        device_id = self.db.create_sync_device("Pixel", "hash")
        self.assertEqual(self.db.sync_selection(device_id), {})
        selection = {
            "all_tracks": False,
            "playlist_ids": [1, 2],
            "album_ids": [3],
            "artist_ids": [],
        }
        self.db.set_sync_selection(device_id, selection)
        self.assertEqual(self.db.sync_selection(device_id), selection)
        self.db.set_sync_selection(device_id, {"all_tracks": True})
        self.assertEqual(self.db.sync_selection(device_id), {"all_tracks": True})

    def test_report_upsert_merges_play_count_and_last_played(self):
        device_id = self.db.create_sync_device("Pixel", "hash")
        first, second = self.db.tracks("title")

        self.db._conn.execute(
            "UPDATE tracks SET play_count = 4 WHERE id = ?", (first.id,)
        )
        self.db._conn.commit()

        applied = self.db.save_sync_report(
            device_id,
            [
                {"track_id": first.id, "play_count": 3, "last_played": 100.0,
                 "rating": 4, "favorite": 1, "updated_at": 100.0},
                {"track_id": second.id, "play_count": 2, "last_played": 50.0,
                 "updated_at": 50.0},
            ],
        )
        self.assertEqual(applied, 2)

        report = {row["track_id"]: row for row in self.db.sync_report(device_id)}
        self.assertEqual(report[first.id]["play_count"], 3)
        self.assertEqual(report[first.id]["last_played"], 100.0)
        self.assertEqual(report[first.id]["rating"], 4)
        self.assertEqual(report[first.id]["favorite"], 1)

        track = next(t for t in self.db.tracks("title") if t.id == first.id)
        self.assertEqual(track.play_count, 4)
        self.assertAlmostEqual(track.last_played, 100.0)

        never_lower = self.db.save_sync_report(
            device_id,
            [{"track_id": first.id, "play_count": 1, "last_played": 40.0,
              "rating": 1, "favorite": 0, "updated_at": 40.0}],
        )
        self.assertEqual(never_lower, 1)
        report = {row["track_id"]: row for row in self.db.sync_report(device_id)}
        self.assertEqual(report[first.id]["play_count"], 3)
        self.assertEqual(report[first.id]["last_played"], 100.0)
        # Older report does not overwrite newer curation values.
        self.assertEqual(report[first.id]["rating"], 4)
        self.assertEqual(report[first.id]["favorite"], 1)

        self.db.save_sync_report(
            device_id,
            [{"track_id": first.id, "play_count": 9, "last_played": 300.0,
              "rating": 2, "favorite": 0, "updated_at": 300.0}],
        )
        report = {row["track_id"]: row for row in self.db.sync_report(device_id)}
        self.assertEqual(report[first.id]["play_count"], 9)
        self.assertEqual(report[first.id]["last_played"], 300.0)
        self.assertEqual(report[first.id]["rating"], 2)
        track = next(t for t in self.db.tracks("title") if t.id == first.id)
        self.assertEqual(track.play_count, 9)
        self.assertAlmostEqual(track.last_played, 300.0)

    def test_report_merges_rating_and_favorite_onto_the_library(self):
        device_id = self.db.create_sync_device("Pixel", "hash")
        track = self.db.tracks("title")[0]
        self.assertEqual(track.rating, 0)
        self.assertFalse(track.favorite)

        self.db.save_sync_report(
            device_id,
            [{"track_id": track.id, "rating": 5, "favorite": 1, "updated_at": 200.0}],
        )
        merged = next(t for t in self.db.tracks("title") if t.id == track.id)
        self.assertEqual(merged.rating, 5)
        self.assertTrue(merged.favorite)

        # A newer desktop edit wins over a stale phone report.
        self.db.set_track_rating(track.id, 3)
        self.db.save_sync_report(
            device_id,
            [{"track_id": track.id, "rating": 1, "favorite": 0, "updated_at": 100.0}],
        )
        kept = next(t for t in self.db.tracks("title") if t.id == track.id)
        self.assertEqual(kept.rating, 3)
        self.assertTrue(kept.favorite)

        # A phone edit after that desktop edit wins again.
        self.db.save_sync_report(
            device_id,
            [{"track_id": track.id, "rating": 2, "favorite": 0, "updated_at": 9e9}],
        )
        applied = next(t for t in self.db.tracks("title") if t.id == track.id)
        self.assertEqual(applied.rating, 2)
        self.assertFalse(applied.favorite)

    def test_report_ignores_unknown_tracks(self):
        device_id = self.db.create_sync_device("Pixel", "hash")
        self.assertEqual(
            self.db.save_sync_report(device_id, [{"track_id": 9999, "play_count": 2}]),
            0,
        )

    def test_run_records(self):
        device_id = self.db.create_sync_device("Pixel", "hash")
        running = self.db.record_sync_run(device_id, "running")
        finished = self.db.record_sync_run(
            device_id, "ok", bytes_sent=2048, tracks=3
        )
        self.assertGreater(finished, running)
        rows = self.db._conn.execute(
            "SELECT status, bytes, tracks, finished_at FROM sync_runs ORDER BY id"
        ).fetchall()
        self.assertEqual(rows[0]["status"], "running")
        self.assertIsNone(rows[0]["finished_at"])
        self.assertEqual(rows[1]["status"], "ok")
        self.assertEqual(rows[1]["bytes"], 2048)
        self.assertEqual(rows[1]["tracks"], 3)
        self.assertIsNotNone(rows[1]["finished_at"])

    def test_hash_cache_round_trip_and_update(self):
        self.assertEqual(self.db.sync_hashes(), {})
        self.db.set_sync_hash("/music/01 First Light.mp3", 111, 222, "abc")
        self.assertEqual(
            self.db.sync_hashes(),
            {"/music/01 First Light.mp3": (111, 222, "abc")},
        )
        self.db.set_sync_hash("/music/01 First Light.mp3", 333, 444, "def")
        self.assertEqual(
            self.db.sync_hashes(),
            {"/music/01 First Light.mp3": (333, 444, "def")},
        )


class CurationTimestampTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "library.db"
        self.db = Database(self.path)
        self.db.upsert_track(make_record("/music/01 First Light.mp3", title="First Light"))

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def _timestamp(self, table: str, row_id: int) -> float:
        return self.db._conn.execute(
            f"SELECT curation_updated_at FROM {table} WHERE id = ?", (row_id,)
        ).fetchone()["curation_updated_at"]

    def test_track_rating_and_favorite_set_timestamp(self):
        track = self.db.tracks()[0]
        self.assertEqual(self._timestamp("tracks", track.id), 0)
        before = time.time()
        self.db.set_track_rating(track.id, 5)
        after = time.time()
        stamp = self._timestamp("tracks", track.id)
        self.assertGreaterEqual(stamp, before)
        self.assertLessEqual(stamp, after)

        self.db._conn.execute(
            "UPDATE tracks SET curation_updated_at = 0 WHERE id = ?", (track.id,)
        )
        self.db._conn.commit()
        self.db.set_track_favorite(track.id, True)
        self.assertGreater(self._timestamp("tracks", track.id), 0)
        self.assertTrue(self.db.track(track.id).favorite)

    def test_album_rating_and_favorite_set_timestamp(self):
        album = self.db.albums()[0]
        self.assertEqual(self._timestamp("albums", album.id), 0)
        self.db.set_album_rating(album.id, 4)
        self.assertGreater(self._timestamp("albums", album.id), 0)
        self.db._conn.execute(
            "UPDATE albums SET curation_updated_at = 0 WHERE id = ?", (album.id,)
        )
        self.db._conn.commit()
        self.db.set_album_favorite(album.id, True)
        self.assertGreater(self._timestamp("albums", album.id), 0)
        self.assertTrue(next(a for a in self.db.albums() if a.id == album.id).favorite)

    def test_artist_favorite_sets_timestamp(self):
        artist = self.db.artists()[0]
        self.assertEqual(self._timestamp("artists", artist.id), 0)
        self.db.set_artist_favorite(artist.id, True)
        self.assertGreater(self._timestamp("artists", artist.id), 0)
        self.assertTrue(self.db.artist(artist.id).favorite)


class SyncMigrationTest(unittest.TestCase):
    OLD_SCHEMA = """
        CREATE TABLE artists (
            id         INTEGER PRIMARY KEY,
            name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
            image_path TEXT,
            favorite   INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE albums (
            id             INTEGER PRIMARY KEY,
            title          TEXT NOT NULL COLLATE NOCASE,
            artist_id      INTEGER REFERENCES artists(id) ON DELETE SET NULL,
            year           INTEGER,
            art_path       TEXT,
            is_compilation INTEGER NOT NULL DEFAULT 0,
            release_type   TEXT,
            rating         INTEGER NOT NULL DEFAULT 0,
            favorite       INTEGER NOT NULL DEFAULT 0,
            UNIQUE (title, artist_id)
        );
        CREATE TABLE tracks (
            id         INTEGER PRIMARY KEY,
            path       TEXT NOT NULL UNIQUE,
            title      TEXT NOT NULL COLLATE NOCASE,
            artist_id  INTEGER REFERENCES artists(id) ON DELETE SET NULL,
            album_id   INTEGER REFERENCES albums(id) ON DELETE SET NULL,
            track_no   INTEGER,
            disc_no    INTEGER,
            genre      TEXT COLLATE NOCASE,
            subgenre   TEXT COLLATE NOCASE,
            rating     INTEGER NOT NULL DEFAULT 0,
            favorite   INTEGER NOT NULL DEFAULT 0,
            year       INTEGER,
            duration   REAL,
            bitrate    INTEGER,
            samplerate INTEGER,
            channels   INTEGER,
            size       INTEGER,
            mtime      REAL,
            added_at   REAL NOT NULL DEFAULT 0,
            rg_track_gain REAL,
            rg_track_peak REAL,
            rg_album_gain REAL,
            play_count INTEGER NOT NULL DEFAULT 0,
            last_played REAL
        );
        INSERT INTO artists (id, name) VALUES (1, 'Old Artist');
        INSERT INTO albums (id, title, artist_id) VALUES (1, 'Old Album', 1);
        INSERT INTO tracks (id, path, title, artist_id, album_id)
        VALUES (1, '/music/old.mp3', 'Old Song', 1, 1);
    """

    def test_old_database_upgrades_in_place_without_rescan(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            conn = sqlite3.connect(path)
            conn.executescript(self.OLD_SCHEMA)
            conn.commit()
            conn.close()

            db = Database(path)
            try:
                self.assertEqual(db.stats()["tracks"], 1)
                for table in ("tracks", "albums", "artists"):
                    columns = {
                        row["name"]
                        for row in db._conn.execute(f"PRAGMA table_info({table})")
                    }
                    self.assertIn("curation_updated_at", columns)

                self.assertEqual(db.stats()["tracks"], 1)
                track = db.tracks()[0]
                stamp = db._conn.execute(
                    "SELECT curation_updated_at FROM tracks WHERE id = ?",
                    (track.id,),
                ).fetchone()["curation_updated_at"]
                self.assertEqual(stamp, 0)
                db.set_track_rating(track.id, 3)
                self.assertGreater(
                    db._conn.execute(
                        "SELECT curation_updated_at FROM tracks WHERE id = ?",
                        (track.id,),
                    ).fetchone()["curation_updated_at"],
                    0,
                )

                tables = {
                    row["name"]
                    for row in db._conn.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                for table in (
                    "sync_devices",
                    "sync_profiles",
                    "sync_hashes",
                    "sync_reports",
                    "sync_runs",
                ):
                    self.assertIn(table, tables)

                device_id = db.create_sync_device("Old Phone", "hash")
                self.assertIsNotNone(db.sync_device(device_id))
            finally:
                db.close()

            # Reopening an already-migrated database is a no-op.
            db = Database(path)
            try:
                self.assertEqual(db.stats()["tracks"], 1)
                columns = {
                    row["name"]
                    for row in db._conn.execute("PRAGMA table_info(tracks)")
                }
                self.assertIn("curation_updated_at", columns)
            finally:
                db.close()


class SyncHashCacheTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "library.db")

    def test_the_cache_is_loaded_once_and_kept_up_to_date(self):
        db = self.db
        self.assertEqual(db.sync_hashes(), {})
        db.set_sync_hash("/music/a.mp3", 1, 10, "abc")
        # Same mapping object: the manifest hashes 9000 tracks per run and must
        # not re-read the whole table for each one.
        self.assertIs(db.sync_hashes(), db.sync_hashes())
        self.assertEqual(db.sync_hashes()["/music/a.mp3"], (1, 10, "abc"))
        db.set_sync_hash("/music/a.mp3", 2, 20, "def")
        self.assertEqual(db.sync_hashes()["/music/a.mp3"], (2, 20, "def"))


class StaleSyncRunTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.device_id = self.db.create_sync_device("Pixel", "hash")

    def test_a_run_left_open_is_closed_on_the_next_start(self):
        self.db.record_sync_run(self.device_id, "running")
        self.assertEqual(self.db.close_stale_sync_runs(), 1)
        row = self.db._conn.execute(
            "SELECT status, finished_at FROM sync_runs"
        ).fetchone()
        self.assertEqual(row["status"], "interrupted")
        self.assertIsNotNone(row["finished_at"])
        # Nothing left to do the second time.
        self.assertEqual(self.db.close_stale_sync_runs(), 0)
