"""Check cross-sections with air that is known, without the network."""

import base64
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))

import maps
import numpy as np
import points
import pytest
import section
import server
from shapely.geometry import LineString
from test_points import write

SLC = {"name": "Salt Lake City", "lat": 40.76, "lon": -111.89}
DENVER = {"name": "Denver", "lat": 39.74, "lon": -104.99}


def test_shortest_way():
    """The distance and the direction are those of a globe."""
    lat, lon, far, bearing = section.line((40.76, -111.89), (39.74, -104.99))
    assert (lat[0], lon[-1]) == pytest.approx((40.76, -104.99))
    assert far[-1] == pytest.approx(596, abs=3)
    assert np.degrees(bearing[0]) == pytest.approx(98.7, abs=0.5)
    # Along the equator, across the date line.
    _, lon, far, bearing = section.line((0, 170), (0, -170))
    assert far[-1] == pytest.approx(np.radians(20) * 6371)
    assert abs(lon[100]) == pytest.approx(180)
    assert np.degrees(bearing) == pytest.approx(90)


@pytest.mark.parametrize("end", [(40.0, -100.01), (-40.0, 80.0)])
def test_ways_that_make_no_sense(end):
    """Places that are the same, or opposite of each other, are told."""
    with pytest.raises(ValueError, match="Choose others"):
        section.line((40.0, -100.0), end)


def test_values_between_grid_points(tmp_path):
    """A field that changes evenly is read exactly, and not outside of the grid."""
    path = tmp_path / "even.grib2"
    lat, lon = np.meshgrid(np.arange(60, 29.9, -1), np.arange(0, 60.1), indexing="ij")
    write(path, [({"Ni": 61, "Nj": 31, "latitudeOfFirstGridPointInDegrees": 60,
                   "longitudeOfFirstGridPointInDegrees": 0,
                   "latitudeOfLastGridPointInDegrees": 30,
                   "longitudeOfLastGridPointInDegrees": 60,
                   "iDirectionIncrementInDegrees": 1, "jDirectionIncrementInDegrees": 1,
                   "bitsPerValue": 24}, 2 * lat + lon)])  # fmt: skip
    way = [(45.3, 10.6), (50.25, 33.5), (30.1, 59.9), (20.0, 30.0), (45.0, -5.0)]
    (found,) = points.Picker()(path, way, between=True)
    assert found.values[:3] == pytest.approx([101.2, 134, 120.1], abs=0.02)
    assert np.isnan(found.values[3:]).all()


def air(**more):
    """Return air with a wind to the east, over a mountain."""
    _, _, _, bearing = section.line((40.76, -111.89), (39.74, -104.99))
    ones = np.ones(section.COUNT)
    levels = (1000, 850, 700, 500, 300, 200)
    rows = {
        "t": {p: ones * (290 - 0.08 * (1000 - p)) for p in levels},
        "rh": {p: ones * 50 for p in levels},
        "u": {p: ones * 20 for p in levels},
        "v": {p: ones * 0 for p in levels},
        "field:VVEL": {p: ones * 0.5 for p in levels},
    }
    ground = 900 - 200 * np.sin(np.linspace(0, np.pi, section.COUNT))
    return section.Air(rows, bearing, {"field:VVEL": "Pa s-1"}, ground, **more)


def test_wind_of_the_section():
    """A wind from the west goes along a section to the east, and barely across."""
    one = air()
    assert section._along(one)[1].min() > 19
    assert np.abs(section._across(one)[1]).max() < 5
    # A wind from the south blows into a picture whose right is in the east.
    one.rows["u"], one.rows["v"] = one.rows["v"], one.rows["u"]
    assert section._across(one)[1].min() > 19


def test_levels_are_filled():
    """Values are between those of the levels, but never far from them."""
    levels = np.array([850.0, 500.0])
    found = section.fill(levels, np.array([[10.0], [20.0]]), np.array([840, 600, 400]))
    assert 10 < found[0, 0] < 11
    assert 10 < found[1, 0] < 20
    assert np.isnan(found[2, 0])


ASKED = {
    "from": SLC,
    "to": DENVER,
    "top": 200,
    "every": 50,
    "barbs": True,
    "freezing": True,
    "dpi": 40,
}


@pytest.mark.parametrize("key", [*section.QUANTITIES, "field:VVEL"])
def test_every_quantity_can_be_drawn(key):
    """Each has a figure, and values that end at the ground."""
    about = {"variable": "VVEL", "level": "", "name": "Vertical velocity"}
    p = ASKED | {"shade": key, "lines": "theta", "about": about}
    result = section.draw(air(), "Title", p)
    assert base64.b64decode(result["image"]).startswith(b"\x89PNG")
    left, right, upper, lower = result["frame"]
    assert 0 < left < right < 1
    assert 0 < upper < lower < 1
    # In the middle is the mountain, and the lowest row is below the ground.
    assert result["values"][0][50] is None
    assert result["values"][-1][50] is not None
    assert result["pressures"][0] > result["pressures"][-1] > 200


