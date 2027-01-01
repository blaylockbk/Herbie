"""Test the Python code for time series, skew-Ts and best tracks, without the network."""

import re
import sys
import tomllib
import types
from datetime import datetime
from pathlib import Path

import matplotlib
import numpy as np
import pytest
import xarray as xr

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import maps
import metadata
import script
import script_points as sp
import tidy

LAT, LON = np.linspace(50, 30, 21), np.linspace(230, 260, 31)
PLACE = (40.2, -111.8)  # Closest to row 10 and column 18
LEVELS = [1000.0, 850.0, 700.0, 500.0, 300.0, 200.0]


class Missing(Exception):
    """The error of Herbie for a missing file."""


@pytest.fixture
def execute(monkeypatch):
    """Return a function that runs a script with made-up files."""
    matplotlib.use("Agg")
    grid = np.arange(21)[:, None] * 100.0 + np.arange(31)
    column = {
        "t": np.linspace(300, 220, 6),
        "dpt": np.linspace(290, 200, 6),
        "u": np.linspace(0, 30, 6),
        "v": np.full(6, 5.0),
    }
    wind = {"u10": 3.0, "v10": 4.0}

    class GFS:
        def __init__(self, run, step, member=0, verbose=True):
            self.step, self.member = step, member

        def download(self, search):
            if self.step == 12:
                raise Missing

        def xarray(self, search):
            name = search.strip(":")
            axes, at = ("latitude", "longitude"), {"latitude": LAT, "longitude": LON}
            if name in column:
                values = column[name][:, None, None] + np.zeros((6, 21, 31))
                at["isobaricInhPa"] = LEVELS
                return xr.Dataset({name: (("isobaricInhPa", *axes), values)}, at)
            values = np.full((21, 31), wind[name]) if name in wind else grid
            values = values + self.member + (0 if name in wind else self.step)
            return xr.Dataset({name: (axes, values)}, at)

    fake = types.SimpleNamespace(GFS=GFS, DataNotFoundError=Missing)
    monkeypatch.setitem(sys.modules, "herbie.v2", fake)

    def start(code):
        known = {}
        code = tidy.tidy(code)
        tidy.ruff(tidy.CHECK, code)  # It has nothing to say.
        exec(compile(code, "points.py", "exec"), known)  # noqa: S102
        return known

    yield start
    import matplotlib.pyplot as plt

    plt.close("all")


def plot(*names, derived=None, kind="", units="K", members=(), **more):
    """Return a variable of a time series."""
    values = np.ma.masked_invalid(np.full((21, 31), 280.0))
    attrs = {"GRIB_gridType": "regular_ll"}
    layer = maps.Layer(values, (-130, -100, 30, 50), maps.PLATE, units, attrs)
    about = {"variable": "TMP", "name": "Temperature", "units": units}
    about |= {"derived": derived} if derived else {}
    file = {"model": "GFS", "run": "2026-01-01 00:00", "step": 0}
    parts = [(f":{name}:", name) for name in names]
    source = script.Source(file, about, layer, parts, members)
    return sp.Plot("Test", more.pop("shown", units), kind, source, **more)


@pytest.mark.parametrize(
    ("version", "about", "least"),
    [
        ("2026.12.3", None, "2026.12.3"),
        (
            "2026.11.1.dev9+g1",
            '{"url": "file:///C:/a%20b", "dir_info": {}}',
            "2026.12.0",
        ),
    ],
)
def test_metadata(monkeypatch, version, about, least):
    """The metadata is valid, and names a local copy of Herbie if that is used."""
    herbie = types.SimpleNamespace(version=version, read_text=lambda _: about)
    monkeypatch.setattr(metadata, "distribution", lambda _: herbie)
    first, *lines, last = metadata.inline(["matplotlib"])
    assert (first, last) == ("# /// script", "# ///")
    known = tomllib.loads("\n".join(re.sub("^# ?", "", line) for line in lines))
    assert known["dependencies"] == [
        f"herbie-data[v2]>={least}",
        "matplotlib",
        "numpy<2.6",
    ]
    assert ("tool" in known) == bool(about)
    if about:
        assert known["tool"]["uv"]["sources"]["herbie-data"]["path"].endswith("a b")


