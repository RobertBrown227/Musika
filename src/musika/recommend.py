"""Local recommendation engine built from listening history.

Everything here is computed from the SQLite library: no assistant, no network.
Ranking is deterministic for a given library state and seed, because tests rely
on it and because a popover should not shuffle under the cursor when reopened.
"""

from __future__ import annotations

import random
import time
import zlib
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from .models import Track

# Every recommendation path reads at most this many distinct tracks.
MAX_POOL = 2000

# A mix with fewer tracks than this is not worth a Home shelf entry.
MIN_MIX_TRACKS = 8

FORGOTTEN_DAYS = 60

ARTIST_BONUS = 4.0
GENRE_BONUS = 2.0
YEAR_BONUS = 1.0
RATING_BONUS = 1.5
FAVORITE_BONUS = 1.0
PLAY_BONUS = 0.5
RECENT_PLAY_PENALTY = 3.0
RECENT_SKIP_PENALTY = 2.0

ARTIST_CAP = 2
ALBUM_CAP = 3

# Small enough to only break ties, large enough to vary near-identical scores.
JITTER = 0.05

_LOCAL_RECENT_LIMIT = 3


@dataclass(frozen=True)
class Mix:
    key: str
    title: str
    subtitle: str
    tracks: tuple[Track, ...]


@dataclass(frozen=True)
class _Profile:
    artists: dict[int, float]
    genres: dict[str, float]
    year: Optional[float]
    recent_ids: frozenset[int]
    skipped: frozenset[int]


def _is_local(track: Track) -> bool:
    return not track.is_stream and not track.is_radio


def recent_seeds(db, limit: int = 30) -> list[Track]:
    """Recently played local tracks, newest first."""
    if limit <= 0:
        return []
    return [t for t in db.recently_played(limit) if _is_local(t)][:limit]


def _build_profile(db, seeds: Sequence[Track]) -> _Profile:
    artists: dict[int, float] = {}
    genres: dict[str, float] = {}
    years: list[tuple[int, float]] = []
    total = max(1, len(seeds))
    for rank, track in enumerate(seeds):
        weight = 1.0 + (total - rank) / total
        if track.artist_id is not None:
            artists[track.artist_id] = artists.get(track.artist_id, 0.0) + weight
        if track.genre:
            key = track.genre.casefold()
            genres[key] = genres.get(key, 0.0) + weight
        if track.year:
            years.append((int(track.year), weight))

    year: Optional[float] = None
    if years:
        total_weight = sum(weight for _, weight in years)
        if total_weight:
            year = sum(y * weight for y, weight in years) / total_weight

    recently = [t.id for t in db.recently_played(50) if _is_local(t)]
    return _Profile(
        artists=artists,
        genres=genres,
        year=year,
        recent_ids=frozenset(recently),
        skipped=frozenset(db.recent_skipped_ids()),
    )


def _seed_value(kind: str, ids: Iterable[int]) -> int:
    payload = kind + ":" + ",".join(str(int(i)) for i in ids)
    return zlib.crc32(payload.encode("utf-8"))


def _add_tracks(pool: dict[int, Track], tracks: Iterable[Track]) -> None:
    for track in tracks:
        if len(pool) >= MAX_POOL:
            return
        if not _is_local(track):
            continue
        pool.setdefault(track.id, track)


def _candidate_pool(
    db, seeds: Sequence[Track], extra: Iterable[Track] = ()
) -> list[Track]:
    """Seed artists/albums/genres, then favourites, ratings and the library."""
    pool: dict[int, Track] = {}
    _add_tracks(pool, extra)

    seen_artists: set[int] = set()
    seen_albums: set[int] = set()
    seen_genres: set[str] = set()

    def add(tracks: Iterable[Track]) -> None:
        _add_tracks(pool, tracks)

    for track in seeds:
        if len(pool) >= MAX_POOL:
            break
        if track.artist_id is not None and track.artist_id not in seen_artists:
            seen_artists.add(track.artist_id)
            add(db.artist_tracks(track.artist_id))
        if track.album_id is not None and track.album_id not in seen_albums:
            seen_albums.add(track.album_id)
            add(db.album_tracks(track.album_id))
        if track.genre and track.genre.casefold() not in seen_genres:
            seen_genres.add(track.genre.casefold())
            add(db.genre_tracks(track.genre))

    if len(pool) < MAX_POOL:
        add(db.favorite_tracks())
    if len(pool) < MAX_POOL:
        add(db.rated_tracks())
    if len(pool) < MAX_POOL:
        add(db.tracks(limit=MAX_POOL))

    return list(pool.values())


