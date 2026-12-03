"""Wire-protocol harness for ``musika-sync/1``.

Pure Python, standard library only. No GTK, no SQLite, no HTTP server: this
module just describes the fixture library, canonicalises and signs requests,
checks checksums and models a ranged file response so later server and client
tests share one definition of the protocol.

See ``docs/sync-protocol.md`` for the prose specification.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Sequence
from urllib.parse import parse_qs, quote, urlsplit

SCHEMA = "musika-sync/1"
PROTOCOL_VERSION = 1

MAX_CLOCK_SKEW = 300  # seconds, ±5 minutes
PAIR_CODE_TTL = 120.0  # seconds
MAX_NONCE_LENGTH = 128
HASH_LENGTH = 64

AUTH_HEADERS = (
    "X-Musika-Device",
    "X-Musika-Timestamp",
    "X-Musika-Nonce",
    "X-Musika-Signature",
)

# Codes are read aloud, so the alphabet drops 0/O/1/I.
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAIR_CODE_LENGTH = 8

CONTENT_TYPES = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".m4b": "audio/mp4",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
    ".wav": "audio/wav",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
}

# code -> (HTTP status, default message)
ERROR_CODES: dict[str, tuple[int, str]] = {
    "bad_request": (400, "Malformed request or payload"),
    "unknown_device": (401, "Device is not paired"),
    "bad_signature": (401, "Signature does not match"),
    "stale_timestamp": (401, "Timestamp outside the allowed window"),
    "replayed_nonce": (401, "Nonce has already been used"),
    "forbidden": (403, "Device may not perform this action"),
    "not_found": (404, "No such object"),
    "conflict": (409, "Resource is already in use"),
    "expired_pair_code": (410, "Pair code has expired"),
    "payload_too_large": (413, "Request body is too large"),
    "unsupported_media_type": (415, "Unsupported content type"),
    "range_not_satisfiable": (416, "Requested range is not satisfiable"),
    "too_many_requests": (429, "Too many requests"),
    "server_error": (500, "Internal server error"),
    "cancelled": (503, "Sync cancelled"),
}


class SyncProtocolError(Exception):
    """A protocol violation with a stable error code and HTTP status."""

    def __init__(self, code: str, message: str | None = None, *, status: int | None = None):
        if code not in ERROR_CODES:
            raise ValueError(f"unknown sync error code: {code}")
        default_status, default_message = ERROR_CODES[code]
        self.code = code
        self.status = default_status if status is None else status
        self.message = default_message if message is None else message
        super().__init__(f"{code}: {self.message}")

    def as_json(self) -> dict[str, object]:
        return {"error": self.code, "message": self.message}


# --------------------------------------------------------------------------
# Digests and request signing
# --------------------------------------------------------------------------


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path, chunk_size: int = 1024 * 1024) -> str:
    """Hash a file in chunks; never loads the whole file into memory."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def body_digest(body: bytes | str | None) -> str:
    """SHA-256 of the exact bytes on the wire; absent body hashes as empty."""
    if body is None:
        data = b""
    elif isinstance(body, str):
        data = body.encode("utf-8")
    else:
        data = body
    return sha256_bytes(data)


def canonical_request(
    method: str,
    path: str,
    body: bytes | str | None,
    timestamp: int | str,
    nonce: str,
) -> str:
    """Return the exact string that is HMACed.

    ``method`` is upper-case, ``path`` is the request target as sent (path plus
    any query string, no scheme or host), and the body is hashed as raw bytes.
    """
    method = str(method).upper()
    if not path.startswith("/"):
        raise SyncProtocolError("bad_request", f"path must start with '/': {path!r}")
    if "\n" in path or "\r" in path:
        raise SyncProtocolError("bad_request", "path may not contain CR or LF")
    nonce = str(nonce)
    if not nonce:
        raise SyncProtocolError("bad_request", "nonce is required")
    return "\n".join(
        (method, path, body_digest(body), str(int(timestamp)), nonce)
    )


