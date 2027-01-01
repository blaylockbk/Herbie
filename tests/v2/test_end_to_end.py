"""From a date to a value on the map, with the real templates and real GRIB messages.

The files are at their real addresses, but small and on this computer, see
``tests/fake_internet.py``. ``tests/live`` does the same with the real servers.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest
import requests

import herbie
from herbie.v2 import AIFS, GEFS, GFS, HRRR, IFS, NBM, RTMA, Herbie, cli

from ..fake_grib import GLOBAL_GRID, HRRR_GRID, TMP_2M, publish

RUN = datetime(2024, 3, 1, 12)
T2M = "TMP:2 m above ground"


@pytest.fixture(autouse=True)
def save_dir(settings, tmp_path):
    """Save files in a new folder, and say nothing."""
    settings.update(save_dir=str(tmp_path / "data"), verbose=False)
    return tmp_path / "data"


def put(web, H, **options):
    """Publish the file of *H* on its first server, and return the messages."""
    first = next(iter(H.SOURCES.values()))
    return publish(web, first.url, H.date, H.step, **options)


CASES = [
    (HRRR, {"product": "sfc"}, HRRR_GRID),
    (GFS, {"product": "pgrb2.0p25"}, GLOBAL_GRID),
    (GEFS, {"member": 3}, GLOBAL_GRID),
    (NBM, {}, HRRR_GRID),
    (RTMA, {"step": 0}, HRRR_GRID),
    (IFS, {"product": "oper"}, GLOBAL_GRID),
    (AIFS, {"date": "2025-12-01 12:00"}, GLOBAL_GRID),
]


@pytest.mark.parametrize("engine", ["cfgrib", "gribberish"])
@pytest.mark.parametrize(
    ("model", "options", "grid"), CASES, ids=[case[0].__name__ for case in CASES]
)
def test_from_a_date_to_a_value(web, model, options, grid, engine):
    """Find, search, download and open a field, and look up a place."""
    pytest.importorskip(engine)
    H = model(**{"date": RUN, "step": 6} | options)
    messages = put(web, H, grid=grid)

    assert H
    assert H.grib == next(iter(H.SOURCES.values())).url
    assert H.inventory().height == len(messages)
    # The words of NCEP also find the fields of ECMWF.
    assert H.inventory(T2M).height == 1
    assert H.download(T2M).read_bytes() == messages[2]

    ds = H.xarray(T2M, engine=engine)
    if engine == "gribberish":  # One group for each kind of level and time.
        ds = ds.leaves[0].to_dataset()
    values = next(iter(ds.data_vars.values())).squeeze()
    if engine == "cfgrib":
        assert ds.valid_time.values == np.datetime64(H.valid_date)
    distance = abs(values.latitude - 40) + abs(values.longitude % 360 - 260)
    nearest = values.isel(distance.argmin(...))
    expected = TMP_2M.at(nearest.latitude, nearest.longitude % 360)
    assert float(nearest) == pytest.approx(float(expected), abs=1e-2)


def test_an_ensemble_over_time(web, tmp_path):
    """Two runs, three lead times and two members become one dataset or file."""
    runs = [RUN, RUN + timedelta(hours=6)]
    H = GEFS(runs, [0, 6, 12], member=[1, 2])
    for one in H:
        put(web, one, grid=GLOBAL_GRID)

    assert len(H) == 12
    assert H.inventory(T2M).height == 12
    file = H.write_grib(tmp_path / "all.grib2", T2M)
    assert file.read_bytes().count(b"7777") == 12
    ds = H.xarray(T2M)
    assert {name: ds.sizes[name] for name in ("time", "step", "member")} == {
        "time": 2,
        "step": 3,
        "member": 2,
    }
    assert ds.t2m.notnull().all()


def test_a_missing_run_leaves_the_rest(web):
    """As happens when the newest run is not complete."""
    H = HRRR(RUN, range(4))
    for one in H[:3]:
        put(web, one)
    with pytest.warns(UserWarning, match="F03"):
        ds = H.xarray(T2M)
    assert ds.sizes["step"] == 3


def test_the_newest_run(web):
    """``latest()`` goes back until there is a file."""
    now = datetime.now(UTC).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    old = HRRR(now - timedelta(days=1))
    put(web, old)
    newest = HRRR.latest(look_back="30h")
    assert newest.date == old.date
    assert newest.grib == old.SOURCES["aws"].url


def test_another_server_takes_over(web):
    """If the first is down, or does not have the file."""
    H = HRRR(RUN, 6)
    google = H.SOURCES["google"].url
    publish(web, google, RUN, 6)
    assert HRRR(RUN, 6).resolve().grib == google

    web.take_down("noaa-hrrr-bdp-pds.s3.amazonaws.com", requests.ConnectTimeout())
    again = HRRR(RUN, 6).resolve()
    assert again.grib == google
    assert again.xarray(T2M).t2m.notnull().all()


# ── The command ────────────────────────────────────────────────────────────


def test_the_command(web, capsys, tmp_path):
    """The same from a terminal."""
    H = HRRR(RUN, 6)
    messages = put(web, H)
    options = ["-m", "hrrr", "-d", "2024-03-01T12:00", "-f", "6"]

    def run(*args: str) -> str:
        assert cli.main([args[0], *options, *args[1:]]) == 0
        return capsys.readouterr().out

    assert run("data") == H.SOURCES["aws"].url + "\n"
    assert "TMP" in run("inventory", "--subset", T2M)
    assert json.loads(run("sources"))["aws"] == H.SOURCES["aws"].url
    file = Path(run("download", "--subset", T2M, "-o", str(tmp_path)).strip())
    assert file.is_relative_to(tmp_path)
    assert file.read_bytes() == messages[2]


# ── v1 and v2 agree ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("model", "options"),
    [
        ("hrrr", {"product": "sfc"}),
        ("hrrr", {"product": "prs"}),
        ("gfs", {"product": "pgrb2.0p25"}),
        ("gefs", {"product": "atmos.5", "member": 5}),
        ("rap", {}),
        ("nbm", {}),
        ("rtma", {}),
        ("urma", {}),
        ("ifs", {"product": "oper"}),
        ("ifs", {"product": "enfo"}),
        ("aifs", {"date": datetime(2025, 12, 1)}),
    ],
)
def test_the_addresses_are_the_same(web, model, options):
    """The first server has the file, whichever API is used."""
    options = {"date": RUN} | options
    v1 = herbie.Herbie(model=model, fxx=6, verbose=False, **options)
    v2 = Herbie[model](step=0 if model in ("rtma", "urma") else 6, **options)
    same = v1.SOURCES.keys() & v2.SOURCES.keys()
    assert {"aws"} <= same
    assert {name: v2.SOURCES[name].url for name in same} == {
        name: v1.SOURCES[name] for name in same
    }


@pytest.mark.parametrize("search", [T2M, ":(?:TMP|RH):2 m", ":500 mb:", None])
def test_the_files_are_the_same(web, tmp_path, search):
    """Byte for byte, for parts and for the whole file."""
    new = HRRR(RUN, 6)
    put(web, new)
    old = herbie.Herbie(RUN, fxx=6, verbose=False, save_dir=tmp_path / "v1")
    if search is not None:
        assert new.inventory(search)["start_byte"].to_list() == (
            old.inventory(search).start_byte.tolist()
        )
    assert new.download(search).read_bytes() == old.download(search).read_bytes()


def test_the_datasets_are_the_same(web, tmp_path):
    """The same values at the same places."""
    new = HRRR(RUN, 6)
    put(web, new)
    old = herbie.Herbie(RUN, fxx=6, verbose=False, save_dir=tmp_path / "v1")
    a, b = new.xarray(T2M, engine="cfgrib"), old.xarray(T2M)
    assert (a.t2m.values == b.t2m.values).all()
    assert a.valid_time.values == b.valid_time.values
    for name in ("latitude", "longitude"):
        assert a[name].values == pytest.approx(b[name].values)


def test_filters_of_polars_find_the_same_fields(web):
    """As the text that v1 also takes."""
    H = HRRR(RUN, 6)
    put(web, H)
    filters = (pl.col("variable") == "TMP") & (pl.col("level") == "2 m above ground")
    assert H.download(filters).read_bytes() == H.download(T2M).read_bytes()
