"""Musika — a small, native music library and player for local audio files."""

import glob
import os
from pathlib import Path


def _prepare_webkit_typelibs() -> None:
    """Expose install-local's user-space WebKit 6 GIR bundle before GI loads.

    Never mix a user-space typelib with a system WebKit runtime: the ABI can
    differ and abort the process (usually inside WebKit's GStreamer backend).
    The bundle is only safe when there is no system runtime at all.
    """
    system = [
        "/usr/lib/*/girepository-1.0/WebKit-6.0.typelib",
        "/usr/lib64/girepository-1.0/WebKit-6.0.typelib",
        "/usr/lib/girepository-1.0/WebKit-6.0.typelib",
        "/usr/local/lib/*/girepository-1.0/WebKit-6.0.typelib",
    ]
    if any(Path(path).is_file() for pattern in system for path in glob.glob(pattern)):
        return
    runtimes = [
        "/usr/lib/*/libwebkitgtk-6.0.so.4",
        "/usr/lib64/libwebkitgtk-6.0.so.4",
        "/usr/lib/libwebkitgtk-6.0.so.4",
        "/usr/local/lib/*/libwebkitgtk-6.0.so.4",
    ]
    if any(Path(path).is_file() for pattern in runtimes for path in glob.glob(pattern)):
        return
    data_home = Path(
        os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    )
    for gir in (data_home / "musika").glob("webkit6/usr/lib/*/girepository-1.0"):
        if not (gir / "WebKit-6.0.typelib").is_file():
            continue
        current = os.environ.get("GI_TYPELIB_PATH", "")
        value = str(gir)
        if value not in current.split(os.pathsep):
            os.environ["GI_TYPELIB_PATH"] = (
                value + (os.pathsep + current if current else "")
            )
        return


_prepare_webkit_typelibs()

APP_ID = "io.github.musika.Musika"
APP_NAME = "Musika"
APP_VERSION = "1.3"
APP_ICON = APP_ID

__all__ = ["APP_ID", "APP_NAME", "APP_VERSION", "APP_ICON"]
