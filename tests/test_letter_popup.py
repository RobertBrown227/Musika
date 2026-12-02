"""Letter bubble helpers used by the Songs and Artists lists."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from musika.widgets.letter_popup import (
    LetterPopup,
    index_for_scroll,
    initial_for,
)


class LetterHelperTest(unittest.TestCase):
    def test_initial_for_uses_the_first_alpha_character(self):
        self.assertEqual(initial_for("Dizzee Rascal"), "D")
        self.assertEqual(initial_for("  aurora fields"), "A")
        self.assertEqual(initial_for(""), "#")
        self.assertEqual(initial_for("1984"), "#")
        self.assertEqual(initial_for(None), "#")

    def test_index_for_scroll_clamps_and_uses_row_height(self):
        self.assertEqual(index_for_scroll(0, 50, 20), 0)
        self.assertEqual(index_for_scroll(500, 50, 20), 10)
        self.assertEqual(index_for_scroll(-30, 50, 20), 0)
        self.assertEqual(index_for_scroll(9999, 50, 20), 19)
        self.assertEqual(index_for_scroll(100, 50, 0), 0)
        self.assertEqual(index_for_scroll(100, 0, 20), 0)


class LetterPopupTest(unittest.TestCase):
    def test_shows_and_hides_the_letter(self):
        popup = LetterPopup()
        self.assertFalse(popup.get_visible())
        popup.show_letter("d")
        self.assertTrue(popup.get_visible())
        self.assertEqual(popup.label.get_text(), "D")
        popup.hide()
        self.assertFalse(popup.get_visible())

    def test_empty_letter_hides(self):
        popup = LetterPopup()
        popup.show_letter("A")
        popup.show_letter("")
        self.assertFalse(popup.get_visible())


if __name__ == "__main__":
    unittest.main()
