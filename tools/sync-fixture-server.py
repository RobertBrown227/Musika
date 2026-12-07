#!/usr/bin/env python3
"""Temporary Musika sync server for the Android end-to-end test.

Creates a throwaway library with a few tracks, starts the real ``SyncServer``
on a random port and prints the pairing URL and one-time code as JSON:

    {"url": "http://10.0.2.2:PORT", "code": "ABCD-EFGH", "port": 41234}

``10.0.2.2`` is how the Android emulator reaches the host. While it runs it
rewrites a status file with what the desktop has received (paired devices,
reports, track ratings, installed hashes) so the test run can be asserted from
the outside.

Run it from the repo root:

    python3 tools/sync-fixture-server.py --status-file /tmp/opencode/sync-status.json
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from musika.config import Config  # noqa: E402
from musika.db import Database  # noqa: E402
from musika.sync import pairing  # noqa: E402
from musika.sync.server import SyncServer  # noqa: E402

FIXTURES = (
    ("Aurora Fields", "Low Tide", "Harbour Lights", 1, 2020, "Indie Rock"),
    ("Aurora Fields", "Low Tide", "Salt", 2, 2020, "Indie Rock"),
    ("Nadia Okonkwo", "Singles", "Paper Boats", 1, 2022, "Soul"),
)


def add_track(db: Database, root: Path, artist, album, title, number, year, genre, seed):
    path = root / artist / album / f"{number:02d} - {title}.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((f"ID3-fixture-{seed}-".encode() * 400))
    stat = path.stat()
    db.upsert_track(
        {
            "path": str(path),
            "title": title,
            "artist": artist,
            "albumartist": artist,
            "album": album,
            "track_no": number,
            "disc_no": 1,
            "genre": genre,
            "year": year,
            "duration": 180.0 + seed,
            "bitrate": 320000,
            "samplerate": 44100,
            "channels": 2,
            "size": stat.st_size,
            "mtime": stat.st_mtime,
            "art_path": None,
        }
    )
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status-file", required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--keep", action="store_true", help="keep the temp library")
    args = parser.parse_args()

    work = Path(tempfile.mkdtemp(prefix="musika-sync-e2e-"))
    music = work / "music"
    music.mkdir()
    db = Database(work / "library.db")
    config = Config(work / "config.json")

    for seed, (artist, album, title, number, year, genre) in enumerate(FIXTURES):
        add_track(db, music, artist, album, title, number, year, genre, seed)
    rated = db.tracks()[0]
    db.set_track_rating(rated.id, 4)

    server = SyncServer(db, config)
    _host, port = server.start(host="0.0.0.0", port=args.port)
    code = pairing.new_pair_code("10.0.2.2", port, name="Emulator desktop")
    print(
        json.dumps({"url": f"http://10.0.2.2:{port}", "code": code.code, "port": port}),
        flush=True,
    )

    status_path = Path(args.status_file)
    try:
        while True:
            devices = db.sync_devices()
            device = devices[0] if devices else {}
            settings = device.get("settings") or {}
            live = pairing.current_pair_code()
            if live is None:
                live = pairing.new_pair_code("10.0.2.2", port, name="Emulator desktop")
            status = {
                "url": f"http://10.0.2.2:{port}",
                "code": live.code,
                "library": str(work),
                "devices": [{"id": d["id"], "name": d["name"]} for d in devices],
                "reports": db.sync_report(device["id"]) if device else [],
                "track_ratings": [[t.title, t.rating] for t in db.tracks()],
                "track_favorites": [[t.title, bool(t.favorite)] for t in db.tracks()],
                "installed": len(settings.get("installed") or []),
                "storage": settings.get("storage") or {},
                "updated_at": time.time(),
            }
            status_path.write_text(json.dumps(status, indent=2))
            time.sleep(1.0)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        db.close()
        if not args.keep:
            import shutil

            shutil.rmtree(work, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
