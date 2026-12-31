"""Check v1 against the real servers: ``pytest tests/live/test_v1.py -m live``.

For each line of ``CASES``, the file is found, its index is read, and one small field is
downloaded and opened. Outages skip a test, see ``tests/outages.py``. A file that is not
there, or cannot be read, fails it.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np
import pandas as pd
import pytest

from herbie import FastHerbie, Herbie, HerbieLatest

from ..outages import ServerDidNotAnswer, watch

pytestmark = pytest.mark.live

YESTERDAY = pd.Timestamp.now("utc").tz_localize(None).floor("1D") - pd.Timedelta("1D")
NOON = YESTERDAY + pd.Timedelta("12h")
"""Yesterday at 12 UTC. By now, every file of this run is there."""
T2M = ":TMP:2 m above"


class Case(NamedTuple):
    """One file that must exist."""

    model: str
    date: Any
    search: str | None
    """A small field, or None. Then a file with an index is not downloaded, and one
    without an index, which has a single field, is downloaded whole."""
    options: dict[str, Any]

    def __str__(self) -> str:
        """Return the name of the test."""
        date = "" if self.date in (YESTERDAY, NOON) else f"-{self.date}"
        values = "".join(f"-{value}" for value in self.options.values())
        return f"{self.model}{date}{values}".replace(" ", "T")


def case(model, date, search, *marks, **options):
    """Return a case as a parameter of the test."""
    chosen = Case(model, date, search, options)
    return pytest.param(chosen, id=str(chosen), marks=marks)


smoke = pytest.mark.smoke
"""Also for each pull request. Only models in the cloud, which is seldom down."""
cannot_open = pytest.mark.xfail(
    raises=NotImplementedError,
    strict=False,
    reason="corrected by the pull request #593; remove this when it is merged",
)

CASES = [
    # ── NOAA, yesterday ──
    case("hrrr", NOON, T2M, smoke, product="sfc"),
    case("hrrr", NOON, ":TMP:500 mb", product="prs", fxx=6),
    case("hrrr", NOON, ":TMP:1 hybrid", product="nat"),
    case("hrrr", NOON, ":TMP:2 m.*:15 min", product="subh", fxx=1),
    case("hrrrak", NOON, T2M, product="sfc"),
    case("rap", NOON, T2M),
    # U and V are in one message (#259).
    case("rap", "2023-12-01", ":.GRD:10 m"),
    case("gfs", NOON, T2M, smoke, product="pgrb2.0p25", fxx=6),
    case("gfs", "2021-06-01", T2M, product="pgrb2.0p50", priority="aws"),
    case("gdas", NOON, T2M, product="pgrb2.0p25"),
    case("gfs_wave", NOON, ":HTSGW:", product="global.0p25"),
    case("graphcast", "2026-04-01", ":HGT:500 mb", fxx=6),
    case("aigfs", NOON, ":TMP:500 mb", product="pres", fxx=6),
    case("nam", NOON, T2M, product="conusnest.hiresf"),
    case("nbm", NOON, ":TMP:2 m above ground:1 hour fcst:$", product="co", fxx=1),
    case("nbm", "2025-03-04 12:00", ":TMP:2 m above ground:1 hour fcst:$", fxx=1),
    case("nbmqmd", "2025-03-04 12:00", ":APCP:", product="co", fxx=1),
    *(
        case(model, NOON, T2M, *marks, product="anl")
        for model, *marks in (
            ("rtma",),
            ("rtma_ru",),
            ("rtma_ak", cannot_open),
            ("rtma_hi", cannot_open),
            ("rtma_pr", cannot_open),
            ("rtma_gu", cannot_open),
        )
    ),
    *(
        case(model, YESTERDAY, T2M, *marks, product="anl")
        for model, *marks in (
            ("urma",),
            ("urma_ak", cannot_open),
            ("urma_hi", cannot_open),
            ("urma_pr", cannot_open),
        )
    ),
    case("rrfs", NOON, T2M, fxx=12, product="2dfld"),
    case("rrfs", NOON, T2M, fxx=12, product="2dfldnomads", member=1),
    case("rrfs", NOON, ":TMP:2 m", fxx=12, product="subh"),
    case("refs", NOON, T2M, fxx=12, product="mean"),
    case("hiresw", NOON, T2M, product="arw_2p5km", fxx=6),
    # ── NOAA, ensembles ──
    case("gefs", NOON, T2M, smoke, product="atmos.5", member="mean", fxx=12),
    case("gefs", "2023-01-01 06:00", T2M, product="atmos.25", member="mean", fxx=12),
    case(
        "gefs",
        "2023-06-08",
        ":PMTF:1 hybrid.*:aerosol=Dust Dry:aerosol_size >=2e-07",
        product="chem.5",
        member="c00",
        fxx=3,
    ),
    *(
        case(
            "gefs_reforecast",
            date,
            f":TMP:2 m above ground:{fxx} hour fcst",
            fxx=fxx,
            member=member,
            variable_level="tmp_2m",
        )
        for date, fxx, member in [
            ("2017-03-14", 12, 0),
            ("2000-01-05", 246, 0),
            ("2019-12-25", 840, 10),
            ("2000-01-04", 240, 4),
            ("2019-12-31", 384, 4),
        ]
    ),
    case("gefs_wave_reforecast", "2010-01-06 03:00", ":HTSGW:.*:3 hour", member=10),
    case("aigefs", NOON, ":TMP:500 mb", product="pres", member=0, fxx=6),
    case("hgefs", NOON, ":TMP:500 mb", product="pres", member="avg", fxx=6),
    *(
        case(
            "eagle_ensemble", "2025-09-01 12:00", s, *marks, product=p, member=3, fxx=6
        )
        for p, s, *marks in (
            ("pres", ":TMP:500 mb"),
            ("sfc", T2M),
            ("pgrb2.0p25", T2M, cannot_open),
        )
    ),
    # ── CFS ──
    *(
        case("cfs", "2025-01-01", search, product="time_series", variable=v, member=m)
        for v, m, search in (
            ("tmp2m", 1, "TMP:2 m.*:6 hour"),
            ("wnd10m", 4, "GRD:10 m.*:6 hour"),
        )
    ),
    *(
        case("cfs", "2024-12-25", None, product="6_hourly", kind=kind, member=1, fxx=12)
        for kind in ("flxf", "pgbf", "ocnf", "ipvf")
    ),
    *(
        case(
            "cfs",
            "2024-05-25",
            None,
            product="monthly_means",
            kind=kind,
            member=4,
            month=1,
            hour=hour,
        )
        for kind, hour in [("flxf", 0), ("pgbf", None), ("ocnh", None), ("ipvf", 0)]
    ),
    # ── Archives ──
    case("rap_historical", "2019-11-23", T2M, product="analysis"),
    case("rap_historical", "2005-01-01", T2M, product="analysis"),
    case("rap_ncei", "2020-03-15", T2M, product="rap-130-13km"),
    case("gfs", "2015-08-09 06:00", ":TMP:900 mb", product="0.5-degree"),
    # ── ECMWF, also on the days on which the addresses changed ──
    case("ifs", YESTERDAY, ":2t:", smoke, product="oper", levtype="sfc"),
    case("ifs", YESTERDAY, ":t:500:", product="oper", levtype="pl"),
    case("ifs", "2024-01-31", ":2t:", product="oper"),
    case("ifs", "2024-02-26", ":10u:", product="oper"),
    case("ifs", "2024-02-26 06:00", ":2t:", product="scda"),
    case("ifs", "2024-02-26 06:00", ":swh:", product="scwv"),
    case("ifs", "2026-10-21", ":2t:", product="oper", resolution="0p1"),
    case("ifs", "2026-10-21 06:00", ":2t:", product="oper", resolution="0p1"),
    case("ifs", YESTERDAY, ":2t:", product="oper", priority="azure"),
    case("aifs", YESTERDAY, ":2t:"),
    *(
        case("aifs", date, ":2t:")
        for date in (
            "2025-01-01",
            "2025-02-09 06:00",
            "2025-02-09 12:00",
            "2025-02-25 00:00",
            "2025-02-25 06:00",
        )
    ),
    # ── Canada: one field in each file ──
    case("hrdps", NOON, None, product="continental", variable="TMP", level="AGL-2m"),
    case("hrdps", NOON, None, product="north", variable="RH", level="ISBL_0550"),
    case("rdps", NOON, None, variable="AirTemp", level="IsbL-0550"),
    case("gdps", NOON, None, variable="AirTemp", level="IsbL-0550"),
    case("reps", NOON, None, variable="AICEP", level="SFC", fxx=6),
    case(
        "geps",
        NOON,
        None,
        product="geps-raw",
        variable="TMP",
        level="ISBL_1000",
        fxx=6,
    ),
]


def find(model: str, date: Any, **options: Any) -> Herbie:
    """Return the object, or say why there is no file.

    v1 also finds nothing if a server did not answer. That is not a mistake in Herbie.
    """
    for wait in (2, 10, 0):
        with watch() as unanswered:
            H = Herbie(date, model=model, verbose=False, **options)
        if H:
            return H
        if not unanswered:
            break
        time.sleep(wait)  # Clouds are sometimes busy for a moment.
    if unanswered:
        raise ServerDidNotAnswer(*next(iter(unanswered.items())))
    raise AssertionError(f"Not on any server: {H.SOURCES}")


def look(case: Case, folder: Path) -> tuple[Herbie, Path | None]:
    """Find a file, read its index, and download one field."""
    H = find(case.model, case.date, save_dir=folder / str(case), **case.options)
    if case.search is None and H.idx:
        assert len(H.inventory()), "The index has no fields."
        return H, None
    if case.search is not None:
        assert len(H.inventory(case.search)), "The index does not have this field."
    return H, H.download(case.search, errors="raise")


@pytest.fixture(scope="module")
def looks(request, tmp_path_factory) -> Iterator[dict[str, Future]]:
    """Look at all selected files at the same time, as most of it is waiting."""
    folder = tmp_path_factory.mktemp("live-v1")
    selected = [
        item.callspec.params["case"]
        for item in request.session.items
        if getattr(item, "originalname", "") == "test_file_is_where_we_look"
    ]
    with ThreadPoolExecutor(8) as pool:
        yield {str(case): pool.submit(look, case, folder) for case in selected}


@pytest.mark.parametrize("case", CASES)
@pytest.mark.filterwarnings("ignore")
def test_file_is_where_we_look(case, looks):
    """It can be found, searched, downloaded, and opened."""
    H, file = looks[str(case)].result()
    if file is None:
        return
    if case.search is not None:
        # The index and the file fit together: as many messages as it says.
        eccodes = pytest.importorskip("eccodes")
        expected = H.inventory(case.search).start_byte.nunique()
        with file.open("rb") as f:
            assert eccodes.codes_count_in_file(f) == expected

    opened = H.xarray(case.search)
    for ds in opened if isinstance(opened, list) else [opened]:
        assert ds.gribfile_projection.attrs["grid_mapping_name"]
        for name in ds.data_vars:
            values = ds[name].values
            assert np.isfinite(values).any(), name
            if ds[name].attrs.get("units") == "K":
                assert 150 < np.nanmin(values) <= np.nanmax(values) < 350, name


@pytest.mark.smoke
def test_a_whole_file(tmp_path):
    """It is as long as the server says, and has every message of the index."""
    import requests

    eccodes = pytest.importorskip("eccodes")
    H = find("rtma_gu", NOON, product="anl", priority="aws", save_dir=tmp_path)
    file = H.download()
    size = requests.head(H.SOURCES["aws"], timeout=30).headers["Content-Length"]
    assert file.stat().st_size == int(size)
    with file.open("rb") as f:
        assert eccodes.codes_count_in_file(f) == len(H.inventory())


@pytest.mark.smoke
@pytest.mark.filterwarnings("ignore")
def test_several_files_as_one_dataset(tmp_path):
    """Two runs with two lead times each."""
    runs = pd.date_range("2024-01-01", periods=2, freq="1h")
    with watch() as unanswered:
        FH = FastHerbie(
            runs, fxx=range(2), model="hrrr", priority="aws", save_dir=tmp_path
        )
    if FH.file_not_exists and unanswered:
        raise ServerDidNotAnswer(*next(iter(unanswered.items())))
    ds = FH.xarray(T2M)
    assert (ds.sizes["time"], ds.sizes["step"]) == (2, 2)
    assert ds.t2m.notnull().all()


@pytest.mark.smoke
def test_the_newest_run(tmp_path):
    """The HRRR runs every hour, and is there after less than two."""
    with watch() as unanswered:
        try:
            H = HerbieLatest(model="hrrr", priority="aws", periods=6, save_dir=tmp_path)
        except TimeoutError:
            if unanswered:
                raise ServerDidNotAnswer(*next(iter(unanswered.items()))) from None
            raise
    now = pd.Timestamp.now("utc").tz_localize(None)
    assert now - H.date < pd.Timedelta("6h")
