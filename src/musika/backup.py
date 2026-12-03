"""Curation backup and restore: ratings, favourites, playlists, history, settings.

The backup never touches audio files. It stores the curation that lives in
``library.db`` plus a small whitelist of settings, and restores it into a
library whose files may have moved: an exact path match wins, then a
fingerprint match, and anything ambiguous is reported rather than guessed.

History is aggregate-only. ``Database`` exposes ``record_play`` for writing and
no per-event reader, so ``include_history=True`` stores one history row per
track (play count and last played) and restores counts by replaying them
through ``record_play``. Raw ``play_events`` rows are neither exported nor
invented, and ``last_played`` cannot be backdated through the public API.
"""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from .config import Config
from .db import Database
from .models import Album, Artist, Playlist, Track

SCHEMA = "musika-curation/1"

# Settings that are safe to carry between machines. Anything that names a
# path, a provider, a session, a binary or an API key is deliberately absent.
SETTINGS_KEYS: tuple[str, ...] = (
    "theme",
    "color_scheme",
    "grid_scale",
    "volume",
    "shuffle",
    "repeat",
    "close_to_tray",
    "equalizer_enabled",
    "equalizer_preset",
    "equalizer_bands",
    "equalizer_user_presets",
    "replaygain_mode",
    "gapless_enabled",
)

_EMPTY_RULES = {"match": "all", "rules": [], "sort": "title", "limit": 500}


@dataclass
class RestoreReport:
    """What an import changed, in plain JSON-friendly values.

    ``matched``/``unmatched`` count the backup's track entries only;
    ``skipped`` adds ambiguous tracks, unresolved playlist refs and album,
    artist or playlist entries that do not exist locally. The detail lists hold
    one row per decision so the UI can explain what was not applied.
    """

    matched: int = 0
    unmatched: int = 0
    skipped: int = 0
    playlists_created: int = 0
    playlists_updated: int = 0
    history_imported: int = 0
    unmatched_tracks: list[dict[str, Any]] = field(default_factory=list)
    ambiguous_tracks: list[dict[str, Any]] = field(default_factory=list)
    unmatched_albums: list[dict[str, Any]] = field(default_factory=list)
    unmatched_artists: list[dict[str, Any]] = field(default_factory=list)
    unmatched_playlists: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _app_version() -> Optional[str]:
    try:
        import musika

        version = getattr(musika, "__version__", None) or getattr(musika, "APP_VERSION", None)
    except Exception:  # a broken install must not break a backup
        return None
    return str(version) if version else None


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _fingerprint(title: Any, artist: Any, album: Any, duration: Any) -> tuple[str, str, str, int]:
    try:
        seconds = int(round(float(duration or 0.0)))
    except (TypeError, ValueError):
        seconds = 0
    return (
        str(title or "").strip().casefold(),
        str(artist or "").strip().casefold(),
        str(album or "").strip().casefold(),
        seconds,
    )


def _ref_fingerprint(ref: dict[str, Any]) -> tuple[str, str, str, int]:
    stored = ref.get("fingerprint")
    if isinstance(stored, dict):
        return _fingerprint(
            stored.get("title"),
            stored.get("artist"),
            stored.get("album"),
            stored.get("duration"),
        )
    if isinstance(stored, (list, tuple)) and len(stored) == 4:
        try:
            return (str(stored[0] or "").casefold(), str(stored[1] or "").casefold(),
                    str(stored[2] or "").casefold(), int(stored[3]))
        except (TypeError, ValueError):
            pass
    return _fingerprint(ref.get("title"), ref.get("artist"), ref.get("album"), ref.get("duration"))


def _track_ref(track: Track) -> dict[str, Any]:
    return {
        "path": track.path,
        "fingerprint": list(
            _fingerprint(track.title, track.artist, track.album, track.duration)
        ),
        "title": track.title,
        "artist": track.artist,
        "album": track.album,
        "duration": track.duration,
    }