def _score(track: Track, profile: _Profile, jitter: random.Random) -> float:
    score = 0.0

    if track.artist_id is not None:
        affinity = profile.artists.get(track.artist_id)
        if affinity:
            score += ARTIST_BONUS * min(affinity, 1.5)
    if track.genre:
        affinity = profile.genres.get(track.genre.casefold())
        if affinity:
            score += GENRE_BONUS * min(affinity, 1.5)
    if track.year and profile.year is not None:
        distance = abs(float(track.year) - profile.year)
        score += YEAR_BONUS * max(0.0, 1.0 - distance / 10.0)
    if track.rating:
        score += RATING_BONUS * min(max(int(track.rating), 0), 5) / 5.0
    if track.favorite:
        score += FAVORITE_BONUS
    if track.play_count:
        score += PLAY_BONUS * min(int(track.play_count), 20) / 20.0
    if track.id in profile.recent_ids:
        score -= RECENT_PLAY_PENALTY
    if track.id in profile.skipped:
        score -= RECENT_SKIP_PENALTY

    score += jitter.random() * JITTER
    return score


def _rank(
    pool: Sequence[Track],
    profile: _Profile,
    banned: set[int],
    limit: int,
    jitter: random.Random,
) -> list[Track]:
    scored: list[tuple[float, Track]] = []
    for track in pool:
        if track.id in banned:
            continue
        scored.append((_score(track, profile, jitter), track))

    scored.sort(key=lambda item: (-item[0], item[1].title.casefold(), item[1].id))

    picked: list[Track] = []
    artist_counts: Counter = Counter()
    album_counts: Counter = Counter()
    for _, track in scored:
        if len(picked) >= limit:
            break
        artist_key = track.artist_id if track.artist_id is not None else track.artist
        album_key = track.album_id if track.album_id is not None else track.album
        if artist_key is not None and artist_counts[artist_key] >= ARTIST_CAP:
            continue
        if album_key is not None and album_counts[album_key] >= ALBUM_CAP:
            continue
        artist_counts[artist_key] += 1
        album_counts[album_key] += 1
        picked.append(track)
    return picked


def _recent_play_ids(db, limit: int = _LOCAL_RECENT_LIMIT) -> set[int]:
    return {t.id for t in db.recently_played(limit) if _is_local(t)}


def more_like(
    db,
    seed: Track | None,
    *,
    limit: int = 10,
    exclude_ids: set[int] | None = None,
) -> list[Track]:
    """Tracks related to ``seed``, queued after the current track."""
    limit = max(0, int(limit))
    if limit == 0:
        return []

    seeds = ([seed] if seed is not None else []) + recent_seeds(db, 10)
    profile = _build_profile(db, seeds)

    banned = set(exclude_ids or ())
    if seed is not None and seed.id is not None:
        banned.add(seed.id)
    banned |= _recent_play_ids(db)

    rng = random.Random(
        _seed_value("more_like", [seed.id if seed else 0, *sorted(profile.recent_ids)])
    )
    pool = _candidate_pool(db, seeds, extra=[seed] if seed is not None else ())
    return _rank(pool, profile, banned, limit, rng)


def queue_suggestions(
    db,
    *,
    limit: int = 5,
    exclude_ids: set[int] | None = None,
) -> list[Track]:
    """Five local tracks to follow the current queue."""
    limit = max(0, int(limit))
    if limit == 0:
        return []

    seeds = recent_seeds(db, 20)
    profile = _build_profile(db, seeds)

    banned = set(exclude_ids or ())
    banned |= _recent_play_ids(db)
    banned |= set(profile.skipped)

    rng = random.Random(_seed_value("queue_suggestions", sorted(profile.recent_ids)))
    pool = _candidate_pool(db, seeds)
    return _rank(pool, profile, banned, limit, rng)


