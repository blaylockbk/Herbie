"""Test python/special.py: the formulas, and which plots a file can have."""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import maps
import server
import special


def of(**values):
    """Return inputs with one value each."""
    return {name: np.ma.array([float(value)]) for name, value in values.items()}


def fahrenheit(t):
    """Return kelvin."""
    return (t - 32) / 1.8 + 273.15


@pytest.mark.parametrize(
    ("t", "rh", "index"), [(80, 40, 80), (90, 70, 105), (96, 65, 121), (100, 40, 109)]
)
def test_heat_index(t, rh, index):
    """The chart of the National Weather Service."""
    found = special.heat_index(of(t=fahrenheit(t), rh=rh))
    assert found[0] == pytest.approx(index, abs=1)


@pytest.mark.parametrize(
    ("t", "wind", "chill"), [(0, 15, -19), (-20, 30, -53), (30, 10, 21), (60, 30, 60)]
)
def test_wind_chill(t, wind, chill):
    """The chart of the National Weather Service, and no change if it is mild."""
    a = of(t=fahrenheit(t), speed=wind / special.MPH)
    found = special.wind_chill(a)[0] * 1.8 + 32
    assert found == pytest.approx(chill, abs=1)


def test_other_formulas():
    """Examples from the papers and from the calculators of the NWS."""
    # Stull (2011): 20 °C with 50 % is 13.7 °C.
    assert special.wet_bulb(of(t=293.15, rh=50))[0] == pytest.approx(13.7, abs=0.1)
    # Without humidity in the file, it comes from the dew point.
    assert special.humidity(of(t=293.15, td=282.42))[0] == pytest.approx(50, abs=0.5)
    # The standard atmosphere has a density altitude of 0 at sea level.
    standard = special.density_altitude(of(t=288.15, p=101325, rh=0))
    assert standard[0] == pytest.approx(0, abs=60)
    # The index of Fosberg is 100 with 30 mph and no moisture at all.
    dry = special.fosberg(of(t=fahrenheit(100), rh=0, speed=30 / special.MPH))
    assert dry[0] == pytest.approx(100, abs=1)


def test_flight_categories():
    """The worse of both counts, and the ceiling is taken from the ground."""

    def category(miles, feet, terrain=0.0):
        return special.flight_category(
            of(
                visibility=miles * special.MILE,
                ceiling_msl=feet / special.FEET + terrain,
                terrain=terrain,
            )
        )[0]

    assert [category(10, 5000), category(4, 5000), category(10, 2000)] == [0, 1, 1]
    assert [category(2, 5000), category(10, 700), category(0.5, 5000)] == [2, 2, 3]
    assert category(10, 400, terrain=2000.0) == 3
    a = of(visibility=20_000, ceiling=1)
    a["ceiling"][0] = np.ma.masked
    assert special.flight_category(a)[0] == 0, "no clouds"


def test_red_flag_limits():
    """The thresholds can be changed, and are in the title."""
    item = {"special": "red_flag"}
    a = of(t=300, rh=18, speed=22 / special.MPH)
    assert special.make(item, a)[0] == 0
    item["limits"] = {"humidity": 20, "wind": 20}
    assert special.make(item, a)[0] == 3
    assert special.make(item, a | of(rh=30))[0] == 2
    assert special.make(item, a | of(speed=1))[0] == 1
    assert special.make(item, a | of(speed=31 / special.MPH))[0] == 4
    assert special.title(item).endswith("humidity ≤ 20 %, wind ≥ 20 mph")


