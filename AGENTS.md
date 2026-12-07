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
than text — `show_tracks` (song list with Play all/Queue all), `propose_playlist`
(track list with a Save button; nothing is written until clicked),
`propose_playlist_update` (Add/Remove sections with an Apply button for an
existing playlist) and `find_online` (YouTube results that stream in the
player). `src/musika/suggest.py` builds those payloads and
`src/musika/widgets/assistant_cards.py` draws them. The agent prompt tells the
model never to list songs in prose.

The same assistant is reachable from **Ask Musika** in the player-bar Listening
dialog (`widgets/listening_dialog.py`). That dialog computes its local
suggestions first and only then offers the assistant, so it is useful with no
OpenCode install and no API key. A failed run adds a status line and leaves the
local rows alone.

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
`equalizer_*` config keys; the last preset is `milkdrop_preset`, defaulting to
`Flexi - blame hexcollie twice` (`DEFAULT_PRESET` in `views/visualizer.py`).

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

Radio favourites live in the `radio_favorites` table (`station_id`,
`created_at`), not in the station catalog: `Database.set_radio_favorite()` /
`radio_favorite_ids()`. `RadioTile` accepts `favorite` and `on_favorite`; the
heart appears on hover/focus and stays visible when set. Favourites → Radio and
Home's **Favourite radio** shelf filter `radio.stations()` by saved ids; unknown
ids are ignored. Toggling a station calls `window.invalidate_favourites()` and
`window.invalidate_home()`.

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
- Metadata lives in the files. The app reads tags and, since 1.3, can edit them
  through `tagedit.py` and the tag editor; `tools/library/` remains the bulk
  maintenance path.
- `compilations` lists albums flagged as Various Artists compilations.

## Library maintenance tools

`tools/library/` holds the scripts used to clean and keep the library tidy.
They are not part of the app and default to a dry run.

| Script | Purpose |
|---|---|
| `audit.py [--deep]` | Health report: missing tags, art, duplicates, genre spread |
| `ingest.py [--apply]` | Import a folder: tags, MusicBrainz match, layout, covers; rollback |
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

`ingest.py` is the only script that combines tagging, MusicBrainz matching,
moving and covers for a folder outside the library. It dry-runs by default,
writes a per-batch undo record under `~/Music-backup/ingest/<batch>/`, and
`--rollback <batch>` restores the moves and tag values. It never deletes audio:
duplicates are quarantined and unresolved albums stay in the source. The
`musika-ingest` OpenCode skill wraps it; prefer the script over ad-hoc moves.

- Prefer `search` + `playlist-add` over editing the database directly.

## Tag editing, undo and curation backups

- `src/musika/tagedit.py` is the pure tag layer (no GTK): `TagFields`,
  `TagChange`, `read_fields`, `preview`, `apply`, `write_cover`,
  `remove_cover`, `undo_batch` and `TagWriteError`. Writable formats are MP3,
  FLAC, M4A/M4B/MP4, Ogg Vorbis and Opus; WAV/AIFF/APE/WMA are read-only and
  must be refused with a clear message.
- `None` means leave a field unchanged; `""` or `0` clears it. Writes go to a
  temp sibling, are fsynced and `os.replace`d over the original with the mode
  preserved. Symlinks and files outside the configured music folders are
  refused. `preview` never writes. Covers are front-only; other pictures and
  unrelated tags survive.
- Every batch writes `data_dir()/backups/tag-edits/<batch>/` first:
  `manifest.json`, `old-tags.jsonl` and `covers/` for cover edits. The manifest
  is flushed before the first mutation. `config.json` keeps the latest batch in
  `last_tag_undo`. `undo_batch` restores the files only; `window.py` clears the
  pointer and starts an incremental scan so SQLite follows the restored tags.
  A failed undo leaves the manifest intact.
- `Database.update_track_metadata(track_id, fields)` and
  `update_album_metadata(album_id, fields)` edit by id, keep ratings,
  favourites, playlists and history, resolve/create artist and album rows,
  prune orphans and recompute compilation flags. Never use `upsert_track` for
  an edit; it is path-keyed and scan-oriented.
- `src/musika/backup.py` writes schema `musika-curation/1`: tracks with path and
  fingerprint, albums, artists, playlists/rules/positions and optional history.
  Restore matches by exact path then fingerprint, previews first, and is
  merge-first; replace is opt-in. Settings are an explicit whitelist. Never
  export API keys, assistant sessions, music folders or the DB file. History is
  aggregate-only (play count and last played), not raw `play_events`.
