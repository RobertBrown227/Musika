"""AlbumTile construction, update and write-through."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk

from musika.covers import CoverStore
from musika.models import Album
from musika.widgets.album_tile import AlbumTile, CompactAlbumTile


class FakePlayer:
    def connect(self, *_args) -> None:
        pass

    @property
    def current(self):
        return None

    def enqueue(self, _tracks) -> None:
        pass


class FakeConfig:
    music_dirs = ["/music"]


class FakeDB:
    def __init__(self) -> None:
        self.ratings: list[tuple[int, int]] = []
        self.favorites: list[tuple[int, bool]] = []
        self._albums: dict[int, Album] = {}

    def playlists(self):
        return []

    def album_tracks(self, album_id: int):
        return []

    def set_album_rating(self, album_id: int, rating: int) -> None:
        self.ratings.append((album_id, rating))

    def set_album_favorite(self, album_id: int, favorite: bool) -> None:
        self.favorites.append((album_id, favorite))


class FakeLibrary:
    def __init__(self) -> None:
        import tempfile
        from pathlib import Path

        self._tmp = tempfile.TemporaryDirectory()
        self.covers = CoverStore(Path(self._tmp.name) / "covers")
        self.config = FakeConfig()
        self.db = FakeDB()


class FakeWindow:
    def __init__(self) -> None:
        self.library = FakeLibrary()
        self.player = FakePlayer()
        self.invalidations = 0
        self.artists: list[int] = []

    def invalidate_favourites(self) -> None:
        self.invalidations += 1

    def open_artist(self, artist_id: int) -> None:
        self.artists.append(artist_id)


def album(**kwargs) -> Album:
    data = {"id": 7, "title": "Paper Boats", "artist": "Nova", "artist_id": 3}
    data.update(kwargs)
    return Album(**data)


def favorite_badge_count(tile: AlbumTile) -> int:
    count = 0
    child = tile.badges.get_first_child()
    while child is not None:
        if isinstance(child, Gtk.Image):
            count += 1
        child = child.get_next_sibling()
    return count


class AlbumTileTest(unittest.TestCase):
    def test_without_a_window_the_action_cluster_is_hidden(self):
        tile = AlbumTile(album(), FakeLibrary().covers, lambda _id: None)
        self.assertFalse(tile.actions.get_visible())
        self.assertEqual(tile.album.id, 7)

    def test_activate_reports_the_album_id(self):
        seen: list[int] = []
        tile = AlbumTile(album(), FakeLibrary().covers, seen.append)
        tile._activate()
        self.assertEqual(seen, [7])

    def test_update_refreshes_state_and_badges(self):
        tile = AlbumTile(
            album(), FakeLibrary().covers, lambda _id: None
        )
        self.assertEqual(favorite_badge_count(tile), 0)

        tile.update(album(title="Renamed", rating=4, favorite=True))

        self.assertEqual(tile.title.get_label(), "Renamed")
        self.assertTrue(tile.actions.favorite.get_active())
        self.assertIsNone(tile.actions.rating)
        self.assertEqual(favorite_badge_count(tile), 1)

    def test_rating_is_not_inline_on_the_tile(self):
        tile = AlbumTile(album(rating=4), FakeLibrary().covers, lambda _id: None)
        self.assertIsNone(tile.actions.rating)
        # The badge below the cover still shows the rating.
        badge = tile.badges.get_first_child()
        self.assertEqual(badge.get_first_child().get_next_sibling().get_label(), "4")

    def test_favourite_click_writes_through_the_library(self):
        window = FakeWindow()
        tile = AlbumTile(
            album(), window.library.covers, lambda _id: None, window=window
        )
        tile.actions.favorite.emit("clicked")
        self.assertEqual(window.library.db.favorites, [(7, True)])
        self.assertEqual(window.invalidations, 1)
        self.assertTrue(tile.album.favorite)

    def test_artist_link_opens_the_artist_page(self):
        window = FakeWindow()
        tile = AlbumTile(
            album(), window.library.covers, lambda _id: None, window=window
        )
        tile.subtitle.emit("clicked")
        self.assertEqual(window.artists, [3])

    def test_compact_tile_activates_by_keyboard(self):
        seen: list[int] = []
        tile = CompactAlbumTile(album(), FakeLibrary().covers, seen.append)
        self.assertTrue(tile.get_focusable())
        tile._on_key_pressed(None, Gdk.KEY_Return, 0, 0)
        self.assertEqual(seen, [7])


if __name__ == "__main__":
    unittest.main()
