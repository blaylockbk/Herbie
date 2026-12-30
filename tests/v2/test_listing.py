"""MRMS and NDFD: files whose names must be looked up, and gzipped files."""

from __future__ import annotations

import gzip
import json
from datetime import UTC, datetime, timedelta

import pytest

from herbie.v2 import (
    MRMS,
    NDFD,
    DataNotFoundError,
    DownloadError,
    SourceUnavailableError,
    _headers,
    _listing,
)
from herbie.v2.cli import main
from herbie.v2.models import mrms, ndfd

from .conftest import fake_message
from .test_headers import message

NAME = "MRMS_MergedReflectivityQCComposite_00.50"
FOLDER = "/mrms/CONUS/MergedReflectivityQCComposite_00.50"
LIVE = "/live/2D/MergedReflectivityQCComposite"


@pytest.fixture(autouse=True)
def buckets(server, monkeypatch):
    """Let both models use the fake server."""
    monkeypatch.setattr(mrms, "BUCKET", f"{server.url}/mrms")
    monkeypatch.setattr(mrms, "GOOGLE", f"{server.url}/google")
    monkeypatch.setattr(mrms, "SERVER", f"{server.url}/live")
    monkeypatch.setattr(ndfd, "BUCKET", f"{server.url}/ndfd")


@pytest.fixture
def scans(server):
    """Publish radar scans at irregular times, and return what they contain."""
    contents = {}
    for time in ("20240506-235839", "20240507-005840", "20240507-010042"):
        data = contents[time] = message(step=0, values=100 + len(contents) * 10)
        path = f"{FOLDER}/{time[:8]}/{NAME}_{time}.grib2.gz"
        server.files[path] = gzip.compress(data)
    return contents


@pytest.fixture
def options(tmp_path):
    """Return the arguments for all models here."""
    return {"save_dir": tmp_path / "data", "verbose": False}


def listings(server) -> int:
    """Count how often a server was asked for its files."""
    return sum(path.partition("?")[0].endswith("/") for _, path, _ in server.requests)


# ── Radar scans ────────────────────────────────────────────────────────────────


def test_the_nearest_scan_is_used(server, scans, options):
    """Nothing is asked before it is needed, and then only once."""
    H = MRMS("2024-05-07 01:00", **options)
    assert H.file_time is None
    html = H._repr_html_()
    assert "looked up when it is needed" in html
    assert "20240507-010000" not in html
    assert not server.requests

    assert H
    assert H.file_time == datetime(2024, 5, 7, 1, 0, 42)
    assert "file=01:00:42" in repr(H)
    assert "01:00:42 UTC" in H._repr_html_()
    assert f"{NAME}_20240507-010042.grib2.gz" in H._repr_html_()
    H.resolve()
    assert H.local_path.name == f"{NAME}_20240507-010042.grib2"
    assert H.download().read_bytes() == scans["20240507-010042"]
    assert listings(server) == 1


def test_a_scan_of_the_day_before(scans, options):
    """Midnight belongs to the scan that began just before it."""
    H = MRMS("2024-05-07 00:00", **options)
    assert H
    assert H.file_time == datetime(2024, 5, 6, 23, 58, 39)
    assert "file=2024-05-06 23:58:39" in repr(H)


def test_no_scan_is_near(scans, options):
    """A scan that is too far away is not returned instead."""
    H = MRMS("2024-05-07 00:30", **options)
    assert not H
    assert H.file_time is None
    with pytest.raises(DataNotFoundError, match="MergedReflectivityQCComposite"):
        H.inventory()


def test_a_saved_scan_is_used_without_the_network(server, scans, options):
    """The second time, the right file is recognized on the disk."""
    first = MRMS("2024-05-07 01:00", **options).download()
    server.requests.clear()
    again = MRMS("2024-05-07 01:00:30", **options)
    assert again.download() == first
    assert not server.requests


def test_a_saved_scan_that_may_not_be_the_nearest(server, scans, options, monkeypatch):
    """The servers are asked for a better one, and if they are down, it is used."""
    MRMS("2024-05-07 01:00", **options).download()
    monkeypatch.setattr(_listing._http, "ATTEMPTS", 1)
    path = f"{FOLDER.rpartition('/CONUS')[0]}/"
    server.faults[path] = ["503"]
    server.faults[f"{LIVE}/"] = server.faults["/google/"] = ["503"]
    H = MRMS("2024-05-07 01:02", **options)
    with pytest.warns(UserWarning, match="No server could be asked"):
        assert H
    assert H.grib_source == "local"

    server.requests.clear()
    assert MRMS("2024-05-07 01:02", **options)
    assert listings(server) == 1


