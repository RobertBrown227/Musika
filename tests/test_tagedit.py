"""Tag writes and the undo journal (mutagen only; no GTK display needed)."""

from __future__ import annotations

import base64
import json
import os
import shutil
import struct
import subprocess
import tempfile
import unittest
import uuid
import zlib
from pathlib import Path
from unittest import mock

import mutagen
import mutagen.flac
import mutagen.id3
import mutagen.mp4

from musika.config import Config
from musika.tagedit import (
    SUPPORTED_EXTENSIONS,
    TagFields,
    TagWriteError,
    apply,
    preview,
    read_fields,
    remove_cover,
    undo_batch,
    write_cover,
)

FFMPEG = shutil.which("ffmpeg")
EXTENSIONS = (".mp3", ".flac", ".m4a", ".ogg", ".opus")
FORMATS = {
    ".mp3": "id3",
    ".flac": "flac",
    ".m4a": "mp4",
    ".ogg": "vorbis",
    ".opus": "opus",
    ".oga": "vorbis",
    ".m4b": "mp4",
    ".mp4": "mp4",
}
FULL = TagFields(
    title="Test Title",
    artist="Test Artist",
    album_artist="Test Album Artist",
    album="Test Album",
    track_no=7,
    disc_no=2,
    year=1999,
    genre="Post-Rock",
    subgenre="Ambient",
)


def _fixture(destination: Path) -> bool:
    if FFMPEG is None:
        return False
    command = [
        FFMPEG, "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "0.3",
    ]
    if destination.suffix == ".opus":
        command += ["-c:a", "libopus", "-b:a", "64k"]
    else:
        command += ["-q:a", "9"]
    command.append(str(destination))
    try:
        result = subprocess.run(command, capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and destination.exists() and destination.stat().st_size > 0


def _png(colour: tuple[int, int, int]) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    body = zlib.compress(b"\x00" + bytes(colour))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", body)
        + chunk(b"IEND", b"")
    )


def _add_unknown(path: Path) -> None:
    audio = mutagen.File(path)
    extension = path.suffix.lower()
    if extension == ".mp3":
        audio.tags.add(mutagen.id3.TXXX(encoding=3, desc="MUSIKA_TEST", text=["keep me"]))
        audio.tags.add(
            mutagen.id3.TXXX(encoding=3, desc="REPLAYGAIN_TRACK_GAIN", text=["-7.00 dB"])
        )
    elif extension in (".m4a", ".m4b", ".mp4"):
        audio["----:com.apple.iTunes:MUSIKA_TEST"] = [mutagen.mp4.MP4FreeForm(b"keep me")]
        audio["----:com.apple.iTunes:replaygain_track_gain"] = [
            mutagen.mp4.MP4FreeForm(b"-7.00 dB")
        ]
    else:
        audio["MUSIKA_TEST"] = ["keep me"]
        audio["REPLAYGAIN_TRACK_GAIN"] = ["-7.00 dB"]
    audio.save()


def _unknown_tags(path: Path) -> tuple[str | None, str | None]:
    audio = mutagen.File(path)
    extension = path.suffix.lower()
    if extension == ".mp3":
        test = audio.tags.get("TXXX:MUSIKA_TEST")
        gain = audio.tags.get("TXXX:REPLAYGAIN_TRACK_GAIN")
        return (
            test.text[0] if test else None,
            gain.text[0] if gain else None,
        )
    if extension in (".m4a", ".m4b", ".mp4"):
        test = audio.get("----:com.apple.iTunes:MUSIKA_TEST")
        gain = audio.get("----:com.apple.iTunes:replaygain_track_gain")
        return (
            bytes(test[0]).decode() if test else None,
            bytes(gain[0]).decode() if gain else None,
        )
    test = audio.get("MUSIKA_TEST")
    gain = audio.get("REPLAYGAIN_TRACK_GAIN")
    return (test[0] if test else None, gain[0] if gain else None)


def _front_cover(path: Path) -> tuple[bytes, str] | None:
    audio = mutagen.File(path)
    extension = path.suffix.lower()
    if extension == ".mp3":
        for key in audio.tags.keys():
            if key.startswith("APIC") and int(audio.tags[key].type) == 3:
                return bytes(audio.tags[key].data), audio.tags[key].mime
        return None
    if extension == ".flac":
        for picture in audio.pictures:
            if int(picture.type) == 3:
                return bytes(picture.data), picture.mime
        return None
    if extension in (".m4a", ".m4b", ".mp4"):
        covers = audio.tags.get("covr") or []
        if not covers:
            return None
        mime = "image/png" if covers[0].imageformat == mutagen.mp4.MP4Cover.FORMAT_PNG else "image/jpeg"
        return bytes(covers[0]), mime
    blocks = audio.get("metadata_block_picture") or []
    for block in blocks:
        picture = mutagen.flac.Picture(base64.b64decode(block))
        if int(picture.type) == 3:
            return bytes(picture.data), picture.mime
    return None


