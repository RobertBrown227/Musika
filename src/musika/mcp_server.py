"""MCP (Model Context Protocol) server for Musika.

Runs over stdio: one JSON-RPC message per line. Exposes the library, playlist
management and playback control as tools for agents such as OpenCode.

Enable with, for example:

    {
      "mcp": {
        "servers": {
          "musika": {
            "type": "local",
            "command": ["/home/rob/.local/bin/musika-mcp"],
            "protocol": "legacy"
          }
        }
      }
    }
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable

from . import APP_VERSION
from .api import MusicAPI, MusikaError

SERVER_NAME = "musika"
PROTOCOL_VERSION = "2025-06-18"

INSTRUCTIONS = (
    "Musika is a local music library and player. Use list_* and search_library to "
    "discover numeric IDs, then use those IDs with get_album/get_artist, playlist "
    "tools, and play. Library and playlist changes are written to the local SQLite "
    "database; a running Musika window refreshes automatically. Playback tools "
    "(play, pause, next, seek, set_volume, ...) require the desktop app to be running "
    "and return an error otherwise. Destructive actions: delete_playlist, "
    "remove_from_playlist. Ask the user before deleting playlists. show_tracks, "
    "propose_playlist and propose_playlist_update return results the app renders as "
    "lists in the chat; prefer them over describing songs in prose. Use "
    "propose_playlist_update to refine an existing playlist; the user applies the "
    "changes. show_tracks with exclude_playlist_id avoids suggesting songs a "
    "playlist already has. find_online searches YouTube for music that is not in "
    "the library and play_online streams a link in the player. get_recent_plays "
    "returns recent listens and skipped ids; call it before suggesting what to "
    "play next."
)


def _schema(properties: dict | None = None, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties or {},
        "required": required or [],
        "additionalProperties": False,
    }


def _int(description: str) -> dict:
    return {"type": "integer", "description": description}


def _ints(description: str) -> dict:
    return {"type": "array", "items": {"type": "integer"}, "description": description}


TOOLS: list[dict] = [
    {
        "name": "get_status",
        "description": "Current playback state: track, position, volume, shuffle/repeat, queue.",
        "inputSchema": _schema(),
    },
    {
        "name": "get_library_stats",
        "description": "Library totals: songs, albums, artists, duration and configured folders.",
        "inputSchema": _schema(),
    },
    {
        "name": "list_albums",
        "description": "All albums with id, title, artist, year and track count.",
        "inputSchema": _schema(),
    },
    {
        "name": "list_artists",
        "description": "All artists with id, name, album and track counts.",
        "inputSchema": _schema(),
    },
    {
        "name": "list_tracks",
        "description": "Tracks in library order. Use limit/offset to page large libraries.",
        "inputSchema": _schema(
            {
                "order": {
                    "type": "string",
                    "enum": ["title", "artist", "album", "added", "duration", "year"],
                    "description": "Sort order (default title).",
                },
                "limit": _int("Maximum number of tracks to return."),
                "offset": _int("Number of tracks to skip."),
            }
        ),
    },
    {
        "name": "get_album",
        "description": "An album and its tracks in disc/track order.",
        "inputSchema": _schema({"album_id": _int("Album id from list_albums/search.")}, ["album_id"]),
    },
    {
        "name": "get_artist",
        "description": "An artist with their albums and tracks.",
        "inputSchema": _schema({"artist_id": _int("Artist id from list_artists/search.")}, ["artist_id"]),
    },
    {
        "name": "list_genres",
        "description": "Genres with track counts.",
        "inputSchema": _schema(),
    },
    {
        "name": "search_library",
        "description": "Search songs, albums and artists by text (title, artist, album, genre).",
        "inputSchema": _schema(
            {
                "query": {"type": "string", "minLength": 1, "description": "Search text."},
                "limit": _int("Maximum results per category (default 50)."),
            },
            ["query"],
        ),
    },
    {
        "name": "get_recent_plays",
        "description": (
            "Songs played recently, newest first, with play counts, and the ids of "
            "songs skipped lately. Call this before choosing what to play next."
        ),
        "inputSchema": _schema(
            {"limit": _int("Recent plays to return (default 20, max 50).")}
        ),
    },
    {
        "name": "list_playlists",
        "description": "All playlists with id, name and track count.",
        "inputSchema": _schema(),
    },
    {
        "name": "get_playlist",
        "description": "A playlist and its tracks in order.",
        "inputSchema": _schema({"playlist_id": _int("Playlist id.")}, ["playlist_id"]),
    },
    {
        "name": "create_playlist",
        "description": "Create an empty playlist and return it.",
        "inputSchema": _schema({"name": {"type": "string", "minLength": 1}}, ["name"]),
    },
    {
        "name": "create_smart_playlist",
        "description": "Create a self-updating playlist from rules (field/op/value JSON).",
        "inputSchema": _schema(
            {
                "name": {"type": "string", "minLength": 1},
                "rules": {
                    "type": "object",
                    "description": (
                        "Rules object, e.g. {\"match\":\"all\",\"rules\":"
                        "[{\"field\":\"rating\",\"op\":\"at_least\",\"value\":4}],"
                        "\"sort\":\"title\",\"limit\":500}"
                    ),
                },
            },
            ["name", "rules"],
        ),
    },
    {
        "name": "rename_playlist",
        "description": "Rename an existing playlist.",
        "inputSchema": _schema(
            {"playlist_id": _int("Playlist id."), "name": {"type": "string", "minLength": 1}},
            ["playlist_id", "name"],
        ),
    },
    {
        "name": "delete_playlist",
        "description": "Delete a playlist (does not delete audio files). Ask the user first.",
        "inputSchema": _schema({"playlist_id": _int("Playlist id.")}, ["playlist_id"]),
    },
    {
        "name": "add_to_playlist",
        "description": "Append tracks to a playlist. Duplicates are reported, not added twice.",
        "inputSchema": _schema(
            {"playlist_id": _int("Playlist id."), "track_ids": _ints("Track ids to append.")},
            ["playlist_id", "track_ids"],
        ),
    },
    {
        "name": "remove_from_playlist",
        "description": "Remove tracks from a playlist.",
        "inputSchema": _schema(
            {"playlist_id": _int("Playlist id."), "track_ids": _ints("Track ids to remove.")},
            ["playlist_id", "track_ids"],
        ),
    },
    {
        "name": "play",
        "description": (
            "Start playback of an album, artist, playlist, single track, or explicit "
            "track id list. Requires the Musika app to be running."
        ),
        "inputSchema": _schema(
            {
                "kind": {
                    "type": "string",
                    "enum": ["album", "artist", "playlist", "track", "ids"],
                    "description": "What to play.",
                },
                "id": _int("Album/artist/playlist/track id (not used with kind=ids)."),
                "track_ids": _ints("Track ids when kind=ids."),
                "shuffle": {"type": "boolean", "description": "Start in shuffled order."},
            },
            ["kind"],
        ),
    },
    {
        "name": "pause",
        "description": "Pause playback.",
        "inputSchema": _schema(),
    },
    {
        "name": "resume",
        "description": "Resume paused playback.",
        "inputSchema": _schema(),
    },
    {
        "name": "toggle_playback",
        "description": "Toggle play/pause.",
        "inputSchema": _schema(),
    },
    {
        "name": "stop",
        "description": "Stop playback.",
        "inputSchema": _schema(),
    },
    {
        "name": "next_track",
        "description": "Skip to the next track in the queue.",
        "inputSchema": _schema(),
    },
    {
        "name": "previous_track",
        "description": "Go to the previous track (or restart the current one).",
        "inputSchema": _schema(),
    },
    {
        "name": "seek",
        "description": "Seek within the current track.",
        "inputSchema": _schema({"seconds": {"type": "number", "minimum": 0}}, ["seconds"]),
    },
    {
        "name": "set_volume",
        "description": "Set player volume between 0 and 1.",
        "inputSchema": _schema(
            {"volume": {"type": "number", "minimum": 0, "maximum": 1}}, ["volume"]
        ),
    },
    {
        "name": "set_shuffle",
        "description": "Turn shuffle on or off.",
        "inputSchema": _schema({"enabled": {"type": "boolean"}}, ["enabled"]),
    },
    {
        "name": "set_repeat",
        "description": "Set repeat mode.",
        "inputSchema": _schema(
            {"mode": {"type": "string", "enum": ["off", "all", "one"]}}, ["mode"]
        ),
    },
    {
        "name": "queue_tracks",
        "description": "Add tracks to the queue, optionally as the next items.",
        "inputSchema": _schema(
            {
                "track_ids": _ints("Track ids to queue."),
                "next_up": {"type": "boolean", "description": "Insert directly after the current track."},
            },
            ["track_ids"],
        ),
    },
    {
        "name": "clear_queue",
        "description": "Clear the play queue and stop playback.",
        "inputSchema": _schema(),
    },
    {
        "name": "scan_library",
        "description": "Scan configured music folders for new or changed files.",
        "inputSchema": _schema({"force": {"type": "boolean", "description": "Re-read every file."}}),
    },
    {
        "name": "add_music_folder",
        "description": "Add a folder to the library (does not scan it; call scan_library).",
        "inputSchema": _schema({"path": {"type": "string", "minLength": 1}}, ["path"]),
    },
    {
        "name": "find_online",
        "description": (
            "Search YouTube for music that is not in the library (an album, a song, "
            "a video). Results are shown to the user as clickable cards they can play "
            "in the app. Use this whenever the user names something the local library "
            "does not have, or asks for a YouTube playlist/album link."
        ),
        "inputSchema": _schema(
            {
                "query": {"type": "string", "minLength": 1, "description": "What to look for, e.g. 'Lil Wayne Tha Carter III'."},
                "limit": _int("Videos to return (default 5, max 15)."),
                "include_playlists": {
                    "type": "boolean",
                    "description": "Also return matching YouTube playlists/albums (default true).",
                },
            },
            ["query"],
        ),
    },
    {
        "name": "show_tracks",
        "description": (
            "Show library songs to the user as a list in the chat. Use this for any "
            "suggestion or recommendation instead of writing song names in prose. "
            "Filters: free-text query, artist, album, genre."
        ),
        "inputSchema": _schema(
            {
                "query": {"type": "string", "description": "Free-text match on title, artist, album or genre."},
                "artist": {"type": "string", "description": "Restrict to an artist name."},
                "album": {"type": "string", "description": "Restrict to an album title."},
                "genre": {"type": "string", "description": "Restrict to a genre."},
                "title": {"type": "string", "description": "Heading shown above the list."},
                "limit": _int("Maximum songs to show (default 24, max 100)."),
                "exclude_playlist_id": _int(
                    "Leave out songs already in this playlist (for suggesting additions)."
                ),
            }
        ),
    },
    {
        "name": "propose_playlist",
        "description": (
            "Offer a playlist to the user without creating it. The chat shows the "
            "track list with a Save button, so the user decides. Use this when the "
            "user asks for a playlist idea, or before saving one they might not want."
        ),
        "inputSchema": _schema(
            {
                "name": {"type": "string", "minLength": 1, "description": "Proposed playlist name."},
                "track_ids": _ints("Track ids to include, in order."),
                "description": {"type": "string", "description": "One short line about the playlist."},
            },
            ["name", "track_ids"],
        ),
    },
    {
        "name": "propose_playlist_update",
        "description": (
            "Offer changes to an existing playlist without applying them. The chat "
            "shows songs to add and remove with an Apply button, so the user decides. "
            "Use this to refine a playlist, suggest additions, or propose removals. "
            "Songs already in the playlist are ignored when adding."
        ),
        "inputSchema": _schema(
            {
                "playlist_id": _int("Playlist id from list_playlists."),
                "add_track_ids": _ints("Track ids to add, in order."),
                "remove_track_ids": _ints("Track ids already in the playlist to remove."),
                "note": {"type": "string", "description": "One short line about the change."},
            },
            ["playlist_id"],
        ),
    },
    {
        "name": "play_online",
        "description": (
            "Play a YouTube video or playlist in the Musika player. The audio is "
            "cached locally for playback but does not join the library. Requires "
            "the app to be running."
        ),
        "inputSchema": _schema(
            {"url": {"type": "string", "minLength": 1, "description": "YouTube video or playlist URL."}},
            ["url"],
        ),
    },
    {
        "name": "set_theme",
        "description": "Switch the app between system, light and dark appearance.",
        "inputSchema": _schema(
            {"theme": {"type": "string", "enum": ["system", "light", "dark"]}}, ["theme"]
        ),
    },
]


def _as_int_list(value: Any) -> list[int]:
    if not isinstance(value, list):
        raise MusikaError("track_ids must be a list of integers")
    try:
        return [int(item) for item in value]
    except (TypeError, ValueError) as exc:
        raise MusikaError("track_ids must be a list of integers") from exc


def call_tool(api: MusicAPI, name: str, args: dict) -> Any:
    if name == "get_status":
        return api.status()
    if name == "get_library_stats":
        return api.stats()
    if name == "list_albums":
        return api.albums()
    if name == "list_artists":
        return api.artists()
    if name == "list_tracks":
        return api.tracks(
            order=args.get("order", "title"),
            limit=args.get("limit"),
            offset=int(args.get("offset", 0)),
        )
    if name == "get_album":
        return api.album(int(args["album_id"]))
    if name == "get_artist":
        return api.artist(int(args["artist_id"]))
    if name == "list_genres":
        return api.genres()
    if name == "search_library":
        return api.search(str(args["query"]), int(args.get("limit", 50)))
    if name == "get_recent_plays":
        limit = args.get("limit", 20)
        return api.recent_plays(20 if limit is None else int(limit))
    if name == "list_playlists":
        return api.playlists()
    if name == "get_playlist":
        return api.playlist(int(args["playlist_id"]))
    if name == "create_playlist":
        return api.create_playlist(str(args["name"]))
    if name == "create_smart_playlist":
        return api.create_smart_playlist(str(args["name"]), args["rules"])
    if name == "rename_playlist":
        return api.rename_playlist(int(args["playlist_id"]), str(args["name"]))
    if name == "delete_playlist":
        return api.delete_playlist(int(args["playlist_id"]))
    if name == "add_to_playlist":
        return api.add_to_playlist(int(args["playlist_id"]), _as_int_list(args["track_ids"]))
    if name == "remove_from_playlist":
        return api.remove_from_playlist(int(args["playlist_id"]), _as_int_list(args["track_ids"]))
    if name == "play":
        kind = args.get("kind")
        shuffle = bool(args.get("shuffle", False))
        if kind in ("album", "artist", "playlist", "track"):
            if "id" not in args:
                raise MusikaError(f"kind={kind} requires id")
            target = int(args["id"])
            if kind == "album":
                return api.play_album(target, shuffle=shuffle)
            if kind == "artist":
                return api.play_artist(target, shuffle=shuffle)
            if kind == "playlist":
                return api.play_playlist(target, shuffle=shuffle)
            return api.play_track(target)
        if kind == "ids":
            return api.play_tracks(_as_int_list(args.get("track_ids", [])), shuffle=shuffle)
        raise MusikaError("kind must be album, artist, playlist, track or ids")
    if name == "pause":
        return api.pause()
    if name == "resume":
        return api.resume()
    if name == "toggle_playback":
        return api.toggle()
    if name == "stop":
        return api.stop()
    if name == "next_track":
        return api.next()
    if name == "previous_track":
        return api.previous()
    if name == "seek":
        return api.seek(float(args["seconds"]))
    if name == "set_volume":
        return api.set_volume(float(args["volume"]))
    if name == "set_shuffle":
        return api.set_shuffle(bool(args["enabled"]))
    if name == "set_repeat":
        return api.set_repeat(str(args["mode"]))
    if name == "queue_tracks":
        return api.enqueue(_as_int_list(args["track_ids"]), next_up=bool(args.get("next_up", False)))
    if name == "clear_queue":
        return api.clear_queue()
    if name == "scan_library":
        return api.scan(force=bool(args.get("force", False)))
    if name == "add_music_folder":
        return api.add_folder(str(args["path"]))
    if name == "set_theme":
        return api.set_theme(str(args["theme"]))
    if name == "show_tracks":
        from . import suggest

        tracks = suggest.select_tracks(
            api.db,
            query=args.get("query"),
            artist=args.get("artist"),
            album=args.get("album"),
            genre=args.get("genre"),
            limit=int(args.get("limit", 24)),
            exclude_playlist_id=args.get("exclude_playlist_id"),
        )
        if not tracks:
            raise MusikaError("Nothing in the library matched, so there is nothing to show.")
        heading = (args.get("title") or "").strip() or "Suggestions"
        return suggest.tracks_card(tracks, title=heading)
    if name == "propose_playlist":
        from . import suggest

        track_ids = _as_int_list(args["track_ids"])
        tracks = api.db.tracks_by_ids(track_ids)
        if not tracks:
            raise MusikaError("None of those track ids exist in the library.")
        order = {track_id: index for index, track_id in enumerate(track_ids)}
        tracks.sort(key=lambda track: order.get(track.id, len(order)))
        return suggest.playlist_card(
            str(args["name"]),
            tracks,
            description=str(args.get("description") or ""),
        )
    if name == "propose_playlist_update":
        from . import suggest

        playlist = api.db.playlist(int(args["playlist_id"]))
        if playlist is None:
            raise MusikaError(f"No playlist with id {args['playlist_id']}")
        add_ids = _as_int_list(args.get("add_track_ids") or [])
        remove_ids = _as_int_list(args.get("remove_track_ids") or [])
        current = set(api.db.playlist_track_ids(playlist.id))
        add_ids = [track_id for track_id in dict.fromkeys(add_ids) if track_id not in current]
        remove_ids = [track_id for track_id in dict.fromkeys(remove_ids) if track_id in current]
        if not add_ids and not remove_ids:
            raise MusikaError(
                "No changes: those songs are already in the playlist, or not in it."
            )

        def ordered(track_ids: list[int]) -> list:
            by_id = {track.id: track for track in api.db.tracks_by_ids(track_ids)}
            return [by_id[track_id] for track_id in track_ids if track_id in by_id]

        return suggest.playlist_edit_card(
            playlist.id,
            playlist.name,
            ordered(add_ids),
            ordered(remove_ids),
            note=str(args.get("note") or ""),
        )
    if name == "find_online":
        from . import stream, suggest

        items = stream.search(
            str(args["query"]),
            limit=int(args.get("limit", 5)),
            include_playlists=bool(args.get("include_playlists", True)),
            config=api.config,
        )
        if not items:
            raise MusikaError("No YouTube results for that search.")
        return suggest.links_card(str(args["query"]), items)
    if name == "play_online":
        return api.play_stream(str(args["url"]))
    raise MusikaError(f"Unknown tool: {name}")


class McpServer:
    def __init__(self, api: MusicAPI | None = None) -> None:
        self.api = api or MusicAPI()

    def handle(self, message: dict) -> dict | None:
        method = message.get("method")
        request_id = message.get("id")

        if request_id is None:
            return None  # notifications need no reply

        if method == "initialize":
            params = message.get("params") or {}
            return self._result(
                request_id,
                {
                    "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVER_NAME, "version": APP_VERSION},
                    "instructions": INSTRUCTIONS,
                },
            )
        if method == "ping":
            return self._result(request_id, {})
        if method == "tools/list":
            return self._result(request_id, {"tools": TOOLS})
        if method == "tools/call":
            params = message.get("params") or {}
            name = params.get("name", "")
            arguments = params.get("arguments") or {}
            if not isinstance(arguments, dict):
                return self._error(request_id, -32602, "arguments must be an object")
            try:
                data = call_tool(self.api, name, arguments)
                text = json.dumps(data, ensure_ascii=False)
                return self._result(
                    request_id,
                    {"content": [{"type": "text", "text": text}], "isError": False},
                )
            except MusikaError as exc:
                return self._result(
                    request_id,
                    {
                        "content": [
                            {"type": "text", "text": json.dumps({"ok": False, "error": str(exc)})}
                        ],
                        "isError": True,
                    },
                )
            except Exception as exc:
                return self._result(
                    request_id,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps(
                                    {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                                ),
                            }
                        ],
                        "isError": True,
                    },
                )
        return self._error(request_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _result(request_id: Any, result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error(request_id: Any, code: int, message: str) -> dict:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }

    def run(self) -> None:
        for raw in sys.stdin.buffer:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(message, dict):
                continue
            response = self.handle(message)
            if response is not None:
                sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                sys.stdout.flush()


def main() -> int:
    server = McpServer()
    try:
        server.run()
    except KeyboardInterrupt:
        return 0
    finally:
        server.api.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
