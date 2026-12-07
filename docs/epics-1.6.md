# Musika 1.6 — Epics and tickets (Mobile + device sync)

Execution companion to `plan-1.6.md`. File ownership is exclusive inside a
wave; tickets must not edit files outside their list. 1.6 is judged on a fluid
phone app, a sync that never loses a file, and an unchanged desktop player.

- Base: **1.4** (commit `Release 1.4` before W0; if 1.5 lands first, rebase)
- Target: **1.6**
- Tests at baseline: 1.4 suite
- Repository: `/home/rob/Desktop/Musika`
- Plan: `docs/plan-1.6.md`

---

## 1. Decisions

| # | Decision |
|---|---|
| D1 | Android = Kotlin + Compose + Material 3 + Media3 + Room. |
| D2 | Wi-Fi local HTTP sync, QR pairing; no cloud/USB requirement. |
| D3 | Desktop authoritative for files/playlists; smart playlists materialised. |
| D4 | Ratings/favourites/play counts/last-played are two-way with LWW timestamps. |
| D5 | No transcoding; originals only. |
| D6 | App-managed phone storage; no MediaStore/broad permission. |
| D7 | Deletion mirrors on phone only; desktop never loses audio. |
| D8 | One-time QR pairing + per-device HMAC; local network only. |
| D9 | No streaming/cloud/iOS/Android Auto/scrobbling in 1.6. |
| D10 | Performance budgets are gates, not wishes. |

---

## 2. Frozen contracts

### C1 — Desktop sync tables and methods (`src/musika/db.py`)

Tables exactly as `plan-1.6.md` §6.2:

- `sync_devices`, `sync_profiles`, `sync_hashes`, `sync_reports`, `sync_runs`
- additive `curation_updated_at` on `tracks`, `albums`, `artists`

Public methods:

```python
def create_sync_device(self, name: str, token_hash: str) -> str
def sync_devices(self) -> list[dict]
def sync_device(self, device_id: str) -> Optional[dict]
def update_sync_device(self, device_id: str, **fields) -> None
def delete_sync_device(self, device_id: str) -> None
def set_sync_selection(self, device_id: str, selection: dict) -> None
def sync_selection(self, device_id: str) -> dict
def save_sync_report(self, device_id: str, reports: Sequence[dict]) -> int
def sync_report(self, device_id: str) -> list[dict]
def record_sync_run(self, device_id: str, status: str, *, bytes_sent=0,
                    tracks=0, error="") -> int
def sync_hashes(self) -> dict[str, tuple[int, int, str]]
def set_sync_hash(self, path: str, mtime_ns: int, size: int, sha256: str) -> None
```

Rules:

- All methods lock/commit like the rest of `Database`.
- Device ids are 128-bit random hex; secrets are never stored, only a hash.
- `save_sync_report` upserts per `(device_id, track_id)` and never lowers the
  desktop play count; `last_played` takes the newer timestamp.
- Curation setters (`set_track_rating`, `set_track_favorite`,
  `set_album_rating`, `set_album_favorite`, `set_artist_favorite`) write the
  current `time.time()` into the matching `curation_updated_at`.
- Migrations are additive; no rescan required. Existing rows start at `0`.

Tests: device CRUD, selection round-trip, report merge, hash cache, timestamps,
migrations against an old-schema DB.

### C2 — Hash cache (`src/musika/sync/hashes.py`, new)

```python
def sha256_file(path, chunk_size=1024 * 1024) -> str
def hash_for_track(db, path) -> str
```

- `mtime_ns` + `size` are the cache key; re-hash only when either changes.
- Never read the whole file into memory.
- Resolve symlinks and refuse non-regular files.
- Cancellation via a `threading.Event`; a cancelled hash raises
  `SyncCancelled` and stores nothing.

Tests: deterministic digest, cache reuse, invalidation, cancellation, missing
file.

### C3 — Selection and manifest (`src/musika/sync/selection.py`,
`manifest.py`, new)

