"""Test python/server.py without the network."""

import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import server

from herbie.v2 import _http
from herbie.v2._errors import DataNotFoundError, SourceUnavailableError

BUCKET = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com"
NOMADS = "https://nomads.ncep.noaa.gov/pub/hrrr"


@pytest.fixture
def web(monkeypatch):
    """Answer requests from a dictionary, and keep a list of them."""
    pages, asked = {}, []

    def get_text(url):
        asked.append(url)
        page = pages.get(url, DataNotFoundError("404"))
        if isinstance(page, Exception):
            raise page
        return page

    def check(url):
        asked.append(url)
        return _http.Check(pages.get(url, "missing"))

    monkeypatch.setattr(_http, "get_text", get_text)
    monkeypatch.setattr(_http, "check", check)
    return pages, asked


def test_lead_times():
    """Lead times can be ranges, with or without an interval."""
    assert server.parse_steps("0-12/6, 24 30") == [0, 6, 12, 24, 30]
    assert server.parse_steps("3-5") == [3, 4, 5]
    for wrong in ("x", "1-", "0-99999"):
        with pytest.raises(ValueError, match="lead times"):
            server.parse_steps(wrong)


def test_bucket_is_listed_page_by_page(web):
    """Many files need one request for each page of the list."""
    pages, asked = web
    first = f"{BUCKET}/?list-type=2&prefix=hrrr.1%2Fconus%2Ff0"
    pages[first] = (
        "<Key>hrrr.1/conus/f01</Key><NextContinuationToken>a/b=</NextContinuationToken>"
    )
    pages[f"{first}&continuation-token=a%2Fb%3D"] = "<Key>hrrr.1/conus/f02</Key>"
    urls = [f"{BUCKET}/hrrr.1/conus/f0{i}" for i in (1, 2, 3)]
    assert list(server.Files().exist(urls).values()) == [True, True, False]
    assert len(asked) == 2


def test_bucket_that_cannot_be_listed(web):
    """The files are then checked one by one."""
    pages, _ = web
    urls = [f"{BUCKET}/hrrr.1/conus/f0{i}" for i in (1, 2, 3)]
    pages[urls[1]] = "found"
    assert list(server.Files().exist(urls).values()) == [False, True, False]


def test_web_page_is_read_once(web):
    """A folder on NOMADS costs one request, also for several runs."""
    pages, asked = web
    pages[f"{NOMADS}/"] = '<a href="a.grib2">a</a> <a href="/pub/hrrr/024/">024</a>'
    files = server.Files()
    assert files.exist([f"{NOMADS}/a.grib2"]) == {f"{NOMADS}/a.grib2": True}
    assert files.exist([f"{NOMADS}/024/"]) == {f"{NOMADS}/024/": True}
    assert files.exist([f"{NOMADS}/b.grib2"]) == {f"{NOMADS}/b.grib2": False}
    assert len(asked) == 1


def test_no_answer_is_not_the_same_as_missing(web):
    """A server that is down must not make files look unavailable."""
    pages, asked = web
    pages[f"{NOMADS}/"] = SourceUnavailableError("down")
    assert server.Files().exist([f"{NOMADS}/a"]) == {f"{NOMADS}/a": None}
    urls = [f"https://example.com/{i}" for i in range(100)]
    pages.update(dict.fromkeys(urls, "unknown"))
    assert set(server.Files().exist(urls).values()) == {None}
    assert len(asked) < 20  # It gives up early.


def test_every_model_says_what_it_is():
    """The text comes from the docstring, without the parts about Python."""
    models = server.list_models({})["models"]
    assert all(model["about"] for model in models)
    text = "\n".join(part for model in models for part in model["about"])
    assert "``" not in text
    assert "Parameters" not in text
    assert "----" not in text
    hrrr = next(model for model in models if model["name"] == "HRRR")
    assert "3-km hourly" in hrrr["about"][1]


def test_pages_do_not_stop_each_other():
    """A new job ends the one before it, but only that of the same page."""
    jobs = server.Jobs()
    series, fires = {"page": "series"}, {"page": "fires"}
    token = jobs.of("series", fires).begin()
    jobs.of("series", series).begin()
    assert jobs.of("series", fires)._newest == token
    jobs.of("series", fires).begin()
    assert jobs.of("series", fires)._newest != token
    assert "grid" in jobs
    assert "inventory" not in jobs


