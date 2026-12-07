# Musika Mobile design direction

The phone app's visual identity for 1.7 and beyond. The desktop keeps its own
look; this file governs `mobile/` only.

## Read

A personal library app for one owner with a large collection (9,588 tracks, 687
artist portraits) and a lot of different cover art. The interface is a frame for
that art, not a competing brand. Language: **artwork-tinted dark**. Dials:
**ENERGY 2 / RHYTHM 2 / MOTION 2**.

## Why these decisions

| Decision | Reason |
|---|---|
| Near-black neutral base (`#07080B`) | 687 covers, any of them can be on screen. A neutral base means the art never fights a brand colour. |
| Palette comes from the current artwork | Every album and artist page is recognisably about that record, and the accent changes with the music instead of repeating one accent everywhere. |
| One gradient per screen, behind content | It ties the page to the art and separates what is behind from the content. It is the only decoration; cards, buttons and rows stay flat. |
| Accent used only on the primary action and the active state | The play button and the current tab are the two places that matter. Spread further, the accent stops meaning anything. |
| No wallpaper dynamic colour | The wallpaper has nothing to do with the album. Art-driven colour is the identity here, so the system tint is off. |
| Default platform font, hierarchy from weight and size | The APK stays small, the user's font-size setting is honoured, and a music library gains nothing from a novelty typeface. |
| Art radius 12dp, cards 16dp, sheets 28dp, play button circular | The play control is the one circle on screen; if everything were a pill, none of them would read as the action. |
| Motion: art crossfade on track change, sheet and mini-player springs | Tells the user the track changed and where the player went. Nothing loops, nothing decorative. |
| Artist photos as full-bleed headers | The portrait is the most distinctive thing about an artist page. A circular thumbnail throws that away. |
| Monogram fallback for artists without a photo | 192 artists have no portrait; a letter tile is honest and stays on-palette, where a stock silhouette would look broken. |

## Structure

| Screen | Shape |
|---|---|
| Library | Recent hero, then horizontal shelves (artists, recent albums), then the Albums / Artists / Songs lists behind a chip row |
| Artist | Full-bleed portrait with a scrim, name over it, play + shuffle, popular tracks, albums |
| Album | Large art, tinted page, track list with numbers and durations |
| Now Playing | Full-screen art, artwork gradient, title + favourite, seek with times, transport with one accent play button, lyrics preview, queue sheet |
| Mini player | Floating bar above the tab bar, art + title + play, thin progress edge on top |

## Rules for future work

- One accent colour on screen at a time; it comes from the artwork.
- No glow, no glass, no shadow beyond the art's own elevation.
- Every interactive control gets a real action, a 48dp target and a content
  description; empty, loading and error states are designed, not defaulted.
- Em dashes are not used in UI copy.
