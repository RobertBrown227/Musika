"""Bottom player bar: transport, seek, volume and queue."""

from __future__ import annotations

import math
import os

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango

from .. import recommend
from ..models import format_duration
from ..views.common import available_icon
from ..palette import gradient_colors, hex_color, readable_ink
from .artist_link import ArtistLink
from .cover import Cover
from .rating import FavoriteButton, StarRating
from .seek_bar import CYAN, MAGENTA, SeekBar, _rounded


class PlayingBars(Gtk.DrawingArea):
    """Three tiny level bars that breathe while a track is playing."""

    __gtype_name__ = "MusikaPlayingBars"

    def __init__(self) -> None:
        super().__init__()
        self._active = False
        self._playing = False
        self._colors = (CYAN, MAGENTA)
        self._phase = 0.0
        self._last_frame = 0.0
        self._source = 0
        self.set_size_request(15, 15)
        self.set_valign(Gtk.Align.CENTER)
        self.set_can_target(False)
        self.set_draw_func(self._draw)

    def set_active(self, active: bool) -> None:
        active = bool(active)
        if active == self._active:
            return
        self._active = active
        if not active:
            self.set_playing(False)
        self.queue_draw()

    def set_colors(self, colors) -> None:
        colors = colors or (CYAN, MAGENTA)
        if colors == self._colors:
            return
        self._colors = colors
        self.queue_draw()

    def set_playing(self, playing: bool) -> None:
        playing = bool(playing)
        if playing == self._playing:
            return
        self._playing = playing
        settings = Gtk.Settings.get_default()
        animated = settings is None or settings.get_property("gtk-enable-animations")
        if os.environ.get("GSK_RENDERER") == "cairo":
            # Cairo repaints the whole window for this tiny animation; keep the
            # level bars static in low-memory mode.
            animated = False
        if playing and animated:
            if not self._source:
                self._last_frame = 0.0
                self._source = self.add_tick_callback(self._tick)
        elif self._source:
            self.remove_tick_callback(self._source)
            self._source = 0
        self.queue_draw()

    def _tick(self, _widget, frame_clock) -> bool:
        now = frame_clock.get_frame_time() / 1_000_000
        if not self._last_frame:
            self._last_frame = now
        delta = min(0.05, max(1 / 240, now - self._last_frame))
        self._last_frame = now
        self._phase += delta
        self.queue_draw()
        return True

    def _draw(self, _area, context, width: int, height: int) -> None:
        if not self._active or width < 3 or height < 3:
            return
        bar_width = max(2.0, width / 4.6)
        gap = (width - bar_width * 3) / 2
        levels = (0.42, 0.9, 0.62)
        if self._playing:
            levels = tuple(
                max(0.22, min(1.0, 0.5 + 0.5 * math.sin(self._phase * 5.0 + i * 1.9)))
                for i in range(3)
            )
        alpha = 0.95 if self._playing else 0.45
        gradient = cairo.LinearGradient(0, 0, width, height)
        gradient.add_color_stop_rgba(0.0, *self._colors[0], alpha)
        gradient.add_color_stop_rgba(1.0, *self._colors[1], alpha)
        context.set_source(gradient)
        for index, level in enumerate(levels):
            bar_height = max(3.0, height * level)
            x = index * (bar_width + gap)
            y = height - bar_height
            _rounded(context, x, y, bar_width, bar_height, bar_width / 2)
            context.fill()


