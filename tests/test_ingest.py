"""Ingest pipeline tests: dry run, moves, tags, duplicates, rollback."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools" / "library"
sys.path.insert(0, str(TOOLS))

import ingest  # noqa: E402
from tags import AlbumPlan, TrackInfo, easy_tags, load_maps  # noqa: E402

FFMPEG = shutil.which("ffmpeg")


@unittest.skipUnless(FFMPEG, "ffmpeg is required for ingest fixtures")
class IngestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source = self.root / "source"
        self.dest = self.root / "library"
        self.source.mkdir()
        self.dest.mkdir()
        self._backup = ingest.BACKUP_ROOT
        ingest.BACKUP_ROOT = self.root / "backup"

    def tearDown(self) -> None:
        ingest.BACKUP_ROOT = self._backup
        self.tmp.cleanup()

    # ------------------------------------------------------------- fixtures

    def make_mp3(
        self,
        path: Path,
        *,
        title: str | None = None,
        artist: str | None = None,
        album: str | None = None,
        album_artist: str | None = None,
        track: int | None = None,
        year: str | None = None,
        seconds: float = 0.2,
    ) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            FFMPEG, "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
            "-t", str(seconds), "-q:a", "9",
        ]
        for key, value in (
            ("title", title), ("artist", artist), ("album", album),
            ("album_artist", album_artist), ("track", track), ("date", year),
        ):
            if value is not None:
                command += ["-metadata", f"{key}={value}"]
        command.append(str(path))
        subprocess.run(command, check=True)
        return path

    def tagged_album(self) -> Path:
        folder = self.source / "Artist One" / "2020 - Album A"
        self.make_mp3(
            folder / "track01.mp3",
            title="First Song", artist="Artist One", album="Album A",
            album_artist="Artist One", track=1, year="2020",
        )
        self.make_mp3(
            folder / "track02.mp3",
            title="Second Song", artist="Artist One", album="Album A",
            album_artist="Artist One", track=2, year="2020",
        )
        return folder

    def run_ingest(self, *extra: str) -> dict:
        args = ingest.build_parser().parse_args(
            [
                str(self.source), "--dest", str(self.dest),
                "--no-online", "--skip-covers", "--no-rescan",
                *extra,
            ]
        )
        return ingest.run(args)

    # --------------------------------------------------------------- tests

    def test_alias_map_has_no_empty_key(self) -> None:
        aliases, _genres, _albums = load_maps()
        self.assertNotIn("", aliases)

    def test_dry_run_plans_without_writing(self) -> None:
        folder = self.tagged_album()
        mystery = self.source / "Mystery"
        self.make_mp3(mystery / "01 - Unknown.mp3")

        payload = self.run_ingest()

        self.assertTrue(payload["dry_run"])
        self.assertEqual(payload["ready"], 1)
        self.assertEqual(payload["needs_review"], 1)
        self.assertEqual(payload["planned_moves"], 2)
        self.assertTrue((folder / "track01.mp3").exists())
        self.assertFalse(list(self.dest.rglob("*.mp3")))
        self.assertIn("tags are incomplete", payload["review"][0]["reason"])

    def test_apply_moves_and_names_from_tags(self) -> None:
        self.tagged_album()

        payload = self.run_ingest("--apply")

        self.assertEqual(payload["moved"], 2)
        first = self.dest / "Artist One" / "2020 - Album A" / "01 - First Song.mp3"
        second = self.dest / "Artist One" / "2020 - Album A" / "02 - Second Song.mp3"
        self.assertTrue(first.exists())
        self.assertTrue(second.exists())
        self.assertFalse((self.source / "Artist One").exists())
        tags = easy_tags(first)
        self.assertEqual(tags.get("albumartist"), "Artist One")
        self.assertEqual(tags.get("tracknumber"), "1")
        self.assertEqual(tags.get("date"), "2020")
        self.assertTrue(Path(payload["batch"]).is_dir())

    def test_byte_identical_destination_is_quarantined(self) -> None:
        folder = self.tagged_album()
        source_file = folder / "track01.mp3"
        target = self.dest / "Artist One" / "2020 - Album A" / "01 - First Song.mp3"
        target.parent.mkdir(parents=True)
        shutil.copy2(source_file, target)

        payload = self.run_ingest("--apply")

        self.assertEqual(payload["moved"], 1)
        self.assertEqual(payload["quarantined"], 1)
        self.assertFalse((folder / "track01.mp3").exists())
        self.assertFalse((folder / "track02.mp3").exists())
        skipped = Path(payload["batch"]) / "skipped" / "duplicates"
        self.assertTrue(any(skipped.rglob("track01.mp3")))

    def test_rollback_restores_files_and_tags(self) -> None:
        folder = self.source / "Artist One" / "2020 - Album A"
        self.make_mp3(
            folder / "track01.mp3",
            title="First Song", artist="Artist One", album="Album A",
            track=1, year="2020",
        )
        payload = self.run_ingest("--apply")
        batch = Path(payload["batch"])
        moved = self.dest / "Artist One" / "2020 - Album A" / "01 - First Song.mp3"
        self.assertEqual(easy_tags(moved).get("albumartist"), "Artist One")

        report = ingest.rollback(batch)

        self.assertEqual(report["moves_restored"], 1)
        self.assertEqual(report["tag_errors"], [])
        self.assertTrue((folder / "track01.mp3").exists())
        self.assertFalse(list(self.dest.rglob("*.mp3")))
        self.assertFalse((self.dest / "Artist One" / "2020 - Album A").exists())
        tags = easy_tags(folder / "track01.mp3")
        self.assertEqual(tags.get("title"), "First Song")
        self.assertIn(tags.get("albumartist"), (None, "", []))

    def test_rollback_skips_modified_library_file(self) -> None:
        folder = self.source / "Artist One" / "2020 - Album A"
        self.make_mp3(
            folder / "track01.mp3",
            title="First Song", artist="Artist One", album="Album A",
            track=1, year="2020",
        )
        payload = self.run_ingest("--apply")
        moved = self.dest / "Artist One" / "2020 - Album A" / "01 - First Song.mp3"
        with open(moved, "ab") as handle:
            handle.write(b"changed")

        report = ingest.rollback(Path(payload["batch"]))

        self.assertEqual(report["moves_modified"], 1)
        self.assertEqual(report["moves_restored"], 0)
        self.assertFalse((folder / "track01.mp3").exists())
        self.assertTrue(moved.exists())

    def test_same_size_different_content_is_not_quarantined(self) -> None:
        from organise import Move

        first = self.source / "a.mp3"
        second = self.source / "b.mp3"
        third = self.source / "c.mp3"
        first.write_bytes(b"AAAA")
        second.write_bytes(b"BBBB")
        third.write_bytes(b"AAAA")
        target = self.dest / "Artist" / "song.mp3"
        target.parent.mkdir(parents=True)

        accepted, duplicates = ingest._resolve_duplicates(
            [Move(first, target, target.parent)],
            [Move(second, target, target.parent), Move(third, target, target.parent)],
        )

        self.assertEqual(len(accepted), 2)
        self.assertEqual(len(duplicates), 1)
        self.assertEqual(duplicates[0].src, third)
        self.assertEqual(accepted[1].dst.name, "song (2).mp3")

    def test_container_folder_does_not_become_the_artist(self) -> None:
        from tags import build_plan

        folder = self.source / "Lil Wayne Official Discography" / "Albums" / "2004- Tha Carter"
        self.make_mp3(
            folder / "01 - Walkin.mp3",
            title="Walkin", artist="Lil' Wayne", album="Tha Carter",
            track=1, year="2004",
        )
        aliases, genres, album_genres = load_maps()
        plan = build_plan(
            folder, sorted(folder.glob("*.mp3")), aliases, genres, album_genres,
            music_root=self.source,
        )
        self.assertEqual(plan.albumartist, "Lil Wayne")
        self.assertEqual(plan.album, "Tha Carter")

    def test_disc_folder_strips_disc_suffix_from_album_title(self) -> None:
        from tags import build_plan

        folder = self.source / "Daft Punk" / "CD 1 - Homework"
        self.make_mp3(
            folder / "01 - Daftendirekt.mp3",
            title="Daftendirekt", artist="Daft Punk",
            album="Homework (25th Anniversary Edition) (1)",
            album_artist="Daft Punk", track=1, year="2022",
        )
        aliases, genres, album_genres = load_maps()
        plan = build_plan(
            folder, sorted(folder.glob("*.mp3")), aliases, genres, album_genres,
            music_root=self.source,
        )
        self.assertEqual(plan.disc, "1")
        self.assertEqual(plan.album, "Homework (25th Anniversary Edition)")

    def test_nested_bonus_folder_owns_only_its_own_files(self) -> None:
        main = self.source / "Artist One" / "2020 - Album A"
        bonus = main / "Bonus"
        self.make_mp3(
            main / "01 - One.mp3",
            title="One", artist="Artist One", album="Album A",
            album_artist="Artist One", track=1, year="2020",
        )
        self.make_mp3(
            bonus / "01 - Extra.mp3",
            title="Extra", artist="Artist One", album="Album A Bonus",
            album_artist="Artist One", track=1, year="2020",
        )

        payload = self.run_ingest()

        rows = {row["source"]: row for row in payload["albums_detail"]}
        self.assertEqual(len(rows["Artist One/2020 - Album A"]["moves"]), 1)
        self.assertEqual(len(rows["Artist One/2020 - Album A/Bonus"]["moves"]), 1)

    def test_source_front_cover_is_copied_and_leftovers_quarantined(self) -> None:
        folder = self.tagged_album()
        covers = folder / "Covers"
        covers.mkdir()
        (covers / "Front.jpg").write_bytes(b"\xff\xd8\xff" + b"0" * 6000)

        payload = self.run_ingest("--apply")
        target = self.dest / "Artist One" / "2020 - Album A" / "cover.jpg"
        self.assertTrue(target.exists())

        report = ingest.finish_batch(Path(payload["batch"]))

        self.assertGreaterEqual(report["leftovers_moved"], 1)
        self.assertEqual(list(self.source.rglob("*.*")), [])
        self.assertTrue((Path(payload["batch"]) / "leftovers").is_dir())

    def test_album_title_override_changes_tags_and_destination(self) -> None:
        self.tagged_album()

        payload = self.run_ingest("--apply", "--rename-album", "Album A=Renamed Album")

        self.assertEqual(payload["moved"], 2)
        target = self.dest / "Artist One" / "2020 - Renamed Album" / "01 - First Song.mp3"
        self.assertTrue(target.exists())
        self.assertEqual(easy_tags(target).get("album"), "Renamed Album")

    def test_online_match_fills_missing_album_and_titles(self) -> None:
        info = TrackInfo(
            path=Path("/music/01.mp3"),
            tags={},
            title="Opening",
            artist="",
            track_no="1",
        )
        plan = AlbumPlan(
            root=Path("/music"),
            tracks=[info],
            album="Mystery",
            albumartist="Unknown Artist",
        )
        job = ingest.AlbumJob(plan=plan, source_dir=Path("/music"))
        release = {
            "title": "Mystery",
            "artist-credit": [{"name": "The Band"}],
            "date": "1998-04-01",
            "track-count": 1,
        }
        score, parts = ingest._score(job, release)
        self.assertGreater(score, 0.9)
        self.assertEqual(parts["title"], 1.0)

        match = ingest.Match(
            mbid="abc",
            title="Mystery",
            artist="The Band",
            year="1998",
            score=score,
            track_count=1,
            tracks=[{"disc": 1, "number": 1, "title": "Opening", "artist": "The Band"}],
        )
        ingest._apply_match(plan, match)

        self.assertEqual(plan.album, "Mystery")
        self.assertEqual(plan.albumartist, "The Band")
        self.assertEqual(plan.year, "1998")
        self.assertEqual(info.proposed_album, "Mystery")
        self.assertEqual(info.artist, "The Band")
        self.assertEqual(info.track_no, "1")

    def test_online_needed_only_for_weak_tags(self) -> None:
        weak = AlbumPlan(
            root=Path("/x"),
            tracks=[TrackInfo(path=Path("/x/01.mp3"), tags={}, title="One")],
            album="Folder",
            albumartist="Unknown Artist",
        )
        strong = AlbumPlan(
            root=Path("/x"),
            tracks=[
                TrackInfo(
                    path=Path("/x/01.mp3"),
                    tags={"album": "Album", "artist": "Artist"},
                    title="One",
                    artist="Artist",
                    album="Album",
                )
            ],
            album="Album",
            albumartist="Artist",
        )
        self.assertTrue(ingest._needs_online(weak))
        self.assertFalse(ingest._needs_online(strong))


if __name__ == "__main__":
    unittest.main()
