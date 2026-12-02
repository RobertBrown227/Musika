"""Focus and debounce behaviour of the global search entry."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from musika.widgets.global_search import GlobalSearch


class StubDB:
    def search_artists(self, *_args):
        return []

    def search_albums(self, *_args):
        return []

    def search_tracks(self, *_args):
        return []

    def search_genres(self, *_args):
        return []

    def search_playlists(self, *_args):
        return []


class StubLibrary:
    db = StubDB()


class StubWindow:
    pass


class GlobalSearchTest(unittest.TestCase):
    def setUp(self):
        self.search = GlobalSearch(StubWindow(), StubLibrary())

    def tearDown(self):
        self.search.popover.unparent()

    def test_popover_never_takes_keyboard_focus(self):
        # Typing a space must reach the entry, not activate a suggestion.
        self.assertFalse(self.search.popover.get_can_focus())

    def test_popover_does_not_grab_the_keyboard(self):
        # A modal popover grabs input events, which stops the entry receiving
        # characters as soon as suggestions appear.
        self.assertFalse(self.search.popover.get_autohide())

    def test_typing_surface_never_takes_focus(self):
        self.assertFalse(self.search.scroller.get_can_focus())
        self.assertFalse(self.search.results.get_can_focus())

    def test_suggestion_rows_are_pointer_only(self):
        self.search._row(title="Song", action=lambda: None)
        row = self.search.results.get_last_child()
        self.assertIsInstance(row, Gtk.Button)
        self.assertFalse(row.get_can_focus())

    def test_programmatic_text_does_not_schedule_a_query(self):
        self.search.set_text("kendrick")
        self.assertEqual(self.search._source, 0)
        self.assertEqual(self.search.text(), "kendrick")


if __name__ == "__main__":
    unittest.main()
