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


def test_nothing_is_beside_the_sign(monkeypatch):
    """Notes are below the map, also if a legend of categories is there."""
    from matplotlib.axes import Axes

    notes = []
    annotate = Axes.annotate

    def keep(ax, text, at, offset, **more):
        notes.append((text, at[1], offset[1]))
        return annotate(ax, text, at, offset, **more)

    monkeypatch.setattr(Axes, "annotate", keep)
    box = (-100, -90, 30, 40)
    kinds = np.ma.array(np.full((40, 40), 12.0))
    about = {"variable": "VGTYP", "name": "Vegetation type"}
    one, look = maps.prepare(maps.Layer(kinds, box, maps.PLATE, "Integer(0-13)"), about)
    ramp = np.linspace(99000, 103000, 1600, dtype="float32").reshape(40, 40)
    pressure = maps.Layer(np.ma.array(ramp), box, maps.PLATE, "Pa")
    speed = maps.Layer(np.ma.array(np.full((40, 40), 9.0)), box, maps.PLATE, "m s-1")
    more = {"overlays": {"mslp": pressure}, "wind": maps.Barbs(speed, speed, "10 m")}
    maps.figure(one, look, "Land use", dpi=40, **more)
    notes = [note for note in notes if note[0].startswith(("Wind", "Sea", "H, L"))]
    assert [text for text, _, _ in notes] == ["Wind barbs: 10 m, full barb 10 kt"]
    assert notes[0][1] == 0 and notes[0][2] < -10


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
