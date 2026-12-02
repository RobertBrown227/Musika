"""Payloads the assistant renders in the chat.

Tools return ordinary JSON, but anything with a top-level ``card`` key is turned
into a widget by the assistant page instead of being shown as text. Keeping the
shapes here (rather than in the MCP server) means the CLI can reuse them and the
tests can check them without a bus or a GUI.
"""

from __future__ import annotations

from typing import Iterable, Optional, Sequence

from .models import Track, format_duration, format_total_duration

TRACK_CARD = "tracks"
PLAYLIST_CARD = "playlist"
LINKS_CARD = "links"


def track_item(track: Track) -> dict:
    return {
        "id": track.id,
        "title": track.title or "Untitled",
        "artist": track.artist or "",
        "album": track.album or "",
        "genre": track.genre or "",
        "duration_text": format_duration(track.duration),
        "duration": round(track.duration or 0.0, 1),
    }


def _total_text(tracks: Sequence[Track]) -> str:
    return format_total_duration(sum((t.duration or 0.0) for t in tracks))


def tracks_card(
    tracks: Sequence[Track],
    title: str = "Suggestions",
    subtitle: str = "",
) -> dict:
    """A read-only list of songs with play/queue actions."""
    items = [track_item(t) for t in tracks]
    if not subtitle:
        total = _total_text(tracks)
        subtitle = f"{len(items)} songs" + (f" • {total}" if total != "0 min" else "")
    return {
        "card": TRACK_CARD,
        "title": title,
        "subtitle": subtitle,
        "items": items,
        "track_ids": [t.id for t in tracks],
    }


def playlist_card(
    name: str,
    tracks: Sequence[Track],
    description: str = "",
) -> dict:
    """A playlist proposal. Nothing is written until the user saves it."""
    items = [track_item(t) for t in tracks]
    return {
        "card": PLAYLIST_CARD,
        "name": name,
        "description": description,
        "items": items,
        "track_ids": [t.id for t in tracks],
        "subtitle": f"{len(items)} songs • {_total_text(tracks)}",
        "saved": False,
    }


def links_card(query: str, items: Iterable[dict]) -> dict:
    """YouTube search results: videos and playlists, playable in-app."""
    results = [item for item in items if item.get("url")]
    return {
        "card": LINKS_CARD,
        "query": query,
        "items": results,
        "subtitle": f"{len(results)} results on YouTube",
    }


def select_tracks(
    db,
    query: Optional[str] = None,
    artist: Optional[str] = None,
    album: Optional[str] = None,
    genre: Optional[str] = None,
    limit: int = 24,
) -> list[Track]:
    """Pick library tracks for a card, most specific filter first."""
    limit = max(1, min(int(limit or 24), 100))
    query = (query or "").strip()
    artist = (artist or "").strip()
    album = (album or "").strip()
    genre = (genre or "").strip()

    tracks: list[Track] = []
    if query:
        tracks = db.search_tracks(query, limit=limit)
    if not tracks and album:
        matches = db.search_albums(album, limit=5)
        if matches:
            tracks = db.album_tracks(matches[0].id)
    if not tracks and artist:
        matches = db.search_artists(artist, limit=5)
        if matches:
            tracks = db.artist_tracks(matches[0].id)
    if not tracks and genre:
        tracks = db.genre_tracks(genre)
    if not tracks:
        tracks = db.tracks("title")
    return tracks[:limit]