```python
@dataclass(frozen=True)
class Selection:
    all_tracks: bool = False
    playlist_ids: tuple[int, ...] = ()
    album_ids: tuple[int, ...] = ()
    artist_ids: tuple[int, ...] = ()

def select_tracks(db, selection: Selection) -> list[Track]
def storage_estimate(tracks) -> dict

def build_manifest(db, device_id: str, selection: Selection, *,
                   include_art=True, include_lyrics=True,
                   cancel: threading.Event | None = None) -> dict
```

- Union of selected sources, deduplicated by track id.
- Smart playlists are evaluated once and stored as static playlists in the
  manifest.
- Exclude streams, radio, missing files and unsupported/zero-size files; report
  exclusions.
- Manifest schema `musika-sync/1` exactly as `plan-1.6.md` §6.3.
- Artwork comes from the album `art_path`; lyrics from `lyrics.load_lyrics` or
  `lrclib.load_cache`; both optional.
- `path` is a safe relative display path, never an absolute desktop path.
- `storage_estimate` returns `files`, `bytes`, `missing`, `duplicates`.

Tests: all/playlist/album/artist unions, smart snapshot, exclusions, deterministic
manifest, art/lyrics, cancellation.

### C4 — Pairing and server (`src/musika/sync/pairing.py`, `server.py`, new)

Pairing:

```python
@dataclass
class PairCode:
    code: str
    expires_at: float
    payload: dict          # {"v":1,"url":...,"code":...,"name":...}

def new_pair_code(host: str, port: int) -> PairCode
def redeem_pair_code(db, code: str, device_info: dict) -> dict  # device_id, secret
```

Server:

```python
class SyncServer:
    def __init__(self, db, config) -> None
    def start(self, host="0.0.0.0", port=0) -> tuple[str, int]
    def stop(self) -> None
    @property
    def running(self) -> bool
```

- `ThreadingHTTPServer`, random port, streams files with `Range`
  (`206 Partial Content`), `ETag = sha256`.
- One-time codes expire in 120 s and cannot be replayed.
- HMAC headers exactly as `plan-1.6.md` §6.3; reject stale timestamps and
  replayed nonces.
- `POST /v1/report` and `/v1/state` validate device ownership.
- No secret or full request body in logs.
- Server is off by default; starts only from the Devices UI/Preferences and
  stops on app quit.

Tests: pairing, expiry, replay rejection, bad signature, manifest auth, range
requests, cancellation, unknown device.

### C5 — Sync manager (`src/musika/sync/manager.py`, `merge.py`, new)

```python
class SyncManager:
    def plan(self, device_id: str) -> dict          # add/remove/noop/conflict
    def run(self, device_id: str, *, cancel=None, progress=None) -> dict
    def last_run(self, device_id: str) -> dict | None

def apply_report(db, device_id: str, reports: list[dict]) -> dict
```

- Plan compares manifest hashes to the last phone state/report.
- `run` writes a `sync_runs` row, streams the manifest, and never blocks the
  main loop.
- Progress is a plain callback, not a GTK call; the UI marshals to the main
  loop.
- On failure/cancel, the run is marked and the phone keeps its previous good
  files.
- `apply_report` uses `curation_updated_at` LWW for rating/favourite and max
  play count; returns matched/conflicted/skipped counts.

Tests: add-only, changed hash, remove, cancel, failed run, LWW both directions.

### C6 — Desktop Devices UI (`src/musika/views/devices.py`,
`widgets/pair_device.py`, `widgets/sync_progress.py`, new; `window.py`)

- Sidebar “Devices” after Playlists.
- Device card with name, storage bar, last sync, connection state.
- Pair card with QR (SVG/PNG generated locally) and fallback URL.
- Selection controls: entire library / playlists / albums / artists; lyrics and
  artwork switches; remove-missing switch.
- Sync now, cancel, progress (`files`, bytes, current file), result summary.
- Auto-sync when connected (opt-in) and last-sync timestamp.
- Remove device with confirmation; no desktop deletion.
- Preferences → Library **Sync** group: port/server status, start-on-launch.
- All network/IO on workers; no `time.sleep` or HTTP on the GTK loop.

Tests: view construction with fake DB, selection toggles persistence, progress
labels, no-device empty state; `window.py` route/action; py_compile.

### C7 — Android project (`mobile/`, new)

Gradle project contract:

