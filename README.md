# Musika

A small, native music library and player for your local audio files: GTK 4 +
libadwaita on the front, GStreamer for playback, SQLite for the library.

No accounts and no sign-in — point it at a folder and it reads the tags, caches
the cover art and keeps the library in sync. If the assistant asks for something
you do not own, it can search YouTube and stream it through the player with
`yt-dlp` (nothing is downloaded).

![Albums](screenshots/albums.png)

## Features

- **Library scanning** — recursive scan of any number of folders, incremental
  (unchanged files are skipped by mtime/size), runs on a background thread.
- **Metadata** — title, artist, album artist, album, track/disc number, genre,
  sub-genre, year, duration, bitrate, sample rate and channels, read with
  `mutagen`.
- **Compilations** — albums whose album artist is *Various Artists* are grouped
  in their own sidebar page and badged in the album grid, while each track
  keeps its real artist. Multi-disc releases group under one album.
- **Artist images** — portraits are cached under `~/.cache/musika/artists` and
  shown as avatars in the Artists list and artist header, with an initials
  fallback when no image exists.
- **Cover art** — embedded ID3/FLAC/MP4/Ogg art, falling back to `cover.jpg` /
  `folder.jpg` / `front.*` in the album folder, cached under
  `~/.cache/musika/covers`.
- **Browse** — Albums grid, Compilations, Artists, Songs with sort options,
  Genres, and search across titles, artists, albums and genres.
- **Global search** — a search field in every page header with live, grouped
  suggestions for artists, albums, songs, genres and playlists. Click a
  suggestion to go straight there; Enter opens the full results view.
- **Album colour** — the album page tints its background with the dominant
  colour of the cover, so each record feels like its own screen.
- **Big Grid** — the whole library as a gap-free wall of album art that pans
  with the pointer; covers are pre-scaled in the background so it stays smooth.
- **Ratings and favourites** — rate albums and songs out of five and mark
  either as a favourite; a dedicated Favourites page lists loved albums, loved
  songs and everything rated.
- **Layout** — collapsible sidebar (button, menu or F9) and a responsive
  overlay sidebar on narrow windows.
- **Appearance** — system, light or dark color scheme, remembered across runs.
- **Playback** — GStreamer `playbin`: play/pause, next/previous, seek, volume,
  mute, shuffle, repeat off/all/one, play queue with a queue popover.
- **Playlists** — create, rename, delete, play, shuffle; right-click any song
  to add it to a playlist, play next, or queue it.
- **Mini player** — **Ctrl+M** opens a compact window with cover, seek and
  transport controls; close it to return to the full window.
- **Tray** — StatusNotifierItem icon with play/pause, previous, next, show,
  mini player and quit. Closing the window (or the menu’s “Minimize to Tray”)
  keeps playback running in the tray.
- **Media keys** — MPRIS v2 service, so keyboard media keys, Plasma’s media
  widget, lock-screen controls and `playerctl` all work.
- **Automation** — `musika-cli` (JSON) and `musika-mcp` (MCP stdio server) for
  controlling the library, playlists and playback from scripts or agents.
- **In-app assistant** — press **Ctrl+K** (or “Ask Musika”) and type natural
  language: play something, build a playlist, control playback, change the
  theme. Runs OpenCode inside the app against a music-only agent. Model picker
  and API-key manager included.
- **Assistant cards** — when the assistant suggests songs or drafts a playlist,
  it shows them as real lists in the chat: one click to play or queue, and a
  **Save playlist** button for drafts, so nothing is created until you say so.
- **YouTube fallback** — ask for an album you do not own and the assistant shows
  matching videos and playlists (with thumbnails) that play in the player, with
  working seek and queue controls. Needs `yt-dlp`; audio is cached outside your
  library. The first play of a track takes a couple of seconds to fetch.
- **Remembers** — volume, shuffle/repeat, window size, sort order, folders,
  sidebar and theme.

## Requirements

Ubuntu 26.04 / GNOME-adjacent desktops with:

- Python 3.11+
- GTK 4 (>= 4.10) and libadwaita (>= 1.5)
- PyGObject (`python3-gi`), `python3-mutagen`
- GStreamer 1.0 with `gstreamer1.0-plugins-base/good/bad/ugly` (MP3 decoding
  needs `mpg123` from `gstreamer1.0-plugins-good`)
- Optional: `yt-dlp` for the assistant's YouTube search, streaming and link cards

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

or, equivalently:

