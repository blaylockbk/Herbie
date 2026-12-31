"""Opening files with ``H.xarray()``, and what is attached to the result."""

from __future__ import annotations

import sys
from datetime import datetime
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import xarray as xr

from herbie import Herbie
from herbie.crs import get_cf_crs

from ..fake_grib import publish
from .conftest import HRRR_AWS

not_on_windows = pytest.mark.skipif(
    sys.platform == "win32", reason="Windows cannot delete a file that is open"
)


@not_on_windows
def test_the_file_is_removed_afterwards(H):
    """The values are in memory, so the file is not needed."""
    ds = H.xarray("TMP:2 m")
    assert ds.t2m.notnull().all()
    assert not H.get_localFilePath("TMP:2 m").exists()
    H.xarray("TMP:2 m", remove_grib=False)
    assert H.get_localFilePath("TMP:2 m").exists()


def test_files_that_were_there_are_never_removed(web, H):
    """Neither parts that were downloaded before, nor whole files."""
    part = H.download("TMP:2 m")
    web.requests.clear()
    with pytest.warns(UserWarning, match="previously existed"):
        H.xarray("TMP:2 m", remove_grib=True)
    assert part.exists()
    assert not web.requests


def test_a_whole_file_is_a_list(H):
    """The fields of different levels do not fit in one dataset."""
    with pytest.warns(UserWarning, match="only remove subsetted files"):
        opened = H.xarray()
    assert isinstance(opened, list)
    assert {name for ds in opened for name in ds} >= {"t2m", "u10", "gh", "orog"}
    assert H.get_localFilePath().exists()


def test_it_can_be_written_as_netcdf(H, tmp_path):
    """So no attribute may be a Python object."""
    pytest.importorskip("scipy", reason="xarray needs a package that writes it")
    ds = H.xarray("TMP:2 m", remove_grib=False)
    ds.to_netcdf(tmp_path / "test.nc")
    with xr.open_dataset(tmp_path / "test.nc") as copy:
        assert copy.attrs["remote_grib"] == HRRR_AWS
        assert (copy.t2m == ds.t2m).all()


def test_terrain(H):
    """Points on water are left out, unless asked for."""
    ds = H.terrain()
    water = ds.lsm == 0
    assert water.any()
    assert (ds.orog.isnull() == water).all()
    assert H.terrain(water_masked=False).orog.notnull().all()


def test_wind_speed_and_direction(H):
    """The wind of the test file is from the south-west, with 3 and 4 m/s."""
    ds = H.xarray(":(?:U|V)GRD:10 m").herbie.with_wind()
    assert set(ds.data_vars) == {"u10", "v10", "si10", "wdir10"}
    np.testing.assert_allclose(ds.si10, 5, atol=1e-3)
    np.testing.assert_allclose(ds.wdir10, 216.87, atol=1e-2)
    assert ds.wdir10.attrs["grid_mapping"] == "gribfile_projection"


def test_two_runs_are_not_mixed(web):
    """Each object opens its own file."""
    later = HRRR_AWS.replace("t06z", "t07z")
    publish(web, HRRR_AWS, datetime(2024, 1, 1, 6), 0)
    publish(web, later, datetime(2024, 1, 1, 7), 0)
    times = [
        Herbie(f"2024-01-01 0{hour}:00", model="hrrr").xarray("TMP:2 m").time.item()
        for hour in (6, 7)
    ]
    assert times[1] - times[0] == pd.Timedelta("1h").value


# ── The projection ─────────────────────────────────────────────────────────

SPHERE = {"a": 6371229, "b": 6371229}
LCC = {
    "gridType": "lambert",
    "LoVInDegrees": 262.5,
    "LaDInDegrees": 38.5,
    "Latin1InDegrees": 38.5,
    "Latin2InDegrees": 38.5,
}
LCC_PROJ = {"proj": "lcc", "lat_0": 38.5, "lat_1": 38.5, "lat_2": 38.5, "lon_0": 262.5}


