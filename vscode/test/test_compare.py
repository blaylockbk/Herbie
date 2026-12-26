"""Test python/compare.py, and how server.py and maps.py use it, without the network."""

import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import cartopy.crs as ccrs
import compare
import maps
import server

RUN = datetime(2026, 1, 2, 12)
VALID = datetime(2026, 1, 2, 21)
GRID = (0, 30, 0, 20), ccrs.PlateCarree()
EARTH = (-180, 180, -90, 90), ccrs.PlateCarree()


def field(variable, level="surface", time="", extra="", **more):
    """Return a field as in an inventory."""
    about = {"variable": variable, "level": level, "time": time, "extra": extra}
    return about | {"name": variable, "units": "", "value": 1} | more


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (("TMP", "2 m above ground"), ("2t", "surface")),
        (("TMP", "2 m above ground"), ("AirTemp", "2 m above ground")),
        (("HGT", "500 mb"), ("gh", "500 hPa")),
        (("Wind speed", "10 m above ground"), ("10si", "surface")),
        (("Wind speed", "850 mb"), ("WindSpeed", "850 mb")),
        (("GUST", "surface"), ("WindGust", "10 m above ground")),
        (("APCP", "surface"), ("tp", "surface")),
        (("APCP", "surface"), ("APCP-Accum1h", "surface")),
        (("MSLMA", "mean sea level"), ("Pressure", "mean sea level")),
        (("TCDC", "entire atmosphere"), ("tcc", "surface")),
    ],
)
def test_same_variable_of_other_models(one, other):
    """NCEP, ECMWF and Canada have other names for the same thing."""
    assert compare.identity(field(*one)) == compare.identity(field(*other))


@pytest.mark.parametrize(
    ("one", "other"),
    [
        (("TMP", "2 m above ground"), ("TMP", "surface")),
        (("TMP", "2 m above ground"), ("2d", "surface")),
        (("HGT", "500 mb"), ("gh", "850 hPa")),
        (("TCDC", "entire atmosphere"), ("TCDC", "low cloud layer")),
        (("SNOD", "surface"), ("sd", "surface")),  # The second one is melted.
    ],
)
def test_other_variables_are_not_the_same(one, other):
    """What only looks alike must not be compared."""
    assert compare.identity(field(*one)) != compare.identity(field(*other))


def test_hours_of_a_total():
    """Totals begin with the run, or they are for the last hours."""
    hour = timedelta(hours=1)
    since = field("APCP", time="0-9 hour acc fcst")
    assert compare.window(since, RUN, 9) == (RUN, VALID)
    # The field may come from another lead time of the movie.
    assert compare.window(since, RUN, 12) == (RUN, RUN + 12 * hour)
    last = field("APCP", time="8-9 hour acc fcst")
    assert compare.window(last, RUN, 12) == (RUN + 11 * hour, RUN + 12 * hour)
    assert compare.window(field("Precip-Accum3h"), RUN, 9) == (VALID - 3 * hour, VALID)
    assert compare.window(field("tp"), RUN, 9) == (RUN, VALID)
    assert compare.window(field("TMP", time="9 hour fcst"), RUN, 9) is None


def test_total_for_the_same_hours():
    """Of several totals, the one for the hours of the first model is used."""
    fields = [
        field("APCP", time="0-9 hour acc fcst"),
        field("APCP", time="8-9 hour acc fcst"),
        field("APCP", time="8-9 hour acc fcst", extra="prob >0.254"),
    ]
    hourly = VALID - timedelta(hours=1), VALID
    for wanted, best in ((hourly, fields[1]), ((RUN, VALID), fields[0])):
        found = compare.counterpart(field("tp"), wanted, fields, RUN, 9)
        assert found is best
    # A probability is not a forecast of the variable.
    assert compare.counterpart(field("tp"), hourly, fields[2:], RUN, 9) is None


def test_special_plot_keeps_its_limits():
    """The thresholds of the user count for all models."""
    mine = field("Red flag", special="fire", limits={"wind": 30})
    theirs = field("Red flag", special="fire", limits={"wind": 25})
    found = compare.counterpart(mine, None, [theirs], RUN, 9)
    assert found["limits"] == {"wind": 30}


def test_runs_that_fit():
    """The newest run with that very time is first, and then those that are close."""
    runs = [
        (RUN, [0, 6, 12]),
        (RUN - timedelta(hours=6), list(range(0, 25, 3))),
        (RUN - timedelta(hours=12), None),  # Its lead times are not known.
    ]
    exact = [(runs[1][0], 15), (runs[2][0], 21)]
    assert compare.candidates(runs, VALID, closest=False) == exact
    assert compare.candidates(runs, VALID, closest=True) == [*exact, (RUN, 6)]
    # Nothing begins after the valid time.
    assert compare.candidates(runs[:1], RUN - timedelta(hours=1), closest=True) == []
    near = compare.nearest(runs[:1], VALID)
    assert near == [RUN + timedelta(hours=6), RUN + timedelta(hours=12)]


