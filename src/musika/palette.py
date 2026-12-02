"""Colour extraction from album art.

The album page tints its background with a colour taken from the cover, so the
wash belongs to the record rather than to the app theme. Only saturated,
mid-tone pixels count: near-black, near-white and grey artwork yields no colour,
and the page then simply keeps the plain window background.
"""

from __future__ import annotations

import colorsys
from typing import Optional

RGB = tuple[float, float, float]


def dominant_color(pixbuf) -> Optional[RGB]:
    """Return the most characterful colour in a GdkPixbuf, or None."""
    if pixbuf is None:
        return None
    try:
        width = pixbuf.get_width()
        height = pixbuf.get_height()
        channels = pixbuf.get_n_channels()
        stride = pixbuf.get_rowstride()
        data = pixbuf.get_pixels()
    except Exception:
        return None
    if width < 1 or height < 1 or channels < 3:
        return None

    buckets: dict[tuple[int, int, int], list[float]] = {}
    neutral: list[float] = [0.0, 0.0, 0.0, 0.0]

    step = max(1, min(width, height) // 48)
    for y in range(0, height, step):
        row = y * stride
        for x in range(0, width, step):
            index = row + x * channels
            try:
                r, g, b = data[index], data[index + 1], data[index + 2]
            except IndexError:
                continue

            high = max(r, g, b)
            low = min(r, g, b)
            value = high / 255.0
            saturation = (high - low) / high if high else 0.0

            # Keep mid-tones; skip blown highlights, shadows and greys.
            if value < 0.12 or value > 0.96:
                continue
            if saturation < 0.18:
                neutral[0] += 1
                neutral[1] += r
                neutral[2] += g
                neutral[3] += b
                continue

            key = (r >> 4, g >> 4, b >> 4)
            weight = 1.0 + saturation * 3.0
            bucket = buckets.get(key)
            if bucket is None:
                buckets[key] = [weight, weight * r, weight * g, weight * b]
            else:
                bucket[0] += weight
                bucket[1] += weight * r
                bucket[2] += weight * g
                bucket[3] += weight * b

    if buckets:
        weight, r, g, b = max(buckets.values(), key=lambda item: item[0])
        return (r / weight / 255.0, g / weight / 255.0, b / weight / 255.0)

    # Greyscale cover: use its average tone, but only if it is not nearly black
    # or white, so the wash still reads as "this album" without inventing hue.
    if neutral[0] >= 8:
        count, r, g, b = neutral
        value = max(r, g, b) / count / 255.0
        if 0.2 < value < 0.8:
            return (r / count / 255.0, g / count / 255.0, b / count / 255.0)
    return None


def theme_color(rgb: RGB, dark: bool) -> tuple[float, float, float, float]:
    """Adapt the artwork colour to the current theme and return RGBA.

    Album art is often almost black. Lifting the value into a readable band
    keeps the wash visible without changing the hue that ties it to the cover.
    """
    hue, saturation, value = colorsys.rgb_to_hsv(*rgb)

    if dark:
        value = max(value, 0.40)
        saturation = min(max(saturation, 0.28), 0.55)
        alpha = 0.46
    else:
        value = min(0.94, 0.64 + value * 0.26)
        saturation = min(saturation, 0.38)
        alpha = 0.62

    r, g, b = colorsys.hsv_to_rgb(hue, saturation, value)
    return (r, g, b, alpha)
