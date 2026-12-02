"""Dialog that searches YouTube and shows playable results.

Used by the album page's "Find covers" and "Find live versions" buttons so a
search does not need to go through the assistant (and its AI model) first.
"""

from __future__ import annotations

import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, GLib, Gtk

from .. import stream, suggest
from .assistant_cards import LinksCard, open_external


class StreamSearchDialog(Adw.Dialog):
    __gtype_name__ = "MusikaStreamSearchDialog"

    def __init__(self, window, library, query: str, *, heading: str = "On YouTube"):
        super().__init__(title=heading)
        self.win = window
        self.library = library
        self.query = (query or "").strip()
        self._alive = True
        self.connect("closed", self._on_closed)
        self.set_content_width(720)
        self.set_content_height(600)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_title_widget(
            Adw.WindowTitle(title=heading, subtitle=self.query or "No search text")
        )
        open_button = Gtk.Button(icon_name="external-link-symbolic")
        open_button.add_css_class("flat")
        open_button.set_tooltip_text("Open this search on YouTube")
        open_button.connect("clicked", lambda _b: self._open_youtube())
        header.pack_end(open_button)
        toolbar.add_top_bar(header)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        loading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        loading.set_valign(Gtk.Align.CENTER)
        loading.set_halign(Gtk.Align.CENTER)
        spinner = Gtk.Spinner()
        spinner.set_size_request(36, 36)
        spinner.start()
        loading.append(spinner)
        note = Gtk.Label(label="Searching YouTube…")
        note.add_css_class("dim-label")
        loading.append(note)
        self.stack.add_named(loading, "loading")

        self.results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.results.set_margin_top(14)
        self.results.set_margin_bottom(14)
        self.results.set_margin_start(16)
        self.results.set_margin_end(16)
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(640)
        clamp.set_tightening_threshold(560)
        clamp.set_child(self.results)
        scroller.set_child(clamp)
        self.stack.add_named(scroller, "results")

        self.error_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.error_box.set_valign(Gtk.Align.CENTER)
        self.error_box.set_halign(Gtk.Align.CENTER)
        self.error_label = Gtk.Label(wrap=True)
        self.error_label.add_css_class("dim-label")
        self.error_label.set_max_width_chars(48)
        self.error_label.set_justify(Gtk.Justification.CENTER)
        self.error_box.append(Gtk.Image(icon_name="dialog-warning-symbolic", pixel_size=40))
        self.error_box.append(self.error_label)
        self.stack.add_named(self.error_box, "error")

        toolbar.set_content(self.stack)
        self.set_child(toolbar)
        self.stack.set_visible_child_name("loading")
        self._start()

    def _start(self) -> None:
        if not self.query:
            self._show_error("Nothing to search for.")
            return

        def work() -> None:
            try:
                items = stream.search(
                    self.query,
                    limit=8,
                    include_playlists=False,
                    config=self.library.config,
                )
            except Exception as exc:
                GLib.idle_add(self._show_error, str(exc))
                return
            GLib.idle_add(self._show_results, items)

        threading.Thread(target=work, name="musika-stream-search", daemon=True).start()

    def _on_closed(self, *_args) -> None:
        self._alive = False

    def _show_results(self, items: list[dict]) -> bool:
        if not self._alive:
            return False
        if not items:
            self._show_error("YouTube returned no results.")
            return False
        card = LinksCard(
            self.win,
            self.library,
            suggest.links_card(self.query, items),
        )
        self.results.append(card)
        self.stack.set_visible_child_name("results")
        return False

    def _show_error(self, message: str) -> bool:
        if not self._alive:
            return False
        self.error_label.set_text(message or "Search failed.")
        self.stack.set_visible_child_name("error")
        return False

    def _open_youtube(self) -> None:
        from urllib.parse import quote_plus

        open_external(
            f"https://www.youtube.com/results?search_query={quote_plus(self.query)}"
        )


def present_stream_search(window, library, query: str, *, heading: str = "On YouTube") -> None:
    dialog = StreamSearchDialog(window, library, query, heading=heading)
    window._stream_dialog = dialog
    dialog.connect("closed", lambda *_args: setattr(window, "_stream_dialog", None))
    dialog.present(window)
