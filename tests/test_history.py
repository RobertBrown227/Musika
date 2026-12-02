"""PlaybackHistory thresholds and skip handling."""

from __future__ import annotations

import unittest

from musika.history import PlaybackHistory
from musika.models import Track


class FakePlayer:
    def __init__(self) -> None:
        self.callbacks: dict[str, list] = {}
        self.current = None

    def connect(self, name: str, callback) -> None:
        self.callbacks.setdefault(name, []).append(callback)

    def emit(self, name: str, *args) -> None:
        for callback in self.callbacks.get(name, []):
            callback(self, *args)


class FakeDB:
    def __init__(self) -> None:
        self.plays: list[tuple[int, float, bool, bool]] = []
        self.completed: list[tuple[int, float]] = []

    def record_play(self, track_id, seconds, completed=False, skipped=False) -> int:
        self.plays.append((track_id, seconds, completed, skipped))
        return len(self.plays)

    def mark_play_completed(self, event_id, seconds) -> None:
        self.completed.append((event_id, seconds))


class FakeLibrary:
    def __init__(self) -> None:
        self.db = FakeDB()


class HistoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.player = FakePlayer()
        self.library = FakeLibrary()
        self.history = PlaybackHistory(self.library, self.player)

    def _track(self, duration: float) -> Track:
        return Track(id=7, path="/music/song.mp3", title="Song", duration=duration)

    def test_half_way_counts_as_a_play_immediately(self):
        self.player.current = self._track(100.0)
        self.player.emit("track-changed")
        self.player.emit("position-changed", 60.0, 100.0)
        # Recorded while the track is still playing, not only at the end.
        self.assertEqual(len(self.library.db.plays), 1)
        self.assertEqual(self.library.db.plays[0][0], 7)
        self.assertFalse(self.library.db.plays[0][3])

    def test_short_listen_becomes_a_skip(self):
        self.player.current = self._track(200.0)
        self.player.emit("track-changed")
        self.player.emit("position-changed", 10.0, 200.0)
        self.player.current = None
        self.player.emit("track-changed")
        self.assertEqual(len(self.library.db.plays), 1)
        self.assertTrue(self.library.db.plays[0][3])

    def test_too_short_listen_is_ignored(self):
        self.player.current = self._track(200.0)
        self.player.emit("track-changed")
        self.player.emit("position-changed", 2.0, 200.0)
        self.player.current = None
        self.player.emit("track-changed")
        self.assertEqual(self.library.db.plays, [])

    def test_stop_flushes_unfinished_track(self):
        self.player.current = self._track(40.0)
        self.player.emit("track-changed")
        self.player.emit("position-changed", 25.0, 40.0)
        self.player.emit("stopped")
        self.assertEqual(len(self.library.db.plays), 1)


if __name__ == "__main__":
    unittest.main()
