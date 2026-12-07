"""Protocol-level tests for musika-sync/1 (T0.1).

Tests only the wire contract and the harness: no server, no GTK, no database.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import tempfile
import unittest
from pathlib import Path

try:  # `unittest discover -s tests` puts tests/ on sys.path
    import sync_harness as harness
except ImportError:  # `python -m unittest tests.test_sync_protocol`
    from tests import sync_harness as harness

EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
SECRET = "s3cret"
NOW = 1_760_000_000.0
VECTOR_NONCE = "0123456789abcdef0123456789abcdef"


class SignatureTest(unittest.TestCase):
    def test_canonical_string_is_five_newline_joined_fields(self):
        canonical = harness.canonical_request(
            "GET", "/v1/ping", b"", 1_760_000_000, VECTOR_NONCE
        )
        self.assertEqual(
            canonical,
            "GET\n/v1/ping\n" + EMPTY_SHA256 + "\n1760000000\n" + VECTOR_NONCE,
        )
        self.assertFalse(canonical.endswith("\n"))

    def test_canonical_string_uses_raw_body_bytes(self):
        body = json.dumps({"schema": harness.SCHEMA}, separators=(",", ":")).encode()
        canonical = harness.canonical_request("POST", "/v1/report", body, 1, "n")
        self.assertEqual(canonical.split("\n")[2], hashlib.sha256(body).hexdigest())
        # A str body signs identically to its UTF-8 encoding.
        self.assertEqual(
            harness.sign_request(SECRET, "POST", "/v1/report", body, 1, "n"),
            harness.sign_request(SECRET, "POST", "/v1/report", body.decode(), 1, "n"),
        )

    def test_known_signature_vector(self):
        signature = harness.sign_request(
            SECRET, "GET", "/v1/ping", b"", 1_760_000_000, VECTOR_NONCE
        )
        self.assertEqual(
            signature,
            "71d4b314263f67d724832472368a7c65215e1cc16fe73c0e61963e7bfbd82b45",
        )
        self.assertEqual(len(signature), 64)
        self.assertEqual(signature, signature.lower())

    def test_hmac_key_is_derived_from_the_secret(self):
        self.assertEqual(
            harness.derive_key(SECRET),
            hashlib.sha256(SECRET.encode("utf-8")).hexdigest(),
        )
        self.assertRegex(harness.derive_key(SECRET), r"^[0-9a-f]{64}$")
        self.assertNotEqual(harness.derive_key(SECRET), SECRET)
        canonical = harness.canonical_request(
            "GET", "/v1/ping", b"", 1_760_000_000, VECTOR_NONCE
        )
        self.assertEqual(
            harness.sign_request(
                SECRET, "GET", "/v1/ping", b"", 1_760_000_000, VECTOR_NONCE
            ),
            hmac.new(
                harness.derive_key(SECRET).encode("utf-8"),
                canonical.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest(),
        )

    def test_auth_headers_round_trip(self):
        headers = harness.auth_headers(
            SECRET, "dev_test", "GET", "/v1/manifest", b"", timestamp=NOW, nonce="n1"
        )
        self.assertEqual(set(headers), set(harness.AUTH_HEADERS))
        harness.verify_request(
            SECRET,
            "GET",
            "/v1/manifest",
            b"",
            timestamp=headers["X-Musika-Timestamp"],
            nonce=headers["X-Musika-Nonce"],
            signature=headers["X-Musika-Signature"],
            now=NOW,
        )

    def test_header_extraction_is_case_insensitive(self):
        auth = harness.auth_from_headers(
            {
                "x-musika-device": "dev_a",
                "X-MUSIKA-TIMESTAMP": "1760000000",
                "X-Musika-Nonce": "abc",
                "x-musika-signature": "def",
            }
        )
        self.assertEqual(auth.device_id, "dev_a")
        self.assertEqual(auth.timestamp, "1760000000")
        self.assertEqual(auth.nonce, "abc")
        self.assertEqual(auth.signature, "def")

    def test_wrong_secret_is_rejected(self):
        headers = harness.auth_headers(
            SECRET, "dev_a", "GET", "/v1/manifest", b"", timestamp=NOW, nonce="n2"
        )
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.verify_request(
                "not-the-secret",
                "GET",
                "/v1/manifest",
                b"",
                timestamp=headers["X-Musika-Timestamp"],
                nonce=headers["X-Musika-Nonce"],
                signature=headers["X-Musika-Signature"],
                now=NOW,
            )
        self.assertEqual(caught.exception.code, "bad_signature")
        self.assertEqual(caught.exception.status, 401)

    def test_tampered_body_is_rejected(self):
        headers = harness.auth_headers(
            SECRET, "dev_a", "POST", "/v1/report", b'{"a":1}', timestamp=NOW, nonce="n3"
        )
        with self.assertRaises(harness.SyncProtocolError):
            harness.verify_request(
                SECRET,
                "POST",
                "/v1/report",
                b'{"a":2}',
                timestamp=headers["X-Musika-Timestamp"],
                nonce=headers["X-Musika-Nonce"],
                signature=headers["X-Musika-Signature"],
                now=NOW,
            )

    def test_tampered_path_is_rejected(self):
        headers = harness.auth_headers(
            SECRET, "dev_a", "GET", "/v1/manifest", b"", timestamp=NOW, nonce="n4"
        )
        with self.assertRaises(harness.SyncProtocolError):
            harness.verify_request(
                SECRET,
                "GET",
                "/v1/file/abc",
                b"",
                timestamp=headers["X-Musika-Timestamp"],
                nonce=headers["X-Musika-Nonce"],
                signature=headers["X-Musika-Signature"],
                now=NOW,
            )

    def test_stale_timestamp_past_and_future_are_rejected(self):
        for offset in (-301, 301):
            with self.subTest(offset=offset):
                timestamp = int(NOW) + offset
                signature = harness.sign_request(
                    SECRET, "GET", "/v1/ping", b"", timestamp, "n5"
                )
                with self.assertRaises(harness.SyncProtocolError) as caught:
                    harness.verify_request(
                        SECRET,
                        "GET",
                        "/v1/ping",
                        b"",
                        timestamp=timestamp,
                        nonce="n5",
                        signature=signature,
                        now=NOW,
                    )
                self.assertEqual(caught.exception.code, "stale_timestamp")

    def test_timestamp_window_edges_are_accepted(self):
        for offset in (-300, 300):
            with self.subTest(offset=offset):
                timestamp = int(NOW) + offset
                signature = harness.sign_request(
                    SECRET, "GET", "/v1/ping", b"", timestamp, f"edge{offset}"
                )
                harness.verify_request(
                    SECRET,
                    "GET",
                    "/v1/ping",
                    b"",
                    timestamp=timestamp,
                    nonce=f"edge{offset}",
                    signature=signature,
                    now=NOW,
                )

    def test_non_alpha_timestamp_is_bad_request(self):
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.verify_request(
                SECRET,
                "GET",
                "/v1/ping",
                b"",
                timestamp="17e9",
                nonce="n6",
                signature="0" * 64,
                now=NOW,
            )
        self.assertEqual(caught.exception.code, "bad_request")

    def test_missing_auth_fields_are_bad_request(self):
        for field in ("timestamp", "nonce", "signature"):
            with self.subTest(field=field):
                kwargs = {"timestamp": "1760000000", "nonce": "n7", "signature": "a" * 64}
                kwargs[field] = None
                with self.assertRaises(harness.SyncProtocolError) as caught:
                    harness.verify_request(
                        SECRET, "GET", "/v1/ping", b"", now=NOW, **kwargs
                    )
                self.assertEqual(caught.exception.code, "bad_request")

    def test_replayed_nonce_with_set(self):
        nonces: set[str] = set()
        headers = harness.auth_headers(
            SECRET, "dev_a", "GET", "/v1/ping", b"", timestamp=NOW, nonce="replay1"
        )
        args = dict(
            timestamp=headers["X-Musika-Timestamp"],
            nonce=headers["X-Musika-Nonce"],
            signature=headers["X-Musika-Signature"],
            now=NOW,
            nonces=nonces,
        )
        harness.verify_request(SECRET, "GET", "/v1/ping", b"", **args)
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.verify_request(SECRET, "GET", "/v1/ping", b"", **args)
        self.assertEqual(caught.exception.code, "replayed_nonce")

    def test_replayed_nonce_with_cache(self):
        cache = harness.NonceCache()
        headers = harness.auth_headers(
            SECRET, "dev_a", "GET", "/v1/ping", b"", timestamp=NOW, nonce="replay2"
        )
        harness.verify_request(
            SECRET,
            "GET",
            "/v1/ping",
            b"",
            timestamp=headers["X-Musika-Timestamp"],
            nonce=headers["X-Musika-Nonce"],
            signature=headers["X-Musika-Signature"],
            now=NOW,
            nonces=cache,
        )
        self.assertEqual(len(cache), 1)
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.verify_request(
                SECRET,
                "GET",
                "/v1/ping",
                b"",
                timestamp=headers["X-Musika-Timestamp"],
                nonce=headers["X-Musika-Nonce"],
                signature=headers["X-Musika-Signature"],
                now=NOW,
                nonces=cache,
            )
        self.assertEqual(caught.exception.code, "replayed_nonce")

    def test_nonce_cache_expires_old_entries(self):
        cache = harness.NonceCache(window=10)
        cache.check("abc", NOW, now=NOW)
        cache.check("abc", NOW, now=NOW + 11)

    def test_forged_signature_does_not_consume_nonce(self):
        cache = harness.NonceCache()
        headers = harness.auth_headers(
            SECRET, "dev_a", "GET", "/v1/ping", b"", timestamp=NOW, nonce="keepme"
        )
        with self.assertRaises(harness.SyncProtocolError):
            harness.verify_request(
                "wrong",
                "GET",
                "/v1/ping",
                b"",
                timestamp=headers["X-Musika-Timestamp"],
                nonce=headers["X-Musika-Nonce"],
                signature=headers["X-Musika-Signature"],
                now=NOW,
                nonces=cache,
            )
        self.assertEqual(len(cache), 0)
        harness.verify_request(
            SECRET,
            "GET",
            "/v1/ping",
            b"",
            timestamp=headers["X-Musika-Timestamp"],
            nonce=headers["X-Musika-Nonce"],
            signature=headers["X-Musika-Signature"],
            now=NOW,
            nonces=cache,
        )

    def test_authenticate_request_resolves_device(self):
        secrets = {"dev_a": SECRET}
        headers = harness.auth_headers(
            SECRET, "dev_a", "GET", "/v1/manifest", b"", timestamp=NOW, nonce="n8"
        )
        self.assertEqual(
            harness.authenticate_request(
                secrets.get, headers, "GET", "/v1/manifest", b"", now=NOW
            ),
            "dev_a",
        )

        unknown = harness.auth_headers(
            SECRET, "dev_b", "GET", "/v1/manifest", b"", timestamp=NOW, nonce="n9"
        )
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.authenticate_request(
                secrets.get, unknown, "GET", "/v1/manifest", b"", now=NOW
            )
        self.assertEqual(caught.exception.code, "unknown_device")


class PairingTest(unittest.TestCase):
    def test_pair_code_shape(self):
        code = harness.new_pair_code()
        self.assertRegex(code, r"^[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}$")
        self.assertEqual(harness.normalise_pair_code(code), code)

    def test_pair_code_is_injectable(self):
        code = harness.new_pair_code(rng=lambda alphabet: alphabet[0])
        self.assertEqual(code, "AAAA-AAAA")

    def test_pair_code_normalisation(self):
        self.assertEqual(harness.normalise_pair_code("abcd-efgh"), "ABCD-EFGH")
        self.assertEqual(harness.normalise_pair_code("ABCDEFGH"), "ABCD-EFGH")
        self.assertEqual(harness.normalise_pair_code(" abcd efgh "), "ABCD-EFGH")

    def test_invalid_pair_codes(self):
        for bad in ("ABCD-EFG", "ABCD-EFGHJ", "ABCD-EFG0", "ABCD-EFGI", ""):
            with self.subTest(code=bad):
                with self.assertRaises(harness.SyncProtocolError) as caught:
                    harness.normalise_pair_code(bad)
                self.assertEqual(caught.exception.code, "bad_request")

    def test_pair_uri_round_trip(self):
        uri = harness.pair_uri("192.168.1.20", 8731, "ABCD-EFGH", name="Studio Mac")
        self.assertTrue(uri.startswith("musika://pair?v=1&url="))
        parsed = harness.parse_pair_uri(uri)
        self.assertEqual(parsed["v"], 1)
        self.assertEqual(parsed["url"], "http://192.168.1.20:8731")
        self.assertEqual(parsed["host"], "192.168.1.20")
        self.assertEqual(parsed["port"], 8731)
        self.assertEqual(parsed["code"], "ABCD-EFGH")
        self.assertEqual(parsed["name"], "Studio Mac")

    def test_pair_uri_escapes_the_url_and_name(self):
        uri = harness.pair_uri("192.168.1.20", 8731, "ABCD-EFGH", name="Rob's Mac")
        self.assertIn("url=http%3A%2F%2F192.168.1.20%3A8731", uri)
        self.assertIn("name=Rob%27s%20Mac", uri)
        self.assertNotIn("http://", uri.split("url=", 1)[1].split("&", 1)[0])

    def test_parse_rejects_bad_payloads(self):
        good = harness.pair_uri("192.168.1.20", 8731, "ABCD-EFGH")
        cases = {
            "wrong scheme": good.replace("musika://pair", "http://pair"),
            "missing code": good.split("&code=")[0],
            "missing name": good.split("&name=")[0],
            "missing version": good.replace("v=1&", ""),
            "bad version": good.replace("v=1", "v=2"),
            "no port": good.replace("%3A8731", ""),
        }
        for label, uri in cases.items():
            with self.subTest(case=label):
                with self.assertRaises(harness.SyncProtocolError) as caught:
                    harness.parse_pair_uri(uri)
                self.assertEqual(caught.exception.code, "bad_request")

    def test_device_credentials_shape(self):
        device_id = harness.new_device_id()
        secret = harness.new_device_secret()
        self.assertRegex(device_id, r"^dev_[0-9a-f]{16}$")
        self.assertRegex(secret, r"^[0-9a-f]{64}$")
        self.assertNotEqual(device_id, harness.new_device_id())
        self.assertNotEqual(secret, harness.new_device_secret())
        self.assertRegex(harness.new_nonce(), r"^[0-9a-f]{32}$")


class ManifestTest(unittest.TestCase):
    def setUp(self) -> None:
        self.manifest = harness.make_fixture_manifest()

    def test_fixture_describes_ten_files(self):
        counts = harness.validate_manifest(self.manifest)
        self.assertEqual(counts["tracks"], 10)
        self.assertEqual(self.manifest["schema"], harness.SCHEMA)
        self.assertEqual(len(self.manifest["tracks"]), 10)
        self.assertEqual(len({t["sha256"] for t in self.manifest["tracks"]}), 10)
        self.assertEqual(counts["playlists"], 2)

    def test_fixture_spans_albums_and_art(self):
        tracks = self.manifest["tracks"]
        albums = {(t["album_artist"], t["album"]) for t in tracks}
        self.assertEqual(len(albums), 3)
        self.assertTrue(all(t.get("art_sha256") for t in tracks))
        art_hashes = {t["art_sha256"] for t in tracks}
        self.assertEqual(len(art_hashes), 3)
        self.assertEqual(sum(1 for t in tracks if t.get("lyrics")), 5)

    def test_fixture_track_fields_are_complete(self):
        track = self.manifest["tracks"][0]
        for field in harness.TRACK_FIELDS:
            self.assertIn(field, track)
        self.assertEqual(track["path"], "Aurora Fields/2020 - Low Tide/01 - Harbour Lights.mp3")
        self.assertTrue(track["path"].endswith(".mp3"))
        self.assertNotIn("/home/", track["path"])

    def test_fixture_bytes_are_the_sum_of_sizes(self):
        counts = harness.validate_manifest(self.manifest)
        self.assertEqual(
            counts["bytes"], sum(track["size"] for track in self.manifest["tracks"])
        )

    def test_fixture_is_deterministic(self):
        again = harness.make_fixture_manifest()
        self.assertEqual(harness.manifest_digest(self.manifest), harness.manifest_digest(again))
        self.assertEqual(self.manifest, again)

    def test_fixture_can_be_truncated_for_focused_tests(self):
        small = harness.make_fixture_manifest(3)
        self.assertEqual(len(small["tracks"]), 3)
        with self.assertRaises(ValueError):
            harness.make_fixture_manifest(11)

    def test_manifest_required_fields(self):
        for field in harness.MANIFEST_FIELDS:
            with self.subTest(field=field):
                broken = dict(self.manifest)
                del broken[field]
                with self.assertRaises(harness.SyncProtocolError) as caught:
                    harness.validate_manifest(broken)
                self.assertIn(repr(field), caught.exception.message)

    def test_track_required_fields(self):
        for field in harness.TRACK_FIELDS:
            with self.subTest(field=field):
                broken = json.loads(json.dumps(self.manifest))
                del broken["tracks"][0][field]
                with self.assertRaises(harness.SyncProtocolError) as caught:
                    harness.validate_manifest(broken)
                self.assertIn(repr(field), caught.exception.message)

    def test_bad_schema_is_rejected(self):
        broken = dict(self.manifest, schema="musika-sync/2")
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.validate_manifest(broken)
        self.assertIn("schema", caught.exception.message)

    def test_settings_must_be_booleans(self):
        for key in ("include_lyrics", "include_art", "remove_missing"):
            with self.subTest(key=key):
                broken = json.loads(json.dumps(self.manifest))
                broken["settings"][key] = "yes"
                with self.assertRaises(harness.SyncProtocolError):
                    harness.validate_manifest(broken)

    def test_absolute_and_escaping_paths_are_rejected(self):
        for bad in ("/home/rob/Music/a.mp3", "../outside.mp3", "C:/Music/a.mp3", "a\\b.mp3", ""):
            with self.subTest(path=bad):
                broken = json.loads(json.dumps(self.manifest))
                broken["tracks"][0]["path"] = bad
                with self.assertRaises(harness.SyncProtocolError) as caught:
                    harness.validate_manifest(broken)
                self.assertEqual(caught.exception.code, "bad_request")

    def test_non_hex_hashes_are_rejected(self):
        for bad in ("abc", "Z" * 64, "A" * 64, 64):
            with self.subTest(hash=bad):
                broken = json.loads(json.dumps(self.manifest))
                broken["tracks"][0]["sha256"] = bad
                with self.assertRaises(harness.SyncProtocolError):
                    harness.validate_manifest(broken)

    def test_duplicate_track_hashes_are_rejected(self):
        broken = json.loads(json.dumps(self.manifest))
        broken["tracks"][1]["sha256"] = broken["tracks"][0]["sha256"]
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.validate_manifest(broken)
        self.assertIn("duplicate", caught.exception.message)

    def test_playlist_must_reference_manifest_tracks(self):
        broken = json.loads(json.dumps(self.manifest))
        broken["playlists"][0]["hashes"].append("f" * 64)
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.validate_manifest(broken)
        self.assertIn("unknown track", caught.exception.message)

    def test_lyrics_shape_is_validated(self):
        broken = json.loads(json.dumps(self.manifest))
        broken["tracks"][1]["lyrics"] = {"synced": 12, "source": "lrclib"}
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.validate_manifest(broken)
        self.assertIn("lyrics.synced", caught.exception.message)


class ChecksumTest(unittest.TestCase):
    def test_matching_checksum(self):
        data = b"fixture audio bytes"
        digest = hashlib.sha256(data).hexdigest()
        self.assertEqual(harness.verify_checksum(data, digest), digest)

    def test_mismatched_checksum(self):
        with self.assertRaises(harness.SyncProtocolError) as caught:
            harness.verify_checksum(b"fixture audio bytes", "0" * 64)
        self.assertEqual(caught.exception.code, "bad_request")
        self.assertIn("checksum mismatch", caught.exception.message)

    def test_checksum_requires_hash_shape(self):
        with self.assertRaises(harness.SyncProtocolError):
            harness.verify_checksum(b"x", "not-a-hash")

    def test_empty_file_digest_is_the_known_constant(self):
        self.assertEqual(harness.body_digest(b""), EMPTY_SHA256)
        self.assertEqual(harness.body_digest(None), EMPTY_SHA256)

    def test_file_hashing_is_chunked(self):
        payload = bytes(range(256)) * 100
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.bin"
            path.write_bytes(payload)
            self.assertEqual(harness.sha256_file(path, chunk_size=7), hashlib.sha256(payload).hexdigest())


class RangeTest(unittest.TestCase):
    DATA = bytes(range(256))

    def test_full_response_advertises_ranges(self):
        response = harness.range_response(self.DATA)
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, self.DATA)
        self.assertEqual(response.headers["Accept-Ranges"], "bytes")
        self.assertEqual(response.headers["Content-Length"], str(len(self.DATA)))
        self.assertEqual(response.headers["ETag"], harness.etag_for(self.DATA))

    def test_partial_response_semantics(self):
        response = harness.range_response(self.DATA, range_header="bytes=0-99")
        self.assertEqual(response.status, 206)
        self.assertEqual(response.headers["Content-Range"], "bytes 0-99/256")
        self.assertEqual(response.headers["Content-Length"], "100")
        self.assertEqual(response.body, self.DATA[:100])
        harness.check_range_response(response, self.DATA, expected_range=(0, 99))

    def test_open_ended_range(self):
        response = harness.range_response(self.DATA, range_header="bytes=250-")
        self.assertEqual(response.status, 206)
        self.assertEqual(response.body, self.DATA[250:])
        self.assertEqual(response.headers["Content-Range"], "bytes 250-255/256")

    def test_suffix_range(self):
        response = harness.range_response(self.DATA, range_header="bytes=-10")
        self.assertEqual(response.status, 206)
        self.assertEqual(response.body, self.DATA[-10:])
        self.assertEqual(response.headers["Content-Range"], "bytes 246-255/256")

    def test_end_beyond_eof_is_clamped(self):
        response = harness.range_response(self.DATA, range_header="bytes=200-9999")
        self.assertEqual(response.status, 206)
        self.assertEqual(response.headers["Content-Range"], "bytes 200-255/256")
        self.assertEqual(response.body, self.DATA[200:])

    def test_single_byte_range(self):
        response = harness.range_response(self.DATA, range_header="bytes=7-7")
        self.assertEqual(response.body, self.DATA[7:8])

    def test_unsatisfiable_ranges(self):
        for header in ("bytes=256-", "bytes=999-1000", "bytes=0-1,4-5", "bytes=abc", "items=0-1", "bytes="):
            with self.subTest(header=header):
                response = harness.range_response(self.DATA, range_header=header)
                self.assertEqual(response.status, 416)
                self.assertEqual(response.headers["Content-Range"], "bytes */256")
                self.assertEqual(response.headers["Content-Length"], "0")
                self.assertEqual(response.body, b"")

    def test_empty_file_range_is_416(self):
        response = harness.range_response(b"", range_header="bytes=0-1")
        self.assertEqual(response.status, 416)
        self.assertEqual(response.headers["Content-Range"], "bytes */0")

    def test_empty_file_without_range_is_200(self):
        response = harness.range_response(b"")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, b"")

    def test_head_has_no_body(self):
        response = harness.range_response(self.DATA, method="HEAD")
        self.assertEqual(response.status, 200)
        self.assertEqual(response.body, b"")
        self.assertEqual(response.headers["Content-Length"], str(len(self.DATA)))

    def test_etag_is_quoted_sha256(self):
        etag = harness.etag_for(self.DATA)
        self.assertEqual(etag, f'"{hashlib.sha256(self.DATA).hexdigest()}"')
        self.assertTrue(etag.startswith('"') and etag.endswith('"'))

    def test_if_none_match_returns_304(self):
        etag = harness.etag_for(self.DATA)
        response = harness.range_response(self.DATA, if_none_match=etag)
        self.assertEqual(response.status, 304)
        self.assertEqual(response.body, b"")
        self.assertEqual(response.headers["ETag"], etag)

    def test_if_none_match_with_other_etag_returns_200(self):
        response = harness.range_response(self.DATA, if_none_match='"nope"')
        self.assertEqual(response.status, 200)

    def test_content_type_from_extension(self):
        self.assertEqual(harness.content_type_for("song.mp3"), "audio/mpeg")
        self.assertEqual(harness.content_type_for("song.FLAC"), "audio/flac")
        self.assertEqual(harness.content_type_for("cover.jpg"), "image/jpeg")
        self.assertEqual(harness.content_type_for("unknown.bin"), "application/octet-stream")

    def test_range_parser(self):
        self.assertEqual(harness.parse_range_header("bytes=3-9", 100), (3, 9))
        self.assertEqual(harness.parse_range_header("bytes=90-", 100), (90, 99))
        self.assertEqual(harness.parse_range_header("bytes=-5", 100), (95, 99))
        self.assertEqual(harness.parse_range_header("bytes=0-1000", 100), (0, 99))

    def test_check_range_response_rejects_bad_slice(self):
        response = harness.range_response(self.DATA, range_header="bytes=0-9")
        tampered = harness.RangeResponse(response.status, response.headers, b"wrong")
        with self.assertRaises(harness.SyncProtocolError):
            harness.check_range_response(tampered, self.DATA)

    def test_check_range_response_accepts_416(self):
        response = harness.range_response(self.DATA, range_header="bytes=999-")
        harness.check_range_response(response, self.DATA)


class ReportStateTest(unittest.TestCase):
    def test_report_accepts_valid_payload(self):
        payload = {
            "schema": harness.SCHEMA,
            "device_id": "dev_a",
            "reports": [
                {
                    "sha256": "a" * 64,
                    "play_count": 12,
                    "last_played": 1_760_001_234.5,
                    "rating": 4,
                    "favorite": True,
                    "updated_at": 1_760_001_300.0,
                },
                {
                    "sha256": "b" * 64,
                    "play_count": 0,
                    "last_played": None,
                    "rating": 0,
                    "favorite": False,
                    "updated_at": 1_760_001_300.0,
                },
            ],
        }
        self.assertEqual(harness.validate_report(payload), 2)

    def test_report_rejects_missing_field(self):
        entry = {
            "sha256": "a" * 64,
            "play_count": 1,
            "last_played": None,
            "rating": 3,
            "favorite": False,
            "updated_at": 1.0,
        }
        for field in harness.REPORT_FIELDS:
            with self.subTest(field=field):
                broken = {"schema": harness.SCHEMA, "device_id": "dev_a", "reports": [dict(entry)]}
                del broken["reports"][0][field]
                with self.assertRaises(harness.SyncProtocolError):
                    harness.validate_report(broken)

    def test_report_rejects_bad_values(self):
        for field, value in (("rating", 6), ("play_count", -1), ("favorite", "yes"), ("sha256", "zz")):
            with self.subTest(field=field):
                entry = {
                    "sha256": "a" * 64,
                    "play_count": 1,
                    "last_played": None,
                    "rating": 3,
                    "favorite": False,
                    "updated_at": 1.0,
                }
                entry[field] = value
                with self.assertRaises(harness.SyncProtocolError):
                    harness.validate_report(
                        {"schema": harness.SCHEMA, "device_id": "dev_a", "reports": [entry]}
                    )

    def test_state_accepts_valid_payload(self):
        payload = {
            "schema": harness.SCHEMA,
            "device_id": "dev_a",
            "installed": [
                {"sha256": "a" * 64, "size": 100, "verified_at": 1_760_001_400.0},
                {"sha256": "b" * 64, "size": 250, "verified_at": 1_760_001_400.0},
            ],
            "storage": {"used_bytes": 350, "free_bytes": 2_000, "total_bytes": 4_000},
        }
        counts = harness.validate_state(payload)
        self.assertEqual(counts, {"installed": 2, "bytes": 350})

    def test_state_rejects_missing_and_negative_values(self):
        broken = {"schema": harness.SCHEMA, "device_id": "dev_a", "installed": [{"sha256": "a" * 64}]}
        with self.assertRaises(harness.SyncProtocolError):
            harness.validate_state(broken)

        broken = {
            "schema": harness.SCHEMA,
            "device_id": "dev_a",
            "installed": [{"sha256": "a" * 64, "size": -1, "verified_at": 1.0}],
        }
        with self.assertRaises(harness.SyncProtocolError):
            harness.validate_state(broken)


class ErrorCodeTest(unittest.TestCase):
    def test_error_codes_map_to_expected_statuses(self):
        expected = {
            "bad_request": 400,
            "unknown_device": 401,
            "bad_signature": 401,
            "stale_timestamp": 401,
            "replayed_nonce": 401,
            "forbidden": 403,
            "not_found": 404,
            "conflict": 409,
            "expired_pair_code": 410,
            "payload_too_large": 413,
            "range_not_satisfiable": 416,
            "too_many_requests": 429,
            "server_error": 500,
            "cancelled": 503,
        }
        for code, status in expected.items():
            with self.subTest(code=code):
                error = harness.SyncProtocolError(code)
                self.assertEqual(error.status, status)
                self.assertEqual(error.as_json()["error"], code)
                self.assertTrue(error.as_json()["message"])

    def test_unknown_error_code_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            harness.SyncProtocolError("not_a_code")

    def test_error_message_override(self):
        error = harness.SyncProtocolError("bad_request", "track path is unsafe")
        self.assertEqual(str(error), "bad_request: track path is unsafe")


if __name__ == "__main__":
    unittest.main()
