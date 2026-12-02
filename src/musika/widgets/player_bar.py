"""Bottom player bar: transport, seek, volume and queue."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GLib", "2.0")
gi.require_version("Pango", "1.0")
from gi.repository import GLib, Gtk, Pango

from ..models import format_duration
from .cover import Cover
from .rating import FavoriteButton, StarRating
from .seek_bar import SeekBar


class PlayerBar(Gtk.Box):
    __gtype_name__ = "MusikaPlayerBar"

    def __init__(self, window, library, player):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.win = window
        self.library = library
        self.player = player
        self._dragging = False
        self._duration = 0.0
        self._save_sources: dict[str, int] = {}

        self.add_css_class("player-bar")
        self.set_margin_top(4)

        # ---- seek row
        seek_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        seek_row.set_margin_start(16)
        seek_row.set_margin_end(16)
        seek_row.set_margin_top(6)

        self.elapsed = Gtk.Label(label="0:00")
        self.elapsed.add_css_class("caption")
        self.elapsed.add_css_class("dim-label")
        self.elapsed.set_size_request(46, -1)
        self.elapsed.set_xalign(1.0)

        self.total = Gtk.Label(label="0:00")
        self.total.add_css_class("caption")
        self.total.add_css_class("dim-label")
        self.total.set_size_request(46, -1)
        self.total.set_xalign(0.0)

        self.seek = SeekBar()
        self.seek.set_sensitive(False)
        self.seek.connect("seek", self._on_seek)

        seek_row.append(self.elapsed)
        seek_row.append(self.seek)
        seek_row.append(self.total)
        self.append(seek_row)

        # ---- controls row
        center_box = Gtk.CenterBox()
        center_box.set_margin_start(16)
        center_box.set_margin_end(16)
        center_box.set_margin_bottom(10)

        left = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        left.set_size_request(300, -1)
        self.cover = Cover(library.covers, 46)
        cover_button = Gtk.Button()
        cover_button.add_css_class("flat")
        cover_button.add_css_class("player-link")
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
        self.artist = Gtk.Label(label="")
        self.artist.add_css_class("caption")
        self.artist.add_css_class("dim-label")
        self.artist.set_xalign(0.0)
        self.artist.set_ellipsize(Pango.EllipsizeMode.END)
        self.artist.set_max_width_chars(30)

        self.title_button = Gtk.Button()
        self.title_button.add_css_class("flat")
        self.title_button.add_css_class("player-link")
        self.title_button.set_child(self.title)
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
        self.rating.connect("changed", self._on_rating_changed)
        marks.append(self.favorite)
        marks.append(self.rating)

        info.append(self.title_button)
        info.append(self.artist_button)
        info.append(marks)
        left.append(info)
        self._syncing_marks = False

        transport = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        transport.set_halign(Gtk.Align.CENTER)

        self.shuffle_button = self._toggle_button(
            "media-playlist-shuffle-symbolic", "Shuffle", self._on_shuffle_toggled
        )
        self.shuffle_button.set_active(bool(player.shuffle))

        self.prev_button = self._icon_button("media-skip-backward-symbolic", "Previous")
        self.prev_button.connect("clicked", lambda _b: self.player.previous())

        self.play_button = Gtk.Button()
        self.play_button.add_css_class("circular")
        self.play_button.add_css_class("suggested")
        self.play_button.set_size_request(42, 42)
        self.play_button.set_tooltip_text("Play / Pause")
        self.play_icon = Gtk.Image(icon_name="media-playback-start-symbolic", pixel_size=18)
        self.play_button.set_child(self.play_icon)
        self.play_button.connect("clicked", lambda _b: self.player.toggle())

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

        right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        right.set_halign(Gtk.Align.END)
        right.set_size_request(260, -1)
        right.append(self._build_volume_button())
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
    def _icon_button(icon_name: str, tooltip: str) -> Gtk.Button:
        button = Gtk.Button(icon_name=icon_name)
        button.add_css_class("flat")
        button.add_css_class("circular")
        button.set_tooltip_text(tooltip)
        return button

    def _toggle_button(self, icon_name: str, tooltip: str, callback) -> Gtk.ToggleButton:
        button = Gtk.ToggleButton()
        button.set_child(Gtk.Image(icon_name=icon_name, pixel_size=16))
        button.add_css_class("flat")
        button.add_css_class("circular")
        button.set_tooltip_text(tooltip)
        button.connect("toggled", callback)
        return button

    def _build_volume_button(self) -> Gtk.MenuButton:
        self.volume_button = Gtk.MenuButton()
        self.volume_button.add_css_class("flat")
        self.volume_button.add_css_class("circular")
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
        self.mute_button.set_child(
            Gtk.Image(
                icon_name="audio-volume-muted-symbolic",
                pixel_size=16,
            )
        )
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

    def _build_queue_button(self) -> Gtk.MenuButton:
        self.queue_button = Gtk.MenuButton()
        self.queue_button.add_css_class("flat")
        self.queue_button.add_css_class("circular")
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

        popover.set_child(box)
        self.queue_button.set_popover(popover)
        self._refresh_queue()
        return self.queue_button

    # ------------------------------------------------------------------ signals

    def _on_playing_changed(self, _player, playing: bool) -> None:
        self.play_icon.set_from_icon_name(
            "media-playback-pause-symbolic" if playing else "media-playback-start-symbolic"
        )

    def _on_track_changed(self, _player) -> None:
        track = self.player.current
        if track is None:
            self.title.set_text("Nothing playing")
            self.artist.set_text("")
            self.cover.set_art(None)
            self.seek.set_sensitive(False)
            self.total.set_text("0:00")
            self.elapsed.set_text("0:00")
            self.seek.set_fraction(0.0)
            self.favorite.set_sensitive(False)
            self.rating.set_sensitive(False)
            return
        self.title.set_text(track.title or "Untitled")
        self.artist.set_text(track.artist or "")
        self.cover.set_art(track.art_path)
        self.seek.set_sensitive(bool(track.duration))
        self._duration = float(track.duration or 0.0)
        self.total.set_text(format_duration(self._duration))
        self.elapsed.set_text("0:00")
        self.seek.set_fraction(0.0)
        if self.player.loading:
            self.elapsed.set_text("Buffering…")
        self._syncing_marks = True
        self.rating.set_rating(track.rating or 0)
        self.favorite.set_favorite(bool(track.favorite))
        self.favorite.set_sensitive(not track.is_stream)
        self.rating.set_sensitive(not track.is_stream)
        self._syncing_marks = False
        self._refresh_queue()

    def _on_position_changed(self, _player, position: float, duration: float) -> None:
        duration = float(duration or 0.0)
        if duration > 0 and abs(duration - self._duration) > 0.5:
            self._duration = duration
            self.total.set_text(format_duration(duration))
        self.elapsed.set_text(format_duration(position))
        if self._duration > 0:
            self.seek.set_fraction(position / self._duration)

    def _on_queue_changed(self, _player) -> None:
        self._refresh_queue()

    def _on_loading_changed(self, _player, loading: bool) -> None:
        self.seek.set_sensitive(not loading and bool(self._duration))
        if loading:
            self.elapsed.set_text("Buffering…")
        elif self.player.current is not None:
            self.elapsed.set_text("0:00")

    # -------------------------------------------------------------------- seek

    def _on_seek(self, _bar, fraction: float) -> None:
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
        self.repeat_button.set_child(Gtk.Image(icon_name=icon, pixel_size=16))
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
        self.mute_button.set_child(Gtk.Image(icon_name=icon, pixel_size=16))

    # -------------------------------------------------------------------- queue

    def _refresh_queue(self) -> None:
        if not hasattr(self, "queue_list"):
            return
        while (child := self.queue_list.get_first_child()) is not None:
            self.queue_list.remove(child)
        queue = self.player.queue
        if not queue:
            self.queue_empty.set_visible(True)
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
            artist = Gtk.Label(label=track.artist or "")
            artist.add_css_class("dim-label")
            artist.add_css_class("caption")
            artist.set_xalign(0.0)
            artist.set_ellipsize(Pango.EllipsizeMode.END)
            artist.set_max_width_chars(34)
            info.append(title)
            info.append(artist)
            box.append(info)
            duration = Gtk.Label(label=track.duration_text)
            duration.add_css_class("dim-label")
            duration.add_css_class("caption")
            box.append(duration)
            row.set_child(box)
            self.queue_list.append(row)

    def _on_queue_row_activated(self, _list, row) -> None:
        self.player.play_index(row.index)
        self.queue_button.popdown()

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
