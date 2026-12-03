"""Listening suggestions and the optional Ask Musika helper.

The dialog is opened from the player bar. Everything local — suggested next,
more like this and the mixes — is computed from the SQLite library before the
dialog is shown, so it works with no OpenCode install and no API key. Ask
Musika is a single Assistant run that renders its card inline; a failure only
adds a short message and leaves the local rows alone.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import Adw, Gtk, Pango

from .. import recommend
from ..assistant import Assistant
from .assistant_cards import build_card
from .artist_link import ArtistLink
from .cover import Cover

SUGGESTION_LIMIT = 5
RELATED_LIMIT = 8
MIX_LIMIT = 4
RECENT_PROMPT_LIMIT = 10


def _ellipsize(label: Gtk.Label, chars: int) -> None:
    label.set_ellipsize(Pango.EllipsizeMode.END)
    label.set_max_width_chars(chars)
    label.set_xalign(0.0)


def _compact_error(message: str) -> str:
    text = " ".join((message or "").split())
    if not text:
        return "Ask Musika didn't finish. Local suggestions still work."
    if "not found" in text.casefold():
        return "Ask Musika needs OpenCode. Local suggestions still work."
    return text if len(text) <= 160 else text[:157] + "…"


class ListeningDialog(Adw.Dialog):
    """Compact 'what next?' dialog for the current queue."""

    __gtype_name__ = "MusikaListeningDialog"

    def __init__(self, window, library, player=None) -> None:
        super().__init__(title="Listening")
        self.win = window
        self.library = library
        self.player = player if player is not None else getattr(window, "player", None)
        self._alive = True
        self._assistant = None
        self._ask_seen: set[int] = set()
        self._ask_blocked: set[int] = set()
        self._more_tracks: list = []

        self.connect("closed", self._on_closed)
        self.set_content_width(720)
        self.set_content_height(640)

        self._current = self.player.current if self.player is not None else None
        self._queue = list(self.player.queue) if self.player is not None else []

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        subtitle = "Nothing playing"
        if self._current is not None:
            subtitle = " • ".join(
                p for p in (self._current.title, self._current.artist) if p
            )
        self.header_title = Adw.WindowTitle(title="Listening", subtitle=subtitle)
        header.set_title_widget(self.header_title)
        toolbar.add_top_bar(header)

        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        clamp = Adw.Clamp()
        clamp.set_maximum_size(680)
        clamp.set_tightening_threshold(600)

        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.body.add_css_class("listening-dialog")
        self.body.set_margin_top(14)
        self.body.set_margin_bottom(18)
        self.body.set_margin_start(16)
        self.body.set_margin_end(16)
        clamp.set_child(self.body)
        scroller.set_child(clamp)
        toolbar.set_content(scroller)
        self.set_child(toolbar)

        self._build_now_playing()
        self._build_actions()
        self._build_suggested()
        self._build_related()
        self._build_ask()

    # ------------------------------------------------------------- local data

    def _exclude_ids(self) -> set[int]:
        queue = list(self.player.queue) if self.player is not None else self._queue
        current = (
            self.player.current if self.player is not None else self._current
        )
        ids = {t.id for t in queue if t.id is not None}
        if current is not None and current.id is not None:
            ids.add(current.id)
        return ids

    def _cover(self, art_path: str | None, size: int) -> Gtk.Widget:
        covers = getattr(self.library, "covers", None)
        if covers is None:
            return Gtk.Image(
                icon_name="audio-x-generic-symbolic",
                pixel_size=max(16, int(size * 0.4)),
            )
        cover = Cover(covers, size, async_load=True)
        cover.set_art(art_path)
        return cover

    # ---------------------------------------------------------------- widgets

    def _build_now_playing(self) -> None:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.add_css_class("listening-row")
        box.set_margin_start(2)
        box.set_margin_end(2)

        current = self._current
        box.append(self._cover(current.art_path if current else None, 56))

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, hexpand=True)
        title = Gtk.Label(label=(current.title if current else "") or "Nothing playing")
        title.add_css_class("heading")
        _ellipsize(title, 48)
        info.append(title)

        details = ""
        if current is not None:
            details = " • ".join(p for p in (current.artist, current.album) if p)
        if not details:
            details = "Play something and suggestions will follow"
        subtitle = Gtk.Label(label=details)
        subtitle.add_css_class("caption")
        subtitle.add_css_class("dim-label")
        _ellipsize(subtitle, 64)
        info.append(subtitle)
        box.append(info)

        self.body.append(box)

    def _build_actions(self) -> None:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_margin_top(2)
        row.set_margin_bottom(2)

        self.more_button = Gtk.Button(label="More like this")
        self.more_button.set_tooltip_text("Queue eight related songs next")
        self.more_button.connect("clicked", lambda _b: self._queue_more_next())
        row.append(self.more_button)

        self.mix_button = Gtk.MenuButton(label="Start a mix")
        self.mix_button.set_tooltip_text("Replace the queue with a local mix")
        self.mix_button.set_popover(self._mix_popover())
        row.append(self.mix_button)

        self.ask_button = Gtk.Button(label="Ask Musika")
        self.ask_button.set_tooltip_text("Ask the assistant for eight songs")
        self.ask_button.connect("clicked", lambda _b: self._ask())
        row.append(self.ask_button)

        self.body.append(row)

    def _mix_popover(self) -> Gtk.Popover:
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        mixes = []
        try:
            mixes = recommend.available_mixes(self.library.db, limit=MIX_LIMIT)
        except Exception:
            mixes = []

        if not mixes:
            empty = Gtk.Label(label="Mixes appear once there is some listening history")
            empty.add_css_class("caption")
            empty.add_css_class("dim-label")
            empty.set_wrap(True)
            empty.set_max_width_chars(32)
            empty.set_margin_top(6)
            empty.set_margin_bottom(6)
            empty.set_margin_start(8)
            empty.set_margin_end(8)
            box.append(empty)
            self.mix_button.set_sensitive(False)
        else:
            for mix in mixes:
                button = Gtk.Button()
                button.add_css_class("flat")
                button.set_tooltip_text(mix.subtitle or mix.title)
                content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
                heading = Gtk.Label(label=mix.title)
                heading.set_xalign(0.0)
                _ellipsize(heading, 28)
                content.append(heading)
                if mix.subtitle:
                    sub = Gtk.Label(label=mix.subtitle)
                    sub.add_css_class("caption")
                    sub.add_css_class("dim-label")
                    _ellipsize(sub, 36)
                    content.append(sub)
                button.set_child(content)
                button.connect(
                    "clicked",
                    lambda _b, m=mix: self._play_mix(m),
                )
                box.append(button)

        popover.set_child(box)
        return popover

    def _section(self, title: str, tracks: list, empty_text: str) -> Gtk.Box:
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        section.add_css_class("listening-section")

        heading = Gtk.Label(label=title)
        heading.add_css_class("listening-section-title")
        heading.set_xalign(0.0)
        section.append(heading)

        if not tracks:
            empty = Gtk.Label(label=empty_text)
            empty.add_css_class("caption")
            empty.add_css_class("dim-label")
            empty.set_xalign(0.0)
            empty.set_wrap(True)
            empty.set_margin_start(8)
            empty.set_margin_top(4)
            empty.set_margin_bottom(4)
            section.append(empty)
            return section

        for index, track in enumerate(tracks):
            section.append(self._row(tracks, index))

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        footer.set_margin_start(8)
        footer.set_margin_top(4)
        queue_all = Gtk.Button()
        queue_all.set_child(
            Adw.ButtonContent(icon_name="list-add-symbolic", label="Queue all")
        )
        queue_all.set_tooltip_text(f"Queue all {len(tracks)} songs")
        queue_all.connect("clicked", lambda _b, ts=list(tracks): self._queue_all(ts))
        footer.append(queue_all)
        section.append(footer)
        return section

    def _row(self, tracks: list, index: int) -> Gtk.Box:
        track = tracks[index]
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.add_css_class("listening-row")
        if (
            self._current is not None
            and track.id is not None
            and track.id == self._current.id
        ):
            row.add_css_class("playing")

        row.append(self._cover(track.art_path, 38))

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True)
        title = Gtk.Label(label=track.title or "Untitled")
        title.add_css_class("body")
        _ellipsize(title, 46)
        info.append(title)
        artist = ArtistLink(
            self.win,
            name=track.artist or "",
            artist_id=track.artist_id,
            ellipsize_chars=52,
        )
        artist.add_css_class("caption")
        info.append(artist)
        row.append(info)

        duration = Gtk.Label(label=track.duration_text)
        duration.add_css_class("caption")
        duration.add_css_class("dim-label")
        row.append(duration)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        play = Gtk.Button(icon_name="media-playback-start-symbolic")
        play.add_css_class("flat")
        play.set_tooltip_text(f"Play {track.title or 'this song'}")
        play.connect(
            "clicked",
            lambda _b, ts=list(tracks), i=index: self._play(ts, i),
        )
        actions.append(play)

        queue = Gtk.Button(icon_name="list-add-symbolic")
        queue.add_css_class("flat")
        queue.set_tooltip_text(f"Queue {track.title or 'this song'}")
        queue.connect("clicked", lambda _b, t=track: self._queue_one(t))
        actions.append(queue)
        row.append(actions)
        return row

    def _build_suggested(self) -> None:
        try:
            tracks = recommend.queue_suggestions(
                self.library.db,
                limit=SUGGESTION_LIMIT,
                exclude_ids=self._exclude_ids(),
            )
        except Exception:
            tracks = []
        self.body.append(
            self._section(
                "Suggested next",
                tracks,
                "Nothing to suggest yet. Play a few songs first.",
            )
        )

    def _build_related(self) -> None:
        try:
            tracks = recommend.more_like(
                self.library.db,
                self._current,
                limit=RELATED_LIMIT,
                exclude_ids=self._exclude_ids(),
            )
        except Exception:
            tracks = []
        self._more_tracks = tracks
        self.body.append(
            self._section(
                "More like this",
                tracks,
                "Play something and this fills with related tracks.",
            )
        )
        self.more_button.set_sensitive(bool(tracks))

    def _build_ask(self) -> None:
        section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        section.add_css_class("listening-section")

        heading = Gtk.Label(label="Ask Musika")
        heading.add_css_class("listening-section-title")
        heading.set_xalign(0.0)
        section.append(heading)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        controls.set_margin_start(8)
        self.ask_song_button = Gtk.Button()
        self.ask_song_button.set_child(
            Adw.ButtonContent(
                icon_name="applications-science-symbolic",
                label="Ask for the next 8 songs",
            )
        )
        self.ask_song_button.set_tooltip_text(
            "Let the assistant pick eight library songs from your listening"
        )
        self.ask_song_button.connect("clicked", lambda _b: self._ask())
        controls.append(self.ask_song_button)

        self.ask_spinner = Gtk.Spinner()
        self.ask_spinner.set_visible(False)
        controls.append(self.ask_spinner)
        section.append(controls)

        self.ask_status = Gtk.Label(label="")
        self.ask_status.add_css_class("caption")
        self.ask_status.add_css_class("dim-label")
        self.ask_status.set_xalign(0.0)
        self.ask_status.set_wrap(True)
        self.ask_status.set_margin_start(8)
        self.ask_status.set_visible(False)
        section.append(self.ask_status)

        self.ask_results = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.ask_results.set_margin_top(2)
        section.append(self.ask_results)
        self.body.append(section)

    # ------------------------------------------------------------- actions

    def _play(self, tracks: list, index: int) -> None:
        if not tracks:
            return
        self.win.play_tracks(list(tracks), index)

    def _play_mix(self, mix) -> None:
        if not mix.tracks:
            return
        self.mix_button.popdown()
        self.win.play_tracks(list(mix.tracks), 0)
        self.win.toast(f"Playing {mix.title}")

    def _queue_one(self, track) -> None:
        player = self.player
        if player is None or track is None:
            return
        player.enqueue([track])
        if hasattr(self.win, "toast"):
            self.win.toast(f"Queued {track.title or 'song'}")

    def _queue_all(self, tracks: list) -> None:
        player = self.player
        if player is None or not tracks:
            return
        player.enqueue(list(tracks))
        if hasattr(self.win, "toast"):
            self.win.toast(f"Queued {len(tracks)} songs")

    def _queue_more_next(self) -> None:
        player = self.player
        if player is None or not self._more_tracks:
            return
        player.enqueue(list(self._more_tracks), next_up=True)
        if hasattr(self.win, "toast"):
            self.win.toast(f"Queued {len(self._more_tracks)} related songs next")

    # ------------------------------------------------------------- ask flow

    def _context_prompt(self) -> str:
        current = self.player.current if self.player is not None else None
        queue = list(self.player.queue) if self.player is not None else []
        try:
            recent = self.library.db.recently_played(RECENT_PROMPT_LIMIT)
        except Exception:
            recent = []

        lines = [
            "Pick the next 8 songs to play in Musika, using the local library.",
            "",
        ]
        if current is not None:
            detail = f'Current track: "{current.title}"'
            if current.artist:
                detail += f" — {current.artist}"
            extra = []
            if current.album:
                extra.append(f"album: {current.album}")
            if current.genre:
                extra.append(f"genre: {current.genre}")
            if current.year:
                extra.append(f"year: {current.year}")
            if extra:
                detail += " (" + ", ".join(extra) + ")"
            lines.append(detail)
        else:
            lines.append("Nothing is playing right now.")

        queued_titles = [t for t in queue if not t.is_stream and not t.is_radio][:12]
        if queued_titles:
            lines.append(
                "Already queued — do not pick these: "
                + "; ".join(
                    f'"{t.title}"' + (f" — {t.artist}" if t.artist else "")
                    for t in queued_titles
                )
            )
        if recent:
            lines.append(
                "Recently played: "
                + "; ".join(
                    f'"{t.title}"' + (f" — {t.artist}" if t.artist else "")
                    for t in recent
                )
            )

        blocked = sorted(self._exclude_ids())
        lines += [
            "",
            "Choose exactly 8 different library tracks that fit the recent listening "
            "and follow the current track. Do not include the current track or any "
            "track already in the queue"
            + (f" (excluded ids: {', '.join(str(i) for i in blocked)})" if blocked else "")
            + ".",
            "Pick the 8 track ids from the library yourself, then call musika_show_tracks "
            '(title: "Suggested next by Musika") so the app renders those 8 tracks as a '
            "clickable list. Do not write the song names in prose.",
        ]
        return "\n".join(lines)

    def _ask(self) -> None:
        if not self._alive:
            return
        if self._assistant is not None and self._assistant.busy:
            self._set_status("Ask Musika is still thinking…")
            return

        while (child := self.ask_results.get_first_child()) is not None:
            self.ask_results.remove(child)
        self._ask_seen = set()
        self._ask_blocked = self._exclude_ids()

        self.ask_spinner.set_visible(True)
        self.ask_spinner.start()
        self.ask_button.set_sensitive(False)
        self.ask_song_button.set_sensitive(False)
        self._set_status("Asking Musika for eight songs…")

        assistant = Assistant(self.library.config)
        self._assistant = assistant
        assistant.connect("started", self._on_ask_started)
        assistant.connect("card", self._on_ask_card)
        assistant.connect("finished", self._on_ask_finished)
        # A missing OpenCode install emits finished(False, …) on the main loop.
        assistant.ask(self._context_prompt())

    def _set_status(self, text: str) -> None:
        self.ask_status.set_text(text)
        self.ask_status.set_visible(bool(text))

    def _on_ask_started(self, _assistant) -> None:
        if not self._alive:
            return
        self.ask_spinner.set_visible(True)
        self.ask_spinner.start()
        self._set_status("Thinking through your listening…")

    def _on_ask_card(self, _assistant, payload) -> None:
        if not self._alive or not isinstance(payload, dict):
            return
        ids = [int(i) for i in (payload.get("track_ids") or []) if isinstance(i, int)]
        keep = [
            i
            for i in ids
            if i not in self._ask_blocked and i not in self._ask_seen
        ]
        if not keep:
            return

        filtered = dict(payload)
        filtered["track_ids"] = keep
        try:
            card = build_card(self.win, self.library, filtered)
        except Exception:
            card = None
        if card is not None:
            self._ask_seen.update(keep)
            self.ask_results.append(card)

    def _on_ask_finished(self, _assistant, ok: bool, message: str) -> None:
        if not self._alive:
            return
        self.ask_spinner.stop()
        self.ask_spinner.set_visible(False)
        self.ask_button.set_sensitive(True)
        self.ask_song_button.set_sensitive(True)

        if not ok:
            self._set_status(_compact_error(message))
            return
        if self._ask_seen:
            self._set_status(f"Musika picked {len(self._ask_seen)} songs.")
        else:
            self._set_status("Musika had no songs to add. Try the local lists above.")

    # --------------------------------------------------------------- closing

    def _on_closed(self, *_args) -> None:
        self._alive = False
        if self._assistant is not None:
            self._assistant.cancel()
        if self.ask_spinner.get_visible():
            self.ask_spinner.stop()
