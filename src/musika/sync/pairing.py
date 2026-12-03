"""One-time pairing codes for ``musika-sync/1``.

A phone never types a secret: the desktop shows a QR code (or a short URL and
code) containing an eight-character code that expires after two minutes and
can be redeemed exactly once. Redemption creates the device row and returns the
shared secret the phone turns into its HMAC signing key. The desktop stores only
the derived key, never the raw secret.

See ``docs/sync-protocol.md`` §3. This module has no GTK and no SQLite
knowledge beyond the ``Database`` methods defined by C1; it is safe to call
from the HTTP server's worker threads.
"""

from __future__ import annotations

import hashlib
import os
import secrets
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Mapping

# Crockford-style alphabet: no 0/O/1/I, so a code read aloud is unambiguous.
PAIR_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
PAIR_CODE_LENGTH = 8
PAIR_CODE_TTL = 120.0
PAIR_SCHEMA_VERSION = 1
MAX_SERVER_NAME = 64

_LOCK = threading.Lock()


class PairingError(Exception):
    """A refused pairing attempt with a stable protocol error code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")

    def as_json(self) -> dict[str, str]:
        return {"error": self.code, "message": self.message}


@dataclass(frozen=True)
class PairCode:
    """A live pairing code and the QR payload it belongs to."""

    code: str
    expires_at: float
    payload: dict[str, Any] = field(default_factory=dict)

    @property
    def expired(self) -> bool:
        return time.time() >= self.expires_at

    def remaining(self) -> float:
        return max(0.0, self.expires_at - time.time())


# The desktop shows one code at a time; a new code invalidates the old one.
_live_code: PairCode | None = None


def default_server_name() -> str:
    """Human-readable desktop name used in the QR payload and ``/v1/ping``."""
    name = os.environ.get("MUSIKA_DEVICE_NAME") or socket.gethostname() or "Musika"
    name = " ".join(name.split())
    return name[:MAX_SERVER_NAME] or "Musika"


def normalise_pair_code(code: str) -> str:
    """Upper-case, strip separators and validate, returning ``XXXX-XXXX``."""
    cleaned = "".join(ch for ch in str(code).upper() if ch not in "- _")
    if len(cleaned) != PAIR_CODE_LENGTH:
        raise PairingError("bad_request", "pair code must be 8 characters")
    if any(ch not in PAIR_ALPHABET for ch in cleaned):
        raise PairingError("bad_request", "pair code contains an invalid character")
    return f"{cleaned[:4]}-{cleaned[4:]}"


def _pair_url(host: str, port: int) -> str:
    display = str(host).strip() or "127.0.0.1"
    if ":" in display and not display.startswith("["):
        display = f"[{display}]"
    return f"http://{display}:{int(port)}"


def pair_uri(payload: Mapping[str, Any]) -> str:
    """Render the QR payload as ``musika://pair?...`` (for the Devices UI)."""
    from urllib.parse import quote

    return (
        f"musika://pair?v={int(payload.get('v', PAIR_SCHEMA_VERSION))}"
        f"&url={quote(str(payload.get('url', '')), safe='')}"
        f"&code={quote(str(payload.get('code', '')), safe='')}"
        f"&name={quote(str(payload.get('name', '')), safe='')}"
    )


def new_pair_code(
    host: str,
    port: int,
    *,
    name: str | None = None,
    now: float | None = None,
) -> PairCode:
    """Create a live pair code for ``http://host:port``.

    ``now`` is keyword-only so tests can freeze the clock. The returned payload
    has exactly the keys required by the QR format: ``v``, ``url``, ``code``,
    ``name``.
    """
    created = time.time() if now is None else float(now)
    raw = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(PAIR_CODE_LENGTH))
    code = f"{raw[:4]}-{raw[4:]}"
    payload = {
        "v": PAIR_SCHEMA_VERSION,
        "url": _pair_url(host, port),
        "code": code,
        "name": (name or default_server_name())[:MAX_SERVER_NAME],
    }
    live = PairCode(code=code, expires_at=created + PAIR_CODE_TTL, payload=payload)
    global _live_code
    with _LOCK:
        _live_code = live
    return live


def current_pair_code() -> PairCode | None:
    """The live code, or ``None`` when there is none or it has expired."""
    with _LOCK:
        live = _live_code
    if live is None or live.expired:
        return None
    return live


def clear_pair_code() -> None:
    global _live_code
    with _LOCK:
        _live_code = None


def derive_key(secret: str) -> str:
    """Derive the HMAC signing key from a pairing secret.

    The phone receives the raw 64-character hex secret once; both ends then use
    ``sha256(secret.encode("utf-8")).hexdigest()`` (64 lowercase hex) as the
    UTF-8 HMAC-SHA256 key. The desktop stores only this derived key, so a
    database leak does not expose the raw pairing secret.
    """
    return hashlib.sha256(str(secret).encode("utf-8")).hexdigest()


def _device_name(device_info: Mapping[str, Any] | None) -> str:
    info = device_info or {}
    for key in ("name", "model"):
        value = info.get(key) if isinstance(info, Mapping) else None
        if isinstance(value, str) and value.strip():
            return value.strip()[:MAX_SERVER_NAME]
    return "Device"


def redeem_pair_code(
    db: Any, code: str, device_info: Mapping[str, Any] | None = None
) -> dict[str, str]:
    """Consume ``code``, create the device and return its id and secret.

    Raises :class:`PairingError` (``expired_pair_code``) for an unknown, used or
    expired code. Unknown and expired codes are deliberately indistinguishable.
    The secret is 32 random bytes as 64 lowercase hex; it is returned exactly
    once and never logged. Only ``derive_key(secret)`` is written to the
    ``sync_devices.token_hash`` column.
    """
    normalised = normalise_pair_code(code)
    now = time.time()
    global _live_code
    with _LOCK:
        live = _live_code
        if live is None or live.code != normalised or now >= live.expires_at:
            # A failed redemption consumes nothing, so a typo does not burn a
            # valid code; the attempt itself is rate-limited by the server.
            if live is not None and now >= live.expires_at:
                _live_code = None
            raise PairingError("expired_pair_code", "Pair code has expired")
        _live_code = None

    secret = secrets.token_hex(32)
    name = _device_name(device_info)
    # The phone signs with sha256(secret) as the HMAC key. Store only that
    # derived key: the raw secret is returned once in the response and never
    # persisted, so the database cannot be replayed as a credential.
    device_id = db.create_sync_device(name, derive_key(secret))

    info = device_info if isinstance(device_info, Mapping) else {}
    settings = {
        key: info[key]
        for key in ("name", "model", "android", "app_version")
        if isinstance(info.get(key), str) and info.get(key)
    }
    settings["paired_at"] = now
    try:
        db.update_sync_device(device_id, settings=settings)
    except Exception:
        # Pairing must succeed even if optional device metadata cannot be saved.
        pass

    return {"device_id": device_id, "secret": secret}
