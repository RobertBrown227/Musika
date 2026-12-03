"""Curation backup and restore tests (no audio, no display, no network)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from musika.backup import (
    SCHEMA,
    export_curation,
    import_curation,
    preview_import,
)
from musika.config import Config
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


def default_records() -> list[dict]:
    return [
        make_record("/music/aurora/01 First Light.mp3", title="First Light", duration=180.0),
        make_record(
            "/music/aurora/02 Polaris.mp3", title="Polaris", track_no=2, duration=200.0
        ),
        make_record(
            "/music/vela/03 Drift.mp3",
            title="Drift",
            artist="Vela",
            albumartist="Vela",
            album="Static Bloom",
            genre="Ambient",
            year=2023,
            duration=240.0,
        ),
    ]


class BackupTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / "library.db")
        self.db.upsert_tracks(default_records())
        self.config = Config(self.root / "config.json")
        self.backup = self.root / "curation.json"

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    # ------------------------------------------------------------- helpers
    def track(self, title: str):
        return next(track for track in self.db.tracks() if track.title == title)

    def other_library(self, name: str) -> tuple[Database, Config]:
        database = Database(self.root / f"{name}.db")
        database.upsert_tracks(default_records())
        return database, Config(self.root / f"{name}-config.json")

    # -------------------------------------------------------------- export
    def test_round_trip_ratings_favourites_playlists_and_rules(self):
        first = self.track("First Light")
        drift = self.track("Drift")
        self.db.set_track_rating(first.id, 5)
        self.db.set_track_favorite(first.id, True)
        self.db.set_track_rating(drift.id, 3)

        album = next(a for a in self.db.albums() if a.title == "Northern Lights")
        self.db.set_album_rating(album.id, 4)
        self.db.set_album_favorite(album.id, True)
        artist = next(a for a in self.db.artists() if a.name == "Aurora Fields")
        self.db.set_artist_favorite(artist.id, True)

        playlist_id = self.db.create_playlist("Evening")
        self.db.add_to_playlist(playlist_id, drift.id)
        self.db.add_to_playlist(playlist_id, first.id)
        rules = {
            "match": "any",
            "rules": [{"field": "genre", "op": "is", "value": "Electronic"}],
            "sort": "rating",
            "limit": 100,
        }
        self.db.create_smart_playlist("Electronic", rules)

        payload = export_curation(self.backup, db=self.db, config=self.config)
        self.assertEqual(payload["schema"], SCHEMA)
        self.assertEqual(payload["counts"]["tracks"], 3)
        self.assertEqual(payload["counts"]["playlists"], 2)
        self.assertIn("exported_at", payload)
        smart_export = next(p for p in payload["playlists"] if p["smart"])
        self.assertEqual(smart_export["rules"]["match"], "any")

        stored = json.loads(self.backup.read_text(encoding="utf-8"))
        smart_entry = next(p for p in stored["playlists"] if p["smart"])
        self.assertIsInstance(smart_entry["rules"], dict)

        target, target_config = self.other_library("restored")
        try:
            report = import_curation(
                self.backup, db=target, config=target_config
            )
            self.assertEqual(report.matched, 3)
            self.assertEqual(report.unmatched, 0)
            self.assertEqual(report.playlists_created, 2)
            self.assertEqual(report.playlists_updated, 0)

            restored = target.track_by_path(first.path)
            self.assertEqual(restored.rating, 5)
            self.assertTrue(restored.favorite)
            self.assertEqual(target.track_by_path(drift.path).rating, 3)

            restored_album = next(a for a in target.albums() if a.title == "Northern Lights")
            self.assertEqual(restored_album.rating, 4)
            self.assertTrue(restored_album.favorite)
            restored_artist = next(a for a in target.artists() if a.name == "Aurora Fields")
            self.assertTrue(restored_artist.favorite)

            evening = next(p for p in target.playlists() if p.name == "Evening")
            titles = [track.title for track in target.playlist_tracks(evening.id)]
            self.assertEqual(titles, ["Drift", "First Light"])

            electronic = next(p for p in target.playlists() if p.name == "Electronic")
            self.assertTrue(electronic.smart)
            self.assertEqual(json.loads(electronic.rules)["limit"], 100)
            self.assertEqual(
                [t.title for t in target.playlist_tracks(electronic.id)],
                ["First Light", "Polaris"],
            )
        finally:
            target.close()

    # -------------------------------------------------------- merge/replace
    def test_merge_keeps_conflicts_and_fills_missing_values(self):
        first = self.track("First Light")
        drift = self.track("Drift")
        self.db.set_track_rating(first.id, 5)
        self.db.set_track_favorite(first.id, True)
        self.db.set_track_rating(drift.id, 4)
        export_curation(self.backup, db=self.db, config=self.config)

        target, target_config = self.other_library("target")
        try:
            target.set_track_rating(target.track_by_path(first.path).id, 2)

            report = import_curation(self.backup, db=target, config=target_config)
            self.assertEqual(report.matched, 3)
            kept = target.track_by_path(first.path)
            self.assertEqual(kept.rating, 2)
            self.assertTrue(kept.favorite)
            self.assertEqual(target.track_by_path(drift.path).rating, 4)

            import_curation(
                self.backup, replace=True, db=target, config=target_config
            )
            self.assertEqual(target.track_by_path(first.path).rating, 5)
        finally:
            target.close()

    def test_playlist_merge_appends_and_replace_rewrites_order(self):
        first = self.track("First Light")
        second = self.track("Polaris")
        third = self.track("Drift")

        playlist_id = self.db.create_playlist("Order")
        self.db.add_to_playlist(playlist_id, second.id)
        self.db.add_to_playlist(playlist_id, first.id)
        export_curation(self.backup, db=self.db, config=self.config)

        target, target_config = self.other_library("order")
        try:
            target_playlist = target.create_playlist("Order")
            target.add_to_playlist(target_playlist, third.id)
            target.add_to_playlist(target_playlist, second.id)

            report = import_curation(self.backup, db=target, config=target_config)
            self.assertEqual(report.playlists_created, 0)
            self.assertEqual(report.playlists_updated, 1)
            self.assertEqual(
                [t.title for t in target.playlist_tracks(target_playlist)],
                ["Drift", "Polaris", "First Light"],
            )
            self.assertEqual(
                len([p for p in target.playlists() if p.name == "Order"]), 1
            )

            import_curation(
                self.backup, replace=True, db=target, config=target_config
            )
            self.assertEqual(
                [t.title for t in target.playlist_tracks(target_playlist)],
                ["Polaris", "First Light"],
            )
        finally:
            target.close()

    def test_smart_playlist_keeps_local_rules_on_merge(self):
        self.db.create_smart_playlist(
            "Electronic",
            {"match": "all", "rules": [{"field": "genre", "op": "is", "value": "Ambient"}]},
        )
        export_curation(self.backup, db=self.db, config=self.config)

        target, target_config = self.other_library("smart")
        try:
            target_playlist = target.create_smart_playlist(
                "Electronic",
                {"match": "all", "rules": [{"field": "year", "op": "is", "value": 2021}]},
            )
            report = import_curation(self.backup, db=target, config=target_config)
            self.assertEqual(report.playlists_updated, 0)
            self.assertTrue(
                any("different rules" in warning for warning in report.warnings)
            )
            kept = target.playlist(target_playlist)
            self.assertEqual(json.loads(kept.rules)["rules"][0]["field"], "year")
        finally:
            target.close()

    # ---------------------------------------------------------- matching
    def test_fingerprint_matches_a_moved_file(self):
        first = self.track("First Light")
        self.db.set_track_rating(first.id, 5)
        self.db.set_track_favorite(first.id, True)
        export_curation(self.backup, db=self.db, config=self.config)

        target = Database(self.root / "moved.db")
        try:
            target.upsert_track(
                make_record("/moved/first-light.mp3", title="First Light", duration=180.0)
            )
            report = import_curation(
                self.backup, db=target, config=Config(self.root / "moved-config.json")
            )
            self.assertEqual(report.matched, 1)
            self.assertEqual(report.unmatched, 2)
            moved = target.track_by_path("/moved/first-light.mp3")
            self.assertEqual(moved.rating, 5)
            self.assertTrue(moved.favorite)
        finally:
            target.close()

    def test_ambiguous_fingerprint_is_reported_and_not_applied(self):
        first = self.track("First Light")
        self.db.set_track_rating(first.id, 5)
        export_curation(self.backup, db=self.db, config=self.config)

        target = Database(self.root / "ambiguous.db")
        try:
            target.upsert_tracks(
                [
                    make_record("/dup/a.mp3", title="First Light", duration=180.0),
                    make_record("/dup/b.mp3", title="First Light", duration=180.0),
                ]
            )
            report = import_curation(
                self.backup, db=target, config=Config(self.root / "ambiguous-config.json")
            )
            self.assertEqual(report.matched, 0)
            self.assertGreaterEqual(report.skipped, 1)
            ambiguous = next(
                entry for entry in report.ambiguous_tracks if entry["title"] == "First Light"
            )
            self.assertEqual(len(ambiguous["candidates"]), 2)
            for path in ("/dup/a.mp3", "/dup/b.mp3"):
                self.assertEqual(target.track_by_path(path).rating, 0)
        finally:
            target.close()

    def test_unmatched_track_is_reported_with_path_and_title(self):
        export_curation(self.backup, db=self.db, config=self.config)

        target = Database(self.root / "empty.db")
        try:
            report = import_curation(
                self.backup, db=target, config=Config(self.root / "empty-config.json")
            )
            self.assertEqual(report.matched, 0)
            self.assertEqual(report.unmatched, 3)
            labels = {entry["title"]: entry["path"] for entry in report.unmatched_tracks}
            self.assertEqual(labels["First Light"], "/music/aurora/01 First Light.mp3")
        finally:
            target.close()

    # ----------------------------------------------------------- history
    def test_history_is_only_exported_and_imported_on_request(self):
        first = self.track("First Light")
        self.db.record_play(first.id, 170.0, completed=True)
        self.db.record_play(first.id, 175.0, completed=True)

        without = export_curation(
            self.root / "no-history.json", db=self.db, config=self.config
        )
        self.assertNotIn("play_events", without)
        with_history = export_curation(
            self.root / "with-history.json",
            include_history=True,
            db=self.db,
            config=self.config,
        )
        self.assertIn("play_events", with_history)
        self.assertEqual(len(with_history["play_events"]), 1)

        target, target_config = self.other_library("history")
        try:
            report = import_curation(
                self.root / "with-history.json", db=target, config=target_config
            )
            self.assertEqual(report.history_imported, 0)
            self.assertEqual(target.track_by_path(first.path).play_count, 0)

            report = import_curation(
                self.root / "with-history.json",
                include_history=True,
                db=target,
                config=target_config,
            )
            self.assertEqual(report.history_imported, 1)
            restored = target.track_by_path(first.path)
            self.assertEqual(restored.play_count, 2)
            self.assertIsNotNone(restored.last_played)
        finally:
            target.close()

    # ----------------------------------------------------------- secrets
    def test_settings_apply_only_on_replace(self):
        self.config.set("volume", 0.33)
        self.config.set("grid_scale", 1.1)
        self.config.set("color_scheme", "dark")
        export_curation(self.backup, db=self.db, config=self.config)

        target_config = Config(self.root / "settings-config.json")
        report = import_curation(self.backup, db=self.db, config=target_config)
        self.assertEqual(target_config.get("volume"), 0.8)
        self.assertEqual(target_config.get("grid_scale"), 1.0)
        self.assertTrue(any("Settings were not applied" in w for w in report.warnings))

        import_curation(
            self.backup, replace=True, db=self.db, config=target_config
        )
        self.assertEqual(target_config.get("volume"), 0.33)
        self.assertEqual(target_config.get("grid_scale"), 1.1)
        self.assertEqual(target_config.get("color_scheme"), "dark")

    def test_export_omits_secrets_sessions_and_music_dirs(self):
        self.config.set("assistant_session", "sk-fake-key-9f8e7d")
        self.config.set("assistant_model", "secret-model-name")
        self.config.set("music_dirs", ["/home/example/Secret Music"])
        self.config.set("opencode_bin", "/secret/bin/opencode")
        self.config.set("ytdlp_bin", "/secret/bin/ytdlp")
        self.config.set("stream_cache_mb", 999)
        self.config.set("volume", 0.42)
        self.config.set("grid_scale", 1.2)

        payload = export_curation(self.backup, db=self.db, config=self.config)
        text = self.backup.read_text(encoding="utf-8")
        for forbidden in (
            "sk-fake-key",
            "assistant_session",
            "assistant_model",
            "music_dirs",
            "opencode_bin",
            "ytdlp_bin",
            "stream_cache_mb",
            "/home/example/Secret Music",
        ):
            self.assertNotIn(forbidden, text)

        self.assertEqual(payload["settings"]["volume"], 0.42)
        self.assertEqual(payload["settings"]["grid_scale"], 1.2)
        self.assertNotIn("assistant_session", payload["settings"])

    # ----------------------------------------------------------- preview
    def test_preview_reports_without_mutating_anything(self):
        first = self.track("First Light")
        self.db.set_track_rating(first.id, 5)
        export_curation(self.backup, db=self.db, config=self.config)
        self.db.set_track_rating(first.id, 0)
        backup_bytes = self.backup.read_bytes()
        before = [
            (track.id, track.rating, track.favorite, track.play_count)
            for track in self.db.tracks()
        ]
        before_playlists = [(p.id, p.name, p.smart) for p in self.db.playlists()]

        preview = preview_import(self.backup, db=self.db, config=self.config)
        self.assertEqual(preview["schema"], SCHEMA)
        self.assertIn("exported_at", preview)
        self.assertEqual(preview["counts"]["tracks"], 3)
        self.assertEqual(preview["would_match"]["tracks"]["matched"], 3)
        self.assertEqual(preview["would_match"]["tracks"]["unmatched"], 0)
        self.assertGreaterEqual(preview["merge"]["ratings"], 1)
        self.assertGreaterEqual(preview["replace"]["ratings"], 1)
        self.assertFalse(preview["merge"]["settings_applied"])
        self.assertTrue(preview["replace"]["settings_applied"])

        after = [
            (track.id, track.rating, track.favorite, track.play_count)
            for track in self.db.tracks()
        ]
        self.assertEqual(after, before)
        self.assertEqual(
            [(p.id, p.name, p.smart) for p in self.db.playlists()], before_playlists
        )
        self.assertEqual(self.backup.read_bytes(), backup_bytes)

    # ------------------------------------------------------------ errors
    def test_rejects_corrupt_json_and_unknown_schema(self):
        corrupt = self.root / "corrupt.json"
        corrupt.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            preview_import(corrupt, db=self.db, config=self.config)
        self.assertIn("JSON", str(caught.exception))

        newer = self.root / "newer.json"
        newer.write_text(json.dumps({"schema": "musika-curation/2"}), encoding="utf-8")
        with self.assertRaises(ValueError) as caught:
            import_curation(newer, db=self.db, config=self.config)
        self.assertIn("schema", str(caught.exception).lower())

        unrelated = self.root / "unrelated.json"
        unrelated.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
        with self.assertRaises(ValueError):
            preview_import(unrelated, db=self.db, config=self.config)

    def test_export_writes_one_atomic_utf8_file(self):
        export_curation(self.backup, db=self.db, config=self.config)
        leftovers = [p.name for p in self.root.iterdir() if p.name.startswith(".curation")]
        self.assertEqual(leftovers, [])
        payload = json.loads(self.backup.read_text(encoding="utf-8"))
        self.assertEqual(payload["schema"], SCHEMA)
        self.assertIn("tracks", payload)
        self.assertGreaterEqual(self.backup.stat().st_size, 2)


if __name__ == "__main__":
    unittest.main()
