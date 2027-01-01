"""Test python/maps.py with small files that are made here."""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import eccodes
import maps

from herbie import paint
from herbie.v2._xarray import _CFGRIB_READ_KEYS

ROWS, COLUMNS = 6, 9
# West to east 0, 1, 2, … and south to north 0, 100, 200, …
FIELD = 100.0 * np.arange(ROWS)[:, None] + np.arange(COLUMNS)

GRIDS = {
    "regular_ll": {
        "iDirectionIncrementInDegrees": 1,
        "jDirectionIncrementInDegrees": 1,
    },
    "lambert": {
        "LaDInDegrees": 38.5,
        "LoVInDegrees": 262.5,
        "Latin1InDegrees": 38.5,
        "Latin2InDegrees": 38.5,
        "DxInMetres": 50_000,
        "DyInMetres": 50_000,
    },
    "mercator": {"LaDInDegrees": 20, "DiInMetres": 50_000, "DjInMetres": 50_000},
    "polar_stereographic": {
        "orientationOfTheGridInDegrees": 262.5,
        "LaDInDegrees": 60,
        "DxInMetres": 50_000,
        "DyInMetres": 50_000,
    },
}
CRS = {
    "lambert": {
        "GRIB_LoVInDegrees": 262.5,
        "GRIB_LaDInDegrees": 38.5,
        "GRIB_Latin1InDegrees": 38.5,
        "GRIB_Latin2InDegrees": 38.5,
    },
    "mercator": {"GRIB_LaDInDegrees": 20},
    "polar_stereographic": {"GRIB_orientationOfTheGridInDegrees": 262.5},
    "regular_ll": {},
}


def corner(kind: str, east: bool, north: bool) -> tuple[float, float]:
    """Return latitude and longitude of a corner of the grid."""
    if kind == "regular_ll":
        return 30.0 + north * (ROWS - 1), 250.0 + east * (COLUMNS - 1)
    crs = maps.projection({"GRIB_gridType": kind, **CRS[kind]}, south=False)
    x, y = crs.transform_point(250, 35, maps.PLATE)
    cell = 50_000.0
    if kind == "polar_stereographic":
        # Lengths are true at 60°N in the file, and at the pole on this map.
        cell *= 2 / (1 + np.sin(np.radians(60)))
    x, y = x + east * cell * (COLUMNS - 1), y + north * cell * (ROWS - 1)
    lon, lat = maps.PLATE.transform_point(x, y, crs)
    return lat, lon % 360


@pytest.mark.parametrize("kind", GRIDS)
@pytest.mark.parametrize("mode", range(16))
def test_scan_order(kind, mode, tmp_path):
    """The map is the same in whichever order the file has its points."""
    import xarray as xr

    from_east, from_south, by_column, alternate = (
        bool(mode & bit) for bit in (8, 4, 2, 1)
    )
    values = FIELD if from_south else FIELD[::-1]
    values = values[:, ::-1] if from_east else values
    values = values.T if by_column else values
    if alternate:
        values = values.copy()
        values[1::2] = values[1::2, ::-1]
    lat, lon = corner(kind, from_east, not from_south)

    message = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    keys = {
        "gridType": kind,
        "Ni" if kind in ("regular_ll", "mercator") else "Nx": COLUMNS,
        "Nj" if kind in ("regular_ll", "mercator") else "Ny": ROWS,
        "latitudeOfFirstGridPointInDegrees": lat,
        "longitudeOfFirstGridPointInDegrees": lon,
        "iScansNegatively": int(from_east),
        "jScansPositively": int(from_south),
        "jPointsAreConsecutive": int(by_column),
        "alternativeRowScanning": int(alternate),
        **GRIDS[kind],
    }
    if kind in ("regular_ll", "mercator"):
        lat, lon = corner(kind, not from_east, from_south)
        keys["latitudeOfLastGridPointInDegrees"] = lat
        keys["longitudeOfLastGridPointInDegrees"] = lon
    if kind == "regular_ll":
        del keys["gridType"]  # The sample is one, and setting it again breaks it.
    for key, value in keys.items():
        # A whole number would be taken as millionths of a degree.
        value = float(value) if key.endswith("InDegrees") else value
        eccodes.codes_set(message, key, value)
    eccodes.codes_set(message, "bitsPerValue", 16)
    eccodes.codes_set_values(message, values.ravel())
    path = tmp_path / "scan.grib2"
    with path.open("wb") as file:
        eccodes.codes_write(message, file)
    eccodes.codes_release(message)

    read_keys = [*_CFGRIB_READ_KEYS, *maps.READ_KEYS]
    data = xr.open_dataset(
        path, engine="cfgrib", backend_kwargs={"indexpath": "", "read_keys": read_keys}
    )
    one = maps.layer(next(iter(data.data_vars.values())))
    assert not one.regridded
    np.testing.assert_allclose(one.values.filled(np.nan), FIELD, atol=0.02)
    # The southwestern point is where it should be.
    lat, lon = corner(kind, east=False, north=False)
    x, y = one.crs.transform_point(lon, lat, maps.PLATE)
    west, south = (centers[0] for centers in one.coordinates())
    assert abs(west - x) < 0.01 * one.cell and abs(south - y) < 0.01 * one.cell


