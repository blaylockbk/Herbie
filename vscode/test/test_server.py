"""Test python/server.py without the network."""

import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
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
    monkeypatch.setattr(server.Files, "silent", {})
    monkeypatch.setattr(server.Files, "answered", {})
    monkeypatch.setattr(server.Files, "strikes", Counter())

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


def test_a_silent_server_can_rest(web):
    """It is not asked again for a while, unless no server answers at all."""
    pages, asked = web
    pages[f"{NOMADS}/"] = SourceUnavailableError("down")
    for _ in range(2):
        assert server.Files().exist([f"{NOMADS}/a"]) == {f"{NOMADS}/a": None}
    assert len(asked) == 2
    urls = ["https://example.com/1", f"{NOMADS}/a"]
    for expected in (4, 5):  # The second time, only the other server is asked.
        assert list(server.Files().exist(urls).values()) == [False, None]
        assert len(asked) == expected


def test_one_failure_does_not_silence_a_server(web):
    """Any request can fail once, also at a server that works."""
    pages, asked = web
    pages[f"{NOMADS}/"] = '<a href="a">a</a>'
    pages[f"{NOMADS}/1/"] = SourceUnavailableError("busy")
    assert server.Files().exist([f"{NOMADS}/a", f"{NOMADS}/1/b"])[f"{NOMADS}/a"]
    assert server.Files().exist([f"{NOMADS}/a"]) == {f"{NOMADS}/a": True}
    assert len(asked) == 3


def test_a_folder_with_a_whole_run(web):
    """The folder is there before its files, and later hours can have other fields."""
    from herbie.v2 import NAVGEM_GODAE

    pages, asked = web
    run = datetime.now().replace(hour=6, minute=0, second=0, microsecond=0)
    sources = {s: NAVGEM_GODAE(run, s).SOURCES["godae"] for s in (0, 144, 150, 177)}
    folder = sources[0].url
    names, wind, flux = (folder + x for x in (server.FILE_LIST, *server.IN_EVERY_STEP))

    def link(step, name):
        file = f"US058GMET-GR1mdl.0018_0056_{step:03d}00F0OF{run:%Y%m%d%H}_{name}"
        return f'<a href="{file}">x</a>'

    pages |= {folder: "found", wind: "", flux: ""}
    assert set(server.Files().in_folder(sources).values()) == {False}
    ten = "0105_000100-000000wnd_ucmp"
    pages[wind] = link(0, ten) + link(144, ten)
    pages[flux] = link(150, "0001_000000-000000ir_flux")
    found = {0: True, 144: True, 150: True, 177: False}
    assert server.Files().in_folder(sources) == found
    pages[flux] = SourceUnavailableError("down")
    assert server.Files().in_folder(sources) == found | {150: None, 177: None}
    asked.clear()
    pages[wind] = "".join(link(step, ten) for step in sources)
    assert all(server.Files().in_folder(sources).values())
    assert asked == [names, wind]
    # An old run has a list of its files, so nothing else is asked.
    old = {s: NAVGEM_GODAE("2026-10-15 06:00", s).SOURCES["godae"] for s in (0, 150)}
    pages[old[0].url + server.FILE_LIST] = (
        "452K US058GMET-GR1mdl.0018_0056_00000F0OF2026101506_0001_000000-000000pres"
    )
    asked.clear()
    assert server.Files().in_folder(old) == {0: True, 150: False}
    assert len(asked) == 1


def test_the_grid_looks_into_a_folder_with_a_whole_run(web):
    """Otherwise all lead times would seem to be there as soon as a run begins."""
    pages, _ = web
    grid = server.Grid()
    told = []
    p = {"model": "NAVGEM_GODAE", "date": "2026-10-20", "days": 1, "steps": "0-6/3"}
    run = "https://nrlgodae1.nrlmry.navy.mil/ftp/outgoing/fnmoc/models/navgem_0.5/2026/"
    pages[f"{run}2026102000/"] = "found"
    pages[f"{run}2026102000/{server.FILE_LIST}"] = (
        "452K US058GMET-GR1mdl.0018_0056_00300F0RL2026102000_0105_000100-000000wnd_ucmp"
    )
    grid(p | {"token": grid.begin()}, told.append)
    cells = {item["run"]: item["cells"] for item in told if "cells" in item}
    assert cells["2026-10-20 00:00"] == {0: "missing", 3: "available", 6: "missing"}
    assert set(cells["2026-10-20 12:00"].values()) == {"missing"}


