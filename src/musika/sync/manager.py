"""Desktop sync manager: diff the manifest against the phone's last state.

``SyncManager.plan`` builds the same manifest the server would send, compares
its content hashes with the phone state persisted under the device's
``settings["state"]`` key, and returns add/remove/noop/conflict lists plus a
storage estimate. ``run`` wraps that in a ``sync_runs`` row, streams progress
through a plain callback and merges any pending curation reports.

The module has no GTK imports. It is safe to call from a worker thread:
database access uses the existing ``Database`` lock, progress is a callback,
cancellation is a ``threading.Event`` and there are no sleeps or polling loops.
The optional HTTP transport is imported lazily only when ``run`` needs it.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable, Iterable, Mapping, Optional

from . import SyncCancelled
from .manifest import build_manifest
from .merge import apply_report
from .selection import Selection

__all__ = ["SyncManager"]

Progress = Callable[[dict], None]


def _check_cancel(cancel: Optional[threading.Event]) -> None:
    if cancel is not None and cancel.is_set():
        raise SyncCancelled("sync cancelled")


def _flag(settings: Mapping[str, Any], key: str, default: bool = True) -> bool:
    if key not in settings:
        return default
    return bool(settings.get(key))


def _digest(value: Any) -> Optional[str]:
    if isinstance(value, str):
        value = value.strip().lower()
        if not value:
            return None
        return value
    if isinstance(value, Mapping):
        for key in ("sha256", "hash", "digest"):
            if key in value:
                return _digest(value.get(key))
    return None


def _size(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _phone_state(settings: Mapping[str, Any]) -> dict:
    """Normalise the state saved by the server (or an older report).

    The pinned shape is ``settings["state"] = {"hashes": [...], "bytes": N,
    "reported_at": ...}``. The server currently also writes the state's fields
    at the top level (``installed``/``storage``); both are accepted so a plan
    works during the T1.3 integration and after it settles.
    """
    raw = settings.get("state") if isinstance(settings, Mapping) else None
    hashes_raw: Any = None
    bytes_reported = 0
    reported_at = None

    if isinstance(raw, Mapping):
        hashes_raw = raw.get("hashes")
        if hashes_raw is None:
            hashes_raw = raw.get("installed")
        bytes_reported = _size(raw.get("bytes"))
        if not bytes_reported:
            storage = raw.get("storage")
            if isinstance(storage, Mapping):
                bytes_reported = _size(storage.get("bytes"))
        reported_at = raw.get("reported_at") or raw.get("updated_at")
    elif isinstance(raw, (list, tuple, set)):
        hashes_raw = raw

    if hashes_raw is None and isinstance(settings, Mapping):
        hashes_raw = settings.get("installed")
        storage = settings.get("storage")
        if isinstance(storage, Mapping):
            bytes_reported = _size(storage.get("bytes"))
        reported_at = settings.get("updated_at") or settings.get("reported_at")

    digests: set[str] = set()
    sizes: dict[str, int] = {}
    for entry in hashes_raw or ():
        digest = _digest(entry)
        if not digest:
            continue
        digests.add(digest)
        if isinstance(entry, Mapping) and entry.get("size") is not None:
            sizes[digest] = _size(entry.get("size"))

    if not bytes_reported and sizes:
        bytes_reported = sum(sizes.values())

    return {
        "hashes": digests,
        "sizes": sizes,
        "bytes": bytes_reported,
        "reported_at": reported_at,
    }


def _plan_from_manifest(device_id: str, manifest: dict, state: dict) -> dict:
    tracks = manifest.get("tracks") or []
    by_hash = {str(item.get("sha256")): item for item in tracks if item.get("sha256")}
    phone_hashes: set[str] = set(state.get("hashes") or ())
    phone_sizes: dict[str, int] = state.get("sizes") or {}

    desktop_hashes = set(by_hash)
    add_hashes = desktop_hashes - phone_hashes
    remove_hashes = phone_hashes - desktop_hashes
    shared = desktop_hashes & phone_hashes

    conflicts: list[dict] = []
    conflicted_hashes: set[str] = set()
    for digest in shared:
        reported = phone_sizes.get(digest)
        expected = int(by_hash[digest].get("size") or 0)
        if reported is not None and expected and reported != expected:
            conflicted_hashes.add(digest)
            conflicts.append(
                {
                    "sha256": digest,
                    "expected_size": expected,
                    "reported_size": reported,
                    "path": by_hash[digest].get("path"),
                }
            )

    noop_hashes = shared - conflicted_hashes

    def manifest_entries(hashes: Iterable[str]) -> list[dict]:
        return sorted(
            (by_hash[digest] for digest in hashes),
            key=lambda item: (str(item.get("path") or "").casefold(),
                              str(item.get("path") or ""),
                              int(item.get("id") or 0)),
        )

    add = manifest_entries(add_hashes)
    noop = manifest_entries(noop_hashes)
    remove = sorted(
        (
            {"sha256": digest, "size": int(phone_sizes.get(digest) or 0)}
            for digest in remove_hashes
        ),
        key=lambda item: item["sha256"],
    )
    conflicts.sort(key=lambda item: item["sha256"])

    add_bytes = sum(int(item.get("size") or 0) for item in add)
    remove_bytes = sum(int(item.get("size") or 0) for item in remove)
    net = add_bytes - remove_bytes
    phone_bytes = int(state.get("bytes") or 0)
    if not phone_bytes:
        phone_bytes = sum(int(phone_sizes.get(digest) or 0) for digest in phone_hashes)

    counts = {
        "add": len(add),
        "remove": len(remove),
        "noop": len(noop),
        "conflict": len(conflicts),
    }
    return {
        "device_id": device_id,
        "generated_at": manifest.get("generated_at"),
        "add": add,
        "remove": remove,
        "noop": noop,
        "conflict": conflicts,
        "counts": counts,
        "bytes": net,
        "storage": {
            "files": len(add),
            "remove_files": len(remove),
            "add_bytes": add_bytes,
            "remove_bytes": remove_bytes,
            "bytes": net,
            "phone_bytes": phone_bytes,
            "estimated_bytes": max(0, phone_bytes + net),
        },
    }


class SyncManager:
    """Plan and run device syncs against the local library.

    ``transport`` is an optional object (or callable) used by tests or a future
    HTTP client. It receives keyword arguments ``device_id``, ``manifest``,
    ``plan``, ``cancel`` and ``progress`` and may return
    ``{"bytes_sent": int, "files": int, "reports": [...]}``. When it is absent
    the manager performs a local dry transfer: it walks the add list, reports
    progress and counts bytes, so the core path never touches the network.
    """

    def __init__(self, db, config: Any = None, *, transport: Any = None) -> None:
        self.db = db
        self.config = config
        self._transport = transport

    # ------------------------------------------------------------- helpers

    def _settings(self, device_id: str) -> dict:
        try:
            device = self.db.sync_device(device_id)
        except Exception:
            device = None
        if not device:
            return {}
        settings = device.get("settings")
        return settings if isinstance(settings, dict) else {}

    def _selection(self, device_id: str) -> Selection:
        try:
            return Selection.from_mapping(self.db.sync_selection(device_id))
        except Exception:
            return Selection()

    def _build(self, device_id: str, settings: Mapping[str, Any],
               cancel: Optional[threading.Event]) -> dict:
        return build_manifest(
            self.db,
            device_id,
            self._selection(device_id),
            include_art=_flag(settings, "include_art", True),
            include_lyrics=_flag(settings, "include_lyrics", True),
            cancel=cancel,
        )

    @staticmethod
    def _emit(progress: Optional[Progress], stage: str, *, files_done: int,
              files_total: int, bytes_sent: int, current: str = "") -> None:
        if progress is None:
            return
        progress(
            {
                "stage": stage,
                "files_done": max(0, int(files_done)),
                "files_total": max(0, int(files_total)),
                "bytes_sent": max(0, int(bytes_sent)),
                "current": current or "",
            }
        )

    def _finish_run(self, run_id: int, status: str, *, bytes_sent: int = 0,
                    tracks: int = 0, error: str = "") -> None:
        with self.db._lock:  # noqa: SLF001 - the run row lives in sync_runs
            self.db._conn.execute(  # noqa: SLF001
                "UPDATE sync_runs SET finished_at = ?, status = ?, bytes = ?,"
                " tracks = ?, error = ? WHERE id = ?",
                (
                    time.time(),
                    status,
                    max(0, int(bytes_sent)),
                    max(0, int(tracks)),
                    (str(error) or None) if status != "ok" else None,
                    int(run_id),
                ),
            )
            self.db._conn.commit()  # noqa: SLF001

    def _transport_or_default(self):
        if self._transport is not None:
            return self._transport
        # Optional integration point. T1.3 owns server.py; if it grows a client
        # transport it is imported here only, never at module import time.
        try:
            from . import server  # noqa: F401
        except Exception:
            return None
        factory = getattr(server, "sync_transport", None)
        if callable(factory):
            try:
                return factory(self.db, self.config)
            except Exception:
                return None
        return None

    @staticmethod
    def _call_transport(transport, *, device_id: str, manifest: dict, plan: dict,
                        cancel: Optional[threading.Event],
                        progress: Optional[Progress]) -> dict:
        kwargs = {
            "device_id": device_id,
            "manifest": manifest,
            "plan": plan,
            "cancel": cancel,
            "progress": progress,
        }
        if callable(transport):
            result = transport(**kwargs)
        else:
            method = None
            for name in ("transfer", "sync"):
                method = getattr(transport, name, None)
                if callable(method):
                    break
            if method is None:
                raise TypeError("transport must be callable or have transfer()")
            result = method(**kwargs)
        return result if isinstance(result, dict) else {}

    # --------------------------------------------------------------- public

    def plan(self, device_id: str) -> dict:
        """Return add/remove/noop/conflict lists, counts and storage estimate."""
        settings = self._settings(device_id)
        manifest = self._build(device_id, settings, None)
        state = _phone_state(settings)
        return _plan_from_manifest(device_id, manifest, state)

    def run(self, device_id: str, *, cancel: Optional[threading.Event] = None,
            progress: Optional[Progress] = None) -> dict:
        """Build, transfer and merge a sync, recording a ``sync_runs`` row.

        Cancellation raises :class:`SyncCancelled` after marking the run
        cancelled. Other failures are returned as ``{"status": "failed"}`` with
        the run row already marked failed.
        """
        if self.db.sync_device(device_id) is None:
            raise ValueError(f"Unknown sync device: {device_id}")

        settings = self._settings(device_id)
        run_id = self.db.record_sync_run(device_id, "running")
        bytes_sent = 0
        transferred = 0

        try:
            _check_cancel(cancel)
            self._emit(progress, "manifest", files_done=0, files_total=0,
                       bytes_sent=0)
            manifest = self._build(device_id, settings, cancel)
            state = _phone_state(settings)
            plan = _plan_from_manifest(device_id, manifest, state)

            tracks = manifest.get("tracks") or []
            add = plan.get("add") or []
            total_units = len(tracks) + len(add)

            self._emit(progress, "hashing", files_done=0,
                       files_total=total_units, bytes_sent=0)
            for index, track in enumerate(tracks, start=1):
                _check_cancel(cancel)
                self._emit(
                    progress,
                    "hashing",
                    files_done=index,
                    files_total=total_units,
                    bytes_sent=0,
                    current=str(track.get("path") or ""),
                )

            transport = self._transport_or_default()
            transport_result: dict = {}
            if transport is not None:
                transport_result = self._call_transport(
                    transport,
                    device_id=device_id,
                    manifest=manifest,
                    plan=plan,
                    cancel=cancel,
                    progress=progress,
                )
                _check_cancel(cancel)
                bytes_sent = max(0, int(transport_result.get("bytes_sent") or 0))
                transferred = max(0, int(
                    transport_result.get("files")
                    if transport_result.get("files") is not None
                    else len(add)
                ))
                self._emit(
                    progress,
                    "transfer",
                    files_done=min(total_units, len(tracks) + transferred),
                    files_total=total_units,
                    bytes_sent=bytes_sent,
                )
            else:
                self._emit(progress, "transfer", files_done=len(tracks),
                           files_total=total_units, bytes_sent=0)
                for index, entry in enumerate(add, start=1):
                    _check_cancel(cancel)
                    size = max(0, int(entry.get("size") or 0))
                    bytes_sent += size
                    transferred += 1
                    self._emit(
                        progress,
                        "transfer",
                        files_done=len(tracks) + index,
                        files_total=total_units,
                        bytes_sent=bytes_sent,
                        current=str(entry.get("path") or ""),
                    )

            _check_cancel(cancel)
            self._emit(progress, "merge", files_done=total_units,
                       files_total=total_units, bytes_sent=bytes_sent)

            reports: list[dict] = []
            if isinstance(transport_result.get("reports"), list):
                reports.extend(transport_result["reports"])
            pending = self.db.sync_report(device_id)
            reports.extend(pending)
            merge_result = apply_report(self.db, device_id, reports)

            self._finish_run(
                run_id, "ok", bytes_sent=bytes_sent, tracks=transferred
            )
            try:
                self.db.update_sync_device(device_id, last_sync=time.time())
            except Exception:
                pass

            self._emit(progress, "done", files_done=total_units,
                       files_total=total_units, bytes_sent=bytes_sent)
            return {
                "device_id": device_id,
                "run_id": run_id,
                "status": "ok",
                "bytes_sent": bytes_sent,
                "tracks": transferred,
                "counts": dict(plan.get("counts") or {}),
                "merge": merge_result,
            }

        except SyncCancelled:
            self._finish_run(run_id, "cancelled", bytes_sent=bytes_sent,
                             tracks=transferred, error="sync cancelled")
            raise
        except Exception as exc:  # noqa: BLE001 - recorded, then reported
            self._finish_run(run_id, "failed", bytes_sent=bytes_sent,
                             tracks=transferred, error=str(exc))
            return {
                "device_id": device_id,
                "run_id": run_id,
                "status": "failed",
                "error": str(exc),
                "bytes_sent": bytes_sent,
                "tracks": transferred,
            }

    def last_run(self, device_id: str) -> Optional[dict]:
        """Return the most recent ``sync_runs`` row for *device_id*, or None."""
        with self.db._lock:  # noqa: SLF001 - read-only run query
            row = self.db._conn.execute(  # noqa: SLF001
                "SELECT id, device_id, started_at, finished_at, status, bytes,"
                " tracks, error FROM sync_runs WHERE device_id = ?"
                " ORDER BY started_at DESC, id DESC LIMIT 1",
                (device_id,),
            ).fetchone()
        return dict(row) if row is not None else None
