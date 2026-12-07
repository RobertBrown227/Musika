"""End-to-end ``musika-sync/1`` gate: pair, manifest, ranged download, report.

Unlike ``test_sync_server`` this suite does not patch the manifest builder; it
drives the real :func:`musika.sync.manifest.build_manifest` against a temporary
library, so the W1 gate is reproducible without curl.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import tempfile
import unittest
from pathlib import Path

from musika.config import Config
from musika.db import Database
from musika.sync import pairing
from musika.sync.server import SyncServer
from tests.test_sync_server import auth_headers

SCHEMA = "musika-sync/1"


class SyncEndToEndTest(unittest.TestCase):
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
        self.audio = bytes(range(256)) * 512
        self.audio_path = music / "01 - Harbour Lights.mp3"
        self.audio_path.write_bytes(self.audio)
        self.audio_sha = hashlib.sha256(self.audio).hexdigest()
        cover = music / "cover.jpg"
        cover.write_bytes(b"\xff\xd8\xff\xe0" + b"art" * 200)

        stat = self.audio_path.stat()
        self.db.upsert_track(
            {
                "path": str(self.audio_path),
                "title": "Harbour Lights",
                "artist": "Aurora Fields",
                "albumartist": "Aurora Fields",
                "album": "Low Tide",
                "track_no": 1,
                "disc_no": 1,
                "genre": "Indie Rock",
                "year": 2020,
                "duration": 187.0,
                "bitrate": 320000,
                "samplerate": 44100,
                "channels": 2,
                "size": stat.st_size,
                "mtime": stat.st_mtime,
                "art_path": str(cover),
            }
        )
        self.track_id = self.db.tracks()[0].id

        self.server = SyncServer(self.db, self.config)
        self.host, self.port = self.server.start(host="127.0.0.1", port=0)
        self.addCleanup(self.server.stop)

        status, _headers, body = self.request(
            "POST",
            "/v1/pair",
            body=json.dumps(
                {"code": pairing.new_pair_code("127.0.0.1", self.port).code,
                 "device": {"name": "Pixel 8", "model": "Pixel 8"}}
            ).encode(),
            auth=False,
        )
        self.assertEqual(status, 200, body)
        paired = json.loads(body)
        self.device_id = paired["device_id"]
        self.secret = paired["secret"]

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes = b"",
        auth: bool = True,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        all_headers = dict(headers or {})
        if auth:
            all_headers.update(
                auth_headers(self.secret, self.device_id, method, path, body)
            )
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        try:
            connection.request(
                method, path, body=body if body else None, headers=all_headers
            )
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    def test_pair_manifest_range_report_state(self) -> None:
        status, _headers, body = self.request("GET", "/v1/ping", auth=False)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["schema"], SCHEMA)

        status, headers, body = self.request("GET", "/v1/manifest")
        self.assertEqual(status, 200, body)
        manifest = json.loads(body)
        self.assertEqual(manifest["schema"], SCHEMA)
        self.assertEqual(manifest["device_id"], self.device_id)
        self.assertEqual(len(manifest["tracks"]), 1)
        track = manifest["tracks"][0]
        self.assertEqual(track["sha256"], self.audio_sha)
        self.assertFalse(track["path"].startswith("/"))
        etag = headers["ETag"]

        status, _headers, body = self.request(
            "GET", "/v1/manifest", headers={"If-None-Match": etag}
        )
        self.assertEqual(status, 304)
        self.assertEqual(body, b"")

        status, headers, body = self.request(
            "GET", f"/v1/file/{self.audio_sha}", headers={"Range": "bytes=100-199"}
        )
        self.assertEqual(status, 206, body)
        self.assertEqual(body, self.audio[100:200])
        self.assertEqual(headers["ETag"], f'"{self.audio_sha}"')
        self.assertTrue(headers["Content-Range"].startswith("bytes 100-199/"))

        status, _headers, body = self.request(
            "GET", f"/v1/file/{self.audio_sha}", headers={"Range": "bytes=-64"}
        )
        self.assertEqual(status, 206)
        self.assertEqual(body, self.audio[-64:])

        report = json.dumps(
            {
                "device_id": self.device_id,
                "reports": [
                    {
                        "sha256": self.audio_sha,
                        "play_count": 3,
                        "last_played": 1760000000.0,
                        "rating": 4,
                        "favorite": True,
                        "updated_at": 1760000000.0,
                    }
                ],
            }
        ).encode()
        status, _headers, body = self.request("POST", "/v1/report", body=report)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.db.sync_report(self.device_id)[0]["play_count"], 3)

        state = json.dumps(
            {
                "device_id": self.device_id,
                "installed": [{"sha256": self.audio_sha, "size": len(self.audio)}],
                "storage": {"free": 10_000_000, "total": 20_000_000},
            }
        ).encode()
        status, _headers, body = self.request("POST", "/v1/state", body=state)
        self.assertEqual(status, 200, body)
        stored = self.db.sync_device(self.device_id)["settings"]
        self.assertIn(self.audio_sha, [item["sha256"] for item in stored["installed"]])

    def test_manifest_and_file_reject_bad_signature(self) -> None:
        headers = auth_headers(self.secret, self.device_id, "GET", "/v1/manifest")
        headers["X-Musika-Signature"] = "0" * 64
        status, _headers, _body = self.request(
            "GET", "/v1/manifest", headers=headers, auth=False
        )
        self.assertEqual(status, 401)
        status, _headers, _body = self.request("GET", "/v1/manifest", auth=False)
        self.assertEqual(status, 401)


if __name__ == "__main__":
    unittest.main()