def test_a_file_with_several_hours_shows_the_one_of_its_box(monkeypatch):
    """Otherwise, all maps of a movie would have the same hour."""
    from herbie.v2 import DataNotFoundError

    hours = [timedelta(hours=hour) for hour in (3, 6, 3, 6)]
    names = ["TMP", "TMP", "GUST", "GUST"]
    rows = pl.DataFrame({"variable": names, "forecast_time": hours})
    monkeypatch.setattr(server, "all_rows", lambda _: rows)
    p = {"model": "AROME", "options": {}, "run": "2026-12-20 00:00", "step": 6}
    own = server.rows_of(p)
    assert own["variable"].to_list() == ["TMP", "GUST"]
    assert set(own["forecast_time"]) == {timedelta(hours=6)}
    with pytest.raises(DataNotFoundError, match="F004"):
        server.rows_of(p | {"step": 4})
    assert len(server.rows_of(p | {"model": "HRRR"})) == 4


def test_rows_of_a_day():
    """The grid shows as many days as fill it."""
    from herbie.v2 import GFS, MRMS, RTMA

    assert [server.rows_per_day(model) for model in (GFS, RTMA, MRMS)] == [4, 1, 24]
    runs = [server.runs_per_day(model) for model in (GFS, RTMA, MRMS)]
    assert runs == [4, 24, 720]


def test_a_run_that_is_not_there_costs_few_requests(web):
    """Some servers cannot be listed, and a new run has hundreds of files."""
    pages, asked = web
    urls = [f"https://example.com/{i}" for i in range(209)]
    assert set(server.Files().exist(urls).values()) == {False}
    assert len(asked) < 12
    # The first files of a run are there before the others.
    pages.update(dict.fromkeys(urls[:2], "found"))
    assert list(server.Files().exist(urls).values()) == [True] * 2 + [False] * 207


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
    made = {model["name"]: (model["origin"], model["originName"]) for model in models}
    assert made["HRRR"][0] == "NOAA"
    assert made["NAEFS"][0] == "NOAA + ECCC"
    assert made["NAEFS"][1].endswith("and Environment and Climate Change Canada")
    types = {model["name"]: model["types"] for model in models}
    assert types["HRRR"] == ["Regional"]
    assert types["AIFS"] == ["Global", "AI"]
    assert types["RTMA"] == ["Regional", "Analysis"]


def test_a_model_that_does_not_say_who_makes_it():
    """Models of plugins may not, and theirs can be anyone."""
    nobody, somebody = SimpleNamespace(), SimpleNamespace(MODEL_ORIGIN="My Lab")
    assert server.origin(nobody) == {"origin": "", "originName": ""}
    assert server.origin(somebody) == {"origin": "My Lab", "originName": "My Lab"}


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


@pytest.mark.parametrize(("days", "expected"), [(0, "missing"), (9, "unknown")])
def test_grid_does_not_wait_for_slow_providers(monkeypatch, days, expected):
    """The first provider is told at once, and a new file is missing if others are silent."""
    grid = server.Grid()
    told = []
    answers = {"aws": {0: True, 1: False}, "azure": {0: None, 1: None}}

    class Files:
        def exist(self, urls):
            if any("azure" in url for url in urls):
                assert [item["cells"] for item in told] == [
                    {0: "available", 1: "missing"}
                ]
            return {url: answers[url.split()[0]][int(url.split()[1])] for url in urls}

    def make(p, run, step, **_):
        sources = {name: SimpleNamespace(url=f"{name} {step}") for name in answers}
        return SimpleNamespace(SOURCES=sources, local_path=Path("none"))

    monkeypatch.setattr(server, "make", make)
    p = {"model": "HRRR", "token": grid.begin()}
    run = datetime(2026, 1, 1)
    result = grid._one_run(
        p, run, [0, 1], list(answers), Files(), told.append, recent=days == 0
    )
    assert told[0]["more"]
    assert "more" not in result
    assert result["cells"] == {0: "available", 1: expected}
    assert result["where"] == {0: "aws"}


