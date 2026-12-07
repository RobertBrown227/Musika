# Musika sync protocol — `musika-sync/1`

Wire format for the desktop ↔ Android sync introduced in Musika 1.6. This
document is normative for the server (`src/musika/sync/server.py`), the desktop
client and the Android client. The executable companion is
`tests/sync_harness.py`; it is the reference implementation of the signing,
manifest and range rules below.

Status: 1.6 draft, HTTP-only, LAN-only.

---

## 1. Scope

- A desktop Musika instance runs a small HTTP/1.1 server while the app is open.
- A phone on the same network pairs once, then downloads a JSON manifest,
  audio files and album art, and posts back play counts, ratings and storage
  state.
- Tracks are identified by the **SHA-256 of the original file**. Paths are
  display metadata and may change between syncs.
- No cloud service, no relay, no account. Pairing is a one-time QR code.

Out of scope for `musika-sync/1`: uploads from phone to desktop, playlists
created on the phone, transcoding, TLS, mDNS discovery, multiple simultaneous
pairing sessions.

---

## 2. Transport

| Property | Value |
|---|---|
| Protocol | HTTP/1.1 |
| Bind address | `0.0.0.0` (all interfaces) |
| Port | random, chosen by the OS at `start(port=0)` |
| Lifetime | only while the desktop app runs; stopped on quit |
| Default state | off; started from Devices/Preferences |
| Keep-alive | allowed; clients must not depend on it |
| Request body limit | 4 MiB for `/v1/report` and `/v1/state`, 1 KiB for `/v1/pair` |
| Response encoding | `Content-Type: application/json; charset=utf-8` for JSON, raw bytes for files |
| JSON encoding | UTF-8, no BOM; integers are JSON numbers, timestamps are numbers with fractional seconds |

The server must never be exposed to the internet. See §11.

### 2.1 USB (`adb reverse`)

USB is the same HTTP transport, tunnelled over the cable by adb. The desktop
runs `adb reverse tcp:PORT tcp:PORT` for the paired phone, so the phone's
`127.0.0.1:PORT` reaches the desktop's `127.0.0.1:PORT` — the sync server keeps
listening on `0.0.0.0` as usual. The pairing URL, and the URL the phone stores,
are `http://127.0.0.1:PORT`; everything after pairing (manifest, ranges, report,
state) is byte-identical to a LAN sync.

- `PORT` is the server's port. It is persisted in `sync_port` so the phone's
  saved loopback URL survives desktop restarts; a free port is chosen the first
  time.
- Pairing over USB marks the device `settings.transport = "usb"` and records
  `settings.usb_port`. On launch the desktop re-opens the tunnel quietly for
  such devices, so plugging the cable in is enough.
- The phone uses its saved address first and retries the same port on
  `127.0.0.1` when that address does not answer, so a phone paired over Wi-Fi
  keeps syncing over the cable with no re-pairing and no settings change.
- The desktop opens the tunnel on launch whenever a phone is paired, so a
  plugged-in cable is enough; with no cable and no `adb` it stays silent and the
  configured start-on-launch behaviour applies as before.
- The tunnel is removed (`adb reverse --remove tcp:PORT`) when the app quits.
  While it is up, the server is still reachable on the LAN as before — USB is an
  additional path, not a replacement.
- No phone-side difference: the app validates loopback like any other private
  address and signs requests exactly the same way.

All paths below are absolute (`/v1/...`). The HMAC covers the request target
exactly as sent, including any query string and its encoding; it never includes
the scheme, host or port.

`GET /v1/manifest` builds the payload on demand and, on a large library, may
take tens of seconds the first time (every file is hashed and its lyrics read
once and then cached). Clients must allow a generous read timeout — the phone
uses 120 s — and should not treat a slow first manifest as an unreachable
server.

---

## 3. Pairing

### 3.1 Pair code

- 8 characters drawn from `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (Crockford-style:
  no `0`, `O`, `1`, `I`), displayed as `ABCD-EFGH`.
- Generated with a cryptographically secure RNG (`secrets.choice`).
- Lifetime **120 seconds** from creation.
- **Single use**: the first successful `POST /v1/pair` consumes it, whether or
  not the response reaches the phone. A second attempt gets `410 expired_pair_code`.
- At most one live code per server; creating a new one invalidates the old one.
- Codes are not secrets in the long term, but they are still never logged in
  full. Log at most the first two characters.

### 3.2 QR payload

```
musika://pair?v=1&url=http%3A%2F%2F192.168.1.20%3A8731&code=ABCD-EFGH&name=Studio%20Mac
```

| Parameter | Required | Meaning |
|---|---|---|
| `v` | yes | pairing payload version, integer `1` |
| `url` | yes | base URL of the server, percent-encoded, `http://<host>:<port>` |
| `code` | yes | the pair code, percent-encoded, hyphen included |
| `name` | yes | human-readable desktop name shown on the phone |

