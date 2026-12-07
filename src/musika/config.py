"""Persistent application settings (small JSON file)."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib


def config_dir() -> Path:
    override = os.environ.get("MUSIKA_CONFIG_DIR")
    return Path(override) if override else Path(GLib.get_user_config_dir()) / "musika"


def data_dir() -> Path:
    override = os.environ.get("MUSIKA_DATA_DIR")
    return Path(override) if override else Path(GLib.get_user_data_dir()) / "musika"


def cache_dir() -> Path:
    override = os.environ.get("MUSIKA_CACHE_DIR")
    return Path(override) if override else Path(GLib.get_user_cache_dir()) / "musika"


DEFAULTS: dict[str, Any] = {
    "music_dirs": [],
    "volume": 0.8,
    "muted": False,
    "shuffle": False,
    "repeat": "off",
    "equalizer_enabled": False,
    "equalizer_preset": "Flat",
    "equalizer_bands": [0.0] * 10,
    "equalizer_user_presets": {},
    "color_scheme": "system",
    "low_memory": True,
    "sidebar_visible": True,
    "assistant_session": "",
    "assistant_model": "",
    "opencode_bin": "",
    "ytdlp_bin": "",
    "stream_cache_mb": 2048,
    "close_to_tray": True,
    "last_scan": 0,
    "last_tag_undo": "",
    "songs_sort": "title",
    "grid_scale": 1.0,
    "milkdrop_preset": "Flexi - blame hexcollie twice",
    "milkdrop_favourites": [],
    "visualizer_auto_advance": 0,
    "replaygain_mode": "off",
    "gapless_enabled": True,
    "window_width": 1180,
    "window_height": 760,
    "window_maximized": False,
    "sync_start_on_launch": False,
    "sync_allow_pairing": True,
    "sync_port": 0,
}


class Config:
    """Thread-safe key/value store backed by ~/.config/musika/config.json."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else config_dir() / "config.json"
        self._lock = threading.RLock()
        self._data: dict[str, Any] = dict(DEFAULTS)
        self._load()

    def _load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                for key, value in stored.items():
                    if key in DEFAULTS:
                        self._data[key] = value
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            # A corrupt config should never stop the app from starting.
            pass

    def save(self) -> None:
        with self._lock:
            data = json.loads(json.dumps(self._data))
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".json.tmp")
            try:
                with open(tmp, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, sort_keys=True)
                    fh.write("\n")
                os.replace(tmp, self.path)
            except OSError:
                pass

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any, *, save: bool = True) -> None:
        with self._lock:
            if self._data.get(key) == value:
                return
            self._data[key] = value
        if save:
            self.save()

    @property
    def music_dirs(self) -> list[str]:
        dirs = self.get("music_dirs") or []
        return [d for d in dirs if isinstance(d, str) and os.path.isdir(d)]

    def add_music_dir(self, path: str) -> bool:
        path = os.path.realpath(os.path.expanduser(path))
        if not os.path.isdir(path):
            return False
        dirs = list(self.get("music_dirs") or [])
        if any(os.path.realpath(d) == path for d in dirs if os.path.isdir(d)):
            return False
        dirs.append(path)
        self.set("music_dirs", dirs)
        return True

    def remove_music_dir(self, path: str) -> None:
        target = os.path.realpath(path)
        dirs = [d for d in (self.get("music_dirs") or []) if os.path.realpath(d) != target]
        self.set("music_dirs", dirs)
