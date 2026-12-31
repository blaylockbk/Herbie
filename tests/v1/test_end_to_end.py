"""From a date to a value on the map, for each kind of file that Herbie reads.

The addresses are real, and so are the GRIB messages, but the files are small and on
this computer. ``tests/live/test_v1.py`` does the same with the real servers.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from herbie import FastHerbie, Herbie

from ..fake_grib import GLOBAL_GRID, HRRR_GRID, TMP_2M, publish

AWS = "https://{}.s3.amazonaws.com/{}"
CASES = {
    "hrrr": (
        HRRR_GRID,
        {"product": "sfc", "fxx": 6},
        AWS.format(
            "noaa-hrrr-bdp-pds", "hrrr.20240301/conus/hrrr.t12z.wrfsfcf06.grib2"
        ),
    ),
    "gfs": (
        GLOBAL_GRID,
        {"product": "pgrb2.0p25", "fxx": 6},
        AWS.format(
            "noaa-gfs-bdp-pds", "gfs.20240301/12/atmos/gfs.t12z.pgrb2.0p25.f006"
        ),
    ),
    "gefs": (
        GLOBAL_GRID,
        {"product": "atmos.5", "member": "mean", "fxx": 6},
        AWS.format(
            "noaa-gefs-pds",
            "gefs.20240301/12/atmos/pgrb2ap5/geavg.t12z.pgrb2a.0p50.f006",
        ),
    ),
    "rtma": (
        HRRR_GRID,
        {"product": "anl", "fxx": 0},
        AWS.format(
            "noaa-rtma-pds", "rtma2p5.20240301/rtma2p5.t12z.2dvaranl_ndfd.grb2_wexp"
        ),
    ),
    "ifs": (
        GLOBAL_GRID,
        {"product": "oper", "fxx": 6},
        (
            "https://storage.googleapis.com/ecmwf-open-data/20240301/12z/ifs/0p25/oper/"
            "20240301120000-6h-oper-fc.grib2"
        ),
    ),
}


@pytest.mark.parametrize("model", CASES)
def test_from_a_date_to_a_value(web, model):
    """Find, search, download and open a field, and look up a place."""
    grid, options, url = CASES[model]
    run = datetime(2024, 3, 1, 12)
    messages = publish(web, url, run, options["fxx"], grid=grid)

    H = Herbie(run, model=model, **options)
    assert H.grib == url
    assert len(H.inventory()) == len(messages)

    search = ":2t:" if model == "ifs" else "TMP:2 m above"
    assert len(H.inventory(search)) == 1
    file = H.download(search)
    # v1 reads one byte more for the indexes of ECMWF.
    assert file.read_bytes().startswith(messages[2])
    assert len(file.read_bytes()) - len(messages[2]) == (model == "ifs")

    ds = H.xarray(search, remove_grib=False)
    assert ds.attrs["model"] == model
    assert ds.valid_time == pd.Timestamp(run) + pd.Timedelta(hours=options["fxx"])
    place = {"latitude": abs(ds.latitude - 40), "longitude": abs(ds.longitude - 260)}
    nearest = (place["latitude"] + place["longitude"]).argmin(...)
    value = ds.t2m.isel(nearest)
    assert value == pytest.approx(TMP_2M.at(value.latitude, value.longitude), abs=1e-3)

    projection = ds.gribfile_projection.attrs["grid_mapping_name"]
    assert projection == (
        "lambert_conformal_conic" if grid is HRRR_GRID else "latitude_longitude"
    )


def test_many_files_at_once(web):
    """FastHerbie opens several runs and lead times as one dataset."""
    runs = pd.to_datetime(["2024-03-01 00:00", "2024-03-01 01:00"])
    for run in runs:
        for step in (0, 1, 2):
            url = AWS.format(
                "noaa-hrrr-bdp-pds",
                f"hrrr.20240301/conus/hrrr.t{run:%H}z.wrfsfcf{step:02d}.grib2",
            )
            publish(web, url, run.to_pydatetime(), step)

    FH = FastHerbie(runs, fxx=range(4), model="hrrr", product="sfc")
    assert (len(FH.file_exists), len(FH.file_not_exists)) == (6, 2)
    assert len(FH.inventory("TMP:2 m")) == 6
    assert len(FH.download("TMP:2 m")) == 6

    ds = FH.xarray("TMP:2 m", remove_grib=False)
    assert dict(ds.sizes) == {"step": 3, "time": 2, "y": 11, "x": 18}
    assert ds.t2m.notnull().all()
