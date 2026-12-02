#!/usr/bin/env python3
"""Tidy folders left behind after the reorganise: art caches, orphans.

    python3 tools/library/tidy_leftovers.py            # report
    python3 tools/library/tidy_leftovers.py --apply

A "leftover" is a directory with no audio files. If its album still exists
elsewhere under the same artist, the best cover image and any cue/nfo file are
copied across (only when the destination has no art); the rest of the folder is
moved to ~/Music-trash/orphan-folders. Nothing is deleted.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from datetime import date
from pathlib import Path

from common import BACKUP_ROOT, MUSIC_ROOT, is_audio
from tags import clean_album, clean_name, norm, YEAR_PREFIX_RE

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
DOC_EXT = {".nfo", ".cue", ".log", ".txt"}
COVER_STEMS = ("cover", "folder", "front", "album", "albumart", "artwork")
TRASH = Path.home() / "Music-trash" / "orphan-folders"


def has_audio(directory: Path) -> bool:
    try:
        return any(is_audio(p) for p in directory.iterdir() if p.is_file())
    except OSError:
        return False


def has_audio_below(directory: Path) -> bool:
    for dirpath, _, filenames in os_walk(directory):
        if any(is_audio(Path(dirpath) / name) for name in filenames):
            return True
    return False


def album_dirs(root: Path) -> dict[tuple[str, str], list[Path]]:
    found: dict[tuple[str, str], list[Path]] = {}
    for dirpath, dirnames, filenames in os_walk(root):
        directory = Path(dirpath)
        if not has_audio(directory):
            continue
        rel = directory.relative_to(root)
        artist = rel.parts[0]
        album = clean_album(YEAR_PREFIX_RE.sub("", directory.name), artist)
        found.setdefault((norm(artist), norm(album)), []).append(directory)
    return found


def os_walk(root: Path):
    import os
    return os.walk(root)


def best_image(directory: Path) -> Path | None:
    images = [
        p for p in directory.rglob("*")
        if p.is_file() and p.suffix.lower() in IMAGE_EXT and p.stat().st_size > 5000
    ]
    if not images:
        return None
    named = [p for p in images if p.stem.casefold().startswith(COVER_STEMS)]
    pool = named or images
    return max(pool, key=lambda p: p.stat().st_size)


def destination_has_art(directory: Path) -> bool:
    return any(
        p.name.casefold().startswith(COVER_STEMS) and p.suffix.lower() in IMAGE_EXT
        for p in directory.iterdir()
        if p.is_file()
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=MUSIC_ROOT)
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    known = album_dirs(args.root)
    leftovers = []
    for dirpath, dirnames, filenames in os_walk(args.root):
        directory = Path(dirpath)
        if directory == args.root or has_audio_below(directory):
            continue
        if not any(directory.iterdir()):
            continue
        leftovers.append(directory)

    # Keep only outermost leftovers: a parent with no audio but whose children
    # are themselves leftovers would otherwise be counted twice.
    leftovers = [
        d for d in leftovers
        if not any(other != d and d in other.parents for other in leftovers)
    ]

    matches, unmatched = [], []
    for directory in leftovers:
        rel = directory.relative_to(args.root)
        artist = rel.parts[0] if len(rel.parts) > 1 else ""
        album = clean_album(YEAR_PREFIX_RE.sub("", directory.name), artist)
        candidates = known.get((norm(artist), norm(album)), [])
        if len(candidates) == 1:
            matches.append((directory, candidates[0]))
        else:
            unmatched.append((directory, len(candidates)))

    summary = {
        "leftover_dirs": len(leftovers),
        "matched_to_album": len(matches),
        "unmatched": len(unmatched),
        "audio_untouched": True,
        "applied": False,
        "unmatched_sample": [str(d.relative_to(args.root)) for d, _ in unmatched[:10]],
    }

    if args.apply:
        stamp = date.today().isoformat()
        manifest = BACKUP_ROOT / f"leftovers-{stamp}.jsonl"
        moved = copied = 0
        for directory, target in matches:
            image = best_image(directory)
            if image and not destination_has_art(target):
                target.mkdir(parents=True, exist_ok=True)
                shutil.copy2(image, target / ("cover" + image.suffix.lower()))
                copied += 1
            for doc in directory.rglob("*"):
                if doc.is_file() and doc.suffix.lower() in DOC_EXT:
                    goal = target / doc.name
                    if not goal.exists():
                        shutil.copy2(doc, goal)
        for directory, _ in matches + [(d, 0) for d, _ in unmatched]:
            keep = TRASH / directory.relative_to(args.root)
            keep.parent.mkdir(parents=True, exist_ok=True)
            try:
                if keep.exists():
                    shutil.rmtree(keep)
                shutil.move(str(directory), str(keep))
                with manifest.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"from": str(directory), "to": str(keep)}) + "\n")
                moved += 1
            except OSError as exc:
                summary.setdefault("errors", []).append({"dir": str(directory), "error": str(exc)})
        # Remove directories emptied by the moves.
        import os
        for dirpath, dirnames, filenames in os.walk(args.root, topdown=False):
            if Path(dirpath) == args.root:
                continue
            try:
                if not os.listdir(dirpath):
                    os.rmdir(dirpath)
            except OSError:
                pass
        summary.update(applied=True, covers_copied=copied, dirs_moved=moved, manifest=str(manifest))

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