Rules:

- The `url` must include an explicit port and must use `http` (or `https` in a
  future version).
- The parameter order is fixed as shown; parsers must accept any order but
  generators must emit `v`, `url`, `code`, `name`.
- `name` is advisory display text, limited to 64 characters.
- Parsers normalise the code: case-insensitive, hyphens/spaces optional,
  re-rendered as `XXXX-XXXX`. An invalid character or length is `bad_request`.
- The QR is shown only while the code is live. The desktop UI shows a
  countdown and must stop rendering the QR at expiry.

### 3.3 `POST /v1/pair`

Unauthenticated (the code is the credential). Request:

```json
{
  "schema": "musika-sync/1",
  "code": "ABCD-EFGH",
  "device": {
    "name": "Pixel 8",
    "model": "Pixel 8",
    "android": "15",
    "app_version": "0.1.0"
  }
}
```

Response `200`:

```json
{
  "schema": "musika-sync/1",
  "device_id": "dev_9f2c4a1b7e6d0358",
  "secret": "b1946ac92492d2347c6235b4d2611184a0f1c1a1d0a1c9b7e36f2a5d4c3b2a19",
  "server": {"name": "Studio Mac", "version": "1.6", "protocol": "musika-sync/1"}
}
```

Device identity rules:

- `device_id`: `dev_` + 16 lowercase hex characters (8 random bytes). Generated
  by the server at pairing time, immutable for the life of the pairing.
- `secret`: 32 random bytes as 64 lowercase hex characters. Generated by the
  server and returned **only** in this response. The phone stores it in
  EncryptedSharedPreferences / Keystore and derives its HMAC key from it. The
  desktop never stores the raw secret: it writes only
  `sha256(secret.encode("utf-8")).hexdigest()` to `sync_devices.token_hash`.
- Re-pairing creates a new `device_id` and secret; the old row is revoked.
- Revoking a device on the desktop deletes its row and its secret. Requests
  with a revoked id fail with `unknown_device`.

Errors: `400 bad_request` (malformed body/code), `410 expired_pair_code`
(unknown, used or expired code — deliberately indistinguishable), `429
too_many_requests` (more than 5 failed pair attempts per minute per source IP).

---

## 4. Authentication

Every request except `/v1/ping` and `/v1/pair` must carry:

| Header | Value |
|---|---|
| `X-Musika-Device` | `device_id` from pairing |
| `X-Musika-Timestamp` | Unix seconds, integer, as a decimal string |
| `X-Musika-Nonce` | 16 random bytes as 32 lowercase hex characters, unique per request |
| `X-Musika-Signature` | lowercase hex HMAC-SHA256, 64 characters |

### 4.1 Canonical string

Exactly five fields joined by a single `\n`, with no trailing newline:

```text
<METHOD>\n<PATH>\n<BODY_SHA256>\n<TIMESTAMP>\n<NONCE>
```

| Field | Definition |
|---|---|
| `METHOD` | upper-case HTTP method (`GET`, `POST`, `HEAD`) |
| `PATH` | request target as sent, including query string, no scheme/host |
| `BODY_SHA256` | SHA-256 of the exact request body bytes, lowercase hex; absent or empty body is `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` |
| `TIMESTAMP` | the header value verbatim, decimal seconds |
| `NONCE` | the header value verbatim |

The HMAC key is derived from the pairing secret before signing:

```text
key       = sha256(secret.encode("utf-8")).hexdigest()   # 64 lowercase hex
signature = hex(HMAC-SHA256(key = key.encode("utf-8"), message = canonical_string_utf8))
```

The derivation is a single SHA-256 of the secret's UTF-8 bytes: no salt, no
iteration, and the result is 64 lowercase hex characters. `secret_bytes` in the
older wording is this derived key encoded as UTF-8; it is not hex-decoded.

The phone derives the key after pairing and uses it as the HMAC key. The
desktop stores that derived key in `sync_devices.token_hash` and uses it
**directly** as the HMAC key on every verification — it does not derive again
at request time. The raw secret is never written to the database.