- Kotlin 2.x, AGP, Compose BOM, Material 3, Navigation Compose, Coil, Paging 3,
  Room, DataStore, Media3, OkHttp, ZXing Android Embedded.
- `applicationId = "io.github.musika.mobile"`, `minSdk 26`, `targetSdk 36`,
  `compileSdk 36`, JDK 17.
- `assembleDebug` produces an installable APK on a machine with Android SDK.
- Release signing from `MUSIKA_KEYSTORE`, `MUSIKA_KEY_ALIAS`,
  `MUSIKA_KEYSTORE_PASSWORD`, `MUSIKA_KEY_PASSWORD`; never commit a keystore.
- App-managed storage under
  `getExternalFilesDir(Environment.DIRECTORY_MUSIC)/Musika/`.

### C8 — Android data and playback (`mobile/.../data`, `playback`, new)

Room entities at minimum:

- `TrackEntity(hash PRIMARY KEY, desktop_id, title, artist, album,
  album_artist, track_no, disc_no, year, genre, duration, path,
  art_path, lyrics, rating, favorite, play_count, last_played,
  curation_updated_at)`
- `AlbumEntity`, `ArtistEntity`, `PlaylistEntity`, `PlaylistTrackEntity`,
  `SyncStateEntity`.

DAOs/repository:

- Paged tracks/albums/artists, album/artist detail, playlists.
- Reconcile files present in `Musika/` on launch; drop missing rows.
- Ratings/favourites/play counts update local timestamps.
- Search across songs/albums/artists/playlists.

Playback:

- `MediaSessionService` + ExoPlayer; queue, shuffle/repeat, seek, audio focus,
  noisy/Bluetooth, notification and lock screen.
- Artwork via Coil; lyrics view for synced LRC.
- Mini player + full Now Playing; no autoplay at launch.

Tests: Room migrations/queries, repository reconcile, playback service
instrumented smoke, Compose screen tests.

### C9 — Android UI (`mobile/.../ui`, `design`, new)

- Single activity, Navigation Compose; bottom navigation Library/Search/
  Playlists/Sync.
- Material 3 theme with dynamic colour, edge-to-edge, light/dark.
- Album grid, artist list, song list with Paging 3, search, playlists.
- Album/artist detail with artwork header and play/shuffle.
- Now Playing with shared-element cover, blurred/toned backdrop, seek, queue
  sheet, rating/favourite, lyrics.
- Pair/Sync screen with QR scanner, manual URL fallback, storage, progress,
  cancel and last-sync.
- Predictive back, spring transitions, haptics, reduced motion; no web views.

Tests: Compose navigation/state tests; 60 fps list smoke; screenshot review on a
phone/emulator.

### C10 — Android sync client (`mobile/.../sync`, new)

- Pair by scanning the QR `musika://pair?...`; manual URL/code fallback.
- Persist device id/secret in encrypted storage (Android Keystore or
  DataStore + Keystore-wrapped key).
- Pull manifest with HMAC headers; verify schema.
- Download files with `Range` resume into `.part`, verify SHA-256, atomically
  move into `Musika/`; never overwrite a verified file with a partial one.
- Insert Room rows per batch; artwork cache by hash; lyrics inline.
- Delete phone copies absent from the manifest only after a complete transfer
  and user confirmation; keep a `.trash` copy for 7 days.
- Report play counts/ratings/favourites/installed state back.
- Foreground `SyncService` with notification, pause/cancel; no main-thread IO.

Tests: manifest parser, HMAC, resume, checksum mismatch, deletion safety,
foreground notification, E2E against the desktop test server.

### C11 — Curation merge (`merge.py` desktop, Android `SyncState`)

- Ratings/favourites: newer `curation_updated_at` wins; ties keep desktop.
- Play counts: desktop takes `max(desktop, phone)`; last-played takes the newer
  timestamp.
- Playlists are desktop-only in 1.6; phone playlist edits never report.
- Conflicts are reported, not silently dropped.
- The phone keeps a local pending report when offline; it is sent on the next
  sync.

Tests: newer phone rating, newer desktop rating, play count max, conflict
report, offline pending report.

### C12 — Build, APK and QA

