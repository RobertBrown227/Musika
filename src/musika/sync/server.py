"""Local HTTP server for ``musika-sync/1`` (Musika 1.6).

The desktop hosts this on the LAN while the app is open. It speaks the wire
protocol in ``docs/sync-protocol.md``: a one-time QR pair code, HMAC-signed
requests, a JSON manifest, ranged file/art downloads and curation reports.

Everything here runs on ``ThreadingHTTPServer`` worker threads, never on the
GTK main loop. The server is only started from the Devices UI or Preferences
and is stopped when the app quits.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import mimetypes
import os
import re
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from typing import Any, Mapping, Optional
from urllib.parse import parse_qs, urlsplit

from .pairing import (
    PairingError,
    default_server_name,
    redeem_pair_code,
)

try:  # T1.2 owns manifest.py; keep this module importable while that lands.
    from .manifest import build_manifest
except Exception:  # pragma: no cover - exercised only before T1.2 exists
    build_manifest = None  # type: ignore[assignment]

SCHEMA = "musika-sync/1"
PROTOCOL = "musika-sync/1"
VERSION = "1.6"

HEADER_DEVICE = "X-Musika-Device"
HEADER_TIMESTAMP = "X-Musika-Timestamp"
HEADER_NONCE = "X-Musika-Nonce"
HEADER_SIGNATURE = "X-Musika-Signature"

MAX_CLOCK_SKEW = 300  # seconds, ±5 minutes
NONCE_WINDOW = 600.0  # seconds a nonce is remembered
MAX_JSON_BODY = 4 * 1024 * 1024
MAX_PAIR_BODY = 1024
MAX_REPORT_ENTRIES = 5000
MAX_STATE_ENTRIES = 20000
STREAM_CHUNK = 64 * 1024

PAIR_ATTEMPTS_PER_MINUTE = 5

FILE_ROUTE = re.compile(r"^/v1/file/([0-9a-f]{64})$")
ART_ROUTE = re.compile(r"^/v1/art/([0-9a-f]{64})$")

CONTENT_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".m4b": "audio/mp4",
    ".mp4": "audio/mp4",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
    ".aiff": "audio/aiff",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

log = logging.getLogger("musika.sync.server")


class SyncHTTPError(Exception):
    """An error that becomes a JSON protocol response."""

    def __init__(self, status: int, code: str, message: str) -> None:
        self.status = int(status)
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")

    def as_json(self) -> dict[str, str]:
        return {"error": self.code, "message": self.message}


def _bad_request(message: str) -> SyncHTTPError:
    return SyncHTTPError(400, "bad_request", message)


def _not_found(message: str = "No such object") -> SyncHTTPError:
    return SyncHTTPError(404, "not_found", message)


def _forbidden(message: str = "Device may not perform this action") -> SyncHTTPError:
    return SyncHTTPError(403, "forbidden", message)


def _content_type(path: str) -> str:
    suffix = os.path.splitext(path)[1].lower()
    if suffix in CONTENT_TYPES:
        return CONTENT_TYPES[suffix]
    guessed, _encoding = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


def sha256_file(path: str, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file in chunks; used for the album-art index only."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def parse_range(value: str, size: int) -> tuple[int, int]:
    """Parse a single ``bytes=`` range into inclusive offsets."""
    raw = str(value).strip()
    if not raw.lower().startswith("bytes="):
        raise SyncHTTPError(416, "range_not_satisfiable", "only bytes ranges are supported")
    spec = raw[len("bytes="):].strip()
    if not spec or "," in spec:
        raise SyncHTTPError(
            416, "range_not_satisfiable", "only a single range is supported"
        )
    if size <= 0:
        raise SyncHTTPError(416, "range_not_satisfiable", "empty file has no range")
    try:
        start_text, _, end_text = spec.partition("-")
        if start_text == "":
            suffix = int(end_text)
            if suffix <= 0:
                raise ValueError
            start = max(0, size - suffix)
            end = size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else size - 1
    except ValueError as exc:
        raise SyncHTTPError(
            416, "range_not_satisfiable", "malformed Range header"
        ) from exc
    if start < 0 or start >= size or end < start:
        raise SyncHTTPError(
            416, "range_not_satisfiable", "range is outside the file"
        )
    return start, min(end, size - 1)


def etag_matches(header: str, etag: str) -> bool:
    for candidate in str(header or "").split(","):
        candidate = candidate.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate == etag or candidate == etag.strip('"'):
            return True
    return False


class _NonceCache:
    """Bounded replay guard keyed by ``(device_id, nonce)``."""

    def __init__(self, window: float = NONCE_WINDOW, max_entries: int = 8192) -> None:
        self.window = float(window)
        self.max_entries = int(max_entries)
        self._seen: OrderedDict[tuple[str, str], float] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._seen)

    def check_and_add(
        self, device_id: str, nonce: str, timestamp: float, *, now: float | None = None
    ) -> bool:
        """Return ``False`` for a replay; otherwise remember the nonce."""
        now = time.time() if now is None else float(now)
        key = (str(device_id), str(nonce))
        with self._lock:
            self._purge(now)
            if key in self._seen:
                return False
            # A client clock ahead of ours extends the window a little; the
            # ±5 minute timestamp check bounds how far that can go.
            expires = max(now, float(timestamp)) + self.window
            self._seen[key] = expires
            while len(self._seen) > self.max_entries:
                self._seen.popitem(last=False)
            return True

    def _purge(self, now: float) -> None:
        while self._seen:
            _key, expires = next(iter(self._seen.items()))
            if expires > now:
                break
            self._seen.popitem(last=False)


class _Handler(BaseHTTPRequestHandler):
    server_version = f"Musika/{VERSION}"
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # Injected by the server instance.
    sync: "SyncServer"

    # ------------------------------------------------------------------ utils

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        # Never let BaseHTTPRequestHandler write request lines (and therefore
        # paths) to stderr; the access log below is deliberately terse.
        log.debug("%s - %s", self.address_string(), fmt % args)

    def _access(self, status: int, size: int = 0) -> None:
        log.debug(
            "%s %s %s %s bytes=%s",
            self.command,
            urlsplit(self.path).path,
            status,
            self.client_address[0] if self.client_address else "-",
            int(size),
        )

    def _read_body(self, limit: int) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise _bad_request("invalid Content-Length")
        if length < 0:
            raise _bad_request("invalid Content-Length")
        if length > limit:
            self.close_connection = True
            raise SyncHTTPError(413, "payload_too_large", "Request body is too large")
        if length == 0:
            return b""
        data = self.rfile.read(length)
        if len(data) != length:
            raise _bad_request("truncated request body")
        return data

    def _read_json(self, limit: int = MAX_JSON_BODY) -> dict[str, Any]:
        body = self._read_body(limit)
        try:
            payload = json_loads(body)
        except ValueError:
            raise _bad_request("Malformed JSON body")
        if not isinstance(payload, dict):
            raise _bad_request("JSON body must be an object")
        return payload

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        *,
        content_type: str = "application/json; charset=utf-8",
        headers: Mapping[str, str] | None = None,
        head: bool = False,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if not head and body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True
        self._access(status, len(body))

    def _send_json(
        self,
        status: int,
        payload: Mapping[str, Any],
        *,
        headers: Mapping[str, str] | None = None,
        head: bool = False,
    ) -> None:
        body = json_dumps(payload)
        self._send_bytes(status, body, headers=headers, head=head)

    def _send_error(self, error: SyncHTTPError) -> None:
        self._send_json(error.status, error.as_json())

    # ------------------------------------------------------------- dispatch

    def do_GET(self) -> None:  # noqa: N802
        self._run("GET")

    def do_HEAD(self) -> None:  # noqa: N802
        self._run("HEAD")

    def do_POST(self) -> None:  # noqa: N802
        self._run("POST")

    def do_PUT(self) -> None:  # noqa: N802
        self._send_error(_not_found())

    def do_DELETE(self) -> None:  # noqa: N802
        self._send_error(_not_found())

    def _run(self, method: str) -> None:
        try:
            self._dispatch(method)
        except SyncHTTPError as error:
            self._send_error(error)
        except PairingError as error:
            status = 410 if error.code == "expired_pair_code" else 400
            self._send_error(SyncHTTPError(status, error.code, error.message))
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:
            log.exception("sync request failed: %s %s", method, urlsplit(self.path).path)
            try:
                self._send_error(
                    SyncHTTPError(500, "server_error", "Internal server error")
                )
            except Exception:
                self.close_connection = True

    def _dispatch(self, method: str) -> None:
        path = urlsplit(self.path).path
        if method in ("GET", "HEAD"):
            if path == "/v1/ping":
                self._ping(method)
                return
            if path == "/v1/manifest" and method == "GET":
                self._manifest()
                return
            match = FILE_ROUTE.match(path)
            if match:
                self._file(match.group(1), method, art=False)
                return
            match = ART_ROUTE.match(path)
            if match:
                self._file(match.group(1), method, art=True)
                return
            raise _not_found("Unknown endpoint")
        if method == "POST":
            if path == "/v1/pair":
                self._pair()
                return
            if path == "/v1/report":
                self._report()
                return
            if path == "/v1/state":
                self._state()
                return
            raise _not_found("Unknown endpoint")
        raise _not_found("Unknown endpoint")

    # ----------------------------------------------------------------- auth

    def _authenticate(self, body: bytes) -> str:
        device_id = (self.headers.get(HEADER_DEVICE) or "").strip()
        if not device_id:
            raise SyncHTTPError(401, "unknown_device", "Device is not paired")
        # ``token_hash`` already holds the derived HMAC key (sha256 of the raw
        # pairing secret), so use it verbatim here and never derive again.
        key = self.sync.secret_for(device_id)
        if not key:
            raise SyncHTTPError(401, "unknown_device", "Device is not paired")

        timestamp_text = (self.headers.get(HEADER_TIMESTAMP) or "").strip()
        if not timestamp_text.isdigit():
            raise SyncHTTPError(
                401, "stale_timestamp", "Timestamp outside the allowed window"
            )
        timestamp = int(timestamp_text)
        now = time.time()
        if abs(now - timestamp) > MAX_CLOCK_SKEW:
            raise SyncHTTPError(
                401, "stale_timestamp", "Timestamp outside the allowed window"
            )

        nonce = (self.headers.get(HEADER_NONCE) or "").strip()
        if not nonce:
            raise _bad_request("missing X-Musika-Nonce")
        signature = (self.headers.get(HEADER_SIGNATURE) or "").strip().lower()
        if not signature:
            raise SyncHTTPError(401, "bad_signature", "Signature does not match")

        canonical = "\n".join(
            (
                self.command.upper(),
                self.path,
                hashlib.sha256(body).hexdigest(),
                timestamp_text,
                nonce,
            )
        )
        expected = hmac.new(
            key.encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise SyncHTTPError(401, "bad_signature", "Signature does not match")

        if not self.sync.nonces.check_and_add(device_id, nonce, timestamp, now=now):
            raise SyncHTTPError(401, "replayed_nonce", "Nonce has already been used")
        return device_id

    def _verify_owner(self, device_id: str, payload: Mapping[str, Any]) -> None:
        claimed = payload.get("device_id")
        if claimed is not None and str(claimed) != device_id:
            raise _forbidden("Device may not act for another device")

    # -------------------------------------------------------------- endpoints

    def _ping(self, method: str) -> None:
        devices = self.sync.db.sync_devices()
        self._send_json(
            200,
            {
                "schema": SCHEMA,
                "protocol": PROTOCOL,
                "name": self.sync.name,
                "version": VERSION,
                "pairing_required": not bool(devices),
                "paired_devices": len(devices),
            },
            head=method == "HEAD",
        )

    def _pair(self) -> None:
        source = self.client_address[0] if self.client_address else "-"
        if not self.sync.pairing_allowed(source):
            self.close_connection = True
            raise SyncHTTPError(
                429, "too_many_requests", "Too many failed pairing attempts"
            )
        payload = self._read_json(MAX_PAIR_BODY)
        code = payload.get("code")
        if not isinstance(code, str) or not code.strip():
            self.sync.note_pair_failure(source)
            raise _bad_request("pair code is required")
        device_info = payload.get("device")
        if not isinstance(device_info, Mapping):
            device_info = {}
        try:
            result = redeem_pair_code(self.sync.db, code, device_info)
        except PairingError:
            self.sync.note_pair_failure(source)
            raise
        self.sync.note_pair_success(source)
        self._send_json(
            200,
            {
                "schema": SCHEMA,
                "device_id": result["device_id"],
                "secret": result["secret"],
                "server": {
                    "name": self.sync.name,
                    "version": VERSION,
                    "protocol": PROTOCOL,
                },
            },
        )

    def _manifest(self) -> None:
        body = b""
        device_id = self._authenticate(body)
        query = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        raw = self.sync.selection_for(device_id)
        include_art = bool(raw.get("include_art", True))
        include_lyrics = bool(raw.get("include_lyrics", True))
        if query.get("art", [""])[0] == "0":
            include_art = False
        if query.get("lyrics", [""])[0] == "0":
            include_lyrics = False

        builder = self.sync.manifest_builder
        if builder is None:
            raise SyncHTTPError(500, "server_error", "Manifest builder is unavailable")
        try:
            manifest = builder(
                self.sync.db,
                device_id,
                self.sync.selection_object(raw),
                include_art=include_art,
                include_lyrics=include_lyrics,
                cancel=self.sync.cancel_event,
            )
        except Exception as exc:
            if self.sync.cancelled:
                raise SyncHTTPError(503, "cancelled", "Sync cancelled") from exc
            raise
        if not isinstance(manifest, dict):
            raise SyncHTTPError(500, "server_error", "Manifest builder returned no data")

        generated_at = str(manifest.get("generated_at") or "")
        since = (query.get("since") or [""])[0]
        if since and generated_at and generated_at <= since:
            self._send_bytes(
                304,
                b"",
                headers={"ETag": self.sync.manifest_etag(manifest)},
            )
            return

        data = json_dumps(manifest)
        etag = f'"{hashlib.sha256(data).hexdigest()}"'
        if etag_matches(self.headers.get("If-None-Match") or "", etag):
            self._send_bytes(304, b"", headers={"ETag": etag})
            return
        self._send_bytes(
            200,
            data,
            headers={
                "ETag": etag,
                "Cache-Control": "private, max-age=0, must-revalidate",
            },
        )

    def _file(self, digest: str, method: str, *, art: bool) -> None:
        device_id = self._authenticate(b"")
        del device_id  # authentication is the whole check; scope is the library
        path = self.sync.art_path(digest) if art else self.sync.file_path(digest)
        if not path:
            raise _not_found("No such object")
        try:
            size = os.path.getsize(path)
        except OSError:
            raise _not_found("No such object")

        etag = f'"{digest}"'
        base_headers = {
            "Accept-Ranges": "bytes",
            "ETag": etag,
            "Cache-Control": "private, max-age=0, must-revalidate",
        }
        if etag_matches(self.headers.get("If-None-Match") or "", etag):
            self._send_bytes(304, b"", headers=base_headers, head=True)
            return

        range_header = self.headers.get("Range")
        status = 200
        start, end = 0, size - 1
        if range_header:
            try:
                start, end = parse_range(range_header, size)
                status = 206
            except SyncHTTPError:
                self._send_bytes(
                    416,
                    b"",
                    headers={
                        "Content-Range": f"bytes */{size}",
                        "Accept-Ranges": "bytes",
                        "ETag": etag,
                    },
                )
                return

        self.send_response(status)
        self.send_header("Content-Type", _content_type(path))
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        for key, value in base_headers.items():
            self.send_header(key, value)
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()

        if method == "HEAD":
            self._access(status, 0)
            return
        sent = 0
        remaining = max(0, end - start + 1)
        try:
            with open(path, "rb") as handle:
                if start:
                    handle.seek(start)
                while remaining > 0:
                    chunk = handle.read(min(STREAM_CHUNK, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    sent += len(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        self._access(status, sent)

    def _report(self) -> None:
        body = self._read_body(MAX_JSON_BODY)
        device_id = self._authenticate(body)
        try:
            payload = json_loads(body)
        except ValueError:
            raise _bad_request("Malformed JSON body")
        if not isinstance(payload, dict):
            raise _bad_request("JSON body must be an object")
        self._verify_owner(device_id, payload)
        if payload.get("schema") not in (None, SCHEMA):
            raise _bad_request("unsupported report schema")
        reports = payload.get("reports")
        if not isinstance(reports, list):
            raise _bad_request("report.reports must be a list")
        if len(reports) > MAX_REPORT_ENTRIES:
            raise SyncHTTPError(413, "payload_too_large", "Too many report entries")

        mapping = self.sync.hash_to_track()
        rows: list[dict[str, Any]] = []
        unknown: list[str] = []
        for entry in reports:
            if not isinstance(entry, Mapping):
                raise _bad_request("report entries must be objects")
            digest = entry.get("sha256")
            if not isinstance(digest, str) or len(digest) != 64:
                raise _bad_request("report sha256 must be 64 hex characters")
            track_id = mapping.get(digest.lower())
            if track_id is None:
                unknown.append(digest.lower())
                continue
            try:
                play_count = max(0, int(entry.get("play_count") or 0))
                rating = int(entry.get("rating") or 0)
                updated_at = float(entry.get("updated_at") or time.time())
                last_played = entry.get("last_played")
                if last_played is not None:
                    last_played = float(last_played)
            except (TypeError, ValueError):
                raise _bad_request("report counters must be numbers")
            if not 0 <= rating <= 5:
                raise _bad_request("report rating must be 0..5")
            rows.append(
                {
                    "track_id": track_id,
                    "play_count": play_count,
                    "last_played": last_played,
                    "rating": rating,
                    "favorite": bool(entry.get("favorite")),
                    "updated_at": updated_at,
                }
            )
        applied = self.sync.db.save_sync_report(device_id, rows)
        self._send_json(
            200,
            {
                "schema": SCHEMA,
                "applied": int(applied),
                "ignored": 0,
                "conflicts": [],
                "unknown": unknown,
            },
        )

    def _state(self) -> None:
        body = self._read_body(MAX_JSON_BODY)
        device_id = self._authenticate(body)
        try:
            payload = json_loads(body)
        except ValueError:
            raise _bad_request("Malformed JSON body")
        if not isinstance(payload, dict):
            raise _bad_request("JSON body must be an object")
        self._verify_owner(device_id, payload)
        if payload.get("schema") not in (None, SCHEMA):
            raise _bad_request("unsupported state schema")

        installed = payload.get("installed")
        if not isinstance(installed, list):
            raise _bad_request("state.installed must be a list")
        if len(installed) > MAX_STATE_ENTRIES:
            raise SyncHTTPError(413, "payload_too_large", "Too many state entries")
        cleaned: list[dict[str, Any]] = []
        total = 0
        for entry in installed:
            if not isinstance(entry, Mapping):
                raise _bad_request("state entries must be objects")
            digest = entry.get("sha256")
            if not isinstance(digest, str) or len(digest) != 64:
                raise _bad_request("state sha256 must be 64 hex characters")
            try:
                size = max(0, int(entry.get("size") or 0))
                verified_at = float(entry.get("verified_at") or 0.0)
            except (TypeError, ValueError):
                raise _bad_request("state entry size/verified_at must be numbers")
            cleaned.append(
                {"sha256": digest.lower(), "size": size, "verified_at": verified_at}
            )
            total += size

        storage = payload.get("storage")
        if not isinstance(storage, Mapping):
            storage = {}
        previous = self.sync.device_state(device_id).get("installed") or []
        previous_hashes = {
            str(item.get("sha256"))
            for item in previous
            if isinstance(item, Mapping) and item.get("sha256")
        }
        current_hashes = {item["sha256"] for item in cleaned}
        removed = len(previous_hashes - current_hashes)

        state = {
            "installed": cleaned,
            "storage": dict(storage),
            "manifest_generated_at": payload.get("manifest_generated_at"),
            "updated_at": time.time(),
        }
        self.sync.save_device_state(device_id, state)
        self._send_json(
            200,
            {
                "schema": SCHEMA,
                "accepted": len(cleaned),
                "removed": removed,
                "bytes": total,
                "state": state,
            },
        )


class SyncServer:
    """A threaded local HTTP server for the Musika sync protocol."""

    def __init__(self, db: Any, config: Any = None) -> None:
        self.db = db
        self.config = config
        self.nonces = _NonceCache()
        self.cancel_event = threading.Event()
        self._lock = threading.RLock()
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._host = ""
        self._port = 0
        self._pair_attempts: dict[str, list[float]] = {}
        self._art_index: dict[str, str] = {}
        self._art_digests: dict[str, tuple[int, int, str]] = {}
        self._art_built = 0.0
        name = ""
        if config is not None:
            try:
                name = str(config.get("sync_server_name") or "")
            except Exception:
                name = ""
        self.name = name.strip()[:64] or default_server_name()

    # ------------------------------------------------------------- lifecycle

    @property
    def running(self) -> bool:
        httpd = self._httpd
        return httpd is not None and self._thread is not None and self._thread.is_alive()

    @property
    def address(self) -> tuple[str, int] | None:
        if not self.running:
            return None
        return (self._host, self._port)

    @property
    def port(self) -> int:
        return self._port

    def start(self, host: str = "0.0.0.0", port: int = 0) -> tuple[str, int]:
        """Bind and start serving; returns the requested host and actual port.

        Calling ``start`` while running returns the current address instead of
        creating a second socket.
        """
        with self._lock:
            if self.running:
                return (self._host, self._port)
            self.cancel_event.clear()
            try:
                self.db.close_stale_sync_runs()
            except Exception:
                pass
            handler = type("_BoundHandler", (_Handler,), {"sync": self})
            try:
                httpd = ThreadingHTTPServer((host, int(port)), handler)
            except OSError as exc:
                raise OSError(
                    f"could not start sync server on {host}:{port}: {exc}"
                ) from exc
            httpd.daemon_threads = True
            httpd.block_on_close = False
            thread = threading.Thread(
                target=httpd.serve_forever,
                kwargs={"poll_interval": 0.2},
                name="musika-sync-server",
                daemon=True,
            )
            thread.start()
            self._httpd = httpd
            self._thread = thread
            self._host = str(host)
            self._port = int(httpd.server_address[1])
            log.info("sync server listening on %s:%s", self._host, self._port)
            return (self._host, self._port)

    def stop(self) -> None:
        """Shut down the socket and join the worker; safe to call twice."""
        with self._lock:
            httpd = self._httpd
            thread = self._thread
            self._httpd = None
            self._thread = None
        self.cancel_event.set()
        if httpd is not None:
            try:
                httpd.shutdown()
            except Exception:
                pass
            try:
                httpd.server_close()
            except Exception:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        if httpd is not None:
            log.info("sync server stopped")

    def cancel(self) -> None:
        """Ask an in-flight manifest build to stop (the transfer is abandoned)."""
        self.cancel_event.set()

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def __enter__(self) -> "SyncServer":
        self.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.stop()

    # ---------------------------------------------------------------- helpers

    @property
    def manifest_builder(self):
        return build_manifest

    def secret_for(self, device_id: str) -> str:
        """The stored derived HMAC key for a device, or ``""`` if unknown."""
        try:
            device = self.db.sync_device(device_id)
        except Exception:
            device = None
        if not device:
            return ""
        return str(device.get("token_hash") or "")

    def selection_for(self, device_id: str) -> dict[str, Any]:
        try:
            selection = self.db.sync_selection(device_id)
        except Exception:
            selection = {}
        return selection if isinstance(selection, dict) else {}

    def selection_object(self, raw: Mapping[str, Any]):
        """Turn the stored selection JSON into T1.2's ``Selection`` if possible."""
        playlist_ids = _int_tuple(raw.get("playlist_ids"))
        album_ids = _int_tuple(raw.get("album_ids"))
        artist_ids = _int_tuple(raw.get("artist_ids"))
        explicit = any(
            key in raw for key in ("all_tracks", "playlist_ids", "album_ids", "artist_ids")
        )
        all_tracks = bool(
            raw.get("all_tracks", raw.get("entire_library", not explicit))
        ) if explicit else True
        fields = {
            "all_tracks": all_tracks,
            "playlist_ids": playlist_ids,
            "album_ids": album_ids,
            "artist_ids": artist_ids,
        }
        try:
            from .selection import Selection

            return Selection(**fields)
        except Exception:
            return SimpleNamespace(**fields)

    def manifest_etag(self, manifest: Mapping[str, Any]) -> str:
        return f'"{hashlib.sha256(json_dumps(dict(manifest))).hexdigest()}"'

    def file_path(self, digest: str) -> str | None:
        """Map a SHA-256 to a local audio file through the hash cache."""
        digest = digest.lower()
        try:
            hashes = self.db.sync_hashes()
        except Exception:
            return None
        for path, (_mtime, _size, sha) in hashes.items():
            if sha == digest and os.path.isfile(path):
                return path
        return None

    def art_path(self, digest: str) -> str | None:
        """Map a SHA-256 to an album-art file, cached for a few seconds."""
        digest = digest.lower()
        with self._lock:
            if time.monotonic() - self._art_built < 30.0:
                return self._art_index.get(digest)
        index = self._build_art_index()
        return index.get(digest)

    def refresh_art_index(self) -> None:
        with self._lock:
            self._art_index = {}
            self._art_built = 0.0

    def _build_art_index(self) -> dict[str, str]:
        """Map every served image digest (album art and artist portraits) to a file."""
        index: dict[str, str] = {}
        seen: set[str] = set()

        def add(path: Optional[str]) -> None:
            if not path or path in seen:
                return
            seen.add(path)
            try:
                stat = os.stat(path)
            except OSError:
                return
            key = (int(stat.st_mtime_ns), int(stat.st_size))
            cached = self._art_digests.get(path)
            if cached and cached[0] == key[0] and cached[1] == key[1]:
                digest = cached[2]
            else:
                try:
                    digest = sha256_file(path)
                except OSError:
                    return
                self._art_digests[path] = (key[0], key[1], digest)
            index.setdefault(digest, path)

        try:
            albums = self.db.albums()
        except Exception:
            albums = []
        for album in albums:
            add(getattr(album, "art_path", None))
        try:
            artists = self.db.artists()
        except Exception:
            artists = []
        for artist in artists:
            add(getattr(artist, "image_path", None))
        with self._lock:
            self._art_index = index
            self._art_built = time.monotonic()
        return index

    def hash_to_track(self) -> dict[str, int]:
        """Map file SHA-256 to desktop ``tracks.id`` for report ingestion."""
        try:
            tracks = self.db.tracks()
        except Exception:
            return {}
        by_path = {os.path.realpath(track.path): int(track.id) for track in tracks}
        mapping: dict[str, int] = {}
        try:
            hashes = self.db.sync_hashes()
        except Exception:
            return {}
        for path, (_mtime, _size, sha) in hashes.items():
            track_id = by_path.get(os.path.realpath(path))
            if track_id is not None:
                mapping[str(sha)] = track_id
        return mapping

    def device_state(self, device_id: str) -> dict[str, Any]:
        try:
            device = self.db.sync_device(device_id) or {}
        except Exception:
            device = {}
        settings = device.get("settings")
        return settings if isinstance(settings, dict) else {}

    def save_device_state(self, device_id: str, state: Mapping[str, Any]) -> None:
        settings = dict(self.device_state(device_id))
        settings.update(dict(state))
        self.db.update_sync_device(device_id, settings=settings, last_seen=time.time())

    # --------------------------------------------------------- pair limiting

    def pairing_allowed(self, source: str) -> bool:
        now = time.time()
        with self._lock:
            attempts = self._pair_attempts.get(source, [])
            attempts = [stamp for stamp in attempts if now - stamp < 60.0]
            self._pair_attempts[source] = attempts
            return len(attempts) < PAIR_ATTEMPTS_PER_MINUTE

    def note_pair_failure(self, source: str) -> None:
        now = time.time()
        with self._lock:
            attempts = [
                stamp
                for stamp in self._pair_attempts.get(source, [])
                if now - stamp < 60.0
            ]
            attempts.append(now)
            self._pair_attempts[source] = attempts

    def note_pair_success(self, source: str) -> None:
        with self._lock:
            self._pair_attempts.pop(source, None)


def _int_tuple(value: Any) -> tuple[int, ...]:
    if not isinstance(value, (list, tuple, set)):
        return ()
    result = []
    for item in value:
        try:
            result.append(int(item))
        except (TypeError, ValueError):
            continue
    return tuple(result)


def json_dumps(payload: Any) -> bytes:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def json_loads(data: bytes) -> Any:
    return json.loads(data.decode("utf-8"))
