"""Tests for OpenCode discovery (GUI sessions may have a minimal PATH)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musika.assistant import find_opencode
from musika.config import Config


class FindOpenCodeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = mock.patch.dict(
            os.environ,
            {
                "HOME": str(self.root),
                "PATH": "",
                "MUSIKA_OPENCODE_BIN": "",
            },
        )
        self.env.start()
        self.binary = self.root / "fake" / "opencode"
        self.binary.parent.mkdir(parents=True)
        self.binary.write_text("#!/bin/sh\nexit 0\n")
        self.binary.chmod(0o755)

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def test_configured_path(self):
        config = Config(self.root / "config.json")
        config.set("opencode_bin", str(self.binary))
        self.assertEqual(find_opencode(config), str(self.binary))

    def test_environment_override(self):
        os.environ["MUSIKA_OPENCODE_BIN"] = str(self.binary)
        self.assertEqual(find_opencode(), str(self.binary))

    def test_common_install_location(self):
        installed = self.root / ".opencode" / "bin" / "opencode"
        installed.parent.mkdir(parents=True)
        installed.write_text("#!/bin/sh\nexit 0\n")
        installed.chmod(0o755)
        self.assertEqual(find_opencode(), str(installed))

    def test_missing_binary(self):
        config = Config(self.root / "config.json")
        config.set("opencode_bin", str(self.root / "nope"))
        self.assertIsNone(find_opencode(config))

    def test_non_executable_is_ignored(self):
        self.binary.chmod(0o644)
        config = Config(self.root / "config.json")
        config.set("opencode_bin", str(self.binary))
        self.assertIsNone(find_opencode(config))


if __name__ == "__main__":
    unittest.main()