- `widgets/tag_editor.py` is the only write route. Track/album menus and the
  selection bar open it; streams/radio and unsupported files are refused; Apply
  is disabled while the scanner runs. Preferences → Library owns backup,
  restore and undo. Library Health metadata rows open the editor and never
  write. File renaming and moving stay in `tools/library/`.
- Safety rule: preview before apply, create the undo batch before the first
  write, never delete or rename audio, and never overwrite a folder cover.

## Settings and library editing

- `widgets/preferences.py` is the only settings UI: **Library** (folders,
  rescan, health, backup/restore/undo), **Playback** (ReplayGain, gapless,
  equalizer), **Visualiser** (auto-advance, favourites), **Streaming** (cache
  limit and clearing) and **Appearance** (theme, close to tray). It writes
  through `Config` and updates the window's stateful actions so the menu stays
  in sync.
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
  the database entry; files are never touched. The 1.3 Metadata section adds
  missing artwork/year/genre and raw-tag disagreement advisories; rows open the
  tag editor and never write.
- The sleep timer lives in `window.py`; it fades `player.set_volume()`, stops,
  then restores the previous volume.

## Contextual actions, menus and artist favourites

- `widgets/actions.py` holds the shared row/tile/hero controls. `RatingTrigger`
  is one star plus value that opens a `StarRating` popover and emits
  `changed(int)`. `HoverActions` is a fixed-width (92px) cluster: rating and
  heart live in a `reveal-controls` box, and the `⋯` overflow is always
  visible. Reveal rule: rating/heart show when the host is hovered or focused
  **or** the item already has a rating/favourite; the overflow never hides.
  Album tiles pass `show_rating=False, compact=True, auto_show_marks=False,
  hide_when_idle=True` — a 64px heart + `⋯` cluster that only appears on
  hover/focus, with rating in the tile menu and badge.
  `attach(host, extras=())` wires the motion/focus controllers (extras such as
  play/shuffle follow hover/focus only), `set_state(rating=, favorite=)` binds
  values, and `set_menu_factory(factory)` takes `factory() -> (Gio.Menu,
  Gio.SimpleActionGroup)`, called at popup time. Connect favourite handlers to
  `clicked`, never `toggled` — `set_state` would otherwise write to the DB.
- `widgets/menus.py` builds all right-click and overflow menus: `track_menu`,
  `album_menu` and `artist_menu` return `(Gio.Menu, Gio.SimpleActionGroup)`
  with actions namespaced `ctx.*` — `play`, `play-next`, `enqueue`,
  `add-playlist` (int target), `find-covers`, `find-live`, `goto-album`,
  `goto-artist`, `shuffle`, `favorite`. `present_entity_menu(parent, menu,
  group, x=None, y=None)` parents a `Gtk.PopoverMenu`, inserts the group as
  `ctx` and pops it up. "Add to playlist" lists non-smart playlists only.
  `present_stream_search` is imported lazily inside the find callbacks, and
  `menus.py` must not import `album_tile` at module scope (import cycle).
- `TrackRow.set_menu_extras(cb)` / `set_play_callback(cb)`: `TrackList` appends
  its playlist-only entries (`Play N selected`, `Remove from this playlist`,
  `Move up/down`) via `_augment_menu` and routes **Play** to `activate-track`
  so the list continues from that row. Keep the `hasattr(self,
  "_selection_bar")` guards in `_on_check_toggled`, `_clear_selection` and
  `set_tracks` — a non-selectable list has no selection bar.
- Artist favourites: `artists.favorite INTEGER NOT NULL DEFAULT 0`, declared
  in `SCHEMA` and in `MIGRATIONS["artists"]` (additive, no rescan).
  `Artist.favorite` is the last dataclass field; use
  `Database.set_artist_favorite()` and `Database.favorite_artists()` (same
  counts as `artists()`, name order) for Favourites → Artists.
- Reduced motion: `window.py` mirrors `gtk-enable-animations` into a
  `.reduced-motion` CSS class and keeps it in sync via
  `notify::gtk-enable-animations`; transitions must be disabled under it.
- **Grid metrics:** `ui_scale.py` is the single source for tile size, grid gaps,
  strip tiles, compact search tiles, row cover/height and the album column.
  `Metrics.from_config(config)` reads `grid_scale` (80–140%, persisted in
  `config.json`). Home, albums, radio, favourites, artists, songs, playlists,
  history and search consume it; the Big Grid and Visualiser do not.
  `window.metrics()` exposes it, and `window.apply_grid_scale()` rebuilds the
  metric-dependent views live — the list starts with `home`, and the Big Grid
  and Visualiser are deliberately left out. Preferences → Appearance has the
  **Grid size** row.
