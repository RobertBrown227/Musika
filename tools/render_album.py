"""Show the album page on the current display for screenshotting.

    Xvfb :99 -screen 0 1400x900x24 &
    DISPLAY=:99 python3 tools/render_album.py 1091 dark &
    DISPLAY=:99 import -window root /tmp/album.png

Not part of the app; a development aid for checking layout without opening a
window on the real desktop.
"""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, GObject

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from musika.config import Config  # noqa: E402
from musika.library import Library  # noqa: E402
from musika.views.albums import AlbumPage  # noqa: E402


class StubPlayer(GObject.Object):
    current = None

    __gsignals__ = {
        "track-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "playing-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "queue-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
    }


class StubWindow(GObject.Object):
    def play_tracks(self, *_args):
        pass

    def open_album(self, album_id):
        print(f"ACTION open_album {album_id}", flush=True)

    def play_shuffled(self, *_args):
        pass


def load_css() -> None:
    css = Path(__file__).resolve().parents[1] / "data" / "style.css"
    if not css.is_file():
        return
    provider = Gtk.CssProvider()
    provider.load_from_path(str(css))
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )


def main() -> int:
    album_id = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    scheme = sys.argv[2] if len(sys.argv) > 2 else "dark"

    Adw.init()
    Gtk.init()
    Adw.StyleManager.get_default().set_color_scheme(
        Adw.ColorScheme.FORCE_DARK if scheme == "dark" else Adw.ColorScheme.FORCE_LIGHT
    )
    load_css()

    library = Library(Config())
    if not album_id:
        row = library.db._conn.execute(
            "SELECT album_id FROM tracks WHERE album_id IS NOT NULL"
            " GROUP BY album_id ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()
        album_id = int(row["album_id"])

    window = Gtk.Window()
    window.set_default_size(1180, 800)
    page = AlbumPage(StubWindow(), library, StubPlayer(), album_id)
    window.set_child(page)
    window.present()
    query = sys.argv[3] if len(sys.argv) > 3 else ""
    if query:
        def type_query():
            page.search_widget.set_text(query)
            return False
        GLib.timeout_add(900, type_query)
        print(f"rendering album {album_id} ({scheme}) query={query!r}", flush=True)
    else:
        print(f"rendering album {album_id} ({scheme})", flush=True)
    GLib.MainLoop().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