def test_precipitation_type():
    """Both ways to tell the type give the same numbers."""
    ptype = np.ma.array([0.0, 1, 3, 5, 7, 8])
    assert special.precipitation_type({"ptype": ptype}).tolist() == [0, 1, 4, 2, 5, 3]
    rate = np.ma.array([0, 0.05, 1, 1, 1, 1]) / 3600
    wet = special.precipitation_type({"ptype": ptype, "rate": rate})
    assert wet.tolist() == [0, 0, 4, 2, 5, 3]
    flags = {
        "rain": np.ma.array([0.0, 1, 0, 1]),
        "snow": np.ma.array([0.0, 0, 0, 1]),
        "ice": np.ma.array([0.0, 0, 0, 0]),
        "glaze": np.ma.array([0.0, 0, 1, 0]),
    }
    assert special.precipitation_type(flags).tolist() == [0, 1, 4, 5]


def test_steps_keep_missing_values():
    """A place without a value is not in any category."""
    values = np.ma.masked_invalid([5.0, 10, 25, np.nan])
    assert special.steps(values, [10, 20]).tolist() == [0, 1, 2, None]


def field(variable, level, time="6 hour fcst", extra=""):
    """Return a field as in an inventory."""
    return {
        "column": "grib_message",
        "value": f"{variable}{level}{time}{extra}",
        "variable": variable,
        "level": level,
        "time": time,
        "extra": extra,
    }


def test_what_a_file_can_show():
    """A plot is offered if all of its fields are there, of the same time and member."""

    def kinds(*fields):
        return [item["special"] for item in special.available(list(fields))]

    t, rh = field("TMP", "2 m above ground"), field("RH", "2 m above ground")
    u, v = field("UGRD", "10 m above ground"), field("VGRD", "10 m above ground")
    assert kinds(t) == ["freezing"]
    assert {"red_flag", "heat_index", "wind_chill"} <= set(kinds(t, rh, u, v))
    assert "red_flag" not in kinds(t, rh | {"extra": "ENS=+1"}, u, v)
    assert "red_flag" not in kinds(t, rh | {"time": "9 hour fcst"}, u, v)
    assert kinds(field("TMP", "2 m above ground", extra="ens std dev")) == []
    assert kinds(field("TMP", "500 mb")) == []
    # Names of ECMWF and of Canada.
    assert "red_flag" in kinds(
        *(field(n, "surface") for n in ("2t", "2d", "10u", "10v"))
    )
    levels = {"AirTemp": 2, "RelativeHumidity": 2, "WindU": 10, "WindV": 10}
    canada = [field(n, f"{m} m above ground", "") for n, m in levels.items()]
    assert "red_flag" in kinds(*canada)
    # The maximum of the last hour belongs to the time at its end.
    up = "5000-2000 m above ground"
    highest = [field("MXUPHL", up, f"{h}-{h + 1} hour max fcst") for h in (4, 5)]
    (plot,) = [
        item
        for item in special.available([t, *highest])
        if item["special"] == "rotation"
    ]
    assert plot["value"] == [highest[1]["value"]]


@pytest.mark.parametrize("key", special.SPECIALS)
def test_every_plot_can_be_drawn(key):
    """Each has as many colors as steps, a figure and values for the page."""
    recipe = special.SPECIALS[key]
    if not recipe.smooth:
        count = len(recipe.names) or len(recipe.bounds) - 1
        assert len(recipe.colors) == count
    sample = {
        "t": 290,
        "td": 285,
        "rh": 30,
        "p": 9e4,
        "cape": 1500,
        "srh1": 200,
        "visibility": 3000,
        "terrain": 100,
        "ceiling_msl": 400,
        "water": 35,
        "freezing_level": 2500,
        "helicity": 90,
        "rain": 1,
        "snow": 0,
        "ice": 0,
        "glaze": 0,
        "z700": 3000,
        "z500": 5500,
    }
    names = [
        n for need in recipe.needs for n in special.CHOICES.get(need, [(need,)])[0]
    ]
    names = ["ceiling_msl", "terrain", *names] if "ceiling" in names else names
    names = [name for name in dict.fromkeys(names) if name != "ceiling"]
    box = (-100.0, -90.0, 30.0, 40.0)
    parts = [
        maps.Layer(
            np.ma.array(np.full((20, 20), sample.get(name, 15), "float32")),
            *(box, maps.PLATE, ""),
        )
        for name in names
    ]
    item = {"special": key, "inputs": names, "variable": recipe.label}
    item["level"] = "850 mb" if recipe.levels else ""
    one, look = maps.prepare(maps.special_layer(item, parts), item)
    assert one.units in maps.PAINTS[look.cmap].bounds
    assert maps.interactive(one, look)["cmap"] == f"special.{key}"
    assert maps.figure(one, look, special.title(item), dpi=40)["image"]


