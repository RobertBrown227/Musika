"""Tests for assistant cards and YouTube streaming helpers (no network)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musika import suggest
from musika.api import MusicAPI
from musika.assistant import parse_card, tool_label
from musika.config import Config
from musika.db import Database
from musika.mcp_server import TOOLS, call_tool
from musika.stream import StreamError, _duration_text, _video_item, prepare, tracks_for


def record(path: str, **overrides) -> dict:
    values = {
        "path": path,
        "title": Path(path).stem,
        "artist": "Aurora Fields",
        "albumartist": "Aurora Fields",
        "album": "Northern Lights",
        "track_no": 1,
        "disc_no": 1,
        "genre": "Electronic",
        "year": 2021,
        "duration": 180.0,
        "bitrate": 320000,
        "samplerate": 44100,
        "channels": 2,
        "size": 1000,
        "mtime": 10.0,
        "art_path": None,
    }
    values.update(overrides)
    return values


def _label_texts(widget) -> list[str]:
    """Every label string under a widget, for headless widget assertions."""
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gtk

    texts: list[str] = []

    def walk(node) -> None:
        if isinstance(node, Gtk.Label):
            texts.append(node.get_text())
        child = node.get_first_child()
        while child is not None:
            walk(child)
            child = child.get_next_sibling()

    walk(widget)
    return texts


class CardTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        config = Config(root / "config.json")
        db = Database(root / "library.db")
        db.upsert_track(record("/music/01 First Light.mp3", title="First Light"))
        db.upsert_track(
            record("/music/02 Polaris.mp3", title="Polaris", track_no=2, duration=200.0)
        )
        db.upsert_track(
            record(
                "/music/03 Drift.mp3",
                title="Drift",
                album="Static Bloom",
                artist="Vela",
                albumartist="Vela",
                genre="Ambient",
                year=2023,
            )
        )
        self.api = MusicAPI(config, db)
        self.db = db

    def tearDown(self) -> None:
        self.api.close()
        self.tmp.cleanup()

    def test_tracks_card_from_query(self):
        card = call_tool(self.api, "show_tracks", {"query": "Polaris", "limit": 5})
        self.assertEqual(card["card"], "tracks")
        self.assertEqual([item["title"] for item in card["items"]], ["Polaris"])
        self.assertEqual(len(card["track_ids"]), 1)
        self.assertIn("1 songs", card["subtitle"])

    def test_tracks_card_from_genre(self):
        card = call_tool(self.api, "show_tracks", {"genre": "Ambient"})
        self.assertEqual([item["title"] for item in card["items"]], ["Drift"])

    def test_tracks_card_falls_back_to_library(self):
        card = call_tool(self.api, "show_tracks", {"query": "nothing matches this"})
        self.assertEqual(len(card["items"]), 3)

    def test_propose_playlist_without_tracks_raises(self):
        from musika.api import MusikaError

        with self.assertRaises(MusikaError):
            call_tool(self.api, "propose_playlist", {"name": "Empty", "track_ids": []})

    def test_propose_playlist_keeps_order_and_saves_nothing(self):
        ids = [track.id for track in self.db.tracks("title")]
        card = call_tool(
            self.api,
            "propose_playlist",
            {"name": "Calm", "track_ids": list(reversed(ids)), "description": "slow"},
        )
        self.assertEqual(card["card"], "playlist")
        self.assertEqual(card["track_ids"], list(reversed(ids)))
        self.assertEqual(card["name"], "Calm")
        self.assertFalse(card["saved"])
        self.assertEqual(len(self.db.playlists()), 0)

    def test_propose_playlist_rejects_unknown_ids(self):
        from musika.api import MusikaError

        with self.assertRaises(MusikaError):
            call_tool(self.api, "propose_playlist", {"name": "Nope", "track_ids": [99999]})

    def test_playlist_edit_card_shows_changes_without_applying(self):
        tracks = self.db.tracks("title")
        playlist_id = self.db.create_playlist("Mix")
        self.db.add_to_playlist(playlist_id, tracks[0].id)
        card = call_tool(
            self.api,
            "propose_playlist_update",
            {
                "playlist_id": playlist_id,
                "add_track_ids": [tracks[1].id],
                "remove_track_ids": [tracks[0].id],
                "note": "swap the opener",
            },
        )
        self.assertEqual(card["card"], "playlist_edit")
        self.assertEqual(card["playlist_id"], playlist_id)
        self.assertEqual(card["name"], "Mix")
        self.assertEqual([item["id"] for item in card["additions"]], [tracks[1].id])
        self.assertEqual([item["id"] for item in card["removals"]], [tracks[0].id])
        self.assertEqual(card["note"], "swap the opener")
        self.assertEqual(self.db.playlist_track_ids(playlist_id), [tracks[0].id])

    def test_playlist_edit_ignores_duplicates_and_non_members(self):
        tracks = self.db.tracks("title")
        playlist_id = self.db.create_playlist("Mix")
        self.db.add_to_playlist(playlist_id, tracks[0].id)
        card = call_tool(
            self.api,
            "propose_playlist_update",
            {
                "playlist_id": playlist_id,
                "add_track_ids": [tracks[0].id, tracks[1].id],
                "remove_track_ids": [tracks[2].id],
            },
        )
        self.assertEqual([item["id"] for item in card["additions"]], [tracks[1].id])
        self.assertEqual(card["removals"], [])

    def test_playlist_edit_rejects_no_op(self):
        from musika.api import MusikaError

        tracks = self.db.tracks("title")
        playlist_id = self.db.create_playlist("Mix")
        self.db.add_to_playlist(playlist_id, tracks[0].id)
        with self.assertRaises(MusikaError):
            call_tool(
                self.api,
                "propose_playlist_update",
                {
                    "playlist_id": playlist_id,
                    "add_track_ids": [tracks[0].id],
                    "remove_track_ids": [tracks[1].id],
                },
            )

    def test_show_tracks_excludes_playlist_songs(self):
        tracks = self.db.tracks("title")
        playlist_id = self.db.create_playlist("Mix")
        self.db.add_to_playlist(playlist_id, tracks[0].id)
        card = call_tool(
            self.api,
            "show_tracks",
            {
                "artist": "Aurora Fields",
                "exclude_playlist_id": playlist_id,
            },
        )
        shown = {item["id"] for item in card["items"]}
        self.assertNotIn(tracks[0].id, shown)
        self.assertIn(tracks[1].id, shown)

    def test_links_card_shape(self):
        items = [
            {
                "kind": "video",
                "title": "A song",
                "channel": "Someone",
                "duration_text": "3:20",
                "views_text": "1.2M views",
                "url": "https://youtu.be/abc",
                "thumbnail": "https://i.ytimg.com/vi/abc/hq.jpg",
            }
        ]
        card = suggest.links_card("a song", items)
        self.assertEqual(card["card"], "links")
        self.assertEqual(len(card["items"]), 1)
        self.assertIn("1 results", card["subtitle"])

    def test_find_online_uses_stream_search(self):
        items = [
            {
                "kind": "playlist",
                "title": "Tha Carter III",
                "channel": "Lil Wayne",
                "duration_text": "",
                "views_text": "",
                "url": "https://www.youtube.com/playlist?list=PL1",
                "thumbnail": "",
            }
        ]
        with mock.patch("musika.stream.search", return_value=items) as search:
            card = call_tool(self.api, "find_online", {"query": "lil wayne carter 3"})
        search.assert_called_once()
        self.assertEqual(card["card"], "links")
        self.assertEqual(card["items"][0]["kind"], "playlist")

    def test_play_online_calls_api(self):
        with mock.patch.object(self.api, "play_stream", return_value={"streaming": True}) as play:
            call_tool(self.api, "play_online", {"url": "https://youtu.be/abc"})
        play.assert_called_once_with("https://youtu.be/abc")

    def test_tool_list_includes_cards(self):
        names = {tool["name"] for tool in TOOLS}
        for name in (
            "show_tracks",
            "propose_playlist",
            "propose_playlist_update",
            "find_online",
            "play_online",
            "get_recent_plays",
        ):
            self.assertIn(name, names)

    def test_recent_plays_tool_schema_and_dispatch(self):
        tool = next(t for t in TOOLS if t["name"] == "get_recent_plays")
        self.assertEqual(tool["inputSchema"]["type"], "object")
        self.assertIn("limit", tool["inputSchema"]["properties"])

        fake = mock.Mock()
        fake.recent_plays.return_value = {"tracks": [], "skipped": []}
        self.assertEqual(call_tool(fake, "get_recent_plays", {}), {"tracks": [], "skipped": []})
        fake.recent_plays.assert_called_with(20)
        call_tool(fake, "get_recent_plays", {"limit": 7})
        fake.recent_plays.assert_called_with(7)

    def test_queue_label_says_queue_all(self):
        from musika.widgets.assistant_cards import TracksCard

        window = mock.Mock()
        card = TracksCard(window, self.api, {"track_ids": [t.id for t in self.db.tracks("title")]})
        labels = _label_texts(card)
        self.assertIn("Queue all", labels)
        self.assertNotIn("Queue", labels)


class ParseCardTest(unittest.TestCase):
    def test_parses_card_payload(self):
        payload = {"card": "tracks", "items": []}
        self.assertEqual(parse_card(json.dumps(payload)), payload)

    def test_ignores_plain_lists(self):
        self.assertIsNone(parse_card('[{"id": 1}]'))

    def test_ignores_invalid_json(self):
        self.assertIsNone(parse_card('{"card": "tracks"'))
        self.assertIsNone(parse_card(None))

    def test_tool_labels(self):
        self.assertEqual(tool_label("musika_find_online"), "Searching YouTube")
        self.assertEqual(
            tool_label("musika_propose_playlist_update"), "Refining the playlist"
        )
        self.assertEqual(tool_label("something_else"), "Working")


class StreamHelpersTest(unittest.TestCase):
    def test_duration_text(self):
        self.assertEqual(_duration_text(200), "3:20")
        self.assertEqual(_duration_text(3725), "1:02:05")
        self.assertEqual(_duration_text(None), "")

    def test_video_item(self):
        item = _video_item(
            {
                "id": "abc123",
                "title": "Song",
                "uploader": "Artist",
                "duration": 61,
                "view_count": 2_400_000,
                "thumbnails": [{"url": "https://i.ytimg.com/1.jpg", "height": 202}],
            }
        )
        self.assertEqual(item["kind"], "video")
        self.assertEqual(item["url"], "https://www.youtube.com/watch?v=abc123")
        self.assertEqual(item["duration_text"], "1:01")
        self.assertEqual(item["views_text"], "2.4M views")
        self.assertEqual(item["thumbnail"], "https://i.ytimg.com/1.jpg")

    def test_tracks_for_playlist_does_not_resolve_entries(self):
        payload = {
            "uploader": "Lil Wayne",
            "title": "Tha Carter III",
            "entries": [
                {"url": "https://www.youtube.com/watch?v=one", "title": "3 Peat", "duration": 210},
                {"url": "https://www.youtube.com/watch?v=two", "title": "Mr. Carter", "duration": 317},
            ],
        }
        with mock.patch("musika.stream._binary", return_value="/usr/bin/yt-dlp"), mock.patch(
            "musika.stream._dump", return_value=payload
        ), mock.patch("musika.stream.metadata") as meta:
            tracks = tracks_for("https://www.youtube.com/playlist?list=PL1")
        meta.assert_not_called()
        self.assertEqual([t.title for t in tracks], ["3 Peat", "Mr. Carter"])
        self.assertTrue(all(t.stream_url.startswith("https://www.youtube.com/watch") for t in tracks))
        self.assertTrue(all(t.is_stream for t in tracks))

    def test_prepare_reuses_cached_audio(self):
        info = {
            "id": "abc123",
            "webpage_url": "https://www.youtube.com/watch?v=abc123",
            "title": "Song",
            "artist": "Artist",
            "duration": 61.0,
            "thumbnail": "",
        }
        with mock.patch("musika.stream.metadata", return_value=info), mock.patch(
            "musika.stream._cached_file", return_value=Path("/cache/abc123.m4a")
        ), mock.patch("musika.stream._run") as run, mock.patch(
            "musika.stream._prune_cache"
        ):
            result = prepare("https://www.youtube.com/watch?v=abc123")
        run.assert_not_called()
        self.assertEqual(result["path"], "/cache/abc123.m4a")
        self.assertEqual(result["title"], "Song")

    def test_tracks_for_requires_url(self):
        with self.assertRaises(StreamError):
            tracks_for("")

    def test_cached_file_ignores_thumbnails(self):
        """A downloaded cover next to the audio must never be picked as audio."""
        from musika import stream as stream_module

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "abc123.jpg").write_bytes(b"\xff\xd8not-audio")
        with mock.patch("musika.stream.cache_root", return_value=root):
            self.assertIsNone(stream_module._cached_file("abc123"))
            (root / "abc123.m4a").write_bytes(b"audio")
            self.assertEqual(stream_module._cached_file("abc123"), root / "abc123.m4a")


if __name__ == "__main__":
    unittest.main()
