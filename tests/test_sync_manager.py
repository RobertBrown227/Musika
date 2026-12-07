"""Sync manager plan, run records, progress and cancellation (T1.4)."""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from musika.db import Database
from musika.sync import SyncCancelled
from musika.sync.hashes import sha256_file
from musika.sync.manager import SyncManager
from musika.sync.selection import Selection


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


class ManagerTest(unittest.TestCase):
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
        for index, key in enumerate(("Harbour Lights", "Salt", "Paper Boats"), start=1):
            path = self.root / "music" / "Aurora Fields" / "Low Tide" / f"{index:02d} {key}.mp3"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(f"ID3-manager-{key}".encode())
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
        self.db.set_sync_selection(
            self.device_id, Selection(all_tracks=True).as_dict()
        )
        self.manager = SyncManager(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    # ------------------------------------------------------------- helpers

    def hashes(self) -> list[str]:
        return [sha256_file(path) for path in self.paths.values()]

    def set_state(self, hashes, total: int | None = None) -> None:
        state = {
            "hashes": list(hashes),
            "bytes": sum(path.stat().st_size for path in self.paths.values())
            if total is None
            else total,
            "reported_at": 1_700_000_000.0,
        }
        self.db.update_sync_device(self.device_id, settings={"state": state})

    def runs(self) -> list[dict]:
        with self.db._lock:  # noqa: SLF001 - test inspection only
            rows = self.db._conn.execute(  # noqa: SLF001
                "SELECT * FROM sync_runs ORDER BY id"
            ).fetchall()
        return [dict(row) for row in rows]

    # ---------------------------------------------------------------- plan

    def test_plan_add_only_without_phone_state(self):
        plan = self.manager.plan(self.device_id)
        self.assertEqual(plan["counts"], {"add": 3, "remove": 0, "noop": 0, "conflict": 0})
        self.assertEqual(len(plan["add"]), 3)
        self.assertEqual(plan["remove"], [])
        self.assertEqual(plan["storage"]["files"], 3)
        self.assertEqual(
            plan["storage"]["add_bytes"],
            sum(path.stat().st_size for path in self.paths.values()),
        )
        self.assertEqual(plan["storage"]["remove_bytes"], 0)
        self.assertEqual(plan["storage"]["bytes"], plan["storage"]["add_bytes"])
        self.assertIsNone(self.manager.last_run(self.device_id))

    def test_plan_noop_when_every_hash_is_installed(self):
        self.set_state(self.hashes())
        plan = self.manager.plan(self.device_id)
        self.assertEqual(plan["counts"], {"add": 0, "remove": 0, "noop": 3, "conflict": 0})
        self.assertEqual(plan["storage"]["bytes"], 0)
        self.assertEqual(len(plan["noop"]), 3)
        self.assertTrue(all("path" in entry for entry in plan["noop"]))

    def test_plan_changed_hash_is_add_plus_remove(self):
        old = self.hashes()
        self.set_state(old)
        changed = self.paths["Salt"]
        changed.write_bytes(b"ID3-manager-replaced-with-longer-audio")
        new_hash = sha256_file(changed)
        plan = self.manager.plan(self.device_id)
        self.assertEqual(plan["counts"], {"add": 1, "remove": 1, "noop": 2, "conflict": 0})
        added = {entry["sha256"] for entry in plan["add"]}
        removed = {entry["sha256"] for entry in plan["remove"]}
        self.assertEqual(added, {new_hash})
        self.assertEqual(removed, {old[1]})
        # The pinned state stores bare hashes, so a removal has no old size.
        self.assertEqual(plan["remove"][0]["size"], 0)

    def test_plan_removes_hashes_missing_from_manifest(self):
        installed = self.hashes()
        extra = "a" * 64
        self.set_state(installed + [extra])
        plan = self.manager.plan(self.device_id)
        self.assertEqual(plan["counts"], {"add": 0, "remove": 1, "noop": 3, "conflict": 0})
        self.assertEqual(plan["remove"], [{"sha256": extra, "size": 0}])
        self.assertEqual(plan["storage"]["bytes"], -0)

    def test_plan_tolerates_server_installed_shape(self):
        installed = [
            {"sha256": sha256_file(path), "size": path.stat().st_size,
             "verified_at": 1.0}
            for path in self.paths.values()
        ]
        self.db.update_sync_device(
            self.device_id,
            settings={"installed": installed, "storage": {"bytes": 300}},
        )
        plan = self.manager.plan(self.device_id)
        self.assertEqual(plan["counts"]["noop"], 3)
        self.assertEqual(plan["storage"]["phone_bytes"], 300)

    # ----------------------------------------------------------------- run

    def test_run_success_records_row_and_monotonic_progress(self):
        events: list[dict] = []
        result = self.manager.run(self.device_id, progress=events.append)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["tracks"], 3)
        self.assertGreater(result["bytes_sent"], 0)

        rows = self.runs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "ok")
        self.assertIsNotNone(rows[0]["finished_at"])
        self.assertGreater(rows[0]["bytes"], 0)
        self.assertEqual(rows[0]["tracks"], 3)
        self.assertIsNone(rows[0]["error"])
        self.assertEqual(self.manager.last_run(self.device_id)["id"], rows[0]["id"])

        stages = [event["stage"] for event in events]
        self.assertEqual(stages[0], "manifest")
        self.assertIn("hashing", stages)
        self.assertIn("transfer", stages)
        self.assertIn("merge", stages)
        self.assertEqual(stages[-1], "done")

        for key in ("stage", "files_done", "files_total", "bytes_sent", "current"):
            self.assertIn(key, events[0])
        previous_done = 0
        previous_bytes = 0
        for event in events:
            self.assertGreaterEqual(event["files_done"], previous_done)
            self.assertGreaterEqual(event["files_total"], event["files_done"])
            self.assertGreaterEqual(event["bytes_sent"], previous_bytes)
            previous_done = event["files_done"]
            previous_bytes = event["bytes_sent"]
        self.assertEqual(events[-1]["files_done"], events[-1]["files_total"])

    def test_run_with_injected_transport_uses_its_totals(self):
        class Transport:
            def transfer(self, **kwargs):
                self.seen = kwargs
                return {"bytes_sent": 1234, "files": 2}

        transport = Transport()
        manager = SyncManager(self.db, transport=transport)
        result = manager.run(self.device_id)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["bytes_sent"], 1234)
        self.assertEqual(result["tracks"], 2)
        self.assertEqual(transport.seen["device_id"], self.device_id)
        self.assertEqual(len(transport.seen["manifest"]["tracks"]), 3)
        self.assertEqual(self.runs()[0]["bytes"], 1234)

    def test_run_cancel_marks_cancelled_and_raises(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(SyncCancelled):
            self.manager.run(self.device_id, cancel=cancel)
        rows = self.runs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "cancelled")
        self.assertIsNotNone(rows[0]["finished_at"])
        self.assertFalse(any(row["status"] == "running" for row in rows))

    def test_run_failure_marks_failed_and_returns_status(self):
        class Broken:
            def transfer(self, **kwargs):
                raise RuntimeError("link went away")

        manager = SyncManager(self.db, transport=Broken())
        result = manager.run(self.device_id)
        self.assertEqual(result["status"], "failed")
        self.assertIn("link went away", result["error"])
        rows = self.runs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "failed")
        self.assertIsNotNone(rows[0]["finished_at"])
        self.assertIn("link went away", rows[0]["error"])
        self.assertFalse(any(row["status"] == "running" for row in rows))

    def test_run_applies_pending_reports(self):
        track = self.db.track_by_path(str(self.paths["Salt"]))
        self.db.update_sync_device(
            self.device_id,
            settings={
                "state": {"hashes": self.hashes(), "bytes": 1, "reported_at": 1.0}
            },
        )
        with self.db._lock:  # noqa: SLF001 - seed the pending report store
            self.db._conn.execute(  # noqa: SLF001
                "INSERT INTO sync_reports(device_id, track_id, play_count, last_played,"
                " rating, favorite, updated_at) VALUES(?, ?, ?, ?, ?, ?, ?)",
                (self.device_id, track.id, 7, 1_700_000_500.0, 5, 1, 1_700_000_500.0),
            )
            self.db._conn.commit()  # noqa: SLF001
        result = self.manager.run(self.device_id)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["merge"]["matched"], 1)

        with self.db._lock:  # noqa: SLF001 - test inspection only
            row = self.db._conn.execute(  # noqa: SLF001
                "SELECT play_count, rating, favorite FROM tracks WHERE id = ?",
                (track.id,),
            ).fetchone()
        self.assertEqual(row["play_count"], 7)
        self.assertEqual(row["rating"], 5)
        self.assertTrue(row["favorite"])


if __name__ == "__main__":
    unittest.main()