Example, secret `s3cret` (a short literal used only for readability here; real
secrets are 64 hex characters), so the key is
`1ec1c26b50d5d3c58d9583181af8076655fe00756bf7285940ba3670f99fcba0`; `GET
/v1/ping`, empty body, timestamp `1760000000`, nonce
`0123456789abcdef0123456789abcdef`:

```text
GET
/v1/ping
e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855
1760000000
0123456789abcdef0123456789abcdef
```

which signs to:

```text
71d4b314263f67d724832472368a7c65215e1cc16fe73c0e61963e7bfbd82b45
```

That vector is asserted in `tests/test_sync_protocol.py`; changing the
canonical string or the key derivation is a protocol break and requires
`musika-sync/2`.

### 4.2 Verification order

Servers must verify in this order and stop at the first failure:

1. `X-Musika-Device` present and known → `401 unknown_device`.
2. Timestamp parses as decimal seconds and `|now − timestamp| ≤ 300` →
   `401 stale_timestamp`.
3. Signature recomputed and compared with `hmac.compare_digest` →
   `401 bad_signature`.
4. Nonce not seen inside the replay window → `401 replayed_nonce`, then record.

Signature before nonce matters: a forged request must not be able to consume a
nonce that a legitimate request will use.

Replay window: a nonce is remembered for **600 seconds** (twice the timestamp
skew), keyed by device. Server restarts may forget nonces; the ±5 minute
timestamp window still bounds the damage.

### 4.3 Failure responses

All authentication failures return a JSON body and never reveal which secret
was tried:

```json
{"error": "bad_signature", "message": "Signature does not match"}
```

The server must not log the signature, nonce, secret, `Authorization`-style
values or full request bodies. It may log `device_id`, method, path, status and
byte counts.

---

## 5. Endpoints

| Method | Path | Auth | Purpose |
|---|---|---|---|
| `GET` | `/v1/ping` | no | Liveness, server name, protocol version, whether pairing is required |
| `POST` | `/v1/pair` | no | Redeem a one-time code, return `device_id` + `secret` |
| `GET` | `/v1/manifest` | yes | Selected tracks, playlists, art/lyrics hashes and curation |
| `GET` | `/v1/file/<sha256>` | yes | Audio bytes; supports `Range`, `ETag`, `If-None-Match` |
| `GET` | `/v1/art/<sha256>` | yes | Album art bytes; same range/ETag rules as files |
| `POST` | `/v1/report` | yes | Play counts, last-played, ratings, favourites |
| `POST` | `/v1/state` | yes | Installed hashes and storage state for the Devices UI |

### 5.1 `GET /v1/ping`

```json
{"schema": "musika-sync/1", "name": "Studio Mac", "version": "1.6",
 "pairing_required": true, "paired_devices": 0}
```

`pairing_required` is false once at least one device is paired and the server
is running. The phone uses ping to confirm the URL before showing the code
entry screen.

### 5.2 `GET /v1/manifest`

Optional query parameters:

| Parameter | Meaning |
|---|---|
| `since` | ISO-8601 timestamp; server may return a manifest whose `generated_at` is later, or `304` if nothing changed |
| `art` | `0` to omit `art_sha256`, default from settings |
| `lyrics` | `0` to omit lyrics, default from settings |

The response is a manifest object (§6). `200` with a fresh `ETag` header is
normal. If `since` is supplied and the manifest has not changed, the server may
return `304` with no body.

### 5.3 `GET /v1/file/<sha256>`

- `<sha256>` is 64 lowercase hex characters.
- Unknown or unselected hash → `404 not_found`.
- The body is the original file bytes, never transcoded.
- `Content-Type` is derived from the stored filename extension
  (`audio/mpeg`, `audio/flac`, `audio/mp4`, `audio/ogg`, `audio/wav`).
- `ETag` is `"<sha256>"` including the quotes.
- `Accept-Ranges: bytes` on every `200`/`206`.
- `Cache-Control: private, max-age=0, must-revalidate`.

### 5.4 `GET /v1/art/<sha256>`

Identical semantics to `/v1/file`, with `Content-Type` `image/jpeg`,
`image/png` or `image/webp`. Art is optional in the manifest; a phone that has
a track but no art shows the placeholder and retries on the next manifest.

### 5.5 `POST /v1/report`

See §8. The desktop maps hashes to local `track_id`s. Unknown hashes are
ignored and counted in the response, never treated as an error.

### 5.6 `POST /v1/state`