- **Warning:** `TRACK_COLUMNS` is read positionally into `Track` (no per-row
  dict, for 9,000-song queries). Its order must match the `Track` field order
  after the DB-backed fields — append new fields at the end.

## Home, mixes and suggestions

- Home is the first sidebar item and the default view (`window._current_view =
  "home"`). `views/home.py` builds every shelf in `reload()` from SQLite only:
  Continue listening (`_resume_card`, built from the player's queue and
  position), Jump back in
  (`db.recent_albums`), Made for you (`recommend.available_mixes`), Your
  playlists (`db.playlists`), Recently added (`db.recently_added_albums`) and
  Favourite artists (`db.favorite_artists`). Empty shelves are omitted; a
  library with no tracks shows the welcome page instead. Shelves are horizontal
  `Gtk.ScrolledWindow`s with the `home-shelf` class, using `ui_scale.Metrics`.
- `widgets/collection_card.py` draws `CollectionCard`, the 2×2 art mosaic used
  for mix and playlist cards. `update(title, subtitle, art_paths, tracks)` is
  the whole API; the play overlay plays the card's tracks and the `⋯` button is
  the only permanent chrome. Album and artist shelves use `AlbumTile` and
  `HomeArtistCard` instead.
- Home is rebuilt by `window.apply_grid_scale()`; the Big Grid and Visualiser
  keep their own scale and must never be rebuilt from Home or zoom changes.
- `recommend.py` is the local recommendation engine: no assistant, no network,
  no API key. Its output is deterministic for a library state (seeded RNG plus
  a small jitter), and every path reads at most `MAX_POOL = 2000` tracks.
  `mix_tracks()` knows `on_repeat` (`db.most_played`), `forgotten` (favourites or
  four-star-plus, unplayed for `FORGOTTEN_DAYS = 60`), `decade` and `genre`
  (from the last 30 seeds) and `library` (a shuffled all-local fallback).
  Unknown kinds or missing history return `[]`.
- `available_mixes(db, limit=4)` offers On repeat, Forgotten favourites, a
  decade mix and a genre mix, skipping anything under `MIN_MIX_TRACKS = 8`, and
  appends **Your library** when history is too thin. Home shows four.
- `queue_suggestions(db, limit=5)` and `more_like(db, seed, limit=10)` exclude
  the caller's ids and recent plays; `more_like` also excludes the seed and
  `queue_suggestions` bans recent skips. Scoring adds
  artist/genre/year/rating/favourite/play bonuses, penalises recent plays and
  skips, and caps two tracks per artist and three per album.
- Never call the assistant from `recommend.py`; the Listening dialog layers the
  optional Ask Musika on top of the local lists.
- **Suggestions never append or autoplay.** A track is queued only from an
  explicit click — a row's Queue, **Queue all**, or **More like this** — and only
  plays from Play. The same rule applies to mixes and restored queues.

## Playback memory

- `playback_state.py` owns `PlaybackState(library, player)`. It listens to
  `queue-changed`, `track-changed`, `position-changed` and `stopped`, throttles
  position saves to `POSITION_SAVE_SECONDS = 5`, and snapshots the queue ids,
  index and position. `window.py` constructs it at startup, restores on
  `GLib.idle_add`, and saves once more when the window closes.
- State lives in the single-row `playback_state` table (`id = 1`, `queue` as a
  JSON id list, `"index"`, `position`, `updated_at`), through
  `Database.save_playback_state()` / `load_playback_state()` /
  `clear_playback_state()`. An empty snapshot deletes the row.
- `restore()` drops ids that are no longer in the library and filters out
  streams and radio, clamps the index and position, then calls
  `Player.restore_queue(tracks, index, position)`, which reconstructs the queue
  **paused** and applies the seek after preroll. There is no autoplay; the
  window toasts “Queue restored — press play to continue”.
  `RESTORE_GRACE_SECONDS = 1` ignores the early position ticks so they cannot
  overwrite the saved position before the seek lands.

## Listening dialog and queue suggestions

- The player-bar sparkle is `PlayerBar._build_listening_button`: a 34 px flat
  circular `utility-button` with the tooltip “Listening suggestions · Ask
  Musika”, placed before the queue button. It calls `window.open_listening()`,
  which opens `widgets/listening_dialog.py` (`ListeningDialog`, an `Adw.Dialog`).
