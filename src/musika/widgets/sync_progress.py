"""Determinate progress and result reporting for a device sync.

The widget is deliberately dumb: it owns no threads, no database and no
network. ``SyncManager.run`` emits progress from a worker thread, so the caller
must marshal each dict with ``GLib.idle_add`` and call
:meth:`SyncProgressView.update_from_main` on the GTK main loop. The view never
touches the ``progress`` callback itself.

``ProgressCoalescer`` is the small helper the Devices page uses to keep those
idle callbacks down to roughly ten per second: many worker updates collapse to
the newest dict, and the final dict is always drained before the result lands.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Callable, Mapping, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango

__all__ = [
    "ProgressCoalescer",
    "SyncProgressView",
    "format_bytes",
    "format_duration",
    "progress_fraction",
    "relative_file",
    "stage_title",
    "summary_text",
]

STAGE_TITLES = {
    "manifest": "Preparing manifest",
    "hashing": "Checking files",
    "transfer": "Transferring",
    "merge": "Merging curation",
    "done": "Sync complete",
}
STATUS_TITLES = {
    "ok": "Sync complete",
    "failed": "Sync failed",
    "cancelled": "Sync cancelled",
}


def format_bytes(value: object) -> str:
    """Human size using the same decimal units as the Devices card."""
    try:
        number = max(0, int(value or 0))
    except (TypeError, ValueError):
        number = 0
    if number < 1000:
        return f"{number} B"
    size = float(number)
    for unit in ("KB", "MB", "GB", "TB"):
        size /= 1000.0
        if size < 1000.0 or unit == "TB":
            if size >= 100:
                return f"{size:.0f} {unit}"
            return f"{size:.1f} {unit}"
    return f"{number} B"


def format_duration(seconds: object) -> str:
    """``m:ss`` under an hour, ``h:mm:ss`` above it."""
    try:
        total = max(0, int(float(seconds or 0)))
    except (TypeError, ValueError):
        total = 0
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def relative_file(path: object, root: object = None) -> str:
    """Display a transfer path relative to the music folder.

    The manifest's ``current`` path is absolute. With a library root the result
    is ``Artist/Album/File``; without one, or when the file lives elsewhere,
    only the basename is shown so the label stays short.
    """
    text = str(path or "").strip()
    if not text:
        return ""
    if root:
        try:
            base = os.path.realpath(str(root))
            target = os.path.realpath(text)
            relative = os.path.relpath(target, base)
            if relative and not relative.startswith(".."):
                return relative.replace(os.sep, "/")
        except (OSError, ValueError):
            pass
    return os.path.basename(text)


def progress_fraction(progress: Mapping) -> float:
    """Files completed over files total, clamped to ``0.0..1.0``."""
    try:
        done = int(progress.get("files_done") or 0)
        total = int(progress.get("files_total") or 0)
    except (AttributeError, TypeError, ValueError):
        return 0.0
    if total <= 0:
        return 0.0
    return min(1.0, max(0.0, done / float(total)))


def stage_title(stage: object) -> str:
    key = str(stage or "").strip().lower()
    if key in STAGE_TITLES:
        return STAGE_TITLES[key]
    if not key:
        return "Working…"
    return key[:1].upper() + key[1:]


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def summary_text(report: Optional[Mapping]) -> str:
    """One compact line of counts and bytes for a run result or run row."""
    report = report if isinstance(report, Mapping) else {}
    counts = report.get("counts") if isinstance(report.get("counts"), Mapping) else {}
    parts: list[str] = []
    if counts:
        parts.append(f"{int(counts.get('add') or 0)} added")
        parts.append(f"{int(counts.get('remove') or 0)} removed")
        parts.append(f"{int(counts.get('noop') or 0)} unchanged")
        conflicts = int(counts.get("conflict") or 0)
        if conflicts:
            parts.append(_plural(conflicts, "conflict"))
    elif report.get("tracks") is not None:
        parts.append(_plural(max(0, int(report.get("tracks") or 0)), "file"))
    transferred = report.get("bytes_sent", report.get("bytes"))
    if transferred:
        parts.append(format_bytes(transferred))
    return " • ".join(parts)


class ProgressCoalescer:
    """Collapse worker progress dicts to at most one drain per *interval*.

    ``offer`` is safe to call from a worker thread. It returns ``True`` when the
    caller should schedule a main-loop drain; otherwise the newest dict is kept
    for the next eligible offer or for :meth:`take` when the run finishes.
    """

    def __init__(self, interval: float = 0.1,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.interval = max(0.0, float(interval))
        self._clock = clock
        self._lock = threading.Lock()
        self._latest: Optional[dict] = None
        self._last = float("-inf")

    def offer(self, progress: Mapping) -> bool:
        with self._lock:
            self._latest = dict(progress or {})
            now = self._clock()
            if now - self._last < self.interval:
                return False
            self._last = now
            return True

    def take(self) -> Optional[dict]:
        with self._lock:
            progress, self._latest = self._latest, None
            return progress

    def clear(self) -> None:
        with self._lock:
            self._latest = None
            self._last = float("-inf")


class SyncProgressView(Gtk.Box):
    """Progress bar, file/byte counters, current file, cancel and result.

    Update it only from the main loop::

        def on_progress(progress):          # worker thread
            GLib.idle_add(view.update_from_main, progress)

    ``reset()`` starts a new run, ``set_result(report)`` finishes it. A report
    may be the dict returned by ``SyncManager.run`` or a ``sync_runs`` row from
    ``SyncManager.last_run``.
    """

    __gtype_name__ = "MusikaSyncProgressView"

    def __init__(self, on_cancel: Optional[Callable[[], None]] = None, *,
                 clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self._on_cancel = on_cancel
        self._clock = clock
        self._root: Optional[str] = None
        self._started_at: Optional[float] = None
        self._finished_at: Optional[float] = None
        self._elapsed_source = 0
        self._files_total = 0
        self._bytes_total = 0
        self._last_progress: dict = {}
        self._running = False

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.stage_label = Gtk.Label(label="Preparing…")
        self.stage_label.add_css_class("heading")
        self.stage_label.set_xalign(0.0)
        self.stage_label.set_hexpand(True)
        self.stage_label.set_ellipsize(Pango.EllipsizeMode.END)
        header.append(self.stage_label)
        self.elapsed_label = Gtk.Label(label="0:00")
        self.elapsed_label.add_css_class("caption")
        self.elapsed_label.add_css_class("dim-label")
        self.elapsed_label.set_xalign(1.0)
        header.append(self.elapsed_label)
        self.append(header)

        self.bar = Gtk.ProgressBar()
        self.bar.set_show_text(False)
        self.bar.set_hexpand(True)
        self.append(self.bar)

        counters = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.files_label = self._dim("0 of 0 files")
        self.files_label.set_hexpand(True)
        counters.append(self.files_label)
        self.bytes_label = self._dim("0 B transferred")
        self.bytes_label.set_xalign(1.0)
        counters.append(self.bytes_label)
        self.append(counters)

        self.current_label = self._dim("")
        self.current_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        self.current_label.set_visible(False)
        self.append(self.current_label)

        self.result_label = self._dim("")
        self.result_label.set_wrap(True)
        self.result_label.set_visible(False)
        self.append(self.result_label)

        self.error_label = Gtk.Label(label="")
        self.error_label.add_css_class("caption")
        self.error_label.add_css_class("error")
        self.error_label.set_xalign(0.0)
        self.error_label.set_wrap(True)
        self.error_label.set_visible(False)
        self.append(self.error_label)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.set_halign(Gtk.Align.START)
        self.cancel_button = Gtk.Button(label="Cancel")
        self.cancel_button.add_css_class("pill")
        self.cancel_button.connect("clicked", self._cancel_clicked)
        actions.append(self.cancel_button)
        self.append(actions)

        self.set_visible(False)

    # ------------------------------------------------------------- building

    @staticmethod
    def _dim(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text)
        label.add_css_class("caption")
        label.add_css_class("dim-label")
        label.set_xalign(0.0)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        return label

    # ---------------------------------------------------------------- public

    def set_cancel_callback(self, callback: Optional[Callable[[], None]]) -> None:
        self._on_cancel = callback

    def set_root(self, root: Optional[str]) -> None:
        """Set the music folder used to shorten ``current`` paths."""
        self._root = str(root) if root else None
        current = self._last_progress.get("current")
        if current:
            self.current_label.set_text(relative_file(current, self._root))

    def set_totals(self, *, files_total: Optional[int] = None,
                   bytes_total: Optional[int] = None) -> None:
        """Seed totals before the first progress dict arrives."""
        if files_total is not None:
            self._files_total = max(0, int(files_total))
            self.files_label.set_text(
                f"{int(self._last_progress.get('files_done') or 0)} of "
                f"{self._files_total} files"
            )
        if bytes_total is not None:
            self._bytes_total = max(0, int(bytes_total))
            sent = int(self._last_progress.get("bytes_sent") or 0)
            self.bytes_label.set_text(self._bytes_text(sent, self._bytes_total))

    def reset(self) -> None:
        """Start a fresh run and show the widget."""
        self._stop_ticker()
        self._started_at = self._clock()
        self._finished_at = None
        self._files_total = 0
        self._bytes_total = 0
        self._last_progress = {}
        self._running = True
        self.stage_label.set_text("Preparing…")
        self.bar.set_fraction(0.0)
        self.files_label.set_text("0 of 0 files")
        self.bytes_label.set_text("0 B transferred")
        self.current_label.set_text("")
        self.current_label.set_visible(False)
        self.result_label.set_text("")
        self.result_label.set_visible(False)
        self.error_label.set_text("")
        self.error_label.set_visible(False)
        self.cancel_button.set_sensitive(True)
        self.cancel_button.set_visible(True)
        self.elapsed_label.set_text("0:00")
        self.set_visible(True)
        self._start_ticker()

    def mark_cancelling(self) -> None:
        self.cancel_button.set_sensitive(False)
        self.stage_label.set_text("Cancelling…")

    def update_from_main(self, progress: Mapping) -> None:
        """Render one progress dict; call only from the GTK main loop."""
        if not self._running or not isinstance(progress, Mapping):
            return
        data = dict(progress)
        self._last_progress = data
        stage = str(data.get("stage") or "")
        self.stage_label.set_text(stage_title(stage))

        try:
            done = max(0, int(data.get("files_done") or 0))
            total = max(0, int(data.get("files_total") or 0))
        except (TypeError, ValueError):
            done, total = 0, 0
        if total:
            self._files_total = total
        total = self._files_total or total
        self.files_label.set_text(f"{done} of {total} files")

        try:
            sent = max(0, int(data.get("bytes_sent") or 0))
        except (TypeError, ValueError):
            sent = 0
        if data.get("bytes_total") is not None:
            try:
                self._bytes_total = max(0, int(data.get("bytes_total") or 0))
            except (TypeError, ValueError):
                pass
        self.bytes_label.set_text(self._bytes_text(sent, self._bytes_total))

        current = str(data.get("current") or "")
        self.current_label.set_text(relative_file(current, self._root) if current else "")
        self.current_label.set_visible(bool(current))
        self.bar.set_fraction(progress_fraction({"files_done": done,
                                                 "files_total": total}))
        self._update_elapsed()

    def set_result(self, report: Optional[Mapping]) -> None:
        """Finish the run and render success, failure or cancellation."""
        self._running = False
        self._finished_at = self._clock()
        self._stop_ticker()
        report = report if isinstance(report, Mapping) else {}
        status = str(report.get("status") or "ok").lower()
        self.cancel_button.set_sensitive(False)
        self.cancel_button.set_visible(False)

        if status in ("ok", "success", "done"):
            self.stage_label.set_text(STATUS_TITLES["ok"])
            self.bar.set_fraction(1.0)
            summary = summary_text(report)
            self.result_label.set_text(summary or "Sync complete")
            self.result_label.set_visible(True)
            self.error_label.set_text("")
            self.error_label.set_visible(False)
        else:
            cancelled = status == "cancelled"
            self.stage_label.set_text(
                STATUS_TITLES["cancelled" if cancelled else "failed"]
            )
            self.result_label.set_visible(False)
            error = str(report.get("error") or "").strip()
            if not error:
                error = (
                    "The sync was cancelled before it finished."
                    if cancelled
                    else "The sync did not finish."
                )
            self.error_label.set_text(error)
            self.error_label.set_visible(True)
            # Keep the bar where it stopped; a new run resets it.

        self.elapsed_label.set_text(format_duration(self._duration(report)))

    def stop_ticker(self) -> None:
        """Test/owner hook: stop the one-second elapsed-time ticker."""
        self._stop_ticker()

    # --------------------------------------------------------------- internals

    @staticmethod
    def _bytes_text(sent: int, total: int) -> str:
        if total > 0:
            return f"{format_bytes(sent)} of {format_bytes(total)}"
        return f"{format_bytes(sent)} transferred"

    def _duration(self, report: Mapping) -> float:
        started = report.get("started_at")
        finished = report.get("finished_at")
        try:
            if started is not None and finished is not None:
                return max(0.0, float(finished) - float(started))
        except (TypeError, ValueError):
            pass
        if self._started_at is None:
            return 0.0
        return max(0.0, (self._finished_at or self._clock()) - self._started_at)

    def _update_elapsed(self) -> None:
        if self._started_at is None:
            return
        self.elapsed_label.set_text(
            format_duration(self._clock() - self._started_at)
        )

    def _cancel_clicked(self, _button) -> None:
        self.mark_cancelling()
        if self._on_cancel is not None:
            self._on_cancel()

    def _start_ticker(self) -> None:
        self._stop_ticker()
        self._elapsed_source = GLib.timeout_add(1000, self._tick)

    def _stop_ticker(self) -> None:
        if self._elapsed_source:
            try:
                GLib.source_remove(self._elapsed_source)
            except Exception:
                pass
            self._elapsed_source = 0

    def _tick(self) -> bool:
        if not self._running:
            self._elapsed_source = 0
            return False
        self._update_elapsed()
        return True