def fields(*names):
    """Return rows as Herbie lists them, all at one level."""
    same = {"column": "grib_message", "level": "500 mb", "time": "", "extra": ""}
    return [
        same | {"value": i, "variable": name, "name": "", "units": ""}
        for i, name in enumerate(names)
    ]


def test_wind_is_added_for_each_pair():
    """Speed and direction need both parts, and are not added twice."""
    import server

    names = [field["variable"] for field in server.with_wind(fields("UGRD", "VGRD"))]
    assert names == ["UGRD", "Wind speed", "Wind direction", "VGRD"]
    assert len(server.with_wind(fields("UGRD", "TMP"))) == 2
    assert len(server.with_wind(fields("UGRD", "VGRD", "WIND", "WDIR"))) == 4
    other = fields("UGRD", "VGRD")
    other[1]["level"] = "700 mb"
    assert len(server.with_wind(other)) == 2


def wind(crs, u, v, relative):
    """Return both parts of the same wind everywhere."""
    box = (-2e6, 2e6, -1e6, 1e6)
    attrs = {"GRIB_uvRelativeToGrid": relative}
    return [
        maps.Layer(np.ma.array(np.full((5, 9), part, "float32")), box, crs, "", attrs)
        for part in (u, v)
    ]


def test_wind_direction():
    """The direction is where the wind comes from, relative to true north."""
    keys = {"GRIB_gridType": "lambert", **CRS["lambert"]}
    crs = maps.projection(keys, south=False)
    for u, v, direction in ((0, -5, 0), (-5, 0, 90), (0, 5, 180), (5, 0, 270)):
        parts = wind(crs, u, v, relative=0)
        found = maps.wind_direction(*parts).values
        np.testing.assert_allclose((found - direction + 180) % 360, 180, atol=0.01)
    np.testing.assert_allclose(maps.wind_speed(*wind(crs, 3, 4, 0)).values, 5)

    # On a Lambert grid, the angle to north grows with the distance from LoV.
    found = maps.wind_direction(*wind(crs, 5, 0, relative=1))
    lon = maps.PLATE.transform_points(crs, *np.meshgrid(*found.coordinates()))[..., 0]
    exact = 270 + np.sin(np.radians(38.5)) * (lon + 97.5)
    np.testing.assert_allclose(found.values, exact, atol=0.02)


def test_figure_of_an_area():
    """The figure tells which part of the map it shows, and where."""
    one = maps.Layer(
        np.ma.array(np.random.default_rng(0).random((40, 80))),
        (0, 80, 0, 40),
        maps.PLATE,
    )
    whole = maps.figure(one, maps.Style(), "Title")
    assert whole["whole"]
    left, right, top, bottom = whole["frame"]
    assert 0 < left < right < 1 and 0 < top < bottom < 1
    part = maps.figure(one, maps.Style(), "Title", box=(30, 10, 5, 99))
    assert part["box"] == (10, 30, 5, 40) and not part["whole"]
    with pytest.raises(ValueError, match="too small"):
        maps.figure(one, maps.Style(), "Title", box=(30, 31, 5, 6))


def flat(values, units):
    """Return a small layer."""
    values = np.ma.masked_invalid(np.asarray(values, "float32"))
    return maps.Layer(values, (-100.0, -90.0, 30.0, 40.0), maps.PLATE, units)


