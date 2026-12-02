"""Background library scanner: walks folders, reads tags, caches cover art."""

from __future__ import annotations

import base64
import hashlib
import os
import threading
import time
from typing import Optional

import gi

gi.require_version("GLib", "2.0")
gi.require_version("GObject", "2.0")
from gi.repository import GLib, GObject

import mutagen
import mutagen.flac
import mutagen.id3
import mutagen.mp4
import mutagen.oggopus
import mutagen.oggvorbis

from .covers import art_extension, find_folder_art
from .db import Database

AUDIO_EXTENSIONS = {
    ".mp3", ".m4a", ".m4b", ".mp4", ".flac", ".ogg", ".oga", ".opus",
    ".wav", ".wave", ".wma", ".aac", ".aiff", ".aif", ".ape", ".wv",
}

TITLE_KEYS = ("TIT2", "title", "\xa9nam", "TITLE")
ARTIST_KEYS = ("TPE1", "artist", "\xa9ART", "ARTIST")
ALBUMARTIST_KEYS = ("TPE2", "albumartist", "album artist", "aART", "ALBUMARTIST", "ALBUM ARTIST")
ALBUM_KEYS = ("TALB", "album", "\xa9alb", "ALBUM")
TRACK_KEYS = ("TRCK", "tracknumber", "trkn", "TRACKNUMBER", "track")
DISC_KEYS = ("TPOS", "discnumber", "disk", "DISCNUMBER", "disc")
GENRE_KEYS = ("TCON", "genre", "\xa9gen", "GENRE")
SUBGENRE_KEYS = (
    "TXXX:SUBGENRE", "SUBGENRE", "subgenre",
    "----:com.apple.iTunes:SUBGENRE",
)
DATE_KEYS = ("TDRC", "TYER", "date", "\xa9day", "DATE", "year", "YEAR")
REPLAYGAIN_TRACK_KEYS = (
    "TXXX:REPLAYGAIN_TRACK_GAIN", "TXXX:replaygain_track_gain",
    "replaygain_track_gain", "REPLAYGAIN_TRACK_GAIN",
    "----:com.apple.iTunes:replaygain_track_gain",
    "----:com.apple.iTunes:REPLAYGAIN_TRACK_GAIN",
)
REPLAYGAIN_ALBUM_KEYS = (
    "TXXX:REPLAYGAIN_ALBUM_GAIN", "TXXX:replaygain_album_gain",
    "replaygain_album_gain", "REPLAYGAIN_ALBUM_GAIN",
    "----:com.apple.iTunes:replaygain_album_gain",
    "----:com.apple.iTunes:REPLAYGAIN_ALBUM_GAIN",
)
REPLAYGAIN_PEAK_KEYS = (
    "TXXX:REPLAYGAIN_TRACK_PEAK", "TXXX:replaygain_track_peak",
    "replaygain_track_peak", "REPLAYGAIN_TRACK_PEAK",
    "----:com.apple.iTunes:replaygain_track_peak",
    "----:com.apple.iTunes:REPLAYGAIN_TRACK_PEAK",
)


def _tag_text(tags, keys: tuple[str, ...]) -> Optional[str]:
    if tags is None:
        return None
    for key in keys:
        try:
            value = tags.get(key)
        except Exception:
            continue
        if not value:
            continue
        if isinstance(value, list):
            if not value:
                continue
            value = value[0]
        if hasattr(value, "text"):
            text = value.text
            if isinstance(text, list):
                text = text[0] if text else ""
            value = text
        if isinstance(value, bytes):
            try:
                value = value.decode("utf-8", "replace")
            except Exception:
                value = ""
        text = str(value).strip()
        if text:
            return text
    return None


