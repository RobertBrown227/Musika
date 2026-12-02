"""Light/dark/system appearance handling."""

from __future__ import annotations

import gi

gi.require_version("Adw", "1")
from gi.repository import Adw

SCHEMES = ("system", "light", "dark")

_MAPPING = {
    "system": Adw.ColorScheme.DEFAULT,
    "light": Adw.ColorScheme.FORCE_LIGHT,
    "dark": Adw.ColorScheme.FORCE_DARK,
}

_REVERSE = {
    Adw.ColorScheme.DEFAULT: "system",
    Adw.ColorScheme.FORCE_LIGHT: "light",
    Adw.ColorScheme.FORCE_DARK: "dark",
}


def apply(scheme: str) -> str:
    """Apply a color scheme and return the normalized name."""
    scheme = scheme if scheme in SCHEMES else "system"
    Adw.StyleManager.get_default().set_color_scheme(_MAPPING[scheme])
    return scheme


def current() -> str:
    return _REVERSE.get(Adw.StyleManager.get_default().get_color_scheme(), "system")
