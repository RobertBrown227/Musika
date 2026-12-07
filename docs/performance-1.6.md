# Musika 1.6 — performance notes

Budgets are release gates from `docs/plan-1.6.md` §6.6. This page records what
is implemented, what is measured, and what still needs a device.

## Desktop

| Budget | Status | Where |
|---|---|---|
| No sync work on the GTK main loop | Implemented | `sync/server.py` serves in a `ThreadingHTTPServer` thread; `views/devices.py` runs plan/estimate/sync on workers and marshals with `GLib.idle_add` |
| Manifest build for 2,000 tracks does not freeze the window | Implemented, not measured on a 2k library | `sync/manifest.py` streams tracks, hashes with a 1 MiB buffer and honours a cancellation event |
| <100 ms input latency during a 2 GB sync | Not measured on hardware | Needs a real phone/desktop run |
| No unbounded manifest growth | Implemented | Tracks are hashed one at a time; the manifest is the only in-memory payload |
| Position updates at 1 Hz | Implemented (1.4) | `player.py` `_tick` |
| Bounded cover/texture caches | Implemented (1.4) | `covers.py`, `widgets/cover.py`, Big Grid |

Reproduce the desktop suite:

```bash
cd /home/rob/Desktop/Musika
PYTHONPATH=src xvfb-run -a python3 -m unittest discover -s tests -q
```

## Android

| Budget | Status | Where |
|---|---|---|
| Paging for 9k tracks | Implemented | Paging 3 over `OffsetPagingSource` for tracks, albums, artists, playlists and search |
| Artwork decoded off the main thread | Implemented | Coil `AsyncImage` for cached covers; generated covers are Canvas-only |
| No eager full-library decode | Implemented | Rows and grids request only visible artwork |
| Sync in a foreground service, no ANR | Implemented | `sync/SyncService.kt`; all IO on `Dispatchers.IO`; Room upserts in 50-row batches |
| Battery-safe batching | Implemented | One foreground service per sync; no polling; streaming 64 KiB reads |
| Cold start < 2 s, 60/120 fps lists | Not measured | Needs `macrobenchmark` on a device; the JVM tests only cover pure logic |
| Compose baseline profile | Pending | `androidx.profileinstaller` is wired; the baseline profile itself must be generated on a device (`./gradlew :baselineprofile:generateBaselineProfile`) |

### R8

The release build enables `isMinifyEnabled = true` and
`isShrinkResources = true` with `app/proguard-rules.pro` keeping Room, Media3,
kotlinx.serialization, OkHttp/Okio, Coil and ZXing. A release build is part of
the QA run (see `docs/build-android.md`).

### Reproduce

```bash
source scripts/android-env.sh
cd mobile
./gradlew :app:testDebugUnitTest
./gradlew :app:assembleRelease
```

## Still to measure on a device

- Cold and warm start on a mid-range API 33 phone.
- Frame timing while scrolling the album grid with artwork.
- A 2 GB / 500-track sync with an interruption, keeping the desktop responsive.
- Desktop UI latency during that sync.