@pytest.mark.parametrize(
    (
        "variable",
        "name",
        "units",
        "level",
        "extra",
        "value",
        "cmap",
        "shown",
        "in_units",
    ),
    [
        ("TMP", "Temperature", "K", "2 m", "", 283.15, "nws.tmp", 10, "°C"),
        ("2t", "2 m temperature", "K", "", "", 283.15, "nws.tmp", 10, "°C"),
        ("TMP", "Temperature", "K", "10 mb", "", 203.15, "roma_r", -70, "°C"),
        # A spread is a difference, so 0 K is not -273 °C.
        ("TMP", "Temperature", "K", "2 m", "ens std dev", 2, "batlow", 2, "K"),
        (
            "TMP",
            "Temperature",
            "K",
            "2 m",
            "prob >305",
            40,
            "ncar.probability",
            40,
            "%",
        ),
        ("DPT", "Dew point temperature", "K", "2 m", "", 283.15, "nws.dpt", 10, "°C"),
        ("Humidex", "Humidex", "K", "surface", "", 30, "nws.heat_index", 30, "°C"),
        ("GUST", "Wind speed (gust)", "m s-1", "", "", 9, "nws.wind", 9, "m s-1"),
        ("UGRD", "u-component of wind", "m s-1", "", "", 9, "vik", 9, "m s-1"),
        ("APCP", "Total precipitation", "kg m-2", "", "", 5, "nws.pcp", 5, "mm"),
        ("APCP", "Total precipitation", "", "", "prob >2.54", 5, "nws.pop", 5, "%"),
        ("tp", "Total precipitation", "m", "", "", 0.005, "nws.pcp", 5, "mm"),
        (
            "PRATE",
            "Precipitation rate",
            "kg m-2 s-1",
            "",
            "",
            0.01,
            "imola_r",
            36,
            "mm h-1",
        ),
        ("PWAT", "Precipitable water", "kg m-2", "", "", 5, "davos_r", 5, "mm"),
        ("FRZR", "Freezing rain", "kg m-2", "", "", 5, "nws.pcp_ice", 5, "mm"),
        ("ASNOW", "Total snowfall", "m", "", "", 0.1, "nws.pcp_snow", 10, "cm"),
        ("WEASD", "Water equivalent of accumulated snow depth", "kg m-2")
        + ("", "", 5, "imola_r", 5, "mm"),
        ("tcc", "Total cloud cover", "(0 - 1)", "", "", 0.5, "nws.cloud", 50, "%"),
        ("RH", "Relative humidity", "%", "", "", 50, "nws.rh", 50, "%"),
        (
            "REFC",
            "Composite reflectivity",
            "dB",
            "",
            "",
            30,
            "radar.reflectivity",
            30,
            "dBZ",
        ),
        ("HTSGW", "Significant height of combined wind waves and swell", "m")
        + ("", "", 3, "nws.wave", 3, "m"),
        ("HGT", "Geopotential height", "gpm", "surface", "", 9, "land.green", 9, "gpm"),
        (
            "HGT",
            "Geopotential height",
            "gpm",
            "500 mb",
            "",
            5500,
            "batlow",
            5500,
            "gpm",
        ),
        (
            "MASSDEN",
            "Mass density",
            "concentration",
            "",
            "",
            2e-8,
            "aqi.pm25",
            20,
            "µg m-3",
        ),
        ("PRES", "Pressure", "Pa", "surface", "", 1e5, "batlow", 1000, "hPa"),
        ("DSWRF", "Downward shortwave radiation flux", "W m-2")
        + ("", "", 9, "batlow", 9, "W m-2"),
    ],
)
def test_colors_and_units(
    variable, name, units, level, extra, value, cmap, shown, in_units
):
    """Every variable gets its own colors, and units that people use."""
    about = {"variable": variable, "name": name, "level": level, "extra": extra}
    one, look = maps.prepare(flat(np.full((9, 9), value), units), about)
    assert (look.cmap, one.units) == (cmap, in_units)
    assert one.values.mean() == pytest.approx(shown, abs=1e-3, rel=1e-5)


def test_other_units():
    """The values, the limits and the steps of the colors all change."""
    snow = {"variable": "ASNOW", "name": "Total snowfall"}
    one, look = maps.prepare(flat(np.full((9, 9), 0.254), "m"), snow, {"snow": "in"})
    assert one.values.mean() == pytest.approx(10)
    assert look.hide_below == 0.1
    warm = {"variable": "TMP", "name": "Temperature"}
    one, look = maps.prepare(
        flat(np.full((9, 9), 273.15), "K"), warm, {"temperature": "°F", "snow": "in"}
    )
    assert one.values.mean() == pytest.approx(32)
    assert (one.units, look.kind) == ("°F", "temperature")


