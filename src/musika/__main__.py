"""`python -m musika` entry point."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def _config_path() -> Path:
    override = os.environ.get("MUSIKA_CONFIG_DIR")
    if override:
        return Path(override) / "config.json"
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "musika" / "config.json"


def _low_memory_enabled() -> bool:
    override = os.environ.get("MUSIKA_LOW_MEMORY", "").strip().lower()
    if override in ("1", "true", "yes", "on"):
        return True
    if override in ("0", "false", "no", "off"):
        return False
    try:
        data = json.loads(_config_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return True
    return bool(data.get("low_memory", True))


# GSK_RENDERER and GDK_DEBUG are read when GTK is imported, so this must
# happen before app.py. gl-disable keeps GDK from creating an llvmpipe context;
# the 20 software-render threads were the playing-bars CPU/GPU spike.
if _low_memory_enabled():
    os.environ.setdefault("GSK_RENDERER", "cairo")
    os.environ.setdefault("GDK_DEBUG", "gl-disable")

from .app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
