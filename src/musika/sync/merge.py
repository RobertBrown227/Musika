"""Merge phone curation reports into the desktop library.

The rules are the ones pinned in ``docs/sync-protocol.md`` and
``docs/epics-1.6.md`` (C11):

* ``rating`` and ``favorite`` are last-writer-wins by ``curation_updated_at``;
  a tie keeps the desktop value.
* ``play_count`` is the maximum of the two sides, never a replacement that
  could lower the desktop count.
* ``last_played`` takes the newer timestamp.
* Unknown track ids are skipped, not errors.
* Every accepted report is persisted through ``Database.save_sync_report`` so a
  phone that was offline can have its pending report replayed later. Applying
  the same report twice is harmless: the play count is a maximum, not a sum.

Nothing here imports GTK or performs network IO.
"""

from __future__ import annotations

import time
from typing import Any, Iterable, Mapping, Optional

__all__ = ["apply_report"]


def _number(value: Any, default: Optional[float] = None) -> Optional[float]:
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _integer(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _track_id(db, report: Mapping[str, Any]) -> Optional[int]:
    """Resolve a report row to a desktop track id.

    The server sends ``track_id`` after mapping the phone's SHA-256, but
    persisted rows and tests may carry only a digest. The digest lookup uses
    the sync hash cache (path -> sha256) without touching the network.
    """
    raw = report.get("track_id")
    if raw is not None:
        try:
            return int(raw)
        except (TypeError, ValueError):
            return None
    digest = report.get("sha256")
    if not isinstance(digest, str) or not digest:
        return None
    digest = digest.lower()
    try:
        with db._lock:  # noqa: SLF001 - read-only, guarded by the DB lock
            row = db._conn.execute(  # noqa: SLF001
                "SELECT t.id FROM tracks t"
                " JOIN sync_hashes s ON s.path = t.path"
                " WHERE s.sha256 = ? LIMIT 1",
                (digest,),
            ).fetchone()
    except Exception:
        return None
    return int(row[0]) if row is not None else None


def _desktop_row(db, track_id: int):
    with db._lock:  # noqa: SLF001 - read-only, guarded by the DB lock
        return db._conn.execute(  # noqa: SLF001
            "SELECT id, rating, favorite, play_count, last_played,"
            " curation_updated_at FROM tracks WHERE id = ?",
            (int(track_id),),
        ).fetchone()


def _apply_desktop(db, track_id: int, *, rating: int, favorite: bool,
                   play_count: int, last_played, curation: Optional[float]) -> None:
    """Write the merged values in one transaction.

    The phone's timestamp is kept verbatim when it wins curation; using the
    public setters here would stamp ``time.time()`` and erase the ordering that
    the next report depends on.
    """
    with db._lock:  # noqa: SLF001 - the Database lock guards the connection
        db._conn.execute(  # noqa: SLF001
            "UPDATE tracks SET rating = ?, favorite = ?, play_count = ?,"
            " last_played = ?, curation_updated_at = ? WHERE id = ?",
            (
                max(0, min(5, int(rating))),
                int(bool(favorite)),
                max(0, int(play_count)),
                last_played,
                float(curation or 0.0),
                int(track_id),
            ),
        )
        db._conn.commit()  # noqa: SLF001


def apply_report(db, device_id: str, reports: Iterable[Mapping[str, Any]]) -> dict:
    """Merge *reports* and persist them for *device_id*.

    Returns ``{"matched": int, "conflicted": list, "skipped": int}``. Each
    conflict entry names the track, the fields where the desktop was protected
    from a naive phone overwrite, and the winner.
    """
    now = time.time()
    device = None
    try:
        device = db.sync_device(device_id)
    except Exception:
        device = None

    prepared: list[dict] = []
    desktop: dict[int, Any] = {}
    skipped = 0

    for report in reports or ():
        if not isinstance(report, Mapping):
            skipped += 1
            continue
        track_id = _track_id(db, report)
        if track_id is None:
            skipped += 1
            continue
        row = _desktop_row(db, track_id)
        if row is None:
            skipped += 1
            continue
        desktop[track_id] = row

        desktop_rating = _integer(row["rating"])
        desktop_favorite = bool(row["favorite"])
        desktop_play = max(0, _integer(row["play_count"]))
        desktop_last = _number(row["last_played"], None)
        desktop_curation = _number(row["curation_updated_at"], 0.0) or 0.0

        rating = (
            max(0, min(5, _integer(report.get("rating"))))
            if "rating" in report
            else desktop_rating
        )
        favorite = (
            bool(report.get("favorite"))
            if "favorite" in report
            else desktop_favorite
        )
        phone_play = max(0, _integer(report.get("play_count")))
        phone_last = _number(report.get("last_played"), None)
        updated_at = _number(report.get("updated_at"), 0.0) or 0.0

        prepared.append(
            {
                "track_id": track_id,
                "play_count": phone_play,
                "last_played": phone_last,
                "rating": rating,
                "favorite": favorite,
                "updated_at": updated_at,
                "_desktop_play": desktop_play,
                "_desktop_last": desktop_last,
                "_desktop_curation": desktop_curation,
                "_desktop_rating": desktop_rating,
                "_desktop_favorite": desktop_favorite,
                "_has_last": "last_played" in report,
                "_has_play": "play_count" in report,
                "_has_curation": "rating" in report or "favorite" in report,
            }
        )

    # Persist first: this is also the offline pending-report store. It already
    # applies the play-count maximum and newer last-played timestamp.
    if device is not None and prepared:
        rows = [
            {
                "track_id": item["track_id"],
                "play_count": item["play_count"],
                "last_played": item["last_played"],
                "rating": item["rating"],
                "favorite": item["favorite"],
                "updated_at": item["updated_at"],
            }
            for item in prepared
        ]
        try:
            db.save_sync_report(device_id, rows)
        except Exception:
            # A device deleted mid-report must not stop the desktop merge.
            pass

    matched = 0
    conflicted: list[dict] = []
    for item in prepared:
        track_id = int(item["track_id"])
        row = desktop.get(track_id)
        if row is None:
            skipped += 1
            continue

        desktop_play = int(item["_desktop_play"])
        desktop_last = item["_desktop_last"]
        desktop_curation = float(item["_desktop_curation"])
        phone_play = int(item["play_count"])
        phone_last = item["last_played"]
        updated_at = float(item["updated_at"])

        play_count = max(desktop_play, phone_play)
        last_played = desktop_last
        if phone_last is not None and (last_played is None or phone_last > last_played):
            last_played = phone_last

        # Curation is row-level LWW. A phone timestamp must be strictly newer;
        # an equal timestamp is a tie and keeps the desktop values. A report
        # that carries no rating/favourite must not bump the timestamp.
        if item["_has_curation"] and updated_at > desktop_curation:
            rating = int(item["rating"])
            favorite = bool(item["favorite"])
            curation = updated_at
        else:
            rating = int(item["_desktop_rating"])
            favorite = bool(item["_desktop_favorite"])
            curation = desktop_curation

        _apply_desktop(
            db,
            track_id,
            rating=rating,
            favorite=favorite,
            play_count=play_count,
            last_played=last_played,
            curation=curation,
        )
        matched += 1

        fields: list[str] = []
        if item["_has_curation"] and updated_at <= desktop_curation:
            if int(item["rating"]) != int(item["_desktop_rating"]):
                fields.append("rating")
            if bool(item["favorite"]) != bool(item["_desktop_favorite"]):
                fields.append("favorite")
        if item["_has_play"] and desktop_play > phone_play:
            fields.append("play_count")
        if item["_has_last"]:
            if phone_last is None:
                if desktop_last is not None:
                    fields.append("last_played")
            elif desktop_last is not None and phone_last < float(desktop_last):
                fields.append("last_played")

        if fields:
            conflicted.append(
                {
                    "track_id": track_id,
                    "fields": sorted(set(fields)),
                    "winner": "desktop",
                }
            )

    if device is not None and matched:
        try:
            db.update_sync_device(device_id, last_seen=now)
        except Exception:
            pass

    return {
        "matched": matched,
        "conflicted": conflicted,
        "skipped": skipped,
    }
