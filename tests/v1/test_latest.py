"""The newest file, and files that are not there yet."""

from __future__ import annotations

import itertools
from types import SimpleNamespace

import pandas as pd
import pytest

import herbie.latest
from herbie import HerbieLatest, HerbieWait

from ..fake_grib import GLOBAL_GRID, publish

GFS = "https://noaa-gfs-bdp-pds.s3.amazonaws.com/{0:gfs.%Y%m%d/%H/atmos/gfs.t%Hz}"


@pytest.fixture
def checks(monkeypatch):
    """Replace ``Herbie`` by files that appear later, and return all checks.

    The file is there at the second check, and its index at the fourth.
    """
    made = []

    def fake_herbie(run, **options):
        made.append(run)
        return SimpleNamespace(
            grib_source="aws",
            grib="file" if len(made) >= 2 else None,
            idx="index" if len(made) >= 4 else None,
        )

    monkeypatch.setattr(herbie.latest, "Herbie", fake_herbie)
    monkeypatch.setattr(herbie.latest.time, "sleep", lambda seconds: None)
    return made


@pytest.mark.parametrize(
    ("for_index", "expected"),
    # Also with the index (#569), and without one more check at the end.
    [(False, (2, "file", None)), (True, (4, "file", "index"))],
)
def test_waiting(checks, for_index, expected):
    """Until the file is there."""
    H = HerbieWait("2026-01-01", model="gfs", wait_for_index=for_index)
    assert (len(checks), H.grib, H.idx) == expected


def test_waiting_ends(monkeypatch):
    """With an error, if the file does not appear."""
    slept = []
    monkeypatch.setattr(herbie.latest.time, "sleep", slept.append)
    with pytest.raises(TimeoutError, match="did not find data in time"):
        HerbieWait("2024-01-01", model="gfs", wait_for="0s", check_interval="7s")
    assert slept == [7]


def test_local_files_need_no_index(monkeypatch):
    """It is made from the file when it is needed."""
    local = SimpleNamespace(grib_source="local", grib="/data/file.grib2", idx=None)
    monkeypatch.setattr(herbie.latest, "Herbie", lambda *a, **k: local)
    assert HerbieWait("2026-01-01", model="gfs", wait_for_index=True) is local


def test_waiting_for_the_hour_of_the_call(checks, monkeypatch):
    """Not for that of the import."""

    class Later(pd.Timestamp):
        def __new__(cls, *args, **kwargs):
            return pd.Timestamp("2030-01-02 03:45", tz=kwargs.get("tz"))

    monkeypatch.setattr(
        herbie.latest, "pd", SimpleNamespace(Timestamp=Later, Timedelta=pd.Timedelta)
    )
    HerbieWait(model="gfs")
    assert set(checks) == {pd.Timestamp("2030-01-02 03:00")}


@pytest.mark.parametrize(
    ("model", "freq"),
    [
        ("hrrr", "1h"),
        ("hrrrak", "3h"),
        ("nbm", "1h"),
        ("rtma", "1h"),
        ("rtma_ak", "1h"),
        ("rtma_ru", "15min"),
        ("gfs", "6h"),
    ],
)
@pytest.mark.parametrize("options", [{}, {"valid_date": "2030-01-01"}], ids=str)
def test_every_run_is_tried(monkeypatch, capsys, model, freq, options):
    """One after the other, so that the newest cannot be skipped."""
    runs = []

    def nothing(date, **kwargs):
        runs.append(date)
        return SimpleNamespace(grib=None)

    monkeypatch.setattr(herbie.latest, "Herbie", nothing)
    with pytest.raises(TimeoutError):
        HerbieLatest(model=model, periods=3, **options)
    assert len(runs) == 3
    assert runs[0] == runs[0].floor(freq)
    assert {a - b for a, b in itertools.pairwise(runs)} == {pd.Timedelta(freq)}
    assert capsys.readouterr().out == ""


@pytest.mark.filterwarnings("ignore:Timestamp.utcnow")
def test_the_newest_file(web):
    """The one before the current run, if that is not published yet."""
    now = pd.Timestamp.now("utc").tz_localize(None).floor("6h")
    run = now - pd.Timedelta("6h")
    url = GFS.format(run) + ".pgrb2.0p25.f000"
    publish(web, url, run.to_pydatetime(), 0, grid=GLOBAL_GRID)
    H = HerbieLatest(model="gfs", priority="aws")
    assert (H.date, H.grib) == (run, url)
    H = HerbieLatest(model="gfs", priority="aws", valid_date=run)
    assert (H.date, H.fxx) == (run, 0)
