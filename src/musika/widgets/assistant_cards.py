"""Widgets the assistant drops into the chat for structured tool results.

Three shapes, all built from a plain dict (see musika.suggest):

* tracks   — a list of songs with Play all/Queue all actions
* playlist — a proposal that only becomes a playlist when the user saves it
* links    — YouTube results that can be streamed inside the player
"""

from __future__ import annotations

import hashlib
import os
import threading
import urllib.request
from typing import Optional, Sequence

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk, Pango

from ..config import cache_dir
from ..models import format_duration

THUMB_WIDTH = 104
THUMB_HEIGHT = 58


def _ellipsize(label: Gtk.Label, chars: int) -> None:
    label.set_ellipsize(Pango.EllipsizeMode.END)
    label.set_max_width_chars(chars)
    label.set_xalign(0.0)


def open_external(url: str) -> bool:
    try:
        return Gio.AppInfo.launch_default_for_uri(url, None)
    except GLib.Error:
        return False


def copy_to_clipboard(widget: Gtk.Widget, text: str) -> None:
    display = widget.get_display() or Gdk.Display.get_default()
    if display is not None:
        display.get_clipboard().set(text)


def _card_shell(icon_name: str, title: str, subtitle: str) -> tuple[Gtk.Box, Gtk.Box]:
    card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    card.add_css_class("assistant-card")

    header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    header.add_css_class("assistant-card-header")
    image = Gtk.Image(icon_name=icon_name, pixel_size=20)
    image.add_css_class("accent")
    header.append(image)

    titles = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
    heading = Gtk.Label(label=title)
    heading.add_css_class("heading")
    _ellipsize(heading, 48)
    titles.append(heading)
    if subtitle:
        sub = Gtk.Label(label=subtitle)
        sub.add_css_class("caption")
        sub.add_css_class("dim-label")
        _ellipsize(sub, 60)
        titles.append(sub)
    header.append(titles)
    card.append(header)
    return card, titles


def _rows_container() -> Gtk.Box:
    rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
    rows.add_css_class("assistant-card-rows")
    return rows


def _song_row(
    number: int,
    title: str,
    subtitle: str,
    duration_text: str,
    on_activate,
) -> Gtk.Button:
    row = Gtk.Button()
    row.add_css_class("flat")
    row.add_css_class("assistant-card-row")
    row.set_tooltip_text(f"Play {title}")
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
    box.set_margin_top(4)
    box.set_margin_bottom(4)

    index = Gtk.Label(label=str(number))
    index.add_css_class("caption")
    index.add_css_class("dim-label")
    index.set_size_request(18, -1)
    index.set_xalign(1.0)
    box.append(index)

    info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True)
    heading = Gtk.Label(label=title)
    heading.add_css_class("body")
    _ellipsize(heading, 44)
    info.append(heading)
    if subtitle:
        sub = Gtk.Label(label=subtitle)
        sub.add_css_class("caption")
        sub.add_css_class("dim-label")
        _ellipsize(sub, 52)
        info.append(sub)
    box.append(info)

    if duration_text:
        length = Gtk.Label(label=duration_text)
        length.add_css_class("caption")
        length.add_css_class("dim-label")
        box.append(length)

    row.set_child(box)
    if on_activate is not None:
        row.connect("clicked", on_activate)
    return row


def _footer(card: Gtk.Box) -> Gtk.Box:
    footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
    footer.add_css_class("assistant-card-footer")
    card.append(footer)
    return footer


def _button(label: str, icon_name: str, css: Optional[str] = None) -> Gtk.Button:
    button = Gtk.Button()
    box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
    box.append(Gtk.Image(icon_name=icon_name, pixel_size=14))
    box.append(Gtk.Label(label=label))
    button.set_child(box)
    button.add_css_class("pill")
    if css:
        button.add_css_class(css)
    return button


