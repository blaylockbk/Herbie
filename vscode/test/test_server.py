"""Test python/server.py without the network."""

import sys
from datetime import datetime
from pathlib import Path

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
