"""Bundled radio stations, streams and logos.

The catalog and artwork come from Rob's RayDeehOh project. Streams are played
directly by GStreamer (MP3 Icecast for Global, HLS for BBC); station logos are
resolved from the local data directory.
"""

from __future__ import annotations

import json
import os
import re
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .config import data_dir
from .models import Track

NETWORK_ORDER = (
    "BBC",
    "LBC",
    "Heart",
    "Capital",
    "Smooth",
    "Radio X",
    "Classic FM",
    "Gold",
    "Riviera",
)


def radio_dir() -> Path:
    override = os.environ.get("MUSIKA_RADIO_DIR")
    candidates = [
        Path(override) if override else None,
        Path(__file__).resolve().parents[2] / "data" / "radio",
        Path(__file__).resolve().parent / "radio_assets",
        data_dir() / "radio",
        Path("/usr/share/musika/radio"),
        Path("/usr/local/share/musika/radio"),
    ]
    for candidate in candidates:
        if candidate is not None and (candidate / "stations.json").is_file():
            return candidate
    return Path(__file__).resolve().parents[2] / "data" / "radio"


@dataclass(frozen=True)
class RadioStation:
    id: str
    name: str
    network: str
    stream_url: str
    kind: str
    color: str
    logo: Optional[str] = None
    short: str = ""

    @property
    def is_hls(self) -> bool:
        return self.kind == "hls"

    def to_track(self) -> Track:
        return Track(
            id=station_track_id(self.id),
            path="",
            title=self.name,
            artist=self.network,
            art_path=self.logo,
            stream_url=self.stream_url,
            radio=True,
        )


def station_track_id(station_id: str) -> int:
    """Stable negative id so radio cannot collide with library track ids."""
    return -(zlib.crc32(station_id.encode("utf-8")) % 1_000_000_000 + 1)


_stations: Optional[list[RadioStation]] = None


def stations() -> list[RadioStation]:
    global _stations
    if _stations is not None:
        return list(_stations)
    root = radio_dir()
    path = root / "stations.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _stations = []
        return []
    loaded: list[RadioStation] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        stream = item.get("mp3") or item.get("stream") or ""
        if not stream:
            continue
        logo_name = Path(str(item.get("logo") or "")).name
        logo_path = root / "logos" / logo_name if logo_name else None
        loaded.append(
            RadioStation(
                id=str(item.get("id") or item.get("name") or len(loaded)),
                name=str(item.get("name") or "Radio"),
                network=str(item.get("network") or "Radio"),
                stream_url=str(stream),
                kind=str(item.get("kind") or ("hls" if stream.endswith(".m3u8") else "mp3")),
                color=str(item.get("color") or "#888888"),
                logo=str(logo_path) if logo_path and logo_path.is_file() else None,
                short=str(item.get("short") or ""),
            )
        )
    _stations = loaded
    return list(loaded)


def grouped() -> list[tuple[str, list[RadioStation]]]:
    groups: dict[str, list[RadioStation]] = {}
    for station in stations():
        groups.setdefault(station.network, []).append(station)
    order = [name for name in NETWORK_ORDER if name in groups]
    order.extend(name for name in groups if name not in NETWORK_ORDER)
    return [(name, groups[name]) for name in order]


_NUMBER_WORDS = {
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "ten": "10",
    "extra": "xtra",
}


def _normalise(text: str) -> str:
    value = (text or "").casefold()
    for word, digit in _NUMBER_WORDS.items():
        value = re.sub(rf"\b{word}\b", digit, value)
    return value


def filter_stations(query: str) -> list[RadioStation]:
    needle = _normalise(query.strip())
    if not needle:
        return stations()
    return [
        station
        for station in stations()
        if needle in _normalise(station.name)
        or needle in _normalise(station.network)
        or needle in _normalise(station.short)
    ]


def search(query: str, limit: int = 6) -> list[RadioStation]:
    needle = _normalise(query.strip())
    if not needle:
        return []
    starts: list[RadioStation] = []
    contains: list[RadioStation] = []
    for station in stations():
        name = _normalise(station.name)
        network = _normalise(station.network)
        short = _normalise(station.short)
        if name.startswith(needle) or short.startswith(needle):
            starts.append(station)
        elif needle in name or needle in network or needle in short:
            contains.append(station)
    return (starts + contains)[: max(1, int(limit))]