def test_freezing_is_where_the_color_changes():
    """Blue below 0 °C and gray above, also in °F."""
    about = {"special": "freezing", "variable": "Freezing temperature"}
    values = np.ma.array(np.linspace(-20, 20, 100, dtype="float32").reshape(10, 10))
    one = maps.Layer(values, (0.0, 10.0, 0.0, 10.0), maps.PLATE, "°C")
    for unit, zero in (("°C", 0), ("°F", 32)):
        shown, look = maps.prepare(one, about, {"temperature": unit})
        norm = maps.normalize(shown.values, look, look.cmap, unit)
        cold, warm = (maps.color_map(look.cmap)(norm(zero + d)) for d in (-0.6, 0.6))
        assert cold[2] - cold[0] > 0.3
        assert abs(warm[2] - warm[0]) < 0.01


def test_specials_are_not_in_the_menu_of_color_maps():
    """The page finds their colors, but not among those of Herbie Paint."""
    kinds = maps.color_maps()["kinds"]
    assert "special.freezing" in kinds["Specialized"]
    assert not any(name.startswith("special.") for name in kinds["Herbie Paint"])


def test_different_grids_are_refused():
    """Values of different grids do not belong together."""
    one = maps.Layer(np.ma.zeros((5, 5)), (0.0, 5.0, 0.0, 5.0), maps.PLATE, "")
    other = maps.Layer(np.ma.zeros((9, 9)), (0.0, 5.0, 0.0, 5.0), maps.PLATE, "")
    item = {"special": "wet_bulb", "inputs": ["t", "rh"]}
    with pytest.raises(ValueError, match="different grids"):
        maps.special_layer(item, [one, other])
    assert server.Layers.LIMIT > max(len(s.needs) for s in special.SPECIALS.values())


def test_moist_air_in_inches():
    """The steps move with the units, so that the same places have a color."""
    about = {"special": "moist", "variable": "Moist air"}
    values = np.ma.array(np.full((5, 5), 35, "float32"))
    one = maps.Layer(values, (0.0, 5.0, 0.0, 5.0), maps.PLATE, "mm")
    shown, look = maps.prepare(one, about, {"water": "in"})
    assert shown.units == "in"
    assert shown.values.mean() == pytest.approx(35 / 25.4)
    assert look.hide_below == pytest.approx(20 / 25.4)


def test_moist_air():
    """Examples that MetPy gives too, and all kinds of humidity give the same."""
    from metpy.calc import equivalent_potential_temperature
    from metpy.units import units

    a = of(tl=293.15, tdl=291.15) | {"level": 850.0}
    right = equivalent_potential_temperature(
        850 * units.hPa, 293.15 * units.K, 291.15 * units.K
    )
    assert special.theta_e(a)[0] == pytest.approx(right.magnitude, abs=0.5)
    e = special.vapor_at(a, "l", 850)
    rh = 100 * e / special.vapor(np.ma.array([20.0]))
    q = 0.622 * e / (850 - 0.378 * e)
    for other in (of(rhl=rh[0]), of(ql=q[0])):
        assert special.vapor_at(of(tl=293.15) | other, "l", 850) == pytest.approx(e)


