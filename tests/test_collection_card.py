"""CollectionCard construction, update, activation and menu actions."""

from __future__ import annotations

import unittest

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

from musika.covers import CoverStore
from musika.models import Track
from musika.widgets.collection_card import CollectionCard


class FakePlayer:
    def __init__(self) -> None:
        self.enqueued: list[list[Track]] = []

    def connect(self, *_args) -> None:
        pass

    @property
    def current(self):
        return None

    def enqueue(self, tracks) -> None:
        self.enqueued.append(list(tracks))


class FakeConfig:
    music_dirs = ["/music"]


class FakeDB:
    def __init__(self) -> None:
        self.playlists_created: list[str] = []
        self.added: list[tuple[int, int]] = []
        self._next_id = 1

    def playlists(self):
        return []

    def create_playlist(self, name: str) -> int:
        self.playlists_created.append(name)
        playlist_id = self._next_id
        self._next_id += 1
        return playlist_id

    def add_to_playlist(self, playlist_id: int, track_id: int) -> bool:
        self.added.append((playlist_id, track_id))
        return True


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
        self.played: list[list[Track]] = []
        self.toasts: list[str] = []
        self.refreshed = 0

    def play_tracks(self, tracks, index: int = 0) -> None:
        self.played.append(list(tracks))

    def toast(self, message: str) -> None:
        self.toasts.append(message)

    def refresh_playlists(self) -> None:
        self.refreshed += 1


def track(track_id: int, title: str = "Song") -> Track:
    return Track(id=track_id, path=f"/music/{track_id}.flac", title=title)


def menu_actions(card: CollectionCard) -> list[str]:
    menu, _group = card._build_menu()
    actions: list[str] = []
    for index in range(menu.get_n_items()):
        value = menu.get_item_attribute_value(index, "action", None)
        actions.append(value.get_string())
    return actions


class CollectionCardTest(unittest.TestCase):
    def make(self, **kwargs) -> CollectionCard:
        options = {
            "size": 168,
            "tracks": (),
            "saveable": False,
        }
        options.update(kwargs)
        return CollectionCard(
            options.pop("title", "Made for you"),
            options.pop("subtitle", "On repeat"),
            options.pop("covers", FakeLibrary().covers),
            options.pop("art_paths", ()),
            options.pop("on_activate", lambda: None),
            **options,
        )

    def child_count(self, card: CollectionCard) -> int:
        count = 0
        child = card.mosaic.get_first_child()
        while child is not None:
            count += 1
            child = child.get_next_sibling()
        return count

    def test_single_art_path_gets_one_cover(self):
        card = self.make(art_paths=["/art/one.jpg"])
        self.assertEqual(card.art_paths, ("/art/one.jpg",))
        self.assertEqual(self.child_count(card), 1)
        self.assertTrue(card.has_css_class("collection-card"))

    def test_four_art_paths_build_a_mosaic(self):
        paths = [f"/art/{i}.jpg" for i in range(4)]
        card = self.make(art_paths=paths)
        self.assertEqual(card.art_paths, tuple(paths))
        self.assertEqual(self.child_count(card), 4)

    def test_no_art_shows_the_placeholder(self):
        card = self.make(art_paths=[])
        self.assertEqual(self.child_count(card), 1)
        self.assertEqual(card.art_paths, ())

    def test_there_is_no_rating_or_favourite_control(self):
        card = self.make()
        self.assertIsNone(card.actions.rating)
        self.assertIsNone(card.actions.favorite)

    def test_update_refreshes_labels_and_art(self):
        card = self.make(art_paths=["/art/one.jpg"], tracks=(track(1),))
        card.update("Sunday slow", "3 songs", ["/art/a.jpg", "/art/b.jpg"], (track(2),))
        self.assertEqual(card.title.get_label(), "Sunday slow")
        self.assertEqual(card.subtitle.get_label(), "3 songs")
        self.assertEqual(card.art_paths, ("/art/a.jpg", "/art/b.jpg"))
        self.assertEqual(self.child_count(card), 2)
        self.assertEqual([t.id for t in card._tracks], [2])

    def test_activate_calls_the_callback(self):
        seen: list[str] = []
        card = self.make(on_activate=lambda: seen.append("open"))
        card._activate()
        self.assertEqual(seen, ["open"])

    def test_keyboard_return_activates(self):
        seen: list[str] = []
        card = self.make(on_activate=lambda: seen.append("open"))
        self.assertTrue(card.get_focusable())
        self.assertTrue(card._on_key_pressed(None, Gdk.KEY_Return, 0, 0))
        self.assertTrue(card._on_key_pressed(None, Gdk.KEY_space, 0, 0))
        self.assertEqual(seen, ["open", "open"])

    def test_click_on_a_button_does_not_activate(self):
        seen: list[str] = []
        card = self.make(on_activate=lambda: seen.append("open"))
        card.pick = lambda *_args: card.play_button
        card._on_clicked(None, 1, 10, 10)
        self.assertEqual(seen, [])
        card.pick = lambda *_args: card
        card._on_clicked(None, 1, 10, 10)
        self.assertEqual(seen, ["open"])

    def test_without_a_window_the_menu_is_hidden(self):
        card = self.make()
        self.assertFalse(card.actions.get_visible())
        self.assertIsNone(card._build_menu())
        self.assertFalse(card._present_menu())

    def test_menu_offers_play_and_queue(self):
        card = self.make(window=FakeWindow(), tracks=(track(1), track(2)))
        self.assertTrue(card.actions.get_visible())
        self.assertEqual(menu_actions(card), ["ctx.play", "ctx.queue"])

    def test_save_as_playlist_only_when_saveable(self):
        plain = self.make(window=FakeWindow(), tracks=(track(1),))
        self.assertNotIn("ctx.save-playlist", menu_actions(plain))

        card = self.make(window=FakeWindow(), tracks=(track(1),), saveable=True)
        self.assertTrue(card.saveable)
        self.assertIn("ctx.save-playlist", menu_actions(card))

    def test_menu_actions_write_through(self):
        window = FakeWindow()
        tracks = (track(1), track(2))
        card = self.make(
            window=window, tracks=tracks, saveable=True, title="On repeat"
        )
        _menu, group = card._build_menu()

        group.activate_action("play", None)
        self.assertEqual([[t.id for t in batch] for batch in window.played], [[1, 2]])

        group.activate_action("queue", None)
        self.assertEqual([t.id for t in window.player.enqueued[0]], [1, 2])

        group.activate_action("save-playlist", None)
        self.assertEqual(window.library.db.playlists_created, ["On repeat"])
        self.assertEqual(window.library.db.added, [(1, 1), (1, 2)])
        self.assertEqual(window.refreshed, 1)
        self.assertEqual(len(window.toasts), 1)

    def test_empty_tracks_disables_play_and_queue(self):
        window = FakeWindow()
        card = self.make(window=window)
        _menu, group = card._build_menu()
        group.activate_action("play", None)
        group.activate_action("queue", None)
        self.assertEqual(window.played, [])
        self.assertEqual(window.player.enqueued, [])


if __name__ == "__main__":
    unittest.main()