def _export_track(track: Track) -> dict[str, Any]:
    entry = _track_ref(track)
    entry.update(
        {
            "rating": int(track.rating or 0),
            "favorite": bool(track.favorite),
            "play_count": int(track.play_count or 0),
            "last_played": track.last_played,
        }
    )
    return entry


def _export_playlist(database: Database, playlist: Playlist) -> dict[str, Any]:
    rules: Optional[dict[str, Any]] = None
    if playlist.smart:
        try:
            parsed = json.loads(playlist.rules) if playlist.rules else None
        except (TypeError, ValueError):
            parsed = None
        rules = parsed if isinstance(parsed, dict) else None
    refs = [] if playlist.smart else [
        _track_ref(track) for track in database.playlist_tracks(playlist.id)
    ]
    return {
        "name": playlist.name,
        "smart": bool(playlist.smart),
        "rules": rules,
        "created_at": playlist.created_at,
        "tracks": refs,
    }


def _export_settings(config: Config) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    for key in SETTINGS_KEYS:
        value = config.get(key)
        if value is not None:
            settings[key] = value
    return settings


def _setting_is_valid(current: Any, value: Any) -> bool:
    """Keep a hand-edited backup from putting the wrong type into config.json."""
    if current is None:
        return isinstance(value, (str, int, float, bool, list, dict))
    if isinstance(current, bool):
        return isinstance(value, bool)
    if isinstance(current, (int, float)):
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    return isinstance(value, type(current))


def _export_history(tracks: list[Track]) -> list[dict[str, Any]]:
    # Aggregates, not raw events: Database has no public play_events reader.
    history = []
    for track in tracks:
        if not track.play_count and track.last_played is None:
            continue
        history.append(
            {
                "path": track.path,
                "fingerprint": list(
                    _fingerprint(track.title, track.artist, track.album, track.duration)
                ),
                "play_count": int(track.play_count or 0),
                "last_played": track.last_played,
            }
        )
    return history


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _load(path: str | Path) -> dict[str, Any]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"Could not read the curation backup: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"The curation backup is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("The curation backup is not a Musika backup file.")
    schema = data.get("schema")
    if schema == SCHEMA:
        return data
    if isinstance(schema, str) and schema.startswith("musika-curation/"):
        raise ValueError(
            f"Unsupported curation backup schema {schema!r}; this Musika reads {SCHEMA}."
        )
    raise ValueError("The file is not a Musika curation backup (no recognised schema).")


def export_curation(
    path: str | Path,
    *,
    include_history: bool = False,
    db: Optional[Database] = None,
    config: Optional[Config] = None,
) -> dict[str, Any]:
    """Write curation to ``path`` atomically and return the payload."""
    database = db if db is not None else Database()
    settings = config if config is not None else Config()

    tracks = database.tracks()
    albums = database.albums()
    artists = database.artists()
    playlists = database.playlists()
    version = _app_version()

    payload: dict[str, Any] = {
        "schema": SCHEMA,
        "exported_at": _now_iso(),
    }
    if version:
        payload["app_version"] = version
    payload.update(
        {
            "counts": {
                "tracks": len(tracks),
                "albums": len(albums),
                "artists": len(artists),
                "playlists": len(playlists),
                "play_events": 0,
            },
            "tracks": [_export_track(track) for track in tracks],
            "albums": [
                {
                    "title": album.title,
                    "artist": album.artist,
                    "year": album.year,
                    "rating": int(album.rating or 0),
                    "favorite": bool(album.favorite),
                }
                for album in albums
            ],
            "artists": [
                {
                    "name": artist.name,
                    "favorite": bool(artist.favorite),
                    "image_path": artist.image_path,
                }
                for artist in artists
            ],
            "playlists": [_export_playlist(database, playlist) for playlist in playlists],
            "settings": _export_settings(settings),
        }
    )
    if include_history:
        history = _export_history(tracks)
        payload["play_events"] = history
        payload["counts"]["play_events"] = len(history)
    _atomic_write(Path(path), payload)
    return payload