class TracksCard(Gtk.Box):
    """A read-only list of songs."""

    def __init__(self, window, library, payload: dict) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self._tracks = self._resolve(payload.get("track_ids") or [])
        card, _titles = _card_shell(
            "view-list-symbolic",
            payload.get("title") or "Suggestions",
            payload.get("subtitle") or "",
        )
        self.append(card)

        rows = _rows_container()
        for index, track in enumerate(self._tracks):
            rows.append(
                _song_row(
                    index + 1,
                    track.title or "Untitled",
                    " • ".join(p for p in (track.artist, track.album) if p),
                    format_duration(track.duration),
                    lambda _b, i=index: self._play(i),
                )
            )
        card.append(rows)

        if self._tracks:
            footer = _footer(card)
            play = _button("Play all", "media-playback-start-symbolic", "suggested-action")
            play.connect("clicked", lambda _b: self._play(0))
            footer.append(play)
            queue = _button("Queue all", "list-add-symbolic")
            queue.connect("clicked", lambda _b: self._queue())
            footer.append(queue)

    def _resolve(self, track_ids: Sequence[int]) -> list:
        ids = [int(i) for i in track_ids if isinstance(i, int)]
        if not ids:
            return []
        by_id = {track.id: track for track in self.library.db.tracks_by_ids(ids)}
        return [by_id[i] for i in ids if i in by_id]

    def _play(self, index: int) -> None:
        if self._tracks:
            self.win.play_tracks(self._tracks, index)

    def _queue(self) -> None:
        if self._tracks:
            self.win.player.enqueue(self._tracks)
            self.win.toast(f"Queued {len(self._tracks)} songs")


class PlaylistCard(Gtk.Box):
    """A playlist draft with a Save button; nothing is written until then."""

    def __init__(self, window, library, payload: dict) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.name = (payload.get("name") or "New playlist").strip() or "New playlist"
        self._tracks = self._resolve(payload.get("track_ids") or [])
        self._saved_id: Optional[int] = None

        card, _titles = _card_shell(
            "view-list-symbolic",
            f"Playlist idea: {self.name}",
            payload.get("subtitle") or "",
        )
        self.append(card)

        if payload.get("description"):
            note = Gtk.Label(label=str(payload["description"]))
            note.add_css_class("caption")
            note.add_css_class("dim-label")
            note.set_xalign(0.0)
            note.set_wrap(True)
            note.set_margin_start(12)
            note.set_margin_end(12)
            note.set_margin_bottom(4)
            card.append(note)

        rows = _rows_container()
        for index, track in enumerate(self._tracks):
            rows.append(
                _song_row(
                    index + 1,
                    track.title or "Untitled",
                    " • ".join(p for p in (track.artist, track.album) if p),
                    format_duration(track.duration),
                    lambda _b, i=index: self._preview(i),
                )
            )
        card.append(rows)

        self.footer = _footer(card)
        self._build_actions()

    def _resolve(self, track_ids: Sequence[int]) -> list:
        ids = [int(i) for i in track_ids if isinstance(i, int)]
        if not ids:
            return []
        by_id = {track.id: track for track in self.library.db.tracks_by_ids(ids)}
        return [by_id[i] for i in ids if i in by_id]

    def _build_actions(self) -> None:
        self._clear_footer()
        if not self._tracks:
            note = Gtk.Label(label="No matching songs in the library")
            note.add_css_class("caption")
            note.add_css_class("dim-label")
            self.footer.append(note)
            return
        save = _button("Save playlist", "document-save-symbolic", "suggested-action")
        save.connect("clicked", lambda _b: self._save())
        self.footer.append(save)
        play = _button("Play", "media-playback-start-symbolic")
        play.connect("clicked", lambda _b: self.win.play_tracks(self._tracks, 0))
        self.footer.append(play)
        dismiss = _button("Not this time", "window-close-symbolic")
        dismiss.connect("clicked", lambda _b: self._dismiss())
        self.footer.append(dismiss)

    def _clear_footer(self) -> None:
        while (child := self.footer.get_first_child()) is not None:
            self.footer.remove(child)

    def _preview(self, index: int) -> None:
        self.win.play_tracks(self._tracks, index)

    def _save(self) -> None:
        if self._saved_id is not None or not self._tracks:
            return
        db = self.library.db
        existing = {playlist.name.casefold() for playlist in db.playlists()}
        self._saved_id = db.create_playlist(self.name)
        for track in self._tracks:
            db.add_to_playlist(self._saved_id, track.id)
        self.library.emit("changed")
        self.win.toast(
            f"Saved “{self.name}” with {len(self._tracks)} songs"
            if self.name.casefold() not in existing
            else f"Saved “{self.name}”"
        )
        self._clear_footer()
        saved = Gtk.Label(label=f"Saved to Playlists • {len(self._tracks)} songs")
        saved.add_css_class("caption")
        saved.add_css_class("accent")
        self.footer.append(saved)
        open_button = _button("Open", "go-next-symbolic")
        open_button.connect(
            "clicked", lambda _b: self.win.open_playlist(self._saved_id)
        )
        self.footer.append(open_button)

    def _dismiss(self) -> None:
        self._clear_footer()
        note = Gtk.Label(label="Dismissed — nothing saved")
        note.add_css_class("caption")
        note.add_css_class("dim-label")
        self.footer.append(note)


