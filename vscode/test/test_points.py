"""Test the values at points, the time series and the soundings, without the network."""

import base64
import json
import sys
from datetime import datetime
from pathlib import Path

import eccodes
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import maps
import points
import server
import special

ROWS, COLUMNS = 20, 30


def write(path, messages):
    """Write messages on a grid from 40 to 21 °N and from 250 to 279 °E."""
    with open(path, "wb") as file:
        for keys, values in messages:
            message = eccodes.codes_grib_new_from_samples("regular_ll_pl_grib2")
            grid = {
                "Ni": COLUMNS,
                "Nj": ROWS,
                "latitudeOfFirstGridPointInDegrees": 40,
                "latitudeOfLastGridPointInDegrees": 21,
                "longitudeOfFirstGridPointInDegrees": 250,
                "longitudeOfLastGridPointInDegrees": 279,
                "iDirectionIncrementInDegrees": 1,
                "jDirectionIncrementInDegrees": 1,
            }
            for key, value in (grid | keys).items():
                eccodes.codes_set(message, key, value)
            eccodes.codes_set_values(message, np.ravel(values).astype(float))
            eccodes.codes_write(message, file)
            eccodes.codes_release(message)
    return path


def test_nearest_grid_point(tmp_path):
    """The value is that of the nearest point, and nothing outside of the grid."""
    lat, lon = np.meshgrid(np.arange(40, 20, -1), np.arange(250, 280), indexing="ij")
    path = write(tmp_path / "a", [({"shortName": "t"}, lat * 1000 + lon)])
    where = [(35.3, -100.4), (21.4, 250.2), (40.4, 279.4), (50, 260), (30, 285)]
    (message,) = points.Picker()(path, where)
    assert message.name == "t"
    assert message.values[:3] == pytest.approx([35260, 21250, 40279], abs=1)
    assert np.isnan(message.values[3:]).all()
    assert message.places_inside
    (message,) = points.Picker()(path, [(-60, 10)])
    assert not message.places_inside


def test_missing_values_are_not_numbers(tmp_path):
    """A place without a value is not shown as 9999."""
    values = np.full((ROWS, COLUMNS), 5.0)
    values[5, 10] = 9999
    keys = {"shortName": "t", "bitmapPresent": 1, "missingValue": 9999}
    (message,) = points.Picker()(write(tmp_path / "a", [(keys, values)]), [(35, 260)])
    assert np.isnan(message.values[0])


@pytest.mark.parametrize("turned", [0.0, 0.3, -1.2])
def test_wind_is_relative_to_north(turned):
    """A wind along the grid is turned to true north."""
    speed = 10.0
    # A wind from the west, on a grid whose y axis is turned.
    u = message("u", 850, speed * np.cos(turned), north=turned)
    v = message("v", 850, speed * np.sin(turned) * -1, north=turned)
    toward = np.arctan2(u.values, v.values) - turned
    wanted = (np.degrees(toward) + 180) % 360
    assert points.direction(u, v) == pytest.approx(wanted)
    east, north = points.true_wind(u, v, 0)
    assert np.hypot(east, north) == pytest.approx(speed * points.KNOTS)
    assert np.arctan2(east, north) % (2 * np.pi) == pytest.approx(
        toward[0] % (2 * np.pi)
    )


def test_direction_agrees_with_the_map():
    """North on a Lambert grid is the same as for the map."""
    attrs = {
        "GRIB_gridType": "lambert",
        "GRIB_LoVInDegrees": 262.5,
        "GRIB_LaDInDegrees": 38.5,
        "GRIB_Latin1InDegrees": 38.5,
        "GRIB_Latin2InDegrees": 38.5,
    }
    keys = {name.removeprefix("GRIB_"): value for name, value in attrs.items()}
    places = points.Places(np.array([0]), np.array([40.0]), np.array([-112.0]))
    angle = points._north(keys.get, places)
    # West of the central longitude, north is to the right of the y axis.
    assert np.degrees(angle[0]) == pytest.approx(
        14.5 * np.sin(np.radians(38.5)), abs=0.1
    )


# --- Soundings ---------------------------------------------------------------


