"""HomeView construction against a real temporary library (headless)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk

from musika.covers import CoverStore
from musika.db import Database
from musika.models import Track
from musika.views.home import HomeView


class FakeConfig:
    def __init__(self, scale: float = 1.0) -> None:
        self._scale = scale

    def get(self, key, default=None):
        if key == "grid_scale":
            return self._scale
        return default


class FakePlayer:
    def __init__(self, queue=(), index: int = 0, position: float = 0.0) -> None:
        self.queue = list(queue)
        self.current_index = index
        self.position = position
        self.duration = 0.0
        self.played = 0
        self.enqueued: list[list[Track]] = []

    @property
    def current(self):
        if 0 <= self.current_index < len(self.queue):
            return self.queue[self.current_index]
        return None

    def play(self) -> None:
        self.played += 1

    def enqueue(self, tracks) -> None:
        self.enqueued.append(list(tracks))


class FakeLibrary:
    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.covers = CoverStore(self.root / "covers")
        self.config = FakeConfig()
        self.db = Database(self.root / "library.db")

    def close(self) -> None:
        self.db.close()
        self._tmp.cleanup()


class FakeWindow:
    def __init__(self, library: FakeLibrary, player: FakePlayer) -> None:
        self.library = library
        self.player = player
        self.played: list[list[Track]] = []
        self.opened_albums: list[int] = []
        self.opened_artists: list[int] = []
        self.opened_playlists: list[int] = []
        self.views: list[str] = []
        self.toasts: list[str] = []
        self.added_folders = 0
        self.refreshed = 0
        self.favourites_invalidated = 0

    def play_tracks(self, tracks, index: int = 0) -> None:
        self.played.append(list(tracks))

    def open_album(self, album_id, focus_track=None) -> None:
        self.opened_albums.append(album_id)

    def open_artist(self, artist_id) -> None:
        self.opened_artists.append(artist_id)

    def open_playlist(self, playlist_id) -> None:
        self.opened_playlists.append(playlist_id)

    def show_view(self, name: str) -> None:
        self.views.append(name)

    def add_music_folder(self) -> None:
        self.added_folders += 1

    def toast(self, message: str) -> None:
        self.toasts.append(message)

    def refresh_playlists(self) -> None:
        self.refreshed += 1

    def invalidate_favourites(self) -> None:
        self.favourites_invalidated += 1


def make_record(
    path: str,
    *,
    title: str,
    artist: str,
    album: str,
    genre: str,
    year: int,
    track_no: int,
) -> dict:
    return {
        "path": path,
        "title": title,
        "artist": artist,
        "albumartist": artist,
        "album": album,
        "track_no": track_no,
        "disc_no": 1,
        "genre": genre,
        "year": year,
        "duration": 180.0,
        "bitrate": 320000,
        "samplerate": 44100,
        "channels": 2,
        "size": 1000,
        "mtime": 10.0,
        "art_path": None,
    }


def labels_under(widget: Gtk.Widget) -> list[str]:
    found: list[str] = []
    if isinstance(widget, Gtk.Label):
        found.append(widget.get_label() or "")
    child = widget.get_first_child()
    while child is not None:
        found.extend(labels_under(child))
        child = child.get_next_sibling()
    return found


class HomeViewTest(unittest.TestCase):
    def setUp(self) -> None:
        self.library = FakeLibrary()
        self.player = FakePlayer()
        self.window = FakeWindow(self.library, self.player)

    def tearDown(self) -> None:
        self.library.close()

    def make_view(self) -> HomeView:
        return HomeView(self.window, self.library, self.player)

    def test_empty_library_shows_the_welcome_state(self):
        view = self.make_view()
        view.reload()

        self.assertEqual(view.section_titles, [])
        self.assertEqual(view.stack.get_visible_child_name(), "empty")
        self.assertEqual(view.empty_page.get_title(), "Welcome to Musika")
        self.assertIn("Add Music Folder", labels_under(view.empty_page))

    def test_populated_library_renders_every_section(self):
        db = self.library.db
        paths: list[str] = []
        for index in range(12):
            artist = "Aurora Fields" if index < 6 else "Vela"
            album = "Northern Lights" if index < 6 else "Static Bloom"
            genre = "Electronic" if index < 6 else "Ambient"
            year = 2021 if index < 6 else 2019
            path = f"/music/{artist}/{album}/{index + 1:02d}.mp3"
            db.upsert_track(
                make_record(
                    path,
                    title=f"Song {index + 1}",
                    artist=artist,
                    album=album,
                    genre=genre,
                    year=year,
                    track_no=index + 1,
                )
            )
            paths.append(path)

        tracks = [db.track_by_path(path) for path in paths]
        for track in tracks:
            db.record_play(track.id, 180.0, completed=True)

        artist = db.artists()[0]
        db.set_artist_favorite(artist.id, True)

        playlist_id = db.create_playlist("Sunday slow")
        for track in tracks[:3]:
            db.add_to_playlist(playlist_id, track.id)

        self.player.queue = tracks[:5]
        self.player.current_index = 0
        self.player.position = 30.0

        view = self.make_view()
        view.reload()

        self.assertEqual(
            view.section_titles,
            [
                "Continue listening",
                "Jump back in",
                "Made for you",
                "Your playlists",
                "Recently added",
                "Favourite artists",
            ],
        )
        self.assertEqual(view.stack.get_visible_child_name(), "shelves")
        labels = labels_under(view)
        for title in view.section_titles:
            self.assertIn(title, labels)
        self.assertIn("Home", labels)
        self.assertIn("See all", labels)
        self.assertIn("Resume", labels)
        self.assertIn("Open album", labels)

    def test_reload_is_repeatable_without_duplicating_sections(self):
        db = self.library.db
        db.upsert_track(
            make_record(
                "/music/one.mp3",
                title="First Light",
                artist="Aurora Fields",
                album="Northern Lights",
                genre="Electronic",
                year=2021,
                track_no=1,
            )
        )
        track = db.tracks()[0]
        db.record_play(track.id, 180.0, completed=True)
        db.set_artist_favorite(db.artists()[0].id, True)

        view = self.make_view()
        view.reload()
        first = list(view.section_titles)
        view.reload()
        self.assertEqual(view.section_titles, first)


if __name__ == "__main__":
    unittest.main()
