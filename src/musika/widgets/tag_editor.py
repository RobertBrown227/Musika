"""Metadata and artwork editor for local tracks.

The dialog only collects the form, shows a preview and reports the outcome.
Every audio write goes through :mod:`musika.tagedit` and every library update
through the ``Database`` metadata methods, both on worker threads; the main loop
only builds widgets and handles the results.
"""

from __future__ import annotations

import mimetypes
import os
import threading
import uuid
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gdk", "4.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import tagedit
from ..covers import art_extension, find_folder_art

FIELDS = (
    ("title", "Title", "text"),
    ("artist", "Artist", "text"),
    ("album_artist", "Album artist", "text"),
    ("album", "Album", "text"),
    ("track_no", "Track", "number"),
    ("disc_no", "Disc", "number"),
    ("year", "Year", "number"),
    ("genre", "Genre", "text"),
    ("subgenre", "Subgenre", "text"),
)
FIELD_LABELS = {key: label for key, label, _kind in FIELDS}
FIELD_NAMES = tuple(FIELD_LABELS)
NUMBER_FIELDS = {key for key, _label, kind in FIELDS if kind == "number"}
NUMBER_RANGES = {"track_no": (0, 999), "disc_no": (0, 999), "year": (0, 2999)}
ALBUM_FIELDS = ("album", "album_artist", "year", "genre", "subgenre")
# ``update_track_metadata`` treats None as "leave alone", so a cleared tag is
# sent as the empty value its metadata methods understand as a clear.
CLEARED_VALUES = {"track_no": 0, "disc_no": 0, "year": 0}

COVER_SIZE = 132
FORMAT_NOTE = (
    "MP3, FLAC, M4A, OGG and Opus can be edited; WAV, AIFF, APE and WMA are "
    "read-only."
)
UNDO_NOTE = (
    "Tags are written to the audio files. An undo copy of the old values is kept."
)
SCANNER_NOTE = "The library scanner is running — wait for it to finish."


