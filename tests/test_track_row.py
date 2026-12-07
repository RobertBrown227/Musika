"""TrackRow contextual action cluster."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from musika.covers import CoverStore
from musika.models import Track
from musika.widgets.track_row import TrackRow


class FakePlayer:
    def connect(self, *_args) -> None:
        pass

    @property
    def current(self):
        return None


class FakeConfig:
    music_dirs = ["/music"]


class FakeDB:
    def __init__(self) -> None:
        self.ratings: list[tuple[int, int]] = []
        self.favorites: list[tuple[int, bool]] = []

    def playlists(self):
        return []

    def set_track_rating(self, track_id: int, rating: int) -> None:
        self.ratings.append((track_id, rating))

    def set_track_favorite(self, track_id: int, favorite: bool) -> None:
        self.favorites.append((track_id, favorite))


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
        self.invalidated = 0
        self.artists: list[int] = []
        self.albums: list[int] = []

    def toast(self, _message: str) -> None:
        pass

    def invalidate_favourites(self) -> None:
        self.invalidated += 1

    def open_artist(self, artist_id: int) -> None:
        self.artists.append(artist_id)

    def open_album(self, album_id: int) -> None:
        self.albums.append(album_id)


def make_row(track: Track, *, library=None, window=None) -> TrackRow:
    library = library or FakeLibrary()
    row = TrackRow(FakePlayer(), library.covers, window=window, library=library)
    row.set_track(track, 1)
    return row


class TrackRowTest(unittest.TestCase):
    def test_marked_row_shows_actions_unrevealed(self):
        track = Track(id=1, path="/music/a.mp3", title="A", rating=4, favorite=True)
        row = make_row(track)
        self.assertFalse(row.actions.reveal.has_css_class("actions-hidden"))
        self.assertTrue(row.actions.reveal.get_can_target())

    def test_unmarked_row_hides_reveal_controls(self):
        row = make_row(Track(id=1, path="/music/a.mp3", title="A"))
        self.assertTrue(row.actions.reveal.has_css_class("actions-hidden"))

    def test_refresh_marks_updates_cluster(self):
        row = make_row(Track(id=1, path="/music/a.mp3", title="A"))
        self.assertEqual(row.actions.rating.get_rating(), 0)
        self.assertFalse(row.actions.favorite.get_active())

        row._track.rating = 3
        row._track.favorite = True
        row.refresh_marks()

        self.assertEqual(row.actions.rating.get_rating(), 3)
        self.assertTrue(row.actions.favorite.get_active())
        self.assertFalse(row.actions.reveal.has_css_class("actions-hidden"))

    def test_artist_name_opens_the_artist_page(self):
        window = FakeWindow()
        row = make_row(
            Track(id=1, path="/music/a.mp3", title="A", artist="Nova", artist_id=3),
            window=window,
        )
        row.artist_link.emit("clicked")
        self.assertEqual(window.artists, [3])

    def test_album_name_opens_the_album_page(self):
        window = FakeWindow()
        row = make_row(
            Track(
                id=1, path="/music/a.mp3", title="A",
                artist="Nova", artist_id=3, album="Paper Boats", album_id=7,
            ),
            window=window,
        )
        row.subtitle_album.emit("clicked")
        row.album_label.emit("clicked")
        self.assertEqual(window.albums, [7, 7])

    def test_clear_resets_cluster(self):
        track = Track(id=1, path="/music/a.mp3", title="A", rating=5, favorite=True)
        row = make_row(track)
        row.clear()

        self.assertEqual(row.actions.rating.get_rating(), 0)
        self.assertFalse(row.actions.favorite.get_active())
        self.assertTrue(row.actions.reveal.has_css_class("actions-hidden"))

    def test_size_allocate_updates_density_without_a_frame_tick(self):
        row = make_row(
            Track(
                id=1, path="/music/a.mp3", title="A", album="An Album",
                play_count=2,
            )
        )
        row.do_size_allocate(720, 40, -1)
        self.assertFalse(row.album_label.get_visible())
        self.assertFalse(row.plays_label.get_visible())
        row.do_size_allocate(1000, 40, -1)
        self.assertTrue(row.album_label.get_visible())
        self.assertTrue(row.plays_label.get_visible())

    def test_density_hides_album_below_900_and_returns_at_1000(self):
        track = Track(
            id=1, path="/music/a.mp3", title="A", album="An Album", play_count=3
        )
        row = make_row(track)

        row.get_width = lambda: 720
        row._update_density()
        self.assertFalse(row.album_label.get_visible())
        self.assertFalse(row.plays_label.get_visible())
        self.assertTrue(row.actions.get_visible())
        self.assertTrue(row.duration.get_visible())

        row.get_width = lambda: 1000
        row._update_density()
        self.assertTrue(row.album_label.get_visible())
        self.assertTrue(row.plays_label.get_visible())
        self.assertTrue(row.actions.get_visible())
        self.assertTrue(row.duration.get_visible())

    def test_album_hidden_when_row_was_built_without_album(self):
        track = Track(id=1, path="/music/a.mp3", title="A", album="An Album")
        library = FakeLibrary()
        row = TrackRow(
            FakePlayer(), library.covers, show_album=False, library=library
        )
        row.set_track(track, 1)
        row.get_width = lambda: 1200
        row._update_density()
        self.assertFalse(row.album_label.get_visible())

    def test_rating_and_favourite_write_to_the_database(self):
        library = FakeLibrary()
        window = FakeWindow()
        track = Track(id=7, path="/music/a.mp3", title="A")
        row = make_row(track, library=library, window=window)

        row._on_rating(row.actions.rating, 4)
        self.assertEqual(library.db.ratings, [(7, 4)])
        self.assertEqual(track.rating, 4)

        row.actions.favorite.emit("clicked")
        self.assertEqual(library.db.favorites, [(7, True)])
        self.assertTrue(track.favorite)
        self.assertEqual(window.invalidated, 2)


if __name__ == "__main__":
    unittest.main()