def test_figure_with_a_map():
    """The saved figure is wider, because it has a map with the line."""
    p = ASKED | {"shade": "speed", "lines": "", "format": "svg"}
    one = maps.Layer(np.ma.ones((30, 40)) * 280, (-115, -102, 36, 44), maps.PLATE, "K")
    field = {"variable": "TMP", "level": "2 m above ground", "name": "Temperature"}
    below = *maps.prepare(one, field), "Temperature"
    drawn = [section.draw(air(), "T", p, part)["image"] for part in (None, below)]
    sizes = [
        float(base64.b64decode(image).split(b'width="')[1].split(b"pt")[0])
        for image in drawn
    ]
    assert sizes[1] > sizes[0] + 250


def test_map_across_the_date_line():
    """A map around Fiji has both sides, with the values at their places."""
    lon = np.arange(-180, 180, 1) + 0.5
    values = np.ma.array(np.broadcast_to(lon, (180, 360)).astype("float32"))
    one = maps.Layer(values, (-180, 180, -90, 90), maps.PLATE)
    near = one.around(-17, 179, 1500)
    assert near.values.shape[1] == pytest.approx(28, abs=2)
    x, y = near.coordinates()
    there = maps.PLATE.transform_points(near.crs, x, np.full(len(x), y[0]))[:, 0]
    assert near.values[0].tolist() == pytest.approx(there.tolist(), abs=0.01)
    assert {-1, 1} == set(np.sign(there))
    # A map that has another middle already can be moved again.
    again = one.centered(100).centered(-60)
    x, y = again.coordinates()
    there = maps.PLATE.transform_points(again.crs, x, np.full(len(x), y[0]))[:, 0]
    assert again.values[0].tolist() == pytest.approx(there.tolist(), abs=0.01)
    # Elsewhere, it stays as it is.
    assert one.around(40, -100, 500).crs == maps.PLATE


def test_lines_across_the_date_line():
    """Lines on both sides of the date line are at their places, and not cut off."""
    crs = maps.ccrs.PlateCarree(central_longitude=179)
    box = (-20.0, 20.0, -30.0, 0.0)
    line = maps.project(LineString([(170, -10), (180, -10)]), crs, box)
    assert line.bounds == pytest.approx((-9, -10, 1, -10))
    line = maps.project(LineString([(-180, -10), (-150, -10)]), crs, box)
    assert line.bounds == pytest.approx((1, -10, 20, -10))
    assert maps.project(LineString([(0, 0), (9, 9)]), crs, box).is_empty


def fields_on(levels, *names):
    """Return the fields of a file."""
    return [
        {"variable": name, "level": f"{p} mb", "time": "6 hour fcst", "extra": "",
         "name": name, "column": "variable", "value": f"{name}{p}", "sub": 1, "size": 5}
        for name in names
        for p in levels
    ]  # fmt: skip


def test_plan(monkeypatch):
    """It has only the levels that are needed, once each, with their size."""
    levels = [*range(1000, 75, -25), 50]
    fields = fields_on(levels, "TMP", "RH", "UGRD", "VGRD", "VVEL")
    fields += fields_on([500], "ABSV")
    known = {"fields": fields}
    monkeypatch.setattr(server, "inventories", lambda p: iter([(p, known["fields"])]))
    monkeypatch.setattr(server, "_levels", type(server._levels)())
    p = {"model": "HRRR", "options": {}, "provider": "aws", "run": "2026-01-01 00:00",
         "step": 6, "top": 200, "every": 50, "barbs": True, "lines": "theta",
         "shade": "theta_e"}  # fmt: skip
    plan = server.section_plan(p)
    # 1000, 975, 950, 925 and every 50 hPa up to 200.
    assert plan["levels"] == 19
    assert plan["fields"] == 4 * 19
    assert plan["size"] == 5 * 4 * 19
    keys = [item["key"] for item in plan["choices"]]
    assert {"theta_e", "across", "field:VVEL"} <= set(keys)
    assert "field:ABSV" not in keys
    # Something that this model does not have becomes the temperature.
    plan = server.section_plan(p | {"shade": "field:NONE", "barbs": False, "every": 0})
    assert plan["shade"] == "t"
    assert plan["fields"] == 33


def test_too_few_levels(monkeypatch):
    """A model without levels is told."""
    monkeypatch.setattr(server, "inventories", lambda p: iter([(p, [])]))
    monkeypatch.setattr(server, "_levels", type(server._levels)())
    p = {"model": "RTMA", "options": {}, "run": "2026-01-01 00:00", "step": 0}
    with pytest.raises(ValueError, match="too few pressure levels"):
        server.levels_of(p)


def test_the_sections_of_a_movie_look_the_same():
    """The colors, the axis and the edges are those of the first one."""
    p = ASKED | {"shade": "speed", "lines": ""}
    first = section.draw(air(), "First", p)["steady"]
    first["limits"] = [0, 77]
    again = section.draw(air(), "A longer title", p | {"steady": first})
    assert again["steady"] == first
