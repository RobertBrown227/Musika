"""Shared find/play/favourite menus for tracks, albums and artists."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gdk, Gio, GLib, Gtk


def _album_artist_name(album) -> str:
    if getattr(album, "is_compilation", False):
        return "Various Artists"
    return album.artist or "Unknown Artist"


def find_queries_track(track) -> tuple[str, str]:
    artist = (track.artist or "").strip() or "Unknown Artist"
    subject = (track.album or "").strip() or (track.title or "").strip() or "Unknown"
    base = f"{artist} {subject}"
    return f"{base} covers", f"{base} live"


def find_queries_album(album) -> tuple[str, str]:
    base = f"{_album_artist_name(album)} {album.title}"
    return f"{base} covers", f"{base} live"


def find_queries_artist(artist) -> tuple[str, str]:
    base = artist.name
    return f"{base} covers", f"{base} live"


def add_to_playlist_submenu(playlists) -> Gio.Menu | None:
    items = [playlist for playlist in playlists if not playlist.smart]
    if not items:
        return None
    submenu = Gio.Menu()
    for playlist in items:
        item = Gio.MenuItem.new(playlist.name, None)
        item.set_action_and_target_value(
            "ctx.add-playlist", GLib.Variant("i", playlist.id)
        )
        submenu.append_item(item)
    return submenu


def _add_action(group, name, callback, *, target=False):
    action = Gio.SimpleAction.new(
        name, GLib.VariantType.new("i") if target else None
    )
    if target:
        action.connect("activate", lambda _a, p: callback(p.get_int32()))
    else:
        action.connect("activate", lambda _a, _p: callback())
    group.add_action(action)


def _playlist_name(library, playlist_id: int) -> str:
    for playlist in library.db.playlists():
        if playlist.id == playlist_id:
            return playlist.name
    return "playlist"


def _add_tracks_to_playlist(tracks, playlist_id, window, library) -> None:
    added = 0
    for track in tracks:
        if library.db.add_to_playlist(playlist_id, track.id):
            added += 1
    if added:
        name = _playlist_name(library, playlist_id)
        window.toast(f"Added {added} songs to {name}")
    else:
        window.toast("Already in that playlist")
    window.refresh_playlists()


def _present_find(window, library, query: str, heading: str) -> None:
    from .stream_dialog import present_stream_search

    present_stream_search(window, library, query, heading=heading)


def track_menu(
    track, window, library, player, *, play_callback=None
) -> tuple[Gio.Menu, Gio.SimpleActionGroup]:
    menu = Gio.Menu()
    menu.append("Play", "ctx.play")
    menu.append("Play next", "ctx.play-next")
    menu.append("Add to queue", "ctx.enqueue")

    section = Gio.Menu()
    submenu = add_to_playlist_submenu(library.db.playlists())
    if submenu is not None:
        section.append_submenu("Add to playlist", submenu)
    if section.get_n_items():
        menu.append_section(None, section)

    group = Gio.SimpleActionGroup()

    def do_play() -> None:
        if play_callback is not None:
            play_callback(track)
        else:
            window.play_tracks([track], 0)

    _add_action(group, "play", do_play)
    _add_action(group, "play-next", lambda: player.enqueue([track], next_up=True))
    _add_action(group, "enqueue", lambda: player.enqueue([track]))
    _add_action(
        group,
        "add-playlist",
        lambda playlist_id: _add_tracks_to_playlist(
            [track], playlist_id, window, library
        ),
        target=True,
    )

    find_section = Gio.Menu()
    covers, live = find_queries_track(track)
    find_section.append("Find covers", "ctx.find-covers")
    find_section.append("Find live versions", "ctx.find-live")
    menu.append_section(None, find_section)
    _add_action(
        group,
        "find-covers",
        lambda: _present_find(window, library, covers, "Find covers"),
    )
    _add_action(
        group,
        "find-live",
        lambda: _present_find(window, library, live, "Find live versions"),
    )

    def do_more_like() -> None:
        from .. import recommend

        exclude = {
            item.id
            for item in getattr(player, "queue", ())
            if item is not None and item.id is not None
        }
        exclude.add(track.id)
        tracks = recommend.more_like(
            library.db, track, limit=10, exclude_ids=exclude
        )
        if tracks:
            player.enqueue(tracks, next_up=True)
            window.toast(f"Queued {len(tracks)} songs like this")
        else:
            window.toast("No suggestions")

    more_section = Gio.Menu()
    more_section.append("More like this", "ctx.more-like")
    menu.append_section(None, more_section)
    _add_action(group, "more-like", do_more_like)

    # Metadata writes are local-file only; streams and radio have no tags.
    if not track.is_stream and not track.is_radio:
        edit_section = Gio.Menu()
        edit_section.append("Edit metadata…", "ctx.edit-tags")
        menu.append_section(None, edit_section)
        _add_action(
            group, "edit-tags", lambda: window.edit_track_tags(track)
        )

    goto = Gio.Menu()
    if track.album_id:
        goto.append("Go to album", "ctx.goto-album")
        _add_action(
            group, "goto-album", lambda: window.open_album(track.album_id)
        )
    if track.artist_id:
        goto.append("Go to artist", "ctx.goto-artist")
        _add_action(
            group, "goto-artist", lambda: window.open_artist(track.artist_id)
        )
    if goto.get_n_items():
        menu.append_section(None, goto)

    return menu, group


def album_menu(album, window, library, player) -> tuple[Gio.Menu, Gio.SimpleActionGroup]:
    def album_tracks():
        return library.db.album_tracks(album.id)

    menu = Gio.Menu()
    menu.append("Play", "ctx.play")
    menu.append("Shuffle", "ctx.shuffle")
    menu.append("Add to queue", "ctx.enqueue")

    section = Gio.Menu()
    submenu = add_to_playlist_submenu(library.db.playlists())
    if submenu is not None:
        section.append_submenu("Add album to playlist", submenu)
    if section.get_n_items():
        menu.append_section(None, section)

    group = Gio.SimpleActionGroup()
    _add_action(group, "play", lambda: window.play_tracks(album_tracks(), 0))
    _add_action(group, "shuffle", lambda: window.play_shuffled(album_tracks()))
    _add_action(group, "enqueue", lambda: player.enqueue(album_tracks()))
    _add_action(
        group,
        "add-playlist",
        lambda playlist_id: _add_tracks_to_playlist(
            album_tracks(), playlist_id, window, library
        ),
        target=True,
    )

    find_section = Gio.Menu()
    covers, live = find_queries_album(album)
    find_section.append("Find covers", "ctx.find-covers")
    find_section.append("Find live versions", "ctx.find-live")
    menu.append_section(None, find_section)
    _add_action(
        group,
        "find-covers",
        lambda: _present_find(window, library, covers, "Find covers"),
    )
    _add_action(
        group,
        "find-live",
        lambda: _present_find(window, library, live, "Find live versions"),
    )

    edit_section = Gio.Menu()
    edit_section.append("Edit album metadata…", "ctx.edit-album-tags")
    menu.append_section(None, edit_section)
    _add_action(
        group, "edit-album-tags", lambda: window.edit_album_tags(album)
    )

    rating_menu = Gio.Menu()
    for value in range(0, 6):
        label = "No rating" if value == 0 else "★" * value
        item = Gio.MenuItem.new(label, None)
        item.set_action_and_target_value("ctx.rate", GLib.Variant("i", value))
        rating_menu.append_item(item)
    menu.append_submenu("Rating", rating_menu)

    def set_rating(value: int) -> None:
        library.db.set_album_rating(album.id, value)
        album.rating = value
        window.invalidate_favourites()

    _add_action(group, "rate", set_rating, target=True)

    if album.artist_id:
        menu.append("Go to artist", "ctx.goto-artist")
        _add_action(
            group, "goto-artist", lambda: window.open_artist(album.artist_id)
        )

    return menu, group


def artist_menu(artist, window, library, player) -> tuple[Gio.Menu, Gio.SimpleActionGroup]:
    def artist_tracks():
        return library.db.artist_tracks(artist.id)

    menu = Gio.Menu()
    menu.append("Play", "ctx.play")
    menu.append("Shuffle", "ctx.shuffle")
    menu.append("Add all to queue", "ctx.enqueue")

    section = Gio.Menu()
    submenu = add_to_playlist_submenu(library.db.playlists())
    if submenu is not None:
        section.append_submenu("Add all to playlist", submenu)
    if section.get_n_items():
        menu.append_section(None, section)

    group = Gio.SimpleActionGroup()
    _add_action(group, "play", lambda: window.play_tracks(artist_tracks(), 0))
    _add_action(group, "shuffle", lambda: window.play_shuffled(artist_tracks()))
    _add_action(group, "enqueue", lambda: player.enqueue(artist_tracks()))
    _add_action(
        group,
        "add-playlist",
        lambda playlist_id: _add_tracks_to_playlist(
            artist_tracks(), playlist_id, window, library
        ),
        target=True,
    )

    find_section = Gio.Menu()
    covers, live = find_queries_artist(artist)
    find_section.append("Find covers", "ctx.find-covers")
    find_section.append("Find live versions", "ctx.find-live")
    menu.append_section(None, find_section)
    _add_action(
        group,
        "find-covers",
        lambda: _present_find(window, library, covers, "Find covers"),
    )
    _add_action(
        group,
        "find-live",
        lambda: _present_find(window, library, live, "Find live versions"),
    )

    favourite = getattr(artist, "favorite", False)
    menu.append(
        "Remove from favourites" if favourite else "Favourite", "ctx.favorite"
    )

    def toggle_favourite() -> None:
        value = not artist.favorite
        library.db.set_artist_favorite(artist.id, value)
        artist.favorite = value
        window.toast(
            "Removed from favourites" if not value else f"Added {artist.name} to favourites"
        )
        window.invalidate_favourites()

    _add_action(group, "favorite", toggle_favourite)

    return menu, group


def present_entity_menu(parent, menu, group, *, x=None, y=None) -> Gtk.PopoverMenu:
    popover = Gtk.PopoverMenu.new_from_model(menu)
    popover.insert_action_group("ctx", group)
    popover.set_parent(parent)
    popover.set_has_arrow(True)
    popover.connect("closed", lambda p: p.unparent())
    if x is not None and y is not None:
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        popover.set_pointing_to(rect)
    popover.popup()
    return popover