@pytest.mark.parametrize(
    ("model", "earth", "grid", "expected"),
    [
        ("hrrr", 6, LCC, LCC_PROJ | SPHERE),
        ("rtma", 1, LCC, LCC_PROJ | {"a": 6371200, "b": 6371200}),
        ("old", 0, LCC, LCC_PROJ | {"a": 6367470, "b": 6367470}),
        ("gfs", 6, {"gridType": "regular_ll"}, {"proj": "longlat"} | SPHERE),
        ("gfs", 6, {"gridType": "regular_gg"}, {"proj": "longlat"} | SPHERE),
        (
            "graphcast",
            1,
            {"gridType": "regular_ll"},
            {"proj": "longlat", "a": 4326, "b": 4326},
        ),
        (
            "hrrrak",
            6,
            {
                "gridType": "polar_stereographic",
                "LaDInDegrees": 60,
                "orientationOfTheGridInDegrees": 225,
            },
            {"proj": "stere", "lat_0": 90, "lat_ts": 60, "lon_0": 225} | SPHERE,
        ),
        (
            "hrdps",
            6,
            {
                "gridType": "rotated_ll",
                "longitudeOfSouthernPoleInDegrees": 245.305,
                "latitudeOfSouthernPoleInDegrees": -36.0885,
            },
            {
                "proj": "ob_tran",
                "o_proj": "longlat",
                "lon_0": 245.305,
                "o_lon_p": 0,
                "o_lat_p": 36.0885,
            }
            | SPHERE,
        ),
    ],
)
def test_projections(model, earth, grid, expected):
    """The numbers are those of pygrib, see the end of ``crs.py``."""
    attrs = {f"GRIB_{name}": value for name, value in grid.items()}
    ds = xr.Dataset(
        {"x": ((), 0, attrs | {"GRIB_shapeOfTheEarth": earth})}, attrs={"model": model}
    )
    assert get_cf_crs(ds, _return_projparams=True) == expected
    assert get_cf_crs(ds)["crs_wkt"]


@pytest.mark.xfail(
    raises=NotImplementedError,
    strict=True,
    reason="only rtma, rtma_ru and urma have the size of the Earth that they use",
)
@pytest.mark.parametrize(
    "model",
    ["rtma_ak", "rtma_hi", "rtma_pr", "rtma_gu", "urma_ak", "urma_hi", "urma_pr"]
    + ["eagle_ensemble"],
)
def test_models_that_cannot_be_opened(model):
    """A mistake in v1: ``H.xarray()`` fails for these."""
    attrs = {"GRIB_shapeOfTheEarth": 1, "GRIB_gridType": "regular_ll"}
    get_cf_crs(xr.Dataset({"x": ((), 0, attrs)}, attrs={"model": model}))


@pytest.mark.parametrize(
    ("earth", "grid"), [(9, "lambert"), (1, "lambert"), (6, "healpix")]
)
def test_unknown_projections(earth, grid):
    """An error is better than a wrong map."""
    attrs = {"GRIB_shapeOfTheEarth": earth, "GRIB_gridType": grid}
    ds = xr.Dataset({"x": ((), 0, attrs)}, attrs={"model": "x"})
    with pytest.raises(NotImplementedError):
        get_cf_crs(ds)


def test_pygrib_is_optional(H, monkeypatch):
    """It can be used instead, and gives the same projection."""
    projection = {"proj": "stere", "lat_ts": 60, "lat_0": 90, "lon_0": 225, **SPHERE}

    class File:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def message(self, number):
            return SimpleNamespace(projparams=projection)

    fake = SimpleNamespace(open=lambda path: File())
    monkeypatch.setitem(sys.modules, "pygrib", fake)
    ds = H.xarray("TMP:2 m", _use_pygrib_for_crs=True)
    attrs = ds.gribfile_projection.attrs
    assert attrs["grid_mapping_name"] == "polar_stereographic"
    assert attrs["latitude_of_projection_origin"] == 90