See §9. The phone sends this after a sync completes, after a cancellation, and
whenever the Devices screen opens.

---

## 6. Manifest

### 6.1 Full example

Every field below is present unless marked optional.

```json
{
  "schema": "musika-sync/1",
  "generated_at": "2026-01-01T00:00:00Z",
  "device_id": "dev_9f2c4a1b7e6d0358",
  "library": {"name": "Musika", "version": "1.6"},
  "settings": {
    "include_lyrics": true,
    "include_art": true,
    "remove_missing": true
  },
  "tracks": [
    {
      "id": 1001,
      "sha256": "215fc49033e779e89947e285a722480a5329c3fdadfded54da597868f46fe871",
      "size": 3137111,
      "path": "Aurora Fields/2020 - Low Tide/01 - Harbour Lights.mp3",
      "title": "Harbour Lights",
      "artist": "Aurora Fields",
      "album": "Low Tide",
      "album_artist": "Aurora Fields",
      "track_no": 1,
      "disc_no": 1,
      "year": 2020,
      "genre": "Indie Rock",
      "duration": 157.25,
      "rating": 1,
      "favorite": false,
      "curation_updated_at": 1760000001.0,
      "art_sha256": "9a70b1c57b3a1a062a2da211473105b6ffe4ff530810b3cd30064bd29b716314",
      "lyrics": {
        "synced": "[00:01.00]Harbour Lights\n[00:04.50]fixture line 2\n",
        "source": "lrclib"
      }
    }
  ],
  "playlists": [
    {
      "name": "Evening",
      "smart": false,
      "hashes": [
        "215fc49033e779e89947e285a722480a5329c3fdadfded54da597868f46fe871"
      ]
    }
  ],
  "excluded": [
    {"path": "Various/2011 - Mix/04 - Lost.flac", "reason": "missing"}
  ]
}
```

### 6.2 Field reference

Manifest:

| Field | Type | Notes |
|---|---|---|
| `schema` | string | always `"musika-sync/1"` |
| `generated_at` | string | ISO-8601 UTC, second precision, `Z` suffix |
| `device_id` | string | the paired device this manifest was built for |
| `library` | object | `{"name": string, "version": string}` |
| `settings` | object | `include_lyrics`, `include_art`, `remove_missing` — all booleans |
| `tracks` | array | ordered deterministically (by `path`) for a given library state |
| `playlists` | array | includes smart playlists evaluated to a static snapshot |
| `excluded` | array | optional; `{"path": string, "reason": string}` entries |

Track:

| Field | Type | Notes |
|---|---|---|
| `id` | integer | desktop `tracks.id`; stable while the file exists, not a phone key |
| `sha256` | string | 64 lowercase hex, SHA-256 of the original file; **the track identity** |
| `size` | integer | bytes, ≥ 0 |
| `path` | string | safe relative display path, `/` separators, never absolute |
| `title` | string | non-empty |
| `artist` | string | non-empty |
| `album` | string | non-empty |
| `album_artist` | string | non-empty |
| `track_no` | integer or null | ≥ 0 |
| `disc_no` | integer or null | ≥ 0 |
| `year` | integer or null | four digits when known |
| `genre` | string | may be empty |
| `duration` | number | seconds, ≥ 0 |
| `rating` | integer | 0–5, 0 = unrated |
| `favorite` | boolean | |
| `curation_updated_at` | number | Unix seconds; `0` means "never curated" and always loses a merge |
| `art_sha256` | string, optional | 64 lowercase hex; absent when art is off or missing |
| `lyrics` | object, optional | `{"synced": string, "source": string}`; absent when off or missing |

Playlist:

| Field | Type | Notes |
|---|---|---|
| `name` | string | unique within the manifest |
| `smart` | boolean | always `false` in the manifest: smart rules are evaluated server-side |
| `hashes` | array of string | track hashes in playback order; unknown hashes are invalid |

`excluded[].reason` is one of `missing`, `stream`, `radio`, `unsupported`,
`zero_size`, `unreadable`.

### 6.3 Manifest rules

- Tracks are deduplicated by `sha256`; ids must be unique; playlist hashes must
  resolve to a manifest track.
- Streams, radio and missing files are absent from `tracks` and listed in
  `excluded`.
- Paths are relative to the library root and contain no `..`, no backslashes,
  no leading drive letter. They are display metadata, not a download key.
- `generated_at` changes whenever any included field changes. Two builds from
  the same library state are byte-identical apart from `generated_at`.