- `mobile/gradlew assembleDebug` and `assembleRelease` documented.
- Release APK at `mobile/app/build/outputs/apk/release/`.
- CI job (or local script) builds the debug APK artifact; release signing only
  when secrets are present.
- Desktop full suite; Android unit + instrumented tests; emulator E2E; physical
  phone smoke; 2 GB interrupted sync; 200-track and 500-track runs.
- `README` + `AGENTS` + version **1.6** + manual test matrix before release.

---

## 3. Waves

| Wave | Tickets | Gate |
|---|---|---|
| W0 | T0.1–T0.2 | Protocol harness + Android skeleton APK |
| W1 | T1.1–T1.4 | Desktop core tests + curl sync |
| W2 | T2.1–T2.4 | GTK Devices/pair/sync flow |
| W3 | T3.1–T3.5 | APK browses/plays local synced fixture |
| W4 | T4.1–T4.4 | 200-track phone E2E |
| W5 | T5.1–T5.4 | Curation + 2 GB interrupted sync + signed APK |
| W6 | T6.1–T6.2 | Acceptance matrix + release |

---

## 4. W0 — Spike and contracts

### T0.1 — Protocol harness

**Files:** `docs/sync-protocol.md` (new), `tests/sync_harness.py` (new),
`tests/test_sync_protocol.py` (new)
**Depends:** plan §6.3.

- Write the exact wire format: pair payload, HMAC canonical string, manifest
  example, range/ETag rules, report/state JSON.
- Build a pure-Python harness that starts a fake manifest object and verifies
  signatures/checksums, without the GTK app.
- Prove a 10-file fixture can be described and verified.
- No server/UI yet.

### T0.2 — Android toolchain proof

**Files:** `mobile/` skeleton only (`settings.gradle.kts`, `build.gradle.kts`,
`app/build.gradle.kts`, `MainActivity.kt`, manifest, Compose theme).
**Depends:** T0.1.

- Minimum Compose screen that renders a local album-art test card.
- `assembleDebug` must produce an APK.
- Verify JDK/SDK requirements and record the exact Android SDK/AGP versions.
- No sync code.

Verify:
```bash
cd mobile && ./gradlew :app:assembleDebug
ls app/build/outputs/apk/debug/
```

---

## 5. W1 — Desktop sync core

### T1.1 — Sync database

**Files:** `src/musika/db.py`, `tests/test_db.py`
**Depends:** C1.

Implement tables, migrations, device/profile/run/hash/report methods and
curation timestamps. Existing DBs upgrade in place without a rescan. Tests:
device CRUD, selection, report merge, hash cache, timestamps, old-schema
migration.

### T1.2 — Hash cache, selection and manifest

**Files:** `src/musika/sync/__init__.py`, `hashes.py`, `selection.py`,
`manifest.py`, `tests/test_sync_selection.py`, `tests/test_sync_manifest.py`
**Depends:** C2/C3, T1.1.

Implement SHA-256 streaming/cache, selection union, smart snapshots, exclusions,
art/lyrics payload, storage estimate and deterministic manifest. Tests per
contract.

### T1.3 — Pairing and local server

**Files:** `src/musika/sync/pairing.py`, `server.py`,
`tests/test_sync_server.py`
**Depends:** C4, T1.1/T1.2.

One-time codes, HMAC, threading HTTP server, manifest/range/art/state/report
endpoints, auth failures, cancellation. Use temp ports and an ephemeral test
secret; never touch real network interfaces in tests.

### T1.4 — Sync manager and curation merge

**Files:** `src/musika/sync/manager.py`, `merge.py`,
`tests/test_sync_manager.py`, `tests/test_sync_merge.py`
**Depends:** C5, T1.1–T1.3.

Plan/diff, run records, progress callbacks, cancel/failure, LWW merge, play
count max, conflict reporting. No UI imports.

Gate W1: full desktop suite and a curl/harness session that pairs, fetches a
manifest and downloads a ranged file.

---

## 6. W2 — Desktop Devices UI

### T2.1 — Devices page and navigation

**Files:** `src/musika/views/devices.py`, `src/musika/window.py`
**Depends:** T1.1, T1.4.