```bash
PYTHONPATH=src python3 -m musika
```

The app stores its data here:

| What        | Where                                   |
|-------------|-----------------------------------------|
| Library DB  | `~/.local/share/musika/library.db`      |
| Settings    | `~/.config/musika/config.json`          |
| Cover cache | `~/.cache/musika/covers/`               |

## First steps

1. Click **Add Music Folder** (sidebar or welcome screen) and pick a folder.
2. Musika scans it in the background; the sidebar footer shows progress.
3. Click any album/song to play. Right-click a song for the context menu.
4. **F9** or the header button hides/shows the sidebar; the app menu has
   **Appearance → System / Light / Dark**.

## Automation and agents

`musika-cli` is a JSON-first interface for scripts and coding agents, and
`musika-mcp` wraps the same operations as an MCP server.

### Ask Musika (in-app assistant)

Press **Ctrl+K** or click **Ask Musika** in the sidebar. Type what you want in
plain language — “play something ambient”, “make a playlist of folk tracks”,
“what's playing?”, “switch to dark mode”.

Each request runs `opencode run` against a dedicated agent
(`.opencode/agents/musika.md`) that is allowed to use only the `musika_*` tools,
so it cannot touch files or the shell. Results come back into the chat and the
actions happen live in the app.

Anything a tool returns with a `card` key is rendered as a widget instead of
text: song lists (`show_tracks`), playlist drafts (`propose_playlist`) and
YouTube results (`find_online`). The agent is instructed to use those tools
rather than writing song names in prose.

**YouTube.** `find_online` searches YouTube through `yt-dlp` and the cards can
play a video or a whole playlist in the player. The audio is fetched with
`yt-dlp` into `~/.cache/musika/streams` (pruned to `stream_cache_mb`, default
2048 MB) and then played like a local file — YouTube's own audio streams cannot
be seeked through GStreamer, and their direct URLs start returning 403 after a
minute. A cached track replays instantly and scrubs normally. Nothing is written
to your music folders.

Install `yt-dlp` with `pipx install yt-dlp`, or set `ytdlp_bin` in
`~/.config/musika/config.json` (or the `MUSIKA_YTDLP` environment variable).

- Requires the **OpenCode CLI**. If `opencode` is not on your desktop session’s
  PATH (for example when it lives in `~/.opencode/bin`), Musika auto-detects the
  usual install locations; you can also paste the executable path under
  **AI Providers → OpenCode executable**.
- Pick a model from the **Model** dropdown under the chat; it is remembered.
  The default `Auto` may hit free-tier limits.
- The chat continues across the session (and app restarts) until you click
  **New conversation**.
- Chat prompts are sent to whichever model provider you selected.

### API keys

Add provider keys without leaving the app: **main menu → AI Providers…**, or the
lock button in the assistant header.

![AI providers](screenshots/providers.png)

- Keys are stored in the system keyring via libsecret. If no keyring is
  available they go to `~/.config/musika/secrets.json` with mode `0600` —
  never into `config.json`.