- Art and lyrics are content-addressed by the same hashes used for HTTP paths.
- The manifest is streamed with an incremental encoder; the server must not
  hold all tracks plus their lyrics in memory at once.

---

## 7. Ranges and ETags

`GET /v1/file/<sha256>` and `/v1/art/<sha256>` support byte ranges as defined by
RFC 7233, restricted to a **single** range.

Request headers:

| Header | Behaviour |
|---|---|
| `Range: bytes=start-end` | inclusive byte range |
| `Range: bytes=start-` | from `start` to end of file |
| `Range: bytes=-suffix` | last `suffix` bytes |
| `If-None-Match: "<sha256>"` | `304` when it matches the current ETag |

Response matrix:

| Situation | Status | Headers | Body |
|---|---|---|---|
| No `Range` | `200` | `Content-Length`, `Accept-Ranges: bytes`, `ETag`, `Content-Type` | whole file |
| Valid single range | `206` | `Content-Range: bytes start-end/size`, `Content-Length`, `Accept-Ranges`, `ETag` | requested slice |
| `end` beyond EOF | `206` | `Content-Range` clamped to `size-1` | clamped slice |
| `If-None-Match` matches | `304` | `ETag`, `Accept-Ranges` | empty |
| `start >= size`, malformed or multiple ranges | `416` | `Content-Range: bytes */size`, `Content-Length: 0` | empty |
| Empty file with a range | `416` | `Content-Range: bytes */0` | empty |
| `HEAD` | `200` | as `200` but no body | empty |

Rules:

- `ETag` is always the quoted SHA-256 of the **whole** file, identical for
  `200`, `206` and `304`.
- `Content-Length` always equals the bytes actually sent.
- `Accept-Ranges: bytes` appears on every `200` and `206`.
- A `206` body must equal `data[start:end+1]` exactly; the phone verifies the
  whole-file SHA-256 after joining all chunks.
- Multi-range requests are rejected rather than answered with multipart bodies.
- A client resuming an interrupted download sends the already-received byte
  count as `Range: bytes=<n>-` and must validate that the response's
  `Content-Range` starts at `n`.

---

## 8. Report

`POST /v1/report` carries curation changes made offline on the phone.

