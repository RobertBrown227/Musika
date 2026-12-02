<div align="center">

<img src="data/icons/hicolor/256x256/apps/io.github.musika.Musika.png" width="112" alt="Musika">

<h1>Musika</h1>

**A calm, native music player for the music you already own.**

GTK 4 · libadwaita · GStreamer · SQLite — no account, no telemetry, nothing to
sign in to.

[![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![GTK](https://img.shields.io/badge/GTK-4-3584E4?logo=gtk&logoColor=white)](https://gtk.org)
[![libadwaita](https://img.shields.io/badge/libadwaita-1.5%2B-9141AC)](https://gnome.pages.gitlab.gnome.org/libadwaita/)
[![Platform](https://img.shields.io/badge/platform-Linux-FCC624?logo=linux&logoColor=black)](#requirements)
[![License](https://img.shields.io/badge/license-GPL--3.0--or--later-3DA639)](https://www.gnu.org/licenses/gpl-3.0.html)

</div>

---

Point Musika at a folder and it reads the tags, caches the cover art and keeps
the library in sync. It is built for big local collections: fast scanning,
search that suggests as you type, and album pages that take their colour from
the cover. There is a full MilkDrop-compatible visualiser, an assistant that can
play, queue and build playlists for you, and — if you ask for something you do
not own — it can look it up on YouTube and play it without leaving the app.

![Musika showing a library of 625 albums](screenshots/startup-albums.png)

## Fixes in V1.2.3

- **Radio tiles play again.** Adding the favourite heart briefly dropped the
  tile's activation callback; clicking a station once more starts the stream,
  while the heart still toggles without starting playback.

## New in V1.2.2

- **Favourite radio.** Heart any station from the Radio page. Favourite
  stations get a **Radio** tab on Favourites and a **Favourite radio** shelf on
  Home, so live stations sit alongside albums and mixes.

## New in V1.2.1

- **Long-list scrolling.** The Artists list now owns its own scroller, so it
  keeps working past the first screenful instead of stopping mid-alphabet.
- **Letter bubble.** The full Artists and Songs lists show a large current
  letter while you scroll. Songs shows it for Title, Artist and Album sorts;
  lists sorted by duration, year or date do not pretend to be alphabetical.

## New in V1.2

- **Home.** The app now opens on **Home**, a front door built entirely from your
  own library: **Continue listening**, **Jump back in** (recent albums), **Made
  for you** (mix cards), **Your playlists**, **Recently added** and **Favourite
  artists**. Shelves scroll horizontally, respect the grid size, and disappear
  when the library has nothing to put in them.
- **Playback memory.** Musika saves the queue, the current song and how far into
  it you got, and puts them back when you reopen the app — paused, at the saved
  position. Nothing starts on its own; press play to carry on. Missing files and
  streamed tracks are dropped from the restored queue rather than breaking it.
- **Smart mixes.** **Made for you** builds **On repeat**, **Forgotten
  favourites** (loved but untouched for 60 days), a **decade** mix and a **genre**
  mix from your history, all computed locally. Mix cards use a 2×2 mosaic of
  their artwork with a play overlay and a `⋯` menu, so a mix can be played,
  queued or saved as a playlist. A library with tracks but little listening
  history gets a **Your library** mix instead of an empty shelf.
- **More like this.** The song menu queues ten related local tracks after the
  current one, chosen from the same artist, genre and era while avoiding what you
  just played.
- **Suggested next.** The queue popover now suggests five tracks to follow the
  queue, excluding the current song, anything already queued, recently played
  songs and recent skips. It is a suggestion only: nothing is appended or played
  until you click a song or **Queue all**.
- **Listening / Ask Musika.** A sparkle button at the right of the player bar
  opens a compact dialog with **Suggested next**, **More like this** and **Start a
  mix** (which replaces the queue with a 30-track mix). These are instant and
  need no OpenCode install or API key. **Ask Musika** is the optional part: it
  sends the request to the assistant and renders the result as a card. If the
  assistant is not configured or fails, the local suggestions stay put.

## New in V1.1

- **Actions where you are.** Song and artist rows carry a heart, a single star
  that opens a five-star popover, and a `⋯` menu. Album covers reveal a compact
  heart and `⋯` on hover or keyboard focus, so the artwork stays clean; the
  rating badge below the cover keeps its state visible. Row hearts and stars
  stay visible once a song or artist is marked.
- **One menu everywhere.** Right-click, the `⋯` button and the keyboard Menu key
  open the same menu. It covers play, play next, queue, add to playlist, go to
  album or artist, and **Find covers** / **Find live versions**, which now work
  for songs, albums and artists rather than only from an album page.
- **Artist favourites.** Heart an artist from its row or its page and it appears
  in a new **Artists** tab on Favourites, next to favourite albums and songs.
- **Consistent grids and zoom.** Albums, compilations, radio and favourites use
  one tile size, cover radius, gap and label layout, and artist and song lists
  share the same cover size and row height. Grid size scales from 80% to 140%
  in **Preferences → Appearance**, or with `Ctrl+=` / `Ctrl+-` / `Ctrl+0`. The
  Big Grid keeps its own full-screen scale.
- **Keyboard and display polish.** Focus rings are visible in light and dark,
  transitions follow the system reduced-motion setting, and action clusters,
  row density and spacing tighten at 720 px wide. Track rows, album tiles and
  artist rows share one set of contextual components.

## New in V1.05

- **Listening history.** Musika now remembers what you play: a **History** page
  with **Recently played** and **Most played**, play counts and last-played
  times. A play is counted when you reach half the track (between 20 seconds
  and 4 minutes), so counts update while you listen; each song row also shows
  its `N×` play count. Skips are recorded separately, and history can be
  cleared from Preferences.
- **Smart playlists.** Build a playlist from rules — genre, year, rating,
  favourite, play count, last played, date added, duration — with all/any
  matching, sort and limit. Smart playlists update themselves and are marked in
  the playlist list. Also available from the CLI and MCP.
- **Lyrics.** Press the lyrics button in the player bar to read embedded lyrics
  or a `.lrc` file next to the track. Timed lyrics highlight the current line,
  scroll along with playback, and can be nudged ±0.5 s.
- **Queue editing.** Reorder, remove or clear upcoming tracks in the queue, and
  save the current queue as a playlist.
- **Relink missing files.** Library Health can point a missing track at its new
  location, keeping ratings, playlists and history intact.
- **Byte-level duplicates.** Duplicate detection now hashes files that share a
  size, so only genuinely identical copies are grouped. **Keep this** removes
  the other copies from the library, never from disk.
- **Multi-select songs.** Tick the boxes in Songs or Favourites (or a playlist)
  to reveal a selection bar with **Play**, **Queue**, **Add to playlist** and
  **Remove**.
- **Fixes.** Track columns for ReplayGain and play statistics no longer overlap
  the stream/radio fields, so tagged files cannot be mistaken for streams.

## New in V1.04

- **Preferences.** <kbd>Ctrl</kbd>+<kbd>,</kbd> opens one window for library
  folders, playback, the visualiser, streaming and appearance. Everything that
  used to mean editing `config.json` is now in the UI.
- **Remove music folders.** The Library tab lists each folder with its song
  count and a remove button. Removing a folder only changes Musika; the audio
  files are never touched.
- **Playlist editing.** Drag songs to reorder them, Ctrl/Shift-click to select
  several and play or remove the selection, and import/export **M3U** playlists
  from the playlist header.
- **ReplayGain.** Read track and album gain tags at scan time and level playback
  per track or per album, with an Off switch that bypasses the filter entirely.
- **Gapless playback.** Local files hand over to the next queued track without a
  silent gap; streaming tracks keep the existing download-ahead behaviour.
- **Sleep timer.** Under the main menu: 15, 30, 45 or 60 minutes, or **End of
  track**. Playback fades out over two seconds and the volume is restored.
- **Visualiser extras.** Fullscreen with <kbd>F11</kbd> or the new button
  (<kbd>Esc</kbd> exits), and an auto-advance interval in Preferences.
- **Streaming cache controls.** See how much downloaded YouTube audio is on
  disk, set the limit and clear it from Preferences.
- **Library health.** A new page lists files that have disappeared and groups of
  tracks that look like the same recording. Rows can be removed from the library
  without deleting anything on disk.

## New in V1.03

- **Visualiser.** The procedural page is gone: the **Visualiser** is now a real
  MilkDrop-compatible preset engine (Butterchurn over WebGL) with **395 community
  presets**. Open the browser for a screenshot grid of every preset with search,
  **Featured** picks and a **Favourites** tab; star any preset and it comes back
  next time. Previous / next / random controls sit in the top bar, and the image
  freezes when playback stops instead of spinning in silence. Press
  <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd> or pick **Visualiser** in the
  sidebar.
- **Colour from the cover.** The seek bar, the small now-playing level bars and
  the play/pause button are tinted with a two-hue gradient sampled from the
  current album art — a flat dominant colour when paused, the gradient while
  playing. Covers without a usable hue fall back to the brand cyan/magenta, and
  the icon colour flips for contrast on bright artwork.

## New in V1.02

- **10-band equalizer.** Open it from the player bar or <kbd>Ctrl</kbd>+<kbd>E</kbd>.
  Choose a preset or drag the ten bands into a custom curve, then save it with a
  name. The EQ bypasses completely when switched off.
- **109 live radio stations.** Every Global and BBC station, with its logo,
  grouped by network. Stations are searchable from the main search box and play
  directly in the player bar with a **LIVE** indicator.
- **A new icon and player bar.** A glassy neon app icon, circular transport
  controls, a glowing seek bar with scrub-time preview, and a small now-playing
  level indicator.
- **Faster everywhere.** Cover art loads off the UI thread, thumbnails are cached
  on disk, the big grid only decodes visible tiles, the album grid pages in as
  you scroll, and song queries are lighter.
- **Search polish.** Radio results join songs, albums and artists in the search
  popover, and genre titles such as **R&B** render correctly.

## New in V1.01

- **Refine playlists with the assistant.** Ask it to improve a playlist and it
  proposes songs to add or remove in a review card. Nothing changes until you
  press **Apply changes**. The **Refine** button on a playlist page starts the
  conversation with that playlist already in context.
- **Find covers and live versions.** Every album page now ends with **Find
  covers** and **Find live versions** buttons, which search YouTube and open
  playable results without leaving the app.
- **Better song suggestions.** The assistant can exclude songs already in a
  playlist, so suggestions for additions stay fresh.

## Highlights

- **Everything local.** One SQLite file, your files, your tags. Nothing leaves
  the machine unless you ask the assistant to search YouTube.
- **Built for a real library.** 9,000 songs on a laptop: incremental scans,
  pre-scaled artwork, a virtualised song list, a pannable art wall.
- **Looks like it belongs.** libadwaita widgets, light and dark, album pages
  tinted with their cover, and a player bar that follows the artwork too.
- **Honest automation.** A JSON CLI, an MCP server, and an assistant that shows
  you what it is about to do — with a Save button before anything is written.

## Features

### Home and listening

- **Home** — the default view: Continue listening, Jump back in, Made for you,
  Your playlists, Recently added and Favourite artists, all read from the local
  library. Empty sections are omitted, and a brand-new library shows the welcome
  page instead.
- **Mixes** — On repeat, Forgotten favourites, decade and genre mixes generated
  from play counts, ratings, favourites and recent listening, with a library mix
  as the fallback. Play, queue or save any mix as a playlist from its card.
- **Playback memory** — the queue and position are saved as you listen and
  restored paused on the next launch. Regular files only; radio and YouTube
  streams are not remembered.
- **Suggestions** — five **Suggested next** tracks in the queue popover and ten
  **More like this** songs from the song menu, queued only when you ask. The
  **Listening** dialog adds **Start a mix** and the optional **Ask Musika**
  assistant, with the local suggestions always shown first.

### Library

- **Scanning** — any number of folders, recursive, incremental (unchanged files
  are skipped by mtime and size), on a background thread with a progress footer.
- **Metadata** — title, artist, album artist, album, track and disc numbers,
  genre, sub-genre, year, duration, bitrate, sample rate and channels, read with
  `mutagen`.
- **Compilations** — albums credited to *Various Artists* get their own page and
  a badge in the grid while every track keeps its real artist. Multi-disc
  releases group under one album.
- **Cover art** — embedded ID3/FLAC/MP4/Ogg art, falling back to `cover.jpg`,
  `folder.jpg` or `front.*` next to the files. Scaled and cached under
  `~/.cache/musika/covers`.
- **Artist images** — portraits cached in `~/.cache/musika/artists`, shown as
  avatars with an initials fallback.
- **Folder management** — add or remove music folders from Preferences. Removing
  one drops its tracks from the library and never deletes files.
- **Library health** — find tracks whose files have vanished and files that are
  byte-identical. Relink moved tracks without losing ratings or playlists;
  removing a row only changes the library, never the disk.
- **Browse** — Home, Albums, Radio, Favourites, History, Big Grid, Visualiser,
  Compilations, Songs, Artists, Genres, Playlists and Library Health, all
  sharing one navigation stack, so opening an album and pressing back returns
  you exactly where you were.
- **Listening history** — play counts and last-played dates, with Recently
  played and Most played lists and an `N×` marker on each played song. Plays
  are written as soon as the listening threshold is reached, so an open
  History page updates during playback. Skips are tracked but not counted as
  plays; everything can be cleared from Preferences.

### Find and play

- **Global search** — a field in every header with live, grouped suggestions for
  artists, albums, songs, genres and playlists. Enter opens the full results.
- **Playback** — GStreamer `playbin`: play/pause, next/previous, seek, volume,
  mute, shuffle, repeat off/all/one and a visible play queue. Local tracks can
  play gaplessly, and **ReplayGain** levels track or album loudness when the
  files carry gain tags.
- **10-band equalizer** — toggle it from the player bar, choose a preset
  (Flat, Rock, Jazz, Bass Boost, Vocal and more), or drag the bands to build a
  custom curve. Custom curves are saved automatically and can be named as
  presets.
- **Playlists** — create, rename, delete, play or shuffle. Drag songs to reorder,
  Ctrl/Shift-click for batch removal, and import or export **M3U** playlists.
  **Smart playlists** build themselves from rules (genre, year, rating,
  favourite, play count, last played, added, duration) with any/all matching,
  sort and limit. Right-click any song to add it to a playlist, play it next, or
  queue it. **Refine** on a playlist asks the assistant for additions and
  removals, shown as a reviewable card.
- **Multi-select** — tick boxes in Songs, Favourites or a playlist and use the
  selection bar to play, queue, add to a playlist or remove in one go.
- **Queue editing** — reorder or remove queued tracks, clear everything upcoming,
  and save the queue as a playlist.
- **Lyrics** — read embedded lyrics or a same-name `.lrc` file from the player
  bar, with synced highlighting and a timing offset. Lyrics are never fetched
  online.
- **Contextual actions** — hover a song, album cover or artist row, or move
  keyboard focus to it, to reveal a heart and a star that opens a rating
  popover. The `⋯` menu button is always visible and opens the same menu as
  right-click and the keyboard Menu key.
- **Covers and live versions** — **Find covers** and **Find live versions** in
  the menu for any song, album or artist search YouTube and open playable
  results. Album pages keep the same two buttons.
- **Ratings and favourites** — five-star ratings and a heart for albums and
  songs, a heart for artists, and a Favourites page with Albums, Artists and
  Songs tabs. Anything rated or favourited stays marked in every list.
- **Big Grid** — the whole collection as a gap-free wall of covers that pans when
  the pointer reaches an edge.
- **Mini player** — <kbd>Ctrl</kbd>+<kbd>M</kbd> for a compact window with cover,
  seek and transport controls.
- **Tray and media keys** — a StatusNotifierItem (play/pause, next, previous,
  show, mini player, quit) and MPRIS v2, so keyboard media keys, desktop media
  widgets and `playerctl` all work.
- **Sleep timer** — stop after 15–60 minutes or at the end of the current track,
  with a short fade rather than an abrupt cut.

### Visualiser

- **Real MilkDrop presets** — Butterchurn, the JavaScript MilkDrop engine, runs
  in a WebKitGTK 6 canvas. All four community preset packs are bundled, giving
  **395 unique presets**; nothing is downloaded at runtime.
- **Browse by screenshot** — the panel shows a rendered thumbnail of every
  preset, with **Featured**, **Favourites** and **All visualisers** sections and
  a filter field. Click a card to load it; the current preset stays outlined.
- **Favourites** — the star on any card (or the **★ Favourites** tab) keeps a
  shortlist. Favourites and the last preset are saved in the config.
- **Controls** — previous, next and random in the top bar, plus fullscreen
  (<kbd>F11</kbd>, <kbd>Esc</kbd> to leave). Playback pauses the animation, and
  leaving the page stops the render loop and the spectrum tap. **Auto-advance**
  in Preferences changes preset every few minutes.

### Radio

- **109 live stations** — LBC, Heart, Capital, Smooth, Radio X, Classic FM, Gold,
  Riviera and every BBC national and local station, with the RayDeehOh station
  catalog and logos.
- **Live playback** — the bottom bar switches to a **LIVE** indicator; play,
  pause, volume and the equalizer still work. Radio is streamed, never
  downloaded or added to your library.
- **Searchable** — station names and networks appear in the global search
  alongside your music. Station logos are used only to identify their stations;
  provenance and licences are in `data/radio/CREDITS.md`.

### Assistant

- **Ask in plain language** — <kbd>Ctrl</kbd>+<kbd>K</kbd> opens the assistant:
  “play something ambient”, “make a playlist of folk tracks”, “what's playing?”.
- **Cards, not paragraphs** — suggestions arrive as real lists with Play and
  Queue buttons. A playlist idea arrives as a draft with a **Save playlist**
  button; refining an existing one arrives with Add/Remove sections and an
  **Apply changes** button. Nothing is written until you click.
- **YouTube fallback** — ask for an album you do not own and the assistant shows
  matching videos and playlists with thumbnails, playable in the player with
  working seek and queue. Audio is cached outside your library.

### Automation

- **`musika-cli`** — JSON in, JSON out, for scripts and agents.
- **`musika-mcp`** — the same operations as an MCP server, so any MCP client can
  drive the library.

## Screenshots

<table>
  <tr>
    <td width="50%">
      <img src="screenshots/big-grid.png" alt="Big Grid">
      <p><b>Big Grid</b> — the entire collection, edge to edge.</p>
    </td>
    <td width="50%">
      <img src="screenshots/album-colour-dark.png" alt="Album page">
      <p><b>Album pages</b> — tinted with the dominant colour of the cover.</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="screenshots/search.png" alt="Search results">
      <p><b>Search</b> — one field for songs, albums, artists and genres.</p>
    </td>
    <td width="50%">
      <img src="screenshots/favourites-albums.png" alt="Favourites">
      <p><b>Favourites</b> — loved albums, loved songs, best rated.</p>
    </td>
  </tr>
</table>

<details>
<summary><b>More screenshots</b></summary>

<br>

<table>
  <tr>
    <td width="50%">
      <img src="screenshots/album-ratings.png" alt="Album page with ratings">
      <p><b>Ratings</b> — stars and a heart on albums and songs.</p>
    </td>
    <td width="50%">
      <img src="screenshots/assistant-empty.png" alt="Assistant">
      <p><b>Ask Musika</b> — suggestions to get started.</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="screenshots/artists.png" alt="Artists">
      <p><b>Artists</b> — portraits with an initials fallback.</p>
    </td>
    <td width="50%">
      <img src="screenshots/songs.png" alt="Songs">
      <p><b>Songs</b> — every track, sortable and searchable.</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="screenshots/album-colour-light.png" alt="Album page in the light theme">
      <p><b>Light theme</b> — same colour logic, lighter palette.</p>
    </td>
    <td width="50%">
      <img src="screenshots/favourites-songs.png" alt="Favourite songs">
      <p><b>Favourite songs</b> — the other side of Favourites.</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="screenshots/search-popover.png" width="300" alt="Search suggestions">
      <p><b>Live suggestions</b> — artists, albums, songs and genres as you type.</p>
    </td>
    <td width="50%">
      <img src="screenshots/library-health.png" alt="Library health">
      <p><b>Library health</b> — missing files and possible duplicates.</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="screenshots/preferences.png" alt="Preferences">
      <p><b>Preferences</b> — folders, playback, visualiser, streaming, appearance.</p>
    </td>
    <td width="50%">
      <img src="screenshots/smart-playlist.png" alt="Smart playlist rules">
      <p><b>Smart playlists</b> — rules, matching, order and limit.</p>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="screenshots/history.png" alt="Listening history">
      <p><b>History</b> — recently played and most played, kept on this device.</p>
    </td>
    <td width="50%"></td>
  </tr>
</table>

</details>

## Requirements

- Linux with a GTK 4 desktop (GNOME, or anything with libadwaita)
- Python 3.11+
- GTK 4 ≥ 4.10, libadwaita ≥ 1.5, PyGObject, `mutagen`
- GStreamer 1.0 with the base, good, bad and ugly plugin sets
- Optional: `yt-dlp` for the assistant's YouTube search and playback
- Optional: WebKitGTK 6 (`gir1.2-webkit-6.0` on Debian/Ubuntu) for the
  visualiser; without it the page shows the install command instead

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

No install step is needed — the launcher sets `PYTHONPATH=src` for you. The
equivalent explicit form is `PYTHONPATH=src python3 -m musika`.

To install it for the current user (launchers, desktop entry and icon):

```bash
./tools/install-local.sh
```

This symlinks `musika`, `musika-cli` and `musika-mcp` into `~/.local/bin`,
installs the desktop entry, copies the icon into
`~/.local/share/icons/hicolor`, and installs the radio and visualiser assets. If
the WebKitGTK 6 GIR bindings are missing system-wide it fetches the small
typelibs into `~/.local/share/musika/webkit6` for the current user, so no sudo
is needed.

### First steps

1. Click **Add Music Folder** and pick a directory.
2. The scan runs in the background; the sidebar footer shows progress.
3. Click an album or a song to play. Right-click a song for the context menu.
4. <kbd>Ctrl</kbd>+<kbd>F</kbd> to search, <kbd>Ctrl</kbd>+<kbd>,</kbd> for
   Preferences, <kbd>F9</kbd> to hide the sidebar, <kbd>Ctrl</kbd>+<kbd>K</kbd>
   for the assistant, <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd> for the
   visualiser.

### Where things live

| What          | Where                                    |
|---------------|------------------------------------------|
| Library DB    | `~/.local/share/musika/library.db`       |
| Settings      | `~/.config/musika/config.json`           |
| Cover cache   | `~/.cache/musika/covers/`                |
| Cover thumbnails | `~/.cache/musika/covers/thumbs/`      |
| Artist images | `~/.cache/musika/artists/`               |
| YouTube cache | `~/.cache/musika/streams/`               |
| Radio stations | `~/.local/share/musika/radio/`           |
| Visualiser assets | `~/.local/share/musika/milkdrop/`    |
| WebKit typelibs (if fetched) | `~/.local/share/musika/webkit6/` |
| API keys      | system keyring, or `~/.config/musika/secrets.json` (mode 0600) |

### Keyboard shortcuts

| Keys | Action |
|------|--------|
| <kbd>Ctrl</kbd>+<kbd>F</kbd> | Search |
| <kbd>Ctrl</kbd>+<kbd>,</kbd> | Preferences |
| <kbd>Ctrl</kbd>+<kbd>K</kbd> | Open the assistant |
| <kbd>Ctrl</kbd>+<kbd>E</kbd> | Equalizer |
| <kbd>Ctrl</kbd>+<kbd>P</kbd> | Play / pause |
| <kbd>Ctrl</kbd>+<kbd>→</kbd> / <kbd>←</kbd> | Next / previous track |
| <kbd>Ctrl</kbd>+<kbd>R</kbd> | Rescan the library |
| <kbd>Ctrl</kbd>+<kbd>M</kbd> | Mini player |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd> | Visualiser |
| <kbd>F9</kbd> | Show / hide the sidebar |

## The visualiser

The **Visualiser** page is a real MilkDrop engine, not a procedural imitation.
[Butterchurn](https://github.com/jberg/butterchurn) runs in a WebKitGTK 6
`WebView`; Musika feeds it the GStreamer spectrum of whatever is playing,
including radio and YouTube.

- **395 presets** from the base, Extra, Extra2 and MD1 packs are bundled under
  `data/milkdrop/` and installed with the app, so it works offline.
- **The browser** opens from the list button in the visualiser's top bar. Every
  preset has a rendered screenshot; the panel has **All** and **★ Favourites**
  tabs, a filter field, and **Featured** and **Favourites** sections.
- **Persistence.** The last preset is stored as `milkdrop_preset`; starred
  presets live in `milkdrop_favourites`.
- **Regenerate thumbnails** if you change the featured list:

  ```bash
  xvfb-run -a env PYTHONPATH=src python3 tools/shoot-milkdrop-previews.py
  ```

  `--featured` limits it to the curated set; `--force` re-renders existing files.

Licensing and provenance for the engine, presets and logos are recorded in
`data/milkdrop/CREDITS.md`.

## The assistant

Press <kbd>Ctrl</kbd>+<kbd>K</kbd> or click **Ask Musika** in the sidebar. Each
request runs [OpenCode](https://opencode.ai) against a dedicated agent
(`.opencode/agents/musika.md`) that can only use the `musika_*` tools — it cannot
read files or run shell commands.

What makes it more than a chat box: tool results come back as **cards** rather
than text, so the assistant shows its work instead of describing it.

<p align="center">
  <img src="screenshots/assistant-cards.png" width="470" alt="Assistant cards: song suggestions, a playlist draft and YouTube results">
</p>

| The assistant asks for… | You get |
|---|---|
| `show_tracks` | A song list with one-click **Play** and **Queue** |
| `propose_playlist` | A track list with **Save playlist**, **Play**, **Not this time** — nothing is written until you save |
| `propose_playlist_update` | Add/Remove sections with **Apply changes**, **Preview**, **Not this time** — nothing is written until you apply |
| `find_online` | YouTube videos and playlists with thumbnails, duration and **Play / Copy / Open** |
| `play_online` | The link plays in Musika's own player and queue |

**YouTube.** Search and playlist listing are metadata only. Playing a link
fetches the audio with `yt-dlp` into `~/.cache/musika/streams` and plays that
file — YouTube's own streams cannot be scrubbed through GStreamer, and their
direct URLs start returning `403` after a minute. A cached track replays
instantly and seeks normally, and the next queued track is fetched in the
background. Nothing is written to your music folders; the cache is pruned to
`stream_cache_mb` (default 2048 MB). Preferences → **Streaming** shows how much
is on disk and can clear it in one click.

Install `yt-dlp` with `pipx install yt-dlp`, or point Musika at it with
`ytdlp_bin` in the config or the `MUSIKA_YTDLP` environment variable.

The assistant needs the **OpenCode CLI**. Musika looks in `PATH` and the usual
install locations (`~/.opencode/bin`, `~/.local/bin`, `~/.bun/bin`); you can also
paste a path under **AI Providers → OpenCode executable**. Pick a model from the
dropdown under the chat — the default `Auto` may hit free-tier limits. The
conversation persists until you press **New conversation**.

### API keys

Add provider keys without leaving the app: **main menu → AI Providers…**, or the
shield button in the assistant header.

<p align="center">
  <img src="screenshots/providers.png" width="640" alt="AI providers dialog">
</p>

- Keys go to the system keyring (libsecret). Without one they fall back to
  `~/.config/musika/secrets.json` with mode `0600` — never `config.json`.
- They are injected as the provider's standard variable (`OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY`,
  `DEEPSEEK_API_KEY`, `MISTRAL_API_KEY`, `XAI_API_KEY`, `TOGETHER_API_KEY`,
  `FIREWORKS_API_KEY`, `CEREBRAS_API_KEY`, `OPENCODE_API_KEY`) **only for the
  assistant's subprocess**.
- Keys already exported in your shell keep working; one saved in the app wins.
- For credentials shared with every OpenCode session, use `opencode auth login`.

## Automation

### CLI

```bash
musika-cli stats
musika-cli search "paper boats"
musika-cli playlist-create "Evening"
musika-cli playlist-add 3 41 42 57
musika-cli play playlist 3
musika-cli status
```

Every command prints `{"ok": true, "data": …}` or `{"ok": false, "error": …}`.
Library and playlist writes go straight to SQLite and work while the app is
closed; playback commands need it running (they talk over D-Bus).

| Area | Commands |
|------|----------|
| Library | `stats`, `albums`, `artists`, `genres`, `compilations`, `tracks`, `album ID`, `artist ID`, `search QUERY` |
| Playlists | `playlists`, `playlist ID`, `playlist-create NAME`, `smart-playlist-create NAME JSON`, `playlist-rename ID NAME`, `playlist-delete ID`, `playlist-add ID TRACK_ID…`, `playlist-remove ID TRACK_ID…` |
| Playback | `play album\|artist\|playlist\|track ID [--shuffle]`, `play ids 1,2,3`, `pause`, `resume`, `toggle`, `stop`, `next`, `previous`, `seek SECONDS`, `volume 0..1`, `shuffle on\|off`, `repeat off\|all\|one` |
| Queue | `queue add TRACK_ID… [--next]`, `queue clear` |
| Library admin | `scan [--force]`, `add-folder PATH` |
| App | `theme system\|light\|dark` |

### MCP

`musika-mcp` speaks MCP over stdio and exposes the same operations as tools
(`search_library`, `get_album`, `create_playlist`, `create_smart_playlist`,
`play`, `seek`, the assistant's card and YouTube tools, and so on). `opencode.jsonc` in this project is already
wired up; for other clients:

```bash
opencode mcp add musika -- "$(pwd)/musika-mcp"
```

The server implements the classic `initialize` handshake, hence
`"protocol": "legacy"`. See [`AGENTS.md`](AGENTS.md) for the full tool reference.

## Demo library

`tools/make_demo_library.sh` builds a small library of tagged MP3s with embedded
cover art (needs `ffmpeg` and ImageMagick) if you want to try Musika before
pointing it at your own collection:

```bash
./tools/make_demo_library.sh
./musika   # then add ./demo-library
```

## Project layout

```text
musika                     launcher
musika-cli                 JSON command line
musika-mcp                 MCP stdio server
data/style.css             GTK stylesheet
data/milkdrop/             Butterchurn engine, 395 presets and thumbnails
data/radio/                109-station catalogue and logos
src/musika/
  app.py                   Adw.Application, startup and shutdown
  window.py                sidebar, navigation, player bar wiring
  config.py                JSON settings
  db.py                    SQLite schema and queries
  scanner.py               background tag and cover scanner
  library.py               DB + covers + scanner facade
  player.py                GStreamer player, queue, shuffle/repeat, streams
  covers.py                artwork loading, scaling and caching
  palette.py               dominant colours and gradients from cover art
  models.py                dataclasses and GObject list items
  theme.py                 light/dark/system handling
  radio.py                 station catalogue and live-stream tracks
  secrets.py               assistant API keys (keyring / 0600 fallback)
  mpris.py                 MPRIS v2 for media keys and desktop controls
  tray.py                  StatusNotifierItem + DBusMenu tray icon
  mini.py                  mini player window
  service.py               D-Bus controller for external tools
  api.py                   shared library/playback API (CLI + MCP)
  history.py               play counting from player signals
  recommend.py             local mixes and listening suggestions
  playback_state.py        saved queue/position, restored paused
  lyrics.py                LRC and embedded lyric parsing
  duplicates.py            byte-level duplicate grouping
  m3u.py                   M3U playlist import and export
  suggest.py               card payloads the assistant renders
  stream.py                YouTube search and audio caching via yt-dlp
  cli.py / mcp_server.py   automation front ends
  views/                   home, albums, radio, favourites, history, big grid,
                           visualiser, artists, songs, genres, playlists,
                           search, library health, assistant, AI providers
  widgets/                 cover, album tile, track list, player bar, seek bar,
                           equalizer, preferences, lyrics, smart playlists,
                           assistant cards, stream dialog
tools/                     library maintenance, screenshot and preview helpers
data/icons/                app icon (SVG and rendered sizes)
```

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

The suite covers the database (including history, smart playlists, relinking,
duplicates and missing files), API payloads, scanner filtering and ReplayGain
parsing, secrets, search typing, palette extraction, LRC parsing, M3U
round-trips, the streaming cache, the seek bar, the visualiser bundle and
preview mapping, the assistant's card payloads and the yt-dlp parsing — no
network and no display needed.

Useful environment variables when testing:

- `MUSIKA_AUDIO_SINK=fakesink` — play through a silent sink for headless runs.
- `MUSIKA_CONFIG_DIR`, `MUSIKA_DATA_DIR`, `MUSIKA_CACHE_DIR` — isolate the config,
  library and caches.
- `MUSIKA_MILKDROP_DIR` — point the visualiser at a different asset folder.
- `MUSIKA_SECRETS_FILE=1` — force the `0600` key file instead of the keyring.
- `MUSIKA_DEBUG=1` — extra startup diagnostics.

## Known limitations

- ReplayGain needs tags in the files; untagged albums play at their own level.
  *Tools → library maintenance* can backfill years and artwork, but gain
  analysis is not built in.
- No crossfade or tag editing yet. Lyrics are read-only and never fetched
  online; `.lrc` files must be added next to the audio files.
- Smart playlists support a fixed set of fields and cannot be edited from the
  CLI after creation yet.
- Multi-select is available for song lists, not the album grids.
- Cover art is cached per album, so changing embedded art on an already scanned
  album needs a forced rescan and a cover-cache clear.
- The first play of a YouTube track waits for the audio to be fetched — a second
  or two for a song, longer for a full-album upload.
- Library health groups duplicates by title, artist and duration; it is a
  review list, not a byte-for-byte comparison (see `tools/library/dedupe.py`).
- The visualiser needs WebKitGTK 6. It works offline with the bundled engine and
  presets, but importing your own `.milk` files is not implemented yet.
- Visualiser thumbnails are generated on a development machine and shipped with
  the app; they are not re-rendered on every install.

## Version

Musika **1.2.3**. The same version is reported in **About Musika** and in
`pyproject.toml`.

## License

Musika is free software, released under the
[GPL-3.0-or-later](https://www.gnu.org/licenses/gpl-3.0.html).

Built with [PyGObject](https://pygobject.gnome.org), GTK 4,
[libadwaita](https://gnome.pages.gitlab.gnome.org/libadwaita/),
[GStreamer](https://gstreamer.freedesktop.org) and
[mutagen](https://mutagen.readthedocs.io).