- They are injected as the provider's standard environment variable
  (`OPENCODE_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`,
  `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `DEEPSEEK_API_KEY`, `MISTRAL_API_KEY`,
  `XAI_API_KEY`, `TOGETHER_API_KEY`, `FIREWORKS_API_KEY`, `CEREBRAS_API_KEY`)
  **only for the assistant's OpenCode subprocess**.
- Keys already exported in your shell environment keep working; a key saved in
  the app overrides it for assistant runs.
- For OpenCode-wide credentials (all sessions, not just Musika), `opencode auth
  login` remains the way to do it. The same dialog explains this and shows which
  OpenCode executable was detected.

### Mini player, tray and media keys

- **Mini player** — `Ctrl+M`, the View menu, or the tray menu. It replaces the
  main window with a small player; the expand button returns to the full window.
- **Tray** — a StatusNotifierItem icon (KDE Plasma native, GNOME with an
  appindicator extension) with Play/Pause, Previous, Next, Show, Mini Player and
  Quit. Scrolling the icon adjusts volume.
- **Close to tray** — closing the window hides it and keeps playback alive.
  Turn this off in **View → Minimize to Tray**; **Quit** in the menu or tray
  exits for real.
- **Media keys** — MPRIS v2, so the keyboard play/pause/next/previous keys work
  through the desktop’s media integration. `playerctl -p musika status` also
  works.

### CLI

```bash
musika-cli stats
musika-cli search "paper boats"
musika-cli playlist-create "Evening"
musika-cli playlist-add 3 41 42 57
musika-cli play playlist 3
musika-cli status
```

Library and playlist changes are written to SQLite and work while the app is
closed; a running app refreshes over D-Bus. Playback commands require the app
to be running. The CLI prints `{"ok": true, "data": ...}` or
`{"ok": false, "error": "..."}`.

To connect the MCP server in OpenCode, add this project's `opencode.jsonc`
(already included) or run:

```bash
opencode mcp add musika -- /home/rob/Desktop/Musika/musika-mcp
```

`protocol: "legacy"` is used because the server implements the classic MCP
`initialize` handshake. See `AGENTS.md` for the tool/command reference.

## Demo library

`tools/make_demo_library.sh` generates a small library of tagged MP3s with
embedded cover art (requires `ffmpeg` and ImageMagick):

```bash
./tools/make_demo_library.sh
./musika   # then add ./demo-library
```

## Install for the current user

```bash
./tools/install-local.sh
```

This symlinks the launcher into `~/.local/bin`, installs the desktop entry and
copies the Musika icon into `~/.local/share/icons/hicolor`. It also links
`musika-cli` and `musika-mcp`.

<p align="center">
  <img src="data/icons/hicolor/128x128/apps/io.github.musika.Musika.png" width="96" alt="Musika icon">
</p>

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## More screenshots

| Album view | Search |
|---|---|
| ![Album](screenshots/album-playing.png) | ![Search](screenshots/search.png) |

| Songs | Artists |
|---|---|
| ![Songs](screenshots/songs.png) | ![Artists](screenshots/artists.png) |

| Artist detail | |
|---|---|
| ![Artist](screenshots/artist.png) | |

| In-app assistant | |
|---|---|
| ![Assistant](screenshots/assistant.png) | |

| Assistant cards (songs, playlist draft, YouTube results) | |
|---|---|
| ![Assistant cards](screenshots/assistant-cards.png) | |

## Project layout

```
musika                    launcher
musika-cli                JSON command line
musika-mcp                MCP stdio server
data/style.css            GTK stylesheet
src/musika/
  app.py                  Adw.Application, startup/shutdown
  window.py               sidebar + navigation + player bar wiring
  config.py               JSON settings
  db.py                   SQLite schema and queries
  scanner.py              background tag/cover scanner
  library.py              DB + covers + scanner facade
  player.py               GStreamer player, queue, shuffle/repeat
  covers.py               artwork loading/scaling/caching
  models.py               dataclasses + GObject list items
  theme.py                light/dark/system handling
  secrets.py              assistant API keys (keyring / 0600 fallback)
  mpris.py                MPRIS v2 (media keys, desktop controls)
  tray.py                 StatusNotifierItem + DBusMenu tray icon
  mini.py                 mini player window
  service.py              D-Bus controller for external tools
  api.py                  shared library/playback API (CLI + MCP)
  suggest.py              card payloads the assistant renders
  stream.py               YouTube search + audio streaming via yt-dlp
  cli.py / mcp_server.py  automation front ends
  views/                  albums, artists, songs, genres, playlists, search,
                          assistant, AI providers
  widgets/                cover, album tile, track list, player bar,
                          assistant cards (song lists, playlist drafts, links)
data/icons/               Musika app icon (SVG + rendered sizes)
tools/make_demo_library.sh
```

## Testing notes

- `MUSIKA_AUDIO_SINK=fakesink` renders playback through a silent sink; useful
  for headless UI checks. `MUSIKA_DEBUG=1` prints extra startup diagnostics.
- `MUSIKA_CONFIG_DIR`, `MUSIKA_DATA_DIR` and `MUSIKA_CACHE_DIR` override the
  app's config, library and cover directories (handy for isolated test runs).
- `MUSIKA_SECRETS_FILE=1` forces the API-key store to use the 0600 fallback file
  instead of the system keyring.
- Playback was verified with a silent sink; real audio output depends on the
  system's GStreamer sinks (PipeWire/PulseAudio/ALSA).

## Known limitations

- Music folders can be added but not removed from the UI yet (edit
  `config.json` and rescan, or delete the DB and rescan).
- No ReplayGain, lyrics, or tag editing yet.
- Cover art is cached per album; changing the embedded art of an already
  scanned album needs a forced rescan and a cover-cache clear.
- Playlist reordering is not implemented (add/remove only).
