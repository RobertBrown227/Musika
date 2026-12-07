"""Selection unions, storage estimates and the hash cache."""

from __future__ import annotations

import hashlib
import os
import tempfile
import threading
import unittest
from pathlib import Path

from musika.db import Database
from musika.sync import SyncCancelled
from musika.sync.hashes import hash_for_track, sha256_file
from musika.sync.selection import Selection, select_tracks, storage_estimate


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


class SelectionTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / "library.db")
        self.paths: dict[str, Path] = {}

        def add(
            key: str,
            *,
            artist: str = "Aurora Fields",
            albumartist: str = "Aurora Fields",
            album: str = "Low Tide",
            track_no: int = 1,
            genre: str = "Indie Rock",
            data: bytes = b"ID3-selection-fixture",
        ):
            path = self.root / "music" / artist / album / f"{track_no:02d} {key}.mp3"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            info = path.stat()
            self.db.upsert_track(
                make_record(
                    str(path),
                    title=key,
                    artist=artist,
                    albumartist=albumartist,
                    album=album,
                    track_no=track_no,
                    genre=genre,
                    size=info.st_size,
                    mtime=info.st_mtime,
                )
            )
            self.paths[key] = path
            return self.db.track_by_path(str(path))

        self.a1 = add("Harbour Lights", track_no=1)
        self.a2 = add(
            "Salt", track_no=2, artist="Guest Singer", albumartist="Aurora Fields"
        )
        self.b1 = add(
            "Foundations", artist="The Cartographers", albumartist="The Cartographers",
            album="Bricks", track_no=1, genre="Folk",
        )
        self.b2 = add(
            "Chalk Lines", artist="The Cartographers", albumartist="The Cartographers",
            album="Bricks", track_no=2, genre="Folk",
        )

        self.regular = self.db.create_playlist("Evening")
        self.db.add_to_playlist(self.regular, self.b2.id)
        self.db.add_to_playlist(self.regular, self.a1.id)
        self.smart = self.db.create_smart_playlist(
            "Electronic",
            {"rules": [{"field": "genre", "op": "is", "value": "Indie Rock"}]},
        )
        self._smart = self.db.create_smart_playlist(
            "Cartographers",
            {"rules": [{"field": "artist", "op": "is", "value": "The Cartographers"}]},
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def titles(self, tracks):
        return [track.title for track in tracks]

    def test_all_tracks_are_sorted_by_album_artist_and_number(self):
        tracks = select_tracks(self.db, Selection(all_tracks=True))
        self.assertEqual(
            self.titles(tracks), ["Harbour Lights", "Salt", "Foundations", "Chalk Lines"]
        )

    def test_playlist_selection_follows_the_union_order(self):
        tracks = select_tracks(self.db, Selection(playlist_ids=(self.regular,)))
        self.assertEqual(self.titles(tracks), ["Harbour Lights", "Chalk Lines"])

    def test_album_and_artist_selection(self):
        album = next(a for a in self.db.albums() if a.title == "Bricks")
        tracks = select_tracks(self.db, Selection(album_ids=(album.id,)))
        self.assertEqual(self.titles(tracks), ["Foundations", "Chalk Lines"])

        artist = next(a for a in self.db.artists() if a.name == "The Cartographers")
        tracks = select_tracks(self.db, Selection(artist_ids=(artist.id,)))
        self.assertEqual(self.titles(tracks), ["Foundations", "Chalk Lines"])

    def test_overlapping_sources_dedupe_by_track_id(self):
        album = next(a for a in self.db.albums() if a.title == "Bricks")
        selection = Selection(
            all_tracks=True,
            playlist_ids=(self.regular,),
            album_ids=(album.id,),
            artist_ids=(album.artist_id,),
        )
        tracks = select_tracks(self.db, selection)
        self.assertEqual(len(tracks), 4)
        self.assertEqual(len({track.id for track in tracks}), 4)

    def test_smart_playlists_are_materialised(self):
        tracks = select_tracks(self.db, Selection(playlist_ids=(self.smart,)))
        self.assertEqual(self.titles(tracks), ["Harbour Lights", "Salt"])

        tracks = select_tracks(self.db, Selection(playlist_ids=(self._smart,)))
        self.assertEqual(self.titles(tracks), ["Foundations", "Chalk Lines"])

    def test_empty_selection_and_unknown_ids(self):
        self.assertEqual(select_tracks(self.db, Selection()), [])
        self.assertEqual(select_tracks(self.db, Selection(playlist_ids=(9999,))), [])
        self.assertEqual(select_tracks(self.db, Selection(album_ids=(9999,))), [])
        self.assertEqual(select_tracks(self.db, Selection(artist_ids=(9999,))), [])

    def test_selection_round_trip(self):
        selection = Selection(all_tracks=True, playlist_ids=(3, 1), album_ids=(2,))
        self.assertEqual(selection.playlist_ids, (3, 1))
        self.assertEqual(Selection.from_mapping(selection.as_dict()), selection)

    def test_storage_estimate_counts_unique_existing_files(self):
        tracks = select_tracks(self.db, Selection(all_tracks=True))
        expected = sum(path.stat().st_size for path in self.paths.values())
        estimate = storage_estimate(tracks)
        self.assertEqual(estimate["files"], 4)
        self.assertEqual(estimate["bytes"], expected)
        self.assertEqual(estimate["missing"], 0)
        self.assertEqual(estimate["duplicates"], 0)

        duplicated = storage_estimate(list(tracks) + [tracks[0]])
        self.assertEqual(duplicated["files"], 4)
        self.assertEqual(duplicated["bytes"], expected)
        self.assertEqual(duplicated["duplicates"], 1)

        missing = storage_estimate([make_record(str(self.root / "gone.mp3"))])
        self.assertEqual(missing, {"files": 0, "bytes": 0, "missing": 1, "duplicates": 0})

    def test_storage_estimate_accepts_paths_and_skips_directories(self):
        path = str(self.paths["Harbour Lights"])
        self.assertEqual(
            storage_estimate([path])["bytes"], self.paths["Harbour Lights"].stat().st_size
        )
        self.assertEqual(storage_estimate([str(self.root)])["missing"], 1)


class HashTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / "library.db")
        self.file = self.root / "track.mp3"
        self.file.write_bytes(b"ID3" + bytes(range(256)) * 17)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_sha256_file_matches_hashlib_and_chunk_sizes(self):
        expected = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.assertEqual(sha256_file(self.file), expected)
        self.assertEqual(sha256_file(self.file, chunk_size=7), expected)
        self.assertEqual(sha256_file(self.file, chunk_size=1024 * 1024), expected)

    def test_symlink_is_resolved(self):
        link = self.root / "link.mp3"
        link.symlink_to(self.file)
        self.assertEqual(sha256_file(link), sha256_file(self.file))

    def test_missing_and_non_regular_files_are_refused(self):
        with self.assertRaises(FileNotFoundError):
            sha256_file(self.root / "missing.mp3")
        with self.assertRaises(IsADirectoryError):
            sha256_file(self.root)
        directory_link = self.root / "dir-link"
        directory_link.symlink_to(self.root)
        with self.assertRaises(OSError):
            sha256_file(directory_link)

    def test_cache_is_reused_until_mtime_or_size_changes(self):
        first = hash_for_track(self.db, self.file)
        cached = self.db.sync_hashes()[str(self.file.resolve())]
        self.assertEqual(cached[2], first)

        # Same size and restored mtime: the cached digest must be returned even
        # though the bytes now differ, proving the file was not re-read.
        info = self.file.stat()
        self.file.write_bytes(b"XXX" + bytes(range(256)) * 17)
        os.utime(self.file, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(hash_for_track(self.db, self.file), first)

        # A different size invalidates the cache.
        new_bytes = self.file.read_bytes() + b"more"
        self.file.write_bytes(new_bytes)
        second = hash_for_track(self.db, self.file)
        self.assertEqual(second, hashlib.sha256(new_bytes).hexdigest())
        self.assertNotEqual(second, first)

    def test_mtime_change_invalidates_the_cache(self):
        first = hash_for_track(self.db, self.file)
        later = self.file.stat().st_mtime_ns + 1_000_000_000
        os.utime(self.file, ns=(later, later))
        second = hash_for_track(self.db, self.file)
        self.assertEqual(second, first)
        self.assertEqual(self.db.sync_hashes()[str(self.file.resolve())][0], later)

    def test_cancelled_hash_raises_and_stores_nothing(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(SyncCancelled):
            hash_for_track(self.db, self.file, cancel=cancel)
        self.assertEqual(self.db.sync_hashes(), {})
        with self.assertRaises(SyncCancelled):
            sha256_file(self.file, cancel=cancel)

    def test_cancellation_wins_even_when_the_digest_is_cached(self):
        hash_for_track(self.db, self.file)
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(SyncCancelled):
            hash_for_track(self.db, self.file, cancel=cancel)


if __name__ == "__main__":
    unittest.main()
