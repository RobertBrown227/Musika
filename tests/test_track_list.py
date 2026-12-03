"""TrackList construction for non-selectable lists (album and artist pages)."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gio", "2.0")
from gi.repository import Gio, Gtk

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
    def __init__(self) -> None:
        self.edited_track_lists: list[list[Track]] = []

    def toast(self, _message: str) -> None:
        pass

    def edit_tracks_tags(self, tracks) -> None:
        self.edited_track_lists.append(list(tracks))


class RecordingMenu:
    """Minimal stand-in for Gio.Menu that records appended sections."""

    def __init__(self) -> None:
        self.sections: list[list[str]] = []

    def append_section(self, _label, section) -> None:
        self.sections.append(
            [
                section.get_item_attribute_value(
                    i, Gio.MENU_ATTRIBUTE_LABEL, None
                ).get_string()
                for i in range(section.get_n_items())
            ]
        )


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

    def test_plain_list_can_empty_then_refill(self):
        listing = TrackList(FakeWindow(), FakeLibrary(), FakePlayer())
        listing.set_tracks([])
        listing.set_tracks([Track(id=1, path="/music/a.mp3", title="A")])
        self.assertEqual([track.id for track in listing.tracks()], [1])

    def test_selectable_list_has_a_selection_bar(self):
        listing = TrackList(
            FakeWindow(), FakeLibrary(), FakePlayer(), selectable=True
        )
        listing.set_tracks([Track(id=1, path="/music/a.mp3", title="A")])
        self.assertTrue(hasattr(listing, "_selection_bar"))

    def test_augment_menu_adds_playlist_entries(self):
        listing = TrackList(
            FakeWindow(), FakeLibrary(), FakePlayer(), playlist_id=7
        )
        listing.set_tracks(
            [
                Track(id=1, path="/music/a.mp3", title="A"),
                Track(id=2, path="/music/b.mp3", title="B"),
            ]
        )
        track = listing.tracks()[0]
        menu = RecordingMenu()
        group = Gio.SimpleActionGroup()

        listing._augment_menu(menu, group, track)
        self.assertEqual(
            menu.sections,
            [["Remove from this playlist", "Move up", "Move down"]],
        )
        for name in ("play-selected", "remove-selected", "remove", "move-up", "move-down"):
            self.assertTrue(group.has_action(name), name)

        listing._checked = {1, 2}
        menu = RecordingMenu()
        listing._augment_menu(menu, group, track)
        self.assertEqual(
            menu.sections,
            [["Play 2 selected", "Remove 2 selected", "Move up", "Move down"]],
        )

    def test_augment_menu_ignores_plain_lists(self):
        listing = TrackList(FakeWindow(), FakeLibrary(), FakePlayer())
        menu = RecordingMenu()
        group = Gio.SimpleActionGroup()
        listing._augment_menu(
            menu, group, Track(id=1, path="/music/a.mp3", title="A")
        )
        self.assertEqual(menu.sections, [])
        self.assertFalse(group.has_action("remove"))

    def test_selection_bar_has_edit_tags_button(self):
        listing = TrackList(
            FakeWindow(), FakeLibrary(), FakePlayer(), selectable=True
        )
        listing.set_tracks([Track(id=1, path="/music/a.mp3", title="A")])
        self.assertEqual(listing._edit_button.get_label(), "Edit tags…")
        self.assertFalse(listing._edit_button.get_sensitive())

    def test_edit_tags_enabled_and_calls_window_for_local_selection(self):
        window = FakeWindow()
        listing = TrackList(window, FakeLibrary(), FakePlayer(), selectable=True)
        listing.set_tracks(
            [
                Track(id=1, path="/music/a.mp3", title="A"),
                Track(id=2, path="/music/b.mp3", title="B"),
            ]
        )
        listing._on_check_toggled(SimpleNamespace(playlist_index=0), True)
        listing._on_check_toggled(SimpleNamespace(playlist_index=1), True)
        self.assertTrue(listing._edit_button.get_sensitive())

        listing._edit_button.emit("clicked")
        self.assertEqual(
            [[track.id for track in tracks] for tracks in window.edited_track_lists],
            [[1, 2]],
        )

    def test_edit_tags_disabled_when_selection_has_stream_or_radio(self):
        window = FakeWindow()
        listing = TrackList(window, FakeLibrary(), FakePlayer(), selectable=True)
        listing.set_tracks(
            [
                Track(id=1, path="/music/a.mp3", title="A"),
                Track(
                    id=2,
                    path="https://example.com/watch?v=1",
                    title="Stream",
                    stream_url="https://example.com/watch?v=1",
                ),
                Track(
                    id=3,
                    path="https://example.com/radio",
                    title="Radio",
                    stream_url="https://example.com/radio",
                    radio=True,
                ),
            ]
        )
        listing._on_check_toggled(SimpleNamespace(playlist_index=0), True)
        listing._on_check_toggled(SimpleNamespace(playlist_index=1), True)
        self.assertFalse(listing._edit_button.get_sensitive())
        self.assertEqual(
            listing._edit_button.get_tooltip_text(),
            "Only local files can be edited",
        )
        listing._edit_button.emit("clicked")
        self.assertEqual(window.edited_track_lists, [])

        listing._on_check_toggled(SimpleNamespace(playlist_index=1), False)
        listing._on_check_toggled(SimpleNamespace(playlist_index=2), True)
        self.assertFalse(listing._edit_button.get_sensitive())
        listing._edit_button.emit("clicked")
        self.assertEqual(window.edited_track_lists, [])


if __name__ == "__main__":
    unittest.main()
