"""Render the assistant cards to a PNG without opening the app.

Usage: PYTHONPATH=src python3 tools/render_cards.py /tmp/cards.png
"""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
from gi.repository import Adw, Gdk, Gsk, Gtk

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from musika.config import Config  # noqa: E402
from musika.db import Database  # noqa: E402
from musika.suggest import links_card, playlist_card, tracks_card  # noqa: E402
from musika.widgets.assistant_cards import build_card  # noqa: E402


class StubWindow:
    def __init__(self) -> None:
        self.player = type("P", (), {"enqueue": lambda *a, **k: None})()
        self.opened: list[str] = []

    def play_tracks(self, tracks, index=0):
        self.opened.append(f"play {len(tracks)} @ {index}")

    def play_online(self, url):
        self.opened.append(url)

    def toast(self, message):
        self.opened.append(f"toast {message}")

    def open_playlist(self, playlist_id):
        self.opened.append(f"playlist {playlist_id}")


class StubLibrary:
    def __init__(self, db) -> None:
        self.db = db
        self.config = Config()

    def emit(self, *_args):
        pass


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/cards.png")
    Gtk.init()
    Adw.init()

    provider = Gtk.CssProvider()
    provider.load_from_path(str(ROOT / "data" / "style.css"))
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )

    db = Database()
    library = StubLibrary(db)
    window = StubWindow()

    tracks = db.tracks("title")[:5]
    if not tracks:
        print("No tracks in the library", file=sys.stderr)
        return 1

    column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
    column.set_margin_top(18)
    column.set_margin_bottom(18)
    column.set_margin_start(18)
    column.set_margin_end(18)
    column.add_css_class("assistant-bot")

    for payload in (
        tracks_card(tracks[:5], title="Something folky"),
        playlist_card(
            "Late Night Grime",
            tracks[2:5],
            description="Five tracks that pick up where the last one left off.",
        ),
        links_card(
            "Lil Wayne Tha Carter 3",
            [
                {
                    "kind": "video",
                    "title": "Lil Wayne - Mr. Carter (Visualizer) ft. Jay-Z",
                    "channel": "Lil Wayne",
                    "duration_text": "5:17",
                    "views_text": "24M views",
                    "url": "https://www.youtube.com/watch?v=MZwRhVvz768",
                    "thumbnail": "https://i.ytimg.com/vi/MZwRhVvz768/hqdefault.jpg",
                },
                {
                    "kind": "playlist",
                    "title": "Lil Wayne - Tha Carter III (Full Album)",
                    "channel": "Stann Smith",
                    "duration_text": "",
                    "views_text": "1.2M views",
                    "url": "https://www.youtube.com/playlist?list=PLie6h_EnXseHnR3",
                    "thumbnail": "https://i.ytimg.com/vi/G_x8VThWEVM/hqdefault.jpg",
                },
            ],
        ),
    ):
        widget = build_card(window, library, payload)
        if widget is not None:
            column.append(widget)

    label = Gtk.Label(
        label="Here's a playlist idea and the YouTube results you asked for.",
        xalign=0.0,
        wrap=True,
    )
    label.set_margin_start(6)
    column.prepend(label)

    width, height = 720, 900
    column.set_size_request(width, -1)
    window_ = Gtk.Window(title="Musika card preview")
    window_.set_child(column)
    window_.set_default_size(width + 40, height)
    window_.present()

    # Give the window a moment to realise and the thumbnails to download.
    loop = __import__("gi").repository.GLib.MainLoop()
    deadline = [0]

    def tick() -> bool:
        deadline[0] += 1
        if deadline[0] > 30:
            loop.quit()
        return True

    __import__("gi").repository.GLib.timeout_add(100, tick)
    loop.run()

    snap_width = column.get_width() or width
    snap_height = column.get_height() or height
    paintable = Gtk.WidgetPaintable.new(column)
    snapshot = Gtk.Snapshot()
    paintable.snapshot(snapshot, snap_width, snap_height)
    node = snapshot.to_node()
    window_.set_child(None)
    window_.close()
    if node is None:
        print("Snapshot produced no node", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    import cairo

    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, int(snap_width), int(snap_height))
    context = cairo.Context(surface)
    node.draw(context)
    surface.write_to_png(str(out))
    print(f"wrote {out} ({snap_width}x{snap_height})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