class TagEditorDialog(Adw.Dialog):
    """Edit one track, a selection of tracks, or every track of an album."""

    __gtype_name__ = "MusikaTagEditorDialog"

    def __init__(self, window, library, tracks, *, album=None) -> None:
        self.win = window
        self.library = library
        self.album = album
        self._tracks = list(tracks)
        self._mode = (
            "album"
            if album is not None
            else ("single" if len(self._tracks) == 1 else "batch")
        )
        super().__init__(title=self._title_text())

        self._busy = False
        self._alive = True
        self._handlers: list[int] = []
        self._pending = None
        self._title_rows: list[tuple[object, Gtk.Entry]] = []
        self._inputs: dict[str, Gtk.Widget] = {}
        self._checks: dict[str, Gtk.CheckButton] = {}
        self._cover_data: bytes | None = None
        self._cover_mime = ""
        self._cover_action: str | None = None

        self._prefill = self._initial_values()
        self._blocking = self._blocking_reasons()

        self.set_content_width(720)
        self.set_content_height(660)
        self.connect("closed", self._on_closed)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_title_widget(
            Adw.WindowTitle(title=self._title_text(), subtitle=self._subtitle())
        )

        self.cancel_button = Gtk.Button(label="Cancel")
        self.cancel_button.connect("clicked", lambda _b: self.close())
        header.pack_start(self.cancel_button)

        self.apply_button = Gtk.Button(label="Review changes")
        self.apply_button.add_css_class("suggested-action")
        self.apply_button.connect("clicked", self._on_apply)
        header.pack_end(self.apply_button)
        toolbar.add_top_bar(header)

        self.warning_label = self._status_label("error")
        self.warning_label.set_visible(False)
        self.error_label = self._status_label("error")
        self.error_label.set_visible(False)
        self.progress_label = self._status_label("caption")
        self.progress_label.add_css_class("dim-label")
        self.progress_label.set_visible(False)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        body.add_css_class("tag-editor")
        body.append(self.warning_label)
        body.append(self.error_label)
        body.append(self.progress_label)

        self._form = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self._form.append(self._build_fields())
        if self._mode == "album":
            self._form.append(self._build_titles())
        if self._mode != "batch":
            self._form.append(self._build_cover())
        body.append(self._form)

        format_label = self._status_label("caption")
        format_label.set_text(FORMAT_NOTE)
        body.append(format_label)

        note = Gtk.Label(label=UNDO_NOTE, xalign=0.0, wrap=True)
        note.add_css_class("tag-editor-note")
        body.append(note)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(700)
        clamp.set_tightening_threshold(620)
        clamp.set_child(body)
        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(clamp)
        toolbar.set_content(scroller)
        self.set_child(toolbar)

        for signal in ("scan-started", "scan-finished"):
            try:
                self._handlers.append(self.library.connect(signal, self._on_scan_state))
            except Exception:
                pass

        if self._mode != "batch":
            self._load_cover_preview()
        self._sync_apply()

    # ------------------------------------------------------------------ setup

    def _title_text(self) -> str:
        if self._mode == "album":
            return "Edit album metadata"
        if self._mode == "batch":
            return f"Edit tags ({len(self._tracks)} tracks)"
        return "Edit metadata"

    def _subtitle(self) -> str:
        if self._mode == "album":
            title = (self.album.title if self.album is not None else "") or "Album"
            return f"{title} • {len(self._tracks)} tracks"
        if self._mode == "batch":
            return "Only ticked fields are written to every selected track"
        track = self._tracks[0] if self._tracks else None
        if track is None:
            return ""
        return " • ".join(
            part for part in (track.title, track.artist, track.album) if part
        )

    @staticmethod
    def _status_label(css: str) -> Gtk.Label:
        label = Gtk.Label(xalign=0.0, wrap=True)
        label.add_css_class(css)
        if css == "error":
            label.add_css_class("caption")
        return label

    def _initial_values(self) -> dict[str, object]:
        if not self._tracks:
            return {name: None for name in FIELD_NAMES}
        first = self._tracks[0]
        if self._mode == "single":
            fields = tagedit.read_fields(first.path)
            return {name: getattr(fields, name) for name in FIELD_NAMES}
        if self._mode == "album":
            values = {name: None for name in FIELD_NAMES}
            values["album"] = self.album.title or ""
            values["album_artist"] = self.album.artist or ""
            values["year"] = self.album.year or first.year
            values["genre"] = first.genre
            values["subgenre"] = first.subgenre
            return values
        # Track carries only the performing artist; use it for album artist too
        # rather than touching every file on the main thread.
        return {
            "title": first.title,
            "artist": first.artist,
            "album_artist": first.artist,
            "album": first.album,
            "track_no": first.track_no,
            "disc_no": first.disc_no,
            "year": first.year,
            "genre": first.genre,
            "subgenre": first.subgenre,
        }

    def _blocking_reasons(self) -> list[str]:
        reasons: list[str] = []
        if not self._tracks:
            return ["No tracks were selected."]
        remote = [t for t in self._tracks if t.stream_url or t.radio]
        if remote:
            reasons.append("Only local files can be edited.")
        unreadable: list[str] = []
        for track in self._tracks:
            if track in remote:
                continue
            path = track.path or ""
            name = os.path.basename(path) or path or "Track"
            if not path or not os.path.isfile(path):
                unreadable.append(f"{name} — file not found")
                continue
            extension = os.path.splitext(path)[1].lower()
            if extension not in tagedit.SUPPORTED_EXTENSIONS:
                label = extension.lstrip(".").upper() or "This"
                unreadable.append(f"{name} — {label} files are read-only in Musika")
        if unreadable:
            reasons.append("These files can't be edited:\n" + "\n".join(unreadable))
        return reasons

    def _scanner_running(self) -> bool:
        scanner = getattr(self.library, "scanner", None)
        return bool(getattr(scanner, "running", False))

    def _build_input(self, name: str, kind: str) -> Gtk.Widget:
        value = self._prefill.get(name)
        if kind == "number":
            low, high = NUMBER_RANGES.get(name, (0, 9999))
            widget = Gtk.SpinButton.new_with_range(low, high, 1)
            widget.set_numeric(True)
            widget.set_halign(Gtk.Align.START)
            widget.set_tooltip_text("0 clears this field")
            try:
                widget.set_value(int(value or 0))
            except (TypeError, ValueError):
                widget.set_value(0)
            return widget
        widget = Gtk.Entry()
        widget.set_hexpand(True)
        widget.set_text("" if value is None else str(value))
        return widget

    def _build_fields(self) -> Gtk.Widget:
        grid = Gtk.Grid(column_spacing=12, row_spacing=10)
        grid.add_css_class("tag-editor-fields")
        grid.set_hexpand(True)
        batch = self._mode == "batch"
        row = 0
        for name, label_text, kind in FIELDS:
            if self._mode == "album" and name not in ALBUM_FIELDS:
                continue
            column = 0
            if batch:
                check = Gtk.CheckButton()
                check.set_valign(Gtk.Align.CENTER)
                check.set_tooltip_text(f"Apply {label_text.lower()} to every track")
                check.connect("toggled", self._on_check_toggled, name)
                self._checks[name] = check
                grid.attach(check, 0, row, 1, 1)
                column = 1
            label = Gtk.Label(label=label_text, xalign=0.0)
            label.set_size_request(96, -1)
            label.set_valign(Gtk.Align.CENTER)
            grid.attach(label, column, row, 1, 1)
            widget = self._build_input(name, kind)
            grid.attach(widget, column + 1, row, 1, 1)
            self._inputs[name] = widget
            if batch:
                widget.set_sensitive(False)
            row += 1
        return grid

    def _build_titles(self) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.add_css_class("tag-editor-fields")
        heading = Gtk.Label(label="Track titles", xalign=0.0)
        heading.add_css_class("heading")
        box.append(heading)
        grid = Gtk.Grid(column_spacing=10, row_spacing=8)
        grid.set_hexpand(True)
        for index, track in enumerate(self._tracks):
            number = Gtk.Label(label=str(track.track_no or index + 1))
            number.add_css_class("caption")
            number.add_css_class("dim-label")
            number.set_xalign(1.0)
            number.set_size_request(28, -1)
            entry = Gtk.Entry()
            entry.set_hexpand(True)
            entry.set_text(track.title or "")
            grid.attach(number, 0, index, 1, 1)
            grid.attach(entry, 1, index, 1, 1)
            self._title_rows.append((track, entry))
        box.append(grid)
        return box

    def _build_cover(self) -> Gtk.Widget:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        row.add_css_class("tag-editor-cover")
        self.cover_picture = Gtk.Picture(can_shrink=True)
        self.cover_picture.set_content_fit(Gtk.ContentFit.COVER)
        self.cover_picture.set_size_request(COVER_SIZE, COVER_SIZE)
        self.cover_picture.set_halign(Gtk.Align.START)
        self.cover_picture.set_valign(Gtk.Align.START)
        row.append(self.cover_picture)

        actions = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        actions.set_valign(Gtk.Align.CENTER)
        choose = Gtk.Button(label="Choose image…")
        choose.connect("clicked", lambda _b: self._choose_cover())
        actions.append(choose)
        remove = Gtk.Button(label="Remove cover")
        remove.connect("clicked", lambda _b: self._remove_cover())
        actions.append(remove)
        caption = Gtk.Label(
            label="A front cover is embedded in each file.",
            xalign=0.0,
            wrap=True,
        )
        caption.add_css_class("caption")
        caption.add_css_class("dim-label")
        caption.set_max_width_chars(30)
        actions.append(caption)
        row.append(actions)
        return row

    # --------------------------------------------------------------- cover art

    def _initial_art(self) -> str | None:
        if self.album is not None and self.album.art_path:
            return self.album.art_path
        for track in self._tracks:
            if track.art_path:
                return track.art_path
        return None

    def _load_cover_preview(self) -> None:
        art = self._initial_art()
        covers = getattr(self.library, "covers", None)
        if not art:
            return
        if covers is not None and hasattr(covers, "texture_async"):
            covers.texture_async(art, COVER_SIZE, self._on_cover_texture)
            return
        try:
            self.cover_picture.set_paintable(Gdk.Texture.new_from_filename(art))
        except GLib.Error:
            pass

    def _on_cover_texture(self, texture) -> None:
        if texture is not None and self._alive and self._cover_action != "remove":
            self.cover_picture.set_paintable(texture)

    def _choose_cover(self) -> None:
        dialog = Gtk.FileDialog(title="Choose a cover image")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        images = Gtk.FileFilter()
        images.set_name("Images (PNG, JPEG)")
        images.add_mime_type("image/png")
        images.add_mime_type("image/jpeg")
        filters.append(images)
        dialog.set_filters(filters)
        dialog.set_default_filter(images)
        dialog.open(self, None, self._on_cover_chosen)

    def _on_cover_chosen(self, dialog: Gtk.FileDialog, result) -> None:
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        if file is None or file.get_path() is None:
            return
        path = file.get_path()
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            self._fail(f"Could not read that image: {exc}")
            return
        mime = mimetypes.guess_type(path)[0] or ""
        if mime not in ("image/png", "image/jpeg"):
            self._fail("Choose a PNG or JPEG image.")
            return
        if not data:
            self._fail("That image file is empty.")
            return
        try:
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
        except GLib.Error:
            self._fail("That image could not be read.")
            return
        self._cover_data = data
        self._cover_mime = mime
        self._cover_action = "set"
        self.error_label.set_visible(False)
        self.cover_picture.set_paintable(texture)

    def _remove_cover(self) -> None:
        # The folder cover is found later, on the worker, so nothing here can
        # decode or touch the files.
        self._cover_data = None
        self._cover_mime = ""
        self._cover_action = "remove"
        self.cover_picture.set_paintable(None)
        self.error_label.set_visible(False)

    # ---------------------------------------------------------------- form state

    def _on_check_toggled(self, check: Gtk.CheckButton, name: str) -> None:
        widget = self._inputs.get(name)
        if widget is not None:
            widget.set_sensitive(check.get_active())

    def _on_scan_state(self, *_args) -> None:
        if self._alive:
            self._sync_apply()

    def _sync_apply(self) -> None:
        if not self._alive:
            return
        self.apply_button.set_sensitive(
            not self._busy and not self._blocking and not self._scanner_running()
        )
        message = ""
        if self._blocking:
            message = "\n".join(self._blocking)
        elif self._scanner_running():
            message = SCANNER_NOTE
        self.warning_label.set_text(message)
        self.warning_label.set_visible(bool(message))

    def _set_busy(
        self, busy: bool, *, lock_dialog: bool = False, note: str = ""
    ) -> None:
        self._busy = busy
        self._form.set_sensitive(not busy)
        self.progress_label.set_text(note if busy else "")
        self.progress_label.set_visible(busy)
        locked = busy and lock_dialog
        self.cancel_button.set_sensitive(not locked)
        self.set_can_close(not locked)
        self._sync_apply()

    def _show_error(self, message: str) -> None:
        self.error_label.set_text(message)
        self.error_label.set_visible(True)

    def _fail(self, message: str) -> None:
        self._set_busy(False)
        self._show_error(message)

    def _toast(self, message: str) -> None:
        toast = getattr(self.win, "toast", None)
        if callable(toast):
            try:
                toast(message)
            except Exception:
                pass

    # ------------------------------------------------------------------ values

    def _value(self, name: str):
        widget = self._inputs.get(name)
        if widget is None:
            return ""
        if name in NUMBER_FIELDS:
            return int(widget.get_value())
        return widget.get_text()

    def _differs(self, name: str, value) -> bool:
        before = self._prefill.get(name)
        if name in NUMBER_FIELDS:
            try:
                return int(value or 0) != int(before or 0)
            except (TypeError, ValueError):
                return True
        return str(value or "").strip() != str(before or "").strip()

    def _collect(self):
        """Build the per-file patches, the album fields and the title edits."""
        if self._mode == "single":
            values = {name: self._value(name) for name in FIELD_NAMES}
            patch = tagedit.TagFields(**values)
            return [(self._tracks[0], patch)], {}, []
        if self._mode == "batch":
            names = [name for name in FIELD_NAMES if self._checks[name].get_active()]
            if not names:
                return [], {}, []
            patch = tagedit.TagFields(**{name: self._value(name) for name in names})
            return [(track, patch) for track in self._tracks], {}, []

        album_fields = {}
        for name in ALBUM_FIELDS:
            value = self._value(name)
            if self._differs(name, value):
                album_fields[name] = value
        titles = []
        for track, entry in self._title_rows:
            text = entry.get_text().strip()
            if text != (track.title or "").strip():
                titles.append((track, text))
        if not album_fields and not titles and not self._cover_action:
            return [], {}, []
        title_by_id = {track.id: text for track, text in titles}
        jobs = []
        for track in self._tracks:
            values = dict(album_fields)
            if track.id in title_by_id:
                values["title"] = title_by_id[track.id]
            jobs.append((track, tagedit.TagFields(**values)))
        return jobs, album_fields, titles

    # ----------------------------------------------------------------- preview

    def _on_apply(self, _button) -> None:
        if self._busy or not self._alive:
            return
        if self._scanner_running():
            self._sync_apply()
            return
        self.error_label.set_visible(False)
        jobs, album_fields, titles = self._collect()
        if not jobs:
            self._show_error(
                "Tick at least one field to change."
                if self._mode == "batch"
                else "There is nothing to change."
            )
            return
        self._pending = (jobs, album_fields, titles)
        self._set_busy(True, note="Checking changes…")
        threading.Thread(
            target=self._preview_worker,
            args=(jobs,),
            daemon=True,
            name="musika-tag-preview",
        ).start()

    def _preview_worker(self, jobs) -> None:
        changes = []
        error = ""
        for track, patch in jobs:
            try:
                changes.append((track, tagedit.preview(track.path, patch)))
            except Exception as exc:
                error = str(exc) or "The tags could not be read."
                break
        GLib.idle_add(self._on_previewed, changes, error)

    def _on_previewed(self, changes, error: str) -> bool:
        if not self._alive:
            return False
        if error:
            self._fail(error)
            self._toast(error)
            return False
        for _track, change in changes:
            if not change.supported:
                message = change.reason or "That file can't be edited."
                self._fail(message)
                self._toast(message)
                return False
        changed = [(track, change) for track, change in changes if change.fields]
        if not changed and not self._cover_action:
            self._fail("There is nothing to change.")
            return False
        # Keep the form locked while the confirmation is open so the preview
        # cannot drift from what gets written.
        self._set_busy(False)
        self._form.set_sensitive(False)
        self.apply_button.set_sensitive(False)
        self._present_review(changed)
        return False

    def _present_review(self, changed) -> None:
        body, cleared = self._review_summary(changed)
        alert = Adw.AlertDialog(heading="Review changes", body=body)
        if cleared:
            note = Gtk.Label(
                label="Cleared: " + ", ".join(cleared), xalign=0.0, wrap=True
            )
            note.add_css_class("tag-editor-review")
            alert.set_extra_child(note)
        alert.add_response("cancel", "Cancel")
        alert.add_response("apply", "Apply changes")
        alert.set_response_appearance("apply", Adw.ResponseAppearance.SUGGESTED)
        alert.set_default_response("cancel")
        alert.set_close_response("cancel")
        alert.connect("response", self._on_review_response)
        alert.present(self)

    def _review_summary(self, changed) -> tuple[str, list[str]]:
        names: list[str] = []
        cleared: list[str] = []
        for _track, change in changed:
            for name, (old, new) in change.fields.items():
                if name not in names:
                    names.append(name)
                label = FIELD_LABELS.get(name, name)
                if new is None and old is not None and label not in cleared:
                    cleared.append(label)
        ordered = [
            FIELD_LABELS[name] for name, _label, _kind in FIELDS if name in names
        ]
        if self._cover_action:
            ordered.append("Cover")
            if self._cover_action == "remove":
                cleared.append("Cover")

        jobs = self._pending[0] if self._pending else []
        files = len(jobs) if self._cover_action else len(changed)
        lines = [f"Update {files} file{'s' if files != 1 else ''}?"]
        if ordered:
            lines += ["", "Fields: " + ", ".join(ordered)]
        if self._cover_action == "set":
            lines += ["", "The front cover is replaced in every listed file."]
        elif self._cover_action == "remove":
            lines += ["", "The embedded front cover is removed from every listed file."]
        return "\n".join(lines), cleared

    def _on_review_response(self, _dialog, response: str) -> None:
        if not self._alive:
            return
        if response != "apply":
            self._pending = None
            self._set_busy(False)
            return
        self._start_write()

    def _start_write(self) -> None:
        self._set_busy(True, lock_dialog=True, note="Writing tags…")
        threading.Thread(
            target=self._write_worker, daemon=True, name="musika-tag-write"
        ).start()

    # ------------------------------------------------------------------- write

    def _cover_tracks(self) -> list:
        if self._mode == "album" and self.album is not None:
            try:
                tracks = self.library.db.album_tracks(self.album.id)
            except Exception:
                tracks = []
            if tracks:
                return list(tracks)
        return list(self._tracks)

    def _embed_cover_file(self) -> str:
        if not self._cover_data:
            raise tagedit.TagWriteError("The cover image is empty")
        if self._mode == "album" and self.album is not None:
            key = self.album.id
        else:
            track = self._tracks[0]
            key = track.album_id or track.id
        target = Path(self.library.cover_dir) / (
            f"embedded-{key}{art_extension(self._cover_mime)}"
        )
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(self._cover_data)
        return str(target)

    def _write_worker(self) -> None:
        jobs, album_fields, titles = self._pending or ([], {}, [])
        db = self.library.db
        batch_id = uuid.uuid4().hex
        written: set[str] = set()
        art_changed = bool(self._cover_action)
        cache_path = ""

        def report(message: str):
            return GLib.idle_add(
                self._on_written, len(written), message, art_changed
            )

        try:
            # Re-check: a scan may have started while the preview was open.
            if self._scanner_running():
                return report(
                    "The library scanner started — nothing was written."
                )

            if self._cover_action:
                cover_tracks = self._cover_tracks()
                if not cover_tracks:
                    return report("There are no files to write a cover to.")
                if self._cover_action == "set":
                    cache_path = self._embed_cover_file()
                else:
                    cache_path = (
                        find_folder_art(os.path.dirname(cover_tracks[0].path)) or ""
                    )
                for track in cover_tracks:
                    if self._scanner_running():
                        return report(
                            "The library scanner started — stopped before every "
                            "cover was written."
                        )
                    if self._cover_action == "set":
                        tagedit.write_cover(
                            track.path,
                            self._cover_data or b"",
                            self._cover_mime,
                            batch_id=batch_id,
                        )
                    else:
                        tagedit.remove_cover(track.path, batch_id=batch_id)
                    written.add(track.path)

            for track, patch in jobs:
                if self._scanner_running():
                    return report(
                        "The library scanner started — stopped after "
                        f"{len(written)} file{'s' if len(written) != 1 else ''}."
                    )
                change = tagedit.apply(
                    track.path, patch, batch_id=batch_id, allowed_dirs=None
                )
                if not change.fields:
                    continue
                written.add(track.path)
                if self._mode == "album":
                    # Album fields go to the album row once, below.
                    continue
                fields = {
                    name: CLEARED_VALUES.get(name, "") if new is None else new
                    for name, (_old, new) in change.fields.items()
                }
                if db.update_track_metadata(track.id, fields) is None:
                    return report(
                        f"{os.path.basename(track.path)} is no longer in the "
                        "library; the remaining files were left alone."
                    )

            # A cover-only edit changes no tags, so the art path cannot ride on
            # the change dictionary above. Album mode does this with the album
            # sync below; single mode needs its own update.
            if self._mode != "album" and self._cover_action and self._tracks:
                track = self._tracks[0]
                if db.update_track_metadata(track.id, {"art_path": cache_path}) is None:
                    return report(
                        f"{os.path.basename(track.path)} is no longer in the "
                        "library; the cover was written but the library was not."
                    )

            if self._mode == "album" and self.album is not None:
                fields = dict(album_fields)
                if self._cover_action:
                    fields["art_path"] = cache_path
                if fields:
                    if db.update_album_metadata(self.album.id, fields) == 0:
                        return report(
                            "The album is no longer in the library; the audio "
                            "files were updated but the library was not."
                        )
                for track, title in titles:
                    if db.update_track_metadata(track.id, {"title": title}) is None:
                        return report(
                            f"{os.path.basename(track.path)} is no longer in the "
                            "library; the remaining titles were left alone."
                        )
        except tagedit.TagWriteError as exc:
            return report(str(exc) or "The tag write was refused.")
        except Exception as exc:
            return report(str(exc) or "The tag write failed.")

        return report("")

    def _on_written(self, count: int, error: str, art_changed: bool) -> bool:
        if not self._alive:
            return False
        self._pending = None
        self._set_busy(False)

        if error:
            files = "file" if count == 1 else "files"
            message = (
                f"Updated {count} {files}, then stopped: {error}"
                if count
                else f"Nothing was written: {error}"
            )
            if count:
                self._refresh_library(art_changed)
            self._show_error(message)
            self._toast(message)
            return False

        self._toast(f"Updated {count} file{'s' if count != 1 else ''}")
        self._refresh_library(art_changed)
        self.close()
        return False

    def _refresh_library(self, art_changed: bool) -> None:
        if art_changed:
            covers = getattr(self.library, "covers", None)
            if covers is not None and hasattr(covers, "clear"):
                covers.clear()
        emit = getattr(self.library, "emit", None)
        if callable(emit):
            try:
                emit("changed")
            except Exception:
                pass

    # --------------------------------------------------------------- lifecycle

    def _on_closed(self, *_args) -> None:
        self._alive = False
        for handler in self._handlers:
            try:
                self.library.disconnect(handler)
            except Exception:
                pass
        self._handlers = []
