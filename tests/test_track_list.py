"""TrackList construction for non-selectable lists (album and artist pages)."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from musika.covers import CoverStore
from musika.models import Track
from musika.widgets.track_row import TrackList


class FakePlayer:
    def connect(self, *_args) -> None:
        pass

    @property
    def current(self):
        return None


class FakeConfig:
    music_dirs = ["/music"]


class FakeDB:
    def playlists(self):
        return []


class FakeLibrary:
    def __init__(self) -> None:
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.covers = CoverStore(Path(self._tmp.name) / "covers")
        self.config = FakeConfig()
        self.db = FakeDB()


class FakeWindow:
    def toast(self, _message: str) -> None:
        pass


class TrackListTest(unittest.TestCase):
    def test_plain_list_accepts_tracks_without_a_selection_bar(self):
        listing = TrackList(FakeWindow(), FakeLibrary(), FakePlayer())
        listing.set_tracks(
            [
                Track(id=1, path="/music/a.mp3", title="A"),
                Track(id=2, path="/music/b.mp3", title="B"),
            ]
        )
        self.assertEqual([track.id for track in listing.tracks()], [1, 2])
        self.assertFalse(hasattr(listing, "_selection_bar"))

    def test_selectable_list_has_a_selection_bar(self):
        listing = TrackList(
            FakeWindow(), FakeLibrary(), FakePlayer(), selectable=True
        )
        listing.set_tracks([Track(id=1, path="/music/a.mp3", title="A")])
        self.assertTrue(hasattr(listing, "_selection_bar"))


if __name__ == "__main__":
    unittest.main()
