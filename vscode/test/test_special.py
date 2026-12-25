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