class PlayerBar(Gtk.Box):
    __gtype_name__ = "MusikaPlayerBar"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.win = window
        self.library = library
        self.player = player
        self._dragging = False
        self._duration = 0.0
        self._scrubbing = False
        self._save_sources: dict[str, int] = {}
        self._art_colors = None
        self._suggest_signature = None
        self._suggestions: list = []

        self.add_css_class("player-bar")
        self.set_margin_top(4)

        # ---- seek row
        seek_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        seek_row.set_margin_start(20)
        seek_row.set_margin_end(20)
        seek_row.set_margin_top(8)
        seek_row.set_margin_bottom(2)

        self.elapsed = Gtk.Label(label="0:00")
        self.elapsed.add_css_class("caption")
        self.elapsed.add_css_class("dim-label")
        self.elapsed.add_css_class("player-time")
        self.elapsed.set_size_request(48, -1)
        self.elapsed.set_xalign(1.0)

        self.total = Gtk.Label(label="0:00")
        self.total.add_css_class("caption")
        self.total.add_css_class("dim-label")
        self.total.add_css_class("player-time")
        self.total.set_size_request(48, -1)
        self.total.set_xalign(0.0)

        self.seek = SeekBar()
        self.seek.set_sensitive(False)
        self.seek.connect("seek", self._on_seek)
        self.seek.connect("preview", self._on_seek_preview)

        self.seek_stack = Gtk.Stack(hexpand=True)
        self.seek_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.seek_stack.set_transition_duration(140)
        self.seek_stack.add_named(self.seek, "seek")
        self.live_box = self._build_live_badge()
        self.seek_stack.add_named(self.live_box, "live")
        self.seek_stack.set_visible_child_name("seek")

        seek_row.append(self.elapsed)
        seek_row.append(self.seek_stack)
        seek_row.append(self.total)
        self.append(seek_row)

        # ---- controls row
        center_box = Gtk.CenterBox()
        center_box.set_margin_start(16)
        center_box.set_margin_end(16)
        center_box.set_margin_bottom(10)

        left = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        # Keep the bar under 720px so a narrow window never clips the
        # transport or the header beside it. The labels ellipsize.
        left.set_size_request(240, -1)
        self.cover = Cover(library.covers, 46, async_load=True)
        cover_button = Gtk.Button()
        cover_button.add_css_class("flat")
        cover_button.add_css_class("player-link")
        cover_button.add_css_class("player-cover")
        cover_button.set_valign(Gtk.Align.CENTER)
        cover_button.set_child(self.cover)
        cover_button.set_tooltip_text("Go to album")
        cover_button.connect("clicked", lambda _b: self._open_album())
        left.append(cover_button)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        info.set_valign(Gtk.Align.CENTER)
        self.title = Gtk.Label(label="Nothing playing")
        self.title.add_css_class("body")
        self.title.set_xalign(0.0)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        self.title.set_max_width_chars(30)
        self.title.set_hexpand(True)
        self.playing_bars = PlayingBars()
        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        title_row.set_hexpand(True)
        title_row.append(self.playing_bars)
        title_row.append(self.title)
        self.artist = Gtk.Label(label="")
        self.artist.add_css_class("caption")
        self.artist.add_css_class("dim-label")
        self.artist.set_xalign(0.0)
        self.artist.set_ellipsize(Pango.EllipsizeMode.END)
        self.artist.set_max_width_chars(30)

        self.title_button = Gtk.Button()
        self.title_button.add_css_class("flat")
        self.title_button.add_css_class("player-link")
        self.title_button.set_hexpand(True)
        self.title_button.set_child(title_row)
        self.title_button.set_tooltip_text("Go to song")
        self.title_button.connect("clicked", lambda _b: self._open_song())
        self.artist_button = Gtk.Button()
        self.artist_button.add_css_class("flat")
        self.artist_button.add_css_class("player-link")
        self.artist_button.set_child(self.artist)
        self.artist_button.set_tooltip_text("Go to artist")
        self.artist_button.connect("clicked", lambda _b: self._open_artist())

        marks = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        self.favorite = FavoriteButton(18)
        self.favorite.connect("toggled", self._on_favorite_toggled)
        self.rating = StarRating(16)
        self.rating.set_tooltip_text("Rate this song")
        self.rating.connect("changed", self._on_rating_changed)
        marks.append(self.rating)
        marks.append(self.favorite)

        info.append(self.title_button)
        info.append(self.artist_button)
        info.append(marks)
        left.append(info)
        self._syncing_marks = False

        transport = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        transport.set_halign(Gtk.Align.CENTER)
        transport.set_valign(Gtk.Align.CENTER)

        self.shuffle_button = self._toggle_button(
            "media-playlist-shuffle-symbolic", "Shuffle", self._on_shuffle_toggled
        )
        self.shuffle_button.set_active(bool(player.shuffle))

        self.prev_button = self._icon_button("media-skip-backward-symbolic", "Previous")
        self.prev_button.connect("clicked", lambda _b: self.player.previous())

        self.play_button = Gtk.Button()
        self.play_button.add_css_class("circular")
        self.play_button.add_css_class("transport-play")
        self.play_button.set_size_request(48, 48)
        self.play_button.set_valign(Gtk.Align.CENTER)
        self.play_button.set_tooltip_text("Play / Pause  ·  Ctrl+P")
        self.play_icon = self._image("media-playback-start-symbolic", 16)
        self.play_button.set_child(self.play_icon)
        self.play_button.connect("clicked", lambda _b: self.player.toggle())

        # Per-track tint for the circular button. A widget-level provider keeps
        # the artwork colour out of the shared stylesheet and out of other apps.
        self._play_tint = Gtk.CssProvider()
        self.play_button.get_style_context().add_provider(
            self._play_tint, Gtk.STYLE_PROVIDER_PRIORITY_USER
        )

        self.next_button = self._icon_button("media-skip-forward-symbolic", "Next")
        self.next_button.connect("clicked", lambda _b: self.player.next())

        self.repeat_button = self._toggle_button(
            "media-playlist-repeat-symbolic", "Repeat", self._on_repeat_toggled
        )
        self._sync_repeat_button()

        transport.append(self.shuffle_button)
        transport.append(self.prev_button)
        transport.append(self.play_button)
        transport.append(self.next_button)
        transport.append(self.repeat_button)

        right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        right.set_halign(Gtk.Align.END)
        right.set_valign(Gtk.Align.CENTER)
        right.set_size_request(200, -1)
        # Keep the group pinned to the far right of its reserved cell.
        right.append(Gtk.Box(hexpand=True))
        right.append(self._build_lyrics_button())
        right.append(self._build_equalizer_button())
        right.append(self._build_volume_button())
        right.append(self._build_listening_button())
        right.append(self._build_queue_button())

        center_box.set_start_widget(left)
        center_box.set_center_widget(transport)
        center_box.set_end_widget(right)
        self.append(center_box)

        player.connect("track-changed", self._on_track_changed)
        player.connect("playing-changed", self._on_playing_changed)
        player.connect("position-changed", self._on_position_changed)
        player.connect("queue-changed", self._on_queue_changed)
        player.connect("loading-changed", self._on_loading_changed)
        self._sync_volume_icon()

    # ------------------------------------------------------------- construction

    @staticmethod
    def _image(icon_name: str, size: int = 16) -> Gtk.Image:
        image = Gtk.Image(icon_name=icon_name, pixel_size=size)
        image.set_halign(Gtk.Align.CENTER)
        image.set_valign(Gtk.Align.CENTER)
        return image

    @classmethod
    def _icon_button(cls, icon_name: str, tooltip: str) -> Gtk.Button:
        button = Gtk.Button()
        button.set_child(cls._image(icon_name))
        button.add_css_class("flat")
        button.add_css_class("circular")
        button.add_css_class("transport-button")
        button.set_size_request(36, 36)
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text(tooltip)
        return button

    def _toggle_button(self, icon_name: str, tooltip: str, callback) -> Gtk.ToggleButton:
        button = Gtk.ToggleButton()
        button.set_child(self._image(icon_name))
        button.add_css_class("flat")
        button.add_css_class("circular")
        button.add_css_class("transport-button")
        button.set_size_request(36, 36)
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text(tooltip)
        button.connect("toggled", callback)
        return button

    @staticmethod
    def _build_live_badge() -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.set_halign(Gtk.Align.START)
        box.set_valign(Gtk.Align.CENTER)
        box.set_margin_start(2)
        dot = Gtk.Label(label="●")
        dot.add_css_class("live-dot")
        label = Gtk.Label(label="LIVE")
        label.add_css_class("live-label")
        box.append(dot)
        box.append(label)
        return box

    def _build_lyrics_button(self) -> Gtk.Button:
        self.lyrics_button = Gtk.Button()
        self.lyrics_button.set_child(
            self._image(
                available_icon(
                    "text-x-generic-symbolic",
                    "document-open-recent-symbolic",
                    "view-paged-symbolic",
                )
            )
        )
        self.lyrics_button.add_css_class("flat")
        self.lyrics_button.add_css_class("circular")
        self.lyrics_button.add_css_class("utility-button")
        self.lyrics_button.set_size_request(34, 34)
        self.lyrics_button.set_valign(Gtk.Align.CENTER)
        self.lyrics_button.set_tooltip_text("Lyrics")
        self.lyrics_button.connect("clicked", lambda _b: self.win.open_lyrics())
        return self.lyrics_button

    def _build_equalizer_button(self) -> Gtk.Button:
        self.eq_button = Gtk.Button()
        self.eq_button.set_child(self._image("view-media-equalizer-symbolic"))
        self.eq_button.add_css_class("flat")
        self.eq_button.add_css_class("circular")
        self.eq_button.add_css_class("utility-button")
        self.eq_button.set_size_request(34, 34)
        self.eq_button.set_valign(Gtk.Align.CENTER)
        self.eq_button.set_tooltip_text("Equalizer  ·  Ctrl+E")
        self.eq_button.connect("clicked", lambda _b: self.win.open_equalizer())
        self.player.connect("equalizer-changed", self._on_equalizer_changed)
        self._sync_equalizer_button()
        return self.eq_button

    def _on_equalizer_changed(self, _player) -> None:
        self._sync_equalizer_button()

    def _sync_equalizer_button(self) -> None:
        enabled = bool(self.player.equalizer_enabled)
        self.eq_button.set_tooltip_text(
            "Equalizer (on)" if enabled else "Equalizer"
        )
        if enabled:
            self.eq_button.add_css_class("accent")
        else:
            self.eq_button.remove_css_class("accent")

    def _build_volume_button(self) -> Gtk.MenuButton:
        self.volume_button = Gtk.MenuButton()
        self.volume_button.add_css_class("flat")
        self.volume_button.add_css_class("circular")
        self.volume_button.add_css_class("utility-button")
        self.volume_button.set_size_request(34, 34)
        self.volume_button.set_valign(Gtk.Align.CENTER)
        self.volume_button.set_tooltip_text("Volume")
        self.volume_button.set_icon_name(
            "audio-volume-muted-symbolic" if self.player.muted else "audio-volume-high-symbolic"
        )
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_margin_start(14)
        box.set_margin_end(14)
        box.set_margin_top(10)
        box.set_margin_bottom(10)

        self.mute_button = Gtk.Button()
        self.mute_button.add_css_class("flat")
        self.mute_button.add_css_class("circular")
        self.mute_button.add_css_class("utility-button")
        self.mute_button.set_size_request(34, 34)
        self.mute_button.set_child(self._image("audio-volume-muted-symbolic"))
        self.mute_button.connect("clicked", lambda _b: self._toggle_mute())

        self.volume_scale = Gtk.Scale(orientation=Gtk.Orientation.HORIZONTAL)
        self.volume_scale.set_adjustment(
            Gtk.Adjustment(lower=0.0, upper=1.0, value=self.player.volume)
        )
        self.volume_scale.set_draw_value(False)
        self.volume_scale.set_size_request(140, -1)
        self.volume_scale.connect("value-changed", self._on_volume_changed)

        box.append(self.mute_button)
        box.append(self.volume_scale)
        popover.set_child(box)
        self.volume_button.set_popover(popover)
        return self.volume_button

    def _build_listening_button(self) -> Gtk.Button:
        self.listening_button = Gtk.Button()
        self.listening_button.set_child(
            self._image(
                available_icon(
                    "applications-science-symbolic",
                    "starred-symbolic",
                    "emblem-favorite-symbolic",
                )
            )
        )
        self.listening_button.add_css_class("flat")
        self.listening_button.add_css_class("circular")
        self.listening_button.add_css_class("utility-button")
        self.listening_button.set_size_request(34, 34)
        self.listening_button.set_valign(Gtk.Align.CENTER)
        self.listening_button.set_tooltip_text("Listening suggestions · Ask Musika")
        self.listening_button.connect("clicked", lambda _b: self.win.open_listening())
        return self.listening_button

    def _build_queue_button(self) -> Gtk.MenuButton:
        self.queue_button = Gtk.MenuButton()
        self.queue_button.add_css_class("flat")
        self.queue_button.add_css_class("circular")
        self.queue_button.add_css_class("utility-button")
        self.queue_button.set_size_request(34, 34)
        self.queue_button.set_valign(Gtk.Align.CENTER)
        self.queue_button.set_icon_name("view-list-symbolic")
        self.queue_button.set_tooltip_text("Play queue")

        popover = Gtk.Popover()
        popover.set_size_request(340, -1)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(10)
        box.set_margin_bottom(10)
        header = Gtk.Label(label="Play queue")
        header.add_css_class("heading")
        header.set_xalign(0.0)
        header.set_margin_start(14)
        box.append(header)

        self.queue_list = Gtk.ListBox()
        self.queue_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.queue_list.add_css_class("boxed-list")
        self.queue_list.set_margin_start(8)
        self.queue_list.set_margin_end(8)
        self.queue_list.connect("row-activated", self._on_queue_row_activated)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_child(self.queue_list)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_max_content_height(400)
        scrolled.set_propagate_natural_height(True)
        box.append(scrolled)

        self.queue_empty = Gtk.Label(label="Nothing queued")
        self.queue_empty.add_css_class("dim-label")
        self.queue_empty.set_margin_top(8)
        self.queue_empty.set_margin_bottom(8)
        box.append(self.queue_empty)

        self.suggest_section = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.suggest_section.set_margin_top(2)
        suggest_head = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        suggest_head.set_margin_start(14)
        suggest_head.set_margin_end(10)
        suggest_title = Gtk.Label(label="Suggested next")
        suggest_title.add_css_class("heading")
        suggest_title.set_xalign(0.0)
        suggest_title.set_hexpand(True)
        self.suggest_all = Gtk.Button(label="Queue all")
        self.suggest_all.add_css_class("flat")
        self.suggest_all.set_tooltip_text("Queue every suggestion")
        self.suggest_all.connect("clicked", self._on_queue_all_suggestions)
        suggest_head.append(suggest_title)
        suggest_head.append(self.suggest_all)
        self.suggest_list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.suggest_list.set_margin_start(12)
        self.suggest_list.set_margin_end(6)
        self.suggest_section.append(suggest_head)
        self.suggest_section.append(self.suggest_list)
        self.suggest_section.set_visible(False)
        box.append(self.suggest_section)

        footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        footer.set_margin_start(12)
        footer.set_margin_end(12)
        footer.set_margin_bottom(2)
        clear_upcoming = Gtk.Button(label="Clear upcoming")
        clear_upcoming.add_css_class("flat")
        clear_upcoming.connect("clicked", self._on_clear_upcoming)
        footer.append(clear_upcoming)
        save_queue = Gtk.Button(label="Save as playlist…")
        save_queue.add_css_class("flat")
        save_queue.connect("clicked", self._on_save_queue)
        footer.append(save_queue)
        box.append(footer)

        popover.set_child(box)
        self.queue_popover = popover
        popover.connect("map", lambda _p: self._refresh_suggestions())
        self.queue_button.set_popover(popover)
        self._refresh_queue()
        return self.queue_button

    # ------------------------------------------------------------------ signals

    def _on_playing_changed(self, _player, playing: bool) -> None:
        self.play_icon.set_from_icon_name(
            "media-playback-pause-symbolic" if playing else "media-playback-start-symbolic"
        )
        if playing:
            self.play_button.add_css_class("playing")
        else:
            self.play_button.remove_css_class("playing")
        self.playing_bars.set_playing(playing)

    def _on_track_changed(self, _player) -> None:
        track = self.player.current
        self._scrubbing = False
        self.elapsed.remove_css_class("scrubbing")
        if track is None:
            self.title.set_text("Nothing playing")
            self.artist.set_text("")
            self.cover.set_art(None)
            self.elapsed.set_visible(True)
            self.seek.set_sensitive(False)
            self.total.set_text("0:00")
            self.elapsed.set_text("0:00")
            self.seek.set_fraction(0.0)
            self.seek_stack.set_visible_child_name("seek")
            self.favorite.set_sensitive(False)
            self.rating.set_sensitive(False)
            self.playing_bars.set_active(False)
            self.playing_bars.set_playing(False)
            self.play_button.remove_css_class("playing")
            self._sync_art_colours(None)
            self._refresh_suggestions()
            return
        self.title.set_text(track.title or "Untitled")
        self.artist.set_text(track.artist or "")
        self.cover.set_art(track.art_path)
        self._sync_art_colours(track.art_path)
        if track.is_radio:
            self._duration = 0.0
            self.total.set_text(track.artist or "Radio")
            self.elapsed.set_visible(False)
            self.seek.set_fraction(0.0)
            self.seek.set_sensitive(False)
            self.seek_stack.set_visible_child_name("live")
        else:
            self._duration = float(track.duration or 0.0)
            self.total.set_text(format_duration(self._duration))
            self.elapsed.set_visible(True)
            self.elapsed.set_text("0:00")
            self.seek.set_fraction(0.0)
            self.seek.set_sensitive(bool(track.duration))
            self.seek_stack.set_visible_child_name("seek")
        self.playing_bars.set_active(True)
        self.playing_bars.set_playing(self.player.playing)
        if self.player.loading and not track.is_radio:
            self.elapsed.set_text("Buffering…")
        self._syncing_marks = True
        self.rating.set_rating(track.rating or 0)
        self.favorite.set_favorite(bool(track.favorite))
        self.favorite.set_sensitive(not track.is_stream)
        self.rating.set_sensitive(not track.is_stream)
        self._syncing_marks = False
        self._refresh_queue()

    def _sync_art_colours(self, art_path) -> None:
        """Tint the scrub bar, level bars and transport button from the cover."""
        pixbuf = None
        if art_path:
            try:
                pixbuf = self.library.covers.pixbuf(art_path, 64)
            except Exception:
                pixbuf = None
        colors = gradient_colors(pixbuf)
        if colors == self._art_colors:
            return
        self._art_colors = colors
        self.seek.set_colors(colors)
        self.playing_bars.set_colors(colors)
        if colors is None:
            self._apply_play_css("")
            return
        first, second = colors
        ink = readable_ink(first, second)
        start, end = hex_color(first), hex_color(second)
        self._apply_play_css(
            "button.transport-play {\n"
            f"  background-color: {start};\n"
            f"  color: {ink};\n"
            f"  box-shadow: 0 3px 12px alpha({start}, 0.30);\n"
            "}\n"
            "button.transport-play:hover {\n"
            f"  box-shadow: 0 5px 20px alpha({start}, 0.42);\n"
            "}\n"
            "button.transport-play.playing {\n"
            f"  background-image: linear-gradient(135deg, {start}, {end});\n"
            f"  color: {ink};\n"
            f"  box-shadow: 0 3px 16px alpha({end}, 0.35);\n"
            "}\n"
            "button.transport-play.playing:hover {\n"
            f"  box-shadow: 0 5px 22px alpha({end}, 0.46);\n"
            "}\n"
        )

    def _apply_play_css(self, css: str) -> None:
        try:
            self._play_tint.load_from_string(css)
        except Exception:
            pass

    def _on_position_changed(self, _player, position: float, duration: float) -> None:
        current = self.player.current
        if current is not None and current.is_radio:
            return
        duration = float(duration or 0.0)
        if duration > 0 and abs(duration - self._duration) > 0.5:
            self._duration = duration
            self.total.set_text(format_duration(duration))
        if not self._scrubbing:
            self.elapsed.set_text(format_duration(position))
            if self._duration > 0:
                self.seek.set_fraction(position / self._duration)

    def _on_seek_preview(self, _bar, fraction: float) -> None:
        current = self.player.current
        if self._duration <= 0 or (current is not None and current.is_radio):
            return
        if fraction < 0:
            self._scrubbing = False
            self.elapsed.remove_css_class("scrubbing")
            self.elapsed.set_text(format_duration(self.player.position))
            return
        self._scrubbing = True
        self.elapsed.add_css_class("scrubbing")
        self.elapsed.set_text(format_duration(fraction * self._duration))

    def _on_queue_changed(self, _player) -> None:
        self._refresh_queue()

    def _on_loading_changed(self, _player, loading: bool) -> None:
        current = self.player.current
        if current is not None and current.is_radio:
            self.seek.set_sensitive(False)
            self.elapsed.set_text("")
            return
        self.seek.set_sensitive(not loading and bool(self._duration))
        if loading:
            self.elapsed.set_text("Buffering…")
        elif current is not None:
            self.elapsed.set_text("0:00")

    # -------------------------------------------------------------------- seek

    def _on_seek(self, _bar, fraction: float) -> None:
        current = self.player.current
        if current is not None and current.is_radio:
            return
        self._scrubbing = False
        self.elapsed.remove_css_class("scrubbing")
        if self._duration > 0:
            self.elapsed.set_text(format_duration(fraction * self._duration))
        self.player.seek_fraction(fraction)

    def _open_album(self) -> None:
        track = self.player.current
        if track is not None and track.album_id:
            self.win.open_album(track.album_id)

    def _open_song(self) -> None:
        track = self.player.current
        if track is not None:
            self.win.open_track(track)

    def _open_artist(self) -> None:
        track = self.player.current
        if track is not None and track.artist_id:
            self.win.open_artist(track.artist_id)

    def _on_rating_changed(self, _rating, value: int) -> None:
        if self._syncing_marks:
            return
        track = self.player.current
        if track is None or track.is_stream:
            return
        self.library.db.set_track_rating(track.id, value)
        track.rating = value
        self.win.invalidate_favourites()

    def _on_favorite_toggled(self, button) -> None:
        if self._syncing_marks:
            return
        track = self.player.current
        if track is None or track.is_stream:
            return
        self.library.db.set_track_favorite(track.id, button.get_active())
        track.favorite = button.get_active()
        self.win.invalidate_favourites()

    # ----------------------------------------------------------------- controls

    def _on_shuffle_toggled(self, button: Gtk.ToggleButton) -> None:
        self.player.set_shuffle(button.get_active())
        button.set_tooltip_text("Shuffle on" if button.get_active() else "Shuffle off")
        self._save_setting("shuffle", button.get_active())

    def _on_repeat_toggled(self, _button: Gtk.ToggleButton) -> None:
        mode = self.player.cycle_repeat()
        self._sync_repeat_button()
        self._save_setting("repeat", mode)

    def _sync_repeat_button(self) -> None:
        mode = self.player.repeat
        icon = {
            "off": "media-playlist-repeat-symbolic",
            "all": "media-playlist-repeat-symbolic",
            "one": "media-playlist-repeat-song-symbolic",
        }[mode]
        self.repeat_button.set_active(mode != "off")
        self.repeat_button.set_child(self._image(icon))
        labels = {"off": "Repeat off", "all": "Repeat all", "one": "Repeat one"}
        self.repeat_button.set_tooltip_text(labels[mode])

    def _on_volume_changed(self, scale: Gtk.Scale) -> None:
        value = scale.get_value()
        self.player.set_volume(value)
        if self.player.muted and value > 0:
            self.player.set_muted(False)
        self._sync_volume_icon()
        self._save_setting("volume", round(value, 3))

    def _toggle_mute(self) -> None:
        self.player.set_muted(not self.player.muted)
        self._sync_volume_icon()
        self._save_setting("muted", self.player.muted)

    def _sync_volume_icon(self) -> None:
        if self.player.muted or self.player.volume == 0:
            icon = "audio-volume-muted-symbolic"
        elif self.player.volume < 0.34:
            icon = "audio-volume-low-symbolic"
        elif self.player.volume < 0.67:
            icon = "audio-volume-medium-symbolic"
        else:
            icon = "audio-volume-high-symbolic"
        self.volume_button.set_icon_name(icon)
        self.mute_button.set_child(self._image(icon))

    # -------------------------------------------------------------------- queue

    def _refresh_queue(self) -> None:
        if not hasattr(self, "queue_list"):
            return
        while (child := self.queue_list.get_first_child()) is not None:
            self.queue_list.remove(child)
        queue = self.player.queue
        if not queue:
            self.queue_empty.set_visible(True)
            self._refresh_suggestions()
            return
        self.queue_empty.set_visible(False)
        for index, track in enumerate(queue):
            row = Gtk.ListBoxRow()
            row.index = index
            box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            box.set_margin_top(6)
            box.set_margin_bottom(6)
            box.set_margin_start(8)
            box.set_margin_end(8)
            if index == self.player.current_index:
                icon = Gtk.Image(icon_name="media-playback-start-symbolic", pixel_size=12)
                icon.add_css_class("accent")
                box.append(icon)
            else:
                number = Gtk.Label(label=str(index + 1))
                number.add_css_class("dim-label")
                number.add_css_class("caption")
                number.set_size_request(14, -1)
                box.append(number)
            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True)
            title = Gtk.Label(label=track.title or "Untitled")
            title.set_xalign(0.0)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.set_max_width_chars(34)
            artist = ArtistLink(
                self.win,
                name=track.artist or "",
                artist_id=track.artist_id,
                ellipsize_chars=34,
            )
            artist.add_css_class("caption")
            info.append(title)
            info.append(artist)
            box.append(info)
            duration = Gtk.Label(label="LIVE" if track.is_radio else track.duration_text)
            duration.add_css_class("dim-label")
            duration.add_css_class("caption")
            box.append(duration)
            actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            up = Gtk.Button(icon_name="go-up-symbolic")
            up.add_css_class("flat")
            up.set_tooltip_text("Move up")
            up.connect("clicked", lambda _b, i=index: self.player.move_queue_item(i, i - 1))
            down = Gtk.Button(icon_name="go-down-symbolic")
            down.add_css_class("flat")
            down.set_tooltip_text("Move down")
            down.connect("clicked", lambda _b, i=index: self.player.move_queue_item(i, i + 1))
            remove = Gtk.Button(icon_name="window-close-symbolic")
            remove.add_css_class("flat")
            remove.set_tooltip_text("Remove from queue")
            remove.connect("clicked", lambda _b, i=index: self.player.remove_queue_item(i))
            actions.append(up)
            actions.append(down)
            actions.append(remove)
            box.append(actions)
            row.set_child(box)
            self.queue_list.append(row)
        self._refresh_suggestions()

    def _on_queue_row_activated(self, _list, row) -> None:
        self.player.play_index(row.index)
        self.queue_button.popdown()

    # -------------------------------------------------------- queue suggestions

    def _queue_signature(self):
        """Cache key: the current track plus the whole queue, in order."""
        current = self.player.current
        return (
            current.id if current is not None else None,
            tuple(track.id for track in self.player.queue),
        )

    def _refresh_suggestions(self) -> None:
        """Rebuild Suggested next lazily; never on position ticks."""
        if not hasattr(self, "suggest_section"):
            return
        popover = getattr(self, "queue_popover", None)
        if popover is None or not popover.get_visible():
            return
        signature = self._queue_signature()
        if signature == self._suggest_signature:
            return
        self._suggest_signature = signature
        current = self.player.current
        if current is None:
            # Nothing playing: a "next" shelf would be noise.
            self._suggestions = []
            self._rebuild_suggestion_rows()
            return
        exclude = set(signature[1])
        if current is not None and current.id is not None:
            exclude.add(current.id)
        try:
            suggestions = recommend.queue_suggestions(
                self.library.db, limit=5, exclude_ids=exclude
            )
        except Exception:
            suggestions = []
        self._suggestions = list(suggestions)
        self._rebuild_suggestion_rows()

    def _rebuild_suggestion_rows(self) -> None:
        while (child := self.suggest_list.get_first_child()) is not None:
            self.suggest_list.remove(child)
        self.suggest_section.set_visible(bool(self._suggestions))
        for track in self._suggestions:
            self.suggest_list.append(self._suggestion_row(track))

    def _suggestion_row(self, track) -> Gtk.Box:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        row.set_margin_top(2)
        row.set_margin_bottom(2)
        row.set_margin_start(2)
        row.set_margin_end(2)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0, hexpand=True)
        title = Gtk.Label(label=track.title or "Untitled")
        title.set_xalign(0.0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_max_width_chars(30)
        artist = ArtistLink(
            self.win,
            name=track.artist or "",
            artist_id=track.artist_id,
            ellipsize_chars=30,
        )
        artist.add_css_class("caption")
        info.append(title)
        info.append(artist)
        row.append(info)
        add = Gtk.Button()
        add.add_css_class("flat")
        add.add_css_class("circular")
        add.set_size_request(30, 30)
        add.set_valign(Gtk.Align.CENTER)
        add.set_child(self._image("list-add-symbolic", 14))
        add.set_tooltip_text("Queue")
        add.connect(
            "clicked", lambda _b, t=track: GLib.idle_add(self._queue_suggestion, t)
        )
        row.append(add)
        return row

    def _queue_suggestion(self, track) -> bool:
        if track is not None:
            self.player.enqueue([track])
        return False

    def _on_queue_all_suggestions(self, _button) -> None:
        tracks = [track for track in self._suggestions if track is not None]
        if not tracks:
            return
        self.player.enqueue(tracks)
        self.win.toast(f"Queued {len(tracks)} suggestions")

    def _on_clear_upcoming(self, _button) -> None:
        removed = self.player.clear_upcoming()
        self.win.toast(f"Removed {removed} upcoming tracks" if removed else "Nothing upcoming")

    def _on_save_queue(self, _button) -> None:
        from ..views.common import prompt_text

        queue = [
            track
            for track in self.player.queue
            if not track.is_stream and not track.is_radio
        ]
        if not queue:
            self.win.toast("Nothing in the queue to save")
            return

        def create(name: str) -> None:
            playlist_id = self.library.db.create_playlist(name)
            for track in queue:
                self.library.db.add_to_playlist(playlist_id, track.id)
            self.win.refresh_playlists()
            self.win.toast(f"Saved queue to “{name}”")

        prompt_text(
            self.win,
            heading="Save Queue as Playlist",
            body="The current queue, in order, becomes a new playlist.",
            action="Save",
            on_accept=create,
        )

    # ------------------------------------------------------------------ config

    def _save_setting(self, key: str, value) -> None:
        previous = self._save_sources.pop(key, None)
        if previous:
            GLib.source_remove(previous)

        def commit() -> bool:
            self._save_sources.pop(key, None)
            self.library.config.set(key, value)
            return False

        self._save_sources[key] = GLib.timeout_add(400, commit)