def test_differences_are_told():
    """Another time or other hours must not go unnoticed."""
    names = "HRRR", "IFS"
    assert compare.remarks(names, VALID, VALID, (None, None)) == ""
    hour = timedelta(hours=1)
    assert "1 h later" in compare.remarks(names, VALID, VALID + hour, (None, None))
    hours = (VALID - hour, VALID), (RUN, VALID)
    text = compare.remarks(names, VALID, VALID, hours)
    assert "01-02 12:00 to 01-02 21:00" in text
    assert "HRRR shows 01-02 20:00" in text
    cape = field("CAPE"), field("mucape")
    assert "IFS" in compare.definition(names, cape)
    assert compare.definition(names, cape[:1] * 2) == ""


@pytest.fixture
def gfs(monkeypatch):
    """Answer for files of the GFS, of which the newest run is not there yet."""
    from herbie.v2._errors import DataNotFoundError

    asked = []

    def inventory(p):
        asked.append((p["run"], p["step"], p["options"].get("product")))
        if p["run"] == "2026-01-02 12:00":
            raise DataNotFoundError("404")
        fields = [field("TMP", "2 m above ground")]
        if p["options"].get("product") == "pgrb2b.0p25":
            fields.append(field("HGT", "825 mb"))
        return {"fields": fields, "winds": [], "specials": []}

    monkeypatch.setattr(server, "inventory", inventory)
    server._absent.clear()
    server._products.clear()
    return asked


def request(variable, level, step=9, **more):
    """Ask for what fits a file of the HRRR."""
    main = {"model": "HRRR", "run": f"{RUN:%Y-%m-%d %H:%M}", "step": step}
    main["field"] = field(variable, level)
    return {"model": "GFS", "options": {}, "runs": "same", "main": main} | more


def test_older_run_if_the_same_is_missing(gfs):
    """The run before it takes its place, and the missing one is not asked for again."""
    for _ in range(2):
        found = server.match(request("2t", "surface"))
        assert (found["file"]["run"], found["file"]["step"]) == ("2026-01-02 06:00", 15)
        assert found["field"]["variable"] == "TMP"
    assert [run for run, *_ in gfs].count("2026-01-02 12:00") == 1


def test_variable_in_another_product(gfs):
    """It is found there, and then used at once for the next lead time."""
    found = server.match(request("gh", "825 hPa"))
    assert found["file"]["options"]["product"] == "pgrb2b.0p25"
    gfs.clear()
    server.match(request("gh", "825 hPa", step=10))
    assert {product for *_, product in gfs} == {"pgrb2b.0p25"}


def test_variable_that_the_model_lacks(gfs):
    """All products are only looked through once."""
    for most in (20, 2):
        gfs.clear()
        with pytest.raises(ValueError, match="does not have this variable"):
            server.match(request("XYZ", "surface"))
        assert len(gfs) <= most


def test_time_that_the_model_skips(gfs):
    """The user reads which times there are."""
    with pytest.raises(ValueError, match="closest ones are for 2026-01-02 18:00"):
        server.match(request("2t", "surface") | {"model": "AIFS", "closest": False})


def world():
    """Return a layer with the longitude everywhere."""
    lon = np.linspace(-179.5, 179.5, 360)
    values = np.ma.masked_invalid(np.tile(lon, (180, 1)))
    return maps.Layer(values, (-180, 180, -90, 90), ccrs.PlateCarree(), "K")


LAMBERT = ccrs.LambertConformal(-97.5, 38.5)
REGION = (-2.7e6, 2.7e6, -1.6e6, 1.6e6)


def test_global_model_on_a_regional_map():
    """Every place has the closest value of the model."""
    one = world().onto(LAMBERT, REGION)
    assert one.key == maps.Layer(one.values, REGION, LAMBERT).key
    assert one.box == pytest.approx(REGION)
    assert not one.regridded
    x, y = np.meshgrid(*one.coordinates())
    lon = maps.PLATE.transform_points(LAMBERT, x, y)[..., 0]
    assert float(np.abs(one.values - lon).max()) <= 0.51


def test_regional_model_on_a_global_map():
    """Only the part it covers is there, and the rest of that is empty."""
    small = maps.Layer(np.ma.ones((320, 540), "float32"), REGION, LAMBERT, "K")
    one = small.onto(maps.PLATE, (-180, 180, -90, 90))
    assert -140 < one.box[0] < -120
    assert -75 < one.box[1] < -55
    assert one.regridded
    assert 0 < one.values.count() < one.values.size