def message(name, level, value, north=0.0):
    """Return a message for one point."""
    return points.Message(
        *(name, float(level), "", np.array([float(value)]), np.array([north]))
    )


def air():
    """Return the messages of a sounding with instability."""
    found = []
    for p in (
        1000,
        950,
        925,
        900,
        850,
        800,
        700,
        600,
        500,
        400,
        300,
        250,
        200,
        150,
        100,
    ):
        t = max(303 * (p / 1000) ** 0.22, 210)
        found += [
            message("t", p, t),
            message("r", p, 80 if p > 800 else 40),
            message("u", p, (1000 - p) / 20),
            message("v", p, 5),
        ]
    return found


def test_profile_starts_at_the_ground():
    """Levels below the ground are left out, and the surface comes first."""
    ground = {"p": 87_000.0, "t": 295.0, "td": 285.0, "u": 3.0, "v": 4.0}
    one = points.profile(air(), ground)
    assert one.ground
    assert one.pressure[0] == 870
    assert (np.diff(one.pressure) < 0).all()
    assert one.temperature[0] == pytest.approx(21.85)
    assert one.dewpoint[0] == pytest.approx(11.85)
    assert (one.dewpoint <= one.temperature + 1e-6).all()
    without = points.profile(air(), {})
    assert not without.ground
    assert without.pressure[0] == 1000


def test_profile_from_specific_humidity():
    """ECMWF's AI model has the specific humidity instead of the relative one."""
    items = [m for m in air() if m.name != "r"]
    items += [message("q", p, 0.010) for p in (1000, 950, 925, 900, 850)]
    one = points.profile(items, {})
    # 10 g/kg at 1000 hPa is a dew point of about 14 °C.
    assert one.dewpoint[0] == pytest.approx(14.0, abs=0.3)
    assert np.isnan(one.dewpoint[-1])
    with pytest.raises(ValueError, match="too few levels"):
        points.profile(items[:4], {})


def test_heights_and_shear():
    """The height of 500 hPa, and the wind between two heights."""
    one = points.profile(air(), {})
    z = dict(zip(one.pressure, points.heights(one), strict=True))
    assert z[500] == pytest.approx(5800, abs=250)
    assert points.shear(one, 1000) < points.shear(one, 6000)
    assert np.isnan(points.shear(one, 60_000))


def test_skew_t_is_drawn():
    """The numbers of an unstable sounding make sense, and there is a picture."""
    pytest.importorskip("metpy")
    ground = {"p": 100_500.0, "t": 304.0, "rh": 70.0, "u": 3.0, "v": 4.0}
    one = points.profile(air(), ground)
    numbers = {label: value for label, value, _ in points.indices(one)}
    assert numbers["Surface CAPE"] > 500
    assert 900 < numbers["LCL"] < 1000
    assert numbers["Equilibrium level"] < 400
    image = points.skew_t(one, "Title", {"dpi": 40})["image"]
    assert base64.b64decode(image).startswith(b"\x89PNG")


@pytest.mark.parametrize("kind", ["png", "pdf", "svg"])
def test_series_figure(kind):
    """Lines with gaps, one point, and all formats."""
    times = ["2026-01-01 00:00", "2026-01-01 06:00", "2026-01-01 12:00"]
    line = {"run": times[0], "times": times, "values": [1, None, 3]}
    plots = [
        {"name": "A", "units": "m s-1", "lines": [line, line]},
        {"name": "B", "units": "°", "dots": True, "lines": [line]},
    ]
    plots[0]["barbs"] = [
        {"time": times[0], "wind": wind} for wind in ([0, 0], [65, 270])
    ]
    p = {"title": "T", "plots": plots, "format": kind, "dpi": 40}
    start = {"png": b"\x89PNG", "pdf": b"%PDF", "svg": b"<?xml"}[kind]
    assert base64.b64decode(points.series_figure(p)["image"]).startswith(start)


# --- Time series -------------------------------------------------------------

HRRR = {"model": "HRRR", "options": {}, "provider": ""}


