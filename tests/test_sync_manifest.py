"""Manifest payload: exclusions, art/lyrics, smart snapshots and determinism."""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from musika.db import Database
from musika.models import Track
from musika.sync import SyncCancelled
from musika.sync.hashes import sha256_file
from musika.sync import hashes
from musika.sync.manifest import SCHEMA, build_manifest, warm_hash_cache
from musika.sync.selection import Selection
from tests.sync_harness import validate_manifest

TRACK_FIELDS = {
    "id",
    "sha256",
    "size",
    "path",
    "title",
    "artist",
    "album",
    "album_artist",
    "track_no",
    "disc_no",
    "year",
    "genre",
    "duration",
    "rating",
    "favorite",
    "curation_updated_at",
}


def is_safe_relative_path(value: str) -> bool:
    if not value or value.startswith(("/", "\\")) or "\\" in value:
        return False
    parts = value.split("/")
    return all(part not in ("", ".", "..") for part in parts)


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


class ManifestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"MUSIKA_CACHE_DIR": str(self.root / "cache")})
        env.start()
        self.addCleanup(env.stop)
        self.db = Database(self.root / "library.db")
        self.paths: dict[str, Path] = {}
        self.cover = self.root / "art" / "low-tide.jpg"
        self.cover.parent.mkdir(parents=True)
        self.cover.write_bytes(b"\xff\xd8\xff" + b"cover-art" * 20)

        def add(
            key: str,
            *,
            artist: str = "Aurora Fields",
            albumartist: str = "Aurora Fields",
            album: str = "Low Tide",
            year: int = 2020,
            track_no: int = 1,
            genre: str = "Indie Rock",
            data: bytes | None = None,
            art_path: str | None = None,
            lrc: str | None = None,
        ):
            if data is None:
                data = f"ID3-manifest-{key}".encode()
            path = self.root / "music" / albumartist / album / f"{track_no:02d} {key}.mp3"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            if lrc is not None:
                path.with_suffix(".lrc").write_text(lrc, encoding="utf-8")
            info = path.stat()
            self.db.upsert_track(
                make_record(
                    str(path),
                    title=key,
                    artist=artist,
                    albumartist=albumartist,
                    album=album,
                    year=year,
                    track_no=track_no,
                    genre=genre,
                    size=info.st_size,
                    mtime=info.st_mtime,
                    art_path=art_path,
                )
            )
            self.paths[key] = path
            return self.db.track_by_path(str(path))

        self.harbour = add(
            "Harbour Lights", track_no=1, art_path=str(self.cover),
            lrc="[00:01.00]Harbour lights\n[00:04.50]On the water\n",
        )
        self.salt = add(
            "Salt", track_no=2, artist="Guest Singer", albumartist="Aurora Fields",
            art_path=str(self.cover),
        )
        self.paper = add(
            "Paper Boats", artist="Nadia Okonkwo", albumartist="Nadia Okonkwo",
            album="Singles", year=2022, track_no=1, genre="Soul",
            lrc="Paper boats\nOn the river\n",
        )
        self.night_bus = add(
            "Night Bus", artist="Nadia Okonkwo", albumartist="Nadia Okonkwo",
            album="Singles", year=2022, track_no=2, genre="Soul",
        )
        self.copy = add(
            "Harbour Copy", track_no=3, data=self.paths["Harbour Lights"].read_bytes()
        )
        self.no_cover = add(
            "No Cover", artist="Ghost Artist", albumartist="Ghost Artist",
            album="Ghost", year=2018, track_no=1, genre="Ambient",
            art_path=str(self.root / "art" / "missing.jpg"),
        )

        self.missing_path = self.root / "music" / "gone.mp3"
        self.db.upsert_track(
            make_record(str(self.missing_path), title="Gone", album="Lost", track_no=9)
        )
        zero = self.root / "music" / "zero.mp3"
        zero.parent.mkdir(parents=True, exist_ok=True)
        zero.write_bytes(b"")
        self.db.upsert_track(
            make_record(str(zero), title="Zero", album="Lost", track_no=10)
        )
        unsupported = self.root / "music" / "notes.txt"
        unsupported.write_text("not audio", encoding="utf-8")
        self.db.upsert_track(
            make_record(str(unsupported), title="Notes", album="Lost", track_no=11)
        )

        self.db.set_track_rating(self.salt.id, 4)

        self.regular = self.db.create_playlist("Evening")
        self.db.add_to_playlist(self.regular, self.paper.id)
        self.db.add_to_playlist(self.regular, self.harbour.id)
        self.smart = self.db.create_smart_playlist(
            "Indie",
            {"rules": [{"field": "genre", "op": "is", "value": "Indie Rock"}]},
        )

        self.stream = Track(
            id=9001,
            path="/virtual/stream.mp3",
            title="YouTube Song",
            artist="Streamer",
            album="Streams",
            stream_url="https://example.invalid/watch",
        )
        self.radio = Track(
            id=9002,
            path="/virtual/radio.mp3",
            title="Radio Show",
            artist="Broadcaster",
            album="Radio",
            radio=True,
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def build(self, **kwargs):
        return build_manifest(self.db, "dev-test", Selection(all_tracks=True), **kwargs)

    def patched_build(self, **kwargs):
        from musika.sync.selection import select_tracks as real_select

        tracks = real_select(self.db, Selection(all_tracks=True)) + [self.stream, self.radio]
        with mock.patch("musika.sync.manifest.select_tracks", return_value=tracks):
            return build_manifest(self.db, "dev-test", Selection(all_tracks=True), **kwargs)

    def assert_safe_manifest(self, manifest: dict) -> None:
        validate_manifest(manifest)
        self.assertEqual(manifest["schema"], SCHEMA)
        self.assertEqual(manifest["device_id"], "dev-test")
        self.assertEqual(manifest["library"]["name"], "Musika")
        for key in ("include_lyrics", "include_art", "remove_missing"):
            self.assertIsInstance(manifest["settings"][key], bool)

        ids = set()
        hashes = set()
        for track in manifest["tracks"]:
            self.assertTrue(TRACK_FIELDS.issubset(track), TRACK_FIELDS - set(track))
            self.assertTrue(is_safe_relative_path(track["path"]), track["path"])
            self.assertEqual(track["sha256"], track["sha256"].lower())
            self.assertEqual(len(track["sha256"]), 64)
            self.assertNotIn(track["sha256"], hashes, "duplicate content leaked into tracks")
            hashes.add(track["sha256"])
            self.assertNotIn(track["id"], ids)
            ids.add(track["id"])
            self.assertGreater(track["size"], 0)
            self.assertTrue(track["artist"])
            self.assertTrue(track["album_artist"])

        self.assertEqual(
            [track["path"] for track in manifest["tracks"]],
            sorted((track["path"] for track in manifest["tracks"]), key=str.casefold),
        )
        names = set()
        for playlist in manifest["playlists"]:
            self.assertIsInstance(playlist["name"], str)
            self.assertIs(playlist["smart"], False)
            self.assertNotIn("rules", playlist)
            self.assertNotIn(playlist["name"], names)
            names.add(playlist["name"])
            for digest in playlist["hashes"]:
                self.assertIn(digest, hashes)
        for entry in manifest["excluded"]:
            self.assertTrue(is_safe_relative_path(entry["path"]), entry["path"])
            self.assertIn(entry["reason"], {
                "missing", "stream", "radio", "unsupported", "zero_size", "unreadable",
            })

    def test_manifest_covers_tracks_playlists_and_exclusions(self):
        manifest = self.patched_build()
        self.assert_safe_manifest(manifest)
        titles = {track["title"] for track in manifest["tracks"]}
        self.assertEqual(
            titles,
            {"Harbour Lights", "Salt", "Paper Boats", "Night Bus", "No Cover"},
        )
        self.assertEqual(
            manifest["exclusions"],
            {
                "total": 5,
                "by_reason": {
                    "missing": 1,
                    "radio": 1,
                    "stream": 1,
                    "unsupported": 1,
                    "zero_size": 1,
                },
            },
        )
        reasons = {entry["reason"] for entry in manifest["excluded"]}
        self.assertEqual(
            reasons, {"missing", "radio", "stream", "unsupported", "zero_size"}
        )
        self.assertNotIn(str(self.root), str(manifest["excluded"]))

    def test_art_and_lyrics_are_optional_content(self):
        manifest = self.build()
        by_title = {track["title"]: track for track in manifest["tracks"]}
        expected_art = sha256_file(self.cover)
        self.assertEqual(by_title["Harbour Lights"]["art_sha256"], expected_art)
        self.assertEqual(by_title["Salt"]["art_sha256"], expected_art)
        self.assertNotIn("art_sha256", by_title["Paper Boats"])
        self.assertNotIn("art_sha256", by_title["No Cover"])

        lyrics = by_title["Harbour Lights"]["lyrics"]
        self.assertEqual(lyrics["source"], "lrc")
        self.assertIn("[00:01.00]Harbour lights", lyrics["synced"])
        self.assertIn("Harbour lights", lyrics["plain"])

        plain = by_title["Paper Boats"]["lyrics"]
        self.assertEqual(plain["synced"], "")
        self.assertIn("Paper boats", plain["plain"])
        self.assertNotIn("lyrics", by_title["Salt"])

        without_art = self.build(include_art=False)
        self.assertTrue(all("art_sha256" not in track for track in without_art["tracks"]))
        without_lyrics = self.build(include_lyrics=False)
        self.assertTrue(all("lyrics" not in track for track in without_lyrics["tracks"]))
        self.assertFalse(without_art["settings"]["include_art"])
        self.assertFalse(without_lyrics["settings"]["include_lyrics"])

    def test_track_payload_uses_metadata_and_curation(self):
        manifest = self.build()
        by_title = {track["title"]: track for track in manifest["tracks"]}
        salt = by_title["Salt"]
        self.assertEqual(salt["artist"], "Guest Singer")
        self.assertEqual(salt["album_artist"], "Aurora Fields")
        self.assertEqual(salt["rating"], 4)
        self.assertGreater(salt["curation_updated_at"], 0)
        self.assertTrue(salt["favorite"] is False)

        harbour = by_title["Harbour Lights"]
        self.assertEqual(harbour["path"], "Aurora Fields/2020 - Low Tide/01 - Harbour Lights.mp3")
        self.assertEqual(harbour["size"], self.paths["Harbour Lights"].stat().st_size)
        self.assertEqual(
            harbour["sha256"], hashlib.sha256(self.paths["Harbour Lights"].read_bytes()).hexdigest()
        )

        paper = by_title["Paper Boats"]
        self.assertEqual(paper["path"], "Nadia Okonkwo/2022 - Singles/01 - Paper Boats.mp3")
        self.assertEqual(paper["track_no"], 1)
        self.assertEqual(paper["disc_no"], 1)
        self.assertEqual(paper["year"], 2022)
        self.assertEqual(paper["genre"], "Soul")

    def test_playlists_are_ordered_and_smart_ones_are_static(self):
        manifest = self.build()
        by_name = {playlist["name"]: playlist for playlist in manifest["playlists"]}
        hash_by_title = {track["title"]: track["sha256"] for track in manifest["tracks"]}

        evening = by_name["Evening"]
        self.assertFalse(evening["smart"])
        self.assertEqual(
            evening["hashes"],
            [hash_by_title["Paper Boats"], hash_by_title["Harbour Lights"]],
        )

        indie = by_name["Indie"]
        self.assertFalse(indie["smart"])
        self.assertNotIn("rules", indie)
        self.assertEqual(
            set(indie["hashes"]),
            {hash_by_title["Harbour Lights"], hash_by_title["Salt"]},
        )

    def test_manifest_is_deterministic_apart_from_generated_at(self):
        first = self.build()
        second = self.build()
        self.assertRegex(first["generated_at"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        first.pop("generated_at")
        second.pop("generated_at")
        self.assertEqual(first, second)

    def test_excluded_paths_never_leak_the_desktop_root(self):
        manifest = self.patched_build()
        for entry in manifest["excluded"]:
            self.assertFalse(entry["path"].startswith("/"))
            self.assertNotIn(self.tmp.name, entry["path"])

    def test_cancellation_stops_before_hashing(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(SyncCancelled):
            self.build(cancel=cancel)
        self.assertEqual(self.db.sync_hashes(), {})

    def test_include_flags_leave_track_payload_valid(self):
        manifest = self.build(include_art=False, include_lyrics=False)
        self.assert_safe_manifest(manifest)
        self.assertFalse(manifest["settings"]["include_art"])
        self.assertFalse(manifest["settings"]["include_lyrics"])


class ManifestCancellationTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"MUSIKA_CACHE_DIR": str(self.root / "cache")})
        env.start()
        self.addCleanup(env.stop)
        self.db = Database(self.root / "library.db")
        self.path = self.root / "one.mp3"
        self.path.write_bytes(b"ID3-one")
        self.db.upsert_track(
            make_record(str(self.path), title="One", size=self.path.stat().st_size)
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_cancelled_manifest_stores_no_hashes(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(SyncCancelled):
            build_manifest(self.db, "dev", Selection(all_tracks=True), cancel=cancel)
        self.assertEqual(self.db.sync_hashes(), {})

    def test_warming_hashes_means_the_manifest_reads_nothing(self):
        # A first sync of a big library otherwise hashes inside the manifest
        # request, which used to outlast the phone's read timeout.
        self.assertGreaterEqual(warm_hash_cache(self.db), 1)
        self.assertIn(str(self.path.resolve()), self.db.sync_hashes())
        calls = []
        real = hashes.sha256_file

        def counting(*args, **kwargs):
            calls.append(args)
            return real(*args, **kwargs)

        with mock.patch.object(hashes, "sha256_file", counting):
            build_manifest(self.db, "dev", Selection(all_tracks=True))
        self.assertEqual(calls, [])

    def test_warming_is_cancellable(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(SyncCancelled):
            warm_hash_cache(self.db, cancel=cancel)
        self.assertEqual(self.db.sync_hashes(), {})


if __name__ == "__main__":
    unittest.main()


class ArtistImageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(self.root / "library.db")
        self.addCleanup(self.db.close)
        self.audio = self.root / "one.mp3"
        self.audio.write_bytes(b"ID3-one" * 100)
        self.db.upsert_track(
            make_record(
                str(self.audio),
                title="One",
                artist="Aurora Fields",
                albumartist="Aurora Fields",
                size=self.audio.stat().st_size,
            )
        )

    def manifest(self) -> dict:
        return build_manifest(self.db, "dev", Selection(all_tracks=True))

    def test_an_artist_without_a_portrait_is_omitted(self) -> None:
        self.assertEqual(self.manifest()["artists"], [])

    def test_a_portrait_travels_with_its_hash_and_size(self) -> None:
        portrait = self.root / "aurora.jpg"
        portrait.write_bytes(b"\xff\xd8\xff\xe0" + b"p" * 900)
        artist = next(a for a in self.db.artists() if a.name == "Aurora Fields")
        self.db.set_artist_image(artist.id, str(portrait))

        entry = self.manifest()["artists"][0]
        self.assertEqual(entry["name"], "Aurora Fields")
        self.assertEqual(entry["art_sha256"], hashlib.sha256(portrait.read_bytes()).hexdigest())
        self.assertEqual(entry["size"], portrait.stat().st_size)
        self.assertEqual(entry["file"], "aurora.jpg")

    def test_art_can_be_turned_off_for_a_device(self) -> None:
        portrait = self.root / "aurora.jpg"
        portrait.write_bytes(b"\xff\xd8\xff\xe0" + b"p" * 900)
        artist = next(a for a in self.db.artists() if a.name == "Aurora Fields")
        self.db.set_artist_image(artist.id, str(portrait))
        manifest = build_manifest(
            self.db, "dev", Selection(all_tracks=True), include_art=False
        )
        self.assertEqual(manifest["artists"], [])
