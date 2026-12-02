"""Tests for the shared grid/list metrics and scale clamping."""

from __future__ import annotations

import unittest

from musika.ui_scale import MAX_SCALE, MIN_SCALE, Metrics, clamp_scale


class ClampScaleTests(unittest.TestCase):
    def test_below_minimum_clamps_up(self):
        self.assertEqual(clamp_scale(0.5), MIN_SCALE)
        self.assertEqual(clamp_scale(0.5), 0.8)

    def test_above_maximum_clamps_down(self):
        self.assertEqual(clamp_scale(1.7), MAX_SCALE)
        self.assertEqual(clamp_scale(1.7), 1.4)

    def test_numeric_string_is_accepted(self):
        self.assertEqual(clamp_scale("1.2"), 1.2)

    def test_garbage_falls_back_to_one(self):
        self.assertEqual(clamp_scale("garbage"), 1.0)
        self.assertEqual(clamp_scale(None), 1.0)
        self.assertEqual(clamp_scale(object()), 1.0)

    def test_rounds_to_one_decimal_place(self):
        self.assertEqual(clamp_scale(1.234), 1.2)
        self.assertEqual(clamp_scale(1.249), 1.2)
        self.assertEqual(clamp_scale(1.251), 1.3)
        self.assertEqual(clamp_scale(0.951), 1.0)
        self.assertEqual(clamp_scale(1.0), 1.0)


class MetricsAtOneTests(unittest.TestCase):
    """The unscaled metrics are the reference values every view was designed around."""

    def setUp(self):
        self.metrics = Metrics()

    def test_default_scale_is_one(self):
        self.assertEqual(self.metrics.scale, 1.0)

    def test_grid_metrics(self):
        self.assertEqual(self.metrics.tile, 168)
        self.assertEqual(self.metrics.gap_x, 20)
        self.assertEqual(self.metrics.gap_y, 26)
        self.assertEqual(self.metrics.strip_tile, 132)

    def test_row_metrics(self):
        self.assertEqual(self.metrics.row_cover, 40)
        self.assertEqual(self.metrics.row_height, 44)

    def test_album_column_and_percent(self):
        self.assertEqual(self.metrics.album_column, 190)
        self.assertEqual(self.metrics.percent, 100)


class MetricsAtMaxTests(unittest.TestCase):
    def setUp(self):
        self.metrics = Metrics(1.4)

    def test_grid_metrics(self):
        self.assertEqual(self.metrics.tile, 235)
        self.assertEqual(self.metrics.gap_x, 28)
        self.assertEqual(self.metrics.gap_y, 36)
        self.assertEqual(self.metrics.strip_tile, 185)

    def test_row_metrics(self):
        self.assertEqual(self.metrics.row_cover, 56)
        self.assertEqual(self.metrics.row_height, 62)

    def test_album_column_and_percent(self):
        self.assertEqual(self.metrics.album_column, 266)
        self.assertEqual(self.metrics.percent, 140)


class MetricsAtMinTests(unittest.TestCase):
    def setUp(self):
        self.metrics = Metrics(0.8)

    def test_grid_metric(self):
        self.assertEqual(self.metrics.tile, 134)

    def test_row_cover_shrinks(self):
        self.assertEqual(self.metrics.row_cover, 32)

    def test_row_height_keeps_comfortable_minimum(self):
        self.assertGreaterEqual(self.metrics.row_height, 44)
        self.assertEqual(self.metrics.row_height, 44)

    def test_percent(self):
        self.assertEqual(self.metrics.percent, 80)


class MetricsScaleTests(unittest.TestCase):
    def test_out_of_range_scale_is_clamped_on_construction(self):
        self.assertEqual(Metrics(5.0).scale, MAX_SCALE)
        self.assertEqual(Metrics(0.1).scale, MIN_SCALE)
        self.assertEqual(Metrics("junk").scale, 1.0)

    def test_scaled_never_returns_zero(self):
        self.assertEqual(Metrics(0.8).scaled(1), 1)


class MetricsFromConfigTests(unittest.TestCase):
    def test_uses_dict_like_getter(self):
        self.assertEqual(Metrics.from_config({"grid_scale": 1.2}).scale, 1.2)

    def test_getter_result_is_clamped(self):
        self.assertEqual(Metrics.from_config({"grid_scale": 9}).scale, MAX_SCALE)
        self.assertEqual(Metrics.from_config({"grid_scale": 0.2}).scale, MIN_SCALE)

    def test_missing_key_falls_back_to_one(self):
        self.assertEqual(Metrics.from_config({}).scale, 1.0)

    def test_none_value_falls_back_to_one(self):
        self.assertEqual(Metrics.from_config({"grid_scale": None}).scale, 1.0)

    def test_object_without_get_falls_back_to_one(self):
        class Opaque:
            pass

        self.assertEqual(Metrics.from_config(Opaque()).scale, 1.0)

    def test_object_with_non_callable_get_falls_back_to_one(self):
        class Weird:
            get = "not a method"

        self.assertEqual(Metrics.from_config(Weird()).scale, 1.0)


if __name__ == "__main__":
    unittest.main()