def test_runs_of_a_series():
    """The newest runs first, with only the lead times that are wanted."""
    p = HRRR | {"mode": "run", "run": "2026-01-02 13:00", "steps": "0-12/6"}
    assert server.series_files(p) == [("2026-01-02 13:00", [0, 6, 12])]
    # The grid marks these files.
    assert server.plan(p) == {
        "files": 3,
        "runs": ["2026-01-02 13:00"],
        "steps": [("2026-01-02 13:00", [0, 6, 12])],
    }
    runs = [run for run, _ in server.series_files(p | {"runs": 4, "every": 6})]
    assert runs == [f"2026-01-0{d} {h}:00" for d, h in ((2, 13), (2, "07"), (2, "01"), (1, 19))]  # fmt: skip


def test_time_lagged_runs():
    """All runs with forecasts for the valid times, and only those times."""
    p = HRRR | {
        "mode": "valid",
        "runs": 500,
        "every": 6,
        "start": "2026-01-02T12:00",
        "end": "2026-01-02T18:00",
    }
    found = dict(server.series_files(p))
    assert next(iter(found)) == "2026-01-02 18:00"
    assert found["2026-01-02 18:00"] == [0]
    assert found["2026-01-02 12:00"] == [0, 1, 2, 3, 4, 5, 6]
    # The longest forecasts of the HRRR are for 48 hours.
    assert min(found) == "2025-12-31 12:00"
    for run, steps in found.items():
        for step in steps:
            hours = (
                datetime.strptime(run, "%Y-%m-%d %H:%M") - datetime(2026, 1, 2, 12)
            ).total_seconds() / 3600 + step
            assert 0 <= hours <= 6
    with pytest.raises(ValueError, match="before their start"):
        server.series_files(p | {"end": "2026-01-01T00:00"})


def field(variable, time="", level="surface", **more):
    """Return a field as in an inventory."""
    return {
        "variable": variable,
        "level": level,
        "time": time,
        "extra": "",
        "name": "",
        "column": "grib_message",
        "value": 1,
        "sub": 1,
        "units": "",
        **more,
    }


def test_wind_for_barbs(monkeypatch):
    """A series of wind speed also has knots and direction, but not outside a grid."""
    parts = [
        points.Message("10u", 10, "m s**-1", np.array(values), np.zeros(2))
        for values in ([10.0, np.nan], [0.0, np.nan])
    ]
    model = type("Model", (), {"download": lambda self, search: "file"})()
    monkeypatch.setattr(server, "for_reading", lambda p: model)
    monkeypatch.setattr(server, "_picker", lambda path, places, between: [parts.pop(0)])
    u, v = (field(name) for name in ("UGRD", "VGRD"))
    speed = field("Wind speed", units="m s-1", derived="speed", parts=[u, v])
    p = {"model": "HRRR", "points": [{"lat": 40, "lon": -110}, {"lat": 0, "lon": 0}]}
    found = server.at_points(p, speed)
    assert found["values"] == [10, None]
    assert found["wind"] == [[19.4, 270], None]


def test_same_field_in_another_file():
    """The total since the start stays that, and one hour stays one hour."""
    files = [
        field("APCP", "0-7 hour acc fcst"),
        field("APCP", "6-7 hour acc fcst"),
        field("TMP", "7 hour fcst"),
    ]
    assert (
        server.same_field(files, field("APCP", "0-3 hour acc fcst"))["time"][0] == "0"
    )
    assert (
        server.same_field(files, field("APCP", "2-3 hour acc fcst"))["time"][0] == "6"
    )
    assert server.same_field(files, field("TMP", "3 hour fcst"))["variable"] == "TMP"
    assert server.same_field(files, field("RH")) is None


# --- Change since the run before ---------------------------------------------


def layer(values, units):
    """Return a small layer."""
    values = np.ma.masked_invalid(np.array(values, "float32").reshape(2, 2))
    return maps.Layer(values, (0, 2, 0, 2), maps.PLATE, units, {})


def test_change_of_temperature():
    """A difference of 10 K is 18 °F, without the offset of 32."""
    about = field("TMP", name="Temperature")
    new, old = layer([290, 280, 285, 281], "K"), layer([280, 280, 290, 280], "K")
    one, look = maps.change(new, old, about, {"temperature": "°F"})
    assert one.units == "°F"
    assert one.values.ravel().tolist() == pytest.approx([18, 0, -9, 1.8], abs=1e-3)
    assert look.cmap == "coolwarm"
    assert look.limits[0] == -look.limits[1]
    assert maps.choices(look)["°F"] == (1.8, 0)