class PlaylistEditCard(Gtk.Box):
    """Proposed additions/removals for an existing playlist.

    Nothing reaches the database until the user clicks Apply, so a bad
    suggestion is one click away from being ignored rather than permanent.
    """

    def __init__(self, window, library, payload: dict) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.playlist_id = int(payload.get("playlist_id") or 0)
        self.name = (payload.get("name") or "Playlist").strip() or "Playlist"
        self._additions = self._resolve(payload.get("additions") or [])
        self._removals = self._resolve(payload.get("removals") or [])
        self._applied = False

        card, _titles = _card_shell(
            "document-edit-symbolic",
            f"Update playlist: {self.name}",
            payload.get("subtitle") or "",
        )
        self.append(card)

        if payload.get("note"):
            note = Gtk.Label(label=str(payload["note"]))
            note.add_css_class("caption")
            note.add_css_class("dim-label")
            note.set_xalign(0.0)
            note.set_wrap(True)
            note.set_margin_start(12)
            note.set_margin_end(12)
            note.set_margin_bottom(4)
            card.append(note)

        if self._additions:
            card.append(_section_label("Add"))
            rows = _rows_container()
            for track in self._additions:
                rows.append(self._change_row(track, "+", False))
            card.append(rows)

        if self._removals:
            card.append(_section_label("Remove"))
            rows = _rows_container()
            for track in self._removals:
                rows.append(self._change_row(track, "−", True))
            card.append(rows)

        self.footer = _footer(card)
        self._build_actions()

    def _resolve(self, items: Sequence[dict]) -> list:
        ids = [
            int(item["id"])
            for item in items
            if isinstance(item, dict) and isinstance(item.get("id"), int)
        ]
        if not ids:
            return []
        by_id = {track.id: track for track in self.library.db.tracks_by_ids(ids)}
        return [by_id[i] for i in ids if i in by_id]

    def _change_row(self, track, symbol: str, removed: bool) -> Gtk.Button:
        row = Gtk.Button()
        row.add_css_class("flat")
        row.add_css_class("assistant-card-row")
        row.set_tooltip_text(f"Preview {track.title or 'song'}")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_top(4)
        box.set_margin_bottom(4)

        mark = Gtk.Label(label=symbol)
        mark.add_css_class("caption")
        mark.add_css_class("dim-label" if removed else "accent")
        mark.set_size_request(18, -1)
        mark.set_xalign(1.0)
        box.append(mark)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True)
        title = Gtk.Label()
        if removed:
            title.set_markup(
                f"<s>{GLib.markup_escape_text(track.title or 'Untitled')}</s>"
            )
            title.add_css_class("dim-label")
        else:
            title.set_text(track.title or "Untitled")
        title.add_css_class("body")
        _ellipsize(title, 44)
        info.append(title)
        subtitle = " • ".join(p for p in (track.artist, track.album) if p)
        if subtitle:
            sub = Gtk.Label(label=subtitle)
            sub.add_css_class("caption")
            sub.add_css_class("dim-label")
            _ellipsize(sub, 52)
            info.append(sub)
        box.append(info)

        length = Gtk.Label(label=format_duration(track.duration))
        length.add_css_class("caption")
        length.add_css_class("dim-label")
        box.append(length)

        row.set_child(box)
        row.connect("clicked", lambda _b, t=track: self.win.play_tracks([t], 0))
        return row

    def _build_actions(self) -> None:
        self._clear_footer()
        apply = _button("Apply changes", "document-save-symbolic", "suggested-action")
        apply.connect("clicked", lambda _b: self._apply())
        self.footer.append(apply)
        preview = _button("Preview", "media-playback-start-symbolic")
        preview.connect("clicked", lambda _b: self._preview())
        self.footer.append(preview)
        dismiss = _button("Not this time", "window-close-symbolic")
        dismiss.connect("clicked", lambda _b: self._dismiss())
        self.footer.append(dismiss)

    def _clear_footer(self) -> None:
        while (child := self.footer.get_first_child()) is not None:
            self.footer.remove(child)

    def _preview(self) -> None:
        if self.library.db.playlist(self.playlist_id) is None:
            self.win.toast("That playlist no longer exists")
            return
        current = self.library.db.playlist_tracks(self.playlist_id)
        removed = {track.id for track in self._removals}
        existing = {track.id for track in current}
        tracks = [track for track in current if track.id not in removed]
        tracks += [track for track in self._additions if track.id not in existing]
        if tracks:
            self.win.play_tracks(tracks, 0)

    def _apply(self) -> None:
        if self._applied:
            return
        db = self.library.db
        if db.playlist(self.playlist_id) is None:
            self.win.toast("That playlist no longer exists")
            return
        for track in self._additions:
            db.add_to_playlist(self.playlist_id, track.id)
        for track in self._removals:
            db.remove_from_playlist(self.playlist_id, track.id)
        self._applied = True
        self.library.emit("changed")

        bits = []
        if self._additions:
            bits.append(f"{len(self._additions)} added")
        if self._removals:
            bits.append(f"{len(self._removals)} removed")
        self.win.toast(f"Updated “{self.name}” • " + " • ".join(bits))

        self._clear_footer()
        saved = Gtk.Label(label=f"Applied • {' • '.join(bits)}")
        saved.add_css_class("caption")
        saved.add_css_class("accent")
        self.footer.append(saved)
        open_button = _button("Open", "go-next-symbolic")
        open_button.connect(
            "clicked", lambda _b: self.win.open_playlist(self.playlist_id)
        )
        self.footer.append(open_button)

    def _dismiss(self) -> None:
        self._clear_footer()
        note = Gtk.Label(label="Dismissed — playlist unchanged")
        note.add_css_class("caption")
        note.add_css_class("dim-label")
        self.footer.append(note)


