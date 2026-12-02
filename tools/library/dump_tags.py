#!/usr/bin/env python3
"""Dump every tag of every audio file to JSONL so bulk edits are reversible.

    python3 tools/library/dump_tags.py [--root DIR] [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from common import BACKUP_ROOT, MUSIC_ROOT, walk_audio

from mutagen import File


def raw_tags(path: Path) -> dict:
    audio = File(path)
    if audio is None:
        return {}
    if getattr(audio, "tags", None) is None:
        return {}
    out: dict[str, object] = {}
    for key, value in audio.tags.items():
        try:
            out[str(key)] = [str(v) for v in value] if isinstance(value, list) else str(value)
        except Exception:
            out[str(key)] = str(value)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=MUSIC_ROOT)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    out = args.out or (BACKUP_ROOT / f"tags-{__import__('datetime').date.today().isoformat()}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)

    count = 0
    with out.open("w", encoding="utf-8") as fh:
        for path in walk_audio(args.root):
            try:
                tags = raw_tags(path)
            except Exception as exc:  # unreadable file: record it, don't stop
                tags = {"_error": str(exc)}
            fh.write(json.dumps({"path": str(path), "tags": tags}, ensure_ascii=False) + "\n")
            count += 1
    print(json.dumps({"ok": True, "files": count, "out": str(out)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
