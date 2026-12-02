"""Library health: files that vanished and recordings that appear twice."""

from __future__ import annotations

import os
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..duplicates import duplicate_groups
from ..models import plural
from .common import dim_label, icon_text_button, title_label


class HealthView(Gtk.Box):
    __gtype_name__ = "MusikaHealthView"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.win = window
        self.library = library
        self.player = player
        self._loading = False
        self._stale = True

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        header.set_margin_top(18)
        header.set_margin_start(24)
        header.set_margin_end(24)
        titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        titles.append(title_label("Library health", "title-1"))
        self.summary = dim_label("Checking your files…", "body")
        titles.append(self.summary)
        header.append(titles)
        refresh = icon_text_button("Check again", "view-refresh-symbolic")
        refresh.connect("clicked", lambda _b: self.reload(force=True))
        header.append(refresh)
        self.append(header)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.add_named(self._build_loading(), "loading")

        scrolled = Gtk.ScrolledWindow(hexpand=True, vexpand=True)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18)
        self.body.set_margin_start(24)
        self.body.set_margin_end(24)
        self.body.set_margin_bottom(24)
        scrolled.set_child(self.body)
        self.stack.add_named(scrolled, "results")
        self.append(self.stack)
        self.reload()

    @staticmethod
    def _build_loading() -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        spinner = Gtk.Spinner()
        spinner.set_size_request(32, 32)
        spinner.start()
        box.append(spinner)
        box.append(dim_label("Checking files…", "body"))
        return box

    # ------------------------------------------------------------------ load

    def reload(self, force: bool = False) -> None:
        if self._loading:
            return
        self._loading = True
        self._stale = False
        self.stack.set_visible_child_name("loading")

        def work() -> None:
            try:
                missing = self.library.db.missing_tracks()
                groups = duplicate_groups(self.library.db.tracks())
                error = ""
            except Exception as exc:  # a broken DB must not kill the window
                missing, groups, error = [], [], str(exc)
            GLib.idle_add(self._show_results, missing, groups, error)

        threading.Thread(target=work, name="musika-health", daemon=True).start()

    def _show_results(self, missing, groups, error: str) -> bool:
        self._loading = False
        while (child := self.body.get_first_child()) is not None:
            self.body.remove(child)

        if error:
            self.summary.set_text("Could not check the library")
            self.body.append(dim_label(error, "body"))
            self.stack.set_visible_child_name("results")
            return False

        parts = []
        parts.append(f"{plural(len(missing), 'missing file')}")
        parts.append(f"{plural(len(groups), 'duplicate group')}")
        self.summary.set_text(" • ".join(parts))

        if not missing and not groups:
            page = Adw.StatusPage(
                title="Everything is in order",
                description="Every file is where the library expects it, and no "
                "obvious duplicates were found.",
                icon_name="emblem-ok-symbolic",
            )
            page.set_vexpand(True)
            self.body.append(page)
            self.stack.set_visible_child_name("results")
            return False

        if missing:
            self.body.append(self._missing_section(missing))
        if groups:
            self.body.append(self._duplicates_section(groups))
        self.stack.set_visible_child_name("results")
        return False

    # -------------------------------------------------------------- sections

    def _section(self, title: str, description: str) -> tuple[Gtk.Box, Gtk.ListBox]:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        heading = title_label(title, "title-4")
        box.append(heading)
        box.append(dim_label(description, "caption"))
        listing = Gtk.ListBox()
        listing.set_selection_mode(Gtk.SelectionMode.NONE)
        listing.add_css_class("boxed-list")
        box.append(listing)
        return box, listing

    def _missing_section(self, tracks) -> Gtk.Widget:
        box, listing = self._section(
            "Missing files",
            "Musika can still see these tracks in the database but not on disk. "
            "Locate a moved file to keep its ratings and playlists.",
        )
        for track in tracks:
            row = Adw.ActionRow(title=track.title or os.path.basename(track.path))
            row.set_subtitle(track.path)
            row.set_subtitle_lines(1)
            row.add_prefix(Gtk.Image(icon_name="dialog-warning-symbolic"))
            locate = Gtk.Button(label="Locate…")
            locate.add_css_class("flat")
            locate.set_valign(Gtk.Align.CENTER)
            locate.connect(
                "clicked",
                lambda _b, item=track: self._locate_track(item),
            )
            row.add_suffix(locate)
            button = Gtk.Button(label="Remove")
            button.add_css_class("flat")
            button.set_valign(Gtk.Align.CENTER)
            button.connect(
                "clicked",
                lambda _b, track_id=track.id: self._remove_track(track_id),
            )
            row.add_suffix(button)
            listing.append(row)
        return box

    def _duplicates_section(self, groups) -> Gtk.Widget:
        box, listing = self._section(
            "Duplicate files",
            "Byte-identical audio files. Keep the copy you want and remove the "
            "others from the library; files on disk are never deleted here.",
        )
        for group in groups:
            header = Adw.ActionRow()
            header.set_title(group[0].title or "Untitled")
            header.set_subtitle(
                f"{len(group)} identical copies • {group[0].artist or 'Unknown Artist'}"
            )
            header.add_css_class("property")
            listing.append(header)
            for track in group:
                row = Adw.ActionRow(title=os.path.basename(track.path))
                parts = [track.album or "", track.duration_text]
                if track.bitrate:
                    parts.append(f"{round(track.bitrate / 1000)} kbps")
                detail = " • ".join(part for part in parts if part)
                row.set_subtitle(detail or track.path)
                row.set_subtitle_lines(1)
                row.add_prefix(Gtk.Image(icon_name="audio-x-generic-symbolic"))
                keep = Gtk.Button(label="Keep this")
                keep.add_css_class("flat")
                keep.set_valign(Gtk.Align.CENTER)
                keep.connect(
                    "clicked",
                    lambda _b, group=group, chosen=track: self._keep_copy(group, chosen),
                )
                row.add_suffix(keep)
                button = Gtk.Button(label="Remove")
                button.add_css_class("flat")
                button.set_valign(Gtk.Align.CENTER)
                button.connect(
                    "clicked",
                    lambda _b, track_id=track.id: self._remove_track(track_id),
                )
                row.add_suffix(button)
                listing.append(row)
        return box

    def _keep_copy(self, group, chosen) -> None:
        for track in group:
            if track.id != chosen.id:
                self.library.db.delete_track(track.id)
        self.win.invalidate_favourites()
        self.win.toast("Kept one copy — the others left the library, not the disk")
        self.reload(force=True)

    def _locate_track(self, track) -> None:
        dialog = Gtk.FileDialog(title=f"Locate {track.title or os.path.basename(track.path)}")
        dialog.open(self.win, None, self._on_located, track)

    def _on_located(self, dialog, result, track) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        path = file.get_path() if file is not None else None
        if not path:
            return
        if self.library.db.update_track_path(track.id, path):
            self.win.toast("Track relinked")
            self.reload(force=True)
        else:
            self.win.toast("That file is already in the library")

    def _remove_track(self, track_id: int) -> None:
        self.library.db.delete_track(track_id)
        self.win.invalidate_favourites()
        self.win.toast("Removed from the library — the file was not touched")
        self.reload(force=True)
