"""Typing test for the global search on an off-screen display.

    DISPLAY=:99 python3 tools/search_typing_check.py

Builds the album page, then waits for keyboard input. Any attempt to play or
navigate is printed so a screenshot tool / xdotool run can verify that typing
spaces never triggers a suggestion.
"""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, GObject

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from render_album import StubPlayer, load_css  # noqa: E402

from musika.config import Config  # noqa: E402
from musika.library import Library  # noqa: E402
from musika.views.albums import AlbumPage  # noqa: E402


class LoggingWindow(GObject.Object):
    def play_tracks(self, tracks, index=0):
        print(f"ACTION play {tracks[index].title!r}", flush=True)

    def play_shuffled(self, tracks):
        print("ACTION shuffle", flush=True)

    def open_album(self, album_id):
        print(f"ACTION open_album {album_id}", flush=True)

    def open_artist(self, artist_id):
        print(f"ACTION open_artist {artist_id}", flush=True)

    def open_genre(self, genre):
        print(f"ACTION open_genre {genre!r}", flush=True)

    def open_playlist(self, playlist_id):
        print(f"ACTION open_playlist {playlist_id}", flush=True)

    def show_search(self, query):
        print(f"ACTION show_search {query!r}", flush=True)


def main() -> int:
    Adw.init()
    Gtk.init()
    Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)
    load_css()

    library = Library(Config())
    if "--scan" in sys.argv:
        library.start_scan(force=True)
        print("SCAN started", flush=True)
    window = Gtk.Window()
    window.set_default_size(1180, 800)
    page = AlbumPage(LoggingWindow(), library, StubPlayer(), 404)
    window.set_child(page)
    window.present()
    print("READY", flush=True)

    def report_entry():
        entry = page.search_widget.entry
        print(f"TEXT {entry.get_text()!r}", flush=True)
        return True

    GLib.timeout_add(500, report_entry)
    GLib.timeout_add_seconds(1, report_entry)
    GLib.timeout_add_seconds(3, report_entry)
    GLib.timeout_add_seconds(6, report_entry)
    GLib.timeout_add_seconds(9, report_entry)
    GLib.timeout_add_seconds(12, lambda: (Gtk.Window.list_toplevels() and window.close() or None, False)[1])
    GLib.MainLoop().run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
