#!/usr/bin/env python3
"""Repair two tag defects that the general tagger cannot detect.

    python3 tools/library/repair_tags.py            # report
    python3 tools/library/repair_tags.py --apply

1. Shifted tags: some rips put the album name in TITLE and the track title in
   ARTIST on every file (all four Method Man albums). Detected when every track
   in a folder shares one title while the artists all differ; the fields are
   swapped.
2. Album artist drift: an album whose tracks are filed under several album
   artists. Fixed when one artist owns at least two thirds of the album and the
   stragglers' names are actually track titles from that album (Roll Deep), or
   when the album is spread over eight or more one-track "artists" (UKF).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from mutagen import File

from common import BACKUP_ROOT, MUSIC_ROOT
from tags import build_plan, load_maps, norm, walk_album_folders


def write_tags(path: Path, values: dict[str, str]) -> None:
    audio = File(path, easy=True)
    if audio is None:
        return
    for key, value in values.items():
        if value:
            audio[key] = [value]
    audio.save()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    aliases, genres, album_genres = load_maps()
    plans = [build_plan(d, f, aliases, genres, album_genres)
             for d, f in walk_album_folders(MUSIC_ROOT)]

    fixes: list[dict] = []
    shifted_albums = []

    # ---- rule 1: shifted title/artist -------------------------------------
    for plan in plans:
        titles = {norm(t.title) for t in plan.tracks if t.title}
        artists = {norm(t.artist) for t in plan.tracks if t.artist}
        if len(plan.tracks) >= 4 and len(titles) == 1 and len(artists) >= 3:
            album_artist = plan.albumartist
            if not album_artist or album_artist == "Unknown Artist":
                continue
            shifted_albums.append(str(plan.root.relative_to(MUSIC_ROOT)))
            for info in plan.tracks:
                fixes.append({
                    "path": info.path,
                    "reason": "shifted tags (title/artist swapped)",
                    "changes": {"title": info.artist, "artist": album_artist},
                })

    # ---- rule 2: album artist drift ---------------------------------------
    groups: dict[str, list] = defaultdict(list)
    for plan in plans:
        if norm(str(plan.root.relative_to(MUSIC_ROOT))).startswith("compilations"):
            continue
        groups[norm(plan.album)].append(plan)

    merged_albums = []
    for key, group in groups.items():
        if len(group) < 2:
            continue
        counts = Counter()
        for plan in group:
            counts[plan.albumartist] += len(plan.tracks)
        total = sum(counts.values())
        if total < 4:
            continue
        dominant, dominant_count = counts.most_common(1)[0]
        stragglers = [(a, n) for a, n in counts.items() if a != dominant]

        target = None
        if len(counts) >= 8 and total >= 8:
            median = sorted(len(p.tracks) for p in group)[len(group) // 2]
            if median <= 2:
                target = "Various Artists"
        if target is None and dominant != "Various Artists" and dominant_count >= total * 2 / 3:
            # A straggler folder named after one of its own track titles is the
            # classic "album artist = current track" rip bug (Roll Deep).
            stray_ok = True
            for plan in group:
                if plan.albumartist == dominant:
                    continue
                own_titles = {norm(t.title) for t in plan.tracks}
                key = norm(plan.albumartist)
                if not own_titles or not any(t.startswith(key) for t in own_titles):
                    stray_ok = False
                    break
            if stray_ok:
                target = dominant
        if target is None:
            continue

        merged_albums.append(f"{group[0].album}: {dominant} -> {target}")
        for plan in group:
            if plan.albumartist == target:
                continue
            for info in plan.tracks:
                fixes.append({
                    "path": info.path,
                    "reason": f"album artist drift -> {target}",
                    "changes": {"albumartist": target},
                })

    summary = {
        "shifted_albums": shifted_albums,
        "merged_albums": merged_albums,
        "files_to_fix": len(fixes),
        "applied": False,
    }

    if args.apply and fixes:
        stamp = date.today().isoformat()
        manifest = BACKUP_ROOT / f"repair-{stamp}.jsonl"
        written = 0
        errors = []
        for fix in fixes:
            try:
                write_tags(fix["path"], fix["changes"])
                with manifest.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({
                        "path": str(fix["path"]), "reason": fix["reason"],
                        "new": fix["changes"],
                    }, ensure_ascii=False) + "\n")
                written += 1
            except Exception as exc:
                errors.append(f"{fix['path']}: {exc}")
        summary.update(applied=True, written=written, errors=errors[:20], manifest=str(manifest))

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
