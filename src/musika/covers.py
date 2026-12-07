"""Album art loading with on-disk and in-memory caching."""

from __future__ import annotations

import hashlib
import os
import queue
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("GdkPixbuf", "2.0")
gi.require_version("Gdk", "4.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gdk, GdkPixbuf, GLib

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
    """Loads art files and hands back square, cached textures/pixbufs.

    Small thumbnails are loaded on background threads through
    :meth:`texture_async`, so opening a grid or list never decodes images on
    the GTK main thread. Requests for the same file and size share one decode.
    """

    def __init__(self, root: Path, memory_limit: int = 96, workers: int = 3) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._limit = memory_limit
        # Textures are what widgets display; pixbufs are only intermediates or
        # small backdrops. Keeping half as many pixbufs saves memory without
        # evicting the visible grid.
        self._pixbuf_limit = max(24, memory_limit // 2)
        self._cache: OrderedDict[tuple[str, int, float], GdkPixbuf.Pixbuf] = OrderedDict()
        self._textures: OrderedDict[tuple[str, int, float], Gdk.Texture] = OrderedDict()
        self._failed: set[tuple[str, int, float]] = set()
        self._pending: dict[tuple[str, int, float], list[Callable]] = {}
        self._pixbuf_pending: dict[tuple[str, int, float], list[Callable]] = {}
        self._jobs: queue.Queue = queue.Queue()
        self._pixbuf_jobs: queue.Queue = queue.Queue()
        self._generation = 0
        for index in range(max(1, int(workers))):
            thread = threading.Thread(
                target=self._worker, name=f"musika-art-{index}", daemon=True
            )
            thread.start()
        for index in range(max(1, int(workers) // 2)):
            thread = threading.Thread(
                target=self._pixbuf_worker,
                name=f"musika-art-pixbuf-{index}",
                daemon=True,
            )
            thread.start()

    def clear(self) -> None:
        self._generation += 1
        self._cache.clear()
        self._textures.clear()
        self._failed.clear()
        self._pending.clear()
        self._pixbuf_pending.clear()

    # ------------------------------------------------------------------ sync

    def pixbuf(self, art_path: Optional[str], size: int) -> Optional[GdkPixbuf.Pixbuf]:
        key = self._key(art_path, size)
        if key is None or key in self._failed:
            return None
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached
        scaled = self._read_thumb(key, size)
        if scaled is None:
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file(key[0])
            except Exception:
                self._failed.add(key)
                return None
            scaled = self._scale_crop(pixbuf, size)
            self._write_thumb(key, size, scaled)
        self._cache[key] = scaled
        self._trim()
        return scaled

    def texture(self, art_path: Optional[str], size: int) -> Optional[Gdk.Texture]:
        key = self._key(art_path, size)
        if key is None or key in self._failed:
            return None
        texture = self._textures.get(key)
        if texture is not None:
            self._textures.move_to_end(key)
            return texture
        pixbuf = self.pixbuf(art_path, size)
        if pixbuf is None:
            return None
        texture = Gdk.Texture.new_for_pixbuf(pixbuf)
        self._textures[key] = texture
        self._trim()
        return texture

    # ----------------------------------------------------------------- async

    def texture_async(
        self,
        art_path: Optional[str],
        size: int,
        callback: Callable[[Optional[Gdk.Texture]], None],
    ) -> None:
        """Call ``callback`` with a texture, decoding off the main thread.

        Cache hits call back immediately; misses call back later from the GTK
        main loop. Duplicate requests for the same file and size coalesce.
        """
        key = self._key(art_path, size)
        if key is None or key in self._failed:
            callback(None)
            return
        texture = self._textures.get(key)
        if texture is not None:
            self._textures.move_to_end(key)
            callback(texture)
            return
        waiting = self._pending.get(key)
        if waiting is not None:
            waiting.append(callback)
            return
        self._pending[key] = [callback]
        self._jobs.put((self._generation, key, size))

    def pixbuf_async(
        self,
        art_path: Optional[str],
        size: int,
        callback: Callable[[Optional[GdkPixbuf.Pixbuf]], None],
    ) -> None:
        """Decode a cover to a pixbuf off the main thread, for Cairo mode."""
        key = self._key(art_path, size)
        if key is None or key in self._failed:
            callback(None)
            return
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            callback(cached)
            return
        waiting = self._pixbuf_pending.get(key)
        if waiting is not None:
            waiting.append(callback)
            return
        self._pixbuf_pending[key] = [callback]
        self._pixbuf_jobs.put((self._generation, key, size))

    # --------------------------------------------------------------- workers

    def _worker(self) -> None:
        while True:
            generation, key, size = self._jobs.get()
            if generation != self._generation:
                continue
            scaled = self._load_pixbuf(key, size)
            GLib.idle_add(self._finish, generation, key, scaled)

    def _pixbuf_worker(self) -> None:
        while True:
            generation, key, size = self._pixbuf_jobs.get()
            if generation != self._generation:
                continue
            scaled = self._load_pixbuf(key, size)
            GLib.idle_add(self._finish_pixbuf, generation, key, scaled)

    def _load_pixbuf(
        self, key: tuple[str, int, float], size: int
    ) -> Optional[GdkPixbuf.Pixbuf]:
        scaled = self._read_thumb(key, size)
        if scaled is None:
            try:
                pixbuf = GdkPixbuf.Pixbuf.new_from_file(key[0])
                scaled = self._scale_crop(pixbuf, size)
            except Exception:
                return None
            self._write_thumb(key, size, scaled)
        return scaled

    def _finish(
        self,
        generation: int,
        key: tuple[str, int, float],
        pixbuf: Optional[GdkPixbuf.Pixbuf],
    ) -> bool:
        if generation != self._generation:
            return False
        texture = None
        if pixbuf is not None:
            texture = Gdk.Texture.new_for_pixbuf(pixbuf)
            self._cache[key] = pixbuf
            self._textures[key] = texture
            self._trim()
        else:
            self._failed.add(key)
        for callback in self._pending.pop(key, []):
            try:
                callback(texture)
            except Exception:
                pass
        return False

    def _finish_pixbuf(
        self,
        generation: int,
        key: tuple[str, int, float],
        pixbuf: Optional[GdkPixbuf.Pixbuf],
    ) -> bool:
        if generation != self._generation:
            return False
        if pixbuf is not None:
            self._cache[key] = pixbuf
            self._trim()
        else:
            self._failed.add(key)
        for callback in self._pixbuf_pending.pop(key, []):
            try:
                callback(pixbuf)
            except Exception:
                pass
        return False

    # --------------------------------------------------------------- helpers

    @staticmethod
    def _key(art_path: Optional[str], size: int) -> Optional[tuple[str, int, float]]:
        if not art_path:
            return None
        try:
            mtime = os.path.getmtime(art_path)
        except OSError:
            return None
        return (art_path, int(size), mtime)

    def _trim(self) -> None:
        while len(self._cache) > self._pixbuf_limit:
            self._cache.popitem(last=False)
        while len(self._textures) > self._limit:
            self._textures.popitem(last=False)

    def _thumb_path(self, key: tuple[str, int, float], size: int) -> Path:
        digest = hashlib.sha1(f"{key[0]}:{key[2]}".encode("utf-8")).hexdigest()
        return self.root / "thumbs" / str(size) / f"{digest}.jpg"

    def _read_thumb(
        self, key: tuple[str, int, float], size: int
    ) -> Optional[GdkPixbuf.Pixbuf]:
        path = self._thumb_path(key, size)
        try:
            return GdkPixbuf.Pixbuf.new_from_file(str(path))
        except Exception:
            return None

    def _write_thumb(
        self, key: tuple[str, int, float], size: int, pixbuf: GdkPixbuf.Pixbuf
    ) -> None:
        path = self._thumb_path(key, size)
        tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            pixbuf.savev(str(tmp), "jpeg", ["quality"], ["88"])
            os.replace(tmp, path)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass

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
