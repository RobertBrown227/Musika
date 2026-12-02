"""Application entry point."""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Gio", "2.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gst", "1.0")
from gi.repository import Adw, Gdk, Gio, GLib, Gst, Gtk

from . import APP_ICON, APP_ID, APP_NAME
from . import theme
from .config import Config
from .history import PlaybackHistory
from .library import Library
from .mpris import MprisService
from .player import Player
from .service import MusikaService
from .tray import TrayIcon
from .window import MusikaWindow


def load_stylesheet() -> None:
    candidates = [
        Path(__file__).resolve().parents[2] / "data" / "style.css",
        Path(__file__).resolve().parent / "style.css",
        Path("/usr/share/musika/style.css"),
    ]
    for path in candidates:
        if path.is_file():
            provider = Gtk.CssProvider()
            try:
                provider.load_from_path(str(path))
            except Exception as exc:  # a broken stylesheet must not block startup
                print(f"Musika: could not load {path}: {exc}", file=sys.stderr)
                return
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
                )
            return


def register_icon_path() -> None:
    """Make the bundled hicolor icons resolvable while running from the repo."""
    display = Gdk.Display.get_default()
    if display is None:
        return
    theme = Gtk.IconTheme.get_for_display(display)
    candidates = [
        Path(__file__).resolve().parents[2] / "data" / "icons",
        Path(__file__).resolve().parent / "icons",
        Path("/usr/share/musika/icons"),
    ]
    search = list(theme.get_search_path() or [])
    for path in reversed(candidates):
        if path.is_dir():
            value = str(path)
            if value not in search:
                search.insert(0, value)
    theme.set_search_path(search)


class MusikaApplication(Adw.Application):
    __gtype_name__ = "MusikaApplication"

    def __init__(self) -> None:
        super().__init__(
            application_id=APP_ID,
            flags=Gio.ApplicationFlags.DEFAULT_FLAGS,
        )

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        Gst.init(None)
        load_stylesheet()

        self.config = Config()
        theme.apply(self.config.get("color_scheme") or "system")
        self.library = Library(self.config)
        self.player = Player(
            volume=float(self.config.get("volume") or 0.8),
            muted=bool(self.config.get("muted")),
            equalizer_enabled=bool(self.config.get("equalizer_enabled")),
            equalizer_bands=self.config.get("equalizer_bands") or None,
            replaygain_mode=str(self.config.get("replaygain_mode") or "off"),
            gapless=bool(self.config.get("gapless_enabled", True)),
        )
        self.history = PlaybackHistory(self.library, self.player)
        self.player.set_shuffle(bool(self.config.get("shuffle")))
        self.player.set_repeat(self.config.get("repeat") or "off")
        self.service = None
        self.mpris = None
        self.tray = None

    def do_activate(self) -> None:
        register_icon_path()
        Gtk.Window.set_default_icon_name(APP_ICON)
        window = self.props.active_window
        if window is None:
            window = MusikaWindow(self, self.library, self.player)
        window.present()
        if self.service is None:
            connection = self.get_dbus_connection()
            self.service = MusikaService(self.library, self.player, window, connection)
            if connection is not None:
                try:
                    self.mpris = MprisService(connection, self.library, self.player, window)
                except Exception as exc:
                    print(f"Musika: MPRIS unavailable: {exc}", file=sys.stderr)
                try:
                    self.tray = TrayIcon(connection, window, self.player)
                    window.set_tray(self.tray)
                except Exception as exc:
                    print(f"Musika: tray unavailable: {exc}", file=sys.stderr)
        GLib.idle_add(window.auto_scan)

    def do_shutdown(self) -> None:
        self.config.set("volume", round(self.player.volume, 3), save=False)
        self.config.set("muted", self.player.muted, save=False)
        self.config.set("shuffle", self.player.shuffle, save=False)
        self.config.set("repeat", self.player.repeat, save=False)
        self.config.set("equalizer_enabled", self.player.equalizer_enabled, save=False)
        self.config.set(
            "equalizer_bands",
            [round(value, 1) for value in self.player.equalizer_bands],
            save=False,
        )
        self.config.set("replaygain_mode", self.player.replaygain_mode, save=False)
        self.config.set("gapless_enabled", self.player.gapless, save=False)
        self.config.save()
        if self.service is not None:
            self.service.close()
        if self.mpris is not None:
            self.mpris.close()
        if self.tray is not None:
            self.tray.close()
        self.library.scanner.cancel()
        self.history.flush()
        self.player.shutdown()
        Adw.Application.do_shutdown(self)


def main(argv: list[str] | None = None) -> int:
    # Keep WM_CLASS stable even though the app is launched as `python3 -m musika`.
    GLib.set_prgname("musika")
    GLib.set_application_name(APP_NAME)
    app = MusikaApplication()
    return app.run(argv if argv is not None else sys.argv)
