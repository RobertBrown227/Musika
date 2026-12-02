"""Tests for the assistant API-key store (forced file backend)."""

from __future__ import annotations

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from musika import secrets


class SecretsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(
            os.environ, {"MUSIKA_CONFIG_DIR": str(Path(self.tmp.name) / "config")}
        )
        self.env.start()
        self.keyring = mock.patch.object(secrets, "_keyring_available", lambda: False)
        self.keyring.start()

    def tearDown(self) -> None:
        self.keyring.stop()
        self.env.stop()
        self.tmp.cleanup()

    def test_set_get_delete(self):
        self.assertEqual(secrets.get_key("openai"), "")
        self.assertTrue(secrets.set_key("openai", "sk-test-123456789"))
        self.assertEqual(secrets.get_key("openai"), "sk-test-123456789")
        self.assertTrue(secrets.configured("openai"))
        secrets.delete_key("openai")
        self.assertEqual(secrets.get_key("openai"), "")

    def test_file_permissions_and_location(self):
        secrets.set_key("anthropic", "sk-ant-abcdefgh")
        path = Path(self.tmp.name) / "config" / "secrets.json"
        self.assertTrue(path.exists())
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertNotIn("sk-ant-abcdefgh", path.parent.joinpath("config.json").read_text() if path.parent.joinpath("config.json").exists() else "")

    def test_environment_mapping(self):
        secrets.set_key("openai", "sk-openai-key")
        secrets.set_key("groq", "gsk-key")
        env = secrets.environment()
        self.assertEqual(env.get("OPENAI_API_KEY"), "sk-openai-key")
        self.assertEqual(env.get("GROQ_API_KEY"), "gsk-key")
        self.assertNotIn("ANTHROPIC_API_KEY", env)

    def test_unknown_provider(self):
        self.assertEqual(secrets.get_key("nope"), "")
        self.assertFalse(secrets.set_key("nope", "x"))

    def test_mask(self):
        self.assertEqual(secrets.mask(""), "")
        self.assertEqual(secrets.mask("short"), "••••")
        self.assertTrue(secrets.mask("sk-1234567890").endswith("7890"))


if __name__ == "__main__":
    unittest.main()