def test_steps_of_herbie_paint():
    """In American units, the steps are those of the National Weather Service."""
    paints = maps.PAINTS
    assert paints["nws.tmp"].bounds["°F"][::19] == [-65, 30, 125]
    assert paints["nws.dpt"].bounds["°F"][:3] == [-10, 0, 10]
    assert paints["nws.pcp"].bounds["in"][:4] == [0, 0.01, 0.1, 0.25]
    assert paints["nws.pcp_snow"].bounds["in"][-1] == 42
    assert paints["nws.wind"].bounds["mph"][-1] == 160
    assert paints["nws.wave"].bounds["ft"][-1] == 70
    # In others they are close to those, without long decimals.
    assert paints["nws.tmp"].bounds["°C"][::19] == [-54, -1, 52]
    assert paints["nws.tmp"].bounds["K"][::19] == [219, 272, 325]
    assert paints["nws.wind"].bounds["m s-1"][1:4] == [2, 4, 7]
    assert paints["nws.wind"].bounds["kt"][-1] == 139
    assert paints["nws.pcp"].bounds["mm"][:4] == [0, 0.25, 2.5, 6]
    for name, item in paints.items():
        maps.color_map(name + "_r")
        # A color map that knows one unit of a kind has to know all of them.
        for units in maps.UNITS.values():
            if next(iter(units)) == next(iter(item.bounds), None):
                assert set(units) <= set(item.bounds)
        for bounds in item.bounds.values():
            assert np.all(np.diff(bounds) > 0)


def test_colors_do_not_depend_on_the_unit():
    """The same wind has the same color in every unit, except close to a step."""
    speed = np.ma.arange(1, 75, 0.5)
    bounds = maps.PAINTS["nws.wind"].bounds
    steps = [
        np.digitize(speed * factor, bounds[unit])
        for unit, (factor, _) in maps.UNITS["speed"].items()
    ]
    for other in steps[1:]:
        assert np.abs(other - steps[0]).max() <= 1
        assert np.mean(other != steps[0]) < 0.2


def test_which_colors_have_steps():
    """Only uneven steps are drawn as such."""
    smooth = [name for name, item in maps.PAINTS.items() if item.smooth and item.bounds]
    assert {"nws.tmp", "nws.cloud", "radar.reflectivity"} <= set(smooth)
    assert not {"nws.dpt", "nws.pcp", "nws.wind", "nws.rh", "modis21"} & set(smooth)


def test_colors_of_uneven_steps():
    """Each step has its own color, unless the user sets the range."""
    look = maps.Style("nws.pcp")
    values = np.ma.array([[1.0, 100.0]])
    norm = maps.normalize(values, look, "nws.pcp", "mm")
    assert norm(0.3) == norm(2.4) != norm(2.6)
    assert not isinstance(
        maps.normalize(values, look, "nws.pcp", "mm", vmin=0), maps.BoundaryNorm
    )
    assert maps.normalize(values, look, "nws.tmp", "°F").vmin == -65


def test_colors_of_mostly_empty_fields():
    """Fields without rain or ice almost everywhere keep their colors."""
    values = np.zeros((40, 40))
    values[:3] = 30
    radar = {"variable": "REFC", "name": "Composite reflectivity"}
    assert maps.prepare(flat(values - 10, "dB"), radar)[1].cmap == "radar.reflectivity"
    ice = {"variable": "FRZR", "name": "Freezing rain"}
    assert maps.prepare(flat(values, "kg m-2"), ice)[1].cmap == "nws.pcp_ice"


@pytest.mark.parametrize("name", ["modis21", "usgs24", "soil16"])
def test_colors_of_categories(name):
    """Every category has the color that Herbie Paint gives it."""
    kind = {k.name: k for k in vars(paint).values() if hasattr(k, "landuse")}[name]
    numbers = np.ma.array(list(kind.landuse), dtype=float)
    norm = maps.normalize(numbers, maps.Style(name), name, name)
    shown = maps.color_map(name)(norm(numbers))
    wanted = [maps.mpl.colors.to_rgba(item["color"]) for item in kind.landuse.values()]
    assert np.allclose(shown, wanted, atol=0.01)


@pytest.fixture
def two_counties(monkeypatch):
    """Two squares with a border between them, instead of a download."""
    from shapely.geometry import box

    states = {"1": [box(-101, 39, -100, 40)], "2": [box(-100, 39, -99, 40)]}
    monkeypatch.setattr(maps, "_county_shapes", lambda: states)
    cached = (
        maps._county_borders,
        maps.united_states,
        maps.county_lines,
        maps.base_lines,
    )
    for function in cached:
        function.cache_clear()
    yield
    for function in cached:
        function.cache_clear()


def test_county_lines(two_counties):
    """They are cut at the edge of the map, and only those near it are there."""
    found = maps.county_lines(maps.PLATE, (-105.0, -99.5, 35.0, 45.0))
    points = [(x, y) for line in found for x, y in zip(line[::2], line[1::2])]
    assert {(-101, 39), (-100, 40), (-99.5, 39)} <= set(points)
    assert max(x for x, _ in points) == -99.5  # Cut at the edge of the map.
    assert maps.county_lines(maps.PLATE, (0.0, 20.0, 40.0, 60.0)) == []