def test_the_server_with_the_newest_scans(server, scans, options):
    """Its files are found on a web page, if the bucket does not have them."""
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    names = [f"{NAME}_{now - timedelta(minutes=m):%Y%m%d-%H%M%S}" for m in (9, 7)]
    for name in names:
        server.files[f"{LIVE}/{name}.grib2.gz"] = gzip.compress(message(step=0))
    server.files[f"{LIVE}/{NAME}.latest.grib2.gz"] = b"not a scan"
    H = MRMS.latest(**options)
    assert H.grib_source == "ncep"
    assert H.date == H.file_time == now - timedelta(minutes=7)
    assert names[1] in H.grib


def test_the_copy_on_google(server, options):
    """It is asked if the other servers do not have the scan."""
    path = f"{FOLDER.replace('/mrms/', '/google/')}/20240507/{NAME}_20240507-010042"
    server.files[f"{path}.grib2.gz"] = gzip.compress(message(step=0))
    H = MRMS("2024-05-07 01:00", **options)
    assert H
    assert H.grib_source == "google"


def test_latest_when_nothing_is_there(server, options, monkeypatch):
    """A server that is down is not the same as a missing file."""
    with pytest.raises(DataNotFoundError, match="last 2 days"):
        MRMS.latest(**options)
    monkeypatch.setattr(_listing._http, "ATTEMPTS", 1)
    for path in ("/mrms/", f"{LIVE}/", "/google/"):
        server.faults[path] = ["503"] * 9
    with pytest.raises(SourceUnavailableError):
        MRMS.latest(**options)


def test_products_with_exact_times_are_not_looked_up(server, options):
    """The name of an hourly product follows from the date."""
    H = MRMS("2024-05-07 01:00", product="MultiSensor_QPE_01H_Pass2", **options)
    url = H.SOURCES["aws"].url
    server.files[url.removeprefix(server.url)] = gzip.compress(message(step=0))
    assert H
    assert listings(server) == 0


def test_only_volumes_have_levels(options):
    """The height is part of the name for these."""
    H = MRMS("2024-05-07 01:00", product="MergedReflectivityQC", **options)
    assert "/MergedReflectivityQC_00.50/" in H.SOURCES["aws"].url
    H = MRMS("2024-05-07", product="MergedReflectivityQC", level=12, **options)
    assert "/MergedReflectivityQC_12.00/" in H.SOURCES["aws"].url
    assert "/live/3DRefl/MergedReflectivityQC_12.00/" in H.SOURCES["ncep"].url
    with pytest.raises(ValueError, match="level is only for"):
        MRMS("2024-05-07 01:00", level=3, **options)


def test_the_command_prints_the_real_address(server, scans, capsys, monkeypatch):
    """Not one that was made from the date."""
    monkeypatch.setattr("sys.argv", ["herbie"])
    assert main(["sources", "-m", "mrms", "-d", "2024-05-07 01:00"]) == 0
    assert json.loads(capsys.readouterr().out)["aws"].endswith("-010042.grib2.gz")
    assert main(["sources", "-m", "mrms", "-d", "2024-05-07 00:30"]) != 0
    assert not capsys.readouterr().out


# ── Gzipped files ──────────────────────────────────────────────────────────────


def test_the_inventory_needs_only_the_beginning(server, scans, options, monkeypatch):
    """The field is described without downloading all of it."""
    monkeypatch.setattr(_headers, "_PACKED", 64)
    H = MRMS("2024-05-07 01:00", **options)
    size = len(scans["20240507-010042"])
    assert H.inventory().select("start_byte", "end_byte").rows() == [(0, size - 1)]
    parts = [r for m, path, r in server.requests if m == "GET" and r]
    assert 1 < len(parts)
    assert int(parts[-1].rpartition("-")[2]) < size / 2


def test_one_field(scans, options):
    """The byte ranges are those of the unpacked file."""
    H = MRMS("2024-05-07 01:00", **options)
    path = H.download(H.inventory()["variable"][0])
    assert path.read_bytes() == scans["20240507-010042"]


@pytest.mark.parametrize("damage", ["cut", "changed", "not packed"])
def test_a_damaged_file_is_not_kept(server, options, damage):
    """It is noticed, and no half file remains."""
    packed = gzip.compress(fake_message(1, 5000))
    data = {
        "cut": packed[:-12],
        "changed": packed[:-8] + bytes(4) + packed[-4:],
        "not packed": fake_message(1, 5000),
    }[damage]
    server.files[f"{FOLDER}/20240507/{NAME}_20240507-010042.grib2.gz"] = data
    H = MRMS("2024-05-07 01:00", **options)
    with pytest.raises((DownloadError, SourceUnavailableError)):
        H.download()
    assert not [path for path in options["save_dir"].rglob("*") if path.is_file()]


