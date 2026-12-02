"""Playlists browser and playlist detail page."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gio, GLib, Gtk

from .. import m3u
from ..models import format_total_duration, plural
from ..widgets.cover import IconTile
from ..widgets.global_search import GlobalSearch
from ..widgets.track_row import TrackList
from .common import (
    available_icon,
    dim_label,
    icon_text_button,
    prompt_text,
    scrolled_content,
    title_label,
    view_header,
)


def _smart_badge() -> Gtk.Widget:
    label = Gtk.Label(label="SMART")
    label.add_css_class("caption")
    label.add_css_class("dim-label")
    return label


class PlaylistsView(Gtk.Box):
    __gtype_name__ = "MusikaPlaylistsView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        titles.append(title_label("Playlists", "title-1"))
        self.count_label = dim_label("", "body")
        titles.append(self.count_label)
        header.append(titles)
        new_button = icon_text_button("New Playlist", "list-add-symbolic", suggested=True)
        new_button.add_css_class("pill")
        new_button.set_valign(Gtk.Align.CENTER)
        new_button.connect("clicked", lambda _b: self.create_playlist())
        header.append(new_button)
        smart_button = icon_text_button("New Smart Playlist", "emblem-music-symbolic")
        smart_button.add_css_class("pill")
        smart_button.set_valign(Gtk.Align.CENTER)
        smart_button.connect("clicked", lambda _b: self.create_smart_playlist())
        header.append(smart_button)
        content.append(header)

        self.list = Gtk.ListBox()
        self.list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.list.add_css_class("boxed-list")
        self.list.connect("row-activated", self._on_row_activated)
        content.append(self.list)

        self.append(scrolled_content(content))
        self.reload()

    def reload(self) -> None:
        while (child := self.list.get_first_child()) is not None:
            self.list.remove(child)
        playlists = self.library.db.playlists()
        self.count_label.set_text(plural(len(playlists), "playlist"))
        if not playlists:
            placeholder = Adw.ActionRow()
            placeholder.set_title("No playlists yet")
            placeholder.set_subtitle("Create one, then right-click any song to add it.")
            placeholder.set_activatable(False)
            self.list.append(placeholder)
            return
        for playlist in playlists:
            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(playlist.name)
            parts = []
            if playlist.smart:
                parts.append("Smart")
            parts.append(plural(playlist.track_count, "song"))
            parts.append(format_total_duration(playlist.duration))
            row.set_subtitle(" • ".join(parts))
            row.set_activatable(True)
            row.playlist_id = playlist.id
            icon = "emblem-music-symbolic" if playlist.smart else "view-list-symbolic"
            row.add_prefix(IconTile(icon, 40))
            if playlist.smart:
                row.add_suffix(_smart_badge())
            arrow = Gtk.Image(icon_name="go-next-symbolic")
            arrow.add_css_class("dim-label")
            row.add_suffix(arrow)
            self.list.append(row)

    def _on_row_activated(self, _list, row) -> None:
        playlist_id = getattr(row, "playlist_id", None)
        if playlist_id:
            self.win.open_playlist(playlist_id)

    def create_playlist(self) -> None:
        def create(name: str) -> None:
            playlist_id = self.library.db.create_playlist(name)
            self.reload()
            self.win.open_playlist(playlist_id)

        prompt_text(
            self.win,
            heading="New Playlist",
            body="Give your playlist a name.",
            action="Create",
            on_accept=create,
        )

    def create_smart_playlist(self) -> None:
        from ..widgets.smart_playlist import SmartPlaylistDialog

        def save(name: str, rules: dict) -> None:
            playlist_id = self.library.db.create_smart_playlist(name, rules)
            self.reload()
            self.win.open_playlist(playlist_id)

        dialog = SmartPlaylistDialog(self.win, self.library, save)
        dialog.present(self.win)


class PlaylistPage(Adw.NavigationPage):
    __gtype_name__ = "MusikaPlaylistPage"

    def __init__(self, window, library, player, playlist_id: int):
        playlist = library.db.playlist(playlist_id)
        name = playlist.name if playlist else "Playlist"
        super().__init__(title=name)
        self.window = window
        self.library = library
        self.player = player
        self.playlist_id = playlist_id
        self.smart = bool(playlist.smart) if playlist else False

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_title_widget(
            Adw.WindowTitle(
                title=name,
                subtitle=(
                    (
                        ("Smart • " if playlist.smart else "")
                        + f"{plural(playlist.track_count, 'song')} • "
                        + format_total_duration(playlist.duration)
                    )
                    if playlist
                    else ""
                ),
            )
        )
        self.search_widget = GlobalSearch(window, library)
        header.pack_end(self.search_widget)
        toolbar.add_top_bar(header)

        if playlist is None:
            toolbar.set_content(
                Adw.StatusPage(title="Playlist not found", icon_name="dialog-question-symbolic", vexpand=True)
            )
            self.set_child(toolbar)
            return

        rename_button = Gtk.Button(icon_name="document-edit-symbolic")
        rename_button.add_css_class("flat")
        rename_button.set_tooltip_text("Rename playlist")
        rename_button.connect("clicked", lambda _b: self._rename(name))
        delete_button = Gtk.Button(icon_name="user-trash-symbolic")
        delete_button.add_css_class("flat")
        delete_button.set_tooltip_text("Delete playlist")
        delete_button.connect("clicked", lambda _b: self._delete(name))

        group = Gio.SimpleActionGroup()
        import_action = Gio.SimpleAction.new("import", None)
        import_action.connect("activate", lambda _a, _p: self._import_m3u())
        group.add_action(import_action)
        export_action = Gio.SimpleAction.new("export", None)
        export_action.connect("activate", lambda _a, _p: self._export_m3u(name))
        group.add_action(export_action)
        self.insert_action_group("playlist", group)

        file_menu = Gio.Menu()
        file_menu.append("Import M3U…", "playlist.import")
        file_menu.append("Export M3U…", "playlist.export")
        file_button = Gtk.MenuButton()
        file_button.set_icon_name("document-open-symbolic")
        file_button.add_css_class("flat")
        file_button.set_tooltip_text("Playlist file")
        file_button.set_menu_model(file_menu)

        header.pack_end(delete_button)
        header.pack_end(rename_button)
        if self.smart:
            edit_button = Gtk.Button(icon_name="emblem-system-symbolic")
            edit_button.add_css_class("flat")
            edit_button.set_tooltip_text("Edit rules")
            edit_button.connect("clicked", lambda _b: self._edit_rules())
            header.pack_end(edit_button)
        else:
            header.pack_end(file_button)

        tracks = library.db.playlist_tracks(playlist_id)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        top.set_margin_top(14)
        top.set_margin_start(24)
        top.set_margin_end(24)
        top.append(title_label(name, "title-1"))

        spacer = Gtk.Box(hexpand=True)
        top.append(spacer)

        refine_button = icon_text_button(
            "Refine",
            available_icon("chat-symbolic", "user-available-symbolic", "comment-symbolic"),
        )
        refine_button.add_css_class("pill")
        refine_button.set_tooltip_text(
            "Ask the assistant to suggest additions and removals for this playlist"
        )
        refine_button.connect("clicked", lambda _b: self._ask_assistant())
        refine_button.set_visible(not self.smart)
        top.append(refine_button)

        play_button = icon_text_button("Play", "media-playback-start-symbolic", suggested=True)
        play_button.add_css_class("pill")
        play_button.connect(
            "clicked", lambda _b: window.play_tracks(self.track_list.tracks(), 0)
        )
        shuffle_button = icon_text_button("Shuffle", "media-playlist-shuffle-symbolic")
        shuffle_button.add_css_class("pill")
        shuffle_button.connect(
            "clicked", lambda _b: window.play_shuffled(self.track_list.tracks())
        )
        top.append(play_button)
        top.append(shuffle_button)
        body.append(top)

        self.track_list = TrackList(
            window,
            library,
            player,
            playlist_id=None if self.smart else playlist_id,
            empty_title="This playlist is empty",
            empty_description="Right-click a song and choose “Add to playlist”.",
        )
        self.track_list.set_tracks(tracks)
        self.track_list.set_vexpand(True)

        def on_activate(_list, track):
            current = self.track_list.tracks()
            index = next((i for i, t in enumerate(current) if t.id == track.id), 0)
            window.play_tracks(current, index)

        self.track_list.connect("activate-track", on_activate)
        body.append(self.track_list)
        toolbar.set_content(body)
        self.set_child(toolbar)

    def _import_m3u(self) -> None:
        dialog = Gtk.FileDialog(title="Import M3U playlist")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        playlist_filter = Gtk.FileFilter()
        playlist_filter.set_name("M3U playlists")
        playlist_filter.add_suffix("m3u")
        playlist_filter.add_suffix("m3u8")
        filters.append(playlist_filter)
        dialog.set_filters(filters)
        dialog.open(self.window, None, self._on_import_chosen)

    def _on_import_chosen(self, dialog, result) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        if file is None or file.get_path() is None:
            return
        paths = m3u.read_m3u(file.get_path())
        added = 0
        missing = 0
        for path in paths:
            track = self.library.db.track_by_path(path)
            if track is None:
                missing += 1
                continue
            if self.library.db.add_to_playlist(self.playlist_id, track.id):
                added += 1
        self.track_list.reload_playlist()
        self.window.refresh_playlists()
        parts = [f"{added} added"]
        if missing:
            parts.append(f"{missing} not in the library")
        self.window.toast("Imported — " + ", ".join(parts))

    def _export_m3u(self, name: str) -> None:
        dialog = Gtk.FileDialog(
            title="Export playlist",
            initial_name=m3u.default_export_name(name),
        )
        dialog.save(self.window, None, self._on_export_chosen)

    def _on_export_chosen(self, dialog, result) -> None:
        try:
            file = dialog.save_finish(result)
        except GLib.Error:
            return
        if file is None or file.get_path() is None:
            return
        written = m3u.write_m3u(file.get_path(), self.track_list.tracks())
        self.window.toast(f"Exported {plural(written, 'song')}")

    def _edit_rules(self) -> None:
        from ..widgets.smart_playlist import SmartPlaylistDialog

        playlist = self.library.db.playlist(self.playlist_id)
        if playlist is None:
            return

        def save(name: str, rules: dict) -> None:
            self.library.db.rename_playlist(self.playlist_id, name)
            self.library.db.update_smart_playlist(self.playlist_id, rules)
            self.window.refresh_playlists()
            self.window.nav.pop()
            self.window.open_playlist(self.playlist_id)

        dialog = SmartPlaylistDialog(
            self.window,
            self.library,
            save,
            name=playlist.name,
            rules=playlist.rules,
        )
        dialog.present(self.window)

    def _ask_assistant(self) -> None:
        playlist = self.library.db.playlist(self.playlist_id)
        name = playlist.name if playlist else "this playlist"
        self.window.open_assistant(
            f"Refine my playlist “{name}” (id {self.playlist_id}). "
            "Suggest songs to add and any songs that do not belong, then show the "
            "changes with propose_playlist_update. Use show_tracks with "
            f"exclude_playlist_id={self.playlist_id} when looking for additions."
        )

    def _rename(self, current: str) -> None:
        def rename(name: str) -> None:
            self.library.db.rename_playlist(self.playlist_id, name)
            self.window.refresh_playlists()
            self.window.nav.pop()
            self.window.open_playlist(self.playlist_id)

        prompt_text(
            self.window,
            heading="Rename Playlist",
            value=current,
            action="Rename",
            on_accept=rename,
        )

    def _delete(self, name: str) -> None:
        dialog = Adw.AlertDialog(
            heading=f"Delete “{name}”?",
            body="The playlist is removed. Your audio files are untouched.",
        )
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("delete", "Delete")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_close_response("cancel")

        def on_response(_dialog, response: str) -> None:
            if response != "delete":
                return
            self.library.db.delete_playlist(self.playlist_id)
            self.window.refresh_playlists()
            self.window.nav.pop()

        dialog.connect("response", on_response)
        dialog.present(self.window)
