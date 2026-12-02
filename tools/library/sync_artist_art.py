#!/usr/bin/env python3
"""Point artists.image_path at the downloaded portraits.

    python3 tools/library/sync_artist_art.py            # report
    python3 tools/library/sync_artist_art.py --apply    # update the database

The fetcher writes files to ~/.cache/musika/artists/<slug>.jpg (or a manual
override in ~/.local/share/musika/artist-art/). This copies that mapping into
SQLite so the app can show the images. Idempotent: run it after every fetch.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from fetch_artist_art import CACHE_DIR, OVERRIDE_DIR, slugify

DB = Path.home() / ".local/share/musika/library.db"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    artists = conn.execute(
        """
        SELECT ar.id, ar.name, ar.image_path, COUNT(t.id) AS tracks
        FROM artists ar JOIN tracks t ON t.artist_id = ar.id
        GROUP BY ar.id
        """
    ).fetchall()

    found = missing = cleared = 0
    updates = []
    for artist in artists:
        slug = slugify(artist["name"])
        candidates = [
            OVERRIDE_DIR / f"{slug}.jpg",
            OVERRIDE_DIR / f"{slug}.png",
            CACHE_DIR / f"{slug}.jpg",
            CACHE_DIR / f"{slug}.png",
        ]
        image = next((p for p in candidates if p.is_file() and p.stat().st_size > 5000), None)
        if image:
            found += 1
            if str(image) != (artist["image_path"] or ""):
                updates.append((str(image), artist["id"]))
        else:
            missing += 1
            if artist["image_path"]:
                updates.append((None, artist["id"]))
                cleared += 1

    if args.apply and updates:
        conn.executemany("UPDATE artists SET image_path = ? WHERE id = ?", updates)
        conn.commit()
    conn.close()

    print(json.dumps({
        "artists": len(artists),
        "images_found": found,
        "missing": missing,
        "rows_updated": len(updates) if args.apply else 0,
        "paths_cleared": cleared,
        "applied": args.apply,
        "cache_dir": str(CACHE_DIR),
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
