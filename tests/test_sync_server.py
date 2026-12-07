"""Pairing and local HTTP server tests for ``musika-sync/1``.

Every test uses a temporary database, temporary audio files and an ephemeral
port bound to 127.0.0.1. Nothing here touches a real network interface.
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from musika.config import Config
from musika.db import Database
from musika.sync import pairing
from musika.sync.server import SyncServer

SCHEMA = "musika-sync/1"


def sign(
    secret: str,
    method: str,
    path: str,
    body: bytes,
    timestamp: int,
    nonce: str,
) -> str:
    canonical = "\n".join(
        (
            method.upper(),
            path,
            hashlib.sha256(body).hexdigest(),
            str(timestamp),
            nonce,
        )
    )
    return hmac.new(
        pairing.derive_key(secret).encode("utf-8"),
        canonical.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def auth_headers(
    secret: str,
    device_id: str,
    method: str,
    path: str,
    body: bytes = b"",
    *,
    timestamp: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    timestamp = int(time.time()) if timestamp is None else int(timestamp)
    nonce = nonce or hashlib.sha256(f"{time.time_ns()}-{path}".encode()).hexdigest()[:32]
    return {
        "X-Musika-Device": device_id,
        "X-Musika-Timestamp": str(timestamp),
        "X-Musika-Nonce": nonce,
        "X-Musika-Signature": sign(secret, method, path, body, timestamp, nonce),
    }


class PairingCodeTest(unittest.TestCase):
    def setUp(self) -> None:
        pairing.clear_pair_code()
        self.addCleanup(pairing.clear_pair_code)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Database(Path(self.tmp.name) / "library.db")
        self.addCleanup(self.db.close)

    def test_payload_shape_and_expiry(self) -> None:
        before = time.time()
        pair = pairing.new_pair_code("192.168.1.20", 8731, name="Studio Mac")
        self.assertRegex(pair.code, r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")
        self.assertAlmostEqual(pair.expires_at, before + 120.0, delta=2.0)
        self.assertEqual(
            set(pair.payload), {"v", "url", "code", "name"}
        )
        self.assertEqual(pair.payload["v"], 1)
        self.assertEqual(pair.payload["url"], "http://192.168.1.20:8731")
        self.assertEqual(pair.payload["code"], pair.code)
        self.assertEqual(pair.payload["name"], "Studio Mac")
        self.assertIn("musika://pair?v=1", pairing.pair_uri(pair.payload))

    def test_code_is_single_use(self) -> None:
        pair = pairing.new_pair_code("127.0.0.1", 9000)
        result = pairing.redeem_pair_code(
            self.db, pair.code, {"name": "Pixel 8", "model": "Pixel 8"}
        )
        self.assertEqual(set(result), {"device_id", "secret"})
        self.assertEqual(len(result["secret"]), 64)
        int(result["secret"], 16)
        device = self.db.sync_device(result["device_id"])
        self.assertIsNotNone(device)
        self.assertEqual(device["name"], "Pixel 8")
        self.assertEqual(device["settings"]["model"], "Pixel 8")

        with self.assertRaises(pairing.PairingError) as caught:
            pairing.redeem_pair_code(self.db, pair.code, {"name": "Again"})
        self.assertEqual(caught.exception.code, "expired_pair_code")

    def test_stored_token_hash_is_the_derived_key_not_the_secret(self) -> None:
        pair = pairing.new_pair_code("127.0.0.1", 9000)
        result = pairing.redeem_pair_code(self.db, pair.code, {"name": "Pixel 8"})
        device = self.db.sync_device(result["device_id"])
        self.assertIsNotNone(device)
        self.assertNotEqual(device["token_hash"], result["secret"])
        self.assertEqual(
            device["token_hash"],
            hashlib.sha256(result["secret"].encode("utf-8")).hexdigest(),
        )
        self.assertEqual(device["token_hash"], pairing.derive_key(result["secret"]))
        self.assertRegex(device["token_hash"], r"^[0-9a-f]{64}$")

    def test_accepts_typed_code_variants(self) -> None:
        pair = pairing.new_pair_code("127.0.0.1", 9000)
        typed = pair.code.replace("-", " ").lower()
        result = pairing.redeem_pair_code(self.db, typed, {"name": "Phone"})
        self.assertIn("device_id", result)

    def test_expired_code_is_refused(self) -> None:
        pair = pairing.new_pair_code("127.0.0.1", 9000)
        with mock.patch(
            "musika.sync.pairing.time.time", return_value=pair.expires_at + 1
        ):
            with self.assertRaises(pairing.PairingError) as caught:
                pairing.redeem_pair_code(self.db, pair.code, {"name": "Late"})
        self.assertEqual(caught.exception.code, "expired_pair_code")

    def test_new_code_invalidates_previous(self) -> None:
        first = pairing.new_pair_code("127.0.0.1", 9000)
        second = pairing.new_pair_code("127.0.0.1", 9000)
        self.assertNotEqual(first.code, second.code)
        with self.assertRaises(pairing.PairingError):
            pairing.redeem_pair_code(self.db, first.code, {"name": "Old"})
        self.assertIn(
            "device_id", pairing.redeem_pair_code(self.db, second.code, {"name": "New"})
        )

    def test_bad_code_shape_is_rejected(self) -> None:
        for bad in ("", "ABC", "ABCD-EFG0", "ABCD-EFGHJ"):
            with self.assertRaises(pairing.PairingError) as caught:
                pairing.redeem_pair_code(self.db, bad, {"name": "X"})
            self.assertEqual(caught.exception.code, "bad_request")

    def test_unknown_code_does_not_create_a_device(self) -> None:
        pairing.new_pair_code("127.0.0.1", 9000)
        with self.assertRaises(pairing.PairingError):
            pairing.redeem_pair_code(self.db, "ABCD-EFGH", {"name": "X"})
        self.assertEqual(self.db.sync_devices(), [])


def make_record(path: str, **overrides) -> dict:
    record = {
        "path": path,
        "title": Path(path).stem,
        "artist": "Aurora Fields",
        "albumartist": "Aurora Fields",
        "album": "Low Tide",
        "track_no": 1,
        "disc_no": 1,
        "genre": "Indie Rock",
        "year": 2020,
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


class SyncServerTest(unittest.TestCase):
    def setUp(self) -> None:
        pairing.clear_pair_code()
        self.addCleanup(pairing.clear_pair_code)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.db = Database(self.root / "library.db")
        self.addCleanup(self.db.close)
        self.config = Config(self.root / "config.json")

        music = self.root / "music"
        music.mkdir()
        self.audio = bytes(range(256)) * 900  # 230,400 bytes
        self.audio_path = music / "01 Harbour Lights.mp3"
        self.audio_path.write_bytes(self.audio)
        self.audio_sha = hashlib.sha256(self.audio).hexdigest()
        self.cover = b"\xff\xd8\xff\xe0" + b"cover-bytes" * 500
        self.cover_path = music / "cover.jpg"
        self.cover_path.write_bytes(self.cover)
        self.cover_sha = hashlib.sha256(self.cover).hexdigest()

        self.db.upsert_track(
            make_record(
                str(self.audio_path),
                art_path=str(self.cover_path),
                size=len(self.audio),
                mtime=self.audio_path.stat().st_mtime,
            )
        )
        stat = self.audio_path.stat()
        self.db.set_sync_hash(
            str(self.audio_path), stat.st_mtime_ns, stat.st_size, self.audio_sha
        )
        self.track_id = self.db.tracks()[0].id

        pair = pairing.new_pair_code("127.0.0.1", 1)
        info = pairing.redeem_pair_code(
            self.db, pair.code, {"name": "Pixel 8", "model": "Pixel 8"}
        )
        self.device_id = info["device_id"]
        self.secret = info["secret"]
        self.other_id = self.db.create_sync_device(
            "Other Phone", pairing.derive_key("other-secret")
        )

        self.manifest_calls: list[dict] = []
        self._patcher = mock.patch(
            "musika.sync.server.build_manifest", side_effect=self._fake_manifest
        )
        self._patcher.start()
        self.addCleanup(self._patcher.stop)

        self.server = SyncServer(self.db, self.config)
        self.host, self.port = self.server.start(host="127.0.0.1", port=0)
        self.addCleanup(self.server.stop)

    def _fake_manifest(
        self,
        db,
        device_id,
        selection,
        *,
        include_art=True,
        include_lyrics=True,
        cancel=None,
    ):
        self.manifest_calls.append(
            {
                "db": db,
                "device_id": device_id,
                "selection": selection,
                "include_art": include_art,
                "include_lyrics": include_lyrics,
                "cancel": cancel,
            }
        )
        if cancel is not None and cancel.is_set():
            raise RuntimeError("cancelled by test")
        return {
            "schema": SCHEMA,
            "generated_at": "2026-01-01T00:00:00Z",
            "device_id": device_id,
            "library": {"name": "Musika", "version": "1.6"},
            "settings": {
                "include_lyrics": bool(include_lyrics),
                "include_art": bool(include_art),
                "remove_missing": True,
            },
            "tracks": [
                {
                    "id": self.track_id,
                    "sha256": self.audio_sha,
                    "size": len(self.audio),
                    "path": "Aurora Fields/2020 - Low Tide/01 - Harbour Lights.mp3",
                    "title": "Harbour Lights",
                    "artist": "Aurora Fields",
                    "album": "Low Tide",
                    "album_artist": "Aurora Fields",
                    "track_no": 1,
                    "disc_no": 1,
                    "year": 2020,
                    "genre": "Indie Rock",
                    "duration": 180.0,
                    "rating": 0,
                    "favorite": False,
                    "curation_updated_at": 0.0,
                }
            ],
            "playlists": [],
            "excluded": [],
        }

    # ------------------------------------------------------------------ utils

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes = b"",
        headers: dict[str, str] | None = None,
        auth: bool = True,
        secret: str | None = None,
        device_id: str | None = None,
        timestamp: int | None = None,
        nonce: str | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        all_headers = dict(headers or {})
        if auth:
            all_headers.update(
                auth_headers(
                    secret or self.secret,
                    device_id or self.device_id,
                    method,
                    path,
                    body,
                    timestamp=timestamp,
                    nonce=nonce,
                )
            )
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(
                method, path, body=body if body else None, headers=all_headers
            )
            response = connection.getresponse()
            data = response.read()
            return response.status, dict(response.getheaders()), data
        finally:
            connection.close()

    def json_request(self, method: str, path: str, payload: dict, **kwargs):
        body = json.dumps(payload).encode("utf-8")
        status, headers, data = self.request(method, path, body=body, **kwargs)
        return status, headers, json.loads(data) if data else None

    def pair_over_http(self) -> tuple[dict, int]:
        code = pairing.new_pair_code("127.0.0.1", self.port)
        status, _headers, payload = self.json_request(
            "POST",
            "/v1/pair",
            {
                "schema": SCHEMA,
                "code": code.code,
                "device": {"name": "HTTP Phone", "model": "Pixel"},
            },
            auth=False,
        )
        return payload, status

    # ------------------------------------------------------------------- ping

    def test_ping_is_unauthenticated(self) -> None:
        status, headers, data = self.request("GET", "/v1/ping", auth=False)
        self.assertEqual(status, 200)
        self.assertIn("application/json", headers["Content-Type"])
        payload = json.loads(data)
        self.assertEqual(payload["schema"], SCHEMA)
        self.assertEqual(payload["protocol"], SCHEMA)
        self.assertEqual(payload["version"], "1.6")
        self.assertTrue(payload["name"])
        self.assertFalse(payload["pairing_required"])
        self.assertGreaterEqual(payload["paired_devices"], 1)

    # ---------------------------------------------------------------- pairing

    def test_pair_endpoint_redeems_once(self) -> None:
        payload, status = self.pair_over_http()
        self.assertEqual(status, 200)
        self.assertEqual(payload["schema"], SCHEMA)
        self.assertEqual(len(payload["secret"]), 64)
        self.assertTrue(payload["device_id"])
        self.assertEqual(payload["server"]["protocol"], SCHEMA)
        self.assertIsNotNone(self.db.sync_device(payload["device_id"]))

        # A replayed code is consumed: deliberately indistinguishable from an
        # unknown code, and worth the same 410.
        code = pairing.new_pair_code("127.0.0.1", self.port)
        body = json.dumps(
            {"schema": SCHEMA, "code": code.code, "device": {"name": "X"}}
        )
        status, _headers, data = self.request(
            "POST", "/v1/pair", body=body.encode(), auth=False
        )
        self.assertEqual(status, 200)
        status, _headers, data = self.request(
            "POST", "/v1/pair", body=body.encode(), auth=False
        )
        self.assertEqual(status, 410)
        self.assertEqual(json.loads(data)["error"], "expired_pair_code")

    def test_pair_endpoint_refuses_unknown_code(self) -> None:
        pairing.new_pair_code("127.0.0.1", self.port)
        status, _headers, payload = self.json_request(
            "POST",
            "/v1/pair",
            {"schema": SCHEMA, "code": "ABCD-EFGH", "device": {"name": "X"}},
            auth=False,
        )
        self.assertEqual(status, 410)
        self.assertEqual(payload["error"], "expired_pair_code")

    def test_pairing_is_rate_limited(self) -> None:
        pairing.new_pair_code("127.0.0.1", self.port)
        body = json.dumps(
            {"schema": SCHEMA, "code": "ABCD-EFGH", "device": {"name": "X"}}
        ).encode()
        for _attempt in range(5):
            status, _headers, _data = self.request(
                "POST", "/v1/pair", body=body, auth=False
            )
            self.assertEqual(status, 410)
        status, _headers, data = self.request(
            "POST", "/v1/pair", body=body, auth=False
        )
        self.assertEqual(status, 429)
        self.assertEqual(json.loads(data)["error"], "too_many_requests")

    # ------------------------------------------------------------------- auth

    def test_manifest_requires_a_valid_signature(self) -> None:
        status, _headers, data = self.request("GET", "/v1/manifest", auth=False)
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(data)["error"], "unknown_device")

        status, _headers, data = self.request(
            "GET", "/v1/manifest", secret="wrong-secret"
        )
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(data)["error"], "bad_signature")

    def test_unknown_device_is_rejected(self) -> None:
        status, _headers, data = self.request(
            "GET", "/v1/manifest", device_id="no-such-device"
        )
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(data)["error"], "unknown_device")

    def test_stale_timestamp_is_rejected(self) -> None:
        status, _headers, data = self.request(
            "GET", "/v1/manifest", timestamp=int(time.time()) - 900
        )
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(data)["error"], "stale_timestamp")

    def test_replayed_nonce_is_rejected(self) -> None:
        nonce = "0123456789abcdef0123456789abcdef"
        status, _headers, data = self.request(
            "GET", "/v1/manifest", nonce=nonce
        )
        self.assertEqual(status, 200)
        status, _headers, data = self.request("GET", "/v1/manifest", nonce=nonce)
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(data)["error"], "replayed_nonce")

    def test_signature_covers_body(self) -> None:
        body = b'{"schema":"musika-sync/1","reports":[]}'
        headers = auth_headers(
            self.secret, self.device_id, "POST", "/v1/report", body
        )
        # Tamper with the body after signing it.
        status, _headers, data = self.request(
            "POST", "/v1/report", body=body + b" ", headers=headers, auth=False
        )
        self.assertEqual(status, 401)
        self.assertEqual(json.loads(data)["error"], "bad_signature")

    # --------------------------------------------------------------- manifest

    def test_manifest_returns_etag_and_honours_if_none_match(self) -> None:
        status, headers, data = self.request("GET", "/v1/manifest")
        self.assertEqual(status, 200)
        payload = json.loads(data)
        self.assertEqual(payload["device_id"], self.device_id)
        self.assertEqual(payload["schema"], SCHEMA)
        self.assertIn("ETag", headers)
        self.assertEqual(len(self.manifest_calls), 1)
        self.assertEqual(self.manifest_calls[0]["device_id"], self.device_id)
        self.assertTrue(self.manifest_calls[0]["include_art"])
        self.assertTrue(hasattr(self.manifest_calls[0]["selection"], "all_tracks"))

        status, headers304, data304 = self.request(
            "GET", "/v1/manifest", headers={"If-None-Match": headers["ETag"]}
        )
        self.assertEqual(status, 304)
        self.assertEqual(data304, b"")

        status, _headers, data304 = self.request(
            "GET", "/v1/manifest?since=2026-01-01T00:00:00Z"
        )
        self.assertEqual(status, 304)
        self.assertEqual(data304, b"")

    def test_manifest_query_can_disable_art_and_lyrics(self) -> None:
        status, _headers, _data = self.request(
            "GET", "/v1/manifest?art=0&lyrics=0"
        )
        self.assertEqual(status, 200)
        call = self.manifest_calls[-1]
        self.assertFalse(call["include_art"])
        self.assertFalse(call["include_lyrics"])

    def test_manifest_uses_saved_selection(self) -> None:
        self.db.set_sync_selection(
            self.device_id,
            {"all_tracks": False, "playlist_ids": [3], "include_art": False},
        )
        status, _headers, _data = self.request("GET", "/v1/manifest")
        self.assertEqual(status, 200)
        call = self.manifest_calls[-1]
        self.assertFalse(call["include_art"])
        self.assertFalse(call["selection"].all_tracks)
        self.assertEqual(tuple(call["selection"].playlist_ids), (3,))

    def test_cancelled_manifest_returns_503(self) -> None:
        self.server.cancel()
        status, _headers, data = self.request("GET", "/v1/manifest")
        self.assertEqual(status, 503)
        self.assertEqual(json.loads(data)["error"], "cancelled")
        self.server.cancel_event.clear()

    # ------------------------------------------------------------------- file

    def test_file_download_and_etag(self) -> None:
        path = f"/v1/file/{self.audio_sha}"
        status, headers, data = self.request("GET", path)
        self.assertEqual(status, 200)
        self.assertEqual(data, self.audio)
        self.assertEqual(headers["Content-Length"], str(len(self.audio)))
        self.assertEqual(headers["Accept-Ranges"], "bytes")
        self.assertEqual(headers["ETag"], f'"{self.audio_sha}"')
        self.assertEqual(headers["Content-Type"], "audio/mpeg")

        status, headers, data = self.request(
            "GET", path, headers={"If-None-Match": f'"{self.audio_sha}"'}
        )
        self.assertEqual(status, 304)
        self.assertEqual(data, b"")

        status, headers, data = self.request("HEAD", path)
        self.assertEqual(status, 200)
        self.assertEqual(data, b"")
        self.assertEqual(headers["Content-Length"], str(len(self.audio)))

    def test_file_ranges(self) -> None:
        path = f"/v1/file/{self.audio_sha}"
        total = len(self.audio)

        status, headers, data = self.request(
            "GET", path, headers={"Range": "bytes=10-19"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(data, self.audio[10:20])
        self.assertEqual(headers["Content-Range"], f"bytes 10-19/{total}")
        self.assertEqual(headers["Content-Length"], "10")

        status, headers, data = self.request(
            "GET", path, headers={"Range": f"bytes={total - 100}-"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(data, self.audio[-100:])
        self.assertEqual(
            headers["Content-Range"], f"bytes {total - 100}-{total - 1}/{total}"
        )

        status, headers, data = self.request(
            "GET", path, headers={"Range": "bytes=-50"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(data, self.audio[-50:])
        self.assertEqual(
            headers["Content-Range"], f"bytes {total - 50}-{total - 1}/{total}"
        )

        # An end beyond EOF is clamped, not rejected.
        status, headers, data = self.request(
            "GET", path, headers={"Range": f"bytes=5-{total + 500}"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(data, self.audio[5:])
        self.assertEqual(
            headers["Content-Range"], f"bytes 5-{total - 1}/{total}"
        )

    def test_invalid_ranges_return_416(self) -> None:
        path = f"/v1/file/{self.audio_sha}"
        total = len(self.audio)
        for header in ("bytes=999999999-", "bytes=0-1,4-5", "items=0-5", "bytes=-0"):
            status, headers, data = self.request(
                "GET", path, headers={"Range": header}
            )
            self.assertEqual(status, 416, header)
            self.assertEqual(headers["Content-Range"], f"bytes */{total}")
            self.assertEqual(data, b"")

    def test_unknown_hash_is_404(self) -> None:
        status, _headers, data = self.request("GET", "/v1/file/" + "0" * 64)
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(data)["error"], "not_found")

    def test_file_requires_auth(self) -> None:
        status, _headers, data = self.request(
            "GET", f"/v1/file/{self.audio_sha}", auth=False
        )
        self.assertEqual(status, 401)

    def test_artist_portraits_are_served_by_hash(self) -> None:
        portrait = b"\xff\xd8\xff\xe0" + b"portrait-bytes" * 400
        path = self.root / "music" / "aurora.jpg"
        path.write_bytes(portrait)
        artist = next(a for a in self.db.artists() if a.name == "Aurora Fields")
        self.db.set_artist_image(artist.id, str(path))
        self.server.refresh_art_index()
        sha = hashlib.sha256(portrait).hexdigest()

        status, headers, data = self.request("GET", f"/v1/art/{sha}")
        self.assertEqual(status, 200)
        self.assertEqual(data, portrait)
        self.assertEqual(headers["Content-Type"], "image/jpeg")

    def test_art_is_served_by_hash(self) -> None:
        status, headers, data = self.request("GET", f"/v1/art/{self.cover_sha}")
        self.assertEqual(status, 200)
        self.assertEqual(data, self.cover)
        self.assertEqual(headers["Content-Type"], "image/jpeg")
        self.assertEqual(headers["ETag"], f'"{self.cover_sha}"')

        status, _headers, _data = self.request("GET", "/v1/art/" + "1" * 64)
        self.assertEqual(status, 404)

    # ----------------------------------------------------------------- report

    def test_report_maps_hashes_and_applies_curation(self) -> None:
        now = time.time()
        payload = {
            "schema": SCHEMA,
            "device_id": self.device_id,
            "reports": [
                {
                    "sha256": self.audio_sha,
                    "play_count": 3,
                    "last_played": now,
                    "rating": 4,
                    "favorite": True,
                    "updated_at": now,
                },
                {
                    "sha256": "f" * 64,
                    "play_count": 1,
                    "last_played": None,
                    "rating": 1,
                    "favorite": False,
                    "updated_at": now,
                },
            ],
        }
        status, _headers, data = self.json_request(
            "POST", "/v1/report", payload
        )
        self.assertEqual(status, 200, data)
        self.assertEqual(data["applied"], 1)
        self.assertEqual(data["unknown"], ["f" * 64])

        rows = self.db.sync_report(self.device_id)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["track_id"], self.track_id)
        self.assertEqual(rows[0]["rating"], 4)
        self.assertEqual(self.db.tracks()[0].play_count, 3)

    def test_report_refuses_another_device(self) -> None:
        status, _headers, data = self.json_request(
            "POST",
            "/v1/report",
            {"schema": SCHEMA, "device_id": self.other_id, "reports": []},
        )
        self.assertEqual(status, 403)
        self.assertEqual(data["error"], "forbidden")

    def test_report_requires_valid_entries(self) -> None:
        status, _headers, data = self.json_request(
            "POST",
            "/v1/report",
            {
                "schema": SCHEMA,
                "device_id": self.device_id,
                "reports": [{"sha256": "short"}],
            },
        )
        self.assertEqual(status, 400)
        self.assertEqual(data["error"], "bad_request")

    # ------------------------------------------------------------------ state

    def test_state_is_stored_on_the_device(self) -> None:
        now = time.time()
        payload = {
            "schema": SCHEMA,
            "device_id": self.device_id,
            "manifest_generated_at": "2026-01-01T00:00:00Z",
            "installed": [
                {
                    "sha256": self.audio_sha,
                    "size": len(self.audio),
                    "verified_at": now,
                }
            ],
            "storage": {
                "used_bytes": len(self.audio),
                "free_bytes": 10_000,
                "total_bytes": 20_000,
            },
        }
        status, _headers, data = self.json_request("POST", "/v1/state", payload)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["accepted"], 1)
        self.assertEqual(data["removed"], 0)
        self.assertEqual(data["bytes"], len(self.audio))

        device = self.db.sync_device(self.device_id)
        self.assertEqual(device["settings"]["installed"][0]["sha256"], self.audio_sha)
        self.assertEqual(device["settings"]["storage"]["free_bytes"], 10_000)
        self.assertIsNotNone(device["last_seen"])

        payload["installed"] = []
        status, _headers, data = self.json_request("POST", "/v1/state", payload)
        self.assertEqual(status, 200)
        self.assertEqual(data["removed"], 1)
        self.assertEqual(
            self.db.sync_device(self.device_id)["settings"]["installed"], []
        )

    def test_state_refuses_another_device(self) -> None:
        status, _headers, data = self.json_request(
            "POST",
            "/v1/state",
            {
                "schema": SCHEMA,
                "device_id": self.other_id,
                "installed": [],
                "storage": {},
            },
        )
        self.assertEqual(status, 403)

    # -------------------------------------------------------------- lifecycle

    def test_start_twice_returns_same_address_and_stop_is_idempotent(self) -> None:
        self.assertTrue(self.server.running)
        address = self.server.start(host="127.0.0.1", port=0)
        self.assertEqual(address, (self.host, self.port))
        self.server.stop()
        self.server.stop()
        self.assertFalse(self.server.running)
        with self.assertRaises(OSError):
            connection = http.client.HTTPConnection(
                "127.0.0.1", self.port, timeout=1
            )
            connection.request("GET", "/v1/ping")
        self.assertEqual(self.server.address, None)


if __name__ == "__main__":
    unittest.main()
