"""Many files at once: ``FastHerbie`` and ``Herbie_latest``.

``test_end_to_end.py`` reads real GRIB files. Here, most tests use a stand-in for
``Herbie``, as they are about which files are asked for and how they are put together.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import xarray as xr

import herbie.fast
from herbie import FastHerbie
from herbie.fast import Herbie_latest

DATES = pd.date_range("2022-01-01", periods=3, freq="6h")
FXX = [0, 1, 2]
JAN_1 = pd.Timestamp("2024-01-01 06:00")


@pytest.fixture
def missing(monkeypatch) -> set:
    """Replace ``Herbie``, and return the set of files that do not exist."""
    absent = set()

    class FakeHerbie:
        def __init__(self, date, fxx=0, **kwargs):
            self.date, self.fxx = pd.to_datetime(date), fxx
            gone = (self.date, fxx) in absent or "all" in absent
            self.grib = None if gone else f"{self.date:%Y%m%d%H}_f{fxx:02d}.grib2"

        def download(self, search=None, **kwargs):
            return Path(self.grib)

        def xarray(self, search, **kwargs):
            step = pd.Timedelta(hours=self.fxx)
            data = np.full((2, 2), value(self.date, self.fxx), dtype="float32")
            return xr.Dataset(
                {"t2m": (("y", "x"), data, {"GRIB_typeOfLevel": "surface"})},
                coords={
                    "time": self.date,
                    "step": step,
                    "surface": 0.0,
                    "valid_time": ((), self.date + step, {"standard_name": "time"}),
                },
            )

    monkeypatch.setattr("herbie.fast.Herbie", FakeHerbie)
    return absent


def value(date, fxx):
    """Return the number that the stand-in has for a file."""
    return DATES.get_loc(date) * 10 + fxx


# ── Which files ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("dates", "fxx", "expected"),
    [
        # A text is one date, not a list of letters.
        ("2024-01-01 06:00", [0, 1], [(JAN_1, 0), (JAN_1, 1)]),
        (datetime(2024, 1, 1, 6), range(2), [(JAN_1, 0), (JAN_1, 1)]),
        (JAN_1, 6, [(JAN_1, 6)]),
        ([str(DATES[1]), str(DATES[0])], 6, [(DATES[0], 6), (DATES[1], 6)]),
        ([], [0], []),
        (["2024-01-01"], [], []),
    ],
)
def test_dates_and_lead_times(missing, dates, fxx, expected):
    """One or several of each; the result is sorted by date and lead time."""
    FH = FastHerbie(dates, fxx=fxx)
    assert [(H.date, H.fxx) for H in FH.objects] == expected
    assert FH.tasks == len(FH) == len(expected)
    assert len(FH.download()) == len(expected)


def test_the_table_of_files(missing):
    """One row for each run and one column for each lead time."""
    df = FastHerbie(DATES, fxx=range(2)).df()
    assert df.shape == (3, 2)
    assert df.columns.tolist() == ["F00", "F01"]


@pytest.mark.parametrize(
    ("dates", "fxx"),
    [
        (DATES, [0, 6]),
        (DATES[::-1], [0, 6]),
        ([str(date) for date in DATES], [6, 0]),
        (DATES[::-1], range(6, -1, -3)),
    ],
)
def test_the_table_has_each_file_in_its_place(missing, dates, fxx):
    """It keeps the order that was given, but the objects are sorted (#598)."""
    df = FastHerbie(dates, fxx=fxx).df()
    assert list(df.index) == list(dates)
    assert list(df.columns) == [f"F{step:02d}" for step in fxx]
    for date in dates:
        for step in fxx:
            H = df.loc[date, f"F{step:02d}"]
            assert (H.date, H.fxx) == (pd.to_datetime(date), step)


def test_the_table_without_an_object(missing, monkeypatch):
    """One that could not be made leaves only its own place empty (#598)."""

    class FailsOnce(herbie.fast.Herbie):
        def __init__(self, date, fxx=0, **kwargs):
            super().__init__(date, fxx, **kwargs)
            if (self.date, fxx) == (DATES[0], 0):
                raise ValueError("no such file")

    monkeypatch.setattr("herbie.fast.Herbie", FailsOnce)
    df = FastHerbie(DATES, fxx=[0, 6]).df()
    assert df.loc[DATES[0], "F00"] is None
    assert df.isna().sum().sum() == 1
    for date in DATES[1:]:
        assert df.loc[date, "F00"].date == date
    assert df.loc[DATES[0], "F06"].fxx == 6


def test_the_default_lead_time_is_not_shared(missing):
    """A change in one object once changed all later ones."""
    FastHerbie("2024-01-01").fxx.append(12)
    assert FastHerbie("2024-01-02").fxx == [0]


@pytest.mark.parametrize(
    ("dates", "fxx", "message"),
    [
        ("2024-01-01", True, "fxx must be"),
        ("2024-01-01", False, "fxx must be"),
        ("2024-01-01", "0", "fxx must be"),
        ({"2024-01-01"}, 0, "DATES must be"),
    ],
)
def test_mistakes_are_refused(dates, fxx, message):
    """A boolean is a number for Python, but not a lead time."""
    with pytest.raises(ValueError, match=message):
        FastHerbie(dates, fxx=fxx)


def test_no_file_exists(missing):
    """An empty list instead of an error."""
    missing.add("all")
    FH = FastHerbie(DATES, fxx=0)
    assert (len(FH.file_exists), len(FH.file_not_exists)) == (0, 3)
    assert FH.download() == []


def test_herbie_latest(missing):
    """The newest file of the last hours."""
    H = Herbie_latest(n=2, freq="1h", fxx=6)
    now = pd.Timestamp.now("utc").tz_localize(None)
    assert H.fxx == 6
    assert now - H.date < pd.Timedelta("1h 5min")


# ── One dataset, although files are missing ────────────────────────────────


@pytest.mark.parametrize(
    "absent",
    [
        [],
        [(0, 1)],
        [(1, 0)],
        [(2, 2)],
        # Only one file is left for a lead time.
        [(1, 2), (2, 2)],
        [(0, 0), (1, 0)],
        # Only one file is left for a run.
        [(1, 0), (1, 2)],
        # As many files as two full runs.
        [(0, 0), (1, 1), (2, 2)],
    ],
)
@pytest.mark.parametrize("threads", [None, 2])
def test_missing_files(missing, absent, threads):
    """They are NaN, and all others keep their run and lead time."""
    missing |= {(DATES[i], fxx) for i, fxx in absent}
    ds = FastHerbie(DATES, fxx=FXX).xarray("TMP:2 m", max_threads=threads)

    assert list(ds.time.values) == list(DATES.values)
    assert list(ds.step.values) == [np.timedelta64(fxx, "h") for fxx in FXX]
    assert ds.valid_time.attrs == {"standard_name": "time"}
    for date in DATES:
        for fxx in FXX:
            step = pd.Timedelta(hours=fxx)
            point = ds.sel(time=date, step=step)
            assert point.valid_time == np.datetime64(date + step)
            if (date, fxx) in missing:
                assert point.t2m.isnull().all()
            else:
                assert (point.t2m == value(date, fxx)).all()


def test_a_run_or_a_lead_time_without_files_is_left_out(missing):
    """It has no data at all."""
    missing |= {(DATES[1], fxx) for fxx in FXX} | {(date, 1) for date in DATES}
    ds = FastHerbie(DATES, fxx=FXX).xarray("TMP:2 m")
    assert list(ds.time.values) == [DATES[0], DATES[2]]
    assert list(ds.step.values) == [np.timedelta64(fxx, "h") for fxx in (0, 2)]
    assert ds.t2m.notnull().all()
