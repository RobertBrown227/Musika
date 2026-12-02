#!/usr/bin/env python3
"""Library health report: the numbers this cleanup is measured against.

    python3 tools/library/audit.py [--deep]

--deep adds the content-fingerprint duplicate scan (reads 512 KB per file).
Writes ~/Music-backup/reports/health-<date>.json and prints a table.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from common import BACKUP_ROOT, MUSIC_ROOT, is_audio

DB = Path.home() / ".local/share/musika/library.db"

TAG_HELP = None


def fingerprint(path: Path) -> str:
    h = hashlib.blake2b(digest_size=16)
    with path.open("rb") as fh:
        h.update(fh.read(512 * 1024))
        try:
            fh.seek(-512 * 1024, 2)
            h.update(fh.read())
        except OSError:
            pass
    return h.hexdigest()


def db_stats(conn: sqlite3.Connection) -> dict:
    q = lambda sql: conn.execute(sql).fetchone()[0]
    return {
        "tracks": q("SELECT COUNT(*) FROM tracks"),
        "albums": q("SELECT COUNT(*) FROM albums"),
        "artists": q("SELECT COUNT(*) FROM artists"),
        "compilations": q("SELECT COUNT(*) FROM albums WHERE is_compilation = 1"),
        "missing": {
            "title": q("SELECT COUNT(*) FROM tracks WHERE title IS NULL OR TRIM(title) = ''"),
            "artist": q("SELECT COUNT(*) FROM tracks WHERE artist_id IS NULL"),
            "album": q("SELECT COUNT(*) FROM tracks WHERE album_id IS NULL"),
            "genre": q("SELECT COUNT(*) FROM tracks WHERE genre IS NULL OR TRIM(genre) = ''"),
            "year": q("SELECT COUNT(*) FROM tracks WHERE year IS NULL"),
        },
        "unknown_artist_albums": q(
            "SELECT COUNT(*) FROM albums al WHERE al.artist_id IS NULL"
            " AND EXISTS (SELECT 1 FROM tracks t WHERE t.album_id = al.id)"
        ),
        "albums_without_year": q(
            "SELECT COUNT(*) FROM albums al WHERE (al.year IS NULL OR al.year = 0)"
            " AND EXISTS (SELECT 1 FROM tracks t WHERE t.album_id = al.id)"
        ),
        "albums_without_art": q(
            "SELECT COUNT(*) FROM albums al WHERE (al.art_path IS NULL OR al.art_path = '')"
            " AND EXISTS (SELECT 1 FROM tracks t WHERE t.album_id = al.id)"
        ),
        "artists_without_image": q(
            "SELECT COUNT(*) FROM artists ar WHERE (ar.image_path IS NULL OR ar.image_path = '')"
            " AND EXISTS (SELECT 1 FROM tracks t WHERE t.artist_id = ar.id)"
        ),
        "split_album_titles": q(
            "SELECT COUNT(*) FROM (SELECT LOWER(title) FROM albums GROUP BY LOWER(title)"
            " HAVING COUNT(*) > 1)"
        ),
        "genres": [dict(zip(("genre", "tracks"), row)) for row in conn.execute(
            "SELECT genre, COUNT(*) FROM tracks WHERE genre IS NOT NULL AND TRIM(genre) <> ''"
            " GROUP BY genre COLLATE NOCASE ORDER BY 2 DESC"
        )],
    }


def file_stats(root: Path, deep: bool) -> dict:
    audio = 0
    junk = Counter()
    sizes: dict[tuple[int, str], list[Path]] = defaultdict(list)
    for dirpath, dirnames, filenames in os.walk(root):
        for name in filenames:
            path = Path(dirpath) / name
            if name.startswith("._") or name in {".DS_Store", "Thumbs.db"}:
                junk["apple/dsstore"] += 1
                continue
            if is_audio(path):
                audio += 1
                if deep:
                    try:
                        sizes[(path.stat().st_size, fingerprint(path))].append(path)
                    except OSError:
                        pass
            elif path.suffix.lower() in {".part", ".sfv", ".m3u", ".pls", ".url", ".db",
                                         ".ini", ".log", ".torrent", ".dmg"}:
                junk[path.suffix.lower()] += 1
    groups = [v for v in sizes.values() if len(v) > 1] if deep else []
    return {
        "audio_files": audio,
        "junk": dict(junk),
        "duplicate_groups": len(groups),
        "redundant_files": sum(len(g) - 1 for g in groups),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=MUSIC_ROOT)
    ap.add_argument("--deep", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    report = {
        "generated": date.today().isoformat(),
        "database": db_stats(conn),
        "files": file_stats(args.root, args.deep),
    }
    conn.close()

    out_dir = BACKUP_ROOT / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"health-{date.today().isoformat()}.json"
    out.write_text(json.dumps(report, indent=2))

    db = report["database"]
    print(f"tracks            {db['tracks']:>8,}")
    print(f"albums            {db['albums']:>8,}   compilations {db['compilations']:,}")
    print(f"artists           {db['artists']:>8,}")
    print(f"missing tags      title {db['missing']['title']:,}  artist {db['missing']['artist']:,}"
          f"  album {db['missing']['album']:,}  genre {db['missing']['genre']:,}"
          f"  year {db['missing']['year']:,}")
    print(f"albums by Unknown Artist  {db['unknown_artist_albums']:,}"
          f"   without year {db['albums_without_year']:,}")
    print(f"albums without art       {db['albums_without_art']:,}")
    print(f"artists without image    {db['artists_without_image']:,}")
    print(f"album titles split by artist  {db['split_album_titles']:,}")
    print(f"genres            {len(db['genres'])} distinct")
    print(f"audio files       {report['files']['audio_files']:,}")
    print(f"junk files        {sum(report['files']['junk'].values()):,}")
    if args.deep:
        print(f"duplicate groups  {report['files']['duplicate_groups']:,}"
              f"  ({report['files']['redundant_files']:,} redundant files)")
    print(f"\nreport: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
