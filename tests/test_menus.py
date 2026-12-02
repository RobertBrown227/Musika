"""Menu construction for tracks, albums and artists (no popups)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib

from musika.models import Album, Artist, Track
from musika.widgets import menus


class FakeDB:
    def __init__(self, playlists=(), album_tracks=(), artist_tracks=()):
        self._playlists = list(playlists)
        self._album_tracks = list(album_tracks)
        self._artist_tracks = list(artist_tracks)
        self.added: list[tuple[int, int]] = []
        self.artist_favourites: list[tuple[int, bool]] = []

    def playlists(self):
        return self._playlists

    def album_tracks(self, album_id):
        return self._album_tracks

    def artist_tracks(self, artist_id):
        return self._artist_tracks

    def add_to_playlist(self, playlist_id, track_id):
        self.added.append((playlist_id, track_id))
        return True

    def set_artist_favorite(self, artist_id, favorite):
        self.artist_favourites.append((artist_id, favorite))


class FakeLibrary:
    def __init__(self, db):
        self.db = db


class FakeWindow:
    def __init__(self):
        self.toasts: list[str] = []
        self.played: list[tuple] = []
        self.shuffled: list[tuple] = []
        self.opened_albums: list[int] = []
        self.opened_artists: list[int] = []
        self.playlist_refreshes = 0
        self.favourite_invalidations = 0

    def toast(self, message):
        self.toasts.append(message)

    def play_tracks(self, tracks, index=0):
        self.played.append((list(tracks), index))

    def play_shuffled(self, tracks):
        self.shuffled.append(list(tracks))

    def open_album(self, album_id, focus_track=None):
        self.opened_albums.append(album_id)

    def open_artist(self, artist_id):
        self.opened_artists.append(artist_id)

    def refresh_playlists(self):
        self.playlist_refreshes += 1

    def invalidate_favourites(self):
        self.favourite_invalidations += 1


class FakePlayer:
    def __init__(self):
        self.enqueued: list[tuple] = []

    def enqueue(self, tracks, next_up=False):
        self.enqueued.append((list(tracks), next_up))


def labels(model: Gio.MenuModel) -> list[str]:
    found = []
    for index in range(model.get_n_items()):
        value = model.get_item_attribute_value(
            index, Gio.MENU_ATTRIBUTE_LABEL, None
        )
        if value is not None:
            found.append(value.get_string())
        for link in (Gio.MENU_LINK_SECTION, Gio.MENU_LINK_SUBMENU):
            child = model.get_item_link(index, link)
            if child is not None:
                found.extend(labels(child))
    return found


def make_track(**overrides) -> Track:
    data = dict(
        id=1,
        path="/music/a.flac",
        title="Paper Boats",
        artist="The Band",
        artist_id=2,
        album="Night Swim",
        album_id=3,
    )
    data.update(overrides)
    return Track(**data)


def make_album(**overrides) -> Album:
    data = dict(id=3, title="Night Swim", artist="The Band", artist_id=2)
    data.update(overrides)
    return Album(**data)


def make_artist(**overrides) -> Artist:
    data = dict(id=2, name="The Band")
    data.update(overrides)
    return Artist(**data)


class FindQueryTests(unittest.TestCase):
    def test_track_uses_album_when_present(self):
        covers, live = menus.find_queries_track(make_track())
        self.assertEqual(covers, "The Band Night Swim covers")
        self.assertEqual(live, "The Band Night Swim live")

    def test_track_falls_back_to_title(self):
        covers, live = menus.find_queries_track(make_track(album=None, album_id=None))
        self.assertEqual(covers, "The Band Paper Boats covers")
        self.assertEqual(live, "The Band Paper Boats live")

    def test_compilation_album_uses_various_artists(self):
        album = make_album(title="Mixed Bag", artist="Someone", is_compilation=True)
        covers, live = menus.find_queries_album(album)
        self.assertEqual(covers, "Various Artists Mixed Bag covers")
        self.assertEqual(live, "Various Artists Mixed Bag live")

    def test_artist_uses_name(self):
        covers, live = menus.find_queries_artist(make_artist())
        self.assertEqual(covers, "The Band covers")
        self.assertEqual(live, "The Band live")


class PlaylistSubmenuTests(unittest.TestCase):
    def test_only_smart_playlists_returns_none(self):
        playlists = [
            SimpleNamespace(id=1, name="Smart One", smart=True),
            SimpleNamespace(id=2, name="Smart Two", smart=True),
        ]
        self.assertIsNone(menus.add_to_playlist_submenu(playlists))

    def test_mixed_playlists_omit_smart_entries(self):
        playlists = [
            SimpleNamespace(id=1, name="Smart One", smart=True),
            SimpleNamespace(id=2, name="Evening", smart=False),
        ]
        submenu = menus.add_to_playlist_submenu(playlists)
        self.assertIsNotNone(submenu)
        self.assertEqual(submenu.get_n_items(), 1)
        item = submenu.get_item_attribute_value(
            0, Gio.MENU_ATTRIBUTE_LABEL, None
        )
        self.assertEqual(item.get_string(), "Evening")
        target = submenu.get_item_attribute_value(
            0, Gio.MENU_ATTRIBUTE_TARGET, GLib.VariantType.new("i")
        )
        self.assertEqual(target.get_int32(), 2)
        action = submenu.get_item_attribute_value(
            0, Gio.MENU_ATTRIBUTE_ACTION, None
        )
        self.assertEqual(action.get_string(), "ctx.add-playlist")


class MenuContentsTests(unittest.TestCase):
    def setUp(self):
        self.playlists = [
            SimpleNamespace(id=4, name="Evening", smart=False),
            SimpleNamespace(id=5, name="Smart Mix", smart=True),
        ]
        self.db = FakeDB(self.playlists, album_tracks=[make_track()], artist_tracks=[make_track()])
        self.library = FakeLibrary(self.db)
        self.window = FakeWindow()
        self.player = FakePlayer()

    def test_track_menu(self):
        menu, group = menus.track_menu(
            make_track(), self.window, self.library, self.player
        )
        self.assertEqual(
            set(group.list_actions()),
            {
                "play",
                "play-next",
                "enqueue",
                "add-playlist",
                "find-covers",
                "find-live",
                "goto-album",
                "goto-artist",
            },
        )
        items = labels(menu)
        for expected in (
            "Play",
            "Play next",
            "Add to queue",
            "Add to playlist",
            "Find covers",
            "Find live versions",
            "Go to album",
            "Go to artist",
        ):
            self.assertIn(expected, items)

    def test_track_menu_omits_missing_goto(self):
        menu, group = menus.track_menu(
            make_track(album_id=None, artist_id=None),
            self.window,
            self.library,
            self.player,
        )
        self.assertNotIn("goto-album", group.list_actions())
        self.assertNotIn("goto-artist", group.list_actions())
        self.assertNotIn("Go to album", labels(menu))

    def test_album_menu(self):
        menu, group = menus.album_menu(
            make_album(), self.window, self.library, self.player
        )
        self.assertEqual(
            set(group.list_actions()),
            {
                "play",
                "shuffle",
                "enqueue",
                "add-playlist",
                "find-covers",
                "find-live",
                "goto-artist",
            },
        )
        items = labels(menu)
        for expected in (
            "Play",
            "Shuffle",
            "Add to queue",
            "Add album to playlist",
            "Find covers",
            "Find live versions",
            "Go to artist",
        ):
            self.assertIn(expected, items)

    def test_artist_menu(self):
        menu, group = menus.artist_menu(
            make_artist(), self.window, self.library, self.player
        )
        self.assertEqual(
            set(group.list_actions()),
            {
                "play",
                "shuffle",
                "enqueue",
                "add-playlist",
                "find-covers",
                "find-live",
                "favorite",
            },
        )
        items = labels(menu)
        for expected in (
            "Play",
            "Shuffle",
            "Add all to queue",
            "Add all to playlist",
            "Find covers",
            "Find live versions",
            "Favourite",
        ):
            self.assertIn(expected, items)

    def test_artist_menu_label_when_favourite(self):
        artist = make_artist()
        artist.favorite = True
        menu, _group = menus.artist_menu(
            artist, self.window, self.library, self.player
        )
        self.assertIn("Remove from favourites", labels(menu))

    def test_track_play_uses_callback(self):
        played = []
        _menu, group = menus.track_menu(
            make_track(),
            self.window,
            self.library,
            self.player,
            play_callback=played.append,
        )
        group.lookup_action("play").activate(None)
        self.assertEqual([track.id for track in played], [1])
        self.assertEqual(self.window.played, [])

    def test_track_play_defaults_to_single_track(self):
        _menu, group = menus.track_menu(
            make_track(), self.window, self.library, self.player
        )
        group.lookup_action("play").activate(None)
        self.assertEqual(len(self.window.played), 1)
        tracks, index = self.window.played[0]
        self.assertEqual([track.id for track in tracks], [1])
        self.assertEqual(index, 0)

    def test_album_play_and_shuffle_load_all_tracks(self):
        _menu, group = menus.album_menu(
            make_album(), self.window, self.library, self.player
        )
        group.lookup_action("play").activate(None)
        group.lookup_action("shuffle").activate(None)
        self.assertEqual(len(self.window.played), 1)
        self.assertEqual(len(self.window.shuffled), 1)

    def test_artist_favourite_action(self):
        artist = make_artist()
        _menu, group = menus.artist_menu(
            artist, self.window, self.library, self.player
        )
        group.lookup_action("favorite").activate(None)
        self.assertEqual(self.db.artist_favourites, [(2, True)])
        self.assertTrue(artist.favorite)
        self.assertEqual(self.window.favourite_invalidations, 1)


if __name__ == "__main__":
    unittest.main()
