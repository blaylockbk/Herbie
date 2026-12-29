"""Test the Python code that makes the same image as a map, without the network."""

import sys
import types
from datetime import datetime
from pathlib import Path

import cartopy.crs as ccrs
import matplotlib
import numpy as np
import pytest
import xarray as xr

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import maps
import script
import special
import tidy

GLOBE = ccrs.Globe(semimajor_axis=6371229, semiminor_axis=6371229, ellipse=None)
ROWS, COLUMNS = 40, 60


@pytest.mark.parametrize(
    "crs",
    [
        ccrs.LambertConformal(
            -97.5, 38.5, standard_parallels=(38.5, 38.5), globe=GLOBE
        ),
        ccrs.LambertConformal(25, -30, standard_parallels=(-30, -30), cutoff=30),
        ccrs.NorthPolarStereo(225, globe=GLOBE),
        ccrs.SouthPolarStereo(10),
        ccrs.Mercator(-160, latitude_true_scale=20, globe=GLOBE),
        ccrs.RotatedPole(-113 + 180, 35),
        ccrs.PlateCarree(),
        ccrs.PlateCarree(180),
    ],
)
def test_projections(crs):
    """The code for a projection makes the same projection."""
    again = eval(script.projection(crs), {"ccrs": ccrs})
    assert type(again) is type(crs)
    point = crs.transform_point(-100, 40, maps.PLATE)
    assert again.transform_point(-100, 40, maps.PLATE) == pytest.approx(point)
    assert again.bounds == pytest.approx(crs.bounds)


def inputs(recipe):
    """Return values for each input of a specialized plot."""
    names = [
        option
        for need in recipe.needs
        for option in special.CHOICES.get(need, [(need,)])[0]
    ]
    random = np.random.default_rng(0)
    near = {"t": 290, "td": 280, "q": 0.005, "p": 9e4, "z": 3000, "visibility": 5000}
    result = {}
    for name in names:
        kind = name if name in near else name.rstrip("l0123456789")
        middle = near.get(kind, 20)
        values = middle * (1 + 0.02 * random.random((ROWS, COLUMNS)))
        result[name] = np.ma.masked_invalid(values)
    return result


@pytest.mark.parametrize("key", special.SPECIALS)
def test_formulas(key):
    """The copied formula of every specialized plot gives the same values."""
    recipe = special.SPECIALS[key]
    values = inputs(recipe)
    level = f"{recipe.levels[0]} mb" if recipe.levels else ""
    item = {
        "special": key,
        "inputs": list(values),
        "level": level,
        "derived": "special",
    }
    box = (-110.0, -80.0, 30.0, 50.0)
    layer = maps.Layer(
        next(iter(values.values())),
        box,
        maps.PLATE,
        attrs={"GRIB_gridType": "regular_ll"},
    )
    source = script.Source({}, item, layer, [(name, "x") for name in values])
    code = script.Script(None)
    lines = code.recipe(source, lambda part: f'given["{part[0]}"]')
    imports, copies = script.copied(code.helpers)
    known = {"given": values, "np": np, "data_crs": maps.PLATE, "extent": box}
    exec("\n".join([*imports, *copies, *lines]), known)  # noqa: S102

    if recipe.spatial:
        grid = maps.grid_of(maps.PLATE, box, (ROWS, COLUMNS))
        values = {name: grid.smooth(part) for name, part in values.items()} | {
            "grid": grid
        }
    wanted = special.make(item, values)
    np.testing.assert_allclose(known["values"].filled(-1), wanted.filled(-1), rtol=1e-4)


