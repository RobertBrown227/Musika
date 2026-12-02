#!/usr/bin/env python3
"""Run a full library scan without the CLI's 5 minute cap.

    python3 tools/library/rescan.py [--force]
"""

from __future__ import annotations

import argparse
import json
import sys

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib

sys.path.insert(0, "src")

from musika.config import Config  # noqa: E402
from musika.library import Library  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="re-read tags for every file")
    args = ap.parse_args()

    library = Library(Config())
    loop = GLib.MainLoop()
    result: dict[str, object] = {}
    last = {"done": -1}

    def progress(_lib, done: int, total: int, name: str) -> None:
        if done != last["done"] and (done % 250 == 0 or done == total):
            last["done"] = done
            print(f"{done}/{total} {name}", flush=True)

    def finished(_lib, updated: int, added: int, removed: int) -> None:
        result.update(updated=updated, added=added, removed=removed)
        loop.quit()

    def failed(_lib, message: str) -> None:
        result["error"] = message
        loop.quit()

    library.connect("scan-progress", progress)
    library.connect("scan-finished", finished)
    library.connect("error", failed)
    if not library.start_scan(force=args.force):
        print(json.dumps({"ok": False, "error": "a scan is already running"}))
        return 1
    loop.run()
    print(json.dumps({"ok": "error" not in result, **result}))
    return 0 if "error" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
