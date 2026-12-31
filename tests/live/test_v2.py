"""Check every model of v2 against the real servers: ``pytest tests/live -m live``.

One test per model and product: a recent run is found and its index is read. For the
default product of each model, one field is also downloaded and opened. New models are
included by themselves. A nightly workflow runs this, as models change without notice.

Outages skip a test, see ``tests/outages.py``. A file that is not where the template
says, or cannot be read, fails it.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import requests

pl = pytest.importorskip("polars", reason="herbie.v2 needs the [v2] extra")

from herbie.v2 import HerbieModel, _http, cli, models
from herbie.v2._errors import SourceUnavailableError
from herbie.v2._inventory import _multi_field_lock
from herbie.v2._netcdf import NetCDFModel
from herbie.v2._sources import GribSource

from ..outages import TRAFFIC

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
LATE = {
    "NLDAS": 96,
    "CORe": 36,
    "URMA": 9,
    "URMA-snow_06h": 24,
    "CCPA": 18,
    "HRRRCast": 4,
}
# Runs to try for each product. NOMADS blocks clients that ask too much.
TRIES = 6
# Hurricane models only run while there is a storm.
STORMS = ("HAFSA", "HAFSB", "HMON", "HWRF")

# Also for each pull request. Only models in the cloud, which is seldom down.
SMOKE = {
    ("HRRR", "sfc"),
    ("GFS", "pgrb2.0p25"),
    ("GEFS", "atmos.5"),
    ("NBM", "co"),
    ("RTMA", "anl"),
    ("IFS", "oper"),
    ("AIFS", "oper"),
}

CASES = [
    pytest.param(
        (name, product),
        id=f"{name}-{product or 'only'}",
        marks=[pytest.mark.smoke] if (name, product) in SMOKE else [],
    )
    for name in models.__all__
    if name not in GONE
    for product in (
        getattr(models, name).PARAMS.get("product", {}).get("valid") or [None]
    )
]


@pytest.fixture(scope="module", autouse=True)
def _dead_servers_cost_no_time():
    """Do not try six times for each file of a server that is known to be down."""
    limit_for = _http._limit_for

    def ask(host: str):
        if TRAFFIC.is_down(host):
            raise SourceUnavailableError(f"https://{host} did not answer before")
        return limit_for(host)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(_http, "_limit_for", ask)
        yield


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
    # Which of the runs exist cannot be said if a server did not answer.
    for url, check in (item for H in tried for item in H._checks.items()):
        if check.exists is None:
            raise SourceUnavailableError(f"{url}: {check.detail}")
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


def test_the_smoke_tests_exist():
    """A renamed product does not remove one unnoticed."""
    assert sum(bool(case.marks) for case in CASES) == len(SMOKE)


@pytest.mark.parametrize("case", CASES)
def test_model_is_where_we_look(case, looks):
    """The newest run can be found, read, and opened."""
    H, file = looks[case].result()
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
        pytest.param("HRRR", "TMP:2 m above ground", marks=pytest.mark.smoke),
        ("GFS", "TMP:2 m above ground"),
        ("IFS", "TMP:2 m above ground"),
        ("GDPS", "AirTemp:AGL-2m"),
    ],
)
def test_engines_open_real_fields(name, search, engine, tmp_path):
    """Both engines give 2 m temperature in kelvin."""
    pytest.importorskip(engine)
    H = getattr(models, name).latest(verbose=False, save_dir=tmp_path)
    ds = H.xarray(search, engine=engine)
    if engine == "gribberish":  # One group for each kind of level and time.
        ds = ds.leaves[0]
    values = next(iter(ds.data_vars.values())).values
    assert 180 < values.min() < values.max() < 340


@pytest.mark.smoke
@pytest.mark.parametrize(
    ("name", "options", "sizes"),
    [
        ("HRRR", {"step": range(3)}, {"step": 3}),
        ("GEFS", {"step": [6, 12], "member": [1, 2]}, {"step": 2, "member": 2}),
        ("IFS", {"step": [0, 6]}, {"step": 2}),
    ],
)
def test_several_files_as_one_dataset(name, options, sizes, tmp_path):
    """Lead times and members are dimensions, and no value is missing."""
    day = f"{datetime.now(UTC) - timedelta(days=1):%Y-%m-%d}"
    H = getattr(models, name)(day, verbose=False, save_dir=tmp_path, **options)
    ds = H.xarray("TMP:2 m above ground")
    assert {name: ds.sizes[name] for name in sizes} == sizes
    assert ds.t2m.notnull().all()


@pytest.mark.smoke
def test_the_command(capsys, tmp_path):
    """Download a field of yesterday from a terminal."""
    day = datetime.now(UTC) - timedelta(days=1)
    code = cli.main(
        ["download", "-m", "hrrr", "-d", f"{day:%Y-%m-%d}", "-f", "1"]
        + ["--subset", "TMP:2 m above ground", "-o", str(tmp_path)]
    )
    out, err = capsys.readouterr()
    if code and "did not answer" in err:
        raise SourceUnavailableError(err)
    assert code == 0, err
    assert Path(out.strip()).read_bytes().startswith(b"GRIB")


def test_reference_links_still_exist():
    """No link shown to the user leads to a missing page."""
    links = {
        url
        for name in models.__all__
        for url in getattr(models, name).MODEL_WEBSITES.values()
    }

    def status(url: str) -> int | None:
        try:
            # Some sites refuse scripts (403) although the page exists.
            return requests.get(url, timeout=30, stream=True).status_code
        except requests.RequestException:
            return None  # It is in the list of servers that did not answer.

    with ThreadPoolExecutor(10) as pool:
        codes = dict(zip(links, pool.map(status, links), strict=True))
    assert not [url for url, code in codes.items() if code in (404, 410)]
