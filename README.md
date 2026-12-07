<div align="center">

<img src="data/icons/hicolor/256x256/apps/io.github.musika.Musika.png" width="112" alt="Musika-Alpha">

<h1>Musika-Alpha</h1>

**A calm, native music player for the music you already own.**

GTK 4 · libadwaita · GStreamer · SQLite — no account, no telemetry, nothing to
sign in to.

**Version 1.6**

[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![GTK](https://img.shields.io/badge/GTK-4-3584E4?logo=gtk&logoColor=white)](https://gtk.org)
[![libadwaita](https://img.shields.io/badge/libadwaita-1.5%2B-9141AC)](https://gnome.pages.gitlab.gnome.org/libadwaita/)
[![Platform](https://img.shields.io/badge/platform-Linux-FCC624?logo=linux&logoColor=black)](#requirements)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-3DA639)](https://www.gnu.org/licenses/gpl-3.0.html)

</div>

---

Musika-Alpha is a local-first music player built for large libraries. Point it
at a folder and it reads the tags, caches the artwork and keeps the library in
sync. Home brings back recent listening, local mixes, playlists and live radio;
the rest of the app stays out of the way while the music plays.

## New in V1.6

- **Musika Mobile** — a native Android app (Kotlin, Jetpack Compose, Material 3,
  Media3, Room) for the music synced to your phone: library browsing, search,
  playlists, background playback with lock-screen and Bluetooth controls, and
  Now Playing with queue, rating, favourites and lyrics. See
  [Musika Mobile](#musika-mobile-android).
- **Device sync** — pair a phone over Wi-Fi with a QR code, then sync on
  demand. The desktop hosts a small local server; nothing leaves your network.
  Downloads are resumable, SHA-256 verified and atomic, so an interrupted sync
  never loses a good file.
- **USB sync** — the same sync over the cable: **Devices → Pair over USB** sets
  up an `adb reverse` tunnel, so the phone talks to `127.0.0.1` and no Wi-Fi is
  needed. Works with USB debugging on and the cable plugged in.
- **Devices page** on the desktop: per-phone selection (entire library,
  playlists, albums or artists), lyrics/artwork switches, storage bar, progress
  and cancel, and a removal preview.
- **Curation round-trip** — ratings, favourites, play counts and last-played
  times travel both ways with last-write-wins timestamps. Smart playlists
  arrive on the phone as snapshots.
- **Safe deletion** — deselecting content removes only the phone copy, after a
  complete transfer, into a seven-day `.trash`; the desktop library is never
  deleted.

## New in V1.4

- **Synced lyrics from LRCLIB** — the lyrics dialog can fetch timed lyrics for
  the current track, or from an LRCLIB track URL/ID. Local `.lrc` and embedded
  lyrics still win; fetched lyrics are cached and marked `LRCLIB · synced`.
- **Performance pass** — low-memory Cairo rendering by default (~90 MB less
  RSS plus a smaller malloc arena), cached-pixbuf cover drawing instead of
  texture repaints, 1 Hz position updates, a quiet player poll while paused,
  parsed-lyrics caching, and tightly bounded cover/Big Grid texture caches.
  Switch rendering back to GL in Preferences → Appearance if you prefer GPU
  compositing.

## New in V1.3

- **In-app tag editor** for one track, a selection or a whole album — MP3,
  FLAC, M4A, OGG and Opus. Preview first; every batch has an undo copy.
- **Artwork editing** — embed, replace or remove the front cover and refresh the
  album-art cache, without overwriting an existing folder cover.
- **Undo last tag edit** from Preferences → Library or the main menu.
- **Back up and restore library data** — ratings, favourites, playlists, smart
  rules, history and safe settings as JSON. Restore is previewed and
  merge-first; replace is opt-in.
- **Library Health metadata audit** — missing artwork, missing year or genre
  and inconsistent album tags, with rows that open the editor. No silent fixes.

## Features

### Listening intelligence

- **Home** with local shelves for Continue listening, Jump back in, Made for
  you, Your playlists, Favourite radio, Recently added and Favourite artists.
- **Playback memory** — the queue, current song and position are restored
  paused when you reopen the app.
- **Smart mixes** — On repeat, Forgotten favourites, a decade mix and a genre
  mix, plus a **Your library** fallback for fresh libraries. Play, queue or save
  a mix as a playlist.
- **More like this** — queues ten related tracks from the current song.
- **Suggested next** — five local suggestions in the queue popover, with
  per-song queue buttons and **Queue all**. Nothing is appended automatically.
- **Listening dialog** — the player-bar sparkle opens Suggested next, More like
  this and Start a mix, all computed locally. **Ask Musika** is an optional
  assistant layer.

### Library

- Background scanning with incremental rescans and album-art caching.
- Songs, albums, artists, genres, compilations, playlists, favourites and
  listening history.
- Live search over songs, albums, artists, genres, playlists and radio.
- Smart playlists with rules for genre, year, rating, favourite, play count,
  last played, date added and duration.
- **Tag editing** for single tracks, selections and albums, with preview, undo
  and embedded artwork; file renaming stays in `tools/library/`.
- **Library Health** for missing files, byte-identical duplicates, metadata
  gaps and safe file relinking.
- Multi-select song lists with Play, Queue, Add to playlist and Remove.
- Lyrics from embedded tags, a nearby `.lrc` file, or LRCLIB, with timed
  highlighting and an explicit fetch/cache path.

### Interface

- Contextual hover/focus actions: rating popover, favourite and a shared `⋯`
  menu on songs, albums and artists.
- One menu for right-click, keyboard Menu and the `⋯` button: play, queue,
  playlist, find covers/live versions, album and artist navigation.
- Consistent grid metrics and **grid zoom** from 80–140% via
  `Ctrl+=`, `Ctrl+-`, `Ctrl+0` or Preferences → Appearance. Big Grid keeps its
  own scale.
- Letter bubble while scrolling the full Artists and Songs lists.
- Light and dark themes, focus rings, reduced-motion support and a layout that
  holds together at 720 px.
- Mini player, tray control and MPRIS media keys.

### Radio

- 109 bundled Global and BBC stations with logos and live-stream metadata.
- Favourite stations from the Radio page; they appear on Home and in
  **Favourites → Radio**.

### Assistant

- **Ask Musika** runs OpenCode against a Musika-only agent.
- Results render as cards: song suggestions with Play all/Queue all, playlist
  drafts, playlist edits with Apply, and YouTube results.
- YouTube searches can play through the app without leaving the library.
- The local listening suggestions work without an assistant or API key.

### Visualiser

- A real MilkDrop engine through Butterchurn in WebKitGTK 6.
- 395 bundled presets with rendered thumbnails, favourites, filtering and a
  featured section.
- Default preset: **Flexi - blame hexcollie twice**.
- GStreamer spectrum input makes it react to local playback, radio and streams.

### Automation

- `musika-cli` — JSON command line for the library, playlists and playback.
- `musika-mcp` — MCP tools for agents, including `get_recent_plays`.
- Both share the same SQLite library and D-Bus playback service as the app.

## Musika Mobile (Android)

**Musika Mobile** is a native Android app in `mobile/` — Kotlin, Jetpack Compose,
Material 3, Media3 and Room. It is not a remote control: the desktop sends a
copy of the music you select and the phone plays it from its own storage, so it
works with no computer, no Wi-Fi and no server once synced.

| | |
|---|---|
| **Library** | Albums, Artists and Songs tabs with paged loading and fast scrolling; album and artist pages; search |
| **Playlists** | Synced playlists, plus smart playlists as snapshots; play, queue and reorder |
| **Now Playing** | Queue, shuffle, repeat off/all/one, star rating, favourite, lyrics |
| **Background playback** | Media3 `MediaSessionService`: keeps playing when the screen locks, with lock-screen, headset and Bluetooth controls |
| **Curation back** | Ratings, favourites, play counts and last-played times sync to the desktop (last write wins) |
| **Storage** | Everything lives in app-managed storage, with no broad storage permission |

### Pairing and syncing

1. Desktop → **Devices** → **Pair a phone** (Wi-Fi, QR code) or **Pair over USB**
   (cable; no shared network needed).
2. Phone → **Sync** → scan the code, or type the address and code shown.
3. Pick what this phone carries on the desktop Devices page: the whole library,
   or specific playlists, albums or artists, with lyrics and artwork toggles.
4. **Sync now** on the phone. Later syncs transfer only what changed.

A USB-paired phone is reconnected quietly whenever the cable is plugged in, and
the phone falls back to the tunnel automatically if its saved Wi-Fi address does
not answer — so one pairing works both at home and away. Deselecting content
removes only the phone copy, after a complete transfer, into a seven-day
`.trash`; the desktop library is never deleted.

### Building it

JDK 21 and the Android SDK (compile SDK 36, minSdk 26, so Android 8.0 and up):

```bash
source scripts/android-env.sh
bash scripts/build-android.sh debug     # signed with the debug key
adb install -r mobile/app/build/outputs/apk/debug/app-debug.apk
```

Toolchain setup, installing on a device and the env-only release keystore are in
[docs/build-android.md](docs/build-android.md); the sync wire format is
normative in [docs/sync-protocol.md](docs/sync-protocol.md).

> Screenshots and a fuller walk-through will follow in 1.7.

## Screenshots

### Dark

<table>
  <tr>
    <td width="25%" align="center"><a href="screenshots/dark-home.png"><img src="screenshots/dark-home.png" alt="Home"></a><br><sub>Home</sub></td>
    <td width="25%" align="center"><a href="screenshots/dark-albums.png"><img src="screenshots/dark-albums.png" alt="Albums"></a><br><sub>Albums</sub></td>
    <td width="25%" align="center"><a href="screenshots/dark-songs.png"><img src="screenshots/dark-songs.png" alt="Songs"></a><br><sub>Songs</sub></td>
    <td width="25%" align="center"><a href="screenshots/dark-artists.png"><img src="screenshots/dark-artists.png" alt="Artists"></a><br><sub>Artists</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="screenshots/dark-radio.png"><img src="screenshots/dark-radio.png" alt="Radio"></a><br><sub>Radio</sub></td>
    <td align="center"><a href="screenshots/dark-favourites.png"><img src="screenshots/dark-favourites.png" alt="Favourites"></a><br><sub>Favourites</sub></td>
    <td align="center"><a href="screenshots/dark-history.png"><img src="screenshots/dark-history.png" alt="History"></a><br><sub>History</sub></td>
    <td align="center"><a href="screenshots/dark-big-grid.png"><img src="screenshots/dark-big-grid.png" alt="Big Grid"></a><br><sub>Big Grid</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="screenshots/dark-compilations.png"><img src="screenshots/dark-compilations.png" alt="Compilations"></a><br><sub>Compilations</sub></td>
    <td align="center"><a href="screenshots/dark-genres.png"><img src="screenshots/dark-genres.png" alt="Genres"></a><br><sub>Genres</sub></td>
    <td align="center"><a href="screenshots/dark-playlists.png"><img src="screenshots/dark-playlists.png" alt="Playlists"></a><br><sub>Playlists</sub></td>
    <td align="center"><a href="screenshots/dark-health.png"><img src="screenshots/dark-health.png" alt="Library Health"></a><br><sub>Library Health</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="screenshots/dark-album.png"><img src="screenshots/dark-album.png" alt="Album page"></a><br><sub>Album page</sub></td>
    <td align="center"><a href="screenshots/dark-playlist.png"><img src="screenshots/dark-playlist.png" alt="Playlist page"></a><br><sub>Playlist page</sub></td>
    <td align="center"><a href="screenshots/dark-search.png"><img src="screenshots/dark-search.png" alt="Search results"></a><br><sub>Search results</sub></td>
    <td align="center"><a href="screenshots/dark-search-suggestions.png"><img src="screenshots/dark-search-suggestions.png" alt="Search suggestions"></a><br><sub>Search suggestions</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="screenshots/dark-preferences-crop.png"><img src="screenshots/dark-preferences-crop.png" alt="Preferences"></a><br><sub>Preferences</sub></td>
    <td align="center"><a href="screenshots/dark-listening-crop.png"><img src="screenshots/dark-listening-crop.png" alt="Listening suggestions"></a><br><sub>Listening</sub></td>
    <td align="center"><a href="screenshots/dark-queue-crop.png"><img src="screenshots/dark-queue-crop.png" alt="Queue"></a><br><sub>Queue</sub></td>
    <td align="center"><a href="screenshots/dark-assistant.png"><img src="screenshots/dark-assistant.png" alt="Assistant"></a><br><sub>Assistant</sub></td>
  </tr>
</table>

### Light

<table>
  <tr>
    <td width="25%" align="center"><a href="screenshots/light-home.png"><img src="screenshots/light-home.png" alt="Home"></a><br><sub>Home</sub></td>
    <td width="25%" align="center"><a href="screenshots/light-albums.png"><img src="screenshots/light-albums.png" alt="Albums"></a><br><sub>Albums</sub></td>
    <td width="25%" align="center"><a href="screenshots/light-songs.png"><img src="screenshots/light-songs.png" alt="Songs"></a><br><sub>Songs</sub></td>
    <td width="25%" align="center"><a href="screenshots/light-artists.png"><img src="screenshots/light-artists.png" alt="Artists"></a><br><sub>Artists</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="screenshots/light-radio.png"><img src="screenshots/light-radio.png" alt="Radio"></a><br><sub>Radio</sub></td>
    <td align="center"><a href="screenshots/light-favourites.png"><img src="screenshots/light-favourites.png" alt="Favourites"></a><br><sub>Favourites</sub></td>
    <td align="center"><a href="screenshots/light-history.png"><img src="screenshots/light-history.png" alt="History"></a><br><sub>History</sub></td>
    <td align="center"><a href="screenshots/light-big-grid.png"><img src="screenshots/light-big-grid.png" alt="Big Grid"></a><br><sub>Big Grid</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="screenshots/light-compilations.png"><img src="screenshots/light-compilations.png" alt="Compilations"></a><br><sub>Compilations</sub></td>
    <td align="center"><a href="screenshots/light-genres.png"><img src="screenshots/light-genres.png" alt="Genres"></a><br><sub>Genres</sub></td>
    <td align="center"><a href="screenshots/light-playlists.png"><img src="screenshots/light-playlists.png" alt="Playlists"></a><br><sub>Playlists</sub></td>
    <td align="center"><a href="screenshots/light-health.png"><img src="screenshots/light-health.png" alt="Library Health"></a><br><sub>Library Health</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="screenshots/light-album.png"><img src="screenshots/light-album.png" alt="Album page"></a><br><sub>Album page</sub></td>
    <td align="center"><a href="screenshots/light-playlist.png"><img src="screenshots/light-playlist.png" alt="Playlist page"></a><br><sub>Playlist page</sub></td>
    <td align="center"><a href="screenshots/light-search.png"><img src="screenshots/light-search.png" alt="Search results"></a><br><sub>Search results</sub></td>
    <td align="center"><a href="screenshots/light-search-suggestions.png"><img src="screenshots/light-search-suggestions.png" alt="Search suggestions"></a><br><sub>Search suggestions</sub></td>
  </tr>
  <tr>
    <td align="center"><a href="screenshots/light-preferences-crop.png"><img src="screenshots/light-preferences-crop.png" alt="Preferences"></a><br><sub>Preferences</sub></td>
    <td align="center"><a href="screenshots/light-listening-crop.png"><img src="screenshots/light-listening-crop.png" alt="Listening suggestions"></a><br><sub>Listening</sub></td>
    <td align="center"><a href="screenshots/light-queue-crop.png"><img src="screenshots/light-queue-crop.png" alt="Queue"></a><br><sub>Queue</sub></td>
    <td align="center"><a href="screenshots/light-assistant.png"><img src="screenshots/light-assistant.png" alt="Assistant"></a><br><sub>Assistant</sub></td>
  </tr>
</table>

### Visualiser presets

<a href="screenshots/visualizer-grid.png"><img src="screenshots/visualizer-grid.png" alt="MilkDrop preset thumbnails"></a>

The visualiser uses the same 395-preset MilkDrop library in both themes.

## Requirements

- Linux with GTK 4 and libadwaita
- Python 3.11+
- PyGObject, `mutagen`
- GStreamer 1.0 with the base, good, bad and ugly plugins
- Optional: `yt-dlp` for YouTube search and playback
- Optional: WebKitGTK 6 (`gir1.2-webkit-6.0`) for the visualiser

On Debian/Ubuntu:

```bash
sudo apt install python3-gi python3-mutagen gir1.2-gtk-4.0 gir1.2-adw-1 \
     gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
     gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly
```

## Run

```bash
./musika
```

No install step is required; the launcher sets `PYTHONPATH=src`. The explicit
form is `PYTHONPATH=src python3 -m musika`.

To install launchers, the desktop entry and assets for the current user:

```bash
./tools/install-local.sh
```

### First steps

1. Click **Add Music Folder** and choose a folder.
2. The scan runs in the background.
3. Click an album or song to play. Right-click a song for the full menu.
4. Press <kbd>Ctrl</kbd>+<kbd>F</kbd> to search, <kbd>Ctrl</kbd>+<kbd>,</kbd>
   for Preferences, <kbd>Ctrl</kbd>+<kbd>K</kbd> for the assistant and
   <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd> for the visualiser.

### Keyboard shortcuts

| Keys | Action |
|------|--------|
| <kbd>Ctrl</kbd>+<kbd>F</kbd> | Search |
| <kbd>Ctrl</kbd>+<kbd>,</kbd> | Preferences |
| <kbd>Ctrl</kbd>+<kbd>K</kbd> | Assistant |
| <kbd>Ctrl</kbd>+<kbd>E</kbd> | Equalizer |
| <kbd>Ctrl</kbd>+<kbd>P</kbd> | Play / pause |
| <kbd>Ctrl</kbd>+<kbd>→</kbd> / <kbd>←</kbd> | Next / previous |
| <kbd>Ctrl</kbd>+<kbd>+</kbd> / <kbd>-</kbd> / <kbd>0</kbd> | Grid zoom in / out / reset |
| <kbd>Ctrl</kbd>+<kbd>M</kbd> | Mini player |
| <kbd>F9</kbd> | Show / hide sidebar |

### Where things live

| What | Where |
|------|-------|
| Library database | `~/.local/share/musika/library.db` |
| Settings | `~/.config/musika/config.json` |
| Covers | `~/.cache/musika/covers/` |
| LRCLIB lyrics cache | `~/.cache/musika/lyrics/` |
| YouTube cache | `~/.cache/musika/streams/` |
| Radio and visualiser assets | `~/.local/share/musika/` |
| Assistant keys | system keyring, or `~/.config/musika/secrets.json` (0600) |
| Phone library | app-managed storage, `Android/data/io.github.musika.mobile/files/Music/Musika/` |

## Automation

`musika-cli` returns JSON for the library, playlists and playback:

```bash
musika-cli stats
musika-cli search "paper boats"
musika-cli playlist-create "Evening"
musika-cli playlist-add 3 41 42 57
musika-cli play playlist 3
```

`musika-mcp` exposes the same operations as MCP tools over stdio:

```bash
opencode mcp add musika -- "$(pwd)/musika-mcp"
```

Library and playlist writes work while the app is closed; playback commands use
D-Bus and need Musika running.

## Version

Musika-Alpha **1.6**. The same version is reported in **About Musika** and in
`pyproject.toml`.

## License

Musika-Alpha is free software, released under the
[GPL-3.0-or-later](https://www.gnu.org/licenses/gpl-3.0.html).

Built with [PyGObject](https://pygobject.gnome.org), GTK 4,
[libadwaita](https://gnome.pages.gitlab.gnome.org/libadwaita/),
[GStreamer](https://gstreamer.freedesktop.org) and
[mutagen](https://mutagen.readthedocs.io).
