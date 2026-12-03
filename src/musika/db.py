"""SQLite storage for the music library."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional, Sequence

from .config import data_dir
from .models import Album, Artist, Playlist, Track

SCHEMA = """
CREATE TABLE IF NOT EXISTS artists (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE COLLATE NOCASE,
    image_path TEXT,
    favorite   INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS albums (
    id             INTEGER PRIMARY KEY,
    title          TEXT NOT NULL COLLATE NOCASE,
    artist_id      INTEGER REFERENCES artists(id) ON DELETE SET NULL,
    year           INTEGER,
    art_path       TEXT,
    is_compilation INTEGER NOT NULL DEFAULT 0,
    release_type   TEXT,
    rating         INTEGER NOT NULL DEFAULT 0,
    favorite       INTEGER NOT NULL DEFAULT 0,
    UNIQUE (title, artist_id)
);

CREATE TABLE IF NOT EXISTS tracks (
    id         INTEGER PRIMARY KEY,
    path       TEXT NOT NULL UNIQUE,
    title      TEXT NOT NULL COLLATE NOCASE,
    artist_id  INTEGER REFERENCES artists(id) ON DELETE SET NULL,
    album_id   INTEGER REFERENCES albums(id) ON DELETE SET NULL,
    track_no   INTEGER,
    disc_no    INTEGER,
    genre      TEXT COLLATE NOCASE,
    subgenre   TEXT COLLATE NOCASE,
    rating     INTEGER NOT NULL DEFAULT 0,
    favorite   INTEGER NOT NULL DEFAULT 0,
    year       INTEGER,
    duration   REAL,
    bitrate    INTEGER,
    samplerate INTEGER,
    channels   INTEGER,
    size       INTEGER,
    mtime      REAL,
    added_at   REAL NOT NULL DEFAULT 0,
    rg_track_gain REAL,
    rg_track_peak REAL,
    rg_album_gain REAL,
    play_count INTEGER NOT NULL DEFAULT 0,
    last_played REAL
);

CREATE INDEX IF NOT EXISTS idx_tracks_album  ON tracks(album_id);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist_id);
CREATE INDEX IF NOT EXISTS idx_tracks_title   ON tracks(title);
CREATE INDEX IF NOT EXISTS idx_tracks_genre  ON tracks(genre);

CREATE TABLE IF NOT EXISTS playlists (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    created_at REAL NOT NULL DEFAULT 0,
    smart      INTEGER NOT NULL DEFAULT 0,
    rules      TEXT
);

