"""Equalizer band maths and preset definitions (no audio device needed)."""

from __future__ import annotations

import unittest

from musika.config import DEFAULTS
from musika.player import EQ_BANDS, EQ_MAX_DB, EQ_MIN_DB, Player
from musika.widgets import equalizer


class EqualizerMathTest(unittest.TestCase):
    def test_normalise_pads_and_clamps(self):
        bands = Player._normalise_bands([100, -100, 3])
        self.assertEqual(len(bands), EQ_BANDS)
        self.assertEqual(bands[:3], [EQ_MAX_DB, EQ_MIN_DB, 3.0])
        self.assertEqual(bands[3:], [0.0] * (EQ_BANDS - 3))

    def test_normalise_ignores_bad_values(self):
        bands = Player._normalise_bands(["4", None, object()])
        self.assertEqual(bands[0], 4.0)
        self.assertEqual(bands[1:], [0.0] * (EQ_BANDS - 1))

    def test_every_preset_has_ten_bands_in_range(self):
        self.assertEqual(len(equalizer.FREQUENCIES), EQ_BANDS)
        for name, bands in equalizer.PRESETS.items():
            self.assertEqual(len(bands), EQ_BANDS, name)
            for value in bands:
                self.assertGreaterEqual(value, EQ_MIN_DB, name)
                self.assertLessEqual(value, EQ_MAX_DB, name)

    def test_config_has_equalizer_defaults(self):
        for key in (
            "equalizer_enabled",
            "equalizer_preset",
            "equalizer_bands",
            "equalizer_user_presets",
        ):
            self.assertIn(key, DEFAULTS)
        self.assertEqual(len(DEFAULTS["equalizer_bands"]), EQ_BANDS)
        self.assertFalse(DEFAULTS["equalizer_enabled"])


if __name__ == "__main__":
    unittest.main()