def test_map_without_any_value():
    """The page can still read it: NaN is not valid JSON."""
    about = field("TMP", name="Temperature")
    one, look = maps.prepare(layer([np.nan] * 4, "K"), about, {})
    json.dumps(maps.interactive(one, look), allow_nan=False)


def test_range_of_a_difference():
    """It is a round number, never too small, and not that of the empty places."""
    about = field("TMP", name="Temperature")
    old = layer([280, 280, 290, 280], "K")
    # Nothing has changed, as for the first file of a run and its own analysis.
    one, look = maps.change(old, old, about)
    assert look.limits == (-3, 3)
    assert maps.interactive(one, look)["flat"]
    assert maps.change(old, old, about, {"temperature": "°F"})[1].limits == (-6, 6)
    rain = np.zeros((400, 400))
    rain[:20] = 7
    assert maps.range_of(np.ma.array(rain), "rate", "mm h-1") == 8
    assert maps.range_of(np.ma.array(rain * 1e-5), "", "s-1") == 8e-5
    assert maps.range_of(np.ma.array(rain * 0), "", "") == 1


def test_no_echo_is_no_difference_of_reflectivity():
    """One model has -10 dBZ without an echo, and another one has -20."""
    about = field("REFC", name="Composite reflectivity")
    new, old = layer([-10, 20, -10, 5], "dBZ"), layer([-20, -20, 40, 5], "dBZ")
    one, look = maps.change(new, old, about)
    assert one.values.ravel().tolist() == [0, 20, -40, 0]
    assert look.limits == (-40, 40)


def test_other_file(monkeypatch):
    """The page marks the file of the analysis, or what is subtracted."""
    choice = HRRR | {"run": "2026-01-02 06:00", "step": 0}
    monkeypatch.setattr(server, "analysis_of", lambda p, f: (choice, f))
    p = HRRR | {"run": "2026-01-02 00:00", "step": 6, "field": field("TMP")}
    assert server.other_file(p | {"show": ""}) is None
    for show in ("analysis", "error"):
        other = server.other_file(p | {"show": show})
        assert other == {"run": "2026-01-02 06:00", "step": 0}


def test_change_of_direction_and_categories():
    """From 350° to 10° is 20°; categories have no difference."""
    about = field("Wind direction", derived="direction")
    one, _ = maps.change(
        layer([10, 350, 90, 0], "°"), layer([350, 10, 80, 0], "°"), about
    )
    assert one.values.ravel().tolist() == pytest.approx([20, -20, 10, 0], abs=1e-3)
    same = layer([1, 2, 1, 2], "")
    with pytest.raises(ValueError, match="categories"):
        maps.change(same, same, {**field("x"), "special": "red_flag"})


def test_run_before(monkeypatch):
    """The newest older run with the same valid time and the same hours."""

    def inventory(p):
        step = p["step"]
        times = [f"{step} hour fcst", f"0-{step} hour acc fcst"]
        fields = [field("TMP", times[0]), field("APCP", times[1])]
        fields.append(field("APCP", f"{step - 1}-{step} hour acc fcst"))
        return {"fields": fields, "specials": []}

    monkeypatch.setattr(server, "inventory", inventory)
    p = HRRR | {"run": "2026-01-02 12:00", "step": 6}
    older, found = server.run_before(p, field("TMP", "6 hour fcst"))
    assert (older["run"], older["step"]) == ("2026-01-02 11:00", 7)
    assert found["time"] == "7 hour fcst"
    # Only every sixth run of the HRRR goes further than 18 hours.
    older, _ = server.run_before(p | {"step": 30}, field("TMP", "30 hour fcst"))
    assert (older["run"], older["step"]) == ("2026-01-02 06:00", 36)
    _, found = server.run_before(p, field("APCP", "5-6 hour acc fcst"))
    assert found["time"] == "6-7 hour acc fcst"
    with pytest.raises(ValueError, match="counts from its own start"):
        server.run_before(p, field("APCP", "0-6 hour acc fcst"))


