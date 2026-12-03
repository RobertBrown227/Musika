"""Menu construction for tracks, albums and artists (no popups)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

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
        self.edited_tracks: list[Track] = []
        self.edited_albums: list[Album] = []
        self.edited_track_lists: list[list[Track]] = []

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

    def edit_track_tags(self, track):
        self.edited_tracks.append(track)

    def edit_album_tags(self, album):
        self.edited_albums.append(album)

    def edit_tracks_tags(self, tracks):
        self.edited_track_lists.append(list(tracks))


class FakePlayer:
    def __init__(self, queue=()):
        self.queue = list(queue)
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
            text = value.get_string()
            if text is not None:
                found.append(text)
        for link in (Gio.MENU_LINK_SECTION, Gio.MENU_LINK_SUBMENU):
            child = model.get_item_link(index, link)
            if child is not None:
                found.extend(labels(child))
    return found


def submenu_labeled(model: Gio.MenuModel, label: str):
    for index in range(model.get_n_items()):
        value = model.get_item_attribute_value(
            index, Gio.MENU_ATTRIBUTE_LABEL, None
        )
        if value is not None and value.get_string() == label:
            child = model.get_item_link(index, Gio.MENU_LINK_SUBMENU)
            if child is not None:
                return child
        section = model.get_item_link(index, Gio.MENU_LINK_SECTION)
        if section is not None:
            found = submenu_labeled(section, label)
            if found is not None:
                return found
        child = model.get_item_link(index, Gio.MENU_LINK_SUBMENU)
        if child is not None:
            found = submenu_labeled(child, label)
            if found is not None:
                return found
    return None


def submenu_entries(model: Gio.MenuModel) -> list[tuple[str | None, str | None, object]]:
    """(label, action, target) for each item of a menu model."""
    entries = []
    for index in range(model.get_n_items()):
        label = model.get_item_attribute_value(
            index, Gio.MENU_ATTRIBUTE_LABEL, None
        )
        action = model.get_item_attribute_value(
            index, Gio.MENU_ATTRIBUTE_ACTION, None
        )
        target = model.get_item_attribute_value(
            index, Gio.MENU_ATTRIBUTE_TARGET, GLib.VariantType.new("i")
        )
        entries.append(
            (
                label.get_string() if label is not None else None,
                action.get_string() if action is not None else None,
                target.get_int32() if target is not None else None,
            )
        )
    return entries


PLAYLIST_LABELS = {
    "track": "Add to playlist",
    "album": "Add album to playlist",
    "artist": "Add all to playlist",
}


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

    def test_track_without_album_uses_title_for_empty_album(self):
        covers, _live = menus.find_queries_track(make_track(album=""))
        self.assertEqual(covers, "The Band Paper Boats covers")

    def test_track_falls_back_to_unknown_artist(self):
        covers, live = menus.find_queries_track(make_track(artist=None))
        self.assertEqual(covers, "Unknown Artist Night Swim covers")
        self.assertEqual(live, "Unknown Artist Night Swim live")

    def test_track_without_album_or_artist(self):
        covers, live = menus.find_queries_track(
            make_track(artist=None, artist_id=None, album=None, album_id=None)
        )
        self.assertEqual(covers, "Unknown Artist Paper Boats covers")
        self.assertEqual(live, "Unknown Artist Paper Boats live")

    def test_compilation_album_uses_various_artists(self):
        album = make_album(title="Mixed Bag", artist="Someone", is_compilation=True)
        covers, live = menus.find_queries_album(album)
        self.assertEqual(covers, "Various Artists Mixed Bag covers")
        self.assertEqual(live, "Various Artists Mixed Bag live")

    def test_non_compilation_album_uses_album_artist(self):
        covers, live = menus.find_queries_album(make_album())
        self.assertEqual(covers, "The Band Night Swim covers")
        self.assertEqual(live, "The Band Night Swim live")

    def test_album_without_artist_falls_back(self):
        covers, _live = menus.find_queries_album(make_album(artist=None))
        self.assertEqual(covers, "Unknown Artist Night Swim covers")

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

    def test_targets_are_integer_variants_in_order(self):
        playlists = [
            SimpleNamespace(id=4, name="Evening", smart=False),
            SimpleNamespace(id=5, name="Smart Mix", smart=True),
            SimpleNamespace(id=7, name="Road Trip", smart=False),
        ]
        submenu = menus.add_to_playlist_submenu(playlists)
        self.assertEqual(
            submenu_entries(submenu),
            [
                ("Evening", "ctx.add-playlist", 4),
                ("Road Trip", "ctx.add-playlist", 7),
            ],
        )
        for index in range(submenu.get_n_items()):
            target = submenu.get_item_attribute_value(
                index, Gio.MENU_ATTRIBUTE_TARGET, GLib.VariantType.new("i")
            )
            self.assertIsNotNone(target)
            self.assertEqual(target.get_type_string(), "i")

    def test_no_playlists_returns_none(self):
        self.assertIsNone(menus.add_to_playlist_submenu([]))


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
                "more-like",
                "goto-album",
                "goto-artist",
                "edit-tags",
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
            "More like this",
            "Edit metadata…",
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

    def test_track_menu_edit_metadata_for_local_track(self):
        track = make_track()
        menu, group = menus.track_menu(
            track, self.window, self.library, self.player
        )
        self.assertIn("Edit metadata…", labels(menu))
        self.assertIn("edit-tags", group.list_actions())
        group.lookup_action("edit-tags").activate(None)
        self.assertEqual(self.window.edited_tracks, [track])

    def test_track_menu_omits_edit_for_stream_track(self):
        track = make_track(stream_url="https://example.com/watch?v=1")
        menu, group = menus.track_menu(
            track, self.window, self.library, self.player
        )
        self.assertNotIn("Edit metadata…", labels(menu))
        self.assertFalse(group.has_action("edit-tags"))

    def test_track_menu_omits_edit_for_radio_track(self):
        track = make_track(radio=True)
        menu, group = menus.track_menu(
            track, self.window, self.library, self.player
        )
        self.assertNotIn("Edit metadata…", labels(menu))
        self.assertFalse(group.has_action("edit-tags"))

    def test_album_menu_edit_metadata(self):
        album = make_album()
        menu, group = menus.album_menu(
            album, self.window, self.library, self.player
        )
        self.assertIn("Edit album metadata…", labels(menu))
        self.assertIn("edit-album-tags", group.list_actions())
        group.lookup_action("edit-album-tags").activate(None)
        self.assertEqual(self.window.edited_albums, [album])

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
                "rate",
                "goto-artist",
                "edit-album-tags",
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
            "Edit album metadata…",
            "Rating",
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

    def test_artist_label_follows_passed_object_state(self):
        artist = make_artist()
        menu, _group = menus.artist_menu(
            artist, self.window, self.library, self.player
        )
        self.assertIn("Favourite", labels(menu))
        self.assertNotIn("Remove from favourites", labels(menu))

        _menu, group = menus.artist_menu(
            artist, self.window, self.library, self.player
        )
        group.lookup_action("favorite").activate(None)

        menu, _group = menus.artist_menu(
            artist, self.window, self.library, self.player
        )
        self.assertIn("Remove from favourites", labels(menu))
        self.assertNotIn("Favourite", labels(menu))

    def all_menus(self):
        return {
            "track": menus.track_menu(
                make_track(), self.window, self.library, self.player
            ),
            "album": menus.album_menu(
                make_album(), self.window, self.library, self.player
            ),
            "artist": menus.artist_menu(
                make_artist(), self.window, self.library, self.player
            ),
        }

    def test_every_menu_has_playback_playlist_and_find_families(self):
        for kind, (menu, group) in self.all_menus().items():
            with self.subTest(menu=kind):
                items = labels(menu)
                self.assertIn("Play", items)
                self.assertIn(PLAYLIST_LABELS[kind], items)
                self.assertIn("Find covers", items)
                self.assertIn("Find live versions", items)
                actions = set(group.list_actions())
                for expected in (
                    "play",
                    "enqueue",
                    "add-playlist",
                    "find-covers",
                    "find-live",
                ):
                    self.assertIn(expected, actions)

    def test_playlist_submenus_target_integer_ids_and_skip_smart(self):
        for kind, (menu, group) in self.all_menus().items():
            with self.subTest(menu=kind):
                submenu = submenu_labeled(menu, PLAYLIST_LABELS[kind])
                self.assertIsNotNone(submenu)
                self.assertEqual(
                    submenu_entries(submenu),
                    [("Evening", "ctx.add-playlist", 4)],
                )
                for index in range(submenu.get_n_items()):
                    target = submenu.get_item_attribute_value(
                        index,
                        Gio.MENU_ATTRIBUTE_TARGET,
                        GLib.VariantType.new("i"),
                    )
                    self.assertIsNotNone(target)
                    self.assertEqual(target.get_type_string(), "i")
                action = group.lookup_action("add-playlist")
                self.assertIsNotNone(action)
                self.assertTrue(
                    action.get_parameter_type().equal(
                        GLib.VariantType.new("i")
                    )
                )


class MoreLikeTests(unittest.TestCase):
    def setUp(self):
        self.db = FakeDB()
        self.library = FakeLibrary(self.db)
        self.window = FakeWindow()
        self.track = make_track()

    def build(self, queue=()):
        self.player = FakePlayer(queue)
        menu, group = menus.track_menu(
            self.track, self.window, self.library, self.player
        )
        return menu, group

    def test_more_like_label_and_action(self):
        menu, group = self.build()
        self.assertIn("More like this", labels(menu))
        self.assertIn("more-like", group.list_actions())

    def test_more_like_enqueues_next_up_and_toasts(self):
        suggestions = [
            make_track(id=10, title="Second"),
            make_track(id=11, title="Third"),
        ]
        with patch("musika.recommend.more_like", return_value=suggestions) as call:
            _menu, group = self.build(
                queue=[make_track(id=7), make_track(id=8)]
            )
            group.lookup_action("more-like").activate(None)

        self.assertEqual(self.player.enqueued, [(suggestions, True)])
        self.assertEqual(self.window.toasts, ["Queued 2 songs like this"])
        self.assertIs(call.call_args.args[1], self.track)
        self.assertEqual(call.call_args.kwargs["limit"], 10)
        self.assertEqual(set(call.call_args.kwargs["exclude_ids"]), {1, 7, 8})

    def test_more_like_without_suggestions_toasts_and_skips_queue(self):
        with patch("musika.recommend.more_like", return_value=[]) as call:
            _menu, group = self.build()
            group.lookup_action("more-like").activate(None)

        self.assertEqual(self.player.enqueued, [])
        self.assertEqual(self.window.toasts, ["No suggestions"])
        self.assertEqual(set(call.call_args.kwargs["exclude_ids"]), {1})


class SmartOnlyMenuTests(unittest.TestCase):
    def setUp(self):
        self.playlists = [
            SimpleNamespace(id=1, name="Smart One", smart=True),
            SimpleNamespace(id=2, name="Smart Two", smart=True),
        ]
        self.db = FakeDB(
            self.playlists,
            album_tracks=[make_track()],
            artist_tracks=[make_track()],
        )
        self.library = FakeLibrary(self.db)
        self.window = FakeWindow()
        self.player = FakePlayer()

    def all_menus(self):
        return {
            "track": menus.track_menu(
                make_track(), self.window, self.library, self.player
            ),
            "album": menus.album_menu(
                make_album(), self.window, self.library, self.player
            ),
            "artist": menus.artist_menu(
                make_artist(), self.window, self.library, self.player
            ),
        }

    def test_smart_only_library_has_no_playlist_submenu(self):
        for kind, (menu, _group) in self.all_menus().items():
            with self.subTest(menu=kind):
                items = labels(menu)
                self.assertNotIn(PLAYLIST_LABELS[kind], items)
                self.assertIsNone(submenu_labeled(menu, PLAYLIST_LABELS[kind]))

    def test_smart_only_library_keeps_playback_and_find(self):
        for kind, (menu, _group) in self.all_menus().items():
            with self.subTest(menu=kind):
                items = labels(menu)
                self.assertIn("Play", items)
                self.assertIn("Find covers", items)
                self.assertIn("Find live versions", items)


if __name__ == "__main__":
    unittest.main()
