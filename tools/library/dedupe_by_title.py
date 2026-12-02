#!/usr/bin/env python3
"""Remove lower-quality duplicates of the same track within one album.

    python3 tools/library/dedupe_by_title.py            # report
    python3 tools/library/dedupe_by_title.py --apply

Two rips of one album can end up in the same album (case-different folder
names collapse in the database). The byte-level dedupe does not catch them
because the encodings differ. Within a single album, tracks are grouped by
normalised title and disc number; the highest-bitrate copy is kept and the rest
are moved to ~/Music-dupes.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from common import BACKUP_ROOT
from tags import norm

DB = Path.home() / ".local/share/musika/library.db"
DUPES_DIR = Path.home() / "Music-dupes"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT t.id, t.path, t.title, t.album_id, t.disc_no, t.track_no, t.bitrate, t.samplerate,
               t.size, al.title AS album, ar.name AS artist
        FROM tracks t
        LEFT JOIN albums al ON al.id = t.album_id
        LEFT JOIN artists ar ON ar.id = t.artist_id
        """
    ).fetchall()
    conn.close()

    groups: dict[tuple, list[sqlite3.Row]] = defaultdict(list)
    for row in rows:
        groups[(row["album_id"], norm(row["title"] or ""), row["disc_no"] or 0,
                row["track_no"] or 0)].append(row)

    plan = []
    for key, items in groups.items():
        if len(items) < 2:
            continue
        items.sort(key=lambda r: ((r["bitrate"] or 0) * (r["samplerate"] or 0), r["size"] or 0), reverse=True)
        plan.append({
            "album": items[0]["album"],
            "artist": items[0]["artist"],
            "title": items[0]["title"],
            "keep": items[0]["path"],
            "keep_quality": f"{items[0]['bitrate']} bps",
            "drop": [i["path"] for i in items[1:]],
        })

    redundant = sum(len(p["drop"]) for p in plan)
    summary = {
        "duplicate_groups": len(plan),
        "redundant_files": redundant,
        "applied": False,
        "sample": plan[:10],
    }

    if args.apply and plan:
        stamp = date.today().isoformat()
        manifest = BACKUP_ROOT / f"dedupe-by-title-{stamp}.jsonl"
        moved = 0
        errors = []
        for entry in plan:
            for path in entry["drop"]:
                source = Path(path)
                try:
                    relative = source.relative_to(Path("/home/rob/Documents/Music"))
                except ValueError:
                    relative = Path(source.name)
                target = DUPES_DIR / relative
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists():
                        target = target.with_name(f"{target.stem} (2){target.suffix}")
                    shutil.move(str(source), str(target))
                    with manifest.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps({
                            "kept": entry["keep"], "moved": path, "to": str(target),
                            "album": entry["album"], "title": entry["title"],
                        }) + "\n")
                    moved += 1
                except OSError as exc:
                    errors.append({"path": path, "error": str(exc)})
        summary.update(applied=True, moved=moved, errors=errors[:20], manifest=str(manifest))

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