def test_indices_of_layers():
    """Worked by hand from the definitions."""
    a = of(t850=290.15, td850=285.15, t700=278.15, td700=275.15, t500=258.15)
    assert special.k_index(a)[0] == pytest.approx(32 + 12 - 3)
    assert special.total_totals(a)[0] == pytest.approx(17 + 12 + 30)
    assert special.lapse_rate(a | of(z700=3000, z500=5500))[0] == pytest.approx(8)
    assert special.cloud_base(of(t=293.15, td=283.15))[0] == pytest.approx(1250, abs=5)


def test_turning_earth():
    """Air that turns with a sphere has a vorticity that is known, on any grid."""
    import cartopy.crs as ccrs

    omega = 1e-5
    lambert = ccrs.LambertConformal(-97.5, 38.5, standard_parallels=(38.5, 38.5))
    for crs, box, shape in (
        (maps.PLATE, (-130.0, -60.0, 20.0, 70.0), (100, 140)),
        (lambert, (-2.5e6, 2.5e6, -1.5e6, 1.5e6), (120, 200)),
    ):
        grid = maps.grid_of(crs, box, shape)
        east = omega * 6.371e6 * np.cos(np.radians(grid.lat))
        layer = maps.Layer(np.ma.array(east), box, crs)
        calm = maps.Layer(np.ma.zeros(shape), box, crs)
        # The wind is relative to north, so it has to be turned to the grid.
        u, v = maps.along_grid(layer, calm)
        inner = (slice(3, -3), slice(3, -3))
        curl = grid.curl(u, v)[inner]
        right = 2 * omega * np.sin(np.radians(grid.lat))[inner]
        assert np.abs(curl - right).max() < 0.02 * 2 * omega
        # It does not stretch, so it makes no front.
        assert np.abs(grid.divergence(u, v)[inner]).max() < 0.02 * omega
        theta = np.ma.array(300 - 0.5 * grid.lat)
        front = special.fronts(theta, u, v, grid)[inner]
        assert np.abs(front).max() < 0.02


def test_front():
    """Wind that flows together makes a front as fast as the formula says."""
    box, shape = (-5.0, 5.0, -5.0, 5.0), (101, 101)
    grid = maps.grid_of(maps.PLATE, box, shape)
    y = grid.lat * 111_195
    theta, v = np.ma.array(300 - y * 1e-5), np.ma.array(-1e-5 * y)
    found = special.fronts(theta, np.ma.zeros(shape), v, grid)
    # 1 K in 100 km, which gets steeper by 1e-5 each second.
    assert found[50, 50] == pytest.approx(1e-5 * 10_800, rel=0.01)
    a = {"tl": theta, "ul": np.ma.zeros(shape), "vl": np.ma.zeros(shape) + 10}
    warmer = special.temperature_advection(a | {"grid": grid})
    assert warmer[50, 50] == pytest.approx(10 * 1e-5 * 3600, rel=0.01)


def test_plots_on_levels():
    """There is one plot for each level that the file has."""
    fields = [
        field(name, f"{level} mb")
        for name in ("TMP", "UGRD", "VGRD")
        for level in (850, 700)
    ]
    found = [i for i in special.available(fields) if i["special"] == "frontogenesis"]
    assert [item["level"] for item in found] == ["850 mb", "700 mb"]
    assert all(item["spatial"] for item in found)
    assert [part["level"] for part in found[1]["parts"]] == ["700 mb"] * 3
    assert server.same_field(found, found[1])["level"] == "700 mb"


def test_vapor_transport():
    """The same air on all levels gives the known sum, less what is below the ground."""
    levels = (1000, 925, 850, 700, 500, 300)
    air = {
        f"{k}{p}": v for p in levels for k, v in (("q", 0.005), ("u", 12), ("v", 16))
    }
    whole = 0.005 * 20 * 700e2 / 9.80665
    found = special.vapor_transport(of(p=101325, **air))[0]
    assert found == pytest.approx(whole, rel=1e-3)
    high = special.vapor_transport(of(p=80000, **air))[0]
    assert high == pytest.approx(whole * 5 / 7, rel=1e-3)
