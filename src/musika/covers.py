"""Album art loading with on-disk and in-memory caching."""

from __future__ import annotations

import os
from collections import OrderedDict
from pathlib import Path
from typing import Optional

import gi

gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GdkPixbuf

ART_NAMES = ("cover", "folder", "front", "album", "artwork", "albumart")
ART_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")


def art_extension(mime: Optional[str]) -> str:
    mime = (mime or "").lower()
    if "png" in mime:
        return ".png"
    if "webp" in mime:
        return ".webp"
    if "gif" in mime:
        return ".gif"
    if "bmp" in mime:
        return ".bmp"
    return ".jpg"


def find_folder_art(directory: str) -> Optional[str]:
    try:
        entries = {name.casefold(): name for name in os.listdir(directory)}
    except OSError:
        return None
    for stem in ART_NAMES:
        for ext in ART_EXTENSIONS:
            name = entries.get(stem + ext)
            if name:
                candidate = os.path.join(directory, name)
                if os.path.isfile(candidate):
                    return candidate
    return None


class CoverStore:
    """Loads art files and hands back square, cached textures/pixbufs."""

    def __init__(self, root: Path, memory_limit: int = 160) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._limit = memory_limit
        self._cache: OrderedDict[tuple[str, int, float], GdkPixbuf.Pixbuf] = OrderedDict()
        self._textures: OrderedDict[tuple[str, int, float], Gdk.Texture] = OrderedDict()

    def clear(self) -> None:
        self._cache.clear()
        self._textures.clear()

    def pixbuf(self, art_path: Optional[str], size: int) -> Optional[GdkPixbuf.Pixbuf]:
        if not art_path:
            return None
        try:
            mtime = os.path.getmtime(art_path)
        except OSError:
            return None
        key = (art_path, size, mtime)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file(art_path)
        except Exception:
            return None
        scaled = self._scale_crop(pixbuf, size)
        self._cache[key] = scaled
        while len(self._cache) > self._limit:
            self._cache.popitem(last=False)
        return scaled

    def texture(self, art_path: Optional[str], size: int) -> Optional[Gdk.Texture]:
        pixbuf = self.pixbuf(art_path, size)
        if pixbuf is None:
            return None
        key = (art_path or "", size, os.path.getmtime(art_path) if art_path else 0.0)
        texture = self._textures.get(key)
        if texture is None:
            texture = Gdk.Texture.new_for_pixbuf(pixbuf)
            self._textures[key] = texture
            while len(self._textures) > self._limit:
                self._textures.popitem(last=False)
        else:
            self._textures.move_to_end(key)
        return texture

    @staticmethod
    def _scale_crop(pixbuf: GdkPixbuf.Pixbuf, size: int) -> GdkPixbuf.Pixbuf:
        width = pixbuf.get_width()
        height = pixbuf.get_height()
        if width <= 0 or height <= 0:
            raise ValueError("invalid image")
        scale = max(size / width, size / height)
        new_width = max(size, int(round(width * scale)))
        new_height = max(size, int(round(height * scale)))
        scaled = pixbuf.scale_simple(new_width, new_height, GdkPixbuf.InterpType.BILINEAR)
        offset_x = (new_width - size) // 2
        offset_y = (new_height - size) // 2
        return scaled.new_subpixbuf(offset_x, offset_y, size, size).copy()
