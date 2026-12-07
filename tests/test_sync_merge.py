"""Curation merge: LWW, play-count maximum, conflicts and pending reports."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musika.db import Database
from musika.sync.hashes import sha256_file
from musika.sync.merge import apply_report


def make_record(path: str, **overrides) -> dict:
    record = {
        "path": path,
        "title": Path(path).stem,
        "artist": "Aurora Fields",
        "albumartist": "Aurora Fields",
        "album": "Low Tide",
        "track_no": 1,
        "disc_no": 1,
        "genre": "Indie Rock",
        "year": 2020,
        "duration": 180.0,
        "bitrate": 320000,
        "samplerate": 44100,
        "channels": 2,
        "size": 0,
        "mtime": 0.0,
        "art_path": None,
    }
    record.update(overrides)
    return record


class MergeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(
            os.environ, {"MUSIKA_CACHE_DIR": str(self.root / "cache")}
        )
        env.start()
        self.addCleanup(env.stop)
        self.db = Database(self.root / "library.db")
        self.paths: dict[str, Path] = {}
        for index, key in enumerate(("Harbour", "Salt", "Paper", "Night"), start=1):
            path = self.root / "music" / f"{index:02d} {key}.mp3"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"ID3-merge-{key}".encode())
            info = path.stat()
            self.db.upsert_track(
                make_record(
                    str(path),
                    title=key,
                    track_no=index,
                    size=info.st_size,
                    mtime=info.st_mtime,
                )
            )
            self.paths[key] = path
        self.device_id = self.db.create_sync_device("Test Phone", "token-hash")
        self.harbour = self.db.track_by_path(str(self.paths["Harbour"])).id
        self.salt = self.db.track_by_path(str(self.paths["Salt"])).id
        self.paper = self.db.track_by_path(str(self.paths["Paper"])).id
        self.night = self.db.track_by_path(str(self.paths["Night"])).id

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    # ------------------------------------------------------------- helpers

    def desktop(self, track_id: int, *, rating: int = 0, favorite: bool = False,
                play_count: int = 0, last_played=None, curation: float = 0.0) -> None:
        with self.db._lock:  # noqa: SLF001 - test fixture only
            self.db._conn.execute(  # noqa: SLF001
                "UPDATE tracks SET rating = ?, favorite = ?, play_count = ?,"
                " last_played = ?, curation_updated_at = ? WHERE id = ?",
                (rating, int(favorite), play_count, last_played, curation, track_id),
            )
            self.db._conn.commit()  # noqa: SLF001

    def row(self, track_id: int) -> dict:
        with self.db._lock:  # noqa: SLF001 - test inspection only
            row = self.db._conn.execute(  # noqa: SLF001
                "SELECT rating, favorite, play_count, last_played,"
                " curation_updated_at FROM tracks WHERE id = ?",
                (track_id,),
            ).fetchone()
        return dict(row)

    def reports(self) -> list[dict]:
        return self.db.sync_report(self.device_id)

    # --------------------------------------------------------------- tests

    def test_newer_phone_rating_and_favourite_win(self):
        self.desktop(self.harbour, rating=1, favorite=False, play_count=5,
                     last_played=100.0, curation=100.0)
        result = apply_report(
            self.db,
            self.device_id,
            [
                {
                    "track_id": self.harbour,
                    "rating": 4,
                    "favorite": True,
                    "play_count": 5,
                    "last_played": 100.0,
                    "updated_at": 200.0,
                }
            ],
        )
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["skipped"], 0)
        self.assertEqual(result["conflicted"], [])
        row = self.row(self.harbour)
        self.assertEqual(row["rating"], 4)
        self.assertTrue(row["favorite"])
        self.assertEqual(row["curation_updated_at"], 200.0)
        # The phone timestamp is kept verbatim, not replaced with "now".
        self.assertLess(row["curation_updated_at"], 1_700_000_000.0)

    def test_newer_desktop_rating_is_kept_and_reported(self):
        self.desktop(self.harbour, rating=4, favorite=True, play_count=5,
                     last_played=300.0, curation=300.0)
        result = apply_report(
            self.db,
            self.device_id,
            [
                {
                    "track_id": self.harbour,
                    "rating": 1,
                    "favorite": False,
                    "play_count": 5,
                    "last_played": 200.0,
                    "updated_at": 200.0,
                }
            ],
        )
        self.assertEqual(result["matched"], 1)
        self.assertIn(self.harbour, [item["track_id"] for item in result["conflicted"]])
        conflict = next(item for item in result["conflicted"]
                        if item["track_id"] == self.harbour)
        self.assertIn("rating", conflict["fields"])
        self.assertIn("favorite", conflict["fields"])
        row = self.row(self.harbour)
        self.assertEqual(row["rating"], 4)
        self.assertTrue(row["favorite"])
        self.assertEqual(row["curation_updated_at"], 300.0)
        # The phone's report is still persisted for a future replay.
        persisted = {item["track_id"]: item for item in self.reports()}
        self.assertEqual(persisted[self.harbour]["rating"], 1)

    def test_equal_timestamp_tie_keeps_desktop(self):
        self.desktop(self.salt, rating=3, favorite=False, curation=200.0)
        result = apply_report(
            self.db,
            self.device_id,
            [{"track_id": self.salt, "rating": 5, "updated_at": 200.0}],
        )
        self.assertEqual(self.row(self.salt)["rating"], 3)
        self.assertIn(self.salt, [item["track_id"] for item in result["conflicted"]])

    def test_play_count_is_always_the_maximum(self):
        self.desktop(self.harbour, play_count=10, curation=100.0)
        self.desktop(self.salt, play_count=2, curation=100.0)
        result = apply_report(
            self.db,
            self.device_id,
            [
                {"track_id": self.harbour, "play_count": 4, "updated_at": 0.0},
                {"track_id": self.salt, "play_count": 9, "updated_at": 0.0},
            ],
        )
        self.assertEqual(self.row(self.harbour)["play_count"], 10)
        self.assertEqual(self.row(self.salt)["play_count"], 9)
        conflicts = {item["track_id"]: item for item in result["conflicted"]}
        self.assertIn("play_count", conflicts[self.harbour]["fields"])
        self.assertNotIn(self.salt, conflicts)

    def test_last_played_takes_the_newer_timestamp(self):
        self.desktop(self.harbour, play_count=1, last_played=100.0, curation=100.0)
        apply_report(
            self.db,
            self.device_id,
            [{"track_id": self.harbour, "play_count": 1, "last_played": 200.0,
              "updated_at": 0.0}],
        )
        self.assertEqual(self.row(self.harbour)["last_played"], 200.0)

        self.desktop(self.salt, play_count=1, last_played=300.0, curation=100.0)
        result = apply_report(
            self.db,
            self.device_id,
            [{"track_id": self.salt, "play_count": 1, "last_played": 200.0,
              "updated_at": 0.0}],
        )
        self.assertEqual(self.row(self.salt)["last_played"], 300.0)
        conflict = next(item for item in result["conflicted"]
                        if item["track_id"] == self.salt)
        self.assertIn("last_played", conflict["fields"])

    def test_unknown_and_malformed_ids_are_skipped(self):
        self.desktop(self.paper, rating=2, curation=100.0)
        result = apply_report(
            self.db,
            self.device_id,
            [
                {"track_id": 999_999, "rating": 5, "updated_at": 200.0},
                {"track_id": "not-an-id", "rating": 5},
                "not-a-report",
                {"track_id": self.paper, "rating": 5, "updated_at": 200.0},
            ],
        )
        self.assertEqual(result["matched"], 1)
        self.assertEqual(result["skipped"], 3)
        self.assertEqual(self.row(self.paper)["rating"], 5)
        self.assertEqual([item["track_id"] for item in self.reports()], [self.paper])

    def test_digest_only_report_is_matched_through_the_hash_cache(self):
        digest = sha256_file(self.paths["Night"])
        info = self.paths["Night"].stat()
        self.db.set_sync_hash(str(self.paths["Night"]), info.st_mtime_ns,
                              info.st_size, digest)
        self.desktop(self.night, curation=100.0)
        result = apply_report(
            self.db,
            self.device_id,
            [{"sha256": digest, "rating": 5, "updated_at": 200.0}],
        )
        self.assertEqual(result["matched"], 1)
        self.assertEqual(self.row(self.night)["rating"], 5)

    def test_pending_report_replay_is_idempotent(self):
        self.desktop(self.harbour, play_count=1, rating=1, curation=100.0)
        report = {
            "track_id": self.harbour,
            "play_count": 5,
            "last_played": 250.0,
            "rating": 4,
            "favorite": True,
            "updated_at": 200.0,
        }
        first = apply_report(self.db, self.device_id, [report])
        self.assertEqual(self.row(self.harbour)["play_count"], 5)
        self.assertEqual(first["matched"], 1)

        pending = self.reports()
        self.assertEqual(len(pending), 1)
        second = apply_report(self.db, self.device_id, pending)
        self.assertEqual(second["matched"], 1)
        row = self.row(self.harbour)
        self.assertEqual(row["play_count"], 5)
        self.assertEqual(row["rating"], 4)
        self.assertTrue(row["favorite"])
        self.assertEqual(row["last_played"], 250.0)
        self.assertEqual(len(self.reports()), 1)

        apply_report(self.db, self.device_id, [report])
        self.assertEqual(self.row(self.harbour)["play_count"], 5)


if __name__ == "__main__":
    unittest.main()
