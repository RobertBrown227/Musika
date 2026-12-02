"""Shared sizing for grids and list rows.

Grid views previously used different tile sizes and gaps (albums 168/20/26,
radio 112/16/20, favourites 168/18/22), which made the same library feel like
several apps. These metrics are the single source of truth; the Big Grid is
intentionally not included because it is a full-screen canvas with its own
scale.
"""

from __future__ import annotations

from dataclasses import dataclass

MIN_SCALE = 0.8
MAX_SCALE = 1.4
STEP = 0.1

BASE_TILE = 168
BASE_GAP_X = 20
BASE_GAP_Y = 26
BASE_STRIP_TILE = 132
BASE_COMPACT_WIDTH = 220
BASE_COMPACT_COVER = 56
BASE_COMPACT_HEIGHT = 70
BASE_ROW_COVER = 40
BASE_ROW_HEIGHT = 44
BASE_ALBUM_COLUMN = 190
BASE_ARTIST_CARD = 44


def clamp_scale(value) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = 1.0
    value = max(MIN_SCALE, min(MAX_SCALE, value))
    return round(value * 10) / 10


@dataclass(frozen=True)
class Metrics:
    """Scaled sizes derived from the persisted ``grid_scale`` setting."""

    scale: float = 1.0

    def __post_init__(self) -> None:
        object.__setattr__(self, "scale", clamp_scale(self.scale))

    def scaled(self, base: int) -> int:
        return max(1, int(round(base * self.scale)))

    @property
    def tile(self) -> int:
        return self.scaled(BASE_TILE)

    @property
    def gap_x(self) -> int:
        return self.scaled(BASE_GAP_X)

    @property
    def gap_y(self) -> int:
        return self.scaled(BASE_GAP_Y)

    @property
    def strip_tile(self) -> int:
        return self.scaled(BASE_STRIP_TILE)

    @property
    def compact_width(self) -> int:
        return self.scaled(BASE_COMPACT_WIDTH)

    @property
    def compact_cover(self) -> int:
        return self.scaled(BASE_COMPACT_COVER)

    @property
    def compact_height(self) -> int:
        return self.scaled(BASE_COMPACT_HEIGHT)

    @property
    def row_cover(self) -> int:
        return self.scaled(BASE_ROW_COVER)

    @property
    def row_height(self) -> int:
        # Keep a comfortable target even at the smallest zoom; the stylesheet
        # also enforces a 44px minimum on track rows.
        return max(BASE_ROW_HEIGHT, self.scaled(BASE_ROW_HEIGHT))

    @property
    def album_column(self) -> int:
        return self.scaled(BASE_ALBUM_COLUMN)

    @property
    def artist_card(self) -> int:
        return self.scaled(BASE_ARTIST_CARD)

    @property
    def percent(self) -> int:
        return int(round(self.scale * 100))

    @classmethod
    def from_config(cls, config) -> "Metrics":
        getter = getattr(config, "get", None)
        value = getter("grid_scale") if callable(getter) else 1.0
        return cls(value or 1.0)
