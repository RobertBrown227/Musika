# Musika — notes for coding agents

Musika is a GTK4/libadwaita music app with a SQLite library. Two interfaces are
built for automation:

- **`musika-cli`** — JSON command line (works without the app for library and
  playlist operations; playback needs the app running).
- **`musika-mcp`** — MCP stdio server exposing the same operations as tools.

Both launch from this repo (`./musika-cli`, `./musika-mcp`) or from
`~/.local/bin` after `tools/install-local.sh`.

## Workflow

Always discover IDs first; never invent track, album, artist or playlist ids.

```bash
musika-cli stats
musika-cli search "paper boats"
musika-cli playlist-create "Evening"
musika-cli playlist-add 3 41 42 57
musika-cli playlist 3
musika-cli play playlist 3
musika-cli status
```

Output shape is stable:

```json
{"ok": true, "data": ...}
{"ok": false, "error": "message"}
```

Add `--compact` for single-line JSON when parsing.

## In-app assistant

Musika also has an assistant panel (**Ctrl+K** / “Ask Musika”). It runs OpenCode
with `.opencode/agents/musika.md`, which can only use the `musika_*` tools. The
model is chosen in the panel and stored as `assistant_model` in the app config.
Prompts are sent to the selected model provider.

Tool results that carry a `card` key are rendered as widgets in the chat rather
than text — `show_tracks` (song list with Play/Queue), `propose_playlist`
(track list with a Save button; nothing is written until clicked),
`propose_playlist_update` (Add/Remove sections with an Apply button for an
existing playlist) and `find_online` (YouTube results that stream in the
player). `src/musika/suggest.py` builds those payloads and
`src/musika/widgets/assistant_cards.py` draws them. The agent prompt tells the
model never to list songs in prose.

Album pages end with **Find covers** and **Find live versions** buttons. They
call `present_stream_search` in `src/musika/widgets/stream_dialog.py`, which
searches YouTube directly and reuses the links card, without needing the AI.

The player has a filter bin (`audioconvert ! rgvolume ! equalizer-10bands !
spectrum ! audioconvert`) attached through `playbin`'s `audio-filter`. `Player`
owns the EQ bands, ReplayGain mode and the GStreamer spectrum tap;
`src/musika/widgets/equalizer.py` draws the EQ dialog and
`src/musika/views/visualizer.py` renders the live spectrum. `spectrum` posts bus
messages only while the MilkDrop page is mapped; the `audio-filter` is set to
`None` when the EQ, ReplayGain and visualizer are all off so the bypass path
stays free of DSP. ReplayGain is read from tags at scan time into
`tracks.rg_track_gain` / `rg_track_peak` / `rg_album_gain` and applied by
`rgvolume` (`album-mode` for album mode). `Player.set_gapless()` preloads the
next local file from `playbin`'s `about-to-finish`; streaming tracks still go
through the download path, and the UI is only switched when the boundary timer
fires. The visualizer is Butterchurn, a WebGL MilkDrop
engine, in a WebKitGTK 6 `WebView` (`src/musika/views/visualizer.py`). The
vendored bundle and 395 presets live in `data/milkdrop/`; `tools/install-local.sh`
copies them to `~/.local/share/musika/milkdrop`. Python sends the GStreamer
spectrum to the page via `window.setSpectrum()` and only calls
`window.setRunning()` while the page is mapped. The canvas backing store is
sized to `clientWidth/clientHeight * pixelRatio` (not left at the 300×150
default) or presets look violently zoomed. The preset panel is built in HTML:
a thumbnail grid of every preset from `data/milkdrop/previews/` (mapped by
`previews.js`), with All/Favourites tabs, a filter field, Featured and
Favourites sections. Starring a preset posts `{type:"favourite"}` to Python,
which persists the list in `milkdrop_favourites`. Regenerate all shots
with `xvfb-run -a env PYTHONPATH=src python3 tools/shoot-milkdrop-previews.py`;
`--featured` limits it to the curated set and `--force` re-renders existing
files. WebKitGTK 6 GIR is optional at
runtime: `install-local.sh` downloads the user-space typelibs into
`~/.local/share/musika/webkit6`, and `musika/__init__.py` puts that on
`GI_TYPELIB_PATH` before GI initialises. If the runtime lib is missing, the page
explains `sudo apt install gir1.2-webkit-6.0`. EQ state lives in the
`equalizer_*` config keys; the last preset is `milkdrop_preset`.

