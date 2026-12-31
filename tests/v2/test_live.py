"""Check every model against the real servers: ``pytest tests/v2 -m live``.

One test per model and product: a recent run is found and its index is read.
For the default product of each model, one field is also downloaded and opened. A nightly workflow runs this, because models change without notice.

A server that cannot be reached skips the test; only a file that is not where
the template says it is, or that cannot be read, fails it.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest
import requests

from herbie.v2 import HerbieModel, models
from herbie.v2._errors import SourceUnavailableError
from herbie.v2._inventory import _multi_field_lock
from herbie.v2._netcdf import NetCDFModel
from herbie.v2._sources import GribSource

pytestmark = pytest.mark.live

# Models without recent runs, or whose files stay for less than a day.
ARCHIVE = {
    "FourCastNetGFS": "2026-02-01",
    "GEFSReforecast": "2017-08-22",
    "GEFSWaveReforecast": "2010-01-05 03:00",
    "GraphCastGFS": "2026-04-01",
    "ERA5": "2025-01-05 06:00",
    "NAM": "2026-10-15",
    "RAPHistorical": "2023-06-15",
}
# No server has their files any more; the templates find copies that users saved.
GONE = ("HREF",)
# Hours between a run and its files, for the models that are much later than most.
LATE = {"NLDAS": 96, "CORe": 36, "URMA": 9, "URMA-snow_06h": 24, "CCPA": 18}
# Runs to try for each product. NOMADS blocks clients that ask too much.
TRIES = 6
# Hurricane models only run while there is a storm.
STORMS = ("HAFSA", "HAFSB", "HMON", "HWRF")

CASES = [
    (name, product)
    for name in models.__all__
    if name not in GONE
    for product in (
        getattr(models, name).PARAMS.get("product", {}).get("valid") or [None]
    )
]


def newest_storm(model: Any) -> dict[str, Any] | None:
    """Return the date and storm of a run of the last two days, if any."""
    now = datetime.now(UTC).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    newest = now - timedelta(hours=now.hour % 6 + 6)
    refused = None
    for back in range(0, 48, 6):
        date = newest - timedelta(hours=back)
        try:
            storms = model.storms(date)
        except SourceUnavailableError as error:
            refused = error  # NOMADS does this for single folders.
            continue
        if storms:
            return {"date": date, "storm": storms[0]}
    if refused:
        raise refused  # There may be a storm that we could not see.
    return None


def newest_run(model: Any, options: dict[str, Any]) -> HerbieModel:
    """Find the newest run like ``latest()``, but give up after a few."""
    name = model.__name__
    hours = LATE.get(f"{name}-{options.get('product')}", LATE.get(name, 1))
    late = timedelta(hours=hours)
    hour = (datetime.now(UTC) - late).replace(tzinfo=None, minute=0, second=0)
    tried: list[HerbieModel] = []
    # Whole days of NLDAS appear, disappear, or are half done.
    pace = 12 if model.__name__ == "NLDAS" else 1
    for back in range(0, 24 * 8, pace):
        run = hour.replace(microsecond=0) - timedelta(hours=back)
        H = model(run, **options)
        if run.hour not in H.cycles:
            continue
        H = model(run + timedelta(minutes=max(H.minutes)), **options)
        if H:
            return H
        tried.append(H)
        if len(tried) == TRIES:
            break
    tried[-1].resolve()  # Says why there is no file, or that a server is down.
    raise AssertionError(f"No file for any of {tried}")


def look(
    name: str, product: str | None, folder: Path, storm: Future | None
) -> tuple[HerbieModel | None, Any]:
    """Find a run, read its contents, and maybe download one field."""
    model = getattr(models, name)
    options: dict[str, Any] = {"verbose": False, "save_dir": folder}
    if product is not None:
        options["product"] = product
    if name == "NWPS":
        options["office"] = "box"
    if (name, product) == ("ETSS", "tide"):
        options["grid"] = "conus_625m"
    if (name, product) == ("NAEFS", "dv"):
        options["grid"] = "conus"

    if storm is not None:
        if (found := storm.result()) is None:
            return None, None
        if product == "ww3" and found["storm"][-1] not in "lec":
            return None, None
        H = model(**found, **options)
    elif name in ARCHIVE:
        H = model(ARCHIVE[name], **options)
    else:
        H = newest_run(model, options)

    default = product in (None, model.PARAMS.get("product", {}).get("default"))
    source = next(iter(H.SOURCES.values()))
    if not default and isinstance(source, GribSource) and not source.index_suffixes:
        return H, None  # Reading it takes a request per field: too many for NOMADS.
    contents = H.contents()
    assert contents.to_polars().height, "The file has no fields."
    if not default:
        return H, None
    if isinstance(H, NetCDFModel):
        return H, H.download(contents.example)[0]
    first = H.inventory(contents.example)["start_byte"][0]
    return H, H.download([contents.example, pl.col("start_byte") == first])


@pytest.fixture(scope="module")
def looks(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[dict[tuple[str, str | None], Future]]:
    """Look at all selected models at the same time, as most of it is waiting."""
    folder = tmp_path_factory.mktemp("live")
    selected = [
        item.callspec.params["case"]
        for item in request.session.items
        if getattr(item, "originalname", "") == "test_model_is_where_we_look"
    ]
    with ThreadPoolExecutor(8) as pool:
        # An error in here only concerns the tests of that model. These come first,
        # so that no thread waits for one that has not started.
        storms = {
            name: pool.submit(newest_storm, getattr(models, name))
            for name in STORMS
            if any(name == case[0] for case in selected)
        }
        yield {
            case: pool.submit(look, *case, folder, storms.get(case[0]))
            for case in selected
        }


@pytest.mark.parametrize(
    "case", CASES, ids=[f"{name}-{product or 'only'}" for name, product in CASES]
)
def test_model_is_where_we_look(case, looks):
    """The newest run can be found, read, and opened."""
    try:
        H, file = looks[case].result()
    except (SourceUnavailableError, requests.RequestException) as error:
        pytest.skip(f"Server could not be reached: {error}")
    if H is None:
        pytest.skip("No storm with this product in the last two days.")
    if file is None:
        return

    if isinstance(H, NetCDFModel):
        xr = pytest.importorskip("xarray")
        with xr.open_dataset(file, engine="h5netcdf", decode_timedelta=True) as ds:
            assert max(ds[name].size for name in ds.data_vars) > 100_000
        return

    # ecCodes fails if the other threads, which make indexes, use it as well.
    eccodes = pytest.importorskip("eccodes")
    with _multi_field_lock, open(file, "rb") as f:
        message = eccodes.codes_grib_new_from_file(f)
        assert message is not None
        assert eccodes.codes_get_size(message, "values") > 0
        eccodes.codes_release(message)
        assert eccodes.codes_grib_new_from_file(f) is None, "More than one field."


@pytest.mark.parametrize("engine", ["cfgrib", "gribberish"])
@pytest.mark.parametrize(
    ("name", "search"),
    [
        ("HRRR", "TMP:2 m above ground"),
        ("GFS", "TMP:2 m above ground"),
        ("IFS", "TMP:2 m above ground"),
        ("GDPS", "AirTemp:AGL-2m"),
    ],
)
def test_engines_open_real_fields(name, search, engine, tmp_path):
    """Both engines give 2 m temperature in kelvin."""
    pytest.importorskip(engine)
    try:
        H = getattr(models, name).latest(verbose=False, save_dir=tmp_path)
        ds = H.xarray(search, engine=engine)
    except (SourceUnavailableError, requests.RequestException) as error:
        pytest.skip(f"Server could not be reached: {error}")
    if engine == "gribberish":  # One group for each kind of level and time.
        ds = ds.leaves[0]
    values = next(iter(ds.data_vars.values())).values
    assert 180 < values.min() < values.max() < 340