def _section_label(text: str) -> Gtk.Label:
    label = Gtk.Label(label=text)
    label.add_css_class("caption")
    label.add_css_class("dim-label")
    label.set_xalign(0.0)
    label.set_margin_start(14)
    label.set_margin_top(6)
    return label


# ------------------------------------------------------------------ links


def _thumb_path(url: str) -> Optional[str]:
    if not url:
        return None
    digest = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
    return str(cache_dir() / "youtube" / f"{digest}.img")


def _load_thumb(picture: Gtk.Picture, url: str) -> None:
    path = _thumb_path(url)
    if not path:
        return

    def apply(file_path: str) -> bool:
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
                file_path, THUMB_WIDTH * 2, THUMB_HEIGHT * 2, True
            )
        except GLib.Error:
            return False
        picture.set_paintable(Gdk.Texture.new_for_pixbuf(pixbuf))
        return False

    if os.path.isfile(path):
        apply(path)
        return

    def work() -> None:
        try:
            request = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (Musika)"}
            )
            with urllib.request.urlopen(request, timeout=12) as response:
                data = response.read(4_000_000)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = f"{path}.{threading.get_ident()}.tmp"
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, path)
        except Exception:
            return
        GLib.idle_add(apply, path)

    threading.Thread(target=work, name="musika-thumb", daemon=True).start()