class _TrackIndex:
    """Path and fingerprint lookup built once from the live library."""

    def __init__(self, tracks: list[Track]) -> None:
        self.by_path: dict[str, Track] = {}
        self.by_fingerprint: dict[tuple[str, str, str, int], list[Track]] = {}
        for track in tracks:
            self.by_path[track.path] = track
            key = _fingerprint(track.title, track.artist, track.album, track.duration)
            self.by_fingerprint.setdefault(key, []).append(track)

    def resolve(self, ref: dict[str, Any]) -> tuple[Optional[Track], str, list[str]]:
        path = ref.get("path")
        if isinstance(path, str) and path:
            track = self.by_path.get(path)
            if track is not None:
                return track, "matched", []
        candidates = self.by_fingerprint.get(_ref_fingerprint(ref), [])
        if len(candidates) == 1:
            return candidates[0], "matched", []
        if candidates:
            return None, "ambiguous", [candidate.path for candidate in candidates]
        return None, "unmatched", []


def _entry_label(ref: dict[str, Any]) -> dict[str, Any]:
    return {
        "path": ref.get("path"),
        "title": ref.get("title"),
        "artist": ref.get("artist"),
        "album": ref.get("album"),
    }


def _plan(data: dict[str, Any], database: Database) -> dict[str, Any]:
    tracks = database.tracks()
    index = _TrackIndex(tracks)

    track_items = []
    for entry in data.get("tracks") or []:
        if not isinstance(entry, dict):
            track_items.append(
                {"entry": {}, "track": None, "status": "unmatched", "candidates": []}
            )
            continue
        track, status, candidates = index.resolve(entry)
        track_items.append(
            {"entry": entry, "track": track, "status": status, "candidates": candidates}
        )

    album_index: dict[tuple[str, str], Album] = {}
    for album in database.albums():
        key = (album.title.casefold().strip(), (album.artist or "").casefold().strip())
        album_index.setdefault(key, album)
    album_items = []
    for entry in data.get("albums") or []:
        if not isinstance(entry, dict):
            continue
        key = (
            str(entry.get("title") or "").casefold().strip(),
            str(entry.get("artist") or "").casefold().strip(),
        )
        album_items.append({"entry": entry, "album": album_index.get(key)})

    artist_index = {artist.name.casefold().strip(): artist for artist in database.artists()}
    artist_items = []
    for entry in data.get("artists") or []:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").casefold().strip()
        artist_items.append({"entry": entry, "artist": artist_index.get(name)})

    playlist_index: dict[tuple[str, bool], Playlist] = {}
    for playlist in database.playlists():
        playlist_index.setdefault(
            (playlist.name.casefold().strip(), bool(playlist.smart)), playlist
        )
    playlist_items = []
    for entry in data.get("playlists") or []:
        if not isinstance(entry, dict):
            continue
        smart = bool(entry.get("smart"))
        name = str(entry.get("name") or "").casefold().strip()
        playlist = playlist_index.get((name, smart)) if name else None
        refs = []
        seen_ids: set[int] = set()
        ordered_ids: list[int] = []
        missing = []
        for ref in entry.get("tracks") or []:
            if not isinstance(ref, dict):
                continue
            track, status, candidates = index.resolve(ref)
            refs.append({"ref": ref, "track": track, "status": status,
                         "candidates": candidates})
            if status == "matched" and track is not None:
                if track.id not in seen_ids:
                    seen_ids.add(track.id)
                    ordered_ids.append(track.id)
            elif status != "matched":
                missing.append({"ref": ref, "status": status, "candidates": candidates})
        current_ids = (
            database.playlist_track_ids(playlist.id)
            if playlist is not None and not playlist.smart
            else []
        )
        playlist_items.append(
            {
                "entry": entry,
                "playlist": playlist,
                "smart": smart,
                "refs": refs,
                "ids": ordered_ids,
                "missing": missing,
                "current_ids": current_ids,
            }
        )

    settings = data.get("settings")
    return {
        "tracks": track_items,
        "albums": album_items,
        "artists": artist_items,
        "playlists": playlist_items,
        "settings": dict(settings) if isinstance(settings, dict) else {},
        "data": data,
    }