def test_analysis(monkeypatch):
    """The run that began at the valid time, or the shortest forecast without one."""
    from herbie.v2._errors import DataNotFoundError

    absent, asked = set(), []

    def inventory(p):
        asked.append(p["run"])
        if p["run"] in absent:
            raise DataNotFoundError("Not there.")
        step = p["step"]
        fields = [field("TMP", f"{step} hour fcst" if step else "anl")]
        if step:
            fields.append(field("APCP", f"0-{step} hour acc fcst"))
            fields.append(field("APCP", f"{step - 1}-{step} hour acc fcst"))
        return {"fields": fields, "specials": [], "winds": []}

    monkeypatch.setattr(server, "inventory", inventory)
    p = HRRR | {"run": "2026-01-02 12:00", "step": 6}

    def find(p, *about):
        choice, found = server.analysis_of(p, field(*about))
        return choice["run"], choice["step"], found["time"]

    assert find(p, "TMP", "6 hour fcst") == ("2026-01-02 18:00", 0, "anl")
    # The total of an hour is not in the first file of a run.
    hour = ("2026-01-02 17:00", 1, "0-1 hour acc fcst")
    assert find(p, "APCP", "5-6 hour acc fcst") == hour
    # The total since the start is only in the run itself.
    total = find(p, "APCP", "0-6 hour acc fcst")
    assert total == ("2026-01-02 12:00", 6, "0-6 hour acc fcst")
    # The GFS does not run each hour.
    gfs = p | {"model": "GFS", "step": 9}
    assert find(gfs, "TMP", "9 hour fcst") == ("2026-01-02 18:00", 3, "3 hour fcst")
    absent.add("2026-01-02 18:00")
    assert find(p, "TMP", "6 hour fcst")[:2] == ("2026-01-02 17:00", 1)

    same = gfs | {"step": 3, "field": field("TMP", "3 hour fcst"), "show": "error"}
    with pytest.raises(ValueError, match="nothing to compare"):
        server.compared(same)
    asked.clear()
    with pytest.raises(ValueError, match="to come"):
        find(p | {"run": "2126-01-02 12:00"}, "TMP", "6 hour fcst")
    assert not asked, "no file is looked for"


def test_analysis_that_is_late(monkeypatch):
    """An older run does not take the place of an analysis that will be there soon."""
    from datetime import UTC, datetime, timedelta

    from herbie.v2._errors import DataNotFoundError

    def inventory(p):
        raise DataNotFoundError("Not there.")

    monkeypatch.setattr(server, "inventory", inventory)
    run = datetime.now(UTC) - timedelta(hours=3)
    p = HRRR | {"run": f"{run:%Y-%m-%d %H}:00", "step": 2}
    with pytest.raises(ValueError, match="not there yet"):
        server.analysis_of(p, field("TMP", "2 hour fcst"))


def test_titles_of_an_analysis(monkeypatch):
    """The title tells which run is shown, or subtracted."""
    about = field("TMP", "6 hour fcst", name="Temperature")
    p = HRRR | {"run": "2026-01-02 12:00", "step": 6, "field": about}
    newer = p | {"run": "2026-01-02 18:00", "step": 0}
    monkeypatch.setattr(server, "analysis_of", lambda p, f: (newer, f))
    values = {6: [290, 280, 285, 281], 0: [280, 280, 290, 280]}

    class Layers:
        def get(self, p, _):
            return layer(values[p["step"]], "K")

    monkeypatch.setattr(server, "_layers", Layers())
    one, _, title = server.map_of(p | {"show": "analysis"})
    assert one.values.max() == pytest.approx(290 - 273.15)
    assert title.splitlines() == [
        "HRRR  Analysis of Temperature, surface",
        "Run 2026-01-02 18:00 UTC   F000   Valid 2026-01-02 18:00 UTC",
    ]
    one, look, title = server.map_of(p | {"show": "error"})
    assert one.values.ravel().tolist() == pytest.approx([10, 0, -5, 1], abs=1e-3)
    assert look.difference
    assert title.splitlines()[0] == (
        "HRRR  Difference in Temperature, surface, "
        "from the analysis 2026-01-02 18:00 UTC F000"
    )
    assert "Run 2026-01-02 12:00 UTC   F006" in title