def test_lead_times_until_a_storm_ended():
    """Long forecasts keep every sixth hour, and none after the end."""
    run = datetime(2024, 10, 7)
    assert server.until_time({run: [0, 1, 2, 3]}, datetime(2024, 10, 7, 2)) == (
        {run: [0, 1, 2]},
        False,
    )
    steps, thinned = server.until_time({run: list(range(385))}, datetime(2024, 10, 12))
    assert thinned
    assert steps[run] == list(range(0, 121, 6))


def test_old_runs_are_not_looked_up_on_short_archives():
    """NOMADS only keeps some days, and FTPPRD takes long to say so."""
    names, now = ["nomads", "ftpprd", "aws"], datetime(2026, 1, 1)
    assert server.lasting(names, datetime(2025, 12, 31), now) == names
    assert server.lasting(names, datetime(2017, 8, 26), now) == ["aws"]
    assert server.lasting(["nomads"], datetime(2017, 8, 26), now) == ["nomads"]


def wind_field(variable, level, time="", extra="", **more):
    """Return a field as in the inventory of a file."""
    return {"variable": variable, "level": level, "time": time, "extra": extra} | more


def test_barbs_have_the_height_of_the_map():
    """Barbs of the time series map are at the level of the wind, or 10 m for gusts."""
    ten, eighty = "10 m above ground", "80 m above ground"
    fields = [
        wind_field(part, level, time)
        for level in (ten, eighty)
        for time in ("0-1 hour ave fcst", "1 hour fcst")
        for part in ("UGRD", "VGRD")
    ]

    def at(*field, **more):
        found = server.wind_with(fields, wind_field(*field, **more))
        return found and (found["level"], found["u"]["time"], found["v"]["variable"])

    now = "1 hour fcst"
    assert at("Wind speed", eighty, now, derived="speed") == (eighty, now, "VGRD")
    assert at("UGRD", ten, "0-1 hour ave fcst")[1] == "0-1 hour ave fcst"
    assert at("WIND", ten, "0-1 hour max fcst") == (ten, now, "VGRD")
    assert at("GUST", "surface", now) == (ten, now, "VGRD")
    assert at("RH", ten, now) is None
    assert at("UGRD", "500 mb", now) is None


def test_level_of_the_wind_for_the_menu(monkeypatch):
    """The menu gets the level by the name that it has in the list of levels."""
    fields = [wind_field(name, "sfc") for name in ("10u", "10v", "100u", "100v")]
    known = {"fields": fields, "winds": server.wind_levels(fields)}
    monkeypatch.setattr(server, "inventory", lambda p: known)
    found = server.wind_level({"field": wind_field("100v", "sfc")})["level"]
    assert [
        one["u"]["variable"] for one in known["winds"] if one["level"] == found
    ] == ["100u"]
    assert server.wind_level({"field": wind_field("2t", "sfc")}) == {"level": ""}


def test_barbs_of_ecmwf():
    """ECMWF has the height in the name of the variable."""
    fields = [wind_field(name, "sfc") for name in ("10u", "10v", "100u", "100v")]
    for name, u in (("100v", "100u"), ("10u", "10u"), ("10fg", "10u")):
        assert server.wind_with(fields, wind_field(name, "sfc"))["u"]["variable"] == u
    speed = wind_field("Wind speed", "100 m above ground", derived="speed")
    assert server.wind_with(fields, speed)["u"]["variable"] == "100u"


def test_view_follows_the_place_and_the_distance(monkeypatch):
    """The map keeps its view for another time, but not for another place."""
    import maps

    field = wind_field("GUST", "surface")
    known = {"fields": [field], "specials": [], "winds": []}
    monkeypatch.setattr(server, "inventory", lambda p: known)
    monkeypatch.setattr(server, "values", lambda p: {"key": "projection"})
    layer = maps.Layer(np.ma.zeros((9, 9)), (-120, -100, 30, 50), maps.PLATE)
    monkeypatch.setattr(server._layers, "get", lambda p, field: layer)

    def key(step=1, **near):
        around = {"lat": 40, "lon": -110, "reach": 200} | near
        return server.moment({"field": field, "step": step, "around": around})["key"]

    assert key() == key(step=2)
    assert len({key(), key(lat=41), key(reach=800)}) == 3


