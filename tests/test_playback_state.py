"""Playback memory tests: queue round-trip with a fake player, no GStreamer."""

from __future__ import annotations

import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

from musika.db import Database
from musika.playback_state import PlaybackState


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


class FakePlayer:
    """The slice of Player that PlaybackState touches."""

    def __init__(self, queue=None, index: int = 0, position: float = 0.0) -> None:
        self._queue = list(queue or [])
        self._index = index
        self._position = position
        self.played = 0
        self.restored: list[tuple[list[int], int, float]] = []
        self.handlers: dict[str, list] = {}

    def connect(self, name: str, callback) -> None:
        self.handlers.setdefault(name, []).append(callback)

    def emit(self, name: str, *args) -> None:
        for callback in self.handlers.get(name, []):
            callback(self, *args)

    @property
    def queue(self):
        return list(self._queue)

    @property
    def current(self):
        if 0 <= self._index < len(self._queue):
            return self._queue[self._index]
        return None

    @property
    def current_index(self) -> int:
        return self._index

    @property
    def position(self) -> float:
        return self._position

    def restore_queue(self, tracks, start_index: int = 0, position: float = 0.0) -> None:
        tracks = list(tracks)
        self.restored.append(([track.id for track in tracks], start_index, position))
        self._queue = tracks
        self._index = start_index
        self._position = position

    def play(self) -> None:
        self.played += 1


class PlaybackStateTest(unittest.TestCase):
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
        self.library = SimpleNamespace(db=self.db)
        self.tracks = self.db.tracks()

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def test_round_trip_restores_queue_index_and_position(self) -> None:
        player = FakePlayer(queue=self.tracks, index=1, position=42.5)
        state = PlaybackState(self.library, player)
        state.save_now()

        saved = self.db.load_playback_state()
        self.assertEqual(saved["track_ids"], [track.id for track in self.tracks])
        self.assertEqual(saved["index"], 1)
        self.assertAlmostEqual(saved["position"], 42.5)

        restored = FakePlayer()
        PlaybackState(self.library, restored).restore()

        self.assertEqual([track.id for track in restored.queue], [t.id for t in self.tracks])
        self.assertEqual(restored.current_index, 1)
        self.assertAlmostEqual(restored.position, 42.5)
        self.assertEqual(
            restored.restored,
            [([track.id for track in self.tracks], 1, 42.5)],
        )

    def test_restore_never_starts_playback(self) -> None:
        player = FakePlayer(queue=self.tracks, index=2, position=99.0)
        PlaybackState(self.library, player).save_now()

        restored = FakePlayer()
        self.assertTrue(PlaybackState(self.library, restored).restore())
        self.assertEqual(restored.played, 0)

    def test_missing_tracks_are_filtered_and_index_clamped(self) -> None:
        ids = [track.id for track in self.tracks]
        self.db.save_playback_state([ids[0], 999_999, ids[2]], 2, 12.0)

        player = FakePlayer()
        self.assertTrue(PlaybackState(self.library, player).restore())

        self.assertEqual([track.id for track in player.queue], [ids[0], ids[2]])
        self.assertEqual(player.current_index, 1)
        self.assertAlmostEqual(player.position, 12.0)

    def test_missing_current_track_resets_position(self) -> None:
        ids = [track.id for track in self.tracks]
        self.db.save_playback_state([ids[0], 999_999], 1, 30.0)

        player = FakePlayer()
        self.assertTrue(PlaybackState(self.library, player).restore())

        self.assertEqual([track.id for track in player.queue], [ids[0]])
        self.assertEqual(player.current_index, 0)
        self.assertAlmostEqual(player.position, 0.0)

    def test_empty_and_cleared_state_returns_false(self) -> None:
        player = FakePlayer()
        state = PlaybackState(self.library, player)
        self.assertFalse(state.restore())
        self.assertEqual(player.restored, [])

        source = FakePlayer(queue=self.tracks, index=0, position=10.0)
        PlaybackState(self.library, source).save_now()
        state.clear()
        self.assertIsNone(self.db.load_playback_state())
        self.assertFalse(state.restore())

    def test_streams_are_not_saved(self) -> None:
        stream = replace(self.tracks[0], id=500_000, stream_url="https://youtu.be/example")
        player = FakePlayer(queue=[self.tracks[1], stream], index=0, position=5.0)
        PlaybackState(self.library, player).save_now()

        saved = self.db.load_playback_state()
        self.assertEqual(saved["track_ids"], [self.tracks[1].id])
        self.assertEqual(saved["index"], 0)

    def test_position_saves_are_debounced(self) -> None:
        player = FakePlayer(queue=self.tracks, index=0, position=20.0)
        state = PlaybackState(self.library, player)
        state.save_now()

        player._position = 40.0
        player.emit("position-changed", 40.0, 180.0)
        self.assertAlmostEqual(self.db.load_playback_state()["position"], 20.0)

        state._last_save = time.monotonic() - 6.0
        player._position = 41.0
        player.emit("position-changed", 41.0, 180.0)
        self.assertAlmostEqual(self.db.load_playback_state()["position"], 41.0)

    def test_queue_change_saves_immediately(self) -> None:
        player = FakePlayer(queue=self.tracks, index=0, position=20.0)
        state = PlaybackState(self.library, player)
        state.save_now()

        player._queue = [self.tracks[2], self.tracks[0]]
        player._index = 0
        player._position = 33.0
        player.emit("queue-changed")

        saved = self.db.load_playback_state()
        self.assertEqual(saved["track_ids"], [self.tracks[2].id, self.tracks[0].id])
        self.assertEqual(saved["index"], 0)
        self.assertAlmostEqual(saved["position"], 33.0)

    def test_cleared_queue_removes_saved_state(self) -> None:
        player = FakePlayer(queue=self.tracks, index=0, position=20.0)
        state = PlaybackState(self.library, player)
        state.save_now()

        player._queue = []
        player._index = -1
        player._position = 0.0
        player.emit("queue-changed")

        self.assertIsNone(self.db.load_playback_state())


if __name__ == "__main__":
    unittest.main()
