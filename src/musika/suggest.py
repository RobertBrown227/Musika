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
PLAYLIST_EDIT_CARD = "playlist_edit"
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


def playlist_edit_card(
    playlist_id: int,
    name: str,
    additions: Sequence[Track],
    removals: Sequence[Track],
    note: str = "",
) -> dict:
    """Proposed changes to an existing playlist. Nothing is written until applied."""
    add_items = [track_item(t) for t in additions]
    remove_items = [track_item(t) for t in removals]
    parts = []
    if add_items:
        parts.append(f"{len(add_items)} to add")
    if remove_items:
        parts.append(f"{len(remove_items)} to remove")
    return {
        "card": PLAYLIST_EDIT_CARD,
        "playlist_id": int(playlist_id),
        "name": name,
        "note": note,
        "additions": add_items,
        "removals": remove_items,
        "subtitle": " • ".join(parts),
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
    exclude_playlist_id: Optional[int] = None,
    exclude_ids: Optional[Sequence[int]] = None,
) -> list[Track]:
    """Pick library tracks for a card, most specific filter first.

    ``exclude_playlist_id`` keeps songs already in a playlist out of the result,
    which is what "suggest additions" needs.
    """
    limit = max(1, min(int(limit or 24), 100))
    query = (query or "").strip()
    artist = (artist or "").strip()
    album = (album or "").strip()
    genre = (genre or "").strip()

    skip = {int(track_id) for track_id in (exclude_ids or [])}
    if exclude_playlist_id is not None:
        skip.update(db.playlist_track_ids(int(exclude_playlist_id)))
    # Ask for a few extra so filtering the playlist's own songs still fills the list.
    fetch = min(limit + len(skip), 200) if skip else limit

    tracks: list[Track] = []
    if query:
        tracks = db.search_tracks(query, limit=fetch)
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
    if skip:
        tracks = [track for track in tracks if track.id not in skip]
    return tracks[:limit]
