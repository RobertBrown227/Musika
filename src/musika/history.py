"""Playback history: count plays, remember skips and last-played tracks."""

from __future__ import annotations

import time
from typing import Optional

from .models import Track

MIN_SKIP_SECONDS = 5.0


class PlaybackHistory:
    """Listens to the player and writes play events to the library.

    A play is recorded as soon as the threshold is crossed so the History page
    and play counts update during playback, not only when the track ends. The
    event is marked complete if the track reaches its end.
    """

    def __init__(self, library, player) -> None:
        self.library = library
        self.player = player
        self._track: Optional[Track] = None
        self._started_at = 0.0
        self._max_position = 0.0
        self._duration = 0.0
        self._event_id = 0
        player.connect("track-changed", self._on_track_changed)
        player.connect("position-changed", self._on_position_changed)
        player.connect("stopped", lambda _player: self.flush())

    # ------------------------------------------------------------------ events

    def _on_track_changed(self, _player) -> None:
        self.flush()
        track = self.player.current
        if track is None or track.is_radio or track.is_stream:
            self._track = None
            return
        self._track = track
        self._started_at = time.time()
        self._max_position = 0.0
        self._duration = float(track.duration or 0.0)
        self._event_id = 0

    def _on_position_changed(self, _player, position: float, duration: float) -> None:
        track = self._track
        if track is None:
            return
        if position > self._max_position:
            self._max_position = float(position)
        if duration and duration > 0:
            self._duration = float(duration)
        if not self._event_id and self._max_position >= self.threshold():
            self._event_id = self.library.db.record_play(
                track.id, self._max_position, completed=False, skipped=False
            )

    def threshold(self) -> float:
        """A play counts after half the track, or four minutes, whichever first."""
        if self._duration <= 0:
            return 30.0
        return min(240.0, max(20.0, self._duration * 0.5))

    def flush(self) -> None:
        track = self._track
        if track is None:
            return
        seconds = self._max_position
        duration = self._duration
        event_id = self._event_id
        self._track = None
        self._event_id = 0
        if event_id:
            if duration > 0 and seconds >= duration - 2.0:
                self.library.db.mark_play_completed(event_id, seconds)
        elif seconds >= MIN_SKIP_SECONDS:
            self.library.db.record_play(track.id, seconds, completed=False, skipped=True)
        self._started_at = 0.0
        self._max_position = 0.0
