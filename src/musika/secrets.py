"""API keys for the in-app assistant, stored in the system keyring when possible.

Keys are never written into Musika's settings file. They are exposed to the
assistant's OpenCode subprocess as provider environment variables only.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

import gi

try:
    gi.require_version("Secret", "1")
    from gi.repository import Secret
except (ImportError, ValueError):  # libsecret typelib missing
    Secret = None

from .config import config_dir

# (id, display name, environment variable OpenCode/provider SDKs read)
PROVIDERS: tuple[tuple[str, str, str], ...] = (
    ("opencode", "OpenCode (API key)", "OPENCODE_API_KEY"),
    ("openai", "OpenAI", "OPENAI_API_KEY"),
    ("anthropic", "Anthropic", "ANTHROPIC_API_KEY"),
    ("google", "Google Gemini", "GEMINI_API_KEY"),
    ("openrouter", "OpenRouter", "OPENROUTER_API_KEY"),
    ("groq", "Groq", "GROQ_API_KEY"),
    ("deepseek", "DeepSeek", "DEEPSEEK_API_KEY"),
    ("mistral", "Mistral", "MISTRAL_API_KEY"),
    ("xai", "xAI", "XAI_API_KEY"),
    ("together", "Together AI", "TOGETHER_API_KEY"),
    ("fireworks", "Fireworks AI", "FIREWORKS_API_KEY"),
    ("cerebras", "Cerebras", "CEREBRAS_API_KEY"),
)

PROVIDER_MAP = {pid: (label, env) for pid, label, env in PROVIDERS}

_SCHEMA = None
_keyring_state: Optional[bool] = None


def _schema():
    global _SCHEMA
    if _SCHEMA is None and Secret is not None:
        _SCHEMA = Secret.Schema.new(
            "io.github.musika.Musika.ApiKey",
            Secret.SchemaFlags.NONE,
            {"provider": Secret.SchemaAttributeType.STRING},
        )
    return _SCHEMA


def _keyring_available() -> bool:
    global _keyring_state
    if os.environ.get("MUSIKA_SECRETS_FILE") == "1":
        return False
    if _keyring_state is None:
        if Secret is None:
            _keyring_state = False
        else:
            try:
                Secret.Service.get_sync(Secret.ServiceFlags.NONE, None)
                _keyring_state = True
            except Exception:
                _keyring_state = False
    return _keyring_state


def _file_path() -> Path:
    return config_dir() / "secrets.json"


def _read_file() -> dict[str, str]:
    try:
        data = json.loads(_file_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if isinstance(v, str)}
    except (OSError, ValueError):
        pass
    return {}


def _write_file(data: dict[str, str]) -> None:
    path = _file_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, sort_keys=True) + "\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
    finally:
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def get_key(provider: str) -> str:
    if provider not in PROVIDER_MAP:
        return ""
    if _keyring_available():
        try:
            value = Secret.password_lookup_sync(
                _schema(), {"provider": provider}, None
            )
            if value:
                return value
        except Exception:
            pass
    return _read_file().get(provider, "")


def set_key(provider: str, key: str) -> bool:
    """Store a key. Returns False if it could not be saved anywhere."""
    if provider not in PROVIDER_MAP or not key.strip():
        return False
    key = key.strip()
    if _keyring_available():
        try:
            Secret.password_store_sync(
                _schema(),
                {"provider": provider},
                Secret.COLLECTION_DEFAULT,
                f"Musika: {PROVIDER_MAP[provider][0]} API key",
                key,
                None,
            )
            # Drop a stale fallback entry once the keyring holds the key.
            data = _read_file()
            if provider in data:
                data.pop(provider, None)
                _write_file(data)
            return True
        except Exception:
            pass
    data = _read_file()
    data[provider] = key
    try:
        _write_file(data)
        return True
    except OSError:
        return False


def delete_key(provider: str) -> None:
    if _keyring_available():
        try:
            Secret.password_clear_sync(_schema(), {"provider": provider}, None)
        except Exception:
            pass
    data = _read_file()
    if provider in data:
        data.pop(provider, None)
        _write_file(data)


def configured(provider: str) -> bool:
    return bool(get_key(provider)) or bool(os.environ.get(PROVIDER_MAP[provider][1]))


def mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "••••"
    return f"••••{key[-4:]}"


def environment() -> dict[str, str]:
    """Environment variables to add for assistant runs."""
    env: dict[str, str] = {}
    for provider, _label, variable in PROVIDERS:
        key = get_key(provider)
        if key:
            env[variable] = key
    return env


def storage_description() -> str:
    if _keyring_available():
        return "Keys are stored in your system keyring."
    return "Keys are stored in a private file (mode 0600) because no system keyring is available."