```json
{
  "schema": "musika-sync/1",
  "device_id": "dev_9f2c4a1b7e6d0358",
  "reports": [
    {
      "sha256": "215fc49033e779e89947e285a722480a5329c3fdadfded54da597868f46fe871",
      "play_count": 12,
      "last_played": 1760001234.5,
      "rating": 4,
      "favorite": true,
      "updated_at": 1760001300.0
    }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `sha256` | string | track identity; server maps it to `track_id` |
| `play_count` | integer | absolute count on the phone for this track since pairing |
| `last_played` | number or null | Unix seconds |
| `rating` | integer | 0–5 |
| `favorite` | boolean | |
| `updated_at` | number | when the phone changed the value |

Merge rule (implemented in C5, summarised here for the wire contract):

- `play_count` is a **delta against the last report for this device**, tracked
  in `sync_reports`. The desktop adds the delta to `tracks.play_count`.
- `rating`, `favorite` and `last_played` are last-writer-wins by `updated_at`
  against the desktop's `curation_updated_at`.
- Desktop values with a newer `curation_updated_at` win; the response tells the
  phone to refresh those rows.

Response `200`:

```json
{
  "schema": "musika-sync/1",
  "applied": 1,
  "ignored": 2,
  "conflicts": ["<sha256>"],
  "unknown": ["<sha256>"]
}
```

`ignored` counts entries whose desktop curation is newer, `unknown` counts
hashes not present in the library. Neither is an error.

Limits: at most 5,000 entries per request; larger bodies get `413
payload_too_large` and the phone splits the batch.

---

## 9. State

`POST /v1/state` reports what the phone currently holds, after a completed or
cancelled sync.

```json
{
  "schema": "musika-sync/1",
  "device_id": "dev_9f2c4a1b7e6d0358",
  "manifest_generated_at": "2026-01-01T00:00:00Z",
  "installed": [
    {
      "sha256": "215fc49033e779e89947e285a722480a5329c3fdadfded54da597868f46fe871",
      "size": 3137111,
      "verified_at": 1760001400.0
    }
  ],
  "storage": {
    "used_bytes": 3137111,
    "free_bytes": 24000000000,
    "total_bytes": 128000000000
  }
}
```

| Field | Type | Notes |
|---|---|---|
| `manifest_generated_at` | string | the manifest this state reflects; optional on first contact |
| `installed` | array | one entry per complete, checksum-verified file |
| `installed[].size` | integer | bytes on disk |
| `installed[].verified_at` | number | Unix seconds of the last successful checksum |
| `storage.*` | integer | bytes; `null` when the platform cannot report it |

Response `200`:

```json
{"schema": "musika-sync/1", "accepted": 1, "removed": 0, "bytes": 3137111}
```

The desktop uses this for the storage bar and the "what will be removed"
preview. A hash present locally but absent from the manifest is a removal
candidate; the desktop only shows it and the phone deletes only inside its
app-managed `Musika/` folder, after a complete manifest transfer.

Limits: at most 20,000 installed entries per request.

---

## 10. Error codes

Every error response is JSON:

```json
{"error": "stale_timestamp", "message": "Timestamp outside the allowed window"}
```

| `error` | HTTP | Meaning |
|---|---|---|
| `bad_request` | 400 | malformed JSON, missing field, bad hash, bad range syntax |
| `unknown_device` | 401 | device id absent, revoked or never paired |
| `bad_signature` | 401 | HMAC mismatch |
| `stale_timestamp` | 401 | outside ±300 s |
| `replayed_nonce` | 401 | nonce already used inside the window |
| `forbidden` | 403 | device may not access this track/device scope |
| `not_found` | 404 | unknown or unselected hash, unknown path |
| `conflict` | 409 | pairing already in progress with another code |
| `expired_pair_code` | 410 | code unknown, used or expired |
| `payload_too_large` | 413 | body exceeds the documented limit |
| `unsupported_media_type` | 415 | non-JSON body on a JSON endpoint |
| `range_not_satisfiable` | 416 | invalid, multiple or out-of-bounds range |
| `too_many_requests` | 429 | pairing or auth rate limit |
| `server_error` | 500 | unexpected failure; details stay in the desktop log |
| `cancelled` | 503 | sync cancelled on the desktop or shutting down |

Clients treat `401` as "stop and re-pair", `404` as "skip this object", `416`
as "restart this file from byte 0", and `429`/`503` as "retry with backoff".

---

## 11. Security notes

- **LAN only.** The server binds `0.0.0.0` on a random port and runs only while
  the desktop app is open. It must never be port-forwarded, exposed via a
  tunnel, or run on a public network. The pairing UI says this in plain words.
- **HTTP, not HTTPS, in 1.6.** Traffic is readable by anyone on the same
  network. This is acceptable only on a trusted home network. TLS is a later
  hardening step and must not be claimed as present.
- **The secret is the long-term credential, and the desktop keeps only its
  derivation.** It is sent exactly once, in the pairing response, and never
  appears in a URL, query string, manifest, state payload, log line or crash
  report. The phone stores it in Keystore-backed storage. The desktop stores
  only `sha256(secret.encode("utf-8")).hexdigest()` in
  `sync_devices.token_hash`, which is enough to verify (and, being symmetric,
  to sign) requests but cannot be turned back into the raw secret.
- **Timestamps bound replay** to ±5 minutes; **nonces bound it further** to a
  single use inside a 10-minute window. Both checks are mandatory.
- **Constant-time comparison** (`hmac.compare_digest`) for signatures and
  checksums. Never compare with `==`.
- **No secrets in logs.** Paths and device ids are fine; bodies, signatures,
  nonces and the pair code are not. Access logs record method, path, status and
  bytes only.
- **Checksums are integrity, not authenticity.** The HMAC authenticates the
  request; the SHA-256 confirms the downloaded bytes match the manifest. Both
  are required before a phone copy replaces an old one.
- **Deletion is confined.** The phone deletes only inside
  `getExternalFilesDir(DIRECTORY_MUSIC)/Musika/`, only after a complete manifest,
  and never touches files it did not write.
- **Rate limits.** Five failed pair attempts per minute per source IP, and the
  server drops connections that exceed 20 unauthenticated requests per minute.
- **Revocation.** Removing a device deletes its row; in-flight requests fail at
  the next signature check. The phone sees `unknown_device` and offers re-pair.

---

## 12. Versioning

- The string `musika-sync/1` is a hard version. Any change to the canonical
  string, header names, manifest required fields or status semantics requires
  `musika-sync/2`.
- Additive optional manifest fields and new endpoints are allowed inside
  version 1; clients must ignore unknown fields.
- `/v1/ping` advertises `schema`; a client that sees an unknown schema stops
  and asks the user to update.