def test_terrain_of_a_member_can_be_that_of_the_forecast(monkeypatch):
    """The files of the members of the IFS do not have it."""
    ground = {"name": "Geopotential", "variable": "z", "level": "surface"}
    ground |= {"extra": "", "time": "anl"}
    p = {"model": "IFS", "options": {"product": "enfo"}, "member": 3}
    p |= {"run": "2026-01-01 00:00", "step": 6}
    monkeypatch.setattr(
        server,
        "inventories",
        lambda asked: iter([(asked, [] if "member" in asked else [ground])]),
    )
    choice, field = server.find_overlay(p, "terrain", {"extra": "", "time": ""})
    assert field == ground
    assert (choice["step"], choice["options"]) == (0, {})


def test_archive_of_ncei_is_listed_like_a_bucket(web):
    """It has no web pages with its folders."""
    pages, asked = web
    root = f"https://{server.NCEI_STORE}"
    pages[f"{root}?list-type=2&prefix=rap%2Ff0"] = "<Key>rap/f01</Key>"
    urls = [f"{root}rap/f0{i}" for i in (1, 2, 3)]
    assert list(server.Files().exist(urls).values()) == [True, False, False]
    assert len(asked) == 1


def test_radar_scans_are_those_of_the_server(monkeypatch):
    """Their names have seconds, so that they cannot be predicted."""
    from herbie.v2 import MRMS

    day = datetime(2026, 12, 20)
    name = "MRMS_MergedReflectivityQCComposite_00.50_{:%Y%m%d-%H%M%S}.grib2.gz"
    times = [day + timedelta(minutes=2 * i, seconds=37) for i in range(40)]
    monkeypatch.setattr(MRMS, "_list", lambda *_: [name.format(time) for time in times])
    monkeypatch.setattr(MRMS, "_local_names", lambda _: [name.format(times[1])])
    p = {"model": "MRMS", "options": {}}
    found, local = server.scans(p, ["aws"], day, day + timedelta(hours=1))
    assert list(found)[:2] == [day, day + timedelta(minutes=2)]
    assert len(found) == 30  # None is from the future.
    assert local == {day + timedelta(minutes=2)}
    assert server.scans({"model": "HRRR", "options": {}}, ["aws"], day, day) is None


@pytest.mark.parametrize(
    ("asked", "first", "last", "days"),
    [
        ({"days": 2}, "19 00:00", "20 05:10", 2),
        ({"hours": 3}, "20 02:12", "20 05:10", 1),
        ({"hours": 12}, "19 17:12", "20 05:10", 2),
        ({"hours": 3, "end": "2026-12-20 04:00"}, "20 01:02", "20 04:00", 1),
        # An end in the future is now, and a past day ends at midnight.
        ({"hours": 1, "end": "2026-12-20 23:00"}, "20 04:12", "20 05:10", 1),
        ({"hours": 6, "date": "2026-12-19"}, "19 18:00", "19 23:58", 1),
    ],
)
def test_the_grid_can_have_some_hours(asked, first, last, days):
    """Those of the radar have a scan every two minutes."""
    now = datetime(2026, 12, 20, 5, 11)
    dates, after, until = server.time_frame(
        {"date": "2026-12-20", "days": 1} | asked, now
    )
    scans = (datetime(2026, 12, 18) + timedelta(minutes=2 * i) for i in range(2160))
    found = [f"{time:%d %H:%M}" for time in scans if after < time <= until]
    assert (found[0], found[-1], len(dates)) == (first, last, days)


