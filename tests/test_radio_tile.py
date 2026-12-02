"""Radio tile activation; hearting must not swallow playback."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk

from musika import radio
from musika.covers import CoverStore
from musika.views.radio import RadioTile


def station() -> radio.RadioStation:
    return radio.RadioStation(
        id="test-station",
        name="Test Radio",
        network="Test",
        stream_url="https://example.invalid/stream.mp3",
        kind="mp3",
        color="#000000",
    )


class RadioTileTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.covers = CoverStore(Path(self.tmp.name) / "covers")
        self.played: list[radio.RadioStation] = []

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_click_callback_is_stored(self):
        tile = RadioTile(station(), self.covers, self.played.append)
        tile.on_activate(tile.station)
        self.assertEqual([s.id for s in self.played], ["test-station"])

    def test_enter_activates_the_station(self):
        tile = RadioTile(station(), self.covers, self.played.append)
        tile._on_key_pressed(None, Gdk.KEY_Return, 0, 0)
        self.assertEqual([s.id for s in self.played], ["test-station"])

    def test_space_activates_the_station(self):
        tile = RadioTile(station(), self.covers, self.played.append)
        tile._on_key_pressed(None, Gdk.KEY_space, 0, 0)
        self.assertEqual([s.id for s in self.played], ["test-station"])

    def test_heart_click_does_not_activate(self):
        favorites: list[tuple[str, bool]] = []
        tile = RadioTile(
            station(),
            self.covers,
            self.played.append,
            on_favorite=lambda s, value: favorites.append((s.id, value)),
        )
        tile.favorite_button.emit("clicked")
        self.assertEqual(favorites, [("test-station", True)])
        self.assertEqual(self.played, [])


if __name__ == "__main__":
    unittest.main()
