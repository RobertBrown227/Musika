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


def _sample(pixbuf):
    """Group the artwork's mid-tone pixels into weighted colour buckets.

    Returns ``(buckets, neutral)`` where each bucket holds
    ``[weight, weighted_r, weighted_g, weighted_b]`` and ``neutral`` accumulates
    the unsaturated pixels so a greyscale cover still has a tone to offer.
    """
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

    return buckets, neutral


def dominant_color(pixbuf) -> Optional[RGB]:
    """Return the most characterful colour in a GdkPixbuf, or None."""
    if pixbuf is None:
        return None
    sampled = _sample(pixbuf)
    if sampled is None:
        return None
    buckets, neutral = sampled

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


def _hue_distance(first: float, second: float) -> float:
    distance = abs(first - second) % 1.0
    return min(distance, 1.0 - distance)


def _vivid(rgb: RGB) -> RGB:
    """Lift a sampled colour into the band that reads as a control tint."""
    hue, saturation, value = colorsys.rgb_to_hsv(*rgb)
    value = min(0.92, max(0.70, value))
    saturation = min(0.90, max(0.55, saturation))
    return colorsys.hsv_to_rgb(hue, saturation, value)


def gradient_colors(pixbuf) -> Optional[tuple[RGB, RGB]]:
    """Two artwork hues for the transport gradient, or None.

    The dominant hue is paired with the most distant hue still well represented
    in the cover, so the gradient belongs to the artwork. Covers with no usable
    hue return None and the caller keeps the brand cyan/magenta pair.
    """
    if pixbuf is None:
        return None
    sampled = _sample(pixbuf)
    if sampled is None:
        return None
    buckets, _neutral = sampled
    if not buckets:
        return None

    ranked = sorted(buckets.values(), key=lambda item: item[0], reverse=True)
    weight, r, g, b = ranked[0]
    primary = (r / weight / 255.0, g / weight / 255.0, b / weight / 255.0)
    hue, saturation, _value = colorsys.rgb_to_hsv(*primary)
    if saturation < 0.10:
        return None

    secondary: Optional[RGB] = None
    best_distance = 0.0
    for bucket in ranked[1:]:
        weight, r, g, b = bucket
        candidate = (r / weight / 255.0, g / weight / 255.0, b / weight / 255.0)
        candidate_hue, candidate_saturation, _ = colorsys.rgb_to_hsv(*candidate)
        if candidate_saturation < 0.15:
            continue
        distance = _hue_distance(hue, candidate_hue)
        if distance > best_distance:
            best_distance = distance
            secondary = candidate

    if secondary is None or best_distance < 0.08:
        # One-hue cover: walk to a neighbouring hue so the bar still shades.
        secondary = colorsys.hsv_to_rgb((hue + 0.09) % 1.0, saturation, 1.0)

    return (_vivid(primary), _vivid(secondary))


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


def hex_color(rgb: RGB) -> str:
    """Format an 0..1 RGB triple as a GTK CSS ``#rrggbb`` string."""
    return "#%02x%02x%02x" % tuple(
        max(0, min(255, round(channel * 255.0))) for channel in rgb
    )


def _luminance(rgb: RGB) -> float:
    def linear(channel: float) -> float:
        return (
            channel / 12.92
            if channel <= 0.04045
            else ((channel + 0.055) / 1.055) ** 2.4
        )

    r, g, b = (linear(max(0.0, min(1.0, channel))) for channel in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast(first: float, second: float) -> float:
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)


def readable_ink(*colors: RGB) -> str:
    """Return white or near-black, whichever reads best on every colour given.

    Artwork tints are pushed to a vivid band, so a fixed white icon can vanish
    on a bright yellow or green gradient. Checking each colour and keeping the
    worst case keeps the transport icon legible on any cover.
    """
    if not colors:
        return "#ffffff"
    white, dark = 1.0, _luminance((0.043, 0.063, 0.125))
    backgrounds = [_luminance(color) for color in colors]
    white_worst = min(_contrast(white, value) for value in backgrounds)
    dark_worst = min(_contrast(dark, value) for value in backgrounds)
    return "#ffffff" if white_worst >= dark_worst else "#0b1020"