def test_searches():
    """A search follows the lead time, and names those that do not fit."""

    def search(texts):
        found = {step: (f"short {step}", text) for step, text in texts.items()}
        code, needs = sp.search_code(found, "searches")
        known = {}
        exec("\n".join(needs), known)  # noqa: S102
        return [eval(code, known, {"step": step}) for step in texts]

    total = {6: ":0-6 hour acc:", 12: ":0-12 hour acc:", 24: ":0-1 day acc:"}
    assert search(total) == list(total.values())
    hourly = {step: f":{step - 1}-{step} hour acc:" for step in range(1, 9)}
    assert search(hourly) == list(hourly.values())
    assert sp.search_code({1: (":T:", ":T:1:"), 2: (":T:", ":T:2:")}, "s") == (
        ":T:",
        [],
    )
    with pytest.raises(ValueError, match="more than once"):
        sp.search_code({1: (None, None)}, "s")


def test_level_search():
    """A search for levels finds nothing else."""
    own = [f":TMP:{level} mb:" for level in (500, 700, 850)]
    assert sp.level_search(own, own, [*own, ":UGRD:500 mb:"]) == r":TMP:\d+ mb:"
    some = sp.level_search(own, own, [*own, ":TMP:600 mb:"])
    assert some == ":TMP:(500|700|850) mb:"


def test_series(execute):
    """The closest point is read, in the units of the page, without missing files."""
    speed = plot(
        "u10", "v10", derived="speed", units="m s-1", kind="wind", barbs=True, turn=90
    )
    known = execute(
        sp.Series(
            title="GFS forecasts",
            place=PLACE,
            runs={"2026-01-01 00:00": [0, 6, 12], "2026-01-01 06:00": [0, 6]},
            plots=[plot("t2m", kind="temperature", shown="°C"), speed],
        ).write()
    )
    times, values = known["follow"](known["get_tmp"], "2026-01-01 00:00")
    assert times == [datetime(2026, 1, 1, 0), datetime(2026, 1, 1, 6)]
    assert values[:, 0] == pytest.approx([1018 - 273.15, 1024 - 273.15])
    assert known["follow"](known["get_tmp_2"], "2026-01-01 06:00")[1][0, 0] == 5
    # Turned by 90 degrees, a wind to (3, 4) goes to (-4, 3).
    knots = np.array([-4, 3]) * 3.6 / 1.852
    assert known["wind"][0] == pytest.approx(knots)


@pytest.mark.parametrize("view", ["both", "lines", "range"])
def test_members(execute, view):
    """Each member has a row."""
    members = [0, 1, 2]
    known = execute(
        sp.Series(
            title="GFS ensemble",
            place=PLACE,
            runs={"2026-01-01 00:00": [0, 6]},
            plots=[plot("t2m", members=members)],
            members=members,
            view=view,
        ).write()
    )
    kelvin = known["values"] + 273.15
    assert kelvin == pytest.approx(np.array([[1018, 1024], [1019, 1025], [1020, 1026]]))
    assert known["mean"] + 273.15 == pytest.approx([1019, 1025])


def test_sounding(execute):
    """The levels are read from the ground up, with the wind in knots."""
    file = {"model": "GFS", "run": "2026-01-01 00:00", "step": 6}
    names = {"t": "t", "td": "dpt", "u": "u", "v": "v"}
    layer = plot("t").source.layer
    levels = {key: (f":{name}:", name) for key, name in names.items()}
    known = execute(
        sp.SkewT(sp.Sounding("GFS  Test\nRun", PLACE, file, levels, layer)).write()
    )
    one = known["sort_levels"](known["levels"], known["ground"])
    assert list(one.pressure) == LEVELS
    assert one.temperature[0] == pytest.approx(300 - 273.15)
    assert one.u[-1] == pytest.approx(30 * 3.6 / 1.852)


def test_best_track(tmp_path):
    """The track of one storm is read without its spurs."""
    name = tmp_path / "tracks.csv"
    name.write_text(
        "SID,TRACK_TYPE,ISO_TIME,LAT,LON,USA_WIND,USA_SSHS\n"
        " , , ,degrees,degrees,kts,1\n"
        "A,main,2026-09-01 06:00:00,21.0,-61.0,70,1\n"
        "A,main,2026-09-01 00:00:00,20.0,-60.0, , \n"
        "A,spur-merge,2026-09-01 00:00:00,10.0,-50.0,30,-1\n"
        "B,main,2026-09-01 00:00:00,0.0,0.0,30,-1\n"
    )
    track = script.best_track("A", str(name))
    assert track["lat"].to_list() == [20, 21]
    assert track["wind"].to_list() == [None, 70]
    assert track["category"].to_list() == [-5, 1]
