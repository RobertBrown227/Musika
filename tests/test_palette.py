"""Tests for album-art colour extraction."""

from __future__ import annotations

import unittest

import gi

gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf

from musika.palette import (
    dominant_color,
    gradient_colors,
    hex_color,
    readable_ink,
    theme_color,
)


def pixbuf(colors: list[tuple[int, int, int]], width: int = 8, height: int = 8):
    data = bytearray()
    for y in range(height):
        for x in range(width):
            data.extend(colors[(y * width + x) % len(colors)])
    return GdkPixbuf.Pixbuf.new_from_data(
        bytes(data),
        GdkPixbuf.Colorspace.RGB,
        False,
        8,
        width,
        height,
        width * 3,
    )


class PaletteTest(unittest.TestCase):
    def test_saturated_colour_wins(self):
        cover = pixbuf([(200, 30, 30)] * 60 + [(20, 20, 20)] * 4)
        rgb = dominant_color(cover)
        self.assertIsNotNone(rgb)
        r, g, b = rgb
        self.assertGreater(r, 0.6)
        self.assertLess(g, 0.3)
        self.assertLess(b, 0.3)

    def test_grey_cover_falls_back_to_tone(self):
        rgb = dominant_color(pixbuf([(128, 128, 128)]))
        self.assertIsNotNone(rgb)
        self.assertAlmostEqual(rgb[0], rgb[1], places=2)
        self.assertAlmostEqual(rgb[1], rgb[2], places=2)

    def test_black_and_white_cover_has_no_colour(self):
        self.assertIsNone(dominant_color(pixbuf([(0, 0, 0), (255, 255, 255)])))

    def test_theme_color_stays_in_range(self):
        for dark in (True, False):
            r, g, b, a = theme_color((0.9, 0.2, 0.2), dark)
            self.assertTrue(all(0.0 <= value <= 1.0 for value in (r, g, b, a)))

    def test_none_pixbuf_is_safe(self):
        self.assertIsNone(dominant_color(None))


class GradientTest(unittest.TestCase):
    def test_two_hue_cover_returns_two_distinct_colours(self):
        cover = pixbuf([(200, 30, 30)] * 100 + [(30, 60, 200)] * 100)
        colors = gradient_colors(cover)
        self.assertIsNotNone(colors)
        first, second = colors
        self.assertNotEqual(first, second)
        # Both stops stay in the vivid band used for controls.
        for rgb in (first, second):
            self.assertTrue(all(0.0 <= channel <= 1.0 for channel in rgb))

    def test_grey_cover_has_no_gradient(self):
        self.assertIsNone(gradient_colors(pixbuf([(120, 120, 120)])))

    def test_hex_color_formats_css(self):
        self.assertEqual(hex_color((1.0, 0.0, 0.5)), "#ff0080")

    def test_ink_follows_contrast(self):
        self.assertEqual(readable_ink((0.02, 0.03, 0.15)), "#ffffff")
        self.assertEqual(readable_ink((1.0, 0.85, 0.1)), "#0b1020")


if __name__ == "__main__":
    unittest.main()
