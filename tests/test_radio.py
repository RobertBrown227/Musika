"""Bundled RayDeehOh station catalog (no network)."""

from __future__ import annotations

import unittest
from pathlib import Path

from musika import radio


class RadioCatalogTest(unittest.TestCase):
    def test_catalog_loads_every_station(self):
        stations = radio.stations()
        self.assertEqual(len(stations), 109)
        self.assertEqual(len({station.id for station in stations}), 109)

    def test_every_station_has_a_stream_and_logo(self):
        for station in radio.stations():
            self.assertTrue(station.stream_url.startswith("https://"), station.name)
            self.assertIn(station.kind, ("mp3", "hls"), station.name)
            self.assertIsNotNone(station.logo, station.name)
            self.assertTrue(Path(station.logo).is_file(), station.name)

    def test_networks_are_grouped_in_order(self):
        groups = radio.grouped()
        self.assertEqual([name for name, _ in groups], list(radio.NETWORK_ORDER))
        self.assertEqual(sum(len(items) for _, items in groups), 109)

    def test_search_matches_name_and_network(self):
        self.assertEqual([s.name for s in radio.search("lbc")], ["LBC", "LBC News"])
        self.assertIn("BBC Radio 1", [s.name for s in radio.search("radio 1")])
        self.assertIn("BBC Radio 1", [s.name for s in radio.search("radio one")])
        self.assertIn("Capital XTRA", [s.name for s in radio.search("capital extra")])

    def test_track_adapter_is_live_radio(self):
        station = radio.stations()[0]
        track = station.to_track()
        self.assertTrue(track.is_radio)
        self.assertTrue(track.is_stream)
        self.assertEqual(track.stream_url, station.stream_url)
        self.assertEqual(track.art_path, station.logo)
        self.assertLess(track.id, 0)


if __name__ == "__main__":
    unittest.main()
