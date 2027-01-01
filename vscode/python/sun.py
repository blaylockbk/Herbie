"""Where it is day and night. `sunAt` and `findNight` in media/map.js do the same."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import numpy as np

COLOR = (38 / 255, 38 / 255, 46 / 255)
SUNSET, DARK = -0.833, -6.0
"""Height of the sun when it rises or sets, and at the end of twilight, in degrees."""


def direction(time: datetime) -> np.ndarray:
    """
    Return the direction from the center of the earth to the sun, for a time in UTC.

    It is a point on a sphere, and right to about 0.01 degrees (Astronomical Almanac).
    """
    days = (time - datetime(2000, 1, 1, 12)).total_seconds() / 86400
    anomaly = np.radians(357.528 + 0.9856003 * days)
    along = 280.46 + 0.9856474 * days
    along = np.radians(along + 1.915 * np.sin(anomaly) + 0.02 * np.sin(2 * anomaly))
    tilt = np.radians(23.439 - 4e-7 * days)
    turned = np.radians(280.46061837 + 360.98564736629 * days)
    x, y, z = np.cos(along), np.cos(tilt) * np.sin(along), np.sin(tilt) * np.sin(along)
    cos, sin = np.cos(turned), np.sin(turned)
    return np.array([x * cos + y * sin, y * cos - x * sin, z])


def height(time: datetime, lat: Any, lon: Any) -> np.ndarray:
    """Return how high the sun is above the horizon, in degrees."""
    lat, lon = np.radians(lat), np.radians(lon)
    x, y, z = direction(time)
    up = np.cos(lat) * (np.cos(lon) * x + np.sin(lon) * y) + np.sin(lat) * z
    return np.degrees(np.arcsin(np.clip(up, -1, 1)))


def darkness(heights: np.ndarray) -> np.ndarray:
    """Return how dark it is: 0 by day, and 1 after twilight."""
    up, sunset, dark = (np.sin(np.radians(x)) for x in (heights, SUNSET, DARK))
    return np.nan_to_num(np.clip((sunset - up) / (sunset - dark), 0, 1))
