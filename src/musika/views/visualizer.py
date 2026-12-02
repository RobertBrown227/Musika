"""MilkDrop visualiser powered by Butterchurn in a WebKit canvas."""

from __future__ import annotations

import json
import os
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Pango", "1.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango

from ..config import data_dir

BANDS = 48
DB_FLOOR = -58.0
DB_CEIL = -6.0
DB_SPAN = DB_CEIL - DB_FLOOR
DEFAULT_PRESET = "Flexi - blame hexcollie twice"


def spectrum_levels(values) -> list[float]:
    """Map dBFS into Butterchurn's 0..1 audio range with real dynamics.

    This deliberately avoids per-frame peak normalisation: pinning the bass to
    1.0 every frame makes MilkDrop presets sit permanently zoomed in. A fixed dB
    window plus a gentle treble tilt keeps quiet and loud passages distinct.
    """
    levels = [float(value) for value in list(values or [])[:BANDS]]
    levels.extend([DB_FLOOR] * (BANDS - len(levels)))
    result = []
    for index, value in enumerate(levels):
        tilt = 18.0 * (index / max(1, BANDS - 1))
        level = max(0.0, min(1.0, (value + tilt - DB_FLOOR) / DB_SPAN)) ** 1.45
        result.append(level)
    return result


def milkdrop_dir() -> Path:
    override = os.environ.get("MUSIKA_MILKDROP_DIR")
    candidates = [
        Path(override) if override else None,
        Path(__file__).resolve().parents[3] / "data" / "milkdrop",
        Path(__file__).resolve().parents[1] / "milkdrop_assets",
        data_dir() / "milkdrop",
        Path("/usr/share/musika/milkdrop"),
        Path("/usr/local/share/musika/milkdrop"),
    ]
    for candidate in candidates:
        if candidate is not None and (candidate / "index.html").is_file():
            return candidate
    return Path(__file__).resolve().parents[3] / "data" / "milkdrop"


def _webkit():
    """Import WebKitGTK 6 lazily so Musika still starts without it."""
    try:
        gi.require_version("WebKit", "6.0")
        from gi.repository import WebKit

        return WebKit
    except (ImportError, ValueError):
        return None


