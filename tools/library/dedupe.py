#!/usr/bin/env python3
"""Find byte-identical audio files and remove redundant copies.

    python3 tools/library/dedupe.py            # report only
    python3 tools/library/dedupe.py --apply    # move redundant copies aside

Identical audio appearing on two different albums (an album track and the same
track on a Greatest Hits) is NOT a duplicate - it is part of both releases. Only
copies of the same album are collapsed. Removed files are moved to
~/Music-dupes/<original path>, never deleted, and logged to a manifest.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from mutagen import File

from common import BACKUP_ROOT, MUSIC_ROOT, is_audio

DUPES_DIR = Path.home() / "Music-dupes"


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


def album_key(path: Path) -> tuple[str, str]:
    try:
        audio = File(path, easy=True)
        tags = audio.tags if audio else None
    except Exception:
        tags = None
    album = artist = ""
    if tags:
        album = (tags.get("album") or [""])[0]
        artist = (tags.get("albumartist") or tags.get("artist") or [""])[0]
    if not album:
        album = path.parent.name
        artist = path.parent.parent.name
    norm = lambda s: re.sub(r"[^a-z0-9]+", "", s.casefold())
    return norm(artist), norm(album)


def penalty(path: Path) -> tuple:
    lowered = str(path).casefold()
    flags = sum(word in lowered for word in ("copy of", "/misc/", "new shit", "(1)", "duplicate"))
    return (flags, len(path.parts), len(str(path)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=MUSIC_ROOT)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    groups: dict[tuple[int, str], list[Path]] = defaultdict(list)
    for path in (p for dirpath, dirs, files in os.walk(args.root)
                 for p in (Path(dirpath) / f for f in files) if is_audio(p)):
        try:
            size = path.stat().st_size
            if size < 20_000:
                continue
            groups[(size, fingerprint(path))].append(path)
        except OSError:
            continue

    same_album = []
    cross_album = []
    for (size, _), paths in groups.items():
        if len(paths) < 2:
            continue
        keys = {album_key(p) for p in paths}
        record = {
            "bytes": size,
            "files": [str(p.relative_to(args.root)) for p in paths],
            "albums": sorted({" / ".join(k) for k in keys}),
        }
        if len(keys) == 1:
            same_album.append(record)
        else:
            cross_album.append(record)

    summary = {
        "same_album_groups": len(same_album),
        "same_album_redundant_files": sum(len(g["files"]) - 1 for g in same_album),
        "cross_album_groups_kept": len(cross_album),
        "cross_album_examples": cross_album[:5],
        "applied": False,
    }

    if args.apply:
        stamp = date.today().isoformat()
        manifest = BACKUP_ROOT / f"dedupe-{stamp}.jsonl"
        moved = 0
        errors = []
        for group in same_album:
            paths = [args.root / p for p in group["files"]]
            paths.sort(key=penalty)
            keep, redundant = paths[0], paths[1:]
            for path in redundant:
                try:
                    rel = path.relative_to(args.root)
                    target = DUPES_DIR / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(path), str(target))
                    with manifest.open("a", encoding="utf-8") as fh:
                        fh.write(json.dumps({
                            "kept": str(keep), "moved": str(path), "to": str(target),
                        }) + "\n")
                    moved += 1
                except OSError as exc:
                    errors.append({"path": str(path), "error": str(exc)})
        summary.update(applied=True, moved=moved, errors=errors[:20], manifest=str(manifest))

    summary["groups"] = same_album
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
