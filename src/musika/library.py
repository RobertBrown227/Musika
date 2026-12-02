"""Library facade: database + cover cache + background scanner."""

from __future__ import annotations

import time

import gi

gi.require_version("GObject", "2.0")
from gi.repository import GObject

from .config import Config, cache_dir
from .covers import CoverStore
from .db import Database
from .scanner import Scanner


class Library(GObject.Object):
    __gtype_name__ = "MusikaLibrary"

    __gsignals__ = {
        "changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "scan-started": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "scan-progress": (GObject.SignalFlags.RUN_FIRST, None, (int, int, str)),
        "scan-finished": (GObject.SignalFlags.RUN_FIRST, None, (int, int, int)),
        "error": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, config: Config) -> None:
        super().__init__()
        self.config = config
        self.db = Database()
        self.cover_dir = cache_dir() / "covers"
        self.covers = CoverStore(self.cover_dir)
        self.scanner = Scanner(self)

        self.scanner.connect("progress", self._on_progress)
        self.scanner.connect("finished", self._on_finished)
        self.scanner.connect("error", self._on_error)

    # ------------------------------------------------------------------ scans

    @property
    def scanning(self) -> bool:
        return self.scanner.running

    def start_scan(self, force: bool = False) -> bool:
        if not self.config.music_dirs:
            return False
        if self.scanner.start(force):
            self.emit("scan-started")
            return True
        return False

    def _on_progress(self, _scanner, done: int, total: int, filename: str) -> None:
        self.emit("scan-progress", done, total, filename)

    def _on_finished(self, _scanner, updated: int, added: int, removed: int) -> None:
        self.config.set("last_scan", int(time.time()))
        self.db.recompute_compilations()
        self.covers.clear()
        self.emit("changed")
        self.emit("scan-finished", updated, added, removed)

    def _on_error(self, _scanner, message: str) -> None:
        self.emit("error", message)

    def scan_if_needed(self) -> None:
        """Incremental scan on startup; unchanged files are skipped by mtime/size."""
        if self.scanning or not self.config.music_dirs:
            return
        self.start_scan()

    # ---------------------------------------------------------------- folders

    def add_folder(self, path: str) -> bool:
        if self.config.add_music_dir(path):
            self.start_scan()
            return True
        return False

    def remove_folder(self, path: str) -> None:
        self.config.remove_music_dir(path)
        if self.config.music_dirs:
            self.start_scan()
            return
        # Last folder gone: drop the catalog outright, otherwise the next scan
        # never runs and its tracks would linger forever.
        removed = self.db.clear_library()
        self.covers.clear()
        self.emit("changed")
        self.emit("scan-finished", 0, 0, removed)