CREATE TABLE IF NOT EXISTS play_events (
    id         INTEGER PRIMARY KEY,
    track_id   INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    started_at REAL NOT NULL,
    seconds    REAL NOT NULL DEFAULT 0,
    completed  INTEGER NOT NULL DEFAULT 0,
    skipped    INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_play_events_track ON play_events(track_id, started_at);

CREATE TABLE IF NOT EXISTS playlist_tracks (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    track_id    INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    PRIMARY KEY (playlist_id, track_id)
);

CREATE INDEX IF NOT EXISTS idx_playlist_tracks_playlist ON playlist_tracks(playlist_id, position);

CREATE TABLE IF NOT EXISTS playback_state (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    queue      TEXT NOT NULL DEFAULT '[]',
    "index"    INTEGER NOT NULL DEFAULT 0,
    position   REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS radio_favorites (
    station_id TEXT PRIMARY KEY,
    created_at REAL NOT NULL DEFAULT 0
);
"""

# Keep this order identical to the fields on models.Track: reads build the
# dataclass positionally, which avoids a per-row dict for 9,000-song queries.
TRACK_COLUMNS = """
    t.id, t.path, t.title,
    ar.name     AS artist,
    t.artist_id,
    al.title    AS album,
    t.album_id,
    al.art_path AS art_path,
    t.track_no, t.disc_no, t.genre, t.subgenre, t.rating, t.favorite, t.year,
    t.duration, t.bitrate, t.samplerate, t.channels,
    t.size, t.mtime, t.added_at,
    t.rg_track_gain, t.rg_track_peak, t.rg_album_gain,
    t.play_count, t.last_played
"""
TRACK_JOINS = """
    FROM tracks t
    LEFT JOIN albums  al ON al.id = t.album_id
    LEFT JOIN artists ar ON ar.id = t.artist_id
"""

ORDER_CLAUSES = {
    "title": "t.title COLLATE NOCASE, ar.name COLLATE NOCASE",
    "album": "al.title COLLATE NOCASE, t.disc_no, t.track_no, t.title COLLATE NOCASE",
    "artist": "ar.name COLLATE NOCASE, al.title COLLATE NOCASE, t.disc_no, t.track_no",
    "added": "t.added_at DESC, t.title COLLATE NOCASE",
    "duration": "t.duration DESC, t.title COLLATE NOCASE",
    "year": "t.year, al.title COLLATE NOCASE, t.disc_no, t.track_no",
}


class Database:
    """Thread-safe wrapper around the library database."""

    def __init__(self, path: Path | str | None = None) -> None:
        self.path = str(path or (data_dir() / "library.db"))
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._conn.commit()
        self._artist_ids: dict[str, int] = {}
        self._album_ids: dict[tuple[str, Optional[int]], int] = {}
        self._load_caches()

    # ------------------------------------------------------------------ setup

    # Columns added after the first release. Databases created before they
    # existed are upgraded in place rather than rescanned.
    MIGRATIONS = {
        "artists": {
            "image_path": "TEXT",
            "favorite": "INTEGER NOT NULL DEFAULT 0",
        },
        "albums": {
            "is_compilation": "INTEGER NOT NULL DEFAULT 0",
            "release_type": "TEXT",
            "rating": "INTEGER NOT NULL DEFAULT 0",
            "favorite": "INTEGER NOT NULL DEFAULT 0",
        },
        "tracks": {
            "subgenre": "TEXT COLLATE NOCASE",
            "rating": "INTEGER NOT NULL DEFAULT 0",
            "favorite": "INTEGER NOT NULL DEFAULT 0",
            "rg_track_gain": "REAL",
            "rg_track_peak": "REAL",
            "rg_album_gain": "REAL",
            "play_count": "INTEGER NOT NULL DEFAULT 0",
            "last_played": "REAL",
        },
        "playlists": {
            "smart": "INTEGER NOT NULL DEFAULT 0",
            "rules": "TEXT",
        },
    }

    def _migrate(self) -> None:
        for table, columns in self.MIGRATIONS.items():
            existing = {
                row["name"] for row in self._conn.execute(f"PRAGMA table_info({table})")
            }
            for name, decl in columns.items():
                if name not in existing:
                    self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {decl}")
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_albums_compilation ON albums(is_compilation)"
        )

    def _load_caches(self) -> None:
        with self._lock:
            for row in self._conn.execute("SELECT id, name FROM artists"):
                self._artist_ids[row["name"].casefold()] = row["id"]
            for row in self._conn.execute("SELECT id, title, artist_id FROM albums"):
                key = (row["title"].casefold(), row["artist_id"])
                self._album_ids[key] = row["id"]

    def _rebuild_caches(self) -> None:
        self._artist_ids.clear()
        self._album_ids.clear()
        self._load_caches()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def writer(self) -> "Database":
        """A second connection for the scanner.

        WAL lets this connection write while the UI connection keeps reading,
        so a scan no longer blocks the interface.
        """
        return Database(self.path)

    # ----------------------------------------------------------------- artists

    def _get_or_create_artist(self, name: str) -> int:
        name = (name or "").strip() or "Unknown Artist"
        key = name.casefold()
        cached = self._artist_ids.get(key)
        if cached:
            return cached
        cur = self._conn.execute(
            "INSERT INTO artists(name) VALUES(?) ON CONFLICT(name) DO NOTHING",
            (name,),
        )
        if cur.rowcount:
            artist_id = int(cur.lastrowid)
        else:
            row = self._conn.execute(
                "SELECT id FROM artists WHERE name = ? COLLATE NOCASE", (name,)
            ).fetchone()
            artist_id = int(row["id"])
        self._artist_ids[key] = artist_id
        return artist_id

    def _get_or_create_album(self, title: str, artist_id: Optional[int], year: Optional[int]) -> int:
        title = (title or "").strip() or "Unknown Album"
        key = (title.casefold(), artist_id)
        cached = self._album_ids.get(key)
        if cached:
            if year:
                self._conn.execute(
                    "UPDATE albums SET year = COALESCE(year, ?) WHERE id = ?", (year, cached)
                )
            return cached
        cur = self._conn.execute(
            "INSERT INTO albums(title, artist_id, year) VALUES(?, ?, ?)"
            " ON CONFLICT(title, artist_id) DO NOTHING",
            (title, artist_id, year),
        )
        if cur.rowcount:
            album_id = int(cur.lastrowid)
        else:
            row = self._conn.execute(
                "SELECT id FROM albums WHERE title = ? COLLATE NOCASE AND artist_id IS ?",
                (title, artist_id),
            ).fetchone()
            album_id = int(row["id"])
        self._album_ids[key] = album_id
        return album_id

    def _set_album_art(self, album_id: int, art_path: str) -> None:
        self._conn.execute(
            "UPDATE albums SET art_path = ? WHERE id = ? AND (art_path IS NULL OR art_path <> ?)",
            (art_path, album_id, art_path),
        )

    def set_artist_image(self, artist_id: int, image_path: str | None) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE artists SET image_path = ? WHERE id = ?", (image_path, artist_id)
            )
            self._conn.commit()

    def set_track_rating(self, track_id: int, rating: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE tracks SET rating = ? WHERE id = ?",
                (max(0, min(5, int(rating))), track_id),
            )
            self._conn.commit()

    def set_track_favorite(self, track_id: int, favorite: bool) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE tracks SET favorite = ? WHERE id = ?", (int(bool(favorite)), track_id)
            )
            self._conn.commit()

    # --------------------------------------------------------------- history

    def record_play(
        self,
        track_id: int,
        seconds: float,
        completed: bool = False,
        skipped: bool = False,
    ) -> int:
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO play_events(track_id, started_at, seconds, completed, skipped)"
                " VALUES(?, ?, ?, ?, ?)",
                (track_id, now, round(float(seconds), 2), int(bool(completed)), int(bool(skipped))),
            )
            if not skipped:
                self._conn.execute(
                    "UPDATE tracks SET play_count = play_count + 1, last_played = ?"
                    " WHERE id = ?",
                    (now, track_id),
                )
            self._conn.commit()
            return int(cur.lastrowid or 0)

    def mark_play_completed(self, event_id: int, seconds: float) -> None:
        if not event_id:
            return
        with self._lock:
            self._conn.execute(
                "UPDATE play_events SET completed = 1, seconds = ? WHERE id = ?",
                (round(float(seconds), 2), event_id),
            )
            self._conn.commit()

    def recently_played(self, limit: int = 100) -> list[Track]:
        with self._lock:
            rows = self._conn.execute(
                f"""SELECT {TRACK_COLUMNS}
                    FROM tracks t
                    LEFT JOIN albums al ON al.id = t.album_id
                    LEFT JOIN artists ar ON ar.id = t.artist_id
                    WHERE t.last_played IS NOT NULL
                    ORDER BY t.last_played DESC
                    LIMIT ?""",
                (max(1, int(limit)),),
            )
            return [self._track(r) for r in rows]

    def most_played(self, limit: int = 100) -> list[Track]:
        with self._lock:
            rows = self._conn.execute(
                f"""SELECT {TRACK_COLUMNS}
                    FROM tracks t
                    LEFT JOIN albums al ON al.id = t.album_id
                    LEFT JOIN artists ar ON ar.id = t.artist_id
                    WHERE t.play_count > 0
                    ORDER BY t.play_count DESC, t.last_played DESC
                    LIMIT ?""",
                (max(1, int(limit)),),
            )
            return [self._track(r) for r in rows]

    def _albums_by_aggregate(self, aggregate: str, limit: int) -> list[Album]:
        having = f"HAVING track_count > 0 AND MAX({aggregate}) IS NOT NULL"
        sql = f"""
            SELECT al.id, al.title, al.artist_id, al.year, al.art_path,
                   al.is_compilation, al.release_type, al.rating, al.favorite,
                   ar.name AS artist,
                   COUNT(t.id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM albums al
            LEFT JOIN artists ar ON ar.id = al.artist_id
            LEFT JOIN tracks  t  ON t.album_id = al.id
            GROUP BY al.id
            {having}
            ORDER BY MAX({aggregate}) DESC, al.title COLLATE NOCASE
            LIMIT ?
        """
        with self._lock:
            return [self._album(r) for r in self._conn.execute(sql, (max(1, int(limit)),))]

    def recent_albums(self, limit: int = 8) -> list[Album]:
        """Albums whose tracks were played most recently, newest first."""
        return self._albums_by_aggregate("t.last_played", limit)

    def recently_added_albums(self, limit: int = 8) -> list[Album]:
        """Albums by the newest track added_at, newest first."""
        return self._albums_by_aggregate("t.added_at", limit)

    def recent_skipped_ids(self, limit: int = 50) -> set[int]:
        """Track ids from the most recent skip events, newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id FROM play_events WHERE skipped = 1"
                " ORDER BY started_at DESC, id DESC LIMIT ?",
                (max(1, int(limit)),),
            )
            return {int(row["track_id"]) for row in rows}

    def clear_history(self) -> int:
        with self._lock:
            removed = self._conn.execute(
                "SELECT COUNT(*) AS n FROM play_events"
            ).fetchone()["n"]
            self._conn.execute("DELETE FROM play_events")
            self._conn.execute(
                "UPDATE tracks SET play_count = 0, last_played = NULL"
            )
            self._conn.commit()
            return int(removed)

    # -------------------------------------------------------- playback state

    def save_playback_state(
        self, track_ids: Sequence[int], index: int, position: float
    ) -> None:
        ids = [int(track_id) for track_id in track_ids]
        index = max(0, min(int(index), len(ids) - 1)) if ids else 0
        position = max(0.0, float(position))
        with self._lock:
            self._conn.execute(
                'INSERT OR REPLACE INTO playback_state(id, queue, "index", position, updated_at)'
                " VALUES(1, ?, ?, ?, ?)",
                (json.dumps(ids), index, position, time.time()),
            )
            self._conn.commit()

    def load_playback_state(self) -> Optional[dict]:
        with self._lock:
            row = self._conn.execute(
                'SELECT queue, "index", position, updated_at FROM playback_state WHERE id = 1'
            ).fetchone()
        if row is None:
            return None
        try:
            ids = [int(track_id) for track_id in json.loads(row["queue"] or "[]")]
        except (TypeError, ValueError):
            ids = []
        index = max(0, min(int(row["index"]), len(ids) - 1)) if ids else 0
        return {
            "track_ids": ids,
            "index": index,
            "position": float(row["position"] or 0.0),
            "updated_at": float(row["updated_at"] or 0.0),
        }

    def clear_playback_state(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM playback_state")
            self._conn.commit()

    # --------------------------------------------------------- radio favourites

    def set_radio_favorite(self, station_id: str, favorite: bool) -> None:
        station_id = str(station_id or "").strip()
        if not station_id:
            return
        with self._lock:
            if favorite:
                self._conn.execute(
                    "INSERT OR REPLACE INTO radio_favorites(station_id, created_at)"
                    " VALUES(?, ?)",
                    (station_id, time.time()),
                )
            else:
                self._conn.execute(
                    "DELETE FROM radio_favorites WHERE station_id = ?", (station_id,)
                )
            self._conn.commit()

    def radio_favorite_ids(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT station_id FROM radio_favorites ORDER BY created_at"
            )
            return {str(row["station_id"]) for row in rows}

    def update_track_path(self, track_id: int, path: str) -> bool:
        """Point a track at a new file, keeping its id, art and playlists."""
        path = os.path.abspath(path)
        with self._lock:
            clash = self._conn.execute(
                "SELECT id FROM tracks WHERE path = ? AND id <> ?", (path, track_id)
            ).fetchone()
            if clash is not None:
                return False
            try:
                stat = os.stat(path)
            except OSError:
                return False
            cur = self._conn.execute(
                "UPDATE tracks SET path = ?, size = ?, mtime = ? WHERE id = ?",
                (path, stat.st_size, stat.st_mtime, track_id),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def set_album_rating(self, album_id: int, rating: int) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE albums SET rating = ? WHERE id = ?",
                (max(0, min(5, int(rating))), album_id),
            )
            self._conn.commit()

    def set_album_favorite(self, album_id: int, favorite: bool) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE albums SET favorite = ? WHERE id = ?",
                (int(bool(favorite)), album_id),
            )
            self._conn.commit()

    def set_artist_favorite(self, artist_id: int, favorite: bool) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE artists SET favorite = ? WHERE id = ?",
                (int(bool(favorite)), artist_id),
            )
            self._conn.commit()

    def favorite_tracks(self) -> list[Track]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} WHERE t.favorite = 1"
                " ORDER BY ar.name COLLATE NOCASE, t.title COLLATE NOCASE"
            )
            return [self._track(r) for r in rows]

    def favorite_albums(self) -> list[Album]:
        sql = """
            SELECT al.id, al.title, al.artist_id, al.year, al.art_path,
                   al.is_compilation, al.release_type, al.rating, al.favorite,
                   ar.name AS artist,
                   COUNT(t.id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM albums al
            LEFT JOIN artists ar ON ar.id = al.artist_id
            JOIN tracks t ON t.album_id = al.id
            WHERE al.favorite = 1
            GROUP BY al.id
            ORDER BY al.title COLLATE NOCASE
        """
        with self._lock:
            return [self._album(r) for r in self._conn.execute(sql)]

    def favorite_artists(self) -> list[Artist]:
        sql = """
            SELECT ar.id, ar.name, ar.image_path, ar.favorite,
                   COUNT(DISTINCT CASE WHEN al.is_compilation = 1 THEN NULL
                                       ELSE t.album_id END) AS album_count,
                   COUNT(t.id) AS track_count
            FROM artists ar
            LEFT JOIN tracks t ON t.artist_id = ar.id
            LEFT JOIN albums al ON al.id = t.album_id
            WHERE ar.favorite = 1
            GROUP BY ar.id
            HAVING track_count > 0
            ORDER BY ar.name COLLATE NOCASE
        """
        with self._lock:
            return [
                Artist(
                    id=r["id"],
                    name=r["name"],
                    image_path=r["image_path"],
                    album_count=r["album_count"],
                    track_count=r["track_count"],
                    favorite=bool(r["favorite"]),
                )
                for r in self._conn.execute(sql)
            ]

    def rated_albums(self) -> list[Album]:
        sql = """
            SELECT al.id, al.title, al.artist_id, al.year, al.art_path,
                   al.is_compilation, al.release_type, al.rating, al.favorite,
                   ar.name AS artist,
                   COUNT(t.id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM albums al
            LEFT JOIN artists ar ON ar.id = al.artist_id
            JOIN tracks t ON t.album_id = al.id
            WHERE al.rating > 0
            GROUP BY al.id
            ORDER BY al.rating DESC, al.title COLLATE NOCASE
        """
        with self._lock:
            return [self._album(r) for r in self._conn.execute(sql)]

    def rated_tracks(self) -> list[Track]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} WHERE t.rating > 0"
                " ORDER BY t.rating DESC, ar.name COLLATE NOCASE, t.title COLLATE NOCASE"
            )
            return [self._track(r) for r in rows]

    def recompute_compilations(self) -> int:
        """Flag albums that are compilations.

        An album counts as a compilation when its album artist is Various
        Artists, or when its tracks credit more than one artist. Called after a
        scan or a metadata edit so retagged files are reflected without a full
        rescan.
        """
        with self._lock:
            flagged = self._recompute_compilation_flags()
            self._conn.commit()
            return flagged

    def _recompute_compilation_flags(self) -> int:
        self._conn.execute("UPDATE albums SET is_compilation = 0")
        cur = self._conn.execute(
            """
            UPDATE albums SET is_compilation = 1
            WHERE artist_id IN (
                SELECT id FROM artists WHERE name = 'Various Artists' COLLATE NOCASE
            )
               OR id IN (
                SELECT album_id FROM tracks
                WHERE album_id IS NOT NULL
                GROUP BY album_id
                HAVING COUNT(DISTINCT artist_id) > 1
            )
            """
        )
        return cur.rowcount

    # --------------------------------------------------------- metadata edits

    @staticmethod
    def _metadata_text(value) -> Optional[str]:
        return str(value).strip() or None

    @staticmethod
    def _metadata_int(value) -> Optional[int]:
        if value is None or value == "":
            return None
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number or None

    def update_track_metadata(self, track_id: int, fields: dict) -> Optional[Track]:
        """Apply tag edits to one track, addressed by id rather than path.

        ``None`` leaves a field unchanged; an empty string or zero clears it.
        Rating, favourite, playlist membership and play history are untouched.
        """
        fields = fields or {}
        with self._lock:
            row = self._conn.execute(
                "SELECT id, path, artist_id, album_id, year FROM tracks WHERE id = ?",
                (track_id,),
            ).fetchone()
            if row is None:
                return None
            album_row = None
            if row["album_id"] is not None:
                album_row = self._conn.execute(
                    "SELECT title, artist_id FROM albums WHERE id = ?", (row["album_id"],)
                ).fetchone()

            artist_id = row["artist_id"]
            if fields.get("artist") is not None:
                artist_id = self._get_or_create_artist(str(fields["artist"]))

            album_title = album_row["title"] if album_row else "Unknown Album"
            album_artist_id = (album_row["artist_id"] if album_row else None) or artist_id
            if fields.get("album") is not None:
                album_title = str(fields["album"])
            if fields.get("album_artist") is not None:
                name = str(fields["album_artist"]).strip()
                album_artist_id = self._get_or_create_artist(name) if name else artist_id

            year = (
                self._metadata_int(fields["year"])
                if fields.get("year") is not None
                else row["year"]
            )
            album_id = self._get_or_create_album(album_title, album_artist_id, year)
            if fields.get("year") is not None:
                self._conn.execute("UPDATE albums SET year = ? WHERE id = ?", (year, album_id))
            if fields.get("art_path") is not None:
                art_path = str(fields["art_path"]).strip() or None
                self._conn.execute(
                    "UPDATE albums SET art_path = ? WHERE id = ?", (art_path, album_id)
                )

            assignments = ["artist_id = ?", "album_id = ?"]
            values: list = [artist_id, album_id]
            if fields.get("title") is not None:
                assignments.append("title = ?")
                values.append(self._metadata_text(fields["title"]) or Path(row["path"]).stem)
            for key in ("track_no", "disc_no", "year"):
                if fields.get(key) is not None:
                    assignments.append(f"{key} = ?")
                    values.append(self._metadata_int(fields[key]))
            for key in ("genre", "subgenre"):
                if fields.get(key) is not None:
                    assignments.append(f"{key} = ?")
                    values.append(self._metadata_text(fields[key]))
            self._conn.execute(
                f"UPDATE tracks SET {', '.join(assignments)} WHERE id = ?",
                values + [track_id],
            )

            self._delete_orphan_rows()
            self._rebuild_caches()
            self._recompute_compilation_flags()
            self._conn.commit()
        return self.track(track_id)

    def update_album_metadata(self, album_id: int, fields: dict) -> int:
        """Apply album-level tag edits to the album and all of its tracks.

        Returns the number of tracks that belonged to the album. When the new
        title and album artist already belong to another row, the albums merge
        into that row and the empty one is removed.
        """
        fields = fields or {}
        with self._lock:
            album = self._conn.execute(
                "SELECT id, title, artist_id, year, art_path, rating, favorite"
                " FROM albums WHERE id = ?",
                (album_id,),
            ).fetchone()
            if album is None:
                return 0

            title = album["title"]
            if fields.get("album") is not None:
                title = self._metadata_text(fields["album"]) or "Unknown Album"
            artist_id = album["artist_id"]
            if fields.get("album_artist") is not None:
                artist_id = self._get_or_create_artist(str(fields["album_artist"]))
            track_count = self._conn.execute(
                "SELECT COUNT(*) AS n FROM tracks WHERE album_id = ?", (album_id,)
            ).fetchone()["n"]

            target = self._conn.execute(
                "SELECT id FROM albums WHERE title = ? COLLATE NOCASE"
                " AND artist_id IS ? AND id <> ?",
                (title, artist_id, album_id),
            ).fetchone()
            if target is not None:
                self._conn.execute(
                    "UPDATE tracks SET album_id = ? WHERE album_id = ?",
                    (target["id"], album_id),
                )
                self._conn.execute(
                    "UPDATE albums SET year = COALESCE(year, ?),"
                    " rating = MAX(rating, ?), favorite = MAX(favorite, ?),"
                    " art_path = COALESCE(art_path, ?) WHERE id = ?",
                    (
                        album["year"],
                        album["rating"],
                        album["favorite"],
                        album["art_path"],
                        target["id"],
                    ),
                )
                self._conn.execute("DELETE FROM albums WHERE id = ?", (album_id,))
                album_id = int(target["id"])
            else:
                self._conn.execute(
                    "UPDATE albums SET title = ?, artist_id = ? WHERE id = ?",
                    (title, artist_id, album_id),
                )

            if fields.get("year") is not None:
                year = self._metadata_int(fields["year"])
                self._conn.execute("UPDATE albums SET year = ? WHERE id = ?", (year, album_id))
                self._conn.execute(
                    "UPDATE tracks SET year = ? WHERE album_id = ?", (year, album_id)
                )
            if fields.get("art_path") is not None:
                art_path = str(fields["art_path"]).strip() or None
                self._conn.execute(
                    "UPDATE albums SET art_path = ? WHERE id = ?", (art_path, album_id)
                )
            for key in ("genre", "subgenre"):
                if fields.get(key) is not None:
                    self._conn.execute(
                        f"UPDATE tracks SET {key} = ? WHERE album_id = ?",
                        (self._metadata_text(fields[key]), album_id),
                    )
            if fields.get("title") is not None:
                title_value = self._metadata_text(fields["title"])
                if title_value:
                    self._conn.execute(
                        "UPDATE tracks SET title = ? WHERE album_id = ?",
                        (title_value, album_id),
                    )
                else:
                    rows = self._conn.execute(
                        "SELECT id, path FROM tracks WHERE album_id = ?", (album_id,)
                    ).fetchall()
                    for track_row in rows:
                        self._conn.execute(
                            "UPDATE tracks SET title = ? WHERE id = ?",
                            (Path(track_row["path"]).stem, track_row["id"]),
                        )

            self._delete_orphan_rows()
            self._rebuild_caches()
            self._recompute_compilation_flags()
            self._conn.commit()
        return int(track_count)

    def orphan_cleanup(self) -> None:
        """Delete albums and artists that no track or album references."""
        with self._lock:
            self._delete_orphan_rows()
            self._rebuild_caches()
            self._conn.commit()

    def _delete_orphan_rows(self) -> None:
        self._conn.execute(
            "DELETE FROM albums WHERE id NOT IN"
            " (SELECT album_id FROM tracks WHERE album_id IS NOT NULL)"
        )
        self._conn.execute(
            "DELETE FROM artists WHERE id NOT IN"
            " (SELECT artist_id FROM tracks WHERE artist_id IS NOT NULL)"
            " AND id NOT IN (SELECT artist_id FROM albums WHERE artist_id IS NOT NULL)"
        )

    # ------------------------------------------------------------------ writing

    def existing_tracks(self) -> dict[str, tuple[float, int]]:
        """Map of track path -> (mtime, size), used to skip unchanged files."""
        with self._lock:
            rows = self._conn.execute("SELECT path, mtime, size FROM tracks")
            return {r["path"]: (r["mtime"] or 0.0, r["size"] or 0) for r in rows}

    def upsert_track(self, rec: dict) -> None:
        """Insert or update a single scanned track record."""
        self.upsert_tracks([rec])

    def upsert_tracks(self, records: Sequence[dict]) -> int:
        """Insert or update many records in one transaction.

        The scanner writes in batches. One commit per batch stops SQLite
        checkpointing the WAL after every file, which is what made the UI
        stutter while a scan was running.
        """
        if not records:
            return 0
        with self._lock:
            now = time.time()
            for rec in records:
                self._upsert_locked(rec, now)
            self._conn.commit()
            return len(records)

    def _upsert_locked(self, rec: dict, now: float) -> None:
        artist_id = self._get_or_create_artist(rec.get("artist") or "Unknown Artist")
        album_artist = rec.get("albumartist") or rec.get("artist") or "Unknown Artist"
        album_artist_id = self._get_or_create_artist(album_artist)
        album_id = self._get_or_create_album(
            rec.get("album") or "Unknown Album", album_artist_id, rec.get("year")
        )
        if rec.get("art_path"):
            self._set_album_art(album_id, rec["art_path"])

        existing = self._conn.execute(
            "SELECT id FROM tracks WHERE path = ?", (rec["path"],)
        ).fetchone()
        values = (
            rec.get("title") or Path(rec["path"]).stem,
            artist_id,
            album_id,
            rec.get("track_no"),
            rec.get("disc_no"),
            rec.get("genre"),
            rec.get("subgenre"),
            rec.get("year"),
            rec.get("duration"),
            rec.get("bitrate"),
            rec.get("samplerate"),
            rec.get("channels"),
            rec.get("size"),
            rec.get("mtime"),
            rec.get("rg_track_gain"),
            rec.get("rg_track_peak"),
            rec.get("rg_album_gain"),
        )
        if existing:
            self._conn.execute(
                """UPDATE tracks SET
                       title=?, artist_id=?, album_id=?, track_no=?, disc_no=?,
                       genre=?, subgenre=?, year=?, duration=?, bitrate=?, samplerate=?,
                       channels=?, size=?, mtime=?,
                       rg_track_gain=?, rg_track_peak=?, rg_album_gain=?
                   WHERE id = ?""",
                values + (existing["id"],),
            )
        else:
            self._conn.execute(
                """INSERT INTO tracks
                       (title, artist_id, album_id, track_no, disc_no, genre, subgenre, year,
                        duration, bitrate, samplerate, channels, size, mtime,
                        rg_track_gain, rg_track_peak, rg_album_gain,
                        path, added_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                values + (rec["path"], now),
            )

    def remove_missing_tracks(self, seen_paths: Sequence[str]) -> int:
        """Drop rows for files that no longer exist on disk."""
        with self._lock:
            self._conn.execute("CREATE TEMP TABLE IF NOT EXISTS scan_seen(path TEXT PRIMARY KEY)")
            self._conn.execute("DELETE FROM scan_seen")
            self._conn.executemany(
                "INSERT OR IGNORE INTO scan_seen(path) VALUES(?)",
                ((p,) for p in seen_paths),
            )
            cur = self._conn.execute(
                "DELETE FROM tracks WHERE path NOT IN (SELECT path FROM scan_seen)"
            )
            removed = cur.rowcount
            self._conn.execute(
                "DELETE FROM albums WHERE id NOT IN"
                " (SELECT album_id FROM tracks WHERE album_id IS NOT NULL)"
            )
            self._conn.execute(
                "DELETE FROM artists WHERE id NOT IN"
                " (SELECT artist_id FROM tracks WHERE artist_id IS NOT NULL)"
                " AND id NOT IN (SELECT artist_id FROM albums WHERE artist_id IS NOT NULL)"
            )
            self._conn.commit()
            # Album/artist ids may have been recycled by SQLite; rebuild caches lazily.
            self._artist_ids.clear()
            self._album_ids.clear()
            self._load_caches()
            return removed

    # ------------------------------------------------------------------- reads

    @staticmethod
    def _track(row: sqlite3.Row) -> Track:
        return Track(*row)

    @staticmethod
    def _album(row: sqlite3.Row) -> Album:
        return Album(
            id=row["id"],
            title=row["title"],
            artist=row["artist"],
            artist_id=row["artist_id"],
            year=row["year"],
            art_path=row["art_path"],
            track_count=row["track_count"],
            duration=row["duration"] or 0.0,
            is_compilation=bool(row["is_compilation"]) if "is_compilation" in row.keys() else False,
            release_type=row["release_type"] if "release_type" in row.keys() else None,
            rating=int(row["rating"] or 0) if "rating" in row.keys() else 0,
            favorite=bool(row["favorite"]) if "favorite" in row.keys() else False,
        )

    def tracks(self, order: str = "title", limit: int | None = None) -> list[Track]:
        clause = ORDER_CLAUSES.get(order, ORDER_CLAUSES["title"])
        sql = f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} ORDER BY {clause}"
        params: tuple = ()
        if limit:
            sql += " LIMIT ?"
            params = (limit,)
        with self._lock:
            return [self._track(r) for r in self._conn.execute(sql, params)]

    def track(self, track_id: int) -> Optional[Track]:
        with self._lock:
            row = self._conn.execute(
                f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} WHERE t.id = ?", (track_id,)
            ).fetchone()
        return self._track(row) if row else None

    def track_by_path(self, path: str) -> Optional[Track]:
        with self._lock:
            row = self._conn.execute(
                f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} WHERE t.path = ?", (path,)
            ).fetchone()
        return self._track(row) if row else None

    def tracks_by_ids(self, ids: Sequence[int]) -> list[Track]:
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} WHERE t.id IN ({placeholders})", tuple(ids)
            )
        by_id = {row["id"]: self._track(row) for row in rows}
        return [by_id[i] for i in ids if i in by_id]

    def tracks_for_years(self, start: int, end: int, limit: int | None = None) -> list[Track]:
        """Tracks released between two years (inclusive), title order."""
        sql = (
            f"SELECT {TRACK_COLUMNS} {TRACK_JOINS}"
            f" WHERE t.year BETWEEN ? AND ? ORDER BY {ORDER_CLAUSES['title']}"
        )
        params: tuple = (int(start), int(end))
        if limit:
            sql += " LIMIT ?"
            params += (int(limit),)
        with self._lock:
            return [self._track(r) for r in self._conn.execute(sql, params)]

    def albums(self) -> list[Album]:
        sql = """
            SELECT al.id, al.title, al.artist_id, al.year, al.art_path,
                   al.is_compilation, al.release_type, al.rating, al.favorite,
                   ar.name AS artist,
                   COUNT(t.id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM albums al
            LEFT JOIN artists ar ON ar.id = al.artist_id
            LEFT JOIN tracks  t  ON t.album_id = al.id
            GROUP BY al.id
            HAVING track_count > 0
            ORDER BY al.title COLLATE NOCASE
        """
        with self._lock:
            return [self._album(r) for r in self._conn.execute(sql)]

    def compilation_albums(self) -> list[Album]:
        """Albums flagged as compilations, newest first."""
        sql = """
            SELECT al.id, al.title, al.artist_id, al.year, al.art_path,
                   al.is_compilation, al.release_type, al.rating, al.favorite,
                   ar.name AS artist,
                   COUNT(t.id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM albums al
            LEFT JOIN artists ar ON ar.id = al.artist_id
            LEFT JOIN tracks  t  ON t.album_id = al.id
            WHERE al.is_compilation = 1
            GROUP BY al.id
            HAVING track_count > 0
            ORDER BY al.year DESC, al.title COLLATE NOCASE
        """
        with self._lock:
            return [self._album(r) for r in self._conn.execute(sql)]

    def album(self, album_id: int) -> Optional[Album]:
        sql = """            SELECT al.id, al.title, al.artist_id, al.year, al.art_path,
                   al.is_compilation, al.release_type, al.rating, al.favorite,
                   ar.name AS artist,
                   COUNT(t.id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM albums al
            LEFT JOIN artists ar ON ar.id = al.artist_id
            LEFT JOIN tracks  t  ON t.album_id = al.id
            WHERE al.id = ?
            GROUP BY al.id
        """
        with self._lock:
            row = self._conn.execute(sql, (album_id,)).fetchone()
        return self._album(row) if row else None

    def album_tracks(self, album_id: int) -> list[Track]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} WHERE t.album_id = ?"
                " ORDER BY t.disc_no, t.track_no, t.title COLLATE NOCASE",
                (album_id,),
            )
            return [self._track(r) for r in rows]

    def artists(self) -> list[Artist]:
        sql = """
            SELECT ar.id, ar.name, ar.image_path, ar.favorite,
                   COUNT(DISTINCT CASE WHEN al.is_compilation = 1 THEN NULL
                                       ELSE t.album_id END) AS album_count,
                   COUNT(t.id) AS track_count
            FROM artists ar
            LEFT JOIN tracks t ON t.artist_id = ar.id
            LEFT JOIN albums al ON al.id = t.album_id
            GROUP BY ar.id
            HAVING track_count > 0
            ORDER BY ar.name COLLATE NOCASE
        """
        with self._lock:
            return [
                Artist(
                    id=r["id"],
                    name=r["name"],
                    image_path=r["image_path"],
                    album_count=r["album_count"],
                    track_count=r["track_count"],
                    favorite=bool(r["favorite"]),
                )
                for r in self._conn.execute(sql)
            ]

    def artist(self, artist_id: int) -> Optional[Artist]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT ar.id, ar.name, ar.image_path, ar.favorite,
                       COUNT(DISTINCT t.album_id) AS album_count,
                       COUNT(t.id) AS track_count
                FROM artists ar
                LEFT JOIN tracks t ON t.artist_id = ar.id
                WHERE ar.id = ?
                GROUP BY ar.id
                """,
                (artist_id,),
            ).fetchone()
        if not row:
            return None
        return Artist(
            id=row["id"],
            name=row["name"],
            image_path=row["image_path"],
            album_count=row["album_count"],
            track_count=row["track_count"],
            favorite=bool(row["favorite"]),
        )

    def artist_albums(self, artist_id: int) -> list[Album]:
        sql = """
            SELECT al.id, al.title, al.artist_id, al.year, al.art_path,
                   al.is_compilation, al.release_type, al.rating, al.favorite,
                   ar.name AS artist,
                   COUNT(t.id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM albums al
            LEFT JOIN artists ar ON ar.id = al.artist_id
            LEFT JOIN tracks  t  ON t.album_id = al.id
            WHERE al.is_compilation = 0
              AND (al.artist_id = ? OR al.id IN (
                SELECT DISTINCT album_id FROM tracks WHERE artist_id = ?
            ))
            GROUP BY al.id
            HAVING track_count > 0
            ORDER BY al.year, al.title COLLATE NOCASE
        """
        with self._lock:
            return [self._album(r) for r in self._conn.execute(sql, (artist_id, artist_id))]

    def artist_tracks(self, artist_id: int) -> list[Track]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} WHERE t.artist_id = ?"
                " ORDER BY al.title COLLATE NOCASE, t.disc_no, t.track_no, t.title",
                (artist_id,),
            )
            return [self._track(r) for r in rows]

    def genres(self) -> list[tuple[str, int]]:
        sql = """
            SELECT genre, COUNT(*) AS track_count
            FROM tracks
            WHERE genre IS NOT NULL AND TRIM(genre) <> ''
            GROUP BY genre COLLATE NOCASE
            ORDER BY genre COLLATE NOCASE
        """
        with self._lock:
            return [(r["genre"], r["track_count"]) for r in self._conn.execute(sql)]

    def genre_tracks(self, genre: str) -> list[Track]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} WHERE t.genre = ? COLLATE NOCASE"
                " ORDER BY ar.name COLLATE NOCASE, al.title COLLATE NOCASE, t.disc_no, t.track_no",
                (genre,),
            )
            return [self._track(r) for r in rows]

    def search_tracks(self, query: str, limit: int = 300) -> list[Track]:
        like = f"%{query.strip()}%"
        sql = (
            f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} "
            "WHERE t.title LIKE ? OR ar.name LIKE ? OR al.title LIKE ? OR t.genre LIKE ? "
            "ORDER BY t.title COLLATE NOCASE LIMIT ?"
        )
        with self._lock:
            rows = self._conn.execute(sql, (like, like, like, like, limit))
            return [self._track(r) for r in rows]

    def search_albums(self, query: str, limit: int = 24) -> list[Album]:
        like = f"%{query.strip()}%"
        sql = """
            SELECT al.id, al.title, al.artist_id, al.year, al.art_path,
                   al.is_compilation, al.release_type, al.rating, al.favorite,
                   ar.name AS artist,
                   COUNT(t.id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM albums al
            LEFT JOIN artists ar ON ar.id = al.artist_id
            LEFT JOIN tracks  t  ON t.album_id = al.id
            WHERE al.title LIKE ? OR ar.name LIKE ?
            GROUP BY al.id
            HAVING track_count > 0
            ORDER BY al.title COLLATE NOCASE
            LIMIT ?
        """
        with self._lock:
            return [self._album(r) for r in self._conn.execute(sql, (like, like, limit))]

    def search_artists(self, query: str, limit: int = 12) -> list[Artist]:
        like = f"%{query.strip()}%"
        sql = """
            SELECT ar.id, ar.name, ar.image_path,
                   COUNT(DISTINCT t.album_id) AS album_count,
                   COUNT(t.id) AS track_count
            FROM artists ar
            LEFT JOIN tracks t ON t.artist_id = ar.id
            WHERE ar.name LIKE ?
            GROUP BY ar.id
            HAVING track_count > 0
            ORDER BY ar.name COLLATE NOCASE
            LIMIT ?
        """
        with self._lock:
            return [
                Artist(
                    id=r["id"],
                    name=r["name"],
                    image_path=r["image_path"],
                    album_count=r["album_count"],
                    track_count=r["track_count"],
                )
                for r in self._conn.execute(sql, (like, limit))
            ]

    def search_genres(self, query: str, limit: int = 6) -> list[tuple[str, int]]:
        like = f"%{query.strip()}%"
        sql = """
            SELECT genre, COUNT(*) AS track_count
            FROM tracks
            WHERE genre IS NOT NULL AND TRIM(genre) <> '' AND genre LIKE ?
            GROUP BY genre COLLATE NOCASE
            ORDER BY track_count DESC, genre COLLATE NOCASE
            LIMIT ?
        """
        with self._lock:
            return [(r["genre"], r["track_count"]) for r in self._conn.execute(sql, (like, limit))]

    def search_playlists(self, query: str, limit: int = 6) -> list[Playlist]:
        like = f"%{query.strip()}%"
        sql = """
            SELECT p.id, p.name, p.created_at, p.smart, p.rules,
                   COUNT(pt.track_id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM playlists p
            LEFT JOIN playlist_tracks pt ON pt.playlist_id = p.id
            LEFT JOIN tracks t ON t.id = pt.track_id
            WHERE p.name LIKE ?
            GROUP BY p.id
            ORDER BY p.name COLLATE NOCASE
            LIMIT ?
        """
        with self._lock:
            playlists = [self._playlist(r) for r in self._conn.execute(sql, (like, limit))]
            return [self._refresh_smart_counts(p) for p in playlists]

    def stats(self) -> dict:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS tracks, COALESCE(SUM(duration), 0) AS duration,"
                " COALESCE(SUM(size), 0) AS size FROM tracks"
            ).fetchone()
            albums = self._conn.execute("SELECT COUNT(*) AS n FROM albums").fetchone()["n"]
            artists = self._conn.execute("SELECT COUNT(*) AS n FROM artists").fetchone()["n"]
        return {
            "tracks": row["tracks"],
            "duration": row["duration"],
            "size": row["size"],
            "albums": albums,
            "artists": artists,
        }

    # --------------------------------------------------------------- playlists

    @staticmethod
    def _playlist(row: sqlite3.Row) -> Playlist:
        keys = row.keys()
        return Playlist(
            id=row["id"],
            name=row["name"],
            created_at=row["created_at"],
            track_count=row["track_count"] if "track_count" in keys else 0,
            duration=row["duration"] if "duration" in keys else 0.0,
            smart=bool(row["smart"]) if "smart" in keys else False,
            rules=row["rules"] if "rules" in keys else None,
        )

    def playlists(self) -> list[Playlist]:
        sql = """
            SELECT p.id, p.name, p.created_at, p.smart, p.rules,
                   COUNT(pt.track_id) AS track_count,
                   COALESCE(SUM(t.duration), 0) AS duration
            FROM playlists p
            LEFT JOIN playlist_tracks pt ON pt.playlist_id = p.id
            LEFT JOIN tracks t ON t.id = pt.track_id
            GROUP BY p.id
            ORDER BY p.name COLLATE NOCASE
        """
        with self._lock:
            playlists = [self._playlist(r) for r in self._conn.execute(sql)]
            return [self._refresh_smart_counts(p) for p in playlists]

    def playlist(self, playlist_id: int) -> Optional[Playlist]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT p.id, p.name, p.created_at, p.smart, p.rules,
                       COUNT(pt.track_id) AS track_count,
                       COALESCE(SUM(t.duration), 0) AS duration
                FROM playlists p
                LEFT JOIN playlist_tracks pt ON pt.playlist_id = p.id
                LEFT JOIN tracks t ON t.id = pt.track_id
                WHERE p.id = ?
                GROUP BY p.id
                """,
                (playlist_id,),
            ).fetchone()
        return self._refresh_smart_counts(self._playlist(row)) if row else None

    def create_playlist(self, name: str) -> int:
        name = name.strip() or "New Playlist"
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO playlists(name, created_at) VALUES(?, ?)", (name, time.time())
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def create_smart_playlist(self, name: str, rules) -> int:
        spec = self.normalise_rules(rules)
        name = name.strip() or "Smart Playlist"
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO playlists(name, created_at, smart, rules)"
                " VALUES(?, ?, 1, ?)",
                (name, time.time(), json.dumps(spec)),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def update_smart_playlist(self, playlist_id: int, rules) -> None:
        spec = self.normalise_rules(rules)
        with self._lock:
            self._conn.execute(
                "UPDATE playlists SET rules = ? WHERE id = ? AND smart = 1",
                (json.dumps(spec), playlist_id),
            )
            self._conn.commit()

    def _refresh_smart_counts(self, playlist: Playlist) -> Playlist:
        if not playlist.smart:
            return playlist
        tracks = self._smart_tracks(playlist.rules)
        playlist.track_count = len(tracks)
        playlist.duration = sum(float(track.duration or 0.0) for track in tracks)
        return playlist

    def rename_playlist(self, playlist_id: int, name: str) -> None:
        name = name.strip() or "New Playlist"
        with self._lock:
            self._conn.execute("UPDATE playlists SET name = ? WHERE id = ?", (name, playlist_id))
            self._conn.commit()

    def delete_playlist(self, playlist_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM playlists WHERE id = ?", (playlist_id,))
            self._conn.commit()

    def playlist_tracks(self, playlist_id: int) -> list[Track]:
        with self._lock:
            row = self._conn.execute(
                "SELECT smart, rules FROM playlists WHERE id = ?", (playlist_id,)
            ).fetchone()
            if row is not None and row["smart"]:
                tracks = self._smart_tracks(row["rules"])
            else:
                tracks = [
                    self._track(r)
                    for r in self._conn.execute(
                        f"""SELECT {TRACK_COLUMNS}
                            FROM playlist_tracks pt
                            JOIN tracks t ON t.id = pt.track_id
                            LEFT JOIN albums al ON al.id = t.album_id
                            LEFT JOIN artists ar ON ar.id = t.artist_id
                            WHERE pt.playlist_id = ?
                            ORDER BY pt.position""",
                        (playlist_id,),
                    )
                ]
            return tracks

    # ------------------------------------------------------------ smart lists

    SMART_FIELDS = {
        "title": ("t.title", "text"),
        "artist": ("ar.name", "text"),
        "album": ("al.title", "text"),
        "genre": ("t.genre", "text"),
        "year": ("t.year", "number"),
        "rating": ("t.rating", "number"),
        "favorite": ("t.favorite", "bool"),
        "play_count": ("t.play_count", "number"),
        "duration": ("t.duration", "duration"),
        "last_played": ("t.last_played", "days"),
        "added": ("t.added_at", "days"),
    }

    SMART_SORTS = {
        "title": "t.title COLLATE NOCASE, ar.name COLLATE NOCASE",
        "artist": "ar.name COLLATE NOCASE, al.title COLLATE NOCASE, t.disc_no, t.track_no",
        "album": "al.title COLLATE NOCASE, t.disc_no, t.track_no",
        "year": "t.year, al.title COLLATE NOCASE",
        "rating": "t.rating DESC, t.title COLLATE NOCASE",
        "play_count": "t.play_count DESC, t.title COLLATE NOCASE",
        "last_played": "t.last_played IS NULL, t.last_played DESC",
        "added": "t.added_at DESC",
        "duration": "t.duration DESC",
        "random": "RANDOM()",
    }

    @staticmethod
    def normalise_rules(rules) -> dict:
        """Validate a smart-playlist specification, discarding unknown parts."""
        if isinstance(rules, str):
            try:
                rules = json.loads(rules)
            except (TypeError, ValueError):
                rules = {}
        if not isinstance(rules, dict):
            rules = {}
        match = "any" if rules.get("match") == "any" else "all"
        clean = []
        for rule in rules.get("rules") or []:
            if not isinstance(rule, dict):
                continue
            field = str(rule.get("field") or "")
            op = str(rule.get("op") or "")
            if field in Database.SMART_FIELDS and op:
                clean.append({"field": field, "op": op, "value": rule.get("value")})
        sort = str(rules.get("sort") or "title")
        if sort not in Database.SMART_SORTS:
            sort = "title"
        try:
            limit = int(rules.get("limit") or 500)
        except (TypeError, ValueError):
            limit = 500
        return {
            "match": match,
            "rules": clean,
            "sort": sort,
            "limit": max(1, min(5000, limit)),
        }

    def _smart_tracks(self, rules) -> list[Track]:
        spec = self.normalise_rules(rules)
        clauses: list[str] = []
        params: list = []
        now = time.time()
        for rule in spec["rules"]:
            column, kind = self.SMART_FIELDS[rule["field"]]
            op = rule["op"]
            value = rule.get("value")
            if kind == "text":
                text = str(value or "").strip()
                if not text:
                    continue
                if op == "is":
                    clauses.append(f"{column} = ? COLLATE NOCASE")
                    params.append(text)
                elif op == "is_not":
                    clauses.append(f"({column} IS NULL OR {column} <> ? COLLATE NOCASE)")
                    params.append(text)
                else:  # contains
                    clauses.append(f"{column} LIKE ?")
                    params.append(f"%{text}%")
            elif kind == "bool":
                clauses.append(f"{column} = ?")
                params.append(1 if value else 0)
            elif kind == "days":
                try:
                    days = float(value)
                except (TypeError, ValueError):
                    continue
                cutoff = now - days * 86400
                if op == "older_than":
                    clauses.append(f"({column} IS NOT NULL AND {column} <= ?)")
                else:  # within
                    clauses.append(f"({column} IS NOT NULL AND {column} >= ?)")
                params.append(cutoff)
            else:  # number / duration
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    continue
                if kind == "duration":
                    number *= 60.0
                if op == "at_least":
                    clauses.append(f"{column} >= ?")
                elif op == "at_most":
                    clauses.append(f"{column} <= ?")
                elif op == "is":
                    clauses.append(f"{column} = ?")
                else:
                    continue
                params.append(number)
        where = ""
        if clauses:
            joiner = " OR " if spec["match"] == "any" else " AND "
            where = "WHERE " + joiner.join(clauses)
        order = self.SMART_SORTS[spec["sort"]]
        sql = (
            f"SELECT {TRACK_COLUMNS} {TRACK_JOINS} {where}"
            f" ORDER BY {order} LIMIT ?"
        )
        try:
            rows = self._conn.execute(sql, params + [spec["limit"]])
        except sqlite3.Error:
            return []
        return [self._track(r) for r in rows]

    def playlist_track_ids(self, playlist_id: int) -> list[int]:
        with self._lock:
            row = self._conn.execute(
                "SELECT smart FROM playlists WHERE id = ?", (playlist_id,)
            ).fetchone()
            if row is not None and row["smart"]:
                return [track.id for track in self.playlist_tracks(playlist_id)]
            return [
                r["track_id"]
                for r in self._conn.execute(
                    "SELECT track_id FROM playlist_tracks WHERE playlist_id = ? ORDER BY position",
                    (playlist_id,),
                )
            ]

    def add_to_playlist(self, playlist_id: int, track_id: int) -> bool:
        with self._lock:
            smart = self._conn.execute(
                "SELECT smart FROM playlists WHERE id = ?", (playlist_id,)
            ).fetchone()
            if smart is None or smart["smart"]:
                return False
            exists = self._conn.execute(
                "SELECT 1 FROM playlist_tracks WHERE playlist_id = ? AND track_id = ?",
                (playlist_id, track_id),
            ).fetchone()
            if exists:
                return False
            row = self._conn.execute(
                "SELECT COALESCE(MAX(position), -1) AS pos FROM playlist_tracks WHERE playlist_id = ?",
                (playlist_id,),
            ).fetchone()
            self._conn.execute(
                "INSERT INTO playlist_tracks(playlist_id, track_id, position) VALUES(?, ?, ?)",
                (playlist_id, track_id, row["pos"] + 1),
            )
            self._conn.commit()
            return True

    def remove_from_playlist(self, playlist_id: int, track_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM playlist_tracks WHERE playlist_id = ? AND track_id = ?",
                (playlist_id, track_id),
            )
            self._conn.commit()

    def move_playlist_track(self, playlist_id: int, from_index: int, to_index: int) -> bool:
        """Move one playlist entry and renumber the rest in a single transaction."""
        with self._lock:
            rows = [
                row["track_id"]
                for row in self._conn.execute(
                    "SELECT track_id FROM playlist_tracks"
                    " WHERE playlist_id = ? ORDER BY position",
                    (playlist_id,),
                )
            ]
            if not (0 <= from_index < len(rows)):
                return False
            track_id = rows.pop(from_index)
            to_index = max(0, min(int(to_index), len(rows)))
            if to_index == from_index:
                return False
            rows.insert(to_index, track_id)
            self._conn.executemany(
                "UPDATE playlist_tracks SET position = ?"
                " WHERE playlist_id = ? AND track_id = ?",
                ((position, playlist_id, tid) for position, tid in enumerate(rows)),
            )
            self._conn.commit()
            return True

    def delete_track(self, track_id: int) -> None:
        """Remove one track row without touching the file on disk."""
        with self._lock:
            self._conn.execute("DELETE FROM tracks WHERE id = ?", (track_id,))
            self._conn.execute(
                "DELETE FROM albums WHERE id NOT IN"
                " (SELECT album_id FROM tracks WHERE album_id IS NOT NULL)"
            )
            self._conn.execute(
                "DELETE FROM artists WHERE id NOT IN"
                " (SELECT artist_id FROM tracks WHERE artist_id IS NOT NULL)"
                " AND id NOT IN (SELECT artist_id FROM albums WHERE artist_id IS NOT NULL)"
            )
            self._conn.commit()
            self._artist_ids.clear()
            self._album_ids.clear()
            self._load_caches()

    def clear_library(self) -> int:
        """Drop every scanned track, album and artist, keeping playlists."""
        with self._lock:
            removed = self._conn.execute("SELECT COUNT(*) AS n FROM tracks").fetchone()["n"]
            self._conn.execute("DELETE FROM tracks")
            self._conn.execute("DELETE FROM albums")
            self._conn.execute("DELETE FROM artists")
            self._conn.commit()
            self._artist_ids.clear()
            self._album_ids.clear()
            return int(removed)

    def missing_tracks(self) -> list[Track]:
        """Tracks whose files have disappeared since the last scan."""
        missing = []
        for track in self.tracks():
            try:
                if not os.path.isfile(track.path):
                    missing.append(track)
            except OSError:
                missing.append(track)
        return missing

    def duplicate_tracks(self) -> list[list[Track]]:
        """Groups of tracks that look like the same recording."""
        groups: dict[tuple, list[Track]] = {}
        for track in self.tracks():
            duration = round(float(track.duration or 0.0))
            if duration <= 0:
                continue
            key = (
                (track.title or "").casefold().strip(),
                track.artist_id,
                duration,
            )
            groups.setdefault(key, []).append(track)
        result = [group for group in groups.values() if len(group) > 1]
        result.sort(key=lambda group: (group[0].title or "").casefold())
        return result
