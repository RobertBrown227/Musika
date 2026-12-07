# Musika 1.6 — Musika Mobile and device sync

Status: planning
Target version: **1.6**
Repository: `/home/rob/Desktop/Musika`
Base: **1.4** (Musika-Alpha; commit `Release 1.4` before the 1.6 branch)
Depends on: `plan-1.3.md`, `epics-1.3.md`, `AGENTS.md`, `README.md`
Companion: `epics-1.6.md`

> 1.5 is assumed to be an unrelated release. If one lands first, rebase 1.6
> onto it before W0; nothing here depends on 1.5.

1.6 takes the library off the laptop. It adds a **native Android app** and an
**iTunes/iPod-style sync relationship** between the desktop and the phone.
Nothing leaves the local network: no account, no cloud, no telemetry, no
streaming service.

The release is judged on three things:

- the Android app feels fast and native, not like a web wrapper;
- sync is incremental, resumable and refuses to lose a file;
- the desktop app stays responsive while a multi-gigabyte sync runs.

---

## 1. Mission

1. **Musika Mobile** — a beautiful, fluid Android player for synced local
   music, with albums, artists, songs, playlists, search, artwork, lyrics and
   background playback.
2. **Device sync** — pair a phone with the desktop once, choose what it should
   carry, and press Sync. Only changes move; interrupted transfers resume.
3. **Curation follows the music** — playlists, ratings and favourites reach the
   phone; phone play counts, last-played times and rating/favourite changes come
   back on the next sync.
4. **Keep the desktop player** — no removal of existing GTK features, no
   regression in the 1.4 performance profile.
5. **Ship an APK** — signed, versioned and installable without a store account.

---

## 2. Current state and gaps

### Desktop

- GTK4/libadwaita/Python player with SQLite at `~/.local/share/musika/library.db`.
- Library rows, playlists, smart playlists, ratings, favourites, history,
  artwork and lyrics are local.
- No device model, no file hashes, no HTTP server, no sync protocol, no QR
  pairing.
- Playback and covers are already asynchronous; sync must follow the same rule.

### Mobile

- There is no `mobile/` project, no Gradle build, no Android package and no APK.
- The phone has no database schema, no artwork cache and no sync client.

### What is already good

- `Database` is SQLite/WAL and already handles paths, albums, artists,
  playlists, ratings, favourites, history and smart rules.
- `Track`, `Album`, `Artist` and `Playlist` are stable data shapes.
- Cover caches and the LRCLIB lyrics cache can feed a sync manifest.
- The desktop app already has a clear page/navigation pattern for a Devices
  surface.

---

## 3. Decisions

| # | Decision |
|---|---|
| D1 | **Android is native Kotlin + Jetpack Compose + Material 3 + Media3/ExoPlayer + Room.** A separate `mobile/` Gradle project; no Python runtime on the phone. |
| D2 | **Wi-Fi is the sync transport.** The desktop hosts a small local HTTP server; the phone pairs by QR or manual URL. No cloud and no USB/MTP requirement. |
| D3 | **Desktop is authoritative for library files, playlists and smart playlists.** The phone mirrors the selected content. Smart playlists are materialised as snapshots for 1.6. |
| D4 | **Curation is two-way for ratings, favourites, play counts and last-played**, with last-write-wins timestamps. Phone playlist editing is not synced in 1.6. |
| D5 | **No transcoding in 1.6.** Original MP3/FLAC/M4A/OGG/Opus files are copied; storage selection is how the user controls size. |
| D6 | **Phone storage is app-managed** under `Android/data/io.github.musika.mobile/files/Musika`; no broad storage permission. Files are not written into shared MediaStore in 1.6. |
| D7 | **Deletion only mirrors on the phone.** Removing a selection removes the phone copy after confirmation; the desktop library is never deleted. |
| D8 | **Local network only, HMAC-authenticated.** One-time QR pairing code; per-device secret; no token or secret in URLs after pairing. |
| D9 | **No cloud sync, iOS, streaming, scrobbling, Android Auto or podcast/radio sync in 1.6.** |
| D10 | **Performance budgets are release gates**, not aspirations: no sync work on the GTK main loop, Android cold start under 2 s on a mid-range device, 60 fps lists (120 Hz where available), and a 2 GB sync that survives interruption. |

### Confirmed before W0 (2026-12-03)

All four defaults are confirmed and locked for 1.6:

- Wi-Fi/QR rather than USB/ADB.
- Two-way ratings/favourites/play counts rather than desktop-only curation.
- App-managed phone storage rather than MediaStore.
- Original files rather than an optional lossy transcode.

Toolchain decision: the Android JDK 21 and command-line SDK are installed
locally under `~/opt/jdk-21` and `~/Android/Sdk`; the APK gates are built and
verified on this machine. `scripts/android-env.sh` documents the environment.

---

## 4. Desktop UX — Devices

Add **Devices** to the sidebar, after Playlists and before Library Health.
It is the iTunes/iPod surface: a device is a first-class thing, not a settings
checkbox.

```
Devices
┌────────────────────────────────────────────────────────────┐
│  📱  Rob’s Pixel 8                         ● Connected      │
│      128 GB · 41.2 GB free          Last sync: 2 min ago   │
│      [=========-------------------------] 23.4 GB music    │
│                                                            │
│  [ Sync now ]   [ Sync automatically when connected ]      │
│                                                            │
│  What to sync                                              │
│  (•) Entire library                                        │
│  ( ) Selected playlists, albums and artists                │
│      ▸ Playlists      [x] Evening  [x] Sunday drive …      │
│      ▸ Albums         [x] By the Way  [ ] …                │
│      ▸ Artists        [x] Red Hot Chili Peppers …          │
│                                                            │
│  Include lyrics  [x]      Include artwork  [x]             │
│  Remove phone copies no longer selected  [x]               │
└────────────────────────────────────────────────────────────┘
```

- If no device is paired, show a **Pair a phone** card with a QR code and a
  short `http://<ip>:<port>` fallback. QR payload includes a one-time code.
- Pairing takes under 30 seconds and needs no typing on the phone.
- A phone in the middle of a sync cannot be removed until the transfer cancels.
- Sync progress is a determinate bar with `n of m files`, bytes, current file,
  pause/cancel and a clear success/failure report.
- The desktop never blocks; the server runs on a worker and streams files in
  chunks.
- **Safe removal**: a “Remove phone” action uninstalls the device record and
  leaves the desktop untouched.
- If the phone is offline, the card shows “Last synced …” and disabled Sync.
- Preferences → Library gains a **Sync** group for the port/firewall hint and
  “start server on launch” (default off until a device exists).

### First-run sync flow

1. Desktop: Devices → Pair a phone → QR code appears.
2. Android: Musika → Pair → scan QR.
3. Android sends its name/model/storage to the desktop.
4. Desktop shows the phone and the selection screen.
5. User chooses entire library or selected content, presses **Sync now**.
6. Phone downloads, verifies and reports state; desktop shows completion and
   updates the storage bar.

---

## 5. Android UX — Musika Mobile

The app is a single-activity Compose app with a persistent mini player and a
full-screen Now Playing route.

```
┌ Library ──────────────────────────────────────────────┐
│  Musika                         [search]   [sync]     │
│  Recently added / albums / artists / songs             │
│  [Albums] [Artists] [Songs] [Playlists]                │
│  ┌────┐ ┌────┐ ┌────┐                                  │
│  │art │ │art │ │art │   large 2-column album grid      │
│  └────┘ └────┘ └────┘                                  │
│  ── mini player: art · title · artist · play ────────  │
└───────────────────────────────────────────────────────┘
```

Screens:

- **Library** — albums, artists, songs, playlists, recently added; paged lists.
- **Album / Artist** — large art header, track list, play/shuffle, favourite.
- **Search** — songs, albums, artists, playlists; local only.
- **Playlists** — synced playlists in order; smart playlists appear as
  snapshots.
- **Now Playing** — full-bleed art, blurred/toned backdrop, title/artist,
  seek, transport, queue sheet, rating/favourite, lyrics.
- **Sync** — paired desktop card, storage use, last sync, “Sync now”, progress
  and cancel; foreground notification while syncing.
- **Settings** — theme/dynamic colour, storage, about, re-pair.

Design rules:

- Material 3 Expressive, edge-to-edge, dynamic colour, light/dark.
- 120 Hz-friendly transitions: shared-element album art, spring-based
  now-playing expansion, predictive back, no web views.
- Large art, generous spacing, one clear accent, no fake editorial cards.
- Haptics on play/favourite/sync start; reduced-motion respected.
- Paging 3 for 9k tracks; Coil for artwork; no full-library eager decode.
- Offline by definition; no account screen, no onboarding carousel beyond the
  single pairing step.

Playback:

- Media3/ExoPlayer in a `MediaSessionService`.
- Background playback, notification, lock-screen controls, Bluetooth/headset
  and audio focus.
- Gapless where the codec supports it; queue and shuffle/repeat.
- Local artwork and synced lyrics; no network playback.

---

## 6. Architecture

### 6.1 Desktop sync package

New package `src/musika/sync/`:

```text
sync/
  __init__.py
  protocol.py      # schema constants, manifest/state/report dataclasses
  hashes.py        # SHA-256 with a path+mtime+size cache
  selection.py     # all / playlists / albums / artists -> track set
  manifest.py      # selection + DB + art/lyrics -> musika-sync/1 payload
  server.py        # ThreadingHTTPServer, auth, ranged file streaming
  pairing.py       # one-time QR payload and device-secret issuance
  manager.py       # device profiles, run state, diff, cancellation
  merge.py         # phone reports -> curation timestamps/LWW
```

New UI:

```text
views/devices.py             # sidebar page, device card, selection, progress
widgets/pair_device.py       # QR + fallback URL dialog
widgets/sync_progress.py     # determinate transfer widget
```

`window.py` gains a `devices` view, nav item, `open_devices()` and a main-menu
entry. `db.py` owns the new tables and curation timestamp updates. No sync work
may run on the GTK main loop.

### 6.2 Desktop database additions

All additive migrations in `Database.SCHEMA`/`MIGRATIONS`:

```sql
CREATE TABLE IF NOT EXISTS sync_devices (
    id          TEXT PRIMARY KEY,          -- random stable device id
    name        TEXT NOT NULL,
    token_hash  TEXT NOT NULL,             -- HMAC secret hash, never the secret
    created_at  REAL NOT NULL,
    last_seen   REAL,
    last_sync   REAL,
    settings    TEXT NOT NULL DEFAULT '{}' -- selection/flags JSON
);

CREATE TABLE IF NOT EXISTS sync_profiles (
    device_id   TEXT PRIMARY KEY REFERENCES sync_devices(id) ON DELETE CASCADE,
    selection   TEXT NOT NULL DEFAULT '{}',
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_hashes (
    path        TEXT PRIMARY KEY,
    mtime_ns    INTEGER NOT NULL,
    size        INTEGER NOT NULL,
    sha256      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_reports (
    device_id   TEXT NOT NULL REFERENCES sync_devices(id) ON DELETE CASCADE,
    track_id    INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    play_count  INTEGER NOT NULL DEFAULT 0,
    last_played REAL,
    rating      INTEGER NOT NULL DEFAULT 0,
    favorite    INTEGER NOT NULL DEFAULT 0,
    updated_at  REAL NOT NULL,
    PRIMARY KEY (device_id, track_id)
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id          INTEGER PRIMARY KEY,
    device_id   TEXT NOT NULL REFERENCES sync_devices(id) ON DELETE CASCADE,
    started_at  REAL NOT NULL,
    finished_at REAL,
    status      TEXT NOT NULL,             -- running|ok|failed|cancelled
    bytes       INTEGER NOT NULL DEFAULT 0,
    tracks      INTEGER NOT NULL DEFAULT 0,
    error       TEXT
);
```

Curation timestamps, added to existing tables:

```sql
ALTER TABLE tracks  ADD COLUMN curation_updated_at REAL NOT NULL DEFAULT 0;
ALTER TABLE albums  ADD COLUMN curation_updated_at REAL NOT NULL DEFAULT 0;
ALTER TABLE artists ADD COLUMN curation_updated_at REAL NOT NULL DEFAULT 0;
```

`set_track_rating`, `set_track_favorite`, `set_album_rating`,
`set_album_favorite` and `set_artist_favorite` update the matching timestamp in
the same transaction. Existing rows start at `0`, which is old and therefore
loses to any phone report.

### 6.3 Sync protocol — `musika-sync/1`