def _decade(year: Optional[int]) -> Optional[int]:
    if not year:
        return None
    return int(year) // 10 * 10


def _recent_decade(seeds: Sequence[Track]) -> Optional[int]:
    counts: Counter = Counter()
    total = max(1, len(seeds))
    for rank, track in enumerate(seeds):
        decade = _decade(track.year)
        if decade is not None:
            counts[decade] += total - rank
    if not counts:
        return None
    return counts.most_common(1)[0][0]


def _recent_genre(seeds: Sequence[Track]) -> Optional[str]:
    counts: Counter = Counter()
    total = max(1, len(seeds))
    for rank, track in enumerate(seeds):
        if track.genre:
            counts[track.genre] += total - rank
    if not counts:
        return None
    return counts.most_common(1)[0][0]


def _forgotten_tracks(db, limit: int) -> list[Track]:
    cutoff = time.time() - FORGOTTEN_DAYS * 86400
    seen: dict[int, Track] = {}
    for track in list(db.favorite_tracks()) + list(db.rated_tracks()):
        if track.id in seen:
            continue
        loved = track.favorite or int(track.rating or 0) >= 4
        if not loved:
            continue
        if track.last_played is not None and track.last_played >= cutoff:
            continue
        seen[track.id] = track
    ordered = sorted(
        seen.values(),
        key=lambda t: (
            -int(t.rating or 0),
            t.last_played or 0.0,
            t.title.casefold(),
            t.id,
        ),
    )
    return ordered[:limit]


def mix_tracks(db, kind: str, *, limit: int = 30) -> list[Track]:
    """Tracks for a named mix; ``[]`` for an unknown kind or thin library."""
    limit = max(0, int(limit))
    if limit == 0:
        return []

    key = (kind or "").strip().lower()
    seeds = recent_seeds(db, 30)

    if key == "on_repeat":
        return db.most_played(limit)[:limit]
    if key == "forgotten":
        return _forgotten_tracks(db, limit)
    if key == "library":
        tracks = [track for track in db.tracks(limit=2000) if _is_local(track)]
        random.Random(20261202).shuffle(tracks)
        return tracks[:limit]
    if key == "decade":
        decade = _recent_decade(seeds)
        if decade is None:
            return []
        return db.tracks_for_years(decade, decade + 9, limit)[:limit]
    if key == "genre":
        genre = _recent_genre(seeds)
        if not genre:
            return []
        return db.genre_tracks(genre)[:limit]
    return []


def available_mixes(db, *, limit: int = 4) -> list[Mix]:
    """Mix cards for Home, richest first, omitting thin mixes."""
    limit = max(0, int(limit))
    if limit == 0:
        return []

    seeds = recent_seeds(db, 30)
    decade = _recent_decade(seeds)
    genre = _recent_genre(seeds)

    candidates: list[tuple[str, str, str]] = [
        ("on_repeat", "On repeat", "Your most-played tracks"),
        ("forgotten", "Forgotten favourites", "Loved, but untouched for 60 days"),
    ]
    if decade is not None:
        candidates.append(("decade", f"{decade}s", f"Recent {decade}s listening"))
    if genre:
        candidates.append(("genre", genre, f"Your recent {genre} streak"))

    mixes: list[Mix] = []
    for key, title, subtitle in candidates:
        tracks = mix_tracks(db, key, limit=30)
        if len(tracks) < MIN_MIX_TRACKS:
            continue
        mixes.append(Mix(key=key, title=title, subtitle=subtitle, tracks=tuple(tracks)))
        if len(mixes) >= limit:
            break

    if len(mixes) < limit:
        # A new library has no history yet; Home still deserves a way in.
        library = mix_tracks(db, "library", limit=30)
        if len(library) >= MIN_MIX_TRACKS:
            mixes.append(
                Mix(
                    key="library",
                    title="Your library",
                    subtitle="A fresh mix from your collection",
                    tracks=tuple(library),
                )
            )
    return mixes
