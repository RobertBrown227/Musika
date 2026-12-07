#!/usr/bin/env python3
"""Generate the Android launcher icon from the desktop artwork.

The desktop icon is a 1024 px PNG embedded in
``data/icons/hicolor/scalable/apps/io.github.musika.Musika.svg``; the exported
copy in ``data/icons/musika-icon.png`` is what this script reads.

Adaptive icons (API 26+, which matches ``minSdk 26``) combine a full-bleed
background layer with a foreground that the launcher masks. The artwork already
has its own dark, rounded background, so the background layer is a solid colour
sampled from its corner and the artwork is inset slightly inside the 108 dp
canvas: the launcher's mask then crops only the dark margin, and the waveform
stays readable.

A monochrome layer for themed icons (API 33+) is derived from the artwork's
luminance.

Run from the repo root:

    python3 tools/make-android-icon.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "data" / "icons" / "musika-icon.png"
RES = ROOT / "mobile" / "app" / "src" / "main" / "res"

# Adaptive icon canvas sizes per density (108 dp).
DENSITIES = {
    "mdpi": 108,
    "hdpi": 162,
    "xhdpi": 216,
    "xxhdpi": 324,
    "xxxhdpi": 432,
}

# The artwork bleeds to the edge of the 108 dp canvas: the launcher mask then
# crops its dark rounded corners instead of showing a badge inside a badge.
ART_SCALE = 1.0
# The silhouette is cropped inward first so the artwork's border glow does not
# leave stray lines in themed icons.
MONO_CROP = 0.94
MONO_SCALE = 0.86
MONO_THRESHOLD = 88


def corner_colour(image: Image.Image) -> tuple[int, int, int, int]:
    """Average a small patch in the top-left corner (inside the rounded edge)."""
    size = image.size[0]
    patch = image.crop((size // 8, size // 12, size // 8 + size // 16, size // 12 + size // 16))
    red, green, blue, alpha = patch.resize((1, 1)).getpixel((0, 0))
    return red, green, blue, alpha


def foreground(image: Image.Image, size: int) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    inner = max(1, int(round(size * ART_SCALE)))
    art = image.resize((inner, inner), Image.LANCZOS)
    offset = (size - inner) // 2
    canvas.alpha_composite(art, (offset, offset))
    return canvas


def monochrome(image: Image.Image, size: int) -> Image.Image:
    """White silhouette of the bright artwork on a transparent canvas."""
    inner = max(1, int(round(size * MONO_SCALE)))
    side = image.size[0]
    inset = int(side * (1.0 - MONO_CROP) / 2.0)
    cropped = image.crop((inset, inset, side - inset, side - inset))
    art = cropped.resize((inner, inner), Image.LANCZOS).convert("RGBA")
    luminance = art.convert("L")
    mask = luminance.point(lambda value: 255 if value >= MONO_THRESHOLD else 0)
    # The neon glow fades out; grow the silhouette slightly so the glyph keeps
    # its shape after the launcher tints it.
    mask = mask.filter(ImageFilter.MaxFilter(3))
    mask = ImageChops.multiply(mask, art.getchannel("A"))
    # Drop the artwork's own rounded frame: its corner glow survives the crop
    # and would show as stray arcs in themed icons.
    frame = Image.new("L", (inner, inner), 0)
    inset = int(inner * 0.08)
    ImageDraw.Draw(frame).rounded_rectangle(
        (inset, inset, inner - inset, inner - inset),
        radius=int(inner * 0.20),
        fill=255,
    )
    mask = ImageChops.multiply(mask, frame)
    layer = Image.new("RGBA", (inner, inner), (255, 255, 255, 255))
    layer.putalpha(mask)

    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    offset = (size - inner) // 2
    canvas.alpha_composite(layer, (offset, offset))
    return canvas


def write(path: Path, image: Image.Image) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, optimize=True)
    print(f"  {path.relative_to(ROOT)}  {image.size[0]}x{image.size[1]}")


def main() -> int:
    if not SOURCE.is_file():
        print(f"missing artwork: {SOURCE}", file=sys.stderr)
        return 1
    art = Image.open(SOURCE).convert("RGBA")
    red, green, blue, _alpha = corner_colour(art)
    background = f"#{red:02x}{green:02x}{blue:02x}"
    print(f"background {background}")

    for density, size in DENSITIES.items():
        write(RES / f"mipmap-{density}" / "ic_launcher_foreground.png", foreground(art, size))
    write(RES / "drawable-nodpi" / "ic_launcher_monochrome.png", monochrome(art, 432))

    (RES / "values" / "colors.xml").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<resources>\n"
        f'    <color name="ic_launcher_background">{background}</color>\n'
        "</resources>\n"
    )
    print(f"  {RES.relative_to(ROOT)}/values/colors.xml  {background}")

    adaptive = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        '<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">\n'
        '    <background android:drawable="@color/ic_launcher_background" />\n'
        '    <foreground android:drawable="@mipmap/ic_launcher_foreground" />\n'
        '    <monochrome android:drawable="@drawable/ic_launcher_monochrome" />\n'
        "</adaptive-icon>\n"
    )
    for name in ("ic_launcher.xml", "ic_launcher_round.xml"):
        path = RES / "mipmap-anydpi-v26" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(adaptive)
        print(f"  {path.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
