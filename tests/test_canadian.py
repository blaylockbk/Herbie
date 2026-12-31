"""
Tests for downloading Canadian models HRDPS and RDPS model.

Herbie support for Canadian models is a minimal at best. If you would
like to help support this, please let me know in a new issue/PR/or discussion.

DRAGONS:

At ~00Z the HRDPS servers are cleared of the previous day's forecasts.
The next forecast arrives at ~06Z. During the interim period these tests are skipped.

The server often does not answer, above all on GitHub, and then they are skipped too.
"""

import functools
import sys
from datetime import datetime, timedelta

import pytest
import requests

from herbie import Herbie, config

now = datetime.now()
today = datetime(now.year, now.month, now.day, now.hour) - timedelta(hours=6)
yesterday = today - timedelta(days=1)
yesterday_12z = yesterday.replace(hour=12, minute=0)
today_str = today.strftime("%Y-%m-%d %H:%M")
yesterday_12z_str = yesterday_12z.strftime("%Y-%m-%d %H:%M")

hrdps_continental_url = (
    f"https://dd.weather.gc.ca/{yesterday_12z:%Y%m%d}/WXO-DD/model_hrdps/continental"
)
hrdps_north_url = (
    f"https://dd.weather.gc.ca/{yesterday_12z:%Y%m%d}/WXO-DD/model_hrdps/north"
)
rdps_url = f"https://dd.weather.gc.ca/{yesterday_12z:%Y%m%d}/WXO-DD/model_rdps"
gdps_url = f"https://dd.weather.gc.ca/{yesterday_12z:%Y%m%d}/WXO-DD/model_gdps"
reps_url = f"https://dd.weather.gc.ca/{yesterday_12z:%Y%m%d}/WXO-DD/ensemble/reps"
geps_url = f"https://dd.weather.gc.ca/{yesterday_12z:%Y%m%d}/WXO-DD/ensemble/geps"

save_dir = config["default"]["save_dir"] / "Herbie-Tests-Data/"


def needs_server(url):
    """Skip a test if the folder is not there, or if the server does not answer."""

    def decorate(test):
        @functools.wraps(test)
        def run(*args):
            try:
                is_there = requests.head(url, timeout=5).ok
                if is_there:
                    test(*args)
            except (requests.ConnectionError, requests.Timeout) as error:
                pytest.skip(f"dd.weather.gc.ca did not answer: {error}")
            if not is_there:
                pytest.skip(f"{url} is not there")

        return run

    return decorate


def check_found(H):
    """Fail if the file is not on the server.

    Herbie also finds nothing if the server did not answer. So ask again, and skip
    the test if the file is there after all. An error skips it in `needs_server`.
    """
    if not H:
        for url in H.SOURCES.values():
            if requests.head(url, timeout=10).ok:
                pytest.skip("dd.weather.gc.ca did not answer the first time")
    assert H


# Remove all previous test data
for i in (save_dir / "hrdps").rglob("*"):
    if i.is_file():
        i.unlink()


class TestHRDPS:
    @needs_server(hrdps_continental_url)
    def test_hrdps_download(self):
        H = Herbie(
            yesterday_12z,
            model="hrdps",
            product="continental",
            variable="TMP",
            level="AGL-2m",
            overwrite=True,
            save_dir=save_dir,
        )
        check_found(H)
        f = H.download()
        assert H.get_localFilePath().exists()
        f.unlink()

    @needs_server(hrdps_north_url)
    def test_hrdps_north_download(self):
        H = Herbie(
            yesterday_12z,
            model="hrdps",
            product="north",
            variable="RH",
            level="ISBL_0550",
            overwrite=True,
            save_dir=save_dir,
        )
        check_found(H)
        f = H.download()
        assert H.get_localFilePath().exists()
        f.unlink()

    @needs_server(hrdps_continental_url)
    def test_hrdps_xarray(self):
        H = Herbie(
            yesterday_12z,
            model="hrdps",
            product="continental",
            variable="TMP",
            level="AGL-2m",
            overwrite=True,
            save_dir=save_dir,
        )
        check_found(H)
        H.xarray(remove_grib=False)
        assert H.get_localFilePath().exists()
        H.get_localFilePath().unlink()


class TestRDPS:
    @needs_server(rdps_url)
    def test_rdps_download(self):
        H = Herbie(
            yesterday_12z,
            model="rdps",
            variable="AirTemp",
            level="IsbL-0550",
            overwrite=True,
            save_dir=save_dir,
        )
        check_found(H)
        f = H.download()
        assert H.get_localFilePath().exists()
        f.unlink()


class TestGDPS:
    @needs_server(gdps_url)
    def test_gdps_download(self):
        H = Herbie(
            yesterday_12z,
            model="gdps",
            variable="AirTemp",
            level="IsbL-0550",
            overwrite=True,
            save_dir=save_dir,
        )
        check_found(H)
        f = H.download()
        assert H.get_localFilePath().exists()
        f.unlink()

    @needs_server(gdps_url)
    def test_gdps_alias_download(self):
        H = Herbie(
            yesterday_12z,
            model="gdps",
            product="15km/grib2/lat_lon",
            variable="AirTemp",
            level="IsbL-0550",
            overwrite=True,
            save_dir=save_dir,
        )
        check_found(H)
        f = H.download()
        assert H.get_localFilePath().exists()
        f.unlink()


class TestREPS:
    @needs_server(reps_url)
    def test_reps_download(self):
        H = Herbie(
            yesterday_12z,
            fxx=6,
            model="reps",
            variable="AICEP",
            level="SFC",
            overwrite=True,
            save_dir=save_dir,
        )
        check_found(H)
        f = H.download()
        assert H.get_localFilePath().exists()
        f.unlink()


class TestGEPS:
    @needs_server(geps_url)
    def test_geps_download(self):
        H = Herbie(
            yesterday_12z,
            fxx=6,
            model="geps",
            product="geps-raw",
            variable="TMP",
            level="ISBL_1000",
            overwrite=True,
            save_dir=save_dir,
        )
        check_found(H)
        f = H.download()
        assert H.get_localFilePath().exists()
        f.unlink()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="Requires Python > 3.10")
@needs_server(hrdps_continental_url)
def test_hrdps_to_netcdf():
    """Check that a xarray Dataset can be written to a NetCDF file.

    It is important that I have haven't put any python objects in the
    xarray Dataset attributes.
    """
    H = Herbie(
        yesterday_12z,
        model="hrdps",
        product="continental",
        variable="TMP",
        level="AGL-2m",
        overwrite=True,
        save_dir=save_dir,
    )
    check_found(H)
    ds = H.xarray(remove_grib=False)
    ds.to_netcdf(save_dir / "test_hrdps_to_netcdf.nc")
