"""GStreamer-backed audio player with a queue, shuffle and repeat."""

from __future__ import annotations

import os
import random
import sys
import threading
import time
from typing import Optional, Sequence

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GLib", "2.0")
gi.require_version("GObject", "2.0")
from gi.repository import GLib, GObject, Gst

from .models import Track

REPEAT_MODES = ("off", "all", "one")
RESTORE_PREROLL_MS = 400
EQ_BANDS = 10
EQ_MIN_DB = -24.0
EQ_MAX_DB = 12.0
EQ_FLAT = [0.0] * EQ_BANDS


class Player(GObject.Object):
    __gtype_name__ = "MusikaPlayer"

    __gsignals__ = {
        "playing-changed": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
        "track-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "position-changed": (GObject.SignalFlags.RUN_FIRST, None, (float, float)),
        "queue-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "volume-changed": (GObject.SignalFlags.RUN_FIRST, None, (float,)),
        "shuffle-changed": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
        "repeat-changed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        "loading-changed": (GObject.SignalFlags.RUN_FIRST, None, (bool,)),
        "equalizer-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "spectrum": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "stopped": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "error": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(
        self,
        volume: float = 0.8,
        muted: bool = False,
        equalizer_enabled: bool = False,
        equalizer_bands: Optional[Sequence[float]] = None,
        replaygain_mode: str = "off",
        gapless: bool = True,
    ) -> None:
        super().__init__()
        self._eq_bands = self._normalise_bands(equalizer_bands)
        self._eq_enabled = bool(equalizer_enabled)
        self._eq_element = None
        self._eq_available = False
        self._filter = None
        self._rg_element = None
        self._rg_mode = replaygain_mode if replaygain_mode in ("off", "track", "album") else "off"
        self._gapless = bool(gapless)
        self._gapless_pending = False
        self._gapless_switch_at = 0.0
        self._gapless_source = 0
        self._spectrum = None
        self._spectrum_available = False
        self._spectrum_enabled = False
        self._queue: list[Track] = []
        self._pos = -1
        self._history: list[int] = []
        self._shuffle = False
        self._repeat = "off"
        self._bag: list[int] = []
        self._duration = 0.0
        self._volume = max(0.0, min(1.0, volume))
        self._muted = muted
        self._playing = False
        self._errors = 0
        self._tick_source = 0
        self._stream_token = 0
        self._stream_pending = False
        self._prefetching: set[str] = set()
        # A restored queue starts with metadata only; the GStreamer pipeline is
        # created on the first play. Prerolling an old track at launch is what
        # exposed a crash in the EQ/ReplayGain filter chain.
        self._restore_pending = False
        self._restore_position = 0.0

        self._playbin = Gst.ElementFactory.make("playbin", "musika-playbin")
        if self._playbin is None:
            raise RuntimeError("GStreamer playbin is not available")
        # GstPlayFlags.AUDIO (1 << 1) | GstPlayFlags.SOFT_VOLUME (1 << 4).
        # This typelib does not expose the PlayFlags enum, so use the raw value.
        # (0x0A would switch on VIS instead of SOFT_VOLUME and break playback.)
        self._playbin.set_property("flags", 0x12)
        test_sink = os.environ.get("MUSIKA_AUDIO_SINK")
        if test_sink:
            sink = Gst.ElementFactory.make(test_sink, "musika-sink")
            if sink is not None:
                if sink.find_property("sync") is not None:
                    sink.set_property("sync", True)
                self._playbin.set_property("audio-sink", sink)
                if os.environ.get("MUSIKA_DEBUG"):
                    print(
                        f"Musika: audio sink {test_sink} sync="
                        f"{sink.get_property('sync') if sink.find_property('sync') else '-'}",
                        file=sys.stderr,
                    )
        bus = self._playbin.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._on_bus_message)
        self._playbin.connect("about-to-finish", self._on_about_to_finish)
        self._setup_equalizer()
        self._apply_volume()
        self._tick_source = GLib.timeout_add(1000, self._tick)

    # ---------------------------------------------------------------- playback

    @property
    def queue(self) -> list[Track]:
        return list(self._queue)

    @property
    def current(self) -> Optional[Track]:
        if 0 <= self._pos < len(self._queue):
            return self._queue[self._pos]
        return None

    @property
    def current_index(self) -> int:
        return self._pos

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def loading(self) -> bool:
        return self._stream_pending

    @property
    def position(self) -> float:
        ok, position = self._playbin.query_position(Gst.Format.TIME)
        return position / Gst.SECOND if ok else 0.0

    @property
    def duration(self) -> float:
        return self._duration

    @property
    def shuffle(self) -> bool:
        return self._shuffle

    @property
    def repeat(self) -> str:
        return self._repeat

    @property
    def volume(self) -> float:
        return self._volume

    @property
    def muted(self) -> bool:
        return self._muted

    @property
    def equalizer_available(self) -> bool:
        return self._eq_available

    @property
    def equalizer_enabled(self) -> bool:
        return self._eq_enabled and self._eq_available

    @property
    def equalizer_bands(self) -> list[float]:
        return list(self._eq_bands)

    @property
    def replaygain_mode(self) -> str:
        return self._rg_mode

    def set_replaygain_mode(self, mode: str) -> None:
        mode = mode if mode in ("off", "track", "album") else "off"
        if mode == self._rg_mode:
            return
        was_off = self._rg_mode == "off"
        self._rg_mode = mode
        if was_off or mode == "off":
            # The element is only in the chain when enabled, so rebuild it.
            self._build_audio_filter(mode != "off")
            return
        if self._rg_element is not None:
            self._rg_element.set_property("album-mode", mode == "album")
        self._apply_equalizer()

    @property
    def gapless(self) -> bool:
        return self._gapless

    def set_gapless(self, enabled: bool) -> None:
        self._gapless = bool(enabled)

    def play_tracks(self, tracks: Sequence[Track], start_index: int = 0) -> None:
        tracks = [track for track in tracks if track is not None]
        if not tracks:
            return
        self._queue = list(tracks)
        self._errors = 0
        self._history = []
        self._pos = max(0, min(start_index, len(self._queue) - 1))
        self._restore_pending = False
        self._restore_position = 0.0
        if os.environ.get("MUSIKA_DEBUG"):
            print(
                f"Musika: play_tracks start={start_index} -> {self.current.title if self.current else None}",
                file=sys.stderr,
            )
        self._rebuild_bag()
        self.emit("queue-changed")
        self._start_current()

    def restore_queue(
        self, tracks: Sequence[Track], start_index: int = 0, position: float = 0.0
    ) -> None:
        """Rebuild a saved queue paused at ``position``, without playing.

        Playback memory restores what was playing when the app last closed; the
        user presses play. The pipeline is deliberately left alone until then:
        prerolling a restored track at launch can crash inside the EQ/ReplayGain
        filter chain. ``position`` is applied after the first play.
        """
        tracks = [track for track in tracks if track is not None]
        if not tracks:
            self.clear_queue()
            return
        self._stream_token += 1
        self._cancel_gapless()
        self._set_loading(False)
        self._queue = list(tracks)
        self._errors = 0
        self._history = []
        self._pos = max(0, min(int(start_index), len(self._queue) - 1))
        self._restore_pending = True
        self._restore_position = max(0.0, float(position or 0.0))
        self._rebuild_bag()
        self.emit("queue-changed")
        self._prepare_restored()

    def _prepare_restored(self) -> None:
        track = self.current
        if track is None:
            self._restore_pending = False
            return
        self._set_playing(False)
        self._duration = float(track.duration or 0.0)
        self.emit("track-changed")
        self.emit("position-changed", min(self._restore_position, self._duration), self._duration)

    def _restore_seek(self, position: float, retries: int) -> bool:
        """Seek a restored, paused queue to its saved position."""
        if self.current is None or self._stream_pending:
            return False
        duration = self._duration
        if duration <= 0:
            ok, value = self._playbin.query_duration(Gst.Format.TIME)
            if ok and value > 0:
                duration = value / Gst.SECOND
        target = max(0.0, float(position))
        if duration > 0:
            target = min(target, duration)
        if target <= 0.0:
            return False
        ok, current = self._playbin.query_position(Gst.Format.TIME)
        if ok and abs(current / Gst.SECOND - target) <= 1.0:
            return False
        self._playbin.seek_simple(
            Gst.Format.TIME,
            Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
            int(target * Gst.SECOND),
        )
        if retries > 0:
            GLib.timeout_add(RESTORE_PREROLL_MS, self._restore_seek, target, retries - 1)
        return False

    def enqueue(self, tracks: Sequence[Track], next_up: bool = False) -> None:
        tracks = [t for t in tracks if t is not None]
        if not tracks:
            return
        if not self._queue or self._pos < 0:
            self.play_tracks(tracks)
            return
        if next_up:
            insert_at = self._pos + 1
            self._queue[insert_at:insert_at] = list(tracks)
        else:
            self._queue.extend(tracks)
        self._rebuild_bag()
        self.emit("queue-changed")

    def clear_queue(self) -> None:
        self.stop()
        self._queue = []
        self._pos = -1
        self._bag = []
        self._history = []
        self.emit("queue-changed")

    def move_queue_item(self, from_index: int, to_index: int) -> bool:
        if not (0 <= from_index < len(self._queue)):
            return False
        to_index = max(0, min(int(to_index), len(self._queue) - 1))
        if to_index == from_index:
            return False
        track = self._queue.pop(from_index)
        self._queue.insert(to_index, track)
        if from_index == self._pos:
            self._pos = to_index
        elif from_index < self._pos <= to_index:
            self._pos -= 1
        elif to_index <= self._pos < from_index:
            self._pos += 1
        self._rebuild_bag()
        self.emit("queue-changed")
        return True

    def remove_queue_item(self, index: int) -> bool:
        if not (0 <= index < len(self._queue)):
            return False
        self._queue.pop(index)
        if index < self._pos:
            self._pos -= 1
        elif index == self._pos:
            if self._queue:
                self.stop()
                self._pos = min(self._pos, len(self._queue) - 1)
                self._start_current()
                self.play()
            else:
                self.stop()
                self._pos = -1
        self._rebuild_bag()
        self.emit("queue-changed")
        return True

    def clear_upcoming(self) -> int:
        if self._pos < 0:
            return 0
        removed = len(self._queue) - self._pos - 1
        if removed > 0:
            del self._queue[self._pos + 1:]
            self._rebuild_bag()
            self.emit("queue-changed")
        return max(0, removed)

    def play(self) -> None:
        if self._stream_pending:
            # The stream is still being fetched; _stream_ready starts it.
            return
        if self._restore_pending:
            position = self._restore_position
            self._restore_pending = False
            self._restore_position = 0.0
            self._start_current()
            if position > 0:
                GLib.timeout_add(
                    RESTORE_PREROLL_MS, self._restore_seek, float(position), 2
                )
            return
        if self.current is None:
            if self._queue:
                self._pos = 0
                self._start_current()
            return
        self._playbin.set_state(Gst.State.PLAYING)

    def pause(self) -> None:
        self._playbin.set_state(Gst.State.PAUSED)

    def toggle(self) -> None:
        if self.current is None:
            self.play()
        elif self._playing:
            self.pause()
        else:
            self.play()

    def stop(self) -> None:
        self._stream_token += 1
        self._cancel_gapless()
        self._set_loading(False)
        self._restore_pending = False
        self._restore_position = 0.0
        self._playbin.set_state(Gst.State.READY)
        self._set_playing(False)
        self.emit("stopped")
        self.emit("position-changed", 0.0, self._duration)

    def _cancel_gapless(self) -> None:
        if self._gapless_source:
            GLib.source_remove(self._gapless_source)
            self._gapless_source = 0
        self._gapless_pending = False

    def _start_current(self) -> None:
        self._stream_token += 1
        self._set_loading(False)
        self._cancel_gapless()
        track = self.current
        if track is None:
            self.stop()
            return
        if track.is_radio:
            self._start_radio(track)
            return
        if track.stream_url:
            self._start_stream(track)
            return
        if not os.path.exists(track.path):
            self.emit("error", f"File not found: {os.path.basename(track.path)}")
            self._fail_and_advance()
            return
        self._duration = float(track.duration or 0.0)
        self._playbin.set_state(Gst.State.READY)
        self._playbin.set_property("uri", GLib.filename_to_uri(track.path, None))
        self._playbin.set_state(Gst.State.PLAYING)
        self._playbin.set_property("volume", self._volume if not self._muted else 0.0)
        self.emit("track-changed")
        self.emit("position-changed", 0.0, self._duration)

    # ---------------------------------------------------------------- streaming

    def _start_radio(self, track: Track) -> None:
        """Play a live MP3 or HLS radio stream directly with playbin."""
        self._stream_token += 1
        self._set_loading(False)
        self._duration = 0.0
        self._playbin.set_state(Gst.State.READY)
        self._playbin.set_property("uri", track.stream_url or "")
        self._playbin.set_state(Gst.State.PLAYING)
        self._playbin.set_property("volume", self._volume if not self._muted else 0.0)
        self.emit("track-changed")
        self.emit("position-changed", 0.0, 0.0)

    def _start_stream(self, track: Track) -> None:
        """Fetch a YouTube track into the cache off the main loop, then play it."""
        from . import stream as stream_module

        token = self._stream_token
        self._set_loading(True)
        self._errors = 0
        self._duration = float(track.duration or 0.0)
        # Stop the previous source but keep its URI: blanking the uri makes
        # playbin raise "Internal data stream error" asynchronously. play() is
        # a no-op while a stream is pending, so nothing can restart it.
        self._playbin.set_state(Gst.State.READY)
        self._set_playing(False)
        self.emit("track-changed")
        self.emit("position-changed", 0.0, self._duration)

        def work() -> None:
            try:
                info = stream_module.prepare(track.stream_url or track.path)
            except Exception as exc:  # network, yt-dlp, or a dead video
                GLib.idle_add(self._stream_failed, token, str(exc))
                return
            GLib.idle_add(self._stream_ready, token, info)

        threading.Thread(target=work, name="musika-stream", daemon=True).start()

    def _stream_ready(self, token: int, info: dict) -> bool:
        if token != self._stream_token or self.current is None:
            return False
        path = info.get("path") or ""
        if not path or not os.path.isfile(path):
            self._set_loading(False)
            self.emit("error", "Could not fetch that track from YouTube.")
            self._fail_and_advance()
            return False
        self._set_loading(False)
        current = self.current
        if current is not None:
            if not current.duration:
                current.duration = info.get("duration") or None
            if info.get("art_path"):
                current.art_path = info["art_path"]
        self._duration = float(info.get("duration") or self._duration or 0.0)
        self._playbin.set_property("uri", GLib.filename_to_uri(path, None))
        self._playbin.set_state(Gst.State.PLAYING)
        self._playbin.set_property("volume", self._volume if not self._muted else 0.0)
        self._set_playing(True)
        self.emit("track-changed")
        self.emit("position-changed", 0.0, self._duration)
        self._prefetch_next()
        return False

    def _prefetch_next(self) -> None:
        """Fetch the next queued stream track while this one plays."""
        index = self._pos + 1
        if index >= len(self._queue):
            return
        upcoming = self._queue[index]
        url = upcoming.stream_url or ""
        if not url or url in self._prefetching:
            return
        self._prefetching.add(url)
        from . import stream as stream_module

        def work() -> None:
            try:
                stream_module.prepare(url)
            except Exception:
                pass
            finally:
                GLib.idle_add(self._prefetching.discard, url)

        threading.Thread(target=work, name="musika-prefetch", daemon=True).start()

    def _stream_failed(self, token: int, message: str) -> bool:
        if token != self._stream_token:
            return False
        self._set_loading(False)
        self.emit("error", f"Could not play that link: {message}")
        self._fail_and_advance()
        return False

    def _fail_and_advance(self) -> None:
        self._errors += 1
        if self._errors > 8:
            self.stop()
            self.emit("error", "Stopped after too many unplayable files.")
            return
        index = self._next_index()
        if index is None:
            self.stop()
        else:
            self._pos = index
            self._start_current()

    def play_index(self, index: int) -> None:
        if 0 <= index < len(self._queue):
            self._history.append(self._pos)
            self._pos = index
            self._start_current()
            self.play()

    def next(self, user: bool = True) -> None:
        if not self._queue:
            return
        if user:
            self._errors = 0
        if self._repeat == "one" and not user:
            self._restart()
            return
        index = self._next_index()
        if index is None:
            self.stop()
            return
        self._history.append(self._pos)
        self._pos = index
        self._start_current()

    def previous(self) -> None:
        if not self._queue:
            return
        if self.position > 3.0:
            self.seek(0.0)
            return
        if self._history:
            self._pos = self._history.pop()
        elif self._pos > 0:
            self._pos -= 1
        else:
            self._pos = 0
        self._start_current()

    def _restart(self) -> None:
        self.seek(0.0)
        self._playbin.set_state(Gst.State.PLAYING)

    def _next_index(self) -> Optional[int]:
        if not self._queue:
            return None
        if self._shuffle:
            if not self._bag:
                if self._repeat != "all":
                    return None
                self._rebuild_bag(keep_current=False)
                if not self._bag:
                    return None
            return self._bag.pop(0)
        candidate = self._pos + 1
        if candidate >= len(self._queue):
            if self._repeat == "all":
                return 0
            return None
        return candidate

    def _rebuild_bag(self, keep_current: bool = True) -> None:
        indices = list(range(len(self._queue)))
        random.shuffle(indices)
        if keep_current and self._pos in indices and len(indices) > 1:
            indices.remove(self._pos)
        self._bag = indices

    # ---------------------------------------------------------------- controls

    def seek(self, seconds: float) -> None:
        if self.current is None or self._stream_pending:
            return
        if self.current.is_radio:
            return
        seconds = max(0.0, min(seconds, max(self._duration, 0.0)))
        self._playbin.seek_simple(
            Gst.Format.TIME,
            Gst.SeekFlags.FLUSH | Gst.SeekFlags.KEY_UNIT,
            int(seconds * Gst.SECOND),
        )

    def seek_fraction(self, fraction: float) -> None:
        if self._duration > 0:
            self.seek(max(0.0, min(1.0, fraction)) * self._duration)

    def set_volume(self, volume: float) -> None:
        self._volume = max(0.0, min(1.0, volume))
        self._apply_volume()
        self.emit("volume-changed", self._volume)

    def set_muted(self, muted: bool) -> None:
        self._muted = muted
        self._apply_volume()
        self.emit("volume-changed", self._volume)

    def _apply_volume(self) -> None:
        self._playbin.set_property("volume", 0.0 if self._muted else self._volume)

    # -------------------------------------------------------------- equalizer

    def set_equalizer_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled) and self._eq_available
        if enabled == self._eq_enabled:
            return
        self._eq_enabled = enabled
        self._apply_equalizer()
        self.emit("equalizer-changed")

    def set_equalizer_bands(self, bands: Sequence[float]) -> None:
        values = self._normalise_bands(bands)
        if values == self._eq_bands:
            return
        self._eq_bands = values
        self._apply_eq_bands()
        self.emit("equalizer-changed")

    @staticmethod
    def _normalise_bands(bands: Optional[Sequence[float]]) -> list[float]:
        values = []
        for value in list(bands or [])[:EQ_BANDS]:
            try:
                number = float(value)
            except (TypeError, ValueError):
                number = 0.0
            values.append(max(EQ_MIN_DB, min(EQ_MAX_DB, number)))
        values.extend([0.0] * (EQ_BANDS - len(values)))
        return values

    def _setup_equalizer(self) -> None:
        if self._playbin.find_property("audio-filter") is None:
            return
        self._build_audio_filter(self._rg_mode != "off")

    def _build_audio_filter(self, include_gain: bool) -> None:
        """(Re)build the filter bin; ReplayGain is only present when enabled."""
        conv_in = Gst.ElementFactory.make("audioconvert", "musika-eq-in")
        conv_out = Gst.ElementFactory.make("audioconvert", "musika-eq-out")
        equalizer = Gst.ElementFactory.make("equalizer-10bands", "musika-eq")
        spectrum = Gst.ElementFactory.make("spectrum", "musika-spectrum")
        gain = Gst.ElementFactory.make("rgvolume", "musika-replaygain") if include_gain else None
        if conv_in is None or conv_out is None:
            return
        if equalizer is None and spectrum is None and gain is None:
            return

        self._rg_element = gain
        chain = [conv_in]
        if gain is not None:
            gain.set_property("album-mode", self._rg_mode == "album")
            chain.append(gain)
        if equalizer is not None:
            self._eq_element = equalizer
            self._eq_available = True
            chain.append(equalizer)
        if spectrum is not None:
            self._spectrum = spectrum
            self._spectrum_available = True
            spectrum.set_property("bands", 48)
            spectrum.set_property("threshold", -80.0)
            spectrum.set_property("interval", 50 * Gst.MSECOND)
            spectrum.set_property("post-messages", self._spectrum_enabled)
            spectrum.set_property("multi-channel", False)
            chain.append(spectrum)
        chain.append(conv_out)

        audio_filter = Gst.Bin.new("musika-audio-filter")
        for element in chain:
            audio_filter.add(element)
        for first, second in zip(chain, chain[1:]):
            first.link(second)
        audio_filter.add_pad(
            Gst.GhostPad.new("sink", conv_in.get_static_pad("sink"))
        )
        audio_filter.add_pad(
            Gst.GhostPad.new("src", conv_out.get_static_pad("src"))
        )
        self._filter = audio_filter
        self._apply_eq_bands()
        self._apply_equalizer()

    def set_spectrum_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled) and self._spectrum_available
        if enabled == self._spectrum_enabled:
            return
        self._spectrum_enabled = enabled
        if self._spectrum is not None:
            self._spectrum.set_property("post-messages", enabled)
        self._apply_equalizer()

    @property
    def spectrum_available(self) -> bool:
        return self._spectrum_available

    def _apply_equalizer(self) -> None:
        if self._filter is None:
            return
        # Audio only passes through the filter chain when the EQ, ReplayGain
        # or the visualizer is actually in use; otherwise playbin bypasses it.
        active = (
            self._eq_enabled
            or self._spectrum_enabled
            or (self._rg_mode != "off" and self._rg_element is not None)
        )
        self._playbin.set_property("audio-filter", self._filter if active else None)

    def _apply_eq_bands(self) -> None:
        element = self._eq_element
        if element is None:
            return
        for index, value in enumerate(self._eq_bands):
            prop = f"band{index}"
            if element.find_property(prop) is not None:
                element.set_property(prop, float(value))

    def set_shuffle(self, shuffle: bool) -> None:
        self._shuffle = bool(shuffle)
        self._rebuild_bag()
        self.emit("shuffle-changed", self._shuffle)

    def set_repeat(self, mode: str) -> None:
        self._repeat = mode if mode in REPEAT_MODES else "off"
        self.emit("repeat-changed", self._repeat)

    def cycle_repeat(self) -> str:
        index = REPEAT_MODES.index(self._repeat)
        self._repeat = REPEAT_MODES[(index + 1) % len(REPEAT_MODES)]
        self.emit("repeat-changed", self._repeat)
        return self._repeat

    # -------------------------------------------------------------------- gst

    def _set_playing(self, playing: bool) -> None:
        if playing != self._playing:
            self._playing = playing
            self.emit("playing-changed", playing)

    def _set_loading(self, loading: bool) -> None:
        if loading != self._stream_pending:
            self._stream_pending = loading
            self.emit("loading-changed", loading)

    def _tick(self) -> bool:
        try:
            was_playing = self._playing
            state = self._playbin.get_state(0)[1]
            playing = state == Gst.State.PLAYING
            self._set_playing(playing)
            if self._stream_pending:
                return True
            if not playing:
                # A paused seek or pause should update the UI once, then the
                # 5 Hz poll can go quiet until playback resumes.
                if was_playing:
                    current = self.current
                    if current is not None and not current.is_radio:
                        ok, position = self._playbin.query_position(Gst.Format.TIME)
                        if ok:
                            self.emit(
                                "position-changed",
                                position / Gst.SECOND,
                                self._duration,
                            )
                return True
            current = self.current
            if current is not None and not current.is_radio:
                ok, position = self._playbin.query_position(Gst.Format.TIME)
                if ok:
                    self.emit("position-changed", position / Gst.SECOND, self._duration)
        except Exception:
            import traceback

            traceback.print_exc()
            sys.stderr.flush()
        return True

    def _on_about_to_finish(self, _playbin) -> None:
        """Prime the next local file so playbin continues without a gap."""
        if not self._gapless or self._stream_pending or self._gapless_pending:
            return
        current = self.current
        if current is None or current.is_radio or current.stream_url:
            return
        if self._repeat == "one":
            index = self._pos
        else:
            index = self._next_index()
        if index is None or not (0 <= index < len(self._queue)):
            return
        upcoming = self._queue[index]
        if upcoming.is_radio or upcoming.stream_url:
            return
        if not os.path.exists(upcoming.path):
            return
        if self._gapless_source:
            GLib.source_remove(self._gapless_source)
            self._gapless_source = 0
        self._gapless_pending = True
        self._gapless_switch_at = time.monotonic()
        self._playbin.set_property("uri", GLib.filename_to_uri(upcoming.path, None))
        # Keep the UI on the current track until the boundary actually arrives.
        ok, position = self._playbin.query_position(Gst.Format.TIME)
        remaining = 0.05
        if ok and self._duration > 0:
            remaining = max(0.05, self._duration - position / Gst.SECOND)
        self._gapless_source = GLib.timeout_add(
            int(remaining * 1000), self._on_gapless_started, index
        )

    def _on_gapless_started(self, index: int) -> bool:
        self._gapless_source = 0
        if not self._gapless_pending:
            return False
        self._gapless_pending = False
        if index != self._pos and 0 <= index < len(self._queue):
            self._history.append(self._pos)
            self._pos = index
        if 0 <= index < len(self._queue):
            track = self._queue[index]
            self._duration = float(track.duration or 0.0)
            self.emit("track-changed")
            self.emit("position-changed", 0.0, self._duration)
        return False

    def _on_bus_message(self, _bus, message: Gst.Message) -> None:
        if message.type == Gst.MessageType.EOS:
            # Never change pipeline state from inside a bus callback: the
            # streaming thread can be waiting on the same main context.
            GLib.idle_add(self._handle_eos)
        elif message.type == Gst.MessageType.ERROR:
            error, _debug = message.parse_error()
            GLib.idle_add(self._handle_error, error.message)
        elif message.type == Gst.MessageType.DURATION_CHANGED:
            ok, duration = self._playbin.query_duration(Gst.Format.TIME)
            if ok and duration > 0:
                self._duration = duration / Gst.SECOND
        elif message.type == Gst.MessageType.STATE_CHANGED:
            if message.src == self._playbin:
                _old, new, _pending = message.parse_state_changed()
                self._set_playing(new == Gst.State.PLAYING)
        elif message.type == Gst.MessageType.ELEMENT:
            structure = message.get_structure()
            if structure is not None and structure.get_name() == "spectrum":
                ok, values = structure.get_list("magnitude")
                if ok:
                    try:
                        levels = [float(values.get_nth(i)) for i in range(values.n_values)]
                    except (TypeError, ValueError):
                        return
                    self.emit("spectrum", levels)

    def _handle_eos(self) -> bool:
        # A gapless switch already moved the pipeline to the next file; the
        # previous stream's EOS arrives just afterwards and must not skip it.
        if time.monotonic() - self._gapless_switch_at < 2.0:
            self._gapless_switch_at = 0.0
            return False
        self.next(user=False)
        return False

    def _handle_error(self, message: str) -> bool:
        if self._stream_pending:
            # Tearing down the previous source while the next stream downloads
            # can surface a stale "data stream error"; ignore it.
            return False
        self.emit("error", message)
        self._fail_and_advance()
        return False

    def shutdown(self) -> None:
        self._cancel_gapless()
        if self._tick_source:
            GLib.source_remove(self._tick_source)
            self._tick_source = 0
        self._playbin.set_state(Gst.State.NULL)