def _track_actions(
    entry: dict[str, Any], track: Track, replace: bool, include_history: bool
) -> dict[str, Any]:
    actions: dict[str, Any] = {}
    target_rating = max(0, min(5, _as_int(entry.get("rating"))))
    current_rating = int(track.rating or 0)
    if replace:
        if target_rating != current_rating:
            actions["rating"] = target_rating
    elif target_rating > 0 and current_rating == 0:
        actions["rating"] = target_rating

    target_favorite = bool(entry.get("favorite"))
    if replace:
        if target_favorite != bool(track.favorite):
            actions["favorite"] = target_favorite
    elif target_favorite and not track.favorite:
        actions["favorite"] = True

    if include_history:
        target_plays = max(0, _as_int(entry.get("play_count")))
        current_plays = int(track.play_count or 0)
        if replace:
            if target_plays > current_plays:
                actions["plays"] = target_plays - current_plays
            elif target_plays < current_plays:
                actions["plays_reduce"] = True
        elif target_plays > 0 and current_plays == 0:
            actions["plays"] = target_plays
    return actions


def _album_actions(entry: dict[str, Any], album: Album, replace: bool) -> dict[str, Any]:
    actions: dict[str, Any] = {}
    target_rating = max(0, min(5, _as_int(entry.get("rating"))))
    current_rating = int(album.rating or 0)
    if replace:
        if target_rating != current_rating:
            actions["rating"] = target_rating
    elif target_rating > 0 and current_rating == 0:
        actions["rating"] = target_rating

    target_favorite = bool(entry.get("favorite"))
    if replace:
        if target_favorite != bool(album.favorite):
            actions["favorite"] = target_favorite
    elif target_favorite and not album.favorite:
        actions["favorite"] = True
    return actions


def _artist_actions(entry: dict[str, Any], artist: Artist, replace: bool) -> dict[str, Any]:
    actions: dict[str, Any] = {}
    target_favorite = bool(entry.get("favorite"))
    if replace:
        if target_favorite != bool(artist.favorite):
            actions["favorite"] = target_favorite
    elif target_favorite and not artist.favorite:
        actions["favorite"] = True

    image_path = entry.get("image_path")
    if isinstance(image_path, str) and image_path:
        if replace:
            if image_path != artist.image_path:
                actions["image_path"] = image_path
        elif not artist.image_path:
            actions["image_path"] = image_path
    return actions


def _playlist_actions(item: dict[str, Any], replace: bool) -> dict[str, Any]:
    playlist = item["playlist"]
    if playlist is None:
        return {"create": True}
    if item["smart"]:
        rules = item["entry"].get("rules")
        if not isinstance(rules, dict):
            return {"changed": False, "rules": None}
        wanted = Database.normalise_rules(rules)
        current = Database.normalise_rules(playlist.rules)
        if replace:
            return {"changed": wanted != current, "rules": rules if wanted != current else None}
        if current == _EMPTY_RULES and wanted != current:
            return {"changed": True, "rules": rules}
        return {"changed": False, "rules": None, "rules_conflict": wanted != current}

    ids = item["ids"]
    current_ids = item["current_ids"]
    if replace:
        return {"changed": current_ids != ids, "clear": list(current_ids), "add": list(ids)}
    present = set(current_ids)
    add = [track_id for track_id in ids if track_id not in present]
    return {"changed": bool(add), "clear": [], "add": add}


def _report_unresolved(report: RestoreReport, item: dict[str, Any], name: str) -> None:
    for missing in item["missing"]:
        ref = missing["ref"]
        detail = _entry_label(ref)
        detail["playlist"] = name
        if missing["status"] == "ambiguous":
            detail["candidates"] = missing["candidates"][:10]
            report.ambiguous_tracks.append(detail)
        else:
            report.unmatched_tracks.append(detail)
        report.skipped += 1