- The dialog's local sections are computed from SQLite before anything remote:
  **Suggested next** (5), **More like this** (8, for the current track) and
  **Start a mix** (the `available_mixes` menu, which replaces the queue with a
  30-track mix). Rows have Play and Queue; each section has **Queue all**.
- **Ask Musika** is one `Assistant(self.library.config)` run with a context
  prompt; the returned card renders inline. With no OpenCode install, model or
  API key it only adds a short status message — the local rows stay usable.
  This is the only part of the dialog that leaves the machine.
- The queue popover's Suggested next (`player_bar._refresh_suggestions`) is
  rebuilt lazily, keyed on `_queue_signature`, and only while the popover is
  open. It asks `recommend.queue_suggestions` for five local tracks and
  excludes the current song and everything queued.
- The song menu's **More like this** (`widgets/menus.py`) calls
  `recommend.more_like(..., limit=10)` and enqueues the result with
  `player.enqueue(tracks, next_up=True)`.
- Every suggestion surface is display-only until acted on: the queue popover,
  the Listening dialog and Home mixes never append to the queue or start
  playback on their own. Enqueue from a click, play only from Play.

## Long lists and the letter bubble

- A virtualised `Gtk.ListView` must own its `Gtk.ScrolledWindow`; do **not**
  nest it inside another page scroller. `ArtistsView` now uses the same pattern
  as `TrackList` (header + clamped content + list scroller), which fixed the
  list stopping after the first screenful.
- `widgets/letter_popup.py` provides `LetterPopup`, `initial_for()` and
  `index_for_scroll()`. `ArtistsView` connects its list adjustment to the
  bubble; `TrackList` does the same when constructed with `letter_key` and
  `SongsView` passes `title`, `artist` or `album` only. Other sort keys show no
  bubble because the list is not alphabetical.
- Row height is estimated from `Metrics.row_height` plus row padding; the bubble
  is a display aid, not a precise index. It hides after `HIDE_AFTER_MS = 700`
  and never receives input.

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
  stores the offset in `lyrics_offset`. Parsed local lyrics are kept in a small
  LRU keyed by media + `.lrc` mtimes, and `Lyrics.index_at()` uses precomputed
  timestamps.
- `lrclib.py` is the optional web lyrics path: `/api/get` by track signature,
  `/api/search` fallback, and `/api/get/{id}` for an `https://lrclib.net/tracks/<id>`
  URL or numeric ID. It identifies itself with a User-Agent, honours
  `Retry-After`, and writes a per-track JSON cache under `cache_dir()/lyrics`
  keyed by path + media mtime/size. Local lyrics always win; the dialog only
  fetches on an explicit button/menu action, on a worker. Fetched lines are
  marked `LRCLIB · synced` or `LRCLIB · cached`.
- Performance rules: `TrackRow` updates density from `do_size_allocate`, not a
  per-row frame tick. `Player._tick` updates position at 1 Hz and stays quiet
  while paused. `CoverStore` keeps at most 96 textures and 48 pixbufs; the Big
  Grid keeps at most 96 textures. `low_memory` (default on) sets
  `GSK_RENDERER=cairo` and `GDK_DEBUG=gl-disable` in `__main__.py` before GTK
  loads; `widgets/cover.py` then draws cached pixbufs in a `Gtk.DrawingArea`
  instead of `Gtk.Picture` textures, and the level bars stay static. This cuts
  RSS by ~90 MB and avoids both the llvmpipe render-thread spike and the Cairo
  texture-repaint spike. Users can disable it in Preferences and restart. The
  `musika` wrapper sets `MALLOC_ARENA_MAX=2` for another ~15 MB. Do not
  reintroduce a per-row tick, a 5 Hz position repaint, or an unbounded
  image/texture cache.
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

`get_recent_plays` is MCP-only (the CLI has no equivalent). It returns
`{"tracks": [...], "skipped": [...]}`, newest first, with `play_count` and
`last_played` on each track; `limit` is coerced to 1–50. `TracksCard` renders the
result with **Play all** and **Queue all**, and nothing is queued until one is
clicked.

Configuration for OpenCode: see `opencode.example.jsonc` or use

```bash
opencode mcp add musika -- /home/rob/Desktop/Musika/musika-mcp
```

## Device sync (desktop, 1.6)