Local HTTP/1.1 server, random port, bind `0.0.0.0`, only while the desktop app
is running. JSON manifest, binary files, ranged downloads, HMAC authentication.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/ping` | Server name, protocol version, pairing required |
| `POST` | `/v1/pair` | Redeem a one-time QR code, return `device_id` + secret |
| `GET` | `/v1/manifest` | Selected tracks, playlists, art/lyrics and curation |
| `GET` | `/v1/file/<sha256>` | Audio bytes, supports `Range` and `ETag` |
| `GET` | `/v1/art/<sha256>` | Album art bytes |
| `POST` | `/v1/report` | Phone play counts, last-played, ratings, favourites |
| `POST` | `/v1/state` | Installed hashes/storage state for the Devices UI |

Auth after pairing:

```text
X-Musika-Device: <device_id>
X-Musika-Timestamp: <unix seconds>
X-Musika-Nonce: <random>
X-Musika-Signature: HMAC-SHA256(secret, method + "\n" + path + "\n" + body_sha256 + "\n" + timestamp + "\n" + nonce)
```

- Pair code expires after 2 minutes and is single-use.
- Accept a timestamp within ±5 minutes; reject replayed nonces.
- No secret in a URL or log. Pairing response is the only time the secret is
  sent.
- The server rejects requests from a device that is not paired.
- HTTP on the LAN in 1.6; TLS is a later hardening step. Document that this is
  for trusted home networks and never expose the port to the internet.

Manifest shape (abridged):

```json
{
  "schema": "musika-sync/1",
  "generated_at": "2026-…",
  "device_id": "…",
  "library": {"name": "Musika", "version": "1.6"},
  "settings": {"include_lyrics": true, "include_art": true, "remove_missing": true},
  "tracks": [{
    "id": 123,
    "sha256": "…",
    "size": 12345678,
    "path": "Artist/2020 - Album/01 - Song.mp3",
    "title": "Song",
    "artist": "Artist",
    "album": "Album",
    "album_artist": "Artist",
    "track_no": 1,
    "disc_no": 1,
    "year": 2020,
    "genre": "Rock",
    "duration": 212.3,
    "rating": 4,
    "favorite": false,
    "curation_updated_at": 1760000000.0,
    "art_sha256": "…",
    "lyrics": {"synced": "[00:01.00]…", "source": "lrclib"}
  }],
  "playlists": [
    {"name": "Evening", "smart": false, "hashes": ["…", "…"]}
  ]
}
```

Rules:

- Tracks are identified by **SHA-256 of the original file**, not by path.
- A phone that has a hash does not download it again.
- A changed file gets a new hash; the old phone copy is removed only after the
  new file verifies.
- Missing files, streams and radio are excluded from the manifest and reported.
- The phone reports installed hashes; the desktop uses that for the storage bar
  and the “what will be removed” preview.
- Deletions are applied after a complete manifest transfer and only inside the
  app-managed `Musika/` folder.

### 6.4 Android architecture

New `mobile/` Gradle project:

```text
mobile/
  settings.gradle.kts
  build.gradle.kts
  gradle/libs.versions.toml
  app/
    build.gradle.kts
    src/main/AndroidManifest.xml
    src/main/java/io/github/musika/mobile/
      MusikaApp.kt
      MainActivity.kt
      data/          # Room entities/DAO, repository, storage
      sync/          # pairing QR, HTTP client, SyncService
      playback/      # MediaSessionService, ExoPlayer, queue
      ui/            # Compose screens, navigation, theme, components
      design/        # tokens, typography, motion
    src/test/        # JVM unit tests
    src/androidTest/ # Compose/instrumented tests