def derive_key(secret: str) -> str:
    """Derive the HMAC signing key from a pairing secret.

    Both ends use ``sha256(secret_utf8).hexdigest()`` (64 lowercase hex) as the
    UTF-8 HMAC key; the desktop stores only this derived key.
    """
    return sha256_bytes(str(secret).encode("utf-8"))


def sign_request(
    secret: str,
    method: str,
    path: str,
    body: bytes | str | None,
    timestamp: int | str,
    nonce: str,
) -> str:
    """Hex HMAC-SHA256 signature over :func:`canonical_request`.

    ``secret`` is the raw pairing secret; the key is derived from it with
    :func:`derive_key`.
    """
    canonical = canonical_request(method, path, body, timestamp, nonce)
    return hmac.new(
        derive_key(secret).encode("utf-8"), canonical.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def auth_headers(
    secret: str,
    device_id: str,
    method: str,
    path: str,
    body: bytes | str | None = b"",
    *,
    timestamp: int | float | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """Build the four authentication headers for a request."""
    if timestamp is None:
        timestamp = int(time.time())
    timestamp = int(timestamp)
    if nonce is None:
        nonce = new_nonce()
    signature = sign_request(secret, method, path, body, timestamp, nonce)
    return {
        "X-Musika-Device": device_id,
        "X-Musika-Timestamp": str(timestamp),
        "X-Musika-Nonce": nonce,
        "X-Musika-Signature": signature,
    }


@dataclass(frozen=True)
class AuthHeaders:
    device_id: str
    timestamp: str
    nonce: str
    signature: str


def auth_from_headers(headers: Mapping[str, str]) -> AuthHeaders:
    """Extract the auth headers case-insensitively; missing fields are empty."""
    lowered = {str(key).lower(): str(value) for key, value in headers.items()}
    values = {
        name: lowered.get(name.lower(), "")
        for name in AUTH_HEADERS
    }
    return AuthHeaders(
        device_id=values["X-Musika-Device"],
        timestamp=values["X-Musika-Timestamp"],
        nonce=values["X-Musika-Nonce"],
        signature=values["X-Musika-Signature"],
    )


class NonceCache:
    """Bounded replay guard: remembers nonces for a little over the skew window."""

    def __init__(self, window: float = MAX_CLOCK_SKEW * 2) -> None:
        self.window = float(window)
        self._seen: dict[str, float] = {}

    def __len__(self) -> int:
        return len(self._seen)

    def purge(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        for nonce, expires_at in list(self._seen.items()):
            if expires_at <= now:
                del self._seen[nonce]

    def check(
        self, nonce: str, timestamp: int | float | None = None, *, now: float | None = None
    ) -> None:
        now = time.time() if now is None else float(now)
        self.purge(now)
        if nonce in self._seen:
            raise SyncProtocolError("replayed_nonce")
        seen_at = now if timestamp is None else max(now, float(timestamp))
        self._seen[nonce] = seen_at + self.window


def verify_request(
    secret: str,
    method: str,
    path: str,
    body: bytes | str | None = b"",
    *,
    timestamp: int | str | None = None,
    nonce: str | None = None,
    signature: str | None = None,
    now: float | None = None,
    max_skew: float = MAX_CLOCK_SKEW,
    nonces: "NonceCache | set[str] | None" = None,
) -> None:
    """Raise :class:`SyncProtocolError` unless the request authenticates.

    Checks run in this order: required fields, timestamp window, signature,
    then nonce replay. That ordering means a forged request cannot burn a
    legitimate nonce.
    """
    if timestamp is None or str(timestamp) == "":
        raise SyncProtocolError("bad_request", "missing X-Musika-Timestamp")
    if nonce is None or str(nonce) == "":
        raise SyncProtocolError("bad_request", "missing X-Musika-Nonce")
    if signature is None or str(signature) == "":
        raise SyncProtocolError("bad_request", "missing X-Musika-Signature")

    timestamp_text = str(timestamp)
    if not timestamp_text.isdigit():
        raise SyncProtocolError("bad_request", "timestamp must be unix seconds")
    nonce = str(nonce)
    if len(nonce) > MAX_NONCE_LENGTH:
        raise SyncProtocolError("bad_request", "nonce is too long")

    now = time.time() if now is None else float(now)
    if abs(now - int(timestamp_text)) > max_skew:
        raise SyncProtocolError("stale_timestamp")

    expected = sign_request(secret, method, path, body, timestamp_text, nonce)
    provided = str(signature).strip().lower()
    if not hmac.compare_digest(expected, provided):
        raise SyncProtocolError("bad_signature")

    if nonces is not None:
        if isinstance(nonces, NonceCache):
            nonces.check(nonce, timestamp_text, now=now)
        else:
            if nonce in nonces:
                raise SyncProtocolError("replayed_nonce")
            nonces.add(nonce)


def authenticate_request(
    secret_for: Callable[[str], str | None],
    headers: Mapping[str, str],
    method: str,
    path: str,
    body: bytes | str | None = b"",
    *,
    now: float | None = None,
    max_skew: float = MAX_CLOCK_SKEW,
    nonces: "NonceCache | set[str] | None" = None,
) -> str:
    """Resolve a device from its headers, then verify the request.

    ``secret_for(device_id)`` returns the paired secret or ``None``.
    Returns the authenticated device id.
    """
    auth = auth_from_headers(headers)
    if not auth.device_id:
        raise SyncProtocolError("bad_request", "missing X-Musika-Device")
    secret = secret_for(auth.device_id)
    if not secret:
        raise SyncProtocolError("unknown_device")
    verify_request(
        secret,
        method,
        path,
        body,
        timestamp=auth.timestamp,
        nonce=auth.nonce,
        signature=auth.signature,
        now=now,
        max_skew=max_skew,
        nonces=nonces,
    )
    return auth.device_id


# --------------------------------------------------------------------------
# Pairing
# --------------------------------------------------------------------------


def new_pair_code(rng: Callable[[Sequence[str]], str] = secrets.choice) -> str:
    """Eight characters from the unambiguous alphabet, shown as ``ABCD-EFGH``."""
    raw = "".join(rng(PAIR_ALPHABET) for _ in range(PAIR_CODE_LENGTH))
    return f"{raw[:4]}-{raw[4:]}"


def normalise_pair_code(code: str) -> str:
    """Upper-case, strip separators and validate a user-typed code."""
    cleaned = "".join(ch for ch in str(code).upper() if ch not in "- _")
    if len(cleaned) != PAIR_CODE_LENGTH:
        raise SyncProtocolError("bad_request", "pair code must be 8 characters")
    if any(ch not in PAIR_ALPHABET for ch in cleaned):
        raise SyncProtocolError("bad_request", "pair code contains an invalid character")
    return f"{cleaned[:4]}-{cleaned[4:]}"


def new_device_id() -> str:
    return "dev_" + secrets.token_hex(8)


def new_device_secret() -> str:
    return secrets.token_hex(32)


def new_nonce() -> str:
    return secrets.token_hex(16)


def pair_uri(
    host: str,
    port: int,
    code: str,
    *,
    name: str = "Musika",
    scheme: str = "http",
) -> str:
    """Build the QR payload ``musika://pair?v=1&url=...&code=...&name=...``."""
    code = normalise_pair_code(code)
    base = f"{scheme}://{host}:{int(port)}"
    return (
        f"musika://pair?v={PROTOCOL_VERSION}"
        f"&url={quote(base, safe='')}"
        f"&code={quote(code, safe='')}"
        f"&name={quote(name, safe='')}"
    )


def parse_pair_uri(uri: str) -> dict[str, object]:
    """Parse and validate a pairing QR payload."""
    parts = urlsplit(str(uri))
    if parts.scheme != "musika" or parts.netloc != "pair":
        raise SyncProtocolError("bad_request", "not a musika://pair URI")
    query = parse_qs(parts.query, keep_blank_values=True)
    for key in ("v", "url", "code", "name"):
        if key not in query:
            raise SyncProtocolError("bad_request", f"pair payload is missing {key!r}")
    version = query["v"][0]
    if version != str(PROTOCOL_VERSION):
        raise SyncProtocolError("bad_request", f"unsupported pair version {version!r}")
    base = urlsplit(query["url"][0])
    if base.scheme not in ("http", "https") or not base.hostname:
        raise SyncProtocolError("bad_request", "pair URL is not an http(s) URL")
    try:
        port = base.port
    except ValueError as exc:
        raise SyncProtocolError("bad_request", "pair URL has an invalid port") from exc
    if port is None:
        raise SyncProtocolError("bad_request", "pair URL must include a port")
    return {
        "v": PROTOCOL_VERSION,
        "url": query["url"][0],
        "host": base.hostname,
        "port": port,
        "code": normalise_pair_code(query["code"][0]),
        "name": query["name"][0],
    }


# --------------------------------------------------------------------------
# Manifest fixture
# --------------------------------------------------------------------------

FIXTURE_DEVICE_ID = "dev_fixture0"
FIXTURE_GENERATED_AT = "2026-01-01T00:00:00Z"
FIXTURE_CURATION_BASE = 1_760_000_000.0

FIXTURE_INCLUDE = {"include_art": True, "include_lyrics": True}
FIXTURE_SETTINGS = {
    "include_lyrics": True,
    "include_art": True,
    "remove_missing": True,
}

# (artist, album_artist, album, year, genre, [titles])
FIXTURE_ALBUMS: tuple[tuple[str, str, str, int, str, tuple[str, ...]], ...] = (
    (
        "Aurora Fields",
        "Aurora Fields",
        "Low Tide",
        2020,
        "Indie Rock",
        ("Harbour Lights", "Salt", "Undertow", "Blue Hour"),
    ),
    (
        "The Cartographers",
        "The Cartographers",
        "Bricks & Mortar",
        2019,
        "Folk",
        ("Foundations", "Chalk Lines", "Crane Song"),
    ),
    (
        "Nadia Okonkwo",
        "Nadia Okonkwo",
        "Singles",
        2022,
        "Soul",
        ("Paper Boats", "Night Bus", "Small Hours"),
    ),
)

TRACK_FIELDS = (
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
)
TRACK_OPTIONAL_FIELDS = ("art_sha256", "lyrics")

MANIFEST_FIELDS = (
    "schema",
    "generated_at",
    "device_id",
    "library",
    "settings",
    "tracks",
    "playlists",
)


def fixture_track_sha(index: int) -> str:
    return hashlib.sha256(f"musika-fixture/track/{index}".encode()).hexdigest()


def fixture_art_sha(album: str) -> str:
    return hashlib.sha256(f"musika-fixture/art/{album}".encode()).hexdigest()


def _fixture_rows() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    index = 0
    for artist, album_artist, album, year, genre, titles in FIXTURE_ALBUMS:
        for track_no, title in enumerate(titles, start=1):
            index += 1
            path = f"{album_artist}/{year} - {album}/{track_no:02d} - {title}.mp3"
            row: dict[str, object] = {
                "id": 1000 + index,
                "sha256": fixture_track_sha(index),
                "size": 3_000_000 + index * 137_111,
                "path": path,
                "title": title,
                "artist": artist,
                "album": album,
                "album_artist": album_artist,
                "track_no": track_no,
                "disc_no": 1,
                "year": year,
                "genre": genre,
                "duration": round(150.0 + index * 7.25, 2),
                "rating": index % 6,
                "favorite": index in (2, 7),
                "curation_updated_at": FIXTURE_CURATION_BASE + index,
            }
            if FIXTURE_INCLUDE["include_art"]:
                row["art_sha256"] = fixture_art_sha(album)
            if FIXTURE_INCLUDE["include_lyrics"] and index % 2 == 0:
                row["lyrics"] = {
                    "synced": f"[00:01.00]{title}\n[00:04.50]fixture line {index}\n",
                    "source": "lrclib",
                }
            rows.append(row)
    return rows


def make_fixture_manifest(
    count: int = 10,
    *,
    device_id: str = FIXTURE_DEVICE_ID,
    generated_at: str = FIXTURE_GENERATED_AT,
) -> dict[str, object]:
    """Build the deterministic 10-file fixture manifest.

    The fixture spans three albums (4 + 3 + 3 tracks), so album art and
    disc/track numbering are exercised. ``count`` may be lower for focused
    tests; it may not exceed the available rows.
    """
    rows = _fixture_rows()
    if not 0 <= count <= len(rows):
        raise ValueError(f"count must be 0..{len(rows)}")
    tracks = [dict(row) for row in rows[:count]]
    hashes = [str(track["sha256"]) for track in tracks]
    playlists = [
        {
            "name": "All fixture",
            "smart": False,
            "hashes": list(hashes),
        },
        {
            "name": "Evening",
            "smart": False,
            "hashes": hashes[::2],
        },
    ]
    manifest: dict[str, object] = {
        "schema": SCHEMA,
        "generated_at": generated_at,
        "device_id": device_id,
        "library": {"name": "Musika", "version": "1.6"},
        "settings": dict(FIXTURE_SETTINGS),
        "tracks": tracks,
        "playlists": playlists,
        "excluded": [],
    }
    validate_manifest(manifest)
    return manifest


def manifest_digest(manifest: Mapping[str, object]) -> str:
    """Stable digest of a manifest, used by tests to prove determinism."""
    payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
    return sha256_bytes(payload.encode("utf-8"))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SyncProtocolError("bad_request", message)


def _is_hex_digest(value: object) -> bool:
    if not isinstance(value, str) or len(value) != HASH_LENGTH:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return value == value.lower()


def _is_safe_relative_path(value: object) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if value.startswith(("/", "\\")) or "\\" in value:
        return False
    if len(value) > 1 and value[1] == ":":
        return False
    parts = value.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def validate_track(track: Mapping[str, object]) -> None:
    for field in TRACK_FIELDS:
        _require(field in track, f"track is missing {field!r}")
    _require(isinstance(track["id"], int), "track id must be an integer")
    _require(_is_hex_digest(track["sha256"]), "track sha256 must be 64 lowercase hex")
    _require(isinstance(track["size"], int) and track["size"] >= 0, "track size must be >= 0")
    _require(_is_safe_relative_path(track["path"]), "track path must be a safe relative path")
    _require(isinstance(track["title"], str) and track["title"], "track title is required")
    _require(isinstance(track["artist"], str) and track["artist"], "track artist is required")
    _require(isinstance(track["album"], str) and track["album"], "track album is required")
    _require(
        isinstance(track["album_artist"], str) and track["album_artist"],
        "track album_artist is required",
    )
    for field in ("track_no", "disc_no"):
        value = track[field]
        _require(
            value is None or (isinstance(value, int) and value >= 0),
            f"track {field} must be an integer or null",
        )
    _require(
        track["year"] is None or isinstance(track["year"], int),
        "track year must be an integer or null",
    )
    _require(
        isinstance(track["duration"], (int, float)) and track["duration"] >= 0,
        "track duration must be >= 0",
    )
    _require(
        isinstance(track["rating"], int) and 0 <= track["rating"] <= 5,
        "track rating must be 0..5",
    )
    _require(isinstance(track["favorite"], bool), "track favorite must be a boolean")
    _require(
        isinstance(track["curation_updated_at"], (int, float))
        and track["curation_updated_at"] >= 0,
        "track curation_updated_at must be >= 0",
    )
    if track.get("art_sha256") is not None:
        _require(_is_hex_digest(track["art_sha256"]), "art_sha256 must be 64 lowercase hex")
    lyrics = track.get("lyrics")
    if lyrics is not None:
        _require(isinstance(lyrics, Mapping), "lyrics must be an object")
        _require(isinstance(lyrics.get("synced"), str), "lyrics.synced must be a string")
        _require(isinstance(lyrics.get("source"), str), "lyrics.source must be a string")


def validate_manifest(manifest: Mapping[str, object]) -> dict[str, int]:
    """Validate a manifest and return simple counts.

    Raises :class:`SyncProtocolError` with a human-readable message naming the
    first offending field.
    """
    _require(isinstance(manifest, Mapping), "manifest must be an object")
    for field in MANIFEST_FIELDS:
        _require(field in manifest, f"manifest is missing {field!r}")
    _require(manifest["schema"] == SCHEMA, f"schema must be {SCHEMA!r}")
    _require(isinstance(manifest["generated_at"], str), "generated_at must be a string")
    _require(bool(manifest["device_id"]), "device_id is required")

    library = manifest["library"]
    _require(isinstance(library, Mapping), "library must be an object")
    _require(isinstance(library.get("name"), str), "library.name is required")
    _require(isinstance(library.get("version"), str), "library.version is required")

    settings = manifest["settings"]
    _require(isinstance(settings, Mapping), "settings must be an object")
    for key in ("include_lyrics", "include_art", "remove_missing"):
        _require(isinstance(settings.get(key), bool), f"settings.{key} must be a boolean")

    tracks = manifest["tracks"]
    _require(isinstance(tracks, list), "tracks must be a list")
    seen_ids: set[int] = set()
    seen_hashes: set[str] = set()
    total_bytes = 0
    for track in tracks:
        validate_track(track)
        track_id = int(track["id"])
        digest = str(track["sha256"])
        _require(track_id not in seen_ids, f"duplicate track id {track_id}")
        _require(digest not in seen_hashes, f"duplicate track sha256 {digest}")
        seen_ids.add(track_id)
        seen_hashes.add(digest)
        total_bytes += int(track["size"])

    playlists = manifest["playlists"]
    _require(isinstance(playlists, list), "playlists must be a list")
    names: set[str] = set()
    for playlist in playlists:
        _require(isinstance(playlist, Mapping), "playlist must be an object")
        _require(isinstance(playlist.get("name"), str) and playlist["name"], "playlist.name is required")
        _require(isinstance(playlist.get("smart"), bool), "playlist.smart must be a boolean")
        hashes = playlist.get("hashes")
        _require(isinstance(hashes, list), "playlist.hashes must be a list")
        _require(playlist["name"] not in names, f"duplicate playlist name {playlist['name']!r}")
        names.add(str(playlist["name"]))
        for digest in hashes:
            _require(_is_hex_digest(digest), "playlist hash must be 64 lowercase hex")
            _require(digest in seen_hashes, f"playlist {playlist['name']!r} references an unknown track")

    excluded = manifest.get("excluded", [])
    _require(isinstance(excluded, list), "excluded must be a list")
    for item in excluded:
        _require(isinstance(item, Mapping), "excluded entry must be an object")
        _require(isinstance(item.get("path"), str), "excluded entry path is required")
        _require(isinstance(item.get("reason"), str), "excluded entry reason is required")

    return {
        "tracks": len(tracks),
        "playlists": len(playlists),
        "bytes": total_bytes,
        "art": sum(1 for track in tracks if track.get("art_sha256")),
        "lyrics": sum(1 for track in tracks if track.get("lyrics")),
    }


# --------------------------------------------------------------------------
# Report and state payloads
# --------------------------------------------------------------------------

REPORT_FIELDS = ("sha256", "play_count", "last_played", "rating", "favorite", "updated_at")
STATE_FIELDS = ("sha256", "size", "verified_at")


def validate_report(payload: Mapping[str, object]) -> int:
    """Validate a ``POST /v1/report`` body; returns the entry count."""
    _require(isinstance(payload, Mapping), "report must be an object")
    _require(payload.get("schema") == SCHEMA, f"report schema must be {SCHEMA!r}")
    _require(bool(payload.get("device_id")), "report device_id is required")
    reports = payload.get("reports")
    _require(isinstance(reports, list), "report.reports must be a list")
    for entry in reports:
        _require(isinstance(entry, Mapping), "report entry must be an object")
        for field in REPORT_FIELDS:
            _require(field in entry, f"report entry is missing {field!r}")
        _require(_is_hex_digest(entry["sha256"]), "report sha256 must be 64 lowercase hex")
        _require(
            isinstance(entry["play_count"], int) and entry["play_count"] >= 0,
            "report play_count must be >= 0",
        )
        _require(
            entry["last_played"] is None
            or (isinstance(entry["last_played"], (int, float)) and entry["last_played"] >= 0),
            "report last_played must be a timestamp or null",
        )
        _require(
            isinstance(entry["rating"], int) and 0 <= entry["rating"] <= 5,
            "report rating must be 0..5",
        )
        _require(isinstance(entry["favorite"], bool), "report favorite must be a boolean")
        _require(
            isinstance(entry["updated_at"], (int, float)) and entry["updated_at"] >= 0,
            "report updated_at must be >= 0",
        )
    return len(reports)


def validate_state(payload: Mapping[str, object]) -> dict[str, int]:
    """Validate a ``POST /v1/state`` body; returns counts and byte totals."""
    _require(isinstance(payload, Mapping), "state must be an object")
    _require(payload.get("schema") == SCHEMA, f"state schema must be {SCHEMA!r}")
    _require(bool(payload.get("device_id")), "state device_id is required")
    installed = payload.get("installed")
    _require(isinstance(installed, list), "state.installed must be a list")
    total = 0
    for entry in installed:
        _require(isinstance(entry, Mapping), "state entry must be an object")
        for field in STATE_FIELDS:
            _require(field in entry, f"state entry is missing {field!r}")
        _require(_is_hex_digest(entry["sha256"]), "state sha256 must be 64 lowercase hex")
        _require(
            isinstance(entry["size"], int) and entry["size"] >= 0,
            "state size must be >= 0",
        )
        _require(
            isinstance(entry["verified_at"], (int, float)) and entry["verified_at"] >= 0,
            "state verified_at must be >= 0",
        )
        total += int(entry["size"])
    storage = payload.get("storage", {})
    _require(isinstance(storage, Mapping), "state.storage must be an object")
    for key in ("used_bytes", "free_bytes", "total_bytes"):
        value = storage.get(key)
        _require(
            value is None or (isinstance(value, int) and value >= 0),
            f"state.storage.{key} must be >= 0",
        )
    return {"installed": len(installed), "bytes": total}


# --------------------------------------------------------------------------
# Checksums
# --------------------------------------------------------------------------


def verify_checksum(
    data: bytes,
    expected: str,
    *,
    context: str = "file",
) -> str:
    """Confirm downloaded bytes match a manifest hash; returns the digest."""
    if not _is_hex_digest(expected):
        raise SyncProtocolError("bad_request", f"{context}: expected hash is not 64 hex")
    actual = sha256_bytes(data)
    if not hmac.compare_digest(actual, expected):
        raise SyncProtocolError(
            "bad_request",
            f"{context}: checksum mismatch (expected {expected}, got {actual})",
        )
    return actual


# --------------------------------------------------------------------------
# Range responses
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class RangeResponse:
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def partial(self) -> bool:
        return self.status == 206


def etag_for(data: bytes) -> str:
    return f'"{sha256_bytes(data)}"'


def content_type_for(path: str | Path) -> str:
    return CONTENT_TYPES.get(Path(path).suffix.lower(), "application/octet-stream")


def parse_range_header(value: str, size: int) -> tuple[int, int]:
    """Parse a single ``bytes=`` range into inclusive offsets.

    Raises ``range_not_satisfiable`` for multi-range, malformed or
    out-of-bounds requests.
    """
    if not isinstance(value, str):
        raise SyncProtocolError("range_not_satisfiable", "Range must be a string")
    raw = value.strip()
    if not raw.lower().startswith("bytes="):
        raise SyncProtocolError("range_not_satisfiable", "only bytes ranges are supported")
    spec = raw[len("bytes="):].strip()
    if not spec or "," in spec:
        raise SyncProtocolError("range_not_satisfiable", "only a single range is supported")
    if size <= 0:
        raise SyncProtocolError("range_not_satisfiable", "empty file has no satisfiable range")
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
        raise SyncProtocolError("range_not_satisfiable", "malformed Range header") from exc
    if start < 0 or start >= size or end < start:
        raise SyncProtocolError("range_not_satisfiable", "range starts beyond the file")
    end = min(end, size - 1)
    return start, end


def range_response(
    data: bytes,
    *,
    range_header: str | None = None,
    if_none_match: str | None = None,
    etag: str | None = None,
    content_type: str = "application/octet-stream",
    method: str = "GET",
) -> RangeResponse:
    """Model ``GET``/``HEAD`` for a file: 200, 206, 304 or 416."""
    digest_etag = etag_for(data) if etag is None else etag
    base_headers = {
        "Accept-Ranges": "bytes",
        "ETag": digest_etag,
        "Content-Type": content_type,
    }
    method = method.upper()
    if method not in ("GET", "HEAD"):
        raise SyncProtocolError("bad_request", f"{method} is not supported for file reads")

    if if_none_match and _etag_matches(if_none_match, digest_etag):
        return RangeResponse(304, base_headers, b"")

    if method == "HEAD":
        headers = dict(base_headers)
        headers["Content-Length"] = str(len(data))
        return RangeResponse(200, headers, b"")

    if range_header is None:
        headers = dict(base_headers)
        headers["Content-Length"] = str(len(data))
        return RangeResponse(200, headers, bytes(data))

    try:
        start, end = parse_range_header(range_header, len(data))
    except SyncProtocolError:
        headers = dict(base_headers)
        headers["Content-Range"] = f"bytes */{len(data)}"
        headers["Content-Length"] = "0"
        return RangeResponse(416, headers, b"")

    body = bytes(data[start : end + 1])
    headers = dict(base_headers)
    headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
    headers["Content-Length"] = str(len(body))
    return RangeResponse(206, headers, body)


def _etag_matches(if_none_match: str, etag: str) -> bool:
    candidates = [part.strip() for part in str(if_none_match).split(",")]
    return any(candidate in ("*", etag) or candidate == etag.strip('"') for candidate in candidates)


def check_range_response(
    response: RangeResponse,
    data: bytes,
    *,
    expected_range: tuple[int, int] | None = None,
) -> None:
    """Assert the invariants every 206 must satisfy; raises on violation."""
    if response.status == 416:
        _require(
            response.headers.get("Content-Range") == f"bytes */{len(data)}",
            "416 must carry Content-Range: bytes */<size>",
        )
        _require(response.body == b"", "416 must have an empty body")
        return
    _require(response.status == 206, f"expected 206, got {response.status}")
    _require(response.headers.get("Accept-Ranges") == "bytes", "206 must advertise Accept-Ranges")
    _require(response.headers.get("ETag") == etag_for(data), "206 ETag must match the file digest")
    content_range = response.headers.get("Content-Range", "")
    prefix, _, total = content_range.partition("/")
    _require(total == str(len(data)), "Content-Range total must equal the file size")
    start_text, _, end_text = prefix.removeprefix("bytes ").partition("-")
    try:
        start, end = int(start_text), int(end_text)
    except ValueError as exc:
        raise SyncProtocolError("bad_request", f"malformed Content-Range {content_range!r}") from exc
    _require(0 <= start <= end < len(data), "Content-Range offsets are out of bounds")
    _require(response.body == data[start : end + 1], "206 body must match the requested slice")
    _require(
        int(response.headers.get("Content-Length", "-1")) == end - start + 1,
        "206 Content-Length must equal the slice length",
    )
    if expected_range is not None:
        _require((start, end) == expected_range, f"expected range {expected_range}, got {(start, end)}")