- `src/musika/sync/` holds `hashes.py` (streaming SHA-256 with an
  mtime/size-keyed cache in `sync_hashes`), `selection.py` (`Selection` union of
  all/playlists/albums/artists), `manifest.py` (`musika-sync/1` payload),
  `pairing.py` (one-time 120 s QR codes), `server.py` (threaded local HTTP),
  `manager.py` (plan/run records) and `merge.py` (curation LWW).
- Wire contract: `docs/sync-protocol.md`; the stdlib harness is
  `tests/sync_harness.py` and the pinned HMAC vector must never change without
  a `musika-sync/2`.
- New tables: `sync_devices`, `sync_profiles`, `sync_hashes`, `sync_reports`,
  `sync_runs`, plus additive `curation_updated_at` on tracks/albums/artists.
  Migrations are additive; no rescan.
- Security rules: the DB stores only the derived HMAC key
  (`sha256(secret)` hex), never the raw pairing secret; the secret appears only
  in the pairing response. No secret, signature, nonce or body in URLs or logs.
  Timestamps are ±300 s and nonces are single-use. HTTP is LAN-only on trusted
  networks; never expose the port to the internet.
- Files are identified by content SHA-256, never by path. Streams, radio,
  missing and unreadable files are excluded and reported.
- Both per-file caches live in the DB and are mirrored in memory for the life
  of the process (`Database.sync_hashes()`, `Database.sync_lyrics()`): the
  returned maps are live and read-only, updated by `set_sync_hash()` /
  `set_sync_lyric()`. Re-reading them per track made a 9,000-track manifest
  O(n²); `warm_hash_cache()` runs at server start so the first manifest is
  quick. The phone's read timeout is 120 s because a cold manifest is slow.
- UI: `views/devices.py` (Devices page), `widgets/pair_device.py` (QR dialog),
  `widgets/sync_progress.py`. All network/IO runs on workers; the GTK loop only
  marshals results. Preferences → Library has the Sync group.
- Deletion only mirrors on the phone, only after a complete manifest, and only
  inside the app-managed folder. The desktop library is never deleted.
- USB sync is `sync/adb.py` plus the window's `prepare_usb_tunnel()`: the same
  server, reached by the phone at `127.0.0.1:PORT` through
  `adb reverse tcp:PORT tcp:PORT`. `sync_port` is persisted so the stored
  loopback URL survives restarts. The tunnel is attempted on launch whenever
  any phone is paired (silent when the cable is out), and the phone retries
  `127.0.0.1:<same port>` when its saved LAN address fails, so USB needs no
  re-pairing. `adb` is found via `adb_path`, `MUSIKA_ADB`, `ANDROID_HOME`,
  `~/Android/Sdk`, `PATH`.

## Musika Mobile (Android, 1.6)

- `mobile/` is a separate Gradle project: Kotlin, Jetpack Compose, Material 3,
  Media3, Room, Paging 3, Coil, OkHttp, kotlinx.serialization. Contract and
  versions: `mobile/README.md`; build/install: `docs/build-android.md`.
- Build with `source scripts/android-env.sh` then
  `bash scripts/build-android.sh debug`. The debug APK is signed with the debug
  key and installs over `adb install -r`; the unsigned release APK does not.
- `data/`: Room is the index, files are the source of truth. `LibraryStorage`
  is the only file resolver and confines paths to the app-managed
  `Android/data/io.github.musika.mobile/files/Music/Musika/` root. Track
  identity is the SHA-256 `hash`. No broad storage permissions.
- `playback/`: `PlaybackService` (`MediaSessionService`) owns ExoPlayer;
  `PlaybackController` is the only UI seam. Queue/shuffle/repeat logic is the
  pure `QueueStateMachine` with JVM tests.
- `sync/`: `SecureStore` (EncryptedSharedPreferences + Keystore) keeps the
  device id/secret; `SyncClient` signs with the derived key; `Downloader`
  resumes `.part` files, verifies SHA-256 and renames atomically;
  `ApplyContent` mirrors playlists/art/lyrics and deletes only into `.trash`
  after a complete manifest; `SyncService` is a foreground `dataSync` service;
  `CurationReport` batches ratings/favourites/play counts.
- Keep the pinned HMAC vector in `SyncProtocolTest` green; it is the bridge to
  the desktop protocol.
- Tests: `cd mobile && ./gradlew :app:testDebugUnitTest` (JVM);
  `:app:connectedDebugAndroidTest` needs an emulator/device.