def test_a_lost_connection_is_tried_again(server, scans, options):
    """A gzipped file cannot be continued, so it starts again."""
    path = f"{FOLDER}/20240507/{NAME}_20240507-010042.grib2.gz"
    server.faults[path] = ["drop"]
    H = MRMS("2024-05-07 01:00", **options)
    assert H.download().read_bytes() == scans["20240507-010042"]


# ── Forecasts ──────────────────────────────────────────────────────────────────


def issue(server, *names: str, product: str = "temp") -> None:
    """Publish NDFD files with these names."""
    for name in names:
        time = name.rpartition("_")[2]
        folder = f"{time[:4]}/{time[4:6]}/{time[6:8]}"
        server.files[f"/ndfd/wmo/{product}/{folder}/{name}"] = message()


@pytest.mark.parametrize(
    ("date", "time"),
    [
        ("2026-12-20 12:00", "202612201147"),
        ("2026-12-20 12:47", "202612201247"),
        ("2026-12-20 11:00", "202612192347"),
        ("2026-12-22 01:00", "202612201247"),
    ],
)
def test_the_newest_forecast_up_to_a_time(server, options, date, time):
    """A forecast from the future is never used."""
    times = ("202612192347", "202612201147", "202612201247")
    issue(server, *(f"YEUZ98_KWBN_{t}" for t in times))
    issue(server, "YEUZ88_KWBN_202612201148", "YEUZ97_KWBN_202612201149")
    H = NDFD(date, **options)
    assert H
    assert H.grib.endswith(f"/YEUZ98_KWBN_{time}")


def test_the_period_and_grid_are_in_the_name(server, options):
    """Each has its own number."""
    issue(server, "YEUZ97_KWBN_202612201133", "YEUZ88_KWBN_202612201147")
    H = NDFD("2026-12-20 12:00", period="4-7", **options)
    assert H.resolve().grib.endswith("YEUZ97_KWBN_202612201133")
    H = NDFD("2026-12-20 12:00", grid="coarse", **options)
    assert H.resolve().grib.endswith("YEUZ88_KWBN_202612201147")


def test_puerto_rico_changed_its_number(server, options):
    """The better of two files that were issued together is used."""
    issue(server, "YEAZ98_KWBN_202109011150")
    assert NDFD("2021-09-01 12:00", domain="puertorico", **options)
    issue(server, "YEAZ98_KWBN_202612201147", "YEAZ88_KWBN_202612201147")
    H = NDFD("2026-12-20 12:00", domain="puertorico", **options)
    assert "YEAZ88" in H.resolve().grib


def test_monthly_outlooks_go_back_further(server, options):
    """The one in force may be from the month before."""
    issue(server, "ZXUZ95_KWNC_202611191333", product="tmpabv30d")
    H = NDFD("2026-12-10", product="tmpabv30d", **options)
    assert H
    assert H.file_time == datetime(2026, 11, 19, 13, 33)
    assert H.run_times == "about once a month"


def test_latest_forecast(server, options):
    """The date becomes the time at which it was issued."""
    now = datetime.now(UTC).replace(tzinfo=None, second=0, microsecond=0)
    issue(server, f"YESZ98_KWBN_{now - timedelta(minutes=20):%Y%m%d%H%M}")
    H = NDFD.latest(domain="hawaii", **options)
    assert H.date == H.file_time == now - timedelta(minutes=20)
    with pytest.raises(DataNotFoundError, match="only made for conus, puertorico"):
        NDFD.latest(product="cig", domain="guam", **options)


@pytest.mark.parametrize(
    ("wrong", "reason"),
    [
        ({"product": "cig", "domain": "guam"}, "only made for conus, puertorico"),
        ({"product": "snow", "period": "4-7"}, "not made for days 4-7"),
        ({"product": "cig", "grid": "coarse"}, "no coarse grid"),
        ({"product": "wgust", "period": "4-7", "grid": "coarse"}, "only made for"),
    ],
)
def test_what_ndfd_does_not_have(options, wrong, reason):
    """A missing file is explained."""
    assert reason in NDFD("2026-12-20", **wrong, **options)._reasons()[-1]


def test_ndfd_has_no_step(options):
    """All lead times are in one file."""
    with pytest.raises(ValueError, match="all lead times"):
        NDFD("2026-12-20", 6, **options)