```

- Kotlin 2.x, Compose BOM, Material 3, Navigation Compose, Coil, Paging 3,
  Room, DataStore, Media3, OkHttp, ZXing Android Embedded.
- `minSdk 26`, `targetSdk 36`, `compileSdk 36`, JDK 17.
- App id `io.github.musika.mobile`.
- App-managed storage: `getExternalFilesDir(DIRECTORY_MUSIC)/Musika/`.
- Room is the index; files are the source of truth on disk. Reconcile on launch.
- Sync is a foreground service with a notification; it can pause/cancel and
  resumes from a `.part` file.
- Artwork is fetched by hash and cached in `cacheDir/art`; lyrics are stored in
  Room.

### 6.5 Hashing, diffs and storage

- Hash only selected tracks, in a worker, SHA-256, 1 MiB chunks.
- `sync_hashes` caches `(path, mtime_ns, size) -> sha256`; a changed mtime/size
  invalidates the entry.
- A desktop sync plan is a diff of manifest hashes vs the phone's last reported
  state: `add`, `remove`, `noop`, `conflict`.
- Storage estimate = sum of new file sizes minus removed sizes; show it before
  Sync.
- No single file is loaded into memory; stream from disk to socket.
- Android inserts into Room in a transaction per batch, not per file, and
  deletes only after all downloads verify.

### 6.6 Performance budgets

Desktop:

- Sync server and hashing never run on the GTK main loop.
- Pairing dialog opens instantly; manifest build for 2,000 tracks must not
  freeze the window.
- A 2 GB sync must keep the desktop UI responsive (<100 ms input latency).
- No unbounded in-memory manifest/file list growth; stream and batch.

Android:

- Cold start < 2 s on a mid-range API 33 device; warm < 500 ms.
- 60 fps list scrolling, 120 Hz where supported; no dropped frames during
  artwork load.
- Paging for 9k tracks; artwork thumbnails decoded off the main thread.
- Sync foreground service; no ANR; battery-safe batching.
- Release APK with R8 and Compose baseline profile.

---

## 7. Waves

| Wave | Scope | Gate |
|---|---|---|
| W0 | Protocol spike + Android toolchain proof | One file pairs and downloads |
| W1 | Desktop sync core: DB, hashes, selection, manifest, server | Desktop tests + curl E2E |
| W2 | Desktop Devices UI and pairing | Pair/toggle/sync from the GTK app |
| W3 | Android foundation: build, design system, Room, browse, playback | Signed APK plays local files |
| W4 | Android sync client: pair, manifest, resumable download, storage | 200-track E2E |
| W5 | Curation round-trip, deletion mirror, performance, APK signing | 2 GB / interrupted sync gate |
| W6 | Integration QA, docs, version 1.6, release APK | Full acceptance matrix |

---

## 8. Acceptance

1. A signed APK installs on Android 8+ and browses/plays a synced library
   offline; background, lock-screen and Bluetooth controls work.
2. Desktop **Devices** pairs by QR in under 30 seconds; a bad or expired code
   is refused.
3. The user can choose the entire library, playlists, albums or artists; the
   preview gives file count, bytes and free-space check.
4. Sync is incremental: a second run sends only new/changed files; an
   interrupted run resumes from the `.part` file and verifies every hash.
5. Deselecting content removes only phone copies, after confirmation; a failed
   sync never leaves a half-written track or deletes the previous good copy.
6. Ratings, favourites and play counts round-trip with last-write-wins
   timestamps; playlists and smart-playlist snapshots arrive in order.
7. Artwork and lyrics arrive when enabled; a missing cover does not fail a
   track.
8. Sync of 2 GB / 500 tracks keeps the desktop responsive, shows progress and
   can be cancelled cleanly.
9. The desktop uses the unpaired/paired state correctly; the server stops on
   quit and never exposes secrets in logs/URLs.
10. Existing 1.4 tests stay green; new desktop tests cover protocol, hashing,
    selection, manifest, auth, merge and deletion; Android unit/instrumented
    tests cover sync and playback; an emulator E2E proves the whole loop.
11. `README`, `AGENTS.md`, version **1.6**, APK versionCode/versionName and a
    manual test matrix are updated.

---

## 9. Out of scope

- Cloud sync, accounts, remote streaming and internet exposure.
- iOS, Android TV/Auto, Wear OS.
- Scrobbling, podcast/radio sync, lyrics fetching to the phone.
- Transcoding/optimising bitrate in 1.6 (selection is the storage control).
- Editing phone playlists on the desktop, or desktop playlists on the phone.
- MTP/ADB USB sync; Wi-Fi is the supported path.
- Deleting, moving or rewriting desktop audio during sync.

---

## 10. Risks

| Risk | Mitigation |
|---|---|
| Hashing a 63 GB library is slow | Hash only selected tracks; cache by mtime/size; show progress; resumable. |
| Wi-Fi firewall/IP changes | QR carries the current URL; manual URL fallback; clear error. |
| Phone storage / scoped storage | App-managed folder, no broad permission; free-space check; atomic files. |
| Deletion loses a phone file | Mirror only inside `Musika/`; confirm; keep previous copy until replacement verifies; desktop untouched. |
| Curation conflicts | Per-row `curation_updated_at`; phone wins only if newer; report conflicts. |
| Compose list jank | Paging 3, Coil, baseline profiles, lazy lists, no eager 9k decode. |
| Plain HTTP on LAN | HMAC auth, one-time pairing, no internet exposure; TLS follow-up. |
| APK signing/CI secrets | Debug APK for QA; release keystore from env; never commit secrets. |
| Sync UI freezes desktop | Worker threads, streaming, batch DB, cancellation and progress. |
| 1.4 uncommitted base | Commit `Release 1.4` before creating the 1.6 branch/worktree. |