Cover art is loaded through `CoverStore.texture_async`, which decodes and scales
on daemon workers and creates the GTK texture on the main loop. The album grid
pages in 96 tiles at a time and the big grid only requests covers for the
visible viewport plus a one-tile margin; keep those paths off the main thread
when changing them. `src/musika/palette.py` pulls a two-hue gradient out of the
cover (`gradient_colors`); `PlayerBar._sync_art_colours` feeds it to the seek
bar, the playing-bars indicator and a per-widget CSS provider that tints the
play/pause button (flat dominant colour when paused, gradient while playing).
`readable_ink` picks white or near-black for the icon so bright covers stay
legible. Covers with no usable hue fall back to the cyan/magenta brand pair.

Live radio lives in `src/musika/radio.py` and `data/radio/`. The catalog is the
RayDeehOh station list: 109 Global and BBC stations, with MP3 or HLS stream URLs
and 128px logos. `RadioStation.to_track()` marks the resulting `Track` with
`radio=True`; `Player._start_radio` hands the stream URL straight to `playbin`
instead of using the YouTube download path. The Radio page is
`src/musika/views/radio.py`; global search adds station rows. `tools/install-local.sh`
copies `data/radio` to `~/.local/share/musika/radio`, which `radio_dir()` checks.
Keep `data/radio/CREDITS.md` with the assets — the logos are trademarks used
only for station identification.

YouTube support lives in `src/musika/stream.py`. `yt-dlp` handles search
(`ytsearch` plus the playlist-filtered results page). Playback does **not** hand
a YouTube URL to GStreamer: YouTube's DASH audio cannot be seeked that way (m4a
refuses the seek, webm jumps to the end) and the signed URLs start 403-ing after
a minute. Instead `prepare()` downloads the audio into
`~/.cache/musika/streams` and the player plays that file, so scrub, seek and
replay all behave like a local track. Playlist links queue `Track`s with
`stream_url` set and each is fetched when it starts. Metadata is cached for a
day in `~/.cache/musika/streams.json`; audio is pruned to `stream_cache_mb`
(default 2048). `ytdlp_bin` (config) or `MUSIKA_YTDLP` override the binary path.
Keep cover art in `~/.cache/musika/youtube` — never in the audio cache folder,
because `_cached_file` looks up tracks by id there.

While a track is being fetched the player sets `_stream_pending`; `play()` and
`seek()` are no-ops until `_stream_ready` sets the file URI (otherwise playbin
restarts the previous song), and `_handle_error` ignores stale pipeline errors
during that window.

Provider API keys are managed in the app (main menu → **AI Providers…**) and
stored in the system keyring via `musika/secrets.py` (or a 0600 fallback file).
Never write API keys into `config.json`, `opencode.jsonc`, or the repo; the
assistant injects the stored keys into its OpenCode subprocess as environment
variables.

## Commands

| Area | Commands |
|---|---|
| Library | `stats`, `albums`, `artists`, `tracks [--order --limit --offset]`, `album ID`, `artist ID`, `genres`, `search QUERY [--limit]` |
| Playlists | `playlists`, `playlist ID`, `playlist-create NAME`, `smart-playlist-create NAME JSON`, `playlist-rename ID NAME`, `playlist-delete ID`, `playlist-add ID TRACK_ID...`, `playlist-remove ID TRACK_ID...` |
| Playback | `play album\|artist\|playlist\|track ID [--shuffle]`, `play ids 1,2,3 [--shuffle]`, `pause`, `resume`, `toggle`, `stop`, `next`, `previous`, `seek SECONDS`, `volume 0..1`, `shuffle on\|off`, `repeat off\|all\|one` |
| Queue | `queue add TRACK_ID... [--next]`, `queue clear` |
| Library admin | `scan [--force]`, `add-folder PATH`, `compilations` |
| App | `theme system\|light\|dark` |

## Rules

- Library and playlist writes go straight to SQLite and work with the app closed.
  The app refreshes itself over D-Bus when it is running.
- Playback commands fail with `"Musika is not running..."` if the app is closed.
  Do not try to launch a GUI from a script.
- `delete_playlist` / `playlist-delete` remove a playlist only, never audio files.
  Ask the user before deleting.
- Scanning is incremental; `--force` re-reads tags for every file (slow).
- Metadata lives in the files. The app reads tags but never writes them;
  `tools/library/` contains the maintenance scripts that do (see below).
- `compilations` lists albums flagged as Various Artists compilations.

## Library maintenance tools

`tools/library/` holds the scripts used to clean and keep the library tidy.
They are not part of the app and default to a dry run.