def test_the_hours_of_radar_scans_are_all_there(monkeypatch):
    """They are not thinned, also if they begin on the day before."""

    def scans(p, order, day, now):
        times = [day + timedelta(minutes=2 * i) for i in range(720)]
        return dict.fromkeys(times, "aws"), set()

    monkeypatch.setattr(server, "scans", scans)
    grid, told = server.Grid(), []
    p = {"model": "MRMS", "date": "2026-10-20", "days": 1, "provider": "any"}
    p |= {"hours": 12, "end": "2026-10-20 06:00"}
    grid(p | {"token": grid.begin()}, told.append)
    runs = told[0]["runs"]
    assert (runs[0], runs[-1]) == ("2026-10-20 06:00", "2026-10-19 18:02")
    assert len(runs) == 360
    assert not told[0]["thinned"]
    told.clear()
    grid(p | {"hours": 36, "token": grid.begin()}, told.append)
    assert told[0]["thinned"] == "scans"
    assert len(told[0]["runs"]) == pytest.approx(36 * 6, abs=1)


def test_many_radar_scans_are_thinned():
    """Two days of them are more than a thousand; one of every 10 minutes stays."""
    day = datetime(2026, 12, 20)
    days = [
        ({day + timedelta(days=i, minutes=2 * n): "aws" for n in range(720)}, set())
        for i in (0, 1)
    ]
    told = []
    server.Grid._tell_scans(days, ["aws"], "any", told.append)
    assert told[0]["thinned"] == "scans"
    assert len(told[0]["runs"]) == 2 * 24 * 6
    told.clear()
    server.Grid._tell_scans(days[:1], ["aws"], "any", told.append)
    assert not told[0]["thinned"]
    assert len(told) == 1 + 720


def test_chosen_lead_times_are_those_that_a_run_has():
    """Most runs of the HRRR end after 18 hours, so nobody has to ask for hour 24."""
    p = {"model": "HRRR", "options": {}}
    run = datetime(2026, 12, 20, 1)
    assert server.lead_times(p, run, [0, 12, 24]) == [0, 12]
    assert server.lead_times(p, run, [100]) == [100]


@pytest.mark.parametrize(
    ("model", "options", "expected"),
    [
        ("AQM", {}, True),
        ("AQM", {"product": "max_8hr_o3"}, False),
        ("ETSS", {"product": "max.stormtide"}, False),
        ("PETSS", {"period": "6hr_inc_agl"}, True),
        ("GLWU", {"product": "grlc_2p5km_sr"}, True),
    ],
)
def test_lead_times_in_one_file_depend_on_the_product(model, options, expected):
    """Some products have one value for a day or for the run."""
    leads = server.usual_leads({"model": model, "options": options})
    assert (leads is not None) == expected


def test_lead_times_can_be_words():
    """Some files without an index say "24 hour fcst"."""
    import polars as pl

    rows = pl.DataFrame({"forecast_time": ["anl", "24 hour fcst"]})
    found = server.with_hours(rows)["forecast_time"].to_list()
    assert found == [timedelta(0), timedelta(hours=24)]


def test_nothing_is_derived_from_a_spread():
    """The spread of U and V does not give a wind."""
    fields = [{"variable": name} for name in ("UGRD", "VGRD")]
    for options in ({"product": "efi"}, {"member": "spr"}):
        found = server.with_derived(fields, options)
        assert found == {"fields": fields, "winds": [], "specials": []}


@pytest.mark.parametrize("units", ["J kg-1", "J kg**-1"])
def test_no_cape_is_not_a_value(units):
    """The Canadian models write -999 where there is no CAPE."""
    import maps
    import xarray as xr

    places = {"latitude": [40.0, 41.0], "longitude": [250.0, 251.0]}
    da = xr.DataArray([[5.0, -999.0], [1.0, 2.0]], places, ("latitude", "longitude"))
    da.attrs = {"units": units, "GRIB_Ny": 2, "GRIB_Nx": 2}
    assert maps.layer(da).values.min() == 1


def test_grid_without_places_says_so():
    """Files on the native grid of the RAP do not tell where their points are."""
    import maps
    import xarray as xr

    with pytest.raises(ValueError, match="Choose another product"):
        maps.layer(xr.DataArray([[1.0, 2.0]], dims=("y", "x")))