def test_other_lines_fit_the_counties(two_counties, monkeypatch):
    """With counties, those of the United States have the same points."""
    from shapely.geometry import LineString

    earth = {
        # A coast near the southern edge that goes on to the west, and a border in the north.
        "coast": [LineString([(-103, 39.01), (-99, 39.01)])],
        "borders": [LineString([(-101, 40.01), (-99, 40.01)])],
        "states": [LineString([(-100.01, 39), (-100.01, 40)])],
    }
    monkeypatch.setattr(maps, "shapes", lambda name, simpler=0: earth[name])
    box = (-105.0, -95.0, 35.0, 45.0)
    assert maps.base_lines(maps.PLATE, box)["states"] == [[-100.01, 39, -100.01, 40]]
    found = maps.base_lines(maps.PLATE, box, counties=True)
    assert [sorted(line[::2]) for line in found["states"]] == [[-100, -100]]
    assert all(40 in line[1::2] for line in found["borders"])
    west, south = min(found["coast"], key=lambda line: min(line[::2]))[:2]
    assert (west, south) == (-103, 39.01)  # Outside, it is still there.
    points = {xy for one in found["coast"] for xy in zip(one[::2], one[1::2])}
    assert {(-101, 39), (-99, 39)} <= points
    assert (-99, 39.01) not in points


def test_county_lines_need_a_download(monkeypatch):
    """Without a network, the message says what is missing."""

    def fail():
        raise OSError("no network")

    maps._county_borders.cache_clear()
    monkeypatch.setattr(maps, "_county_shapes", fail)
    with pytest.raises(ValueError, match="could not be downloaded: no network"):
        maps.counties_near(maps.PLATE, (-105.0, -95.0, 35.0, 45.0))


def test_figure_of_categories():
    """Categories have names instead of numbers."""
    about = {"variable": "VGTYP", "name": "Vegetation type"}
    one, look = maps.prepare(flat(np.full((40, 40), 12), "Integer(0-13)"), about)
    result = maps.figure(one, look, "Land use", dpi=40)
    assert (result["cmap"], result["choices"]) == ("modis21", {})


def test_figure_of_a_low_map_is_complete():
    """Nothing is cut off, also if there is little space next to the map."""
    values = np.ma.array(np.full((20, 120), 3.0))
    one = maps.Layer(values, (-180.0, 180.0, -15.0, 45.0), maps.PLATE, "m")
    look = maps.Style("nws.wave")
    left, right, top, bottom = maps.figure(one, look, "Waves", dpi=40)["frame"]
    assert 0 < left < 0.05
    assert 0.95 < right < 1
    assert 0 < top < bottom < 0.8


def test_legend_of_categories(monkeypatch):
    """The legend has the full names of what is on the map, and nothing else."""
    legends = []
    draw = maps._legend

    def keep(ax, *args):
        draw(ax, *args)
        legends.append([text.get_text() for text in ax.get_legend().get_texts()])

    monkeypatch.setattr(maps, "_legend", keep)
    values = np.full((40, 40), 12)
    values[:20] = 17
    about = {"variable": "VGTYP", "name": "Vegetation type"}
    one, look = maps.prepare(flat(values, "Integer(0-13)"), about)
    maps.figure(one, look, "Land use", dpi=40)
    assert legends == [["Croplands", "Water"]]


def test_legend_spans_the_map():
    """A long legend uses the whole width of the map, and all of it is there."""
    about = {"variable": "VGTYP", "name": "Vegetation type"}
    numbers = np.tile(np.arange(40) % 21 + 1, (40, 1))
    one, look = maps.prepare(flat(numbers, "Integer(0-13)"), about)
    left, right, _, bottom = maps.figure(one, look, "Land use", dpi=40)["frame"]
    assert left < 0.05
    assert right > 0.95
    assert bottom < 0.95


def test_colors_of_satellites():
    """Water vapor has its own, and they are those of MetPy with cold clouds at the left."""
    from metpy.plots import colortables

    for variable, cmap in (
        *(("SBT123", "WVCIMSS_r"), ("SBTA168", "WVCIMSS_r"), ("SBTA1610", "WVCIMSS_r")),
        *(("SBT124", "ir_rgbv_r"), ("SBTA1613", "ir_rgbv_r")),
    ):
        about = {"variable": variable, "name": "Simulated brightness temperature"}
        one, look = maps.prepare(flat(np.full((9, 9), 250.0), "K"), about)
        assert (look.cmap, one.units) == (cmap, "°C")
        assert look.limits
    for name in maps.SATELLITE:
        at = np.linspace(0, 1, 50)
        wanted = colortables.get_colortable(f"{name}_r")(at)
        assert np.allclose(maps.color_map(f"{name}_r")(at), wanted)