| Script | Purpose |
|---|---|
| `audit.py [--deep]` | Health report: missing tags, art, duplicates, genre spread |
| `dump_tags.py` | Full tag dump to JSONL (the undo log before bulk edits) |
| `clean.py --apply` | Remove AppleDouble `._*`, `.DS_Store`, `.part`, scene cruft |
| `tags.py --apply` | Album artist, artist aliases, track/disc/year, genre map |
| `organise.py --apply` | Move to `Artist/Year - Album/[Disc N/]NN - Title` |
| `dedupe.py --apply` | Move same-album byte-identical copies to `~/Music-dupes` |
| `fetch_album_art.py --apply` | Fill missing `cover.jpg` from CAA / Deezer / iTunes |
| `fetch_artist_art.py` | Cache artist portraits in `~/.cache/musika/artists` |
| `sync_artist_art.py --apply` | Copy that mapping into `artists.image_path` |
| `backfill_years.py --apply` | Fill missing years from MusicBrainz / Deezer |
| `rescan.py --force` | Full scan without the CLI's 5 minute cap |
- Prefer `search` + `playlist-add` over editing the database directly.

## Settings and library editing

- `widgets/preferences.py` is the only settings UI: **Library** (folders,
  rescan, health), **Playback** (ReplayGain, gapless, equalizer), **Visualiser**
  (auto-advance, favourites), **Streaming** (cache limit and clearing) and
  **Appearance** (theme, close to tray). It writes through `Config` and updates
  the window's stateful actions so the menu stays in sync.
- `Library.remove_folder()` removes the path and starts an incremental scan.
  When the last folder is gone it calls `Database.clear_library()` instead,
  because no scan would run to prune the old rows.
- Playlist order is stored in `playlist_tracks.position`; reorder through
  `Database.move_playlist_track()`. The playlist `TrackList` uses
  `Gtk.MultiSelection` plus DragSource/DropTarget; the context menu also has
  **Move up/down** as a keyboard-friendly fallback.
- `m3u.py` reads and writes M3U/M3U8, with paths relative to the playlist file.
- `views/health.py` calls `Database.missing_tracks()` and
  `Database.duplicate_tracks()` on a worker thread. Removing a row only deletes
  the database entry; files are never touched.
- The sleep timer lives in `window.py`; it fades `player.set_volume()`, stops,
  then restores the previous volume.

## Listening features

- `history.py` listens to `track-changed`, `position-changed` and `stopped`.
  A play counts after `min(240s, max(20s, duration/2))`; shorter listens become
  skip events only after 5 s. `Database.record_play()` writes `play_events` and
  updates `tracks.play_count` / `last_played` in one transaction. `History` in
  the sidebar is `views/history.py`; clear it from Preferences → Playback.
- Smart playlists store a JSON rule spec in `playlists.rules` with
  `playlists.smart = 1`. `Database.normalise_rules()` whitelists fields,
  operators, sort and limit; `_smart_tracks()` builds parameterised SQL.
  `playlist_tracks()` evaluates the rules instead of reading
  `playlist_tracks`, and `add_to_playlist()` refuses smart playlists. The editor
  is `widgets/smart_playlist.py`. CLI/MCP use `create_smart_playlist`.
- Lyrics are read-only (`lyrics.py`): a same-name `.lrc`/`.LRC` wins over
  embedded USLT/LYRICS/©lyr tags. `parse_lrc()` handles offsets, multiple
  timestamps and plain text. `widgets/lyrics.py` highlights the current line and
  stores the offset in `lyrics_offset`.
- `duplicates.py` only hashes tracks that share a byte size, so Library Health
  groups byte-identical files, not just similar metadata. Relinking uses
  `Database.update_track_path()`, which keeps the track id (and therefore
  ratings, playlists and history).
- `TrackList(selectable=True)` adds a checkbox per row and the selection bar
  used by Songs and Favourites. Playlist pages use the same checkboxes for
  batch removal; a single click there selects instead of playing.
- Queue reordering lives on `Player.move_queue_item()`,
  `remove_queue_item()` and `clear_upcoming()`; the player-bar queue popover
  calls them and can save the queue as a new playlist.

## MCP

The MCP tools mirror the CLI (`get_status`, `search_library`, `list_albums`,
`create_playlist`, `add_to_playlist`, `play`, `seek`, `set_volume`, ...), plus
the assistant-only card and streaming tools: `show_tracks`, `propose_playlist`,
`propose_playlist_update`, `find_online`, `play_online`. Use the same ID-first
workflow; every tool returns
JSON text.

Configuration for OpenCode: see `opencode.example.jsonc` or use

```bash
opencode mcp add musika -- /home/rob/Desktop/Musika/musika-mcp
```
