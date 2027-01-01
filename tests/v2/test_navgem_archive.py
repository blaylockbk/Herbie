"""The archive of NAVGEM: a folder for each run, with a file for each field."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from herbie.v2 import NAVGEM_GODAE, _http
from herbie.v2.models import navy

from .conftest import fake_message

# Real names; the first run is from the time before "pres_msl".
NAMES = {
    "2013/2013021300": [
        "US058GMET-GR1mdl.0018_0056_01200F0RL2013021300_0102_000000-000000pres",
        "US058GMET-GR1mdl.0018_0056_18000F0RL2013021300_0001_000000-000000ttl_prcp_12",
    ],
    "2024/2024010106": [
        "US058GLND-GR1mdl.0018_0056_00600F0OF2024010106_0001_000000-000000terr_ht",
        "US058GMET-GR1mdl.0018_0056_00000F0OF2024010106_0105_000020-000000air_temp",
        "US058GMET-GR1mdl.0018_0056_00600F0OF2024010106_0001_000000-000000aero_optdep_du",
        "US058GMET-GR1mdl.0018_0056_00600F0OF2024010106_0001_000000-000000ttl_prcp_03",
        "US058GMET-GR1mdl.0018_0056_00600F0OF2024010106_0100_000004-000000air_temp",
        "US058GMET-GR1mdl.0018_0056_00600F0OF2024010106_0100_000500-000000air_temp",
        "US058GMET-GR1mdl.0018_0056_00600F0OF2024010106_0100_005000-000000air_temp",
        "US058GMET-GR1mdl.0018_0056_00600F0OF2024010106_0105_000195-000000wnd_ucmp",
        "US058GMET-GR2mdl.0018_0056_00600F0OF2024010106_0008_000000-000000ir_flux_up.gr2",
    ],
}


@pytest.fixture
def archive(server, monkeypatch, tmp_path):
    """Return a function that makes a model whose files are on the fake server."""
    monkeypatch.setattr(navy, "_ARCHIVE", server.url)
    for run, names in NAMES.items():
        server.files[f"/{run}/index.asc"] = "".join(
            f"324K {name}\n" for name in names
        ).encode()
        for i, name in enumerate(names):
            server.files[f"/{run}/{name}"] = fake_message(i, 100 + i)

    def make(date, step):
        return NAVGEM_GODAE(date, step, verbose=False, save_dir=tmp_path)

    return make


def test_fields_have_the_names_of_wgrib2(archive):
    """Searches for other models of NCEP work here, and aerosols have a name too."""
    fields = archive("2024-01-01 06:00", 6).inventory()
    assert fields.select("variable", "level", "forecast_time").rows() == [
        ("HGT", "surface", "6 hour fcst"),
        ("aero_optdep_du", "surface", "6 hour fcst"),
        ("APCP", "surface", "3-6 hour acc fcst"),
        ("TMP", "0.4 mb", "6 hour fcst"),
        ("TMP", "50 mb", "6 hour fcst"),
        ("TMP", "500 mb", "6 hour fcst"),
        ("UGRD", "19.5 m above ground", "6 hour fcst"),
        ("ir_flux_up", "top of atmosphere", "6 hour fcst"),
    ]
    assert archive("2024-01-01 06:00", 0).inventory()["forecast_time"][0] == "anl"
    assert archive("2013-02-13", 12).inventory()["variable"][0] == "PRMSL"


def test_500_mb_is_not_50_mb(archive):
    """The names have ten times the pressure."""
    H = archive("2024-01-01 06:00", 6)
    assert H.inventory(":TMP:500 mb:")["source"][0].endswith("_005000-000000air_temp")
    path = H.download(":TMP:500 mb:")
    assert path.read_bytes() == fake_message(6, 106)
    assert path.name.startswith("NAVGEM_GODAE.2024010106.f006.grib__subset")


def test_the_folder_alone_is_not_enough(archive):
    """The folder of a run also exists if it has no files for a lead time."""
    assert archive("2013-02-13", 180)
    assert not archive("2013-02-13", 24)
    assert not archive("2013-02-14", 12)


def test_new_runs_are_listed_by_the_server(server):
    """For a month, the list of files lacks those of the run at 18 UTC."""
    now = datetime.now(UTC).replace(tzinfo=None, hour=12, minute=0, second=0)
    for days in (1, 35):
        new = NAVGEM_GODAE(now - timedelta(days=days), 6).SOURCES["godae"]
        assert new.listing.startswith("?P=*_00600F0RL2")
    assert NAVGEM_GODAE(now - timedelta(days=50), 6).SOURCES["godae"].listing == (
        "index.asc"
    )


def test_run_hours():
    """The runs at 06 and 18 UTC came later."""
    assert NAVGEM_GODAE("2023-12-31").cycles == [0, 12]
    assert NAVGEM_GODAE("2024-01-01").cycles == [0, 6, 12, 18]


def test_the_server_is_asked_with_ipv4():
    """With IPv6 it accepts a connection and then does not answer."""
    adapter = _http._session.get_adapter(
        NAVGEM_GODAE("2024-01-01").SOURCES["godae"].url
    )
    assert adapter.poolmanager.connection_pool_kw["source_address"] == ("0.0.0.0", 0)
    other = _http._session.get_adapter("https://noaa-hrrr-bdp-pds.s3.amazonaws.com/x")
    assert "source_address" not in other.poolmanager.connection_pool_kw
