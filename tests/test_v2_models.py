"""Offline tests for v2 model URL construction and parameter handling."""

from datetime import datetime
from io import StringIO
from unittest.mock import Mock, patch

import pytest

from herbie.v2._download import _fetch_remote_range
from herbie.v2._inventory import create_download_groups, read_index
from herbie.v2.models.ecmwf import IFS
from herbie.v2.models.gfs import GDAS, GFS
from herbie.v2.models.hrrr import HRRR
from herbie.v2.models.rrfs import REFS, RRFS


def test_hrrr_uses_original_archive_file_layout():
    """Construct the expected operational HRRR URL and forecast step."""
    model = HRRR(datetime(2024, 6, 15, 18), step=6, product="sfc")

    assert model.SOURCES["aws"].url == (
        "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/"
        "hrrr.20240615/conus/hrrr.t18z.wrfsfcf06.grib2"
    )


def test_rrfs_passes_step_to_template_and_selects_para_urls():
    """Use normalized step and pre-implementation URLs for RRFS."""
    model = RRFS(datetime(2026, 6, 1), step=12)

    assert model.params["step"] == 12
    assert model.SOURCES["aws"].url == (
        "https://noaa-rrfs-pds.s3.amazonaws.com/"
        "rrfs.20260601/00/rrfs.t00z.prslev.3km.f012.conus.grib2"
    )
    assert "/rrfs/para/" in model.SOURCES["nomads"].url


def test_rrfs_uses_operational_urls_after_implementation():
    """Switch RRFS sources at the operational implementation date."""
    model = RRFS(datetime(2026, 9, 1), step=12)

    assert model.SOURCES["aws"].url.startswith(
        "https://noaa-rrfs-ops-pds.s3.amazonaws.com/"
    )
    assert "/rrfs/v1.0/" in model.SOURCES["nomads"].url


def test_refs_defaults_to_first_available_forecast_step():
    """Default REFS initialization to its first available lead time."""
    model = REFS(datetime(2026, 9, 1))

    assert model.step == 1
    assert model.params["step"] == 1
    assert ".f01.conus.grib2" in model.SOURCES["aws"].url
    assert model.SOURCES["aws"].url.startswith(
        "https://noaa-rrfs-ops-pds.s3.amazonaws.com/"
    )


def test_refs_explicit_zero_step_uses_legacy_fallback():
    """Map explicit REFS f000 requests to f001 with a warning."""
    with pytest.warns(UserWarning, match="REFS does not include step=0"):
        model = REFS(datetime(2026, 9, 1), step=0)

    assert model.step == 1
    assert model.params["step"] == 1


def test_refs_rejects_ffri_outside_conus():
    """Reject the CONUS-only flash-flood product on other domains."""
    with pytest.raises(ValueError, match="only available for domain='conus'"):
        REFS(datetime(2026, 9, 1), product="ffri", domain="ak")


@pytest.mark.parametrize(
    ("model_class", "model_name"),
    [(GFS, "gfs"), (GDAS, "gdas")],
)
def test_gfs_family_uses_historical_url_layout(model_class, model_name):
    """Switch GFS and GDAS URL layouts at the v16.0 transition."""
    old = model_class(datetime(2021, 3, 22))
    new = model_class(datetime(2021, 3, 23))

    assert f"/{model_name}.20210322/00/atmos/" not in old.SOURCES["aws"].url
    assert f"/{model_name}.20210323/00/atmos/" in new.SOURCES["aws"].url


@pytest.mark.parametrize(
    ("product", "filename"),
    [("scda", "-oper-fc.grib2"), ("scwv", "-wave-fc.grib2")],
)
def test_ifs_maps_short_cutoff_products_after_stream_change(product, filename):
    """Map pre-50r1 stream names to their operational equivalents."""
    model = IFS(datetime(2026, 6, 1), product=product)

    assert f"/{product}/" not in model.SOURCES["aws"].url
    assert filename in model.SOURCES["aws"].url


def test_subset_download_rejects_servers_that_ignore_range(tmp_path):
    """Refuse a full-file response to a subset Range request."""
    response = Mock()
    response.status_code = 200
    response.headers = {"Content-Length": "999999"}

    with (
        patch("herbie.v2._download.requests.get", return_value=response),
        pytest.raises(RuntimeError, match="Range request not honored"),
    ):
        _fetch_remote_range(
            "https://example.test/data.grib2", 0, 100, tmp_path / "part"
        )

    response.close.assert_called_once()


def test_wgrib2_inventory_parsing_and_grouping():
    """Parse common NCEP indexes and coalesce adjacent message byte ranges."""
    index = (
        "1:0:d=2026090100:TMP:2 m above ground:anl:\n"
        "2:100:d=2026090100:UGRD:10 m above ground:anl:\n"
    )
    inventory = read_index(
        StringIO(index),
        source_url="https://example.test/data.grib2",
    )

    assert inventory["variable"].to_list() == ["TMP", "UGRD"]
    assert inventory["end_byte"].to_list() == [99, None]
    assert len(create_download_groups(inventory)) == 1
