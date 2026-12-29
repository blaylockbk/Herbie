"""Tests for the NCAR archive of GFS files (no network needed)."""

import warnings
from pathlib import Path

import pytest

from herbie import Herbie, core


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Pretend that every GRIB file exists, and that none has an index."""
    monkeypatch.setattr(core.Herbie, "_check_grib", lambda self, url: True)
    monkeypatch.setattr(core.Herbie, "_check_idx", lambda self, url: (False, None))


def _gfs(tmp_path, date="2016-01-15", **kwargs):
    return Herbie(date, model="gfs", save_dir=tmp_path, verbose=False, **kwargs)


@pytest.mark.parametrize("date", ["2016-01-15", "2022-01-01"])
def test_ncar_address(tmp_path, date):
    """The archive moved from data.rda.ucar.edu to data.gdex.ucar.edu."""
    H = _gfs(tmp_path, date, priority="ncar_gdex")
    assert H.grib_source == "ncar_gdex"
    assert H.grib == (
        f"https://data.gdex.ucar.edu/d084001/{H.date:%Y/%Y%m%d}/"
        f"gfs.0p25.{H.date:%Y%m%d}00.f000.grib2"
    )


@pytest.mark.parametrize("date", ["2020-06-01", "2022-01-01"])
def test_ncar_is_the_last_resort(tmp_path, date):
    """These files have another grid and no index, so all others come first."""
    assert list(_gfs(tmp_path, date).SOURCES)[-1] == "ncar_gdex"


def test_old_name_in_priority(tmp_path):
    """The old name still works, and the warning points to the user's code."""
    with pytest.warns(FutureWarning, match="'ncar_gdex'") as record:
        H = Herbie("2016-01-15", model="gfs", priority=["ncar_rda"], save_dir=tmp_path)
    assert H.grib_source == "ncar_gdex"
    renamed = [w for w in record if "ncar_gdex" in str(w.message)]
    assert Path(renamed[0].filename).name == Path(__file__).name


def test_old_name_in_download(tmp_path, monkeypatch):
    """The old name also works in ``download(source=...)``."""
    urls = []

    def fake_download(url, *args, **kwargs):
        urls.append(url)
        raise ConnectionError

    monkeypatch.setattr(core, "download_with_requests", fake_download)
    H = _gfs(tmp_path)
    with (
        pytest.warns(FutureWarning, match="'ncar_gdex'"),
        pytest.raises(ConnectionError),
    ):
        H.download(source="ncar_rda")
    assert urls[0].startswith("https://data.gdex.ucar.edu/")


def test_new_name_does_not_warn(tmp_path):
    """Only the old name warns."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        _gfs(tmp_path, priority=["ncar_gdex"])
