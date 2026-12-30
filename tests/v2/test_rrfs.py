"""Tests for RRFS URL generation in the v2 API."""

from datetime import datetime

import pytest

from herbie.v2.models.rrfs import REFS, RRFS, RRFSFireWx


def test_rrfs_deterministic_sources_use_operational_urls():
    """AWS and NOMADS use the same path for the operational run."""
    model = RRFS(datetime(2026, 9, 1, 0), step=12)

    expected_path = "rrfs.20260901/00/rrfs.t00z.prslev.3km.f012.conus.grib2"
    assert model.SOURCES["aws"].url == (
        f"https://noaa-rrfs-ops-pds.s3.amazonaws.com/{expected_path}"
    )
    assert model.SOURCES["nomads"].url == (
        f"https://nomads.ncep.noaa.gov/pub/data/nccf/com/rrfs/prod/{expected_path}"
    )


def test_rrfs_subhourly_and_domain_aliases():
    """Sub-hourly files are 2.5 km for Puerto Rico, and names are flexible."""
    model = RRFS(
        datetime(2026, 9, 1, 6),
        step=3,
        product="subh",
        domain="puerto rico",
    )

    assert model.params["domain"] == "pr"
    assert model.SOURCES["aws"].url.endswith(
        "rrfs.20260901/06/rrfs.t06z.2dfld.2p5km.subh.f003.pr.grib2"
    )


def test_rrfs_ensemble_member_sources():
    """Ensemble members are in their own folder."""
    model = RRFS(
        datetime(2026, 9, 1, 12),
        step=6,
        product="2dfldnomads",
        member=1,
        domain="alaska",
    )

    expected_path = (
        "rrfsens.20260901/12/m001/rrfs.t12z.m001.2dfldnomads.3km.f006.ak.grib2"
    )
    assert model.SOURCES["aws"].url == (
        f"https://noaa-rrfs-ops-pds.s3.amazonaws.com/{expected_path}"
    )
    assert model.SOURCES["nomads"].url == (
        f"https://nomads.ncep.noaa.gov/pub/data/nccf/com/rrfs/prod/{expected_path}"
    )


def test_rrfs_north_america_resolution():
    """The North America domain is 13 km."""
    model = RRFS(datetime(2026, 9, 1), domain="na")

    assert model.SOURCES["aws"].url.endswith(
        "rrfs.20260901/00/rrfs.t00z.prslev.13km.f000.na.grib2"
    )


@pytest.mark.parametrize("date", ["2026-08-20 12:00", "2026-12-20 12:00"])
@pytest.mark.parametrize(
    ("model", "path"),
    [
        (RRFS, "rrfs.{}/12/rrfs.t12z.prslev.3km.f006.conus.grib2"),
        (RRFSFireWx, "firewx.{}/12/rrfs.t12z.2dfld.1p5km.f006.firewx_lcc.grib2"),
        (REFS, "refs.{}/12/ensprod/refs.t12z.mean.f06.conus.grib2"),
    ],
)
def test_all_runs_are_in_the_same_bucket(model, path, date):
    """Also those from before the models became operational."""
    H = model(date, step=6)
    assert list(H.SOURCES) == ["aws", "nomads"]
    assert H.SOURCES["aws"].url == (
        "https://noaa-rrfs-ops-pds.s3.amazonaws.com/" + path.format(f"{H.date:%Y%m%d}")
    )