def test_terrain_is_that_of_the_first_file(monkeypatch):
    """It does not change, and many models only have it there."""
    ground = {"name": "Geopotential", "variable": "z", "level": "surface"}
    ground |= {"extra": "", "time": "anl"}
    air = ground | {"level": "500 hPa"}
    near = {"extra": "", "time": "6 hour fcst"}
    p = {"model": "IFS", "options": {}, "run": "2026-01-01 00:00", "step": 6}

    def inventory(asked):
        return {"fields": [air, ground] if asked["step"] == 0 else [air]}

    monkeypatch.setattr(server, "inventory", inventory)
    choice, field = server.find_overlay(p, "terrain", near)
    assert (choice["step"], field) == (0, ground)

    monkeypatch.setattr(server, "inventory", lambda _: {"fields": [air]})
    with pytest.raises(ValueError, match="IFS has no terrain height"):
        server.find_overlay(p, "terrain", near)


def test_fields_of_a_file_with_all_lead_times():
    """Each field says its hour, and keeps it in the file of another run."""
    import polars as pl

    one = {"variable": "MASSDEN", "level": "8 m above ground"}
    hours = [timedelta(hours=hour) for hour in range(3)]
    rows = [
        one | {"grib_message": i, "forecast_time": time} for i, time in enumerate(hours)
    ]
    fields = list(server.field_rows(pl.DataFrame(rows)))
    assert [field["time"] for field in fields] == [f"{i} hour fcst" for i in range(3)]
    assert server.same_field(fields, fields[2])["value"] == 2
    assert server.lead_of({"step": 0, "field": fields[2]}) == 2
    # A file of one lead time stays as it was.
    (alone,) = server.field_rows(pl.DataFrame(rows[1:2]))
    assert alone["time"] == ""
    assert "lead" not in alone
    assert server.lead_of({"step": 6, "field": alone}) == 6


def test_index_as_text(web, monkeypatch):
    """The index of a server is not changed. Without one, there is a list of the fields."""
    from types import SimpleNamespace

    import polars as pl

    row = {"grib_message": 1, "start_byte": 0, "variable": "TMP", "level": "surface"}
    rows = pl.DataFrame([row | {"forecast_time": "6 hour fcst"}])
    model = SimpleNamespace(inventory=lambda: rows, _index=("aws", f"{BUCKET}/a.idx"))
    monkeypatch.setattr(server, "one_file", lambda _: model)
    monkeypatch.setattr(server, "_keep_scan", lambda *_: None)
    web[0][f"{BUCKET}/a.idx"] = "1:0:as it is\n"
    p = {"model": "HRRR", "run": "2026-12-26 12:00", "step": 6}
    assert server.index_text(p) == {"name": "a.idx", "text": "1:0:as it is\n"}
    model._index = ("headers", f"{BUCKET}/a.grib2")
    made = server.index_text(p)
    assert made["name"] == "a.grib2.txt"
    first, second = made["text"].splitlines()
    assert first.startswith("# This file has no index.")
    assert second == "1:0:d=2026122612:TMP:surface:6 hour fcst:"
    table = server.index_table(p)
    assert (table["made"], table["name"]) == (True, "a.grib2")
    ((row,),) = [table["rows"]]
    assert (row["value"], row["start"], row["variable"]) == (1, 0, "TMP")


def test_a_file_with_all_lead_times_is_like_one_for_each(monkeypatch):
    """Every hour has its own fields, and the file is only read once."""
    from types import SimpleNamespace

    import polars as pl

    from herbie.v2._errors import DataNotFoundError

    row = {"variable": "TMP", "level": "2 m above ground"}
    hours = [1, 2, 5]
    rows = pl.DataFrame(
        [
            row | {"grib_message": i, "forecast_time": timedelta(hours=hour)}
            for i, hour in enumerate(hours)
        ]
    )
    read = []
    file = SimpleNamespace(inventory=lambda: read.append(1) or rows)
    monkeypatch.setattr(server, "one_file", lambda _: file)
    monkeypatch.setattr(server, "_leads", {})
    monkeypatch.setattr(server, "_tables", server.Kept(4))
    p = {"model": "NDFD", "options": {}, "run": "2026-12-26 12:00"}
    run = datetime(2026, 12, 26, 12)
    assert server.steps_of(p, run) is None
    server.find_leads(p, [run])
    assert server.steps_of(p, run) == hours
    known = server.inventory(p | {"step": 5})
    assert [(f["value"], f["time"]) for f in known["fields"]] == [(2, "")]
    assert known["steps"] == hours
    with pytest.raises(DataNotFoundError, match="no F003"):
        server.inventory(p | {"step": 3})
    assert len(read) == 1
    # Another run probably has the same ones, and Smoke always has.
    assert server.steps_of(p, run - timedelta(hours=1)) == hours
    assert server.steps_of(p | {"model": "Smoke"}, run) == list(range(52))
