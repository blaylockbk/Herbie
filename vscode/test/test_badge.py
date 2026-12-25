"""Test python/badge.py: the sign of Herbie on figures."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import badge
import maps


def test_logo_is_read_from_the_file():
    """All shapes of the logo are within its size."""
    width, height, shapes = badge.logo()
    assert len(shapes) == 3
    for path, color in shapes:
        x, y = path.vertices.T
        assert -1 <= x.min() < x.max() <= width + 1
        assert -1 <= y.min() < y.max() <= height + 1
        assert color.startswith("#")


def test_sign_is_on_every_map(monkeypatch):
    """Beside the title if there is space, and above it if not."""
    places = []
    add = badge.add
    monkeypatch.setattr(badge, "add", lambda *a: (places.append(a[3]), add(*a)))
    values = np.ma.array(np.random.default_rng(1).random((20, 20), "float32"))
    for box in ((-125, -65, 25, 50), (-112, -108, 25, 50)):
        one = maps.Layer(values, box, maps.PLATE, "m", {})
        maps.figure(one, maps.Style(), "A title that is not short\nAnd more", dpi=40)
    assert places[0] < 10 < places[1]