def import_curation(
    path: str | Path,
    *,
    replace: bool = False,
    include_history: bool = False,
    db: Optional[Database] = None,
    config: Optional[Config] = None,
) -> RestoreReport:
    """Merge or replace curation from ``path`` and report every decision."""
    database = db if db is not None else Database()
    settings = config if config is not None else Config()
    data = _load(path)
    plan = _plan(data, database)
    report = RestoreReport()
    reduce_warnings = 0

    for item in plan["tracks"]:
        entry = item["entry"]
        track = item["track"]
        if item["status"] == "ambiguous":
            detail = _entry_label(entry)
            detail["candidates"] = item["candidates"][:10]
            report.ambiguous_tracks.append(detail)
            report.skipped += 1
            continue
        if track is None:
            report.unmatched_tracks.append(_entry_label(entry))
            report.unmatched += 1
            continue

        report.matched += 1
        actions = _track_actions(entry, track, replace, include_history)
        if "rating" in actions:
            database.set_track_rating(track.id, actions["rating"])
        if "favorite" in actions:
            database.set_track_favorite(track.id, actions["favorite"])
        if "plays" in actions:
            for _ in range(actions["plays"]):
                database.record_play(track.id, 0.0, completed=True)
            report.history_imported += 1
        if "plays_reduce" in actions:
            reduce_warnings += 1

    for item in plan["albums"]:
        album = item["album"]
        if album is None:
            report.unmatched_albums.append(
                {"title": item["entry"].get("title"), "artist": item["entry"].get("artist")}
            )
            report.skipped += 1
            continue
        actions = _album_actions(item["entry"], album, replace)
        if "rating" in actions:
            database.set_album_rating(album.id, actions["rating"])
        if "favorite" in actions:
            database.set_album_favorite(album.id, actions["favorite"])

    for item in plan["artists"]:
        artist = item["artist"]
        if artist is None:
            report.unmatched_artists.append({"name": item["entry"].get("name")})
            report.skipped += 1
            continue
        actions = _artist_actions(item["entry"], artist, replace)
        if "favorite" in actions:
            database.set_artist_favorite(artist.id, actions["favorite"])
        if "image_path" in actions:
            database.set_artist_image(artist.id, actions["image_path"])

    for item in plan["playlists"]:
        name = str(item["entry"].get("name") or "").strip()
        if not name:
            report.unmatched_playlists.append(
                {"name": item["entry"].get("name"), "smart": item["smart"]}
            )
            report.skipped += 1
            continue
        _report_unresolved(report, item, name)
        actions = _playlist_actions(item, replace)
        playlist = item["playlist"]
        if actions.get("create"):
            if item["smart"]:
                playlist_id = database.create_smart_playlist(name, item["entry"].get("rules"))
            else:
                playlist_id = database.create_playlist(name)
                for track_id in item["ids"]:
                    database.add_to_playlist(playlist_id, track_id)
            report.playlists_created += 1
            continue
        if not actions.get("changed"):
            if actions.get("rules_conflict"):
                report.warnings.append(
                    f"Smart playlist {name!r} has different rules; kept the local rules "
                    "(import with replace to overwrite them)."
                )
            continue
        for track_id in actions.get("clear", []):
            database.remove_from_playlist(playlist.id, track_id)
        for track_id in actions.get("add", []):
            database.add_to_playlist(playlist.id, track_id)
        if actions.get("rules") is not None:
            database.update_smart_playlist(playlist.id, actions["rules"])
        report.playlists_updated += 1

    if plan["settings"]:
        if replace:
            changed = False
            for key, value in plan["settings"].items():
                if key not in SETTINGS_KEYS:
                    continue
                current = settings.get(key)
                if not _setting_is_valid(current, value):
                    report.warnings.append(
                        f"Ignored setting {key!r}: the backup value has the wrong type."
                    )
                    continue
                if current != value:
                    settings.set(key, value, save=False)
                    changed = True
            if changed:
                settings.save()
        else:
            report.warnings.append(
                "Settings were not applied in merge mode; import with replace to restore "
                "theme, volume and playback settings."
            )

    backup_names = {
        (str(item["entry"].get("name") or "").strip().casefold(), item["smart"])
        for item in plan["playlists"]
    }
    extras = [
        playlist.name
        for playlist in database.playlists()
        if (playlist.name.casefold().strip(), bool(playlist.smart)) not in backup_names
    ]
    if extras:
        report.warnings.append(
            f"{len(extras)} playlist(s) in the library are not in the backup and were "
            "left in place."
        )
    if reduce_warnings:
        report.warnings.append(
            f"{reduce_warnings} track(s) have more local plays than the backup; play counts "
            "were not reduced because the public database API cannot lower them."
        )
    if report.history_imported:
        report.warnings.append(
            "Restored plays are recorded at import time; Musika cannot backdate "
            "last-played through its public database API."
        )
    return report