def test_the_page_has_all_colors_that_are_suggested():
    """The page cannot show a color map that is not in its table."""
    import section

    values = np.ma.masked_invalid(np.array([[280, 290], [285, 281]], "float32"))
    one = maps.Layer(values, (0, 2, 0, 2), maps.PLATE, "K", {})
    before = maps.replace(one, values=values - values.mean())
    names = {name for others in maps.SUGGESTED.values() for name in others}
    names |= set(maps.SUGGESTED)
    for variable in ("TMP", "RH"):  # These have opposite colors.
        about = {"variable": variable, "name": "", "level": "", "time": ""}
        _, look = maps.change(one, before, about, None)
        names |= {look.cmap, *look.others}
    for look in vars(section).values():
        if isinstance(look, maps.Style):
            names |= {look.cmap, *look.others}
    there = {name for kind in maps.color_maps()["kinds"].values() for name in kind}
    assert {name.removesuffix("_r") for name in names} <= there


def test_both_sides_of_a_difference_can_be_told_apart():
    """The ends are blue and red, and not nearly black."""
    low, high = (maps.color_map("coolwarm")(at)[:3] for at in (0.0, 1.0))
    assert low[2] - low[0] > 0.4
    assert high[0] - high[2] > 0.4


def test_suggested_colors():
    """All color maps that are suggested exist, and the page has their colors."""
    known = {n for names in maps.color_maps()["kinds"].values() for n in names}
    for usual, others in maps.SUGGESTED.items():
        assert {n.removesuffix("_r") for n in (usual, *others)} <= known
        assert usual not in others
        for name in others:
            maps.color_map(name)
    radar = {"variable": "REFC", "name": "Composite reflectivity"}
    look = maps.prepare(flat(np.full((9, 9), 30), "dB"), radar)[1]
    assert look.others[0] == "ChaseSpectral"


LAMBERT = maps.ccrs.LambertConformal(central_longitude=-97.5, central_latitude=38.5)


@pytest.mark.parametrize("to_grid", [0, 1])
@pytest.mark.parametrize("crs", [maps.PLATE, LAMBERT], ids=["plate", "lambert"])
def test_direction_of_barbs(crs, to_grid):
    """Barbs on a map have the direction that is right on that map."""
    box = (-120.0, -110.0, 40.0, 50.0) if crs == maps.PLATE else (-2e6, -1e6, 3e5, 1e6)
    attrs = {"GRIB_uvRelativeToGrid": to_grid}
    u, v = (
        maps.Layer(np.ma.array(np.full((30, 30), s)), box, crs, "m s-1", attrs)
        for s in (0.0, 10.0)
    )
    x, y = np.array([(box[0] + box[1]) / 2]), np.array([(box[2] + box[3]) / 2])
    right, up, _ = maps.wind_at(u, v, x, y, crs)
    assert np.hypot(right, up) == pytest.approx(19.438, abs=0.01)
    # To the north, or up on the map. West of the middle, north is to the right.
    a = maps.PLATE.transform_point(x[0], y[0], crs)
    b = crs.transform_point(a[0], a[1] + 0.1, maps.PLATE)
    north = np.arctan2(b[0] - x[0], b[1] - y[0])
    wanted = 0 if to_grid else north
    assert np.arctan2(right, up)[0] == pytest.approx(wanted, abs=0.002)
    # The same wind on the other kind of map.
    other = LAMBERT if crs == maps.PLATE else maps.PLATE
    c = other.transform_point(a[0], a[1], maps.PLATE)
    d = other.transform_point(a[0], a[1] + 0.1, maps.PLATE)
    right, up, _ = maps.wind_at(u, v, np.array([c[0]]), np.array([c[1]]), other)
    turned = np.arctan2(d[0] - c[0], d[1] - c[1]) - (north if to_grid else 0)
    assert np.arctan2(right, up)[0] == pytest.approx(turned, abs=0.002)


def test_levels_for_barbs():
    """Every level with both parts of the wind is offered once."""
    import server

    row = {"time": "", "extra": "", "column": "grib_message", "value": 1}
    fields = [
        {**row, "variable": "UGRD", "level": "500 mb"},
        {**row, "variable": "VGRD", "level": "500 mb"},
        {**row, "variable": "UGRD", "level": "10 m"},
        {**row, "variable": "10u", "level": "surface"},
        {**row, "variable": "10v", "level": "surface"},
    ]
    levels = [item["level"] for item in server.wind_levels(fields)]
    assert levels == ["500 mb", "10 m above ground"]


