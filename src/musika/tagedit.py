"""Tag reading and writing for local audio files, with an undo journal.

The module is deliberately free of GTK so it can run on a worker thread and in
tests. Every write edits a temporary sibling and replaces the original, so a
failure never leaves a half-written audio file behind. The old values for every
batch are flushed to ``data_dir()/backups/tag-edits/<batch_id>/`` before the
first file is touched.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import stat
import tempfile
import time
import uuid
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Sequence

import mutagen
import mutagen.flac
import mutagen.id3
import mutagen.mp4

from .config import Config, data_dir

MANIFEST_SCHEMA = "musika-tag-undo/1"

SUPPORTED_EXTENSIONS = {".mp3", ".flac", ".m4a", ".m4b", ".mp4", ".ogg", ".oga", ".opus"}

_NUMBER_FIELDS = ("track_no", "disc_no", "year")


class TagWriteError(Exception):
    """A tag or cover write was refused or failed."""


@dataclass(frozen=True)
class TagFields:
    title: str | None = None
    artist: str | None = None
    album_artist: str | None = None
    album: str | None = None
    track_no: int | None = None
    disc_no: int | None = None
    year: int | None = None
    genre: str | None = None
    subgenre: str | None = None


@dataclass
class TagChange:
    path: str
    format: str
    fields: dict[str, tuple[object, object]]
    supported: bool = True
    reason: str = ""


# --------------------------------------------------------------------- helpers


def _leading_int(text: str | None) -> int | None:
    if not text:
        return None
    digits = ""
    for char in str(text).strip():
        if char.isdigit():
            digits += char
        elif digits:
            break
    return int(digits) if digits else None


def _first_text(values) -> str | None:
    if not values:
        return None
    value = values[0] if isinstance(values, list) else values
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    elif isinstance(value, mutagen.mp4.MP4FreeForm):
        value = bytes(value).decode("utf-8", "replace")
    text = str(value).strip()
    return text or None


def _normalise(name: str, value) -> object:
    """Turn an editor value into what gets written; None means "clear"."""
    if name in _NUMBER_FIELDS:
        try:
            number = int(value)
        except (TypeError, ValueError):
            raise TagWriteError(f"{name.replace('_', ' ')} must be a number")
        return number if number > 0 else None
    text = str(value).strip()
    return text or None


def _read_only_reason(extension: str) -> str:
    label = extension.lstrip(".").upper() or "This format"
    return (
        f"{label} files are read-only in Musika. "
        "Supported formats: MP3, FLAC, M4A/M4B/MP4, OGG and Opus."
    )


def _format_for(extension: str) -> str | None:
    extension = extension.lower()
    if extension == ".mp3":
        return "id3"
    if extension == ".flac":
        return "flac"
    if extension in (".m4a", ".m4b", ".mp4"):
        return "mp4"
    if extension in (".ogg", ".oga"):
        return "vorbis"
    if extension == ".opus":
        return "opus"
    return None


def _open(path: str | Path):
    try:
        audio = mutagen.File(path)
    except Exception as exc:
        raise TagWriteError(f"Could not read tags: {exc}") from exc
    if audio is None:
        raise TagWriteError("Unsupported or unreadable audio file")
    return audio


def _ensure_tags(audio):
    if getattr(audio, "tags", None) is None:
        audio.add_tags()
    return audio.tags


# --------------------------------------------------------------------- backends


class _ID3Backend:
    name = "id3"

    keys = {
        "title": "TIT2",
        "artist": "TPE1",
        "album_artist": "TPE2",
        "album": "TALB",
        "track_no": "TRCK",
        "disc_no": "TPOS",
        "year": "TDRC",
        "genre": "TCON",
        "subgenre": "TXXX:SUBGENRE",
    }

    @staticmethod
    def _text(tags, key: str) -> str | None:
        try:
            frame = tags.get(key)
        except Exception:
            return None
        if frame is None:
            return None
        text = getattr(frame, "text", None)
        if isinstance(text, list):
            text = text[0] if text else None
        if text is None:
            return None
        return str(text).strip() or None

    @staticmethod
    def _put(tags, key: str, text: str) -> None:
        if key.startswith("TXXX:"):
            desc = key.split(":", 1)[1]
            tags.setall(key, [mutagen.id3.TXXX(encoding=3, desc=desc, text=[text])])
            return
        frame_class = mutagen.id3.Frames[key]
        tags.setall(key, [frame_class(encoding=3, text=[text])])

    @staticmethod
    def _delete(tags, key: str) -> None:
        try:
            tags.delall(key)
        except Exception:
            pass

    def _number_text(self, tags, key: str, number: int) -> str:
        current = self._text(tags, key)
        total = None
        if current and "/" in current:
            tail = current.split("/", 1)[1].strip()
            if tail.isdigit():
                total = int(tail)
        return f"{number}/{total}" if total else str(number)

    def read(self, audio) -> TagFields:
        tags = audio.tags
        return TagFields(
            title=self._text(tags, "TIT2"),
            artist=self._text(tags, "TPE1"),
            album_artist=self._text(tags, "TPE2"),
            album=self._text(tags, "TALB"),
            track_no=_leading_int(self._text(tags, "TRCK")),
            disc_no=_leading_int(self._text(tags, "TPOS")),
            year=_leading_int(self._text(tags, "TDRC")),
            genre=self._text(tags, "TCON"),
            subgenre=self._text(tags, "TXXX:SUBGENRE"),
        )

    def raw(self, audio, name: str) -> object:
        return self._text(audio.tags, self.keys[name])

    def set(self, audio, values: dict[str, object]) -> None:
        tags = _ensure_tags(audio)
        for name, value in values.items():
            key = self.keys[name]
            if value is None:
                self._delete(tags, key)
            elif name in ("track_no", "disc_no"):
                self._put(tags, key, self._number_text(tags, key, int(value)))
            else:
                self._put(tags, key, str(value))

    def restore(self, audio, raw: dict[str, object]) -> None:
        tags = _ensure_tags(audio)
        for name, value in raw.items():
            key = self.keys.get(name)
            if key is None:
                continue
            if value is None or value == "":
                self._delete(tags, key)
            else:
                self._put(tags, key, str(value))

    def get_cover(self, audio) -> tuple[bytes, str] | None:
        tags = audio.tags
        if tags is None:
            return None
        try:
            keys = list(tags.keys())
        except Exception:
            return None
        for key in keys:
            if not key.startswith("APIC"):
                continue
            frame = tags[key]
            if int(getattr(frame, "type", 0)) == 3 and frame.data:
                return bytes(frame.data), frame.mime or "image/jpeg"
        return None

    def _delete_front(self, tags) -> None:
        for key in list(tags.keys()):
            if not key.startswith("APIC"):
                continue
            if int(getattr(tags[key], "type", 0)) == 3:
                del tags[key]

    def set_cover(self, audio, data: bytes, mime: str) -> None:
        tags = _ensure_tags(audio)
        self._delete_front(tags)
        desc = ""
        for key in tags.keys():
            if key.startswith("APIC") and not getattr(tags[key], "desc", ""):
                desc = "front"
                break
        tags.add(
            mutagen.id3.APIC(encoding=3, mime=mime, type=3, desc=desc, data=data)
        )

    def clear_cover(self, audio) -> None:
        tags = audio.tags
        if tags is not None:
            self._delete_front(tags)


class _VorbisBackend:
    name = "vorbis"

    keys = {
        "title": "title",
        "artist": "artist",
        "album_artist": "albumartist",
        "album": "album",
        "track_no": "tracknumber",
        "disc_no": "discnumber",
        "year": "date",
        "genre": "genre",
        "subgenre": "subgenre",
    }

    @staticmethod
    def _text(audio, key: str) -> str | None:
        try:
            return _first_text(audio.get(key))
        except Exception:
            return None

    @staticmethod
    def _delete(audio, key: str) -> None:
        try:
            if audio.get(key):
                del audio[key]
        except Exception:
            pass

    def read(self, audio) -> TagFields:
        return TagFields(
            title=self._text(audio, "title"),
            artist=self._text(audio, "artist"),
            album_artist=self._text(audio, "albumartist"),
            album=self._text(audio, "album"),
            track_no=_leading_int(self._text(audio, "tracknumber")),
            disc_no=_leading_int(self._text(audio, "discnumber")),
            year=_leading_int(self._text(audio, "date")),
            genre=self._text(audio, "genre"),
            subgenre=self._text(audio, "subgenre"),
        )

    def raw(self, audio, name: str) -> object:
        return self._text(audio, self.keys[name])

    def set(self, audio, values: dict[str, object]) -> None:
        for name, value in values.items():
            key = self.keys[name]
            if value is None:
                self._delete(audio, key)
            else:
                audio[key] = [str(value)]

    def restore(self, audio, raw: dict[str, object]) -> None:
        for name, value in raw.items():
            key = self.keys.get(name)
            if key is None:
                continue
            if value is None or value == "":
                self._delete(audio, key)
            else:
                audio[key] = [str(value)]

    @staticmethod
    def _pictures(audio) -> list[mutagen.flac.Picture]:
        pictures = []
        try:
            blocks = audio.get("metadata_block_picture") or []
        except Exception:
            return pictures
        for block in blocks:
            try:
                pictures.append(mutagen.flac.Picture(base64.b64decode(block)))
            except Exception:
                continue
        return pictures

    @staticmethod
    def _write_pictures(audio, pictures: list[mutagen.flac.Picture]) -> None:
        if pictures:
            audio["metadata_block_picture"] = [
                base64.b64encode(picture.write()).decode("ascii") for picture in pictures
            ]
        else:
            _VorbisBackend._delete(audio, "metadata_block_picture")

    def get_cover(self, audio) -> tuple[bytes, str] | None:
        for picture in self._pictures(audio):
            if int(picture.type) == 3 and picture.data:
                return bytes(picture.data), picture.mime or "image/jpeg"
        return None

    def set_cover(self, audio, data: bytes, mime: str) -> None:
        pictures = [p for p in self._pictures(audio) if int(p.type) != 3]
        picture = mutagen.flac.Picture()
        picture.type = 3
        picture.mime = mime
        picture.data = data
        pictures.append(picture)
        self._write_pictures(audio, pictures)

    def clear_cover(self, audio) -> None:
        pictures = [p for p in self._pictures(audio) if int(p.type) != 3]
        self._write_pictures(audio, pictures)


class _FlacBackend(_VorbisBackend):
    name = "flac"

    @staticmethod
    def _pictures(audio) -> list[mutagen.flac.Picture]:
        return list(audio.pictures)

    @staticmethod
    def _write_pictures(audio, pictures: list[mutagen.flac.Picture]) -> None:
        audio.clear_pictures()
        for picture in pictures:
            audio.add_picture(picture)


class _MP4Backend:
    name = "mp4"

    keys = {
        "title": "\xa9nam",
        "artist": "\xa9ART",
        "album_artist": "aART",
        "album": "\xa9alb",
        "track_no": "trkn",
        "disc_no": "disk",
        "year": "\xa9day",
        "genre": "\xa9gen",
        "subgenre": "----:com.apple.iTunes:SUBGENRE",
    }

    @staticmethod
    def _text(tags, key: str) -> str | None:
        if tags is None:
            return None
        try:
            return _first_text(tags.get(key))
        except Exception:
            return None

    @staticmethod
    def _delete(tags, key: str) -> None:
        try:
            if key in tags:
                del tags[key]
        except Exception:
            pass

    @staticmethod
    def _pair(audio, key: str) -> tuple[int, int] | None:
        tags = audio.tags
        if tags is None:
            return None
        try:
            values = tags.get(key)
        except Exception:
            return None
        if not values:
            return None
        value = values[0]
        if isinstance(value, tuple) and value:
            return int(value[0]), int(value[1]) if len(value) > 1 else 0
        return None

    def read(self, audio) -> TagFields:
        tags = audio.tags
        track = self._pair(audio, "trkn")
        disc = self._pair(audio, "disk")
        year = _leading_int(self._text(tags, "\xa9day"))
        return TagFields(
            title=self._text(tags, "\xa9nam"),
            artist=self._text(tags, "\xa9ART"),
            album_artist=self._text(tags, "aART"),
            album=self._text(tags, "\xa9alb"),
            track_no=track[0] if track else None,
            disc_no=disc[0] if disc else None,
            year=year,
            genre=self._text(tags, "\xa9gen"),
            subgenre=self._text(tags, "----:com.apple.iTunes:SUBGENRE"),
        )

    def raw(self, audio, name: str) -> object:
        if name in ("track_no", "disc_no"):
            pair = self._pair(audio, self.keys[name])
            return [pair[0], pair[1]] if pair else None
        return self._text(audio.tags, self.keys[name])

    def _put_pair(self, tags, key: str, number: int) -> None:
        pair = self._pair_from_tags(tags, key)
        total = pair[1] if pair and pair[1] > 0 else 0
        tags[key] = [(number, total)]

    @staticmethod
    def _pair_from_tags(tags, key: str) -> tuple[int, int] | None:
        try:
            values = tags.get(key)
        except Exception:
            return None
        if not values:
            return None
        value = values[0]
        if isinstance(value, tuple) and value:
            return int(value[0]), int(value[1]) if len(value) > 1 else 0
        return None

    def set(self, audio, values: dict[str, object]) -> None:
        tags = _ensure_tags(audio)
        for name, value in values.items():
            key = self.keys[name]
            if value is None:
                self._delete(tags, key)
            elif name in ("track_no", "disc_no"):
                self._put_pair(tags, key, int(value))
            elif name == "subgenre":
                tags[key] = [mutagen.mp4.MP4FreeForm(str(value).encode("utf-8"))]
            else:
                tags[key] = [str(value)]

    def restore(self, audio, raw: dict[str, object]) -> None:
        tags = _ensure_tags(audio)
        for name, value in raw.items():
            key = self.keys.get(name)
            if key is None:
                continue
            if name in ("track_no", "disc_no"):
                if not value:
                    self._delete(tags, key)
                else:
                    tags[key] = [tuple(int(part) for part in value)]
            elif name == "subgenre":
                if value is None or value == "":
                    self._delete(tags, key)
                else:
                    tags[key] = [mutagen.mp4.MP4FreeForm(str(value).encode("utf-8"))]
            elif value is None or value == "":
                self._delete(tags, key)
            else:
                tags[key] = [str(value)]

    def get_cover(self, audio) -> tuple[bytes, str] | None:
        tags = audio.tags
        if tags is None:
            return None
        covers = tags.get("covr") or []
        if not covers:
            return None
        cover = covers[0]
        mime = (
            "image/png"
            if cover.imageformat == mutagen.mp4.MP4Cover.FORMAT_PNG
            else "image/jpeg"
        )
        return bytes(cover), mime

    def set_cover(self, audio, data: bytes, mime: str) -> None:
        tags = _ensure_tags(audio)
        covers = list(tags.get("covr") or [])
        image_format = (
            mutagen.mp4.MP4Cover.FORMAT_PNG
            if "png" in (mime or "").lower()
            else mutagen.mp4.MP4Cover.FORMAT_JPEG
        )
        new_cover = mutagen.mp4.MP4Cover(data, imageformat=image_format)
        tags["covr"] = [new_cover] + covers[1:]

    def clear_cover(self, audio) -> None:
        tags = audio.tags
        if tags is None:
            return
        covers = list(tags.get("covr") or [])
        remaining = covers[1:]
        if remaining:
            tags["covr"] = remaining
        elif "covr" in tags:
            del tags["covr"]


_BACKENDS = {
    "id3": _ID3Backend(),
    "flac": _FlacBackend(),
    "vorbis": _VorbisBackend(),
    "opus": _VorbisBackend(),
    "mp4": _MP4Backend(),
}


# ---------------------------------------------------------------- safety checks


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root and path != root
    except ValueError:
        return False


def _resolve_writable(
    path: str | Path, allowed_dirs: Sequence[str] | None
) -> tuple[Path, str]:
    raw = os.fspath(path)
    if os.path.islink(raw):
        raise TagWriteError("Refusing to edit a symbolic link")
    real = os.path.realpath(raw)
    if not os.path.exists(real):
        raise TagWriteError(f"File not found: {raw}")
    if not os.path.isfile(real):
        raise TagWriteError(f"Not a regular file: {raw}")
    extension = os.path.splitext(real)[1].lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise TagWriteError(_read_only_reason(extension))
    dirs = allowed_dirs if allowed_dirs is not None else Config().music_dirs
    roots = [os.path.realpath(os.fspath(root)) for root in dirs]
    if not any(_inside(real, root) for root in roots):
        raise TagWriteError("File is outside the configured music folders")
    return Path(real), _format_for(extension) or ""


def _resolve_undo(path: str) -> Path:
    if os.path.islink(path):
        raise TagWriteError(f"Refusing to edit a symbolic link: {path}")
    real = os.path.realpath(path)
    if not os.path.isfile(real):
        raise TagWriteError(f"File has moved or been deleted: {path}")
    if os.path.splitext(real)[1].lower() not in SUPPORTED_EXTENSIONS:
        raise TagWriteError(f"Unsupported format for undo: {path}")
    return Path(real)


# --------------------------------------------------------------------- journal


def _journal_dir(batch_id: str) -> Path:
    if (
        not isinstance(batch_id, str)
        or not batch_id
        or os.path.basename(batch_id) != batch_id
        or batch_id in (".", "..")
    ):
        raise TagWriteError("Invalid undo batch id")
    return data_dir() / "backups" / "tag-edits" / batch_id


def _fsync_dir(directory: Path) -> None:
    try:
        handle = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(handle)
    except OSError:
        pass
    finally:
        os.close(handle)


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    except BaseException:
        try:
            os.unlink(name)
        except OSError:
            pass
        raise
    _fsync_dir(path.parent)


def _load_manifest(batch_id: str) -> dict | None:
    path = _journal_dir(batch_id) / "manifest.json"
    try:
        with open(path, encoding="utf-8") as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _save_manifest(batch_id: str, manifest: dict) -> None:
    directory = _journal_dir(batch_id)
    payload = json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8") + b"\n"
    _write_atomic(directory / "manifest.json", payload)


def _read_old_records(batch_id: str) -> list[dict]:
    path = _journal_dir(batch_id) / "old-tags.jsonl"
    records: list[dict] = []
    try:
        with open(path, encoding="utf-8") as stream:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict) and record.get("path"):
                    records.append(record)
    except OSError:
        pass
    return records


def _write_old_records(batch_id: str, records: list[dict]) -> None:
    lines = "".join(json.dumps(record, sort_keys=True) + "\n" for record in records)
    _write_atomic(_journal_dir(batch_id) / "old-tags.jsonl", lines.encode("utf-8"))


def _cover_name(path: str) -> str:
    return hashlib.sha1(path.encode("utf-8")).hexdigest()[:16] + ".bin"


def _record(
    batch_id: str,
    path: str,
    format_name: str,
    changes: dict[str, tuple[object, object]],
    raw: dict[str, object],
    *,
    cover_edit: bool = False,
    old_cover: tuple[bytes, str] | None = None,
) -> None:
    """Persist the undo data for one file before its audio is modified."""
    directory = _journal_dir(batch_id)
    directory.mkdir(parents=True, exist_ok=True)
    manifest = _load_manifest(batch_id)
    if manifest is None:
        manifest = {
            "schema": MANIFEST_SCHEMA,
            "batch": batch_id,
            "created_at": time.time(),
            "files": [],
            "undone": False,
        }
    elif manifest.get("undone"):
        raise TagWriteError("That undo batch has already been undone")

    entry = next(
        (item for item in manifest.get("files", []) if item.get("path") == path), None
    )
    if entry is None:
        entry = {"path": path, "format": format_name, "fields": {}}
        manifest.setdefault("files", []).append(entry)

    records = _read_old_records(batch_id)
    record = next((item for item in records if item.get("path") == path), None)
    if record is None:
        record = {"path": path, "format": format_name, "raw": {}}
        records.append(record)

    # Fields already in the batch keep their first old value: undo must return
    # to the state before the batch started, not the state before the last file.
    for name, (old, new) in changes.items():
        entry.setdefault("fields", {}).setdefault(name, [old, new])
    for name, value in raw.items():
        record.setdefault("raw", {}).setdefault(name, value)

    if cover_edit and "cover" not in entry:
        cover = {"existed": old_cover is not None}
        if old_cover is not None:
            data, mime = old_cover
            name = _cover_name(path)
            _write_atomic(directory / "covers" / name, data)
            cover["mime"] = mime
            cover["file"] = f"covers/{name}"
        entry["cover"] = cover

    _write_old_records(batch_id, records)
    _save_manifest(batch_id, manifest)


def _remember_batch(batch_id: str) -> None:
    try:
        Config().set("last_tag_undo", batch_id)
    except Exception:
        # A written file should not be reported as failed because config.json
        # could not be saved; the journal itself is complete.
        pass


# ------------------------------------------------------------------- rewriting


def _rewrite(path: Path, edit) -> None:
    suffix = path.suffix
    handle, name = tempfile.mkstemp(
        prefix=f".musika-{uuid.uuid4().hex[:10]}-", suffix=suffix, dir=str(path.parent)
    )
    os.close(handle)
    temporary = Path(name)
    try:
        original_mode = stat.S_IMODE(os.stat(path).st_mode)
        shutil.copy2(path, temporary)
        audio = mutagen.File(temporary)
        if audio is None:
            raise TagWriteError("Could not read tags in the temporary copy")
        edit(audio)
        audio.save()
        with open(temporary, "rb+") as stream:
            os.fsync(stream.fileno())
        os.chmod(temporary, original_mode)
        os.replace(temporary, path)
        _fsync_dir(path.parent)
    except TagWriteError:
        _unlink(temporary)
        raise
    except Exception as exc:
        _unlink(temporary)
        raise TagWriteError(f"Could not write tags: {exc}") from exc


def _unlink(path: Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


# --------------------------------------------------------------------- public


def read_fields(path: str | Path) -> TagFields:
    """Read the managed fields, returning empty fields for anything unreadable."""
    raw = os.fspath(path)
    backend = _BACKENDS.get(_format_for(os.path.splitext(raw)[1].lower()) or "")
    if backend is None:
        return TagFields()
    try:
        return backend.read(_open(raw))
    except Exception:
        return TagFields()


def _plan(
    backend, audio, patch: TagFields
) -> tuple[dict[str, tuple[object, object]], dict[str, object]]:
    changes: dict[str, tuple[object, object]] = {}
    raw: dict[str, object] = {}
    for field in fields(TagFields):
        value = getattr(patch, field.name)
        if value is None:
            continue
        new = _normalise(field.name, value)
        old = getattr(backend.read(audio), field.name)
        if old != new:
            changes[field.name] = (old, new)
            raw[field.name] = backend.raw(audio, field.name)
    return changes, raw


def preview(path: str | Path, patch: TagFields) -> TagChange:
    """Describe the changes ``apply`` would make, without touching the file."""
    raw = os.fspath(path)
    format_name = _format_for(os.path.splitext(raw)[1].lower())
    if format_name is None:
        extension = os.path.splitext(raw)[1].lower()
        return TagChange(
            raw,
            extension.lstrip(".") or "unknown",
            {},
            supported=False,
            reason=_read_only_reason(extension),
        )
    backend = _BACKENDS[format_name]
    try:
        audio = _open(raw)
        changes, _raw = _plan(backend, audio, patch)
    except TagWriteError as exc:
        return TagChange(raw, format_name, {}, supported=False, reason=str(exc))
    return TagChange(raw, format_name, changes)


def apply(
    path: str | Path,
    patch: TagFields,
    *,
    batch_id: str,
    allowed_dirs: Sequence[str] | None = None,
) -> TagChange:
    """Write the non-None fields in ``patch`` to ``path`` atomically."""
    target, format_name = _resolve_writable(path, allowed_dirs)
    backend = _BACKENDS[format_name]
    audio = _open(target)
    changes, raw = _plan(backend, audio, patch)
    if not changes:
        return TagChange(str(target), format_name, {})
    _record(batch_id, str(target), format_name, changes, raw)
    values = {name: new for name, (_old, new) in changes.items()}
    _rewrite(target, lambda temporary: backend.set(temporary, values))
    _remember_batch(batch_id)
    return TagChange(str(target), format_name, changes)


def write_cover(
    path: str | Path,
    image: bytes,
    mime: str,
    *,
    batch_id: str,
    allowed_dirs: Sequence[str] | None = None,
) -> None:
    """Replace the embedded front cover, keeping every other picture."""
    if not image:
        raise TagWriteError("The cover image is empty")
    target, format_name = _resolve_writable(path, allowed_dirs)
    backend = _BACKENDS[format_name]
    audio = _open(target)
    old_cover = backend.get_cover(audio)
    _record(
        batch_id,
        str(target),
        format_name,
        {},
        {},
        cover_edit=True,
        old_cover=old_cover,
    )
    _rewrite(target, lambda temporary: backend.set_cover(temporary, bytes(image), mime))
    _remember_batch(batch_id)


def remove_cover(
    path: str | Path,
    *,
    batch_id: str,
    allowed_dirs: Sequence[str] | None = None,
) -> None:
    """Remove the embedded front cover, keeping every other picture."""
    target, format_name = _resolve_writable(path, allowed_dirs)
    backend = _BACKENDS[format_name]
    audio = _open(target)
    old_cover = backend.get_cover(audio)
    if old_cover is None:
        return
    _record(
        batch_id,
        str(target),
        format_name,
        {},
        {},
        cover_edit=True,
        old_cover=old_cover,
    )
    _rewrite(target, backend.clear_cover)
    _remember_batch(batch_id)


def undo_batch(batch_id: str) -> int:
    """Restore every file recorded in ``batch_id``; returns the file count."""
    directory = _journal_dir(batch_id)
    manifest = _load_manifest(batch_id)
    if manifest is None:
        raise TagWriteError(f"No undo batch named {batch_id!r}")
    if manifest.get("undone"):
        raise TagWriteError("That tag edit has already been undone")

    records = {record.get("path"): record for record in _read_old_records(batch_id)}
    jobs: list[tuple[Path, str, dict[str, object], dict[str, object] | None]] = []
    for entry in manifest.get("files", []):
        recorded_path = entry.get("path")
        if not recorded_path:
            continue
        record = records.get(recorded_path)
        if record is None:
            raise TagWriteError(f"Undo data is missing for {recorded_path}")
        target = _resolve_undo(recorded_path)
        format_name = _format_for(target.suffix.lower())
        if format_name is None:
            raise TagWriteError(f"Unsupported format for undo: {recorded_path}")
        _open(target)  # fail before any file is touched

        cover = entry.get("cover")
        cover_job = None
        if cover:
            if cover.get("existed"):
                relative = cover.get("file")
                if not relative:
                    raise TagWriteError(f"Undo cover is missing for {recorded_path}")
                source = directory / relative
                if not _inside(
                    os.path.realpath(str(source)), os.path.realpath(str(directory))
                ):
                    raise TagWriteError(f"Undo cover path is invalid for {recorded_path}")
                try:
                    cover_job = {"data": source.read_bytes(), "mime": cover.get("mime") or "image/jpeg"}
                except OSError as exc:
                    raise TagWriteError(f"Undo cover is unreadable: {exc}") from exc
            else:
                cover_job = {}
        jobs.append((target, format_name, record.get("raw") or {}, cover_job))

    restored = 0
    for target, format_name, raw, cover_job in jobs:
        backend = _BACKENDS[format_name]

        def restore_one(audio, backend=backend, raw=raw, cover_job=cover_job):
            backend.restore(audio, raw)
            if cover_job is None:
                return
            if cover_job:
                backend.set_cover(audio, cover_job["data"], cover_job["mime"])
            else:
                backend.clear_cover(audio)

        _rewrite(target, restore_one)
        restored += 1

    manifest["undone"] = True
    manifest["undone_at"] = time.time()
    _save_manifest(batch_id, manifest)
    return restored