class MilkdropView(Gtk.Box):
    __gtype_name__ = "MusikaMilkdropView"

    def __init__(self, window, library, player) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.win = window
        self.library = library
        self.player = player
        self._webview = None
        self._ready = False
        self._mapped = False
        self._pending_preset = (
            library.config.get("milkdrop_preset") or DEFAULT_PRESET
        )
        self._favourites = self._load_favourites()
        self._auto_source = 0
        self._fullscreen = False
        self._saved_sidebar = True

        assets = milkdrop_dir()
        WebKit = _webkit()
        if WebKit is None or not (assets / "index.html").is_file():
            self.append(self._fallback(WebKit is None, assets))
            return

        overlay = Gtk.Overlay()
        overlay.set_vexpand(True)

        webview = WebKit.WebView()
        webview.set_hexpand(True)
        webview.set_vexpand(True)
        settings = webview.get_settings()
        settings.set_enable_webgl(True)
        settings.set_enable_write_console_messages_to_stdout(False)
        try:
            settings.set_hardware_acceleration_policy(
                WebKit.HardwareAccelerationPolicy.ALWAYS
            )
        except (AttributeError, TypeError):
            pass

        manager = webview.get_user_content_manager()
        manager.register_script_message_handler("musika", None)
        manager.connect("script-message-received::musika", self._on_js_message)
        webview.load_uri((assets / "index.html").resolve().as_uri())
        self._webview = webview
        overlay.set_child(webview)

        self.loading = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.loading.set_valign(Gtk.Align.CENTER)
        self.loading.set_halign(Gtk.Align.CENTER)
        spinner = Gtk.Spinner()
        spinner.set_size_request(38, 38)
        spinner.start()
        self.loading.append(spinner)
        loading_label = Gtk.Label(label="Loading MilkDrop…")
        loading_label.add_css_class("dim-label")
        self.loading.append(loading_label)
        overlay.add_overlay(self.loading)

        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        info.add_css_class("visualizer-info")
        info.set_halign(Gtk.Align.START)
        info.set_valign(Gtk.Align.END)
        info.set_margin_start(26)
        info.set_margin_end(26)
        info.set_margin_bottom(24)
        self.title = Gtk.Label(label="Nothing playing")
        self.title.add_css_class("visualizer-title")
        self.title.set_xalign(0.0)
        self.artist = Gtk.Label(label="")
        self.artist.add_css_class("visualizer-artist")
        self.artist.set_xalign(0.0)
        info.append(self.title)
        info.append(self.artist)
        overlay.add_overlay(info)

        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        controls.add_css_class("visualizer-controls")
        controls.set_halign(Gtk.Align.END)
        controls.set_valign(Gtk.Align.START)
        controls.set_margin_top(18)
        controls.set_margin_end(18)

        self.prev_button = self._control("go-previous-symbolic", "Previous preset")
        self.prev_button.connect("clicked", lambda _b: self._js("window.prevPreset()"))
        controls.append(self.prev_button)

        self.preset_label = Gtk.Label(label="MilkDrop")
        self.preset_label.add_css_class("visualizer-preset")
        self.preset_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.preset_label.set_max_width_chars(36)
        self.preset_label.set_size_request(260, -1)
        controls.append(self.preset_label)

        self.next_button = self._control("go-next-symbolic", "Next preset")
        self.next_button.connect("clicked", lambda _b: self._js("window.nextPreset()"))
        controls.append(self.next_button)

        self.random_button = self._control("media-playlist-shuffle-symbolic", "Random preset")
        self.random_button.connect(
            "clicked", lambda _b: self._js("window.randomPreset()")
        )
        controls.append(self.random_button)

        self.presets_button = self._control("view-list-symbolic", "All visualisers")
        self.presets_button.connect(
            "clicked", lambda _b: self._js("window.togglePresets()")
        )
        controls.append(self.presets_button)

        self.fullscreen_button = self._control(
            "view-fullscreen-symbolic", "Fullscreen"
        )
        self.fullscreen_button.connect("clicked", lambda _b: self.toggle_fullscreen())
        controls.append(self.fullscreen_button)
        overlay.add_overlay(controls)
        self._controls = controls
        self._set_controls(False)

        self.error = Gtk.Label(label="")
        self.error.add_css_class("visualizer-error")
        self.error.set_halign(Gtk.Align.CENTER)
        self.error.set_valign(Gtk.Align.CENTER)
        self.error.set_wrap(True)
        self.error.set_max_width_chars(60)
        self.error.set_visible(False)
        overlay.add_overlay(self.error)

        self.append(overlay)

        player.connect("spectrum", self._on_spectrum)
        player.connect("track-changed", self._on_track_changed)
        player.connect("playing-changed", self._on_playing_changed)
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)
        self._on_track_changed(player)

        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key_pressed)
        self.add_controller(keys)

    # ------------------------------------------------------------------ setup

    @staticmethod
    def _fallback(missing_webkit: bool, assets: Path) -> Gtk.Widget:
        if missing_webkit:
            title = "MilkDrop needs WebKitGTK 6"
            body = (
                "Install the WebKit 6 GTK4 runtime and introspection package, "
                "then reopen this page."
            )
            command = "sudo apt install gir1.2-webkit-6.0"
        else:
            title = "MilkDrop assets are missing"
            body = "Run tools/install-local.sh to copy the Butterchurn engine and presets."
            command = "./tools/install-local.sh"

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_valign(Gtk.Align.CENTER)
        box.set_halign(Gtk.Align.CENTER)
        icon = Gtk.Image(icon_name="view-media-visualization-symbolic", pixel_size=52)
        icon.add_css_class("dim-label")
        box.append(icon)
        heading = Gtk.Label(label=title)
        heading.add_css_class("title-2")
        box.append(heading)
        note = Gtk.Label(label=body, wrap=True, justify=Gtk.Justification.CENTER)
        note.add_css_class("dim-label")
        note.set_max_width_chars(52)
        box.append(note)
        code = Gtk.Label(label=command)
        code.add_css_class("monospace")
        code.set_selectable(True)
        box.append(code)
        page = Adw.StatusPage()
        page.set_child(box)
        page.set_vexpand(True)
        return page

    @staticmethod
    def _control(icon_name: str, tooltip: str) -> Gtk.Button:
        button = Gtk.Button(icon_name=icon_name)
        button.add_css_class("flat")
        button.add_css_class("circular")
        button.add_css_class("utility-button")
        button.set_size_request(32, 32)
        button.set_valign(Gtk.Align.CENTER)
        button.set_tooltip_text(tooltip)
        return button

    def _set_controls(self, sensitive: bool) -> None:
        for button in (
            self.prev_button,
            self.next_button,
            self.random_button,
            self.presets_button,
        ):
            button.set_sensitive(sensitive)

    # ------------------------------------------------------------------ bridge

    def _js(self, script: str) -> None:
        webview = self._webview
        if webview is None:
            return
        try:
            webview.evaluate_javascript(script, -1, None, None, None, None, None)
        except Exception:
            pass

    def _on_js_message(self, _manager, value) -> None:
        try:
            payload = json.loads(value.to_json(0))
        except Exception:
            return
        kind = payload.get("type")
        if kind == "ready":
            self._ready = True
            self.loading.set_visible(False)
            self._set_controls(True)
            total = int(payload.get("presets") or 0)
            self.preset_label.set_tooltip_text(f"{total} MilkDrop presets")
            self._js(
                "window.setFavourites(" + json.dumps(self._favourites) + ")"
            )
            if self._pending_preset:
                self._js(
                    "window.loadNamedPreset("
                    + json.dumps(self._pending_preset)
                    + ")"
                )
            if self._mapped:
                self._js(
                    f"window.setPlaying({str(self.player.playing).lower()})"
                )
                self._js("window.setRunning(true)")
                self.apply_auto_advance()
        elif kind == "preset":
            name = str(payload.get("name") or "MilkDrop")
            self.preset_label.set_text(name)
            self.library.config.set("milkdrop_preset", name)
        elif kind == "favourite":
            self._set_favourite(
                str(payload.get("name") or ""), bool(payload.get("favourite"))
            )
        elif kind == "error":
            self.error.set_text(str(payload.get("message") or "MilkDrop failed"))
            self.error.set_visible(True)
            self.loading.set_visible(False)

    def reload_favourites(self) -> None:
        self._favourites = self._load_favourites()
        if self._ready:
            self._js(
                "window.setFavourites(" + json.dumps(self._favourites) + ")"
            )

    def apply_auto_advance(self) -> None:
        if self._auto_source:
            GLib.source_remove(self._auto_source)
            self._auto_source = 0
        try:
            minutes = int(self.library.config.get("visualizer_auto_advance") or 0)
        except (TypeError, ValueError):
            minutes = 0
        if minutes <= 0 or not self._ready or not self._mapped:
            return

        def advance() -> bool:
            if self._mapped and self._ready:
                self._js("window.nextPreset()")
                return True
            self._auto_source = 0
            return False

        self._auto_source = GLib.timeout_add_seconds(minutes * 60, advance)

    # ------------------------------------------------------------- fullscreen

    def toggle_fullscreen(self) -> None:
        if self._fullscreen:
            self.exit_fullscreen()
        else:
            self.enter_fullscreen()

    def enter_fullscreen(self) -> None:
        if self._fullscreen:
            return
        self._fullscreen = True
        win = self.win
        self._saved_sidebar = win.split.get_show_sidebar()
        win.split.set_show_sidebar(False)
        player_bar = getattr(win, "player_bar", None)
        if player_bar is not None:
            self._saved_player_bar = player_bar.get_visible()
            player_bar.set_visible(False)
        win.fullscreen()
        self.fullscreen_button.set_icon_name("view-restore-symbolic")
        self.fullscreen_button.set_tooltip_text("Exit fullscreen  ·  Esc")

    def exit_fullscreen(self) -> None:
        if not self._fullscreen:
            return
        self._fullscreen = False
        win = self.win
        win.unfullscreen()
        win.split.set_show_sidebar(self._saved_sidebar)
        player_bar = getattr(win, "player_bar", None)
        if player_bar is not None:
            player_bar.set_visible(getattr(self, "_saved_player_bar", True))
        self.fullscreen_button.set_icon_name("view-fullscreen-symbolic")
        self.fullscreen_button.set_tooltip_text("Fullscreen")

    def _on_key_pressed(self, _controller, keyval, _keycode, _state) -> bool:
        if keyval == Gdk.KEY_F11:
            self.toggle_fullscreen()
            return True
        if keyval == Gdk.KEY_Escape and self._fullscreen:
            self.exit_fullscreen()
            return True
        return False

    def _load_favourites(self) -> list[str]:
        stored = self.library.config.get("milkdrop_favourites") or []
        if not isinstance(stored, list):
            return []
        return [name for name in stored if isinstance(name, str)]

    def _set_favourite(self, name: str, favourite: bool) -> None:
        if not name:
            return
        names = list(self._favourites)
        if favourite and name not in names:
            names.append(name)
        elif not favourite and name in names:
            names.remove(name)
        else:
            return
        self._favourites = names
        self.library.config.set("milkdrop_favourites", names)

    def _on_spectrum(self, _player, levels) -> None:
        if not self._ready:
            return
        values = [round(value, 3) for value in spectrum_levels(levels)]
        self._js(f"window.setSpectrum({json.dumps(values)})")

    def _on_track_changed(self, _player) -> None:
        track = self.player.current
        if track is None:
            self.title.set_text("Nothing playing")
            self.artist.set_text("")
            return
        self.title.set_text(track.title or "Untitled")
        subtitle = track.artist or ""
        if track.is_radio:
            subtitle = f"{subtitle} · LIVE" if subtitle else "LIVE"
        self.artist.set_text(subtitle)

    def _on_playing_changed(self, _player, playing: bool) -> None:
        if self._ready:
            self._js(f"window.setPlaying({str(playing).lower()})")
            if not playing:
                self._js("window.setSpectrum([])")

    def _on_map(self, *_args) -> None:
        self._mapped = True
        self.player.set_spectrum_enabled(True)
        if self._ready:
            self._js(f"window.setPlaying({str(self.player.playing).lower()})")
            self._js("window.setRunning(true)")
            self.apply_auto_advance()

    def _on_unmap(self, *_args) -> None:
        self._mapped = False
        if self._auto_source:
            GLib.source_remove(self._auto_source)
            self._auto_source = 0
        if self._fullscreen:
            self.exit_fullscreen()
        self.player.set_spectrum_enabled(False)
        if self._ready:
            self._js("window.setRunning(false)")
