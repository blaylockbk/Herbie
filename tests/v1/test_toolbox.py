"""Maps, wind, pressure and units."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import xarray as xr

pytest.importorskip("cartopy", reason="the toolbox needs the [extras]")

from herbie.toolbox import pressure, units, wind

# ── Wind ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("u", "v", "speed", "direction"),
    [(0, -5, 5, 0), (-5, 0, 5, 90), (0, 5, 5, 180), (5, 0, 5, 270), (3, 4, 5, 216.87)],
)
def test_components_and_direction(u, v, speed, direction):
    """There and back; the direction is where the wind comes from."""
    assert wind.uv_to_spddir(np.float64(u), np.float64(v)) == pytest.approx(
        (speed, direction)
    )
    assert wind.spddir_to_uv(speed, direction) == pytest.approx((u, v), abs=1e-2)


def test_many_winds_at_once():
    """Lists and arrays; calm air has no direction."""
    speed, direction = wind.uv_to_spddir([0, 0], [-5, 0])
    assert speed.tolist() == [5, 0]
    np.testing.assert_array_equal(direction, [0, np.nan])
    calm, nowhere = wind.uv_to_spddir(0, 0)
    assert calm == 0
    assert np.isnan(nowhere)
    u, v = wind.spddir_to_uv([5, 5], [0, 90])
    np.testing.assert_allclose((u, v), [[0, -5], [-5, 0]], atol=1e-9)


def test_mean_direction():
    """350 and 20 degrees have the mean 5, not 185."""
    directions = np.array([350, 20])
    assert wind.mean_wind_direction(np.array([5, 5]), directions) == pytest.approx(5)
    strong = np.array([1, 50])
    assert wind.mean_wind_direction(strong, directions) > 19
    mean = wind.mean_wind_direction(strong, directions, from_unit_vector=True)
    assert mean == pytest.approx(5)


def test_angles():
    """Between directions and between vectors."""
    assert wind.angle_diff(350, 10) == 20
    assert wind.angle_diff(10, 350) == -20
    assert wind.angle_diff(10, 350, signed=False) == 20
    assert wind.angle_between(0, 10, 30, 30) == 45
    assert wind.angle_between(1, 0, 0, 1) == 90
    assert wind.unit_vector(3, 4) == pytest.approx((0.6, 0.8))


@pytest.mark.parametrize(("res", "count"), [("l", 5), (45, 9), ("h", 17)])
def test_labels_of_directions(res, count):
    """For an axis from north to north."""
    degrees, labels = wind.wind_degree_labels(res)
    assert len(degrees) == len(labels) == count
    assert dict(zip(labels, degrees, strict=True))["E"] == 90


def test_wind_at_another_height():
    """The power law, with exponents for land and water."""
    assert wind.wind_profile_power_law(10, 80, 80) == 10
    land = wind.wind_profile_power_law(10, 80, alpha="land")
    assert land == wind.wind_profile_power_law(10, 80)
    assert land < wind.wind_profile_power_law(10, 80, alpha="water") < 10


# ── Pressure and units ─────────────────────────────────────────────────────


def test_pressure():
    """Compared with values from tables."""
    assert pressure.alt_to_pres(1013.25, 0) == pytest.approx(1013.25, rel=1e-4)
    # The standard atmosphere has 898.7 hPa at 1000 m.
    assert pressure.alt_to_pres(1013.25, 1000) == pytest.approx(898.7, abs=0.5)
    back = pressure.pres_to_alt(pressure.alt_to_pres(1020, 1288), 1288)
    assert back == pytest.approx(1020, abs=1)


def test_humidity(capsys):
    """Water at 20 degrees has a vapor pressure of 23.39 hPa, and ice at -10 has 2.6."""
    assert pressure.saturation_vapor_pressure(20) == pytest.approx(23.39, abs=0.05)
    assert pressure.saturation_vapor_pressure_NEW(20) == pytest.approx(23.39, abs=0.05)
    assert pressure.saturation_vapor_pressure_NEW(-10) == pytest.approx(2.6, abs=0.01)
    assert pressure.vapor_pressure_deficit(20, 100) == 0
    assert pressure.vapor_pressure_deficit(20, 50) == pytest.approx(11.7, abs=0.05)


@pytest.mark.parametrize(
    ("convert", "given", "expected"),
    [
        (units.K_to_C, 273.15, 0),
        (units.K_to_F, 373.15, 212),
        (units.C_to_K, 0, 273.15),
        (units.C_to_F, -40, -40),
        (units.F_to_C, 32, 0),
        (units.ms_to_mph, 10, 22.369),
        (units.mm_to_inches, 25.4, 1),
        (units.Pa_to_hPa, 101325, 1013.25),
    ],
)
def test_units(convert, given, expected):
    """Known pairs of values."""
    assert convert(given) == pytest.approx(expected, rel=1e-3)


# ── Maps ───────────────────────────────────────────────────────────────────


@pytest.fixture
def maps():
    """Return the toolbox, and close all figures afterwards."""
    import matplotlib as mpl

    mpl.use("agg")
    import matplotlib.pyplot as plt

    from herbie import toolbox

    yield toolbox
    plt.close("all")


def test_features_of_a_map(maps):
    """The methods can be written one after the other. Nothing is drawn here."""
    ax = maps.EasyMap("50m", theme="dark", figsize=[4, 3], dpi=50).ax
    before = len(ax.get_children())
    made = ax.EasyMap.STATES().BORDERS().COUNTIES().OCEAN().LAND().RIVERS().LAKES()
    assert made.ax is ax
    assert len(ax.get_children()) >= before + 7
    assert ax.figure.get_size_inches().tolist() == [4, 3]


@pytest.mark.parametrize("facecolor", ["land", "land1", "water", "#123456"])
def test_colors_of_a_map(maps, facecolor):
    """By their name in the theme, or any other color."""
    import matplotlib as mpl

    easy = maps.EasyMap(theme="grey", add_coastlines=False, facecolor=facecolor)
    expected = getattr(easy, facecolor, facecolor)
    assert easy.ax.get_facecolor() == mpl.colors.to_rgba(expected)


def test_extent_of_a_map(maps):
    """It can be moved, made larger, and copied."""
    ax = maps.EasyMap(add_coastlines=False).ax
    assert ax.center_extent(lon=-110, lat=40, pad=5) == pytest.approx(
        (-115, -105, 35, 45)
    )
    assert ax.center_extent(lon=-110, lat=40) == pytest.approx((-115, -105, 35, 45))
    assert ax.adjust_extent(pad={"top": 2, "default": 1}) == pytest.approx(
        (-116, -104, 34, 47)
    )
    assert ax.adjust_extent(fraction=0.5) == pytest.approx((-122, -98, 28, 53))
    other = maps.EasyMap(fignum=2, add_coastlines=False).ax
    assert other.copy_extent(ax) == pytest.approx((-122, -98, 28, 53))


@pytest.mark.parametrize("method", ["fill", "cutout", "border"])
def test_the_domain_on_a_map(maps, method):
    """From a dataset, or from arrays of longitudes and latitudes."""
    lon, lat = np.meshgrid(np.arange(-110.0, -99), np.arange(35.0, 41))
    grid = xr.Dataset(
        coords={"longitude": (("y", "x"), lon), "latitude": (("y", "x"), lat)}
    )
    easy = maps.EasyMap(add_coastlines=False).DOMAIN(grid, method=method, text="x")
    assert easy.domain_polygon_latlon.bounds == (-110, 35, -100, 40)
    assert easy.DOMAIN(lon, lat, method=method).domain_polygon.area == 50
    with pytest.raises(ValueError, match="Review your input"):
        easy.DOMAIN("a text")


def test_a_small_globe_and_a_scale(maps):
    """Inside of the map."""
    from herbie.toolbox.cartopy_scalebar import scale_bar

    easy = maps.EasyMap(add_coastlines=False)
    easy.ax.set_extent([-120, -100, 30, 45])
    for kind in ("area", "point"):
        assert easy.INSET_GLOBE(kind=kind) in easy.ax.child_axes
    with pytest.raises(ValueError, match="`kind`"):
        easy.INSET_GLOBE(kind="x")
    with pytest.warns(UserWarning, match="set_extent"):
        scale_bar(easy.ax, (0.1, 0.1), 500)
    assert easy.ax.texts[-1].get_text() == "500 km"
    # 500 km are 5.2 of 20 degrees on the parallel at the bottom of the map.
    x, _ = easy.ax.lines[-1].get_data()
    assert x[1] - x[0] == pytest.approx(
        500 / 111.2 / np.cos(np.deg2rad(31.5)) / 20, rel=0.05
    )


def test_only_maps_are_accepted(maps):
    """Other axes have no projection."""
    import matplotlib.pyplot as plt

    _, ax = plt.subplots()
    with pytest.raises(TypeError, match="not a cartopy axes"):
        maps.EasyMap(ax=ax)
    # A new map replaces the axes that were open.
    assert maps.EasyMap(add_coastlines=False).ax is not ax


def test_borders_of_states(maps, web):
    """They are downloaded, and are a polygon."""
    from herbie.toolbox.cartopy_tools import state_polygon

    folder = "https://raw.githubusercontent.com/johan/world.geo.json/master/countries/"
    square = [[[-114, 37], [-109, 37], [-109, 42], [-114, 42], [-114, 37]]]
    text = '{"features": [{"geometry": {"type": "Polygon", "coordinates": %s}}]}'
    for name in ("USA/UT", "USA/UT/Weber", "CAN"):
        web[f"{folder}{name}.geo.json"] = text % square
    assert state_polygon("ut").area == 25
    assert state_polygon("UT", county="Weber").area == 25
    assert state_polygon(country="can").area == 25
    ax = maps.EasyMap(add_coastlines=False).ax
    extent = ax.center_extent(state="UT", pad=1)
    assert extent == pytest.approx((-112.5, -110.5, 38.5, 40.5))


@pytest.fixture
def scatterplot(maps, monkeypatch):
    """Return the method, and what it gives to seaborn, which is not needed here."""
    given = {}

    def from_native(data):
        if isinstance(data, dict):
            raise TypeError("Unsupported dataframe type")
        return SimpleNamespace(to_pandas=lambda: data)

    seaborn = SimpleNamespace(scatterplot=lambda **k: given.update(k) or k["ax"])
    narwhals = SimpleNamespace(from_native=from_native)
    monkeypatch.setitem(sys.modules, "seaborn", seaborn)
    monkeypatch.setitem(sys.modules, "narwhals", narwhals)
    ax = maps.EasyMap(add_coastlines=False).ax
    return ax.scatterplot, given


def test_scatterplot(maps, scatterplot):
    """Of any table; the coordinates have the usual names unless others are given."""
    plot, given = scatterplot
    table = pd.DataFrame({"longitude": [-110], "latitude": [40], "type": ["A"]})
    ax = plot(table, hue="type")
    assert given.pop("data") is table
    assert given == {
        "x": "longitude",
        "y": "latitude",
        "hue": "type",
        "transform": maps.pc,
        "ax": ax,
    }
    plot(table, x="lon", y="lat")
    assert (given["x"], given["y"]) == ("lon", "lat")
    with pytest.raises(TypeError, match="Unsupported dataframe type"):
        plot({"longitude": [-110]})
