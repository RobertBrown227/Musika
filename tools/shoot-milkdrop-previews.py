#!/usr/bin/env python3
"""Render preview thumbnails for the MilkDrop presets.

Run under a display (or `xvfb-run -a`) from the repo root:
    xvfb-run -a env PYTHONPATH=src python3 tools/shoot-milkdrop-previews.py
    xvfb-run -a env PYTHONPATH=src python3 tools/shoot-milkdrop-previews.py --featured
    xvfb-run -a env PYTHONPATH=src python3 tools/shoot-milkdrop-previews.py --force

The default renders every preset that does not already have a thumbnail. Use
`--force` to re-render existing files, or `--featured` for the curated set only.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
import time
from pathlib import Path

import musika  # noqa: F401  (sets up the user-space WebKit typelibs)
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import GLib, Gtk, WebKit

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "data" / "milkdrop"
OUT = ASSETS / "previews"
WIDTH = 320
HEIGHT = 180
FEATURED_ONLY = "--featured" in sys.argv
FORCE = "--force" in sys.argv


SAMPLE = [0.55, 0.5, 0.45, 0.4, 0.38, 0.35, 0.32, 0.3] + [0.22] * 18 + [0.16] * 22


def main() -> int:
    Gtk.init()
    win = Gtk.Window()
    win.set_default_size(WIDTH, HEIGHT)
    view = WebKit.WebView()
    settings = view.get_settings()
    settings.set_enable_webgl(True)
    manager = view.get_user_content_manager()
    manager.register_script_message_handler("musika", None)
    ready = [False]

    def on_message(_manager, value):
        try:
            payload = json.loads(value.to_json(0))
        except Exception:
            return
        if payload.get("type") == "ready":
            ready[0] = True

    manager.connect("script-message-received::musika", on_message)
    win.set_child(view)
    view.load_uri((ASSETS / "index.html").resolve().as_uri())
    win.present()

    context = GLib.MainContext.default()

    def pump(ms: int) -> None:
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            while context.pending():
                context.iteration(False)
            time.sleep(0.002)

    deadline = time.monotonic() + 8
    while not ready[0] and time.monotonic() < deadline:
        pump(50)
    if not ready[0]:
        print("MilkDrop page did not become ready")
        return 1

    view.evaluate_javascript(
        "window.setSpectrum(" + json.dumps(SAMPLE) + ");"
        "window.setPlaying(true); window.setRunning(true);",
        -1,
        None,
        None,
        None,
        None,
        None,
    )
    pump(300)

    names: list[str] = []

    def got_names(webview, result, _user):
        try:
            names.extend(json.loads(webview.evaluate_javascript_finish(result).to_string()))
        except Exception as exc:
            print("could not read preset names", exc)

    source = "featuredNames" if FEATURED_ONLY else "allPresetNames"
    view.evaluate_javascript(
        f"JSON.stringify(window.{source}())", -1, None, None, None, got_names, None
    )
    deadline = time.monotonic() + 3
    while not names and time.monotonic() < deadline:
        pump(50)
    if not names:
        print("no presets returned by the page")
        return 1

    OUT.mkdir(parents=True, exist_ok=True)
    mapping: dict[str, str] = {}
    total = len(names)
    print(f"rendering {total} previews")
    for index, name in enumerate(names, 1):
        digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:16]
        filename = f"{digest}.jpg"
        path = OUT / filename
        if path.is_file() and not FORCE:
            mapping[name] = f"previews/{filename}"
            continue
        view.evaluate_javascript(
            "window.previewPreset(" + json.dumps(name) + ")", -1, None, None, None, None, None
        )
        pump(1000)
        captured: list[str] = []

        def done(webview, result, _user):
            try:
                captured.append(webview.evaluate_javascript_finish(result).to_string())
            except Exception as exc:
                print("capture failed", name, exc)

        view.evaluate_javascript(
            "window.snapshot()",
            -1,
            None,
            None,
            None,
            done,
            None,
        )
        pump(250)
        if not captured or not captured[0].startswith("data:image/jpeg;base64,"):
            print("skip", name)
            continue
        raw = base64.b64decode(captured[0].split(",", 1)[1])
        path.write_bytes(raw)
        mapping[name] = f"previews/{filename}"
        if index % 10 == 0 or index == total:
            print(f"{index}/{total} {name}")

    previews_js = "window.milkdropPreviews = " + json.dumps(
        mapping, ensure_ascii=False, indent=2
    ) + ";\n"
    (ASSETS / "previews.js").write_text(previews_js, encoding="utf-8")
    print(f"{len(mapping)} previews mapped ({len(mapping)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
