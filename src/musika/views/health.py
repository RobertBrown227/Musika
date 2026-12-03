"""Library health: files that vanished, recordings that appear twice, and
metadata that needs attention."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from typing import Iterable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from .. import tagedit
from ..covers import find_folder_art
from ..duplicates import duplicate_groups
from ..models import plural
from .common import available_icon, dim_label, icon_text_button, title_label

# Reading tags is the only slow part of the audit. Suspicious albums are
# checked first and the whole audit stops after this many file reads, so a
# large library cannot turn "Check again" into a multi-minute operation.
TAG_READ_BUDGET = 1200
MAX_TAG_FILES_PER_ALBUM = 40

_KIND_ORDER = ("artwork", "details", "tags")
_KIND_LABELS = {
    "artwork": ("Missing artwork", "image-missing-symbolic"),
    "details": ("Missing year or genre", "dialog-information-symbolic"),
    "tags": ("Inconsistent album tags", "dialog-warning-symbolic"),
}


@dataclass
class MetadataIssue:
    """One advisory finding. Never carries a fix, only an editor target."""

    kind: str
    title: str
    detail: str
    album: object | None = None
    track: object | None = None


# ------------------------------------------------------------- metadata audit


def _fold(value: str) -> str:
    """Case- and whitespace-insensitive form used for tag comparison."""
    return " ".join(value.casefold().split())


def _even_sample(tracks: list, limit: int) -> list:
    if len(tracks) <= limit:
        return list(tracks)
    step = len(tracks) / limit
    picked = {int(index * step): tracks[int(index * step)] for index in range(limit)}
    return [picked[index] for index in sorted(picked)]


def _quoted_values(seen: dict[str, str], limit: int = 3) -> str:
    values = list(seen.values())[:limit]
    text = ", ".join(f"“{value}”" for value in values)
    if len(seen) > limit:
        text += f" (+{len(seen) - limit} more)"
    return text


def _tag_candidates(albums: Iterable, by_album: dict) -> Iterable[tuple]:
    """Multi-track albums, with the mixed-looking ones checked first.

    The database groups tracks by a normalised album title and album artist,
    so a true title/artist disagreement has usually already been split into
    separate album rows. Albums whose tracks span folders or credit several
    artists are the most likely home for leftover raw-tag differences, so
    they consume the read budget first; the rest are checked while it lasts.
    """
    suspicious: list[tuple] = []
    rest: list[tuple] = []
    for album in albums:
        album_tracks = by_album.get(album.id, [])
        if len(album_tracks) < 2:
            continue
        folders = {
            os.path.dirname(track.path) for track in album_tracks if track.path
        }
        artists = {_fold(track.artist) for track in album_tracks if track.artist}
        target = suspicious if len(folders) > 1 or len(artists) > 1 else rest
        target.append((album, album_tracks))
    yield from suspicious
    yield from rest


def _tag_disagreements(albums: Iterable, by_album: dict) -> list[MetadataIssue]:
    issues: list[MetadataIssue] = []
    budget = TAG_READ_BUDGET
    for album, album_tracks in _tag_candidates(albums, by_album):
        if budget <= 0:
            break
        readable = [
            track
            for track in album_tracks
            if track.path
            and os.path.splitext(track.path)[1].lower() in tagedit.SUPPORTED_EXTENSIONS
            and os.path.isfile(track.path)
        ]
        if len(readable) < 2:
            continue

        sample = _even_sample(readable, MAX_TAG_FILES_PER_ALBUM)
        titles: dict[str, str] = {}
        artists: dict[str, str] = {}
        titles_missing = 0
        artists_missing = 0
        read = 0
        for track in sample:
            if budget <= 0:
                break
            budget -= 1
            read += 1
            fields = tagedit.read_fields(track.path)
            title = (fields.album or "").strip()
            if title:
                titles.setdefault(_fold(title), title)
            else:
                titles_missing += 1
            album_artist = (fields.album_artist or "").strip()
            if album_artist:
                artists.setdefault(_fold(album_artist), album_artist)
            else:
                artists_missing += 1

        if read < 2:
            continue

        parts: list[str] = []
        if len(titles) > 1:
            parts.append("Album title tags differ: " + _quoted_values(titles))
        elif titles and titles_missing:
            parts.append("Some files have no album title tag")
        if len(artists) > 1:
            parts.append("Album artist tags differ: " + _quoted_values(artists))
        elif artists and artists_missing:
            parts.append("Some files have no album artist tag")

        if not parts:
            continue
        scope = (
            f"Read all {read} files"
            if read == len(readable)
            else f"Read {read} of {len(readable)} files"
        )
        issues.append(
            MetadataIssue(
                "tags",
                album.title,
                f"{scope} — " + "; ".join(parts),
                album=album,
            )
        )
    return issues


def audit_metadata(tracks: Iterable, albums: Iterable) -> list[MetadataIssue]:
    """Advisory metadata findings from DB rows plus a bounded tag read."""
    tracks = list(tracks)
    albums = list(albums)

    by_album: dict[int, list] = {}
    stray: list = []
    for track in tracks:
        if track.album_id is None:
            stray.append(track)
        else:
            by_album.setdefault(track.album_id, []).append(track)

    issues: list[MetadataIssue] = []
    art_cache: dict[str, Optional[str]] = {}

    def has_folder_art(directory: str) -> bool:
        if directory not in art_cache:
            art_cache[directory] = find_folder_art(directory)
        return bool(art_cache[directory])

    for album in albums:
        album_tracks = by_album.get(album.id, [])
        if not album_tracks:
            continue
        artist = album.artist or "Unknown artist"

        if not album.art_path:
            folders = {
                os.path.dirname(track.path) for track in album_tracks if track.path
            }
            if folders and not any(has_folder_art(folder) for folder in folders):
                issues.append(
                    MetadataIssue(
                        "artwork",
                        album.title,
                        f"{plural(len(album_tracks), 'track')} • {artist} • "
                        "no cover in the tags or the album folder",
                        album=album,
                    )
                )

        missing_genre = sum(
            1 for track in album_tracks if not (track.genre or "").strip()
        )
        if album.year is None or missing_genre:
            parts: list[str] = []
            if album.year is None:
                parts.append("No album year")
            if missing_genre:
                parts.append(
                    f"{missing_genre} of {plural(len(album_tracks), 'track')} "
                    "without genre"
                )
            parts.append(artist)
            issues.append(
                MetadataIssue("details", album.title, " • ".join(parts), album=album)
            )

    # Tracks with no album row still deserve a nudge, and they have no album
    # editor to open, so they become track rows instead.
    for track in stray:
        parts = []
        if track.year is None:
            parts.append("No year")
        if not (track.genre or "").strip():
            parts.append("No genre")
        if parts:
            issues.append(
                MetadataIssue(
                    "details",
                    track.title or os.path.basename(track.path),
                    f"{' • '.join(parts)} • {track.artist or 'Unknown artist'}",
                    track=track,
                )
            )

    issues.extend(_tag_disagreements(albums, by_album))
    return issues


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
                db = self.library.db
                # One snapshot of each table for all three checks; no per-row
                # queries and no file or tag reads on the main loop.
                tracks = db.tracks()
                albums = db.albums()
                missing = [track for track in tracks if _is_missing(track.path)]
                groups = duplicate_groups(tracks)
                metadata = audit_metadata(tracks, albums)
                empty = not tracks
                error = ""
            except Exception as exc:  # a broken DB must not kill the window
                missing, groups, metadata, empty = [], [], [], False
                error = str(exc)
            GLib.idle_add(
                self._show_results, missing, groups, metadata, empty, error
            )

        threading.Thread(target=work, name="musika-health", daemon=True).start()

    def _show_results(self, missing, groups, metadata, empty, error: str) -> bool:
        self._loading = False
        while (child := self.body.get_first_child()) is not None:
            self.body.remove(child)

        if error:
            self.summary.set_text("Could not check the library")
            self.body.append(dim_label(error, "body"))
            self.stack.set_visible_child_name("results")
            return False

        parts = [
            plural(len(missing), "missing file"),
            plural(len(groups), "duplicate group"),
            plural(len(metadata), "metadata issue"),
        ]
        self.summary.set_text(" • ".join(parts))

        if empty:
            page = Adw.StatusPage(
                title="No music to check yet",
                description="Add a music folder in Preferences → Library, then "
                "check again.",
                icon_name="folder-music-symbolic",
            )
            page.set_vexpand(True)
            self.body.append(page)
            self.stack.set_visible_child_name("results")
            return False

        if not missing and not groups and not metadata:
            page = Adw.StatusPage(
                title="Everything is in order",
                description="Every file is where the library expects it, no "
                "obvious duplicates were found, and the metadata looks complete.",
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
        if metadata:
            self.body.append(self._metadata_section(metadata))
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
            row = Adw.ActionRow()
            row.set_use_markup(False)
            row.set_title(track.title or os.path.basename(track.path))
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
            header.set_use_markup(False)
            header.set_title(group[0].title or "Untitled")
            header.set_subtitle(
                f"{len(group)} identical copies • {group[0].artist or 'Unknown Artist'}"
            )
            header.add_css_class("property")
            listing.append(header)
            for track in group:
                row = Adw.ActionRow()
                row.set_use_markup(False)
                row.set_title(os.path.basename(track.path))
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

    def _metadata_section(self, issues: list[MetadataIssue]) -> Gtk.Widget:
        box, listing = self._section(
            "Metadata",
            "Advisory only. Open a row to fix it in the tag editor; Library "
            "Health never writes tags itself.",
        )
        for kind in _KIND_ORDER:
            group = [issue for issue in issues if issue.kind == kind]
            if not group:
                continue
            label, _icon = _KIND_LABELS[kind]
            header = Adw.ActionRow()
            header.set_use_markup(False)
            header.set_title(f"{label} ({len(group)})")
            header.add_css_class("property")
            listing.append(header)
            for issue in group:
                listing.append(self._metadata_row(issue))
        return box

    def _metadata_row(self, issue: MetadataIssue) -> Adw.ActionRow:
        # ActionRow titles are markup by default; set the title only after
        # disabling markup so album names containing & cannot warn or blank.
        row = Adw.ActionRow()
        row.set_use_markup(False)
        row.set_title(issue.title)
        row.set_subtitle(issue.detail)
        row.set_subtitle_lines(2)
        row.add_css_class("health-metadata-row")
        _label, icon = _KIND_LABELS[issue.kind]
        row.add_prefix(
            Gtk.Image(
                icon_name=available_icon(icon, "dialog-information-symbolic")
            )
        )
        edit = Gtk.Button(label="Edit…")
        edit.add_css_class("flat")
        edit.set_valign(Gtk.Align.CENTER)
        edit.set_tooltip_text("Open the tag editor for this item")
        edit.connect("clicked", lambda _b, item=issue: self._open_issue(item))
        row.add_suffix(edit)
        if hasattr(row, "set_activatable"):
            row.set_activatable(True)
            row.connect("activated", lambda _r, item=issue: self._open_issue(item))
        return row

    # -------------------------------------------------------------- editor actions

    def _open_issue(self, issue: MetadataIssue) -> None:
        if issue.album is not None:
            self._edit_album(issue.album)
        elif issue.track is not None:
            self._edit_track(issue.track)

    def _edit_album(self, album) -> None:
        handler = getattr(self.win, "edit_album_tags", None)
        if handler is None:
            self._editor_unavailable()
            return
        handler(album)

    def _edit_track(self, track) -> None:
        handler = getattr(self.win, "edit_track_tags", None)
        if handler is None:
            self._editor_unavailable()
            return
        handler(track)

    def _editor_unavailable(self) -> None:
        toast = getattr(self.win, "toast", None)
        if toast is not None:
            toast("Tag editing is not available in this build")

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


def _is_missing(path: str) -> bool:
    try:
        return not os.path.isfile(path)
    except OSError:
        return True
