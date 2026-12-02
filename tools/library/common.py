#!/usr/bin/env python3
"""Library maintenance tools for Musika.

Shared helpers: file discovery, tag reading/writing, JSON reporting.
Every destructive operation supports --dry-run and writes a manifest.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

AUDIO_EXTENSIONS = {
    ".mp3", ".m4a", ".m4b", ".mp4", ".flac", ".ogg", ".oga", ".opus",
    ".wav", ".wma", ".aac", ".aiff", ".aif", ".ape", ".wv",
}

JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini", "._.DS_Store"}
JUNK_EXTENSIONS = {
    ".part", ".sfv", ".m3u", ".m3u8", ".pls", ".url", ".db", ".ini",
    ".log", ".torrent", ".dmg", ".exe", ".plc", ".dat",
}
DOC_EXTENSIONS = {".pdf", ".nfo", ".cue", ".doc", ".rtf", ".txt"}

MUSIC_ROOT = Path(os.environ.get("MUSIC_ROOT", "/home/rob/Documents/Music"))
BACKUP_ROOT = Path(os.environ.get("MUSIC_BACKUP", str(Path.home() / "Music-backup")))


def is_apple_double(name: str) -> bool:
    """macOS resource fork copy: '._foo.mp3', also '._' with no extension."""
    return name.startswith("._") or name.startswith("._.")


def is_audio(path: Path) -> bool:
    name = path.name
    if is_apple_double(name) or name.startswith("."):
        return False
    return path.suffix.lower() in AUDIO_EXTENSIONS


def walk_audio(root: Path = MUSIC_ROOT):
    """Yield real audio files, skipping dotfiles, AppleDouble and junk dirs."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if is_audio(path):
                yield path


def manifest_path(tool: str) -> Path:
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    return BACKUP_ROOT / f"{tool}-{__import__('datetime').date.today().isoformat()}.jsonl"


def append_manifest(tool: str, record: dict) -> None:
    with manifest_path(tool).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")


def emit(payload) -> None:
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
