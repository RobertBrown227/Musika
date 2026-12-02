"""Shared contextual actions widget."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from musika.widgets.actions import HoverActions, RatingTrigger, _focus_within


class RatingTriggerTest(unittest.TestCase):
    def setUp(self):
        self.trigger = RatingTrigger(14)
        self.seen: list[int] = []
        self.trigger.connect("changed", lambda _t, value: self.seen.append(value))

    def test_construction(self):
        self.assertEqual(self.trigger.get_rating(), 0)
        self.assertNotIn("has-rating", self.trigger.get_css_classes())
        self.assertEqual(self.trigger.get_tooltip_text(), "Set rating")

    def test_set_rating_clamps_without_emitting(self):
        self.trigger.set_rating(9)
        self.assertEqual(self.trigger.get_rating(), 5)
        self.trigger.set_rating(-3)
        self.assertEqual(self.trigger.get_rating(), 0)
        self.assertEqual(self.seen, [])

    def test_set_rating_updates_accessible_state(self):
        self.trigger.set_rating(3)
        self.assertIn("has-rating", self.trigger.get_css_classes())
        self.assertEqual(self.trigger.get_tooltip_text(), "Rating: 3 of 5")

    def test_apply_emits_once(self):
        self.trigger._apply(3, True)
        self.assertEqual(self.seen, [3])
        self.assertEqual(self.trigger.get_rating(), 3)

    def test_stars_change_emits_and_refreshes(self):
        self.trigger._on_stars_changed(None, 4)
        self.assertEqual(self.seen, [4])
        self.assertEqual(self.trigger.get_rating(), 4)
        self.assertEqual(self.trigger._stars.get_rating(), 4)


class HoverActionsTest(unittest.TestCase):
    def setUp(self):
        self.actions = HoverActions(14)

    def test_construction(self):
        self.assertIsNotNone(self.actions.rating)
        self.assertIsNotNone(self.actions.favorite)
        self.assertIsNotNone(self.actions.overflow)
        self.assertEqual(self.actions.get_size_request().width, 92)
        self.assertEqual(self.actions.reveal.get_size_request().width, 60)
        self.assertEqual(
            self.actions.overflow.get_icon_name(), "view-more-symbolic"
        )
        self.assertFalse(self.actions.reveal.get_can_target())

    def test_show_flags(self):
        actions = HoverActions(14, show_rating=False, show_favorite=False)
        self.assertIsNone(actions.rating)
        self.assertIsNone(actions.favorite)
        self.assertEqual(actions.reveal.get_first_child(), None)

    def test_marked_item_visible_without_reveal(self):
        self.actions.set_revealed(False)
        self.actions.set_state(rating=3, favorite=True)
        self.assertNotIn("actions-hidden", self.actions.reveal.get_css_classes())
        self.assertTrue(self.actions.reveal.get_can_target())
        self.assertTrue(self.actions.rating.get_can_target())
        self.assertTrue(self.actions.favorite.get_can_target())

    def test_unmarked_item_hides_when_not_revealed(self):
        self.actions.set_state(rating=0, favorite=False)
        self.actions.set_revealed(False)
        self.assertIn("actions-hidden", self.actions.reveal.get_css_classes())
        self.assertFalse(self.actions.reveal.get_can_target())
        self.assertFalse(self.actions.rating.get_can_target())
        self.assertFalse(self.actions.favorite.get_can_target())

    def test_set_state_updates_controls(self):
        self.actions.set_state(rating=2, favorite=True)
        self.assertEqual(self.actions.rating.get_rating(), 2)
        self.assertTrue(self.actions.favorite.get_active())

    def test_auto_show_marks_can_be_disabled(self):
        actions = HoverActions(12, show_rating=False, auto_show_marks=False)
        actions.set_state(favorite=True)
        self.assertIn("actions-hidden", actions.reveal.get_css_classes())
        actions.set_revealed(True)
        self.assertNotIn("actions-hidden", actions.reveal.get_css_classes())

    def test_hide_when_idle_hides_the_whole_cluster(self):
        actions = HoverActions(
            12, show_rating=False, compact=True, hide_when_idle=True
        )
        self.assertIn("actions-hidden", actions.get_css_classes())
        self.assertFalse(actions.get_can_target())
        actions.set_revealed(True)
        self.assertNotIn("actions-hidden", actions.get_css_classes())
        self.assertTrue(actions.get_can_target())

    def test_compact_cluster_is_narrower(self):
        actions = HoverActions(12, show_rating=False, compact=True)
        self.assertEqual(actions.get_size_request().width, 64)
        self.assertIn("compact-actions", actions.get_css_classes())

    def test_set_menu_factory_stores_callable(self):
        factory = lambda: (None, None)
        self.actions.set_menu_factory(factory)
        self.assertIs(self.actions._factory, factory)

    def test_attach_hides_extras_until_revealed(self):
        host = Gtk.Box()
        extra = Gtk.Button()
        self.actions.attach(host, extras=(extra,))
        self.assertIn("actions-hidden", extra.get_css_classes())
        self.assertFalse(extra.get_can_target())
        self.actions.set_revealed(True)
        self.assertNotIn("actions-hidden", extra.get_css_classes())
        self.assertTrue(extra.get_can_target())

    def test_focus_within_reports_no_focus(self):
        self.assertFalse(_focus_within(self.actions))


if __name__ == "__main__":
    unittest.main()