def _number(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    digits = ""
    for char in text:
        if char.isdigit():
            digits += char
        else:
            break
    return int(digits) if digits else None


def _year(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    for token in text.replace("/", " ").replace("-", " ").split():
        if len(token) == 4 and token.isdigit():
            return int(token)
    return _number(text[:4])


def _gain(text: Optional[str]) -> Optional[float]:
    """Parse a ReplayGain value such as ``-7.23 dB`` into a float."""
    if not text:
        return None
    cleaned = text.strip().lower().replace("db", "").replace(",", ".").strip()
    try:
        value = float(cleaned)
    except ValueError:
        return None
    return value if -60.0 <= value <= 60.0 else None


def _peak(text: Optional[str]) -> Optional[float]:
    if not text:
        return None
    try:
        value = float(text.strip().replace(",", "."))
    except ValueError:
        return None
    return value if 0.0 < value <= 8.0 else None


def _clean_genre(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    text = text.strip()
    if text.startswith("("):
        end = text.find(")")
        if end != -1:
            text = text[end + 1:].strip()
    for separator in (";", "/"):
        if separator in text:
            text = text.split(separator)[0].strip()
    return text or None


def _embedded_art(audio) -> tuple[Optional[bytes], Optional[str]]:
    try:
        if isinstance(audio, mutagen.id3.ID3FileType):
            tags = audio.tags
            if tags:
                for key in tags.keys():
                    if key.startswith("APIC"):
                        frame = tags[key]
                        if frame.data:
                            return bytes(frame.data), frame.mime
        if isinstance(audio, mutagen.flac.FLAC) and audio.pictures:
            picture = audio.pictures[0]
            return bytes(picture.data), picture.mime
        if isinstance(audio, mutagen.mp4.MP4):
            tags = audio.tags
            if tags and tags.get("covr"):
                cover = tags["covr"][0]
                mime = "image/png" if cover.imageformat == mutagen.mp4.MP4Cover.FORMAT_PNG else "image/jpeg"
                return bytes(cover), mime
        if isinstance(audio, (mutagen.oggvorbis.OggVorbis, mutagen.oggopus.OggOpus)):
            blocks = audio.get("metadata_block_picture") or []
            if blocks:
                picture = mutagen.flac.Picture(base64.b64decode(blocks[0]))
                return bytes(picture.data), picture.mime
    except Exception:
        pass
    return None, None


class Scanner(GObject.Object):
    """Scans the configured folders on a worker thread."""

    __gtype_name__ = "MusikaScanner"

    __gsignals__ = {
        "progress": (GObject.SignalFlags.RUN_FIRST, None, (int, int, str)),
        "finished": (GObject.SignalFlags.RUN_FIRST, None, (int, int, int)),
        "error": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, library) -> None:
        super().__init__()
        self.library = library
        self._thread: Optional[threading.Thread] = None
        self._cancel = threading.Event()

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def cancel(self) -> None:
        self._cancel.set()

    def start(self, force: bool = False) -> bool:
        if self.running:
            return False
        self._cancel.clear()
        self._thread = threading.Thread(
            target=self._run, args=(force,), name="musika-scanner", daemon=True
        )
        self._thread.start()
        return True

    # -------------------------------------------------------------- internals

    def _run(self, force: bool) -> None:
        try:
            self._scan(force)
        except Exception as exc:  # keep the UI informed instead of dying silently
            GLib.idle_add(self.emit, "error", f"Scan failed: {exc}")

    def _collect(self) -> list[str]:
        paths: list[str] = []
        for root_dir in self.library.config.music_dirs:
            for dirpath, dirnames, filenames in os.walk(root_dir, followlinks=False):
                dirnames[:] = sorted(
                    d for d in dirnames if not d.startswith(".") and d != "node_modules"
                )
                for filename in sorted(filenames):
                    if filename.startswith("."):
                        continue
                    if os.path.splitext(filename)[1].lower() in AUDIO_EXTENSIONS:
                        paths.append(os.path.join(dirpath, filename))
        return paths

    #: Rows per write transaction. Small enough to keep memory flat, large
    #: enough that SQLite is not checkpointing the WAL once per file.
    BATCH_SIZE = 200

    def _scan(self, force: bool) -> None:
        reader = self.library.db
        # The scanner writes through its own connection. WAL lets the UI keep
        # reading while that connection writes, instead of queueing behind it.
        writer = self.library.db.writer()
        covers_dir = self.library.cover_dir
        paths = self._collect()
        total = len(paths)
        existing = reader.existing_tracks()
        seen: list[str] = []
        updated = 0
        added_ids = 0
        last_emit = 0.0
        folder_art: dict[str, Optional[str]] = {}
        batch: list[dict] = []

        def flush() -> None:
            nonlocal updated
            if batch:
                writer.upsert_tracks(batch)
                updated += len(batch)
                batch.clear()

        for index, path in enumerate(paths, start=1):
            if self._cancel.is_set():
                break
            seen.append(path)
            try:
                stat = os.stat(path)
            except OSError:
                continue

            previous = existing.get(path)
            unchanged = (
                not force
                and previous is not None
                and abs(previous[0] - stat.st_mtime) < 1.0
                and previous[1] == stat.st_size
            )

            now = time.monotonic()
            if unchanged:
                if index % 25 == 0 or now - last_emit > 0.15:
                    GLib.idle_add(self.emit, "progress", index, total, os.path.basename(path))
                    last_emit = now
                continue

            record = self._read_file(path, stat, covers_dir, folder_art)
            if record is None:
                continue
            batch.append(record)
            if previous is None:
                added_ids += 1
            if len(batch) >= self.BATCH_SIZE:
                flush()

            if now - last_emit > 0.12:
                GLib.idle_add(self.emit, "progress", index, total, os.path.basename(path))
                last_emit = now

        flush()
        removed = 0
        if seen:
            removed = writer.remove_missing_tracks(seen)
        writer.close()
        GLib.idle_add(self.emit, "progress", total, total, "")
        GLib.idle_add(self.emit, "finished", updated, added_ids, removed)

    def _read_file(self, path: str, stat, covers_dir, folder_art) -> Optional[dict]:
        try:
            audio = mutagen.File(path)
        except Exception:
            audio = None

        tags = getattr(audio, "tags", None)
        title = _tag_text(tags, TITLE_KEYS) or os.path.splitext(os.path.basename(path))[0]
        artist = _tag_text(tags, ARTIST_KEYS) or "Unknown Artist"
        album_artist = _tag_text(tags, ALBUMARTIST_KEYS)
        album = _tag_text(tags, ALBUM_KEYS)
        genre = _clean_genre(_tag_text(tags, GENRE_KEYS))
        subgenre = _tag_text(tags, SUBGENRE_KEYS)
        year = _year(_tag_text(tags, DATE_KEYS))
        track_no = _number(_tag_text(tags, TRACK_KEYS))
        disc_no = _number(_tag_text(tags, DISC_KEYS))
        rg_track_gain = _gain(_tag_text(tags, REPLAYGAIN_TRACK_KEYS))
        rg_album_gain = _gain(_tag_text(tags, REPLAYGAIN_ALBUM_KEYS))
        rg_track_peak = _peak(_tag_text(tags, REPLAYGAIN_PEAK_KEYS))

        info = getattr(audio, "info", None)
        duration = float(getattr(info, "length", 0.0) or 0.0)
        bitrate = int(getattr(info, "bitrate", 0) or 0) or None
        samplerate = int(getattr(info, "sample_rate", 0) or 0) or None
        channels = int(getattr(info, "channels", 0) or 0) or None

        art_path = None
        data, mime = _embedded_art(audio) if audio is not None else (None, None)
        if data:
            key = hashlib.sha1(
                f"{(album_artist or artist).casefold()}|{(album or path).casefold()}".encode()
            ).hexdigest()
            target = os.path.join(covers_dir, key + art_extension(mime))
            if not os.path.exists(target) or os.path.getsize(target) != len(data):
                try:
                    with open(target, "wb") as fh:
                        fh.write(data)
                except OSError:
                    target = None
            art_path = target
        if not art_path:
            directory = os.path.dirname(path)
            if directory not in folder_art:
                folder_art[directory] = find_folder_art(directory)
            art_path = folder_art[directory]

        return {
            "path": path,
            "title": title,
            "artist": artist,
            "albumartist": album_artist,
            "album": album,
            "track_no": track_no,
            "disc_no": disc_no,
            "genre": genre,
            "subgenre": subgenre,
            "year": year,
            "duration": duration,
            "bitrate": bitrate,
            "samplerate": samplerate,
            "channels": channels,
            "size": stat.st_size,
            "mtime": stat.st_mtime,
            "art_path": art_path,
            "rg_track_gain": rg_track_gain,
            "rg_track_peak": rg_track_peak,
            "rg_album_gain": rg_album_gain,
        }