def _picture_count(path: Path) -> int:
    audio = mutagen.File(path)
    extension = path.suffix.lower()
    if extension == ".mp3":
        return sum(1 for key in audio.tags.keys() if key.startswith("APIC"))
    if extension == ".flac":
        return len(audio.pictures)
    if extension in (".m4a", ".m4b", ".mp4"):
        return len(audio.tags.get("covr") or [])
    return len(audio.get("metadata_block_picture") or [])


class TagEditTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if FFMPEG is None:
            raise unittest.SkipTest("ffmpeg is not installed")
        workspace = Path(tempfile.mkdtemp(prefix="musika-tagedit-fixtures-"))
        cls.addClassCleanup(shutil.rmtree, workspace, True)
        cls.fixtures: dict[str, Path] = {}
        for extension in EXTENSIONS:
            target = workspace / f"fixture{extension}"
            if _fixture(target):
                cls.fixtures[extension] = target
        if not cls.fixtures:
            raise unittest.SkipTest("ffmpeg could not produce any tag fixture")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.root = root
        self.music = root / "music"
        self.music.mkdir()
        self.allowed = [str(self.music)]
        self.data_dir = root / "data"
        self.config_dir = root / "config"
        patcher = mock.patch.dict(
            os.environ,
            {
                "MUSIKA_DATA_DIR": str(self.data_dir),
                "MUSIKA_CONFIG_DIR": str(self.config_dir),
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    # ------------------------------------------------------------------ helpers

    def _copy(self, extension: str) -> Path:
        target = self.music / f"track-{uuid.uuid4().hex[:8]}{extension}"
        shutil.copy2(self.fixtures[extension], target)
        return target

    def _apply(self, path: Path, patch: TagFields, batch: str = "batch"):
        return apply(path, patch, batch_id=batch, allowed_dirs=self.allowed)

    def _manifest(self, batch: str) -> dict:
        path = self.data_dir / "backups" / "tag-edits" / batch / "manifest.json"
        self.assertTrue(path.exists(), path)
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)

    def _id3_add_back_cover(self, path: Path) -> None:
        audio = mutagen.File(path)
        audio.tags.add(
            mutagen.id3.APIC(
                encoding=3, mime="image/png", type=4, desc="back", data=b"BACKCOVER"
            )
        )
        audio.save()

    # -------------------------------------------------------------- round trip

    def test_supported_extensions_are_the_frozen_set(self):
        self.assertEqual(
            SUPPORTED_EXTENSIONS,
            {".mp3", ".flac", ".m4a", ".m4b", ".mp4", ".ogg", ".oga", ".opus"},
        )

    def test_round_trip_all_fields_and_undo(self):
        for extension, fixture in self.fixtures.items():
            with self.subTest(extension=extension):
                path = self._copy(extension)
                _add_unknown(path)
                original = path.read_bytes()
                self.assertEqual(read_fields(path), TagFields())
                batch = f"round{extension.lstrip('.')}"

                change = self._apply(path, FULL, batch)
                self.assertTrue(change.supported)
                self.assertEqual(change.format, FORMATS[extension])
                self.assertEqual(read_fields(path), FULL)
                self.assertEqual(_unknown_tags(path), ("keep me", "-7.00 dB"))
                self.assertNotEqual(path.read_bytes(), original)
                self.assertEqual(set(change.fields), {
                    "title", "artist", "album_artist", "album", "track_no",
                    "disc_no", "year", "genre", "subgenre",
                })

                self.assertEqual(undo_batch(batch), 1)
                self.assertEqual(read_fields(path), TagFields())
                self.assertEqual(_unknown_tags(path), ("keep me", "-7.00 dB"))

    def test_preview_reports_changes_without_touching_the_file(self):
        for extension, fixture in self.fixtures.items():
            with self.subTest(extension=extension):
                path = self._copy(extension)
                _add_unknown(path)
                before_bytes = path.read_bytes()
                before_mtime = path.stat().st_mtime_ns

                change = preview(path, FULL)

                self.assertTrue(change.supported)
                self.assertEqual(change.format, FORMATS[extension])
                self.assertEqual(change.fields["title"], (None, "Test Title"))
                self.assertEqual(change.fields["track_no"], (None, 7))
                self.assertEqual(path.read_bytes(), before_bytes)
                self.assertEqual(path.stat().st_mtime_ns, before_mtime)

    def test_preview_of_unsupported_extension_is_a_report_not_an_exception(self):
        path = self.music / "track.wav"
        path.write_bytes(b"RIFF....WAVEfmt ")
        change = preview(path, TagFields(title="Nope"))
        self.assertFalse(change.supported)
        self.assertIn("read-only", change.reason)

    # -------------------------------------------------------------------- undo

    def test_undo_restores_previous_values(self):
        path = self._copy(".mp3")
        seed = TagFields(title="Old Title", artist="Old Artist", track_no=3)
        self._apply(path, seed, "seed")
        self._apply(path, FULL, "second")

        self.assertEqual(undo_batch("second"), 1)
        self.assertEqual(read_fields(path), seed)
        self.assertTrue(self._manifest("second")["undone"])

    def test_second_apply_with_same_batch_merges_without_duplicating(self):
        path = self._copy(".mp3")
        self._apply(path, TagFields(title="One"), "merged")
        self._apply(path, TagFields(artist="Two"), "merged")

        manifest = self._manifest("merged")
        self.assertEqual(len(manifest["files"]), 1)
        records = (
            self.data_dir / "backups" / "tag-edits" / "merged" / "old-tags.jsonl"
        ).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(records), 1)

        self.assertEqual(undo_batch("merged"), 1)
        self.assertEqual(read_fields(path), TagFields())

    def test_undo_refuses_unknown_and_finished_batches(self):
        with self.assertRaises(TagWriteError):
            undo_batch("missing-batch")
        path = self._copy(".mp3")
        self._apply(path, TagFields(title="Once"), "once")
        self.assertEqual(undo_batch("once"), 1)
        with self.assertRaises(TagWriteError):
            undo_batch("once")

    def test_manifest_and_old_tags_are_written_before_the_edit(self):
        path = self._copy(".flac")
        self._apply(path, TagFields(title="Before", album="Album"), "journal")

        manifest = self._manifest("journal")
        self.assertEqual(manifest["schema"], "musika-tag-undo/1")
        self.assertEqual(manifest["batch"], "journal")
        self.assertFalse(manifest["undone"])
        self.assertIsInstance(manifest["created_at"], float)
        entry = manifest["files"][0]
        self.assertEqual(entry["path"], str(path.resolve()))
        self.assertEqual(entry["format"], "flac")
        self.assertEqual(entry["fields"]["title"], [None, "Before"])
        self.assertEqual(entry["fields"]["album"], [None, "Album"])

        old_tags = self.data_dir / "backups" / "tag-edits" / "journal" / "old-tags.jsonl"
        record = json.loads(old_tags.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(record["path"], str(path.resolve()))
        self.assertIn("title", record["raw"])
        self.assertEqual(Config().get("last_tag_undo"), "journal")

    def test_undo_batch_restores_cover_and_fields_together(self):
        path = self._copy(".mp3")
        self._apply(path, TagFields(title="Covered"), "mixed")
        write_cover(path, _png((10, 200, 10)), "image/png", batch_id="mixed", allowed_dirs=self.allowed)
        self._apply(path, TagFields(genre="Jazz"), "mixed")

        self.assertEqual(undo_batch("mixed"), 1)
        self.assertEqual(read_fields(path), TagFields())
        self.assertIsNone(_front_cover(path))

    # ------------------------------------------------------------------- clear

    def test_clear_and_leave_unchanged_semantics(self):
        path = self._copy(".mp3")
        self._apply(path, FULL, "clear-seed")

        change = self._apply(
            path, TagFields(title="", track_no=0, genre=""), "clear"
        )
        self.assertEqual(change.fields["title"], ("Test Title", None))
        self.assertEqual(change.fields["track_no"], (7, None))
        fields = read_fields(path)
        self.assertIsNone(fields.title)
        self.assertIsNone(fields.track_no)
        self.assertIsNone(fields.genre)
        self.assertEqual(fields.artist, "Test Artist")

        before = path.read_bytes()
        no_op = self._apply(path, TagFields(), "no-op")
        self.assertEqual(no_op.fields, {})
        self.assertEqual(path.read_bytes(), before)

    def test_track_number_total_is_preserved_and_undone(self):
        path = self._copy(".mp3")
        audio = mutagen.File(path)
        audio.tags.setall(
            "TRCK", [mutagen.id3.Frames["TRCK"](encoding=3, text=["3/12"])]
        )
        audio.save()

        self._apply(path, TagFields(track_no=5), "totals")
        tags = mutagen.File(path).tags
        self.assertEqual(tags.get("TRCK").text, ["5/12"])
        self.assertEqual(read_fields(path).track_no, 5)

        undo_batch("totals")
        self.assertEqual(mutagen.File(path).tags.get("TRCK").text, ["3/12"])
        self.assertEqual(read_fields(path).track_no, 3)

    # ------------------------------------------------------------------ covers

    def test_cover_replace_remove_and_undo_keep_other_pictures(self):
        path = self._copy(".mp3")
        self._id3_add_back_cover(path)
        first = _png((220, 30, 30))
        second = _png((30, 30, 220))

        write_cover(path, first, "image/png", batch_id="cover-a", allowed_dirs=self.allowed)
        self.assertEqual(_front_cover(path), (first, "image/png"))
        self.assertEqual(_picture_count(path), 2)

        write_cover(path, second, "image/png", batch_id="cover-b", allowed_dirs=self.allowed)
        self.assertEqual(_front_cover(path), (second, "image/png"))
        self.assertEqual(_picture_count(path), 2)

        remove_cover(path, batch_id="cover-c", allowed_dirs=self.allowed)
        self.assertIsNone(_front_cover(path))
        self.assertEqual(_picture_count(path), 1)

        self.assertEqual(undo_batch("cover-c"), 1)
        self.assertEqual(_front_cover(path), (second, "image/png"))
        self.assertEqual(undo_batch("cover-b"), 1)
        self.assertEqual(_front_cover(path), (first, "image/png"))
        self.assertEqual(undo_batch("cover-a"), 1)
        self.assertIsNone(_front_cover(path))
        self.assertEqual(_picture_count(path), 1)

    def test_cover_round_trip_for_every_format(self):
        for extension in self.fixtures:
            with self.subTest(extension=extension):
                path = self._copy(extension)
                first = _png((200, 100, 0))
                second = _png((0, 100, 200))

                write_cover(
                    path, first, "image/png", batch_id=f"art{extension.lstrip('.')}",
                    allowed_dirs=self.allowed,
                )
                self.assertEqual(_front_cover(path), (first, "image/png"))

                write_cover(
                    path, second, "image/png", batch_id=f"art2{extension.lstrip('.')}",
                    allowed_dirs=self.allowed,
                )
                self.assertEqual(_front_cover(path), (second, "image/png"))

                remove_cover(
                    path, batch_id=f"art3{extension.lstrip('.')}", allowed_dirs=self.allowed
                )
                self.assertIsNone(_front_cover(path))

                undo_batch(f"art3{extension.lstrip('.')}")
                self.assertEqual(_front_cover(path), (second, "image/png"))

                manifest = self._manifest(f"art{extension.lstrip('.')}")
                self.assertFalse(manifest["files"][0]["cover"]["existed"])
                self.assertEqual(manifest["files"][0]["fields"], {})

    def test_remove_cover_without_one_is_a_no_op(self):
        path = self._copy(".ogg")
        remove_cover(path, batch_id="nothing", allowed_dirs=self.allowed)
        self.assertFalse(
            (self.data_dir / "backups" / "tag-edits" / "nothing").exists()
        )

    # ---------------------------------------------------------------- refusals

    def test_unsupported_format_is_refused_by_apply(self):
        path = self.music / "track.wav"
        path.write_bytes(b"RIFF....WAVEfmt ")
        with self.assertRaises(TagWriteError) as caught:
            self._apply(path, TagFields(title="Nope"), "wav")
        self.assertIn("read-only", str(caught.exception).lower())

    def test_symlink_is_refused(self):
        target = self._copy(".mp3")
        link = self.music / "link.mp3"
        link.symlink_to(target)
        with self.assertRaises(TagWriteError) as caught:
            self._apply(link, TagFields(title="Nope"), "link")
        self.assertIn("symbolic link", str(caught.exception).lower())
        self.assertEqual(read_fields(target), TagFields())

    def test_file_outside_allowed_dirs_is_refused(self):
        outside = self.root / "elsewhere"
        outside.mkdir()
        path = outside / "track.mp3"
        shutil.copy2(self.fixtures[".mp3"], path)
        with self.assertRaises(TagWriteError) as caught:
            apply(path, TagFields(title="Nope"), batch_id="outside", allowed_dirs=self.allowed)
        self.assertIn("outside", str(caught.exception).lower())

    def test_config_music_dirs_used_when_allowed_dirs_is_none(self):
        path = self._copy(".mp3")
        with self.assertRaises(TagWriteError):
            apply(path, TagFields(title="Nope"), batch_id="unconfigured")

        Config().set("music_dirs", [str(self.music)])
        apply(path, TagFields(title="Configured"), batch_id="configured")
        self.assertEqual(read_fields(path).title, "Configured")


if __name__ == "__main__":
    unittest.main()
