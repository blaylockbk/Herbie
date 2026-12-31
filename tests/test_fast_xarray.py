"""Tests FastHerbie.xarray when some files are missing (no network needed)."""

import numpy as np
import pandas as pd
import pytest
import xarray as xr

import herbie.fast
from herbie import FastHerbie

DATES = pd.date_range("2022-01-01", periods=3, freq="6h")
FXX = [0, 1, 2]


def value(date, fxx):
    """Value of the fake data for this file."""
    return DATES.get_loc(date) * 10 + fxx


@pytest.fixture
def fast_herbie(monkeypatch):
    """Create a FastHerbie for DATES and FXX, without the missing files."""

    def create(missing):
        class FakeHerbie:
            def __init__(self, date, fxx, **kwargs):
                self.date = date
                self.fxx = fxx
                self.grib = None if (date, fxx) in missing else "file.grib2"

            def xarray(self, search, **kwargs):
                step = pd.Timedelta(hours=self.fxx)
                data = np.full((2, 2), value(self.date, self.fxx), dtype="float32")
                return xr.Dataset(
                    {"t2m": (("y", "x"), data, {"GRIB_typeOfLevel": "surface"})},
                    coords={
                        "time": self.date,
                        "step": step,
                        "surface": 0.0,
                        "valid_time": (
                            (),
                            self.date + step,
                            {"standard_name": "time"},
                        ),
                    },
                )

        monkeypatch.setattr(herbie.fast, "Herbie", FakeHerbie)
        return FastHerbie(DATES, fxx=FXX)

    return create


@pytest.mark.parametrize(
    "missing",
    [
        [],
        [(0, 1)],
        [(1, 0)],
        [(2, 2)],
        # Only one file is left for a lead time
        [(1, 2), (2, 2)],
        [(0, 0), (1, 0)],
        # Only one file is left for a run
        [(1, 0), (1, 2)],
        # As many files as two full runs
        [(0, 0), (1, 1), (2, 2)],
    ],
)
def test_missing_files(fast_herbie, missing):
    """Missing files are NaN, and all others keep their run and lead time."""
    missing = [(DATES[i], fxx) for i, fxx in missing]

    ds = fast_herbie(missing).xarray("TMP:2 m")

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


def test_missing_run(fast_herbie):
    """A run without any files is left out."""
    ds = fast_herbie([(DATES[1], fxx) for fxx in FXX]).xarray("TMP:2 m")

    assert list(ds.time.values) == [DATES[0], DATES[2]]
    assert ds.t2m.notnull().all()


def test_missing_lead_time(fast_herbie):
    """A lead time without any files is left out."""
    ds = fast_herbie([(date, 1) for date in DATES]).xarray("TMP:2 m")

    assert list(ds.step.values) == [np.timedelta64(fxx, "h") for fxx in (0, 2)]
    assert ds.t2m.notnull().all()