class LinksCard(Gtk.Box):
    """YouTube search results, playable in-app."""

    def __init__(self, window, library, payload: dict) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        items = [item for item in payload.get("items") or [] if item.get("url")]
        card, _titles = _card_shell(
            "video-display-symbolic",
            f"On YouTube: {payload.get('query') or 'results'}",
            payload.get("subtitle") or "",
        )
        self.append(card)

        rows = _rows_container()
        for item in items:
            rows.append(self._link_row(item))
        card.append(rows)

        if not items:
            note = Gtk.Label(label="Nothing found")
            note.add_css_class("caption")
            note.add_css_class("dim-label")
            card.append(note)

    def _link_row(self, item: dict) -> Gtk.Box:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.add_css_class("assistant-card-row")
        row.set_margin_top(4)
        row.set_margin_bottom(4)

        thumb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        thumb.add_css_class("yt-thumb")
        thumb.set_size_request(THUMB_WIDTH, THUMB_HEIGHT)
        thumb.set_overflow(Gtk.Overflow.HIDDEN)
        picture = Gtk.Picture(can_shrink=True)
        picture.set_content_fit(Gtk.ContentFit.COVER)
        thumb.append(picture)
        thumb.set_valign(Gtk.Align.CENTER)
        row.append(thumb)
        if item.get("thumbnail"):
            _load_thumb(picture, str(item["thumbnail"]))

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        info.set_valign(Gtk.Align.CENTER)
        title = Gtk.Label(label=str(item.get("title") or "Untitled"))
        title.add_css_class("body")
        _ellipsize(title, 46)
        info.append(title)

        meta_bits = [
            str(item.get("channel") or ""),
            str(item.get("duration_text") or ""),
            str(item.get("views_text") or ""),
        ]
        meta = " • ".join(bit for bit in meta_bits if bit)
        if item.get("kind") == "playlist":
            meta = "Playlist" + (f" • {meta}" if meta else "")
        if meta:
            sub = Gtk.Label(label=meta)
            sub.add_css_class("caption")
            sub.add_css_class("dim-label")
            _ellipsize(sub, 54)
            info.append(sub)
        row.append(info)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        actions.set_valign(Gtk.Align.CENTER)
        play = Gtk.Button(icon_name="media-playback-start-symbolic")
        play.add_css_class("flat")
        play.add_css_class("circular")
        play.set_tooltip_text(
            "Play playlist in Musika" if item.get("kind") == "playlist" else "Stream in Musika"
        )
        play.connect("clicked", lambda _b, url=item["url"]: self._play(url))
        actions.append(play)

        copy = Gtk.Button(icon_name="edit-copy-symbolic")
        copy.add_css_class("flat")
        copy.add_css_class("circular")
        copy.set_tooltip_text("Copy link")
        copy.connect(
            "clicked",
            lambda _b, url=item["url"]: self._copy(url),
        )
        actions.append(copy)

        open_button = Gtk.Button(icon_name="external-link-symbolic")
        open_button.add_css_class("flat")
        open_button.add_css_class("circular")
        open_button.set_tooltip_text("Open on YouTube")
        open_button.connect(
            "clicked", lambda _b, url=item["url"]: open_external(url)
        )
        actions.append(open_button)
        row.append(actions)
        return row

    def _play(self, url: str) -> None:
        self.win.play_online(url)

    def _copy(self, url: str) -> None:
        copy_to_clipboard(self, url)
        self.win.toast("Link copied")


def build_card(window, library, payload: dict) -> Optional[Gtk.Widget]:
    kind = payload.get("card")
    if kind == "tracks":
        return TracksCard(window, library, payload)
    if kind == "playlist":
        return PlaylistCard(window, library, payload)
    if kind == "playlist_edit":
        return PlaylistEditCard(window, library, payload)
    if kind == "links":
        return LinksCard(window, library, payload)
    return None