def preview_import(
    path: str | Path,
    *,
    db: Optional[Database] = None,
    config: Optional[Config] = None,
) -> dict[str, Any]:
    """Describe a restore without writing to the database or the filesystem."""
    database = db if db is not None else Database()
    data = _load(path)
    plan = _plan(data, database)

    would: dict[str, Any] = {
        "tracks": {
            "total": len(plan["tracks"]),
            "matched": 0,
            "unmatched": 0,
            "ambiguous": 0,
        },
        "albums": {"total": len(plan["albums"]), "matched": 0, "unmatched": 0},
        "artists": {"total": len(plan["artists"]), "matched": 0, "unmatched": 0},
        "playlists": {"new": [], "existing": []},
    }
    for item in plan["tracks"]:
        status = item["status"]
        key = status if status in ("matched", "unmatched", "ambiguous") else "unmatched"
        would["tracks"][key] += 1
    for item in plan["albums"]:
        would["albums"]["matched" if item["album"] is not None else "unmatched"] += 1
    for item in plan["artists"]:
        would["artists"]["matched" if item["artist"] is not None else "unmatched"] += 1
    for item in plan["playlists"]:
        name = str(item["entry"].get("name") or "").strip()
        key = "existing" if item["playlist"] is not None else "new"
        would["playlists"][key].append(name)

    merge = {"ratings": 0, "favourites": 0, "history_tracks": 0,
             "playlists_created": 0, "playlists_updated": 0, "settings_applied": False}
    overwrite = {"ratings": 0, "favourites": 0, "history_tracks": 0,
                 "playlists_created": 0, "playlists_updated": 0, "settings_applied": True}

    for item in plan["tracks"]:
        track = item["track"]
        if track is None:
            continue
        for replace, bucket in ((False, merge), (True, overwrite)):
            actions = _track_actions(item["entry"], track, replace, True)
            if "rating" in actions:
                bucket["ratings"] += 1
            if "favorite" in actions:
                bucket["favourites"] += 1
            if "plays" in actions:
                bucket["history_tracks"] += 1

    for item in plan["playlists"]:
        if item["playlist"] is None:
            merge["playlists_created"] += 1
            overwrite["playlists_created"] += 1
            continue
        if _playlist_actions(item, False).get("changed"):
            merge["playlists_updated"] += 1
        if _playlist_actions(item, True).get("changed"):
            overwrite["playlists_updated"] += 1

    history_available = any(
        _as_int(entry.get("play_count")) for entry in plan["data"].get("tracks") or []
        if isinstance(entry, dict)
    )
    if history_available:
        merge.setdefault("history_note", "requires include_history=True on import")
        overwrite.setdefault("history_note", "requires include_history=True on import")

    return {
        "schema": data.get("schema"),
        "exported_at": data.get("exported_at"),
        "app_version": data.get("app_version"),
        "counts": dict(data.get("counts") or {}),
        "settings": sorted(
            key for key in plan["settings"] if key in SETTINGS_KEYS
        ),
        "would_match": would,
        "merge": merge,
        "replace": overwrite,
    }