def test_map_across_the_date_line():
    """The edge of a global grid leaves no gap."""
    one = world().onto(ccrs.Stereographic(90, 180), (-1e6, 1e6, -4.5e6, -3e6))
    assert one.values.count() == one.values.size
    assert float(np.abs(one.values).min()) > 140


def test_area_that_the_model_does_not_cover():
    """There is nothing to draw, which is said in words."""
    small = maps.Layer(np.ma.zeros((20, 30)), REGION, LAMBERT, "K")
    with pytest.raises(ValueError, match="does not cover"):
        small.onto(maps.PLATE, (5, 15, 45, 55))


def test_same_projection_stays_as_it_is():
    """Values that fit already are not touched."""
    one = world()
    assert one.onto(maps.PLATE, (0, 10, 0, 10)) is one


def test_figure_takes_the_colors_of_another():
    """With the same units, a color means the same in both figures."""
    cold = maps.Layer(np.ma.array(np.linspace(0, 1, 600).reshape(20, 30)), *GRID, "x")
    warm = maps.Layer(cold.values * 50, *GRID, "x")
    first = maps.figure(cold, maps.Style(), "One", dpi=40)
    assert first["limits"][1] <= 1.1
    assert maps.figure(warm, maps.Style(), "Two", dpi=40)["limits"] != first["limits"]
    like = maps.figure(warm, maps.Style(), "Two", dpi=40, like=first)
    assert like["limits"] == pytest.approx(first["limits"])
    other = maps.Layer(warm.values, *GRID, "y")
    result = maps.figure(other, maps.Style(), "Two", dpi=40, like=first)
    assert result["limits"] != pytest.approx(first["limits"])


TMP = field("TMP", "2 m above ground", name="Temperature", units="K")


def test_difference_is_on_the_grid_of_the_reference():
    """A global model minus a regional one, wherever the regional one has values."""
    values = np.ma.masked_invalid(np.full((320, 540), 280.0, "float32"))
    values[:10] = np.ma.masked
    reference = maps.Layer(values, REGION, LAMBERT, "K")
    warm = maps.Layer(np.ma.zeros((180, 360)) + 283.0, *EARTH, "K")
    one, look = maps.difference(warm, reference, (TMP, TMP))
    assert one.values.shape == reference.values.shape
    assert one.key == reference.key
    assert one.units == "°C"
    assert one.values.count() == values.count()
    assert float(one.values.mean()) == pytest.approx(3)
    assert look.difference
    assert look.limits[0] == -look.limits[1]


def test_difference_in_other_units_has_no_offset():
    """A difference of 10 °C is one of 18 °F."""
    cold, warm = (
        maps.Layer(np.ma.zeros((180, 360)) + value, *EARTH, "K") for value in (280, 290)
    )
    one, _ = maps.difference(warm, cold, (TMP, TMP), {"temperature": "°F"})
    assert one.units == "°F"
    assert float(one.values.mean()) == pytest.approx(18, abs=0.01)


def test_difference_where_a_regional_model_ends():
    """Only its own area is shown if the reference is global."""
    small = maps.Layer(np.ma.zeros((320, 540)) + 281.0, REGION, LAMBERT, "K")
    whole = maps.Layer(np.ma.zeros((180, 360)) + 280.0, *EARTH, "K")
    one, _ = maps.difference(small, whole, (TMP, TMP))
    assert one.box[1] - one.box[0] < 90
    assert one.regridded
    assert float(one.values.mean()) == pytest.approx(1)


def test_no_difference_between_other_quantities():
    """Units that do not fit are not subtracted."""
    one, other = (maps.Layer(np.ma.ones((180, 360)), *EARTH, u) for u in ("m", "Pa"))
    what = field("X", name="Something")
    with pytest.raises(ValueError, match="different units"):
        maps.difference(one, other, (what, what))
    # These two are only names for the same.
    other = maps.Layer(np.ma.zeros((180, 360)), *EARTH, "gpm")
    result, _ = maps.difference(one, other, (what, what))
    assert float(result.values.max()) == 1


@pytest.mark.parametrize(("step", "fits"), [(9, True), (12, False)])
def test_totals_for_other_hours_are_not_subtracted(monkeypatch, step, fits):
    """More hours have more rain, which says nothing about the models."""
    rain = maps.Layer(np.ma.ones((180, 360)), *EARTH, "mm", {"GRIB_stepType": "accum"})
    monkeypatch.setattr(server._layers, "get", lambda p, field: rain)
    main = {"model": "HRRR", "run": f"{RUN:%Y-%m-%d %H:%M}", "step": 9}
    main["field"] = field("APCP", name="Total precipitation")
    asked = main | {"model": "GFS", "step": step, "minus": main}
    if fits:
        one, _, title = server.map_of(asked)
        assert title.startswith("GFS minus HRRR  Total precipitation")
        assert float(one.values.max()) == 0
    else:
        with pytest.raises(ValueError, match="different hours"):
            server.map_of(asked)
