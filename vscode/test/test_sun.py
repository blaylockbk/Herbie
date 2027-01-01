"""Test where it is day and night."""

import base64
import io
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import maps
import sun


@pytest.mark.parametrize(
    ("time", "lat"),
    [
        (datetime(2024, 3, 20, 3, 6), 0),
        (datetime(2024, 6, 20, 20, 51), 23.44),
        (datetime(2026, 12, 21, 20, 50), -23.44),
    ],
)
def test_seasons(time, lat):
    """The sun is above the equator or a tropic when a season begins."""
    assert np.degrees(np.arcsin(sun.direction(time)[2])) == pytest.approx(lat, abs=0.02)


def test_noon():
    """In the middle of April, the sun is highest at Greenwich at noon."""
    x, y, _ = sun.direction(datetime(2024, 4, 15, 12))
    assert np.degrees(np.arctan2(y, x)) == pytest.approx(0, abs=0.1)
    assert sun.height(datetime(2024, 4, 15, 0), 0, 180) > 75
    assert sun.height(datetime(2024, 4, 15, 0), 0, 0) < -75


def test_twilight():
    """It is dark after twilight, and places that are not on the earth stay clear."""
    dark = sun.darkness(np.array([10, -0.8, -3, -6, -40, np.nan]))
    assert list(dark[[0, 1, 3, 4, 5]]) == [0, 0, 1, 1, 0]
    assert 0.3 < dark[2] < 0.6


def test_night_in_a_figure():
    """The western half of the world is darker when it is night there."""
    import cartopy.crs as ccrs
    from matplotlib.image import imread

    values = np.ma.ones((90, 180))
    one = maps.Layer(values, (-180, 180, -90, 90), ccrs.PlateCarree(), "K")
    night = maps.Night(datetime(2024, 4, 15, 6), 0.5)
    drawn = [
        maps.figure(one, maps.Style(), "T", night=shade, vmin=0, vmax=2, dpi=60)
        for shade in (None, night)
    ]
    day, dark = (
        imread(io.BytesIO(base64.b64decode(item["image"])))[..., :3] for item in drawn
    )
    left, right, top, bottom = drawn[0]["frame"]
    rows, columns = day.shape[:2]
    row = int(rows * (top + bottom) / 2)
    west, east = (int(columns * (left + (right - left) * x)) for x in (0.27, 0.77))
    assert dark[row, west].mean() < 0.8 * day[row, west].mean()
    assert dark[row, east] == pytest.approx(day[row, east], abs=0.02)
