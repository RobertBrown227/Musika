#!/usr/bin/env python3
"""Collapse duplicate album folders (two rips of the same release).

    python3 tools/library/merge_duplicate_albums.py            # report
    python3 tools/library/merge_duplicate_albums.py --apply

Albums whose folder names differ only by case, punctuation or year end up as
two folders and, in the database, one album with every track twice. When the
track lists overlap by at least 80%, the more complete / higher-bitrate copy is
kept and the other folder is moved to ~/Music-dupes.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from mutagen import File

from common import BACKUP_ROOT, MUSIC_ROOT, is_audio
from tags import norm

YEAR = re.compile(r"^\s*(?:19|20)\d{2}\s*[-–]\s*")


def album_dirs() -> dict[tuple[str, str], list[Path]]:
    groups: dict[tuple[str, str], list[Path]] = defaultdict(list)
    for path in MUSIC_ROOT.iterdir():
        if not path.is_dir() or path.name.lower() == "compilations":
            continue
        for album in path.iterdir():
            if not album.is_dir():
                continue
            if any(is_audio(p) for p in album.iterdir() if p.is_file()):
                title = YEAR.sub("", album.name)
                groups[(norm(path.name), norm(title))].append(album)
    for album in (MUSIC_ROOT / "Compilations").glob("*") if (MUSIC_ROOT / "Compilations").exists() else []:
        if album.is_dir() and any(is_audio(p) for p in album.iterdir() if p.is_file()):
            title = YEAR.sub("", album.name)
            groups[(norm("compilations"), norm(title))].append(album)
    return groups


def profile(directory: Path) -> dict:
    tracks = [p for p in directory.rglob("*") if p.is_file() and is_audio(p)]
    titles = set()
    albums = set()
    bitrates = []
    for path in tracks:
        try:
            audio = File(path, easy=True)
        except Exception:
            continue
        if not audio:
            continue
        title = (audio.get("title") or [path.stem])[0]
        titles.add(norm(title))
        album_tag = (audio.get("album") or [""])[0]
        if album_tag:
            albums.add(norm(album_tag))
        info = getattr(audio, "info", None)
        bitrate = getattr(info, "bitrate", 0) or 0
        if bitrate:
            bitrates.append(bitrate)
    size = sum(p.stat().st_size for p in tracks)
    return {
        "dir": directory,
        "tracks": len(tracks),
        "titles": titles,
        "albums": albums,
        "size": size,
        "bitrate": sum(bitrates) / len(bitrates) if bitrates else 0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    decisions, skipped = [], []
    for key, dirs in album_dirs().items():
        if len(dirs) < 2:
            continue
        profiles = sorted(
            (profile(d) for d in dirs),
            key=lambda p: (p["tracks"], round(p["bitrate"]), p["size"]),
            reverse=True,
        )
        keep = profiles[0]
        for other in profiles[1:]:
            smaller_titles = other["titles"] if len(other["titles"]) <= len(keep["titles"]) else keep["titles"]
            bigger_titles = keep["titles"] if smaller_titles is other["titles"] else other["titles"]
            smaller = len(smaller_titles) or 1
            hits = 0
            for title in smaller_titles:
                if any(title == big or title.startswith(big) or big.startswith(title)
                       for big in bigger_titles):
                    hits += 1
            overlap = hits / smaller
            if overlap < 0.8:
                # Different halves of one album: merge the missing tracks in.
                if keep["albums"] & other["albums"]:
                    items = []
                    for path in sorted(other["dir"].rglob("*")):
                        if not (path.is_file() and is_audio(path)):
                            continue
                        try:
                            audio = File(path, easy=True)
                        except Exception:
                            continue
                        title = (audio.get("title") or [path.stem])[0]
                        number = (audio.get("tracknumber") or [""])[0].split("/")[0]
                        items.append((path, title, number))
                    decisions.append({
                        "keep": str(keep["dir"].relative_to(MUSIC_ROOT)),
                        "drop": str(other["dir"].relative_to(MUSIC_ROOT)),
                        "action": "merge-missing",
                        "files": len(items),
                    })
                    continue
                skipped.append({
                    "album": key[1], "a": str(keep["dir"]), "b": str(other["dir"]),
                    "overlap": round(overlap, 2),
                })
                continue
            decisions.append({
                "keep": str(keep["dir"].relative_to(MUSIC_ROOT)),
                "keep_tracks": keep["tracks"],
                "keep_bitrate": round(keep["bitrate"]),
                "drop": str(other["dir"].relative_to(MUSIC_ROOT)),
                "drop_tracks": other["tracks"],
                "drop_bitrate": round(other["bitrate"]),
                "overlap": round(overlap, 2),
            })

    summary = {"duplicate_albums": len(decisions), "skipped": skipped,
               "applied": False, "decisions": decisions}

    if args.apply and decisions:
        stamp = date.today().isoformat()
        manifest = BACKUP_ROOT / f"merge-albums-{stamp}.jsonl"
        dupes = Path.home() / "Music-dupes"
        moved = 0
        for decision in decisions:
            source = MUSIC_ROOT / decision["drop"]
            if decision.get("action") == "merge-missing":
                keep_dir = MUSIC_ROOT / decision["keep"]
                moved_in = 0
                for path in sorted(source.rglob("*")):
                    if not (path.is_file() and is_audio(path)):
                        continue
                    try:
                        audio = File(path, easy=True)
                    except Exception:
                        continue
                    title = (audio.get("title") or [path.stem])[0]
                    number = (audio.get("tracknumber") or [""])[0].split("/")[0]
                    prefix = f"{int(number):02d}" if number.isdigit() else ""
                    name = (f"{prefix} - {title}" if prefix else title).replace("/", "-")
                    goal = keep_dir / (name + path.suffix.lower())
                    if goal.exists():
                        goal = keep_dir / f"{name} (2){path.suffix.lower()}"
                    shutil.move(str(path), str(goal))
                    moved_in += 1
                decision["moved_in"] = moved_in
                try:
                    source.rmdir()
                except OSError:
                    pass
                continue
            target = dupes / decision["drop"]
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists():
                    target = target.with_name(target.name + " (2)")
                shutil.move(str(source), str(target))
                with manifest.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({
                        "kept": str(MUSIC_ROOT / decision["keep"]),
                        "moved": str(source), "to": str(target),
                    }) + "\n")
                moved += 1
            except OSError as exc:
                summary.setdefault("errors", []).append({"dir": str(source), "error": str(exc)})
        summary.update(applied=True, moved=moved, manifest=str(manifest))

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