Sidebar entry, empty/pair state, device card, storage bar, selection toggles,
sync button/progress/status, remove device. Add `window.open_devices()` and
main-menu entry. Keep all sync calls on workers.

### T2.2 — Pairing dialog and QR

**Files:** `src/musika/widgets/pair_device.py`, `data/style.css`
**Depends:** T1.3, T2.1.

QR payload display, expiry countdown, fallback URL, copy button, clear error
when the port is closed. Use a pure-Python QR renderer (add the smallest
dependency that returns PNG/SVG); no browser.

### T2.3 — Sync progress and selection persistence

**Files:** `src/musika/widgets/sync_progress.py`, `src/musika/views/devices.py`
**Depends:** T2.1.

Determinate progress, bytes/files, current file, cancel; save selection/flags
to `sync_profiles`; show storage estimate and last-sync report.

### T2.4 — Sync preferences and server lifecycle

**Files:** `src/musika/widgets/preferences.py`, `src/musika/window.py`
**Depends:** T2.1, T2.2.

Preferences → Library **Sync** group: server status, port, start-on-launch,
“allow new pairing”. Stop server on app quit. No audio writes.

Gate W2: pair from the GTK app, toggle selection, sync a fixture, see progress
and the completion report.

---

## 7. W3 — Android foundation

### T3.1 — Gradle project, build and CI

**Files:** `mobile/**` build files, `mobile/README.md`,
`.github/workflows/android.yml` (or `scripts/build-android.sh`)
**Depends:** T0.2.

Pinned versions, debug APK, release signing env, artifact upload. No secrets in
the repo.

### T3.2 — Compose design system and shell

**Files:** `mobile/.../ui/theme/**`, `design/**`, `MainActivity.kt`,
navigation.
**Depends:** T3.1.

Material 3 tokens, typography, dynamic colour, edge-to-edge, bottom nav,
mini-player slot, predictive back, motion primitives.

### T3.3 — Room, storage and library import

**Files:** `mobile/.../data/**`, `mobile/.../MusikaApp.kt`
**Depends:** T3.1.

Entities/DAOs/repository, app-managed `Musika/` folder, reconcile on launch,
paged queries, search, local ratings/favourites/play counts.

### T3.4 — Media3 playback

**Files:** `mobile/.../playback/**`, manifest service/notification.
**Depends:** T3.3.

MediaSessionService, queue, shuffle/repeat, seek, audio focus, noisy/Bluetooth,
gapless where possible, artwork metadata.

### T3.5 — Library and now-playing screens

**Files:** `mobile/.../ui/library/**`, `ui/nowplaying/**`,
`ui/components/**`
**Depends:** T3.2–T3.4.

Album grid, artist/song lists, album/artist detail, search, playlists, mini
player, full Now Playing, queue sheet, lyrics, empty states.

Gate W3: debug APK browses a fixture library and plays local audio offline with
lock-screen controls.

---

## 8. W4 — Android sync client

### T4.1 — Pairing and authenticated HTTP

**Files:** `mobile/.../sync/Pairing.kt`, `SyncClient.kt`,
`SecureStore.kt`
**Depends:** T1.3, T3.1.

QR scanner (ZXing), manual URL/code, HMAC signing, device secret in Keystore,
error states.

### T4.2 — Manifest apply and resumable downloads

**Files:** `mobile/.../sync/Manifest.kt`, `Downloader.kt`,
`SyncRepository.kt`
**Depends:** T4.1, T3.3.

Verify schema; diff hashes; `.part` + Range; SHA-256 check; atomic rename; Room
batch insert; free-space check; cancellation.

### T4.3 — Playlists, art and lyrics

**Files:** `mobile/.../sync/ApplyContent.kt`, `data/ArtworkStore.kt`
**Depends:** T4.2.

Materialised playlists, artwork by hash, lyrics text; no network image fetch.

### T4.4 — Sync screen and foreground service

**Files:** `mobile/.../sync/SyncService.kt`, `ui/sync/**`,
notification resources.
**Depends:** T4.1–T4.3.

Device card, sync now, progress, cancel, foreground notification, storage,
last-sync report; no blocking work in the activity.