def test_layers_of_the_other_run(monkeypatch):
    """A difference also has the contours and the wind of what is subtracted."""
    about = field("TMP", "6 hour fcst")
    u, v = field("UGRD", value=2), field("VGRD", value=3)
    wind = {"level": "10 m", "u": u, "v": v, "density": 3, "opacity": 0.8}
    p = HRRR | {"run": "2026-01-02 12:00", "step": 6, "field": about, "barbs": wind}
    p["overlays"] = ["mslp", "terrain", "fires"]
    newer = p | {"run": "2026-01-02 18:00", "step": 0}
    monkeypatch.setattr(server, "analysis_of", lambda p, f: (newer, f))
    monkeypatch.setattr(server, "inventory", lambda p: {"winds": [wind]})
    monkeypatch.setattr(
        server, "find_overlay", lambda p, kind, _: (p, field(kind.upper()))
    )

    def parts(p):
        return [(file["step"], f["variable"]) for file, f in server.map_parts(p)]

    own = [(6, name) for name in ("MSLP", "TERRAIN", "UGRD", "VGRD")]
    assert parts(p) == [(6, "TMP"), *own]
    other = [(0, "MSLP"), (0, "UGRD"), (0, "VGRD")]
    assert parts(p | {"show": "error"}) == [(6, "TMP"), (0, "TMP"), *own, *other]


# --- Wind and solar power ----------------------------------------------------


def of(**values):
    """Return inputs with one value each."""
    return {name: np.ma.array([float(value)]) for name, value in values.items()}


@pytest.mark.parametrize(
    ("speed", "output"), [(2, 0), (3, 0), (8, 28.6), (12, 100), (20, 100), (25, 0)]
)
def test_turbine(speed, output):
    """Nothing in weak wind and in storms, and all from the rated speed on."""
    # At this temperature and pressure, the air at the hub has 1.225 kg/m³.
    a = of(speed80=speed, t=288.15, p=101325 / 0.989)
    limits = special.SPECIALS["turbine"].limits
    assert special.turbine(a, limits)[0] == pytest.approx(output, abs=0.3)
    power = special.wind_power(a)[0]
    assert power == pytest.approx(0.6125 * speed**3, rel=0.01)


def test_thin_air_gives_less():
    """At 2000 m, the same wind has about a fifth less power."""
    low, high = (
        special.turbine(of(speed80=8, t=280, p=p), special._TURBINE)[0]
        for p in (101_000, 80_000)
    )
    assert high < 0.8 * low


def test_solar():
    """The rated power at 1000 W/m² and 25 °C; hot cells give less."""
    cold = special.solar(of(sun=1000, t=273.15, speed=5))[0]
    hot = special.solar(of(sun=1000, t=313.15, speed=5))[0]
    assert cold == pytest.approx(103.2, abs=0.5)
    assert cold - hot == pytest.approx(16, abs=0.1)  # 0.4 % for each of 40 °C.
    assert special.solar(of(sun=0, t=280, speed=5))[0] == 0


def test_turbine_trouble():
    """Strong wind counts more than ice, and ice more than weak wind."""
    limits = special.SPECIALS["turbine_trouble"].limits
    for speed, t, rh, kind in (
        *((10, 280, 50, 0), (1, 280, 50, 1), (10, 270, 98, 2)),
        *((1, 270, 98, 2), (30, 270, 98, 3), (10, 240, 98, 0)),
    ):
        found = special.turbine_trouble(of(speed80=speed, t=t, rh=rh), limits)
        assert found[0] == kind


def test_average_sunshine_is_used():
    """The GFS only has the average sunshine of the last hours."""
    fields = [
        field("TMP", "6 hour fcst", "2 m above ground"),
        field("UGRD", "6 hour fcst", "10 m above ground"),
        field("VGRD", "6 hour fcst", "10 m above ground"),
        field("DSWRF", "0-6 hour ave fcst"),
    ]
    assert "solar" in {item["special"] for item in special.available(fields)}
    fields[-1]["time"] = "0-5 hour ave fcst"  # Not until now.
    assert "solar" not in {item["special"] for item in special.available(fields)}
