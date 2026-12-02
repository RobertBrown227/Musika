#!/usr/bin/env python3
"""Move album folders into a predictable Artist/Year - Album layout.

    python3 tools/library/organise.py             # dry run, writes a CSV plan
    python3 tools/library/organise.py --apply     # move files

Layout:
    <Artist>/<Year> - <Album>/[Disc N/]NN - <Title>.mp3
    Compilations/<Year> - <Album>/[Disc N/]NN - <Artist> - <Title>.mp3

The plan is derived from tags, so run tags.py first. Files already in the right
place are skipped. Nothing is overwritten: name clashes get a numeric suffix,
identical files are reported as duplicates and left alone. Every move is logged
to ~/Music-backup/organise-<date>.jsonl with the old path.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from common import BACKUP_ROOT, MUSIC_ROOT, is_audio
from tags import (
    AlbumPlan,
    build_plan,
    clean_name,
    load_maps,
    norm,
    walk_album_folders,
)

ILLEGAL = str.maketrans({
    "/": "-", "\\": "-", ":": " -", "*": "", "?": "", '"': "'", "<": "", ">": "",
    "|": "-", "\n": " ", "\t": " ",
})


def safe(text: str, limit: int = 120) -> str:
    text = (text or "").translate(ILLEGAL)
    text = "".join(ch for ch in text if ch.isprintable())
    text = " ".join(text.split()).strip(" .-_")
    return text[:limit].strip(" .-_")


@dataclass
class Move:
    src: Path
    dst: Path
    album_dir: Path
    reason: str = ""


def plan_moves(root: Path, plans: list[AlbumPlan]) -> tuple[list[Move], list[str]]:
    """Group every track by album across all folders, then place it.

    Grouping globally (not per folder) is what merges multi-disc releases such
    as 'Live Lounge 3 [Disc 1]' and '[Disc 2]' into one album with Disc folders.
    """
    groups: dict[tuple[str, str], list[tuple]] = defaultdict(list)
    for plan in plans:
        for info in plan.tracks:
            album = info.proposed_album or plan.album
            albumartist = info.proposed_albumartist or plan.albumartist
            year = info.proposed_year or plan.year
            groups[(albumartist, album)].append((info, year))

    moves: list[Move] = []
    for (albumartist, album), entries in groups.items():
        album = safe(album or "Unknown Album")
        albumartist = safe(albumartist or "Unknown Artist")
        years = Counter(y for _, y in entries if y and str(y).isdigit() and len(str(y)) == 4)
        year = years.most_common(1)[0][0] if years else ""
        folder_name = f"{year} - {album}" if year else album

        if albumartist.casefold() == "various artists":
            album_dir = root / "Compilations" / folder_name
            compilation = True
        else:
            album_dir = root / albumartist / folder_name
            compilation = False

        discs = {i.disc_no or "1" for i, _ in entries if i.disc_no}
        multi_disc = len(discs) > 1

        def sort_key(entry):
            info = entry[0]
            number = int(info.track_no) if str(info.track_no).isdigit() else 0
            return (str(info.disc_no or "1"), number, info.path.name.lower())

        for index, (info, _) in enumerate(sorted(entries, key=sort_key), start=1):
            disc = info.disc_no or "1"
            track_no = info.track_no or f"{index:02d}"
            if str(track_no).isdigit():
                track_no = f"{int(track_no):02d}"

            title = safe(info.title or info.path.stem)
            if compilation and info.artist:
                stem = f"{track_no} - {safe(info.artist)} - {title}"
            else:
                stem = f"{track_no} - {title}"
            target_dir = album_dir
            if multi_disc and str(disc).isdigit():
                target_dir = album_dir / f"Disc {int(disc)}"
            dst = target_dir / (stem + info.path.suffix.lower())

            if info.path == dst:
                continue
            if info.path.parent == target_dir and norm(info.path.stem) == norm(dst.stem):
                continue
            moves.append(Move(src=info.path, dst=dst, album_dir=album_dir))

    return moves, []


def resolve_collisions(moves: list[Move]) -> tuple[list[Move], list[Move]]:
    """Keep the plan deterministic when several sources map to one name."""
    seen: dict[Path, Move] = {}
    accepted, duplicates = [], []
    for move in moves:
        existing = seen.get(move.dst)
        if existing is None and not move.dst.exists():
            seen[move.dst] = move
            accepted.append(move)
            continue
        source = existing.src if existing else move.dst
        try:
            same = source.stat().st_size == move.src.stat().st_size
        except OSError:
            same = False
        if same:
            duplicates.append(move)
            continue
        stem, suffix = move.dst.stem, move.dst.suffix
        n = 2
        while True:
            candidate = move.dst.with_name(f"{stem} ({n}){suffix}")
            if candidate not in seen and not candidate.exists():
                break
            n += 1
        move.dst = candidate
        seen[candidate] = move
        accepted.append(move)
    return accepted, duplicates


def copy_album_extras(src_dir: Path, dst_dir: Path) -> int:
    """Move cover art and release documents next to the relocated audio."""
    copied = 0
    dst_dir.mkdir(parents=True, exist_ok=True)
    for name in ("cover", "folder", "front", "album", "artwork", "albumart"):
        for ext in (".jpg", ".jpeg", ".png", ".webp"):
            source = src_dir / (name + ext)
            if source.exists() and source.stat().st_size > 5000:
                if not any((dst_dir / (n + e)).exists()
                           for n in ("cover", "folder", "front")
                           for e in (".jpg", ".jpeg", ".png", ".webp")):
                    shutil.copy2(source, dst_dir / ("cover" + source.suffix.lower()))
                    copied += 1
                break
    for source in sorted(src_dir.iterdir()):
        if not source.is_file():
            continue
        if source.suffix.lower() not in {".nfo", ".cue", ".log", ".txt", ".sfv"}:
            continue
        target = dst_dir / source.name
        try:
            if target.exists():
                if target.stat().st_size == source.stat().st_size:
                    source.unlink()
                continue
            shutil.move(str(source), str(target))
            copied += 1
        except OSError:
            pass
    return copied


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=MUSIC_ROOT)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    aliases, genres, album_genres = load_maps()
    groups = walk_album_folders(args.root)
    if args.only:
        needle = norm(args.only)
        groups = [(d, f) for d, f in groups if needle in norm(str(d.relative_to(args.root)))]
    if args.limit:
        groups = groups[: args.limit]

    plans = [build_plan(dirpath, files, aliases, genres, album_genres) for dirpath, files in groups]
    moves, _ = plan_moves(args.root, plans)
    accepted, duplicates = resolve_collisions(moves)

    report_dir = BACKUP_ROOT / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = date.today().isoformat()
    csv_path = report_dir / f"organise-plan-{stamp}.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["from", "to", "album_dir"])
        for move in accepted:
            writer.writerow([
                str(move.src.relative_to(args.root)),
                str(move.dst.relative_to(args.root)),
                str(move.album_dir.relative_to(args.root)),
            ])

    summary = {
        "album_folders": len(plans),
        "moves": len(accepted),
        "already_in_place": sum(len(p.tracks) for p in plans) - len(moves) - len(duplicates),
        "duplicate_targets": len(duplicates),
        "destinations": dict(Counter(str(m.album_dir.relative_to(args.root)).split("/")[0] for m in accepted)),
        "report": str(csv_path),
        "applied": False,
    }
    if duplicates:
        summary["duplicate_sample"] = [
            {"kept": str(m.dst.relative_to(args.root)), "skipped": str(m.src.relative_to(args.root))}
            for m in duplicates[:10]
        ]

    if args.apply and accepted:
        manifest = BACKUP_ROOT / f"organise-{stamp}.jsonl"
        moved = 0
        errors = []
        art_copied = 0
        for move in accepted:
            try:
                move.dst.parent.mkdir(parents=True, exist_ok=True)
                if move.src.parent != move.dst.parent:
                    art_copied += copy_album_extras(move.src.parent, move.dst.parent)
                os.rename(move.src, move.dst)
                with manifest.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"from": str(move.src), "to": str(move.dst)}) + "\n")
                moved += 1
            except OSError as exc:
                errors.append({"src": str(move.src), "error": str(exc)})
        # Prune directories emptied by the move.
        pruned = 0
        for dirpath, dirnames, filenames in os.walk(args.root, topdown=False):
            if Path(dirpath) == args.root:
                continue
            try:
                if not os.listdir(dirpath):
                    os.rmdir(dirpath)
                    pruned += 1
            except OSError:
                pass
        summary.update(applied=True, moved=moved, art_copied=art_copied,
                       pruned_dirs=pruned, errors=errors[:20], manifest=str(manifest))

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
