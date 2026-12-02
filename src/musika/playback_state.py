"""Playback memory: persist the local queue, current track and position."""

from __future__ import annotations

import time

POSITION_SAVE_SECONDS = 5.0
# restore_queue seeks at 400 ms; ignore its early position ticks so they cannot
# overwrite the saved position before the seek has landed.
RESTORE_GRACE_SECONDS = 1.0


class PlaybackState:
    """Saves the queue on changes and restores it paused on launch."""

    def __init__(self, library, player) -> None:
        self.library = library
        self.player = player
        self._last_save = 0.0
        self._restore_until = 0.0
        player.connect("queue-changed", self._on_queue_changed)
        player.connect("track-changed", self._on_queue_changed)
        player.connect("position-changed", self._on_position_changed)
        player.connect("stopped", self._on_stopped)

    # ------------------------------------------------------------------ events

    def _on_queue_changed(self, _player) -> None:
        if self._restoring():
            return
        self._save()

    def _on_position_changed(self, _player, _position: float, _duration: float) -> None:
        if self._restoring():
            return
        if time.monotonic() - self._last_save < POSITION_SAVE_SECONDS:
            return
        self._save()

    def _on_stopped(self, _player) -> None:
        if self._restoring():
            return
        self._save()

    def _restoring(self) -> bool:
        return time.monotonic() < self._restore_until

    # ------------------------------------------------------------------- state

    def _snapshot(self) -> tuple[list[int], int, float]:
        queue = [
            track
            for track in self.player.queue
            if track is not None and not track.is_stream and not track.is_radio
        ]
        index = 0
        current = self.player.current
        if current is not None:
            for position, track in enumerate(queue):
                if track.id == current.id:
                    index = position
                    break
            else:
                index = max(0, min(self.player.current_index, len(queue) - 1))
        return [track.id for track in queue], index, max(0.0, float(self.player.position))

    def _save(self) -> None:
        ids, index, position = self._snapshot()
        self._last_save = time.monotonic()
        if not ids:
            self.library.db.clear_playback_state()
            return
        self.library.db.save_playback_state(ids, index, position)

    def save_now(self) -> None:
        """Write the current queue now; used when the window is closing."""
        self._save()

    def clear(self) -> None:
        self._last_save = 0.0
        self.library.db.clear_playback_state()

    def restore(self) -> bool:
        """Restore the saved queue paused. Returns False when there is none."""
        state = self.library.db.load_playback_state()
        if not state:
            return False
        try:
            ids = [int(track_id) for track_id in state.get("track_ids") or []]
        except (TypeError, ValueError):
            return False
        if not ids:
            return False
        by_id = {track.id: track for track in self.library.db.tracks_by_ids(ids)}
        ordered = [
            by_id[track_id]
            for track_id in ids
            if track_id in by_id
            and not by_id[track_id].is_stream
            and not by_id[track_id].is_radio
        ]
        if not ordered:
            return False
        saved_index = max(0, min(int(state.get("index") or 0), len(ids) - 1))
        before = sum(1 for track_id in ids[:saved_index] if track_id in by_id)
        current_saved = ids[saved_index] in by_id and by_id[ids[saved_index]] in ordered
        index = before if current_saved else min(before, len(ordered) - 1)
        index = max(0, min(index, len(ordered) - 1))
        position = max(0.0, float(state.get("position") or 0.0))
        if not current_saved:
            # The saved position belonged to a track that is gone.
            position = 0.0
        self._restore_until = time.monotonic() + RESTORE_GRACE_SECONDS
        self.player.restore_queue(ordered, index, position)
        return True