Gate W4: phone pairs with the desktop, downloads 200 tracks, kills the app
mid-file, resumes, verifies and plays.

---

## 9. W5 — Curation, deletion and release build

### T5.1 — Report and merge curation

**Files:** `mobile/.../sync/Report.kt`, `src/musika/sync/merge.py` (integration
hook in manager), tests.
**Depends:** T4.4, T1.4.

Phone reports play counts/last-played/ratings/favourites; desktop applies LWW;
conflicts reported. Offline pending report survives restart.

### T5.2 — Merge-safe deletion and storage

**Files:** `mobile/.../sync/ApplyContent.kt`, `src/musika/sync/manager.py`
**Depends:** T4.4.

Delete only app-managed files absent from a complete manifest; keep `.trash`
for 7 days; confirm over a threshold; desktop never deletes. Storage bar uses
reported state.

### T5.3 — Performance and battery gate

**Files:** `mobile/**` performance config, `docs/performance-1.6.md`,
desktop tests if needed.
**Depends:** T3.5, T4.4.

Compose baseline profile, R8, Paging/Coil checks, cold-start/scroll benchmarks,
sync 2 GB with interruption, desktop UI responsiveness. Fix only regressions.

### T5.4 — APK signing and release build

**Files:** `mobile/app/build.gradle.kts`, `docs/build-android.md`,
CI workflow.
**Depends:** T3.1, T5.3.

VersionCode/versionName 1.6, release signing from env, APK artifact, checksum,
install instructions.

Gate W5: 2 GB/500-track interrupted sync, curation round-trip, signed APK.

---

## 10. W6 — Release QA

### T6.1 — Integration QA

**Files:** tests/docs only; fix regressions in owned areas as needed.
**Depends:** W5.

Matrix:
- desktop → Android pair/QR failure/expiry;
- full vs selected sync; changed hash; deselect/delete; storage full;
- cancel/resume at several points; checksum mismatch;
- ratings/favourites/play counts both directions; smart snapshot;
- art/lyrics; background/lock screen/Bluetooth;
- 9k-track library / 2 GB run; desktop responsiveness;
- signed APK install on API 26 and latest;
- no desktop audio deletion.

### T6.2 — Version, docs and release APK

**Files:** `README.md`, `AGENTS.md`, `pyproject.toml`,
`src/musika/__init__.py`, `mobile/README.md`, `docs/**`.
**Depends:** T6.1.

- `APP_VERSION = "1.6"`, pyproject 1.6, Android versionName 1.6/versionCode.
- README: “New in V1.6”, mobile screenshots, sync setup, APK location.
- AGENTS: sync protocol, hashes, device tables, security rules, mobile build.
- Signed APK and checksum; do not commit keystores or APK binaries unless the
  repo policy says otherwise.
- Commit `Release 1.6: Musika Mobile and device sync`; push only if Rob asks.

---

## 11. Acceptance mapping

| Criterion | Tickets |
|---|---|
| Android library/playback/design | T3.1–T3.5 |
| QR pairing + secure local sync | T1.3, T2.2, T4.1 |
| Incremental/resumable transfer | T1.2, T4.2 |
| Selection/storage/deletion safety | T2.3, T4.2, T5.2 |
| Curation round-trip | T1.4, T5.1 |
| Desktop responsiveness | T1.3/T1.4, T2.3, T5.3 |
| APK build/signing | T3.1, T5.4 |
| Docs/version | T6.2 |

---

## 12. Risks

- **Hashing cost**: selected-only, mtime/size cache, chunked, cancellable.
- **Phone storage**: app-managed folder, free-space preflight, `.part` files,
  atomic verify.
- **Deletion**: only after complete manifest, confirmation above threshold,
  `.trash` retention; never desktop.
- **Curation conflicts**: `curation_updated_at` LWW and explicit report.
- **Wi-Fi access**: QR carries current host/port; fallback URL; no cloud.
- **Plain HTTP**: HMAC/one-time pairing; local-only warning; TLS follow-up.
- **Compose jank**: Paging 3, Coil, baseline profiles, no eager full-library
  decoration.
- **Android build secrets**: env-only keystore, never committed.
- **Base**: commit 1.4 first; rebase if 1.5 lands.