def test_figure_with_barbs():
    """Barbs do not change the area of the figure."""
    one = flat(np.random.default_rng(0).random((40, 40)) * 20, "m s-1")
    wind = maps.Barbs(one, one, "10 m", 5, 0.5)
    box = (-98.0, -94.0, 33.0, 37.0)
    look = maps.Style("cmo.speed")
    plain = maps.figure(one, look, "Wind", box=box, dpi=40)
    result = maps.figure(one, look, "Wind", box=box, wind=wind, dpi=40)
    assert result["box"] == plain["box"]
    assert result["image"] != plain["image"]


@pytest.mark.parametrize(
    "crs", [maps.PLATE, maps.ccrs.LambertConformal(-97.5, 38.5)], ids=["global", "US"]
)
def test_land_and_lakes(crs):
    """Kansas is land, the Atlantic is not, and Lake Michigan is a lake."""
    from shapely.geometry import Point

    box = (-180.0, 180.0, -90.0, 90.0) if crs == maps.PLATE else (-3e6, 3e6, -2e6, 2e6)
    areas = maps.land(crs, box)

    def inside(name, lon, lat):
        point = Point(crs.transform_point(lon, lat, maps.PLATE))
        return any(area.contains(point) for area in areas[name])

    assert inside("land", -98, 38)
    assert not inside("land", -70, 35)
    assert inside("lakes", -87, 43.5)
    assert not inside("lakes", -98, 38)


def test_figure_with_land(monkeypatch):
    """Land is only drawn where low values are hidden."""
    asked = []
    monkeypatch.setattr(
        maps, "land", lambda *_: asked.append(1) or {"land": [], "lakes": []}
    )
    values = np.ma.array(np.zeros((40, 40)))
    one = maps.Layer(values, (-110.0, -70.0, 20.0, 60.0), maps.PLATE, "mm")
    maps.figure(one, maps.Style("nws.tmp"), "Temperature", dpi=40)
    maps.figure(one, maps.Style("land.green", hide_below=0.5), "Terrain", dpi=40)
    assert not asked
    maps.figure(one, maps.Style("nws.pcp", hide_below=0.25), "Rain", dpi=40)
    assert asked


@pytest.mark.parametrize(("unit", "least"), [("mm", 0.25), ("in", 0.01)])
def test_least_precipitation(unit, least):
    """What would get the white color is hidden, in all units."""
    about = {"variable": "APCP", "name": "Total precipitation", "units": "kg m-2"}
    one, look = maps.prepare(
        flat(np.full((9, 9), 5.0), "kg m-2"), about, {"water": unit}
    )
    assert (one.units, look.hide_below) == (unit, least)
    assert maps.interactive(one, look)["showsLand"]


def pressure(centers, box, crs=maps.PLATE, shape=(300, 400)):
    """Return a field with highs and lows, each as (lon, lat, hPa, km)."""
    x = maps.centers(box[0], box[1], shape[1])
    y = maps.centers(box[2], box[3], shape[0])
    lon, lat = np.meshgrid(x, y)
    values = np.full(shape, 1013.0)
    for east, north, change, size in centers:
        a, b = np.radians(lat), np.radians(north)
        turn = np.radians(lon - east)
        cosine = np.sin(a) * np.sin(b) + np.cos(a) * np.cos(b) * np.cos(turn)
        far = 6371 * np.arccos(np.clip(cosine, -1, 1))
        values += change * np.exp(-0.5 * (far / size) ** 2)
    return maps.Layer(np.ma.array(values * 100), box, crs, "Pa")


def test_highs_and_lows():
    """Both are found at their place, with their pressure, the strongest first."""
    box = (-120.0, -70.0, 25.0, 55.0)
    one = pressure([(-105, 40, 20, 400), (-85, 42, -30, 400)], box)
    found = maps.pressure_centers(one, one.crs, box)
    assert [center["kind"] for center in found] == ["L", "H"]
    low, high = found
    assert (low["x"], low["y"]) == pytest.approx((-85, 42), abs=0.5)
    assert (high["x"], high["y"]) == pytest.approx((-105, 40), abs=0.5)
    assert low["value"] == pytest.approx(983, abs=2)
    assert high["value"] == pytest.approx(1033, abs=2)


def test_weak_centers_and_edges_do_not_count():
    """Noise, a slope, and a center that the map cuts off are not marked."""
    box = (-120.0, -70.0, 25.0, 55.0)
    for centers in ([(-95, 40, 1, 300)], [(-120, 40, 25, 500)], []):
        one = pressure(centers, box)
        one.values[:] += np.linspace(0, 1000, 400)
        assert maps.pressure_centers(one, one.crs, box) == []


