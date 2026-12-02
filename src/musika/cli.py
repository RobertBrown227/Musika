"""`musika-cli`: JSON-first command line access to the Musika library.

Designed for scripts and coding agents. Library operations work whether or not
the app is running; playback control needs the app (session bus).
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .api import MusicAPI, MusikaError

ORDERS = ("title", "artist", "album", "added", "duration", "year")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="musika-cli",
        description="Manage the Musika library, playlists and playback (JSON output).",
    )
    parser.add_argument("--compact", action="store_true", help="single-line JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="playback status (needs the app running)")
    sub.add_parser("stats", help="library totals")
    sub.add_parser("albums")
    sub.add_parser("compilations")
    sub.add_parser("artists")
    sub.add_parser("genres")
    sub.add_parser("playlists")

    tracks = sub.add_parser("tracks")
    tracks.add_argument("--order", choices=ORDERS, default="title")
    tracks.add_argument("--limit", type=int)
    tracks.add_argument("--offset", type=int, default=0)

    album = sub.add_parser("album")
    album.add_argument("album_id", type=int)

    artist = sub.add_parser("artist")
    artist.add_argument("artist_id", type=int)

    search = sub.add_parser("search")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=50)

    playlist = sub.add_parser("playlist")
    playlist.add_argument("playlist_id", type=int)

    create = sub.add_parser("playlist-create")
    create.add_argument("name")

    smart = sub.add_parser("smart-playlist-create")
    smart.add_argument("name")
    smart.add_argument("rules", help="JSON rules, e.g. {\"rules\":[{\"field\":\"rating\",\"op\":\"at_least\",\"value\":4}]}")

    rename = sub.add_parser("playlist-rename")
    rename.add_argument("playlist_id", type=int)
    rename.add_argument("name")

    delete = sub.add_parser("playlist-delete")
    delete.add_argument("playlist_id", type=int)

    add = sub.add_parser("playlist-add")
    add.add_argument("playlist_id", type=int)
    add.add_argument("track_ids", nargs="+", type=int)

    remove = sub.add_parser("playlist-remove")
    remove.add_argument("playlist_id", type=int)
    remove.add_argument("track_ids", nargs="+", type=int)

    play = sub.add_parser("play")
    play_sub = play.add_subparsers(dest="kind", required=True)
    for kind in ("album", "artist", "playlist", "track"):
        target = play_sub.add_parser(kind)
        target.add_argument("id", type=int)
        target.add_argument("--shuffle", action="store_true")
    ids = play_sub.add_parser("ids")
    ids.add_argument("ids", help="comma-separated track ids")
    ids.add_argument("--shuffle", action="store_true")

    for name in ("pause", "resume", "toggle", "stop", "next", "previous"):
        sub.add_parser(name)

    seek = sub.add_parser("seek")
    seek.add_argument("seconds", type=float)

    volume = sub.add_parser("volume")
    volume.add_argument("level", type=float)

    shuffle = sub.add_parser("shuffle")
    shuffle.add_argument("state", choices=("on", "off"))

    repeat = sub.add_parser("repeat")
    repeat.add_argument("mode", choices=("off", "all", "one"))

    queue = sub.add_parser("queue")
    queue_sub = queue.add_subparsers(dest="action", required=True)
    queue_add = queue_sub.add_parser("add")
    queue_add.add_argument("track_ids", nargs="+", type=int)
    queue_add.add_argument("--next", action="store_true")
    queue_sub.add_parser("clear")

    scan = sub.add_parser("scan")
    scan.add_argument("--force", action="store_true")

    add_folder = sub.add_parser("add-folder")
    add_folder.add_argument("path")

    theme = sub.add_parser("theme")
    theme.add_argument("scheme", choices=("system", "light", "dark"))

    return parser


def _ids(text: str) -> list[int]:
    try:
        return [int(part) for part in text.replace(" ", "").split(",") if part]
    except ValueError as exc:
        raise MusikaError(f"Invalid track id list: {text}") from exc


def dispatch(api: MusicAPI, args: argparse.Namespace) -> Any:
    command = args.command

    if command == "status":
        return api.status()
    if command == "stats":
        return api.stats()
    if command == "albums":
        return api.albums()
    if command == "compilations":
        return api.compilations()
    if command == "artists":
        return api.artists()
    if command == "genres":
        return api.genres()
    if command == "tracks":
        return api.tracks(args.order, args.limit, args.offset)
    if command == "album":
        return api.album(args.album_id)
    if command == "artist":
        return api.artist(args.artist_id)
    if command == "search":
        return api.search(args.query, args.limit)

    if command == "playlists":
        return api.playlists()
    if command == "playlist":
        return api.playlist(args.playlist_id)
    if command == "playlist-create":
        return api.create_playlist(args.name)
    if command == "smart-playlist-create":
        import json

        try:
            rules = json.loads(args.rules)
        except ValueError as exc:
            from .api import MusikaError

            raise MusikaError(f"Invalid rules JSON: {exc}") from exc
        return api.create_smart_playlist(args.name, rules)
    if command == "playlist-rename":
        return api.rename_playlist(args.playlist_id, args.name)
    if command == "playlist-delete":
        return api.delete_playlist(args.playlist_id)
    if command == "playlist-add":
        return api.add_to_playlist(args.playlist_id, args.track_ids)
    if command == "playlist-remove":
        return api.remove_from_playlist(args.playlist_id, args.track_ids)

    if command == "play":
        if args.kind == "album":
            return api.play_album(args.id, shuffle=args.shuffle)
        if args.kind == "artist":
            return api.play_artist(args.id, shuffle=args.shuffle)
        if args.kind == "playlist":
            return api.play_playlist(args.id, shuffle=args.shuffle)
        if args.kind == "track":
            return api.play_track(args.id)
        if args.kind == "ids":
            return api.play_tracks(_ids(args.ids), shuffle=args.shuffle)
        raise MusikaError(f"Unknown play target {args.kind}")

    if command == "pause":
        return api.pause()
    if command == "resume":
        return api.resume()
    if command == "toggle":
        return api.toggle()
    if command == "stop":
        return api.stop()
    if command == "next":
        return api.next()
    if command == "previous":
        return api.previous()
    if command == "seek":
        return api.seek(args.seconds)
    if command == "volume":
        return api.set_volume(args.level)
    if command == "shuffle":
        return api.set_shuffle(args.state == "on")
    if command == "repeat":
        return api.set_repeat(args.mode)

    if command == "queue":
        if args.action == "add":
            return api.enqueue(args.track_ids, next_up=args.next)
        return api.clear_queue()

    if command == "scan":
        return api.scan(force=args.force)
    if command == "add-folder":
        return api.add_folder(args.path)
    if command == "theme":
        return api.set_theme(args.scheme)

    raise MusikaError(f"Unknown command {command}")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    api = MusicAPI()
    try:
        data = dispatch(api, args)
        payload = {"ok": True, "data": data}
        print(
            json.dumps(
                payload,
                ensure_ascii=False,
                indent=None if args.compact else 2,
            )
        )
        return 0
    except MusikaError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1
    except Exception as exc:  # keep machine-readable output even on bugs
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        return 1
    finally:
        api.close()


if __name__ == "__main__":
    sys.exit(main())