@pytest.fixture
def run(monkeypatch):
    """Run a script with made-up files, and return its variables."""
    matplotlib.use("Agg")
    from cartopy.mpl.geoaxes import GeoAxes

    monkeypatch.setattr(
        GeoAxes, "add_feature", lambda *_, **__: None
    )  # From the network.
    lat, lon = np.linspace(50, 30, 21), np.linspace(230, 260, 31)
    fields = {
        ":TMP:2 m:": ("t2m", 270 + np.arange(31) + np.zeros((21, 1))),
        ":UGRD:10 m:": ("u10", np.full((21, 31), 3.0)),
        ":VGRD:10 m:": ("v10", np.full((21, 31), 4.0)),
        ":PRMSL:": ("prmsl", 1e5 + 200.0 * np.arange(21)[:, None] + np.zeros(31)),
    }

    class GFS:
        def __init__(self, date, step, member=0):
            self.more = step + member

        def xarray(self, search):
            name, values = fields[search]
            return xr.Dataset(
                {name: (("latitude", "longitude"), values + self.more)},
                {"latitude": lat, "longitude": lon},
            )

    monkeypatch.setitem(sys.modules, "herbie.v2", types.SimpleNamespace(GFS=GFS))

    def layer(search):
        # As maps.layer returns it: from south to north, with longitudes from -180.
        values = np.ma.masked_invalid(fields[search][1][::-1])
        box = (-130.5, -99.5, 29.5, 50.5)
        units = {"t": "K", "p": "Pa"}.get(fields[search][0][0], "m s-1")
        attrs = {"GRIB_gridType": "regular_ll"}
        return maps.Layer(values, box, maps.PLATE, units, attrs)

    def source(*searches, step=0, **more):
        about = {"variable": "TMP", "name": "Temperature", "units": "K"}
        file = {"model": "GFS", "run": "2026-01-01 00:00", "step": step}
        parts = [(search, fields[search][0]) for search in searches]
        return script.Source(
            file, about | more.pop("about", {}), layer(searches[0]), parts, **more
        )

    def start(main, units="°C", **more):
        look = more.pop("look", maps.Style("viridis", kind="temperature"))
        shown = maps.replace(main.layer, units=units)
        picture = script.Picture(
            *("GFS  Test\nRun", shown, look, shown.box, main),
            *(maps.Normalize(0, 30), look.cmap, datetime(2026, 1, 1)),
            **more,
        )
        known = {}
        code = tidy.tidy(script.write(picture))
        tidy.ruff(tidy.CHECK, code)  # It has nothing to say.
        assert tidy.ruff(tidy.FORMAT, code).stdout == code
        exec(compile(code, "map.py", "exec"), known)  # noqa: S102
        return known

    yield source, start
    import matplotlib.pyplot as plt

    plt.close("all")


def test_script(run):
    """The script runs, and turns the rows and the units as the extension does."""
    source, start = run
    wind = (
        source(":UGRD:10 m:", ":VGRD:10 m:"),
        {"level": "10 m", "density": 3, "opacity": 1},
    )
    known = start(
        source(":TMP:2 m:"),
        units="°F",
        contours={"mslp": source(":PRMSL:")},
        barbs=wind,
        cities=[("Salt Lake City", -111.9, 40.8)],
        point=(40, -111),
    )
    assert known["values"][0, :2].tolist() == pytest.approx([26.33, 28.13])
    lines = known["lines"]
    assert lines[0, 0] > lines[-1, 0], "the pressure is higher in the south"
    assert float(np.hypot(known["u"], known["v"]).mean()) == pytest.approx(
        9.72, abs=0.01
    )


def test_combined(run):
    """Changes have no offset, and members are averaged."""
    source, start = run
    new, old = source(":TMP:2 m:", step=6), source(":TMP:2 m:", step=2)
    look = maps.Style("vik", kind="temperature", difference=True)
    for combine in ("change", "error"):
        known = start(new, units="°F", other=old, combine=combine, look=look)
        assert known["values"].mean() == pytest.approx(4 * 1.8)

    mean = source(":TMP:2 m:", members=(0, 1, 2))
    assert start(mean)["values"][0, 0] == pytest.approx(270 + 1 - 273.15)
