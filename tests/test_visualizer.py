"""MilkDrop asset bundle and config defaults (no WebKit required)."""

from __future__ import annotations

import json
import unittest

from musika.config import DEFAULTS
from musika.views.visualizer import BANDS, DEFAULT_PRESET, milkdrop_dir, spectrum_levels


class MilkdropAssetsTest(unittest.TestCase):
    def test_bundle_is_present(self):
        root = milkdrop_dir()
        self.assertTrue((root / "index.html").is_file())
        self.assertTrue((root / "butterchurn.min.js").is_file())
        self.assertTrue((root / "butterchurnExtraImages.min.js").is_file())

    def test_all_preset_packs_are_present(self):
        root = milkdrop_dir()
        for name in (
            "butterchurnPresets.min.js",
            "butterchurnPresetsExtra.min.js",
            "butterchurnPresetsExtra2.min.js",
            "butterchurnPresetsMD1.min.js",
        ):
            self.assertTrue((root / name).is_file(), name)

    def test_default_preset_setting_exists(self):
        self.assertIn("milkdrop_preset", DEFAULTS)
        self.assertEqual(DEFAULTS["milkdrop_preset"], DEFAULT_PRESET)
        raw = (milkdrop_dir() / "previews.js").read_text(encoding="utf-8")
        self.assertIn(DEFAULT_PRESET, raw)

    def test_favourites_default_is_a_list(self):
        self.assertEqual(DEFAULTS["milkdrop_favourites"], [])

    def test_panel_supports_grid_and_favourites(self):
        html = (milkdrop_dir() / "index.html").read_text(encoding="utf-8")
        self.assertIn("preset-grid", html)
        self.assertIn("window.setFavourites", html)
        self.assertIn("type: \"favourite\"", html)

    def test_every_preset_has_a_preview_mapping(self):
        root = milkdrop_dir()
        raw = (root / "previews.js").read_text(encoding="utf-8")
        mapped = json.loads(raw.split("=", 1)[1].rstrip().rstrip(";"))
        self.assertGreaterEqual(len(mapped), 300)
        for path in list(mapped.values())[:20]:
            self.assertTrue((root / path).is_file(), path)

    def test_spectrum_keeps_dynamics_for_butterchurn(self):
        loud = spectrum_levels([-20.0] * BANDS)
        quiet = spectrum_levels([-40.0] * BANDS)
        self.assertEqual(len(loud), BANDS)
        self.assertGreater(loud[0], 0.5)
        self.assertLess(quiet[0], loud[0])
        self.assertGreater(quiet[0], 0.0)
        self.assertGreater(loud[-1], 0.1)  # treble tilt keeps highs visible
        self.assertEqual(spectrum_levels([-90.0] * BANDS), [0.0] * BANDS)


if __name__ == "__main__":
    unittest.main()