def test_low_near_the_edge():
    """A low counts if most of its surroundings are on the map."""
    box = (-120.0, -70.0, 25.0, 55.0)
    one = pressure([(-95, 52.5, -30, 500)], box)
    (low,) = maps.pressure_centers(one, one.crs, box)
    assert (low["kind"], low["y"]) == ("L", pytest.approx(52.5, abs=0.5))


def test_two_lows_close_together_are_one():
    """The deeper one is shown."""
    box = (-120.0, -70.0, 25.0, 55.0)
    one = pressure([(-97, 40, -20, 120), (-93, 40, -25, 120)], box)
    (low,) = [c for c in maps.pressure_centers(one, one.crs, box) if c["kind"] == "L"]
    assert low["x"] == pytest.approx(-93, abs=0.5)


def test_low_at_the_date_line():
    """A map of the world has no edge in the west and the east."""
    box = (-180.0, 180.0, -90.0, 90.0)
    one = pressure([(180, 50, -40, 600)], box, shape=(360, 720))
    found = [c for c in maps.pressure_centers(one, one.crs, box) if c["kind"] == "L"]
    assert len(found) == 1
    assert abs(found[0]["x"]) > 179


def test_figure_with_highs_and_lows():
    """They are drawn, also if the figure only shows a part of the map."""
    box = (-120.0, -70.0, 25.0, 55.0)
    one = pressure([(-105, 40, 20, 400), (-85, 42, -30, 400)], box)
    look = maps.Style("viridis")
    extra = {"overlays": {"centers": one}, "dpi": 50}
    plain = maps.figure(one, look, "", dpi=50)["image"]
    assert maps.figure(one, look, "", **extra)["image"] != plain
    part = (-110.0, -100.0, 35.0, 45.0)
    assert maps.figure(one, look, "", box=part, **extra)["image"]


def test_track_on_both_sides_of_the_date_line():
    """Longitudes of a track are moved to those of the map."""
    world = (0.0, 360.0, -90.0, 90.0)
    x, y = maps.track_on(maps.PLATE, world, [-179.0, 179.0], [14.0, 15.0])
    np.testing.assert_allclose(x, [181, 179])
    np.testing.assert_allclose(y, [14, 15])


def test_figure_with_cities():
    """Names do not cover each other, and small places are left out from far away."""
    import polars as pl
    from matplotlib.figure import Figure

    box = (-125.0, -65.0, 25.0, 50.0)
    layer = maps.Layer(np.ma.zeros((25, 60)), box, maps.PLATE, "K")
    table = pl.DataFrame(
        {
            "name": ["Denver", "Aurora", "Chicago", "Alta"],
            "x": [-105.0, -104.8, -87.6, -111.6],
            "y": [39.7, 39.7, 41.9, 40.6],
            "population": [700_000, 380_000, 2_700_000, 380],
        }
    ).sort("population", descending=True)
    ax = Figure(figsize=(9, 6)).add_axes((0, 0, 1, 1))
    names = maps.Cities(table)
    assert maps._draw_cities(ax, names, layer, box, 9) == 2
    assert [text.get_text() for text in ax.texts] == ["Chicago", "Denver"]
    close = (-112.0, -111.0, 40.2, 41.0)
    assert maps._draw_cities(ax, names, layer, close, 9) == 1


@pytest.mark.parametrize(("units", "scale"), [("gpm", 1), ("m2 s-2", 9.80665)])
def test_contours_of_the_terrain(units, scale):
    """They are in meters, begin above the sea, and leave tiny hills out."""
    box = (-110, -100, 35, 45)
    x, y = np.meshgrid(maps.centers(-110, -100, 400), maps.centers(35, 45, 400))
    height = 3200 * np.exp(-((x + 105) ** 2 + (y - 40) ** 2) / 4) - 5
    one = maps.Layer(np.ma.array(height * scale), box, maps.PLATE, units)
    found = maps.contour_lines("terrain", one, one.crs, box)
    assert [line["level"] for line in found["lines"]] == [500 * i for i in range(1, 7)]
    assert (
        found["width"]
        < maps.contour_lines("mslp", pressure([], box), one.crs, box)["width"]
    )

    flat = maps.Layer(one.values / 10, box, maps.PLATE, units)
    levels = [
        line["level"]
        for line in maps.contour_lines("terrain", flat, one.crs, box)["lines"]
    ]
    assert levels == [100, 200, 300]
