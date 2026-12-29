"""Test download() when the search pattern matches no GRIB message.

In response to:
https://github.com/blaylockbk/Herbie/issues/357
"""

import logging
from unittest.mock import patch

import pytest

from herbie import Herbie


@pytest.fixture
def local_herbie(tmp_path):
    """Herbie object pointing at a tiny local GRIB and index file."""
    grib_path = tmp_path / "test.grib2"
    grib_path.write_bytes(b"\x00" * 300)
    idx_path = tmp_path / "test.grib2.idx"
    idx_path.write_text("1:0:d=2025111300:TMP:2 m:0 hour:region:extra:more\n")

    with (
        patch.object(Herbie, "find_grib", return_value=(str(grib_path), "local")),
        patch.object(Herbie, "find_idx", return_value=(str(idx_path), "local")),
    ):
        H = Herbie(
            "2025-11-13 00:00",
            model="gefs",
            member="c00",
            product="atmos.5",
            fxx=24,
            save_dir=tmp_path,
            verbose=False,
        )
    H.IDX_STYLE = "wgrib2"
    return H


def test_download_no_match_returns_none(local_herbie, caplog):
    """No path is returned for a file that was never written, and a warning is logged."""
    search = ":NOT_A_VARIABLE:"
    with caplog.at_level(logging.WARNING, logger="herbie.core"):
        assert local_herbie.download(search) is None
    assert "No GRIB messages matched" in caplog.text
    assert not local_herbie.get_localFilePath(search).exists()
    assert not list(local_herbie.save_dir.rglob("*.part"))


def test_download_no_match_errors_raise(local_herbie):
    """With errors="raise", an empty search result raises."""
    with pytest.raises(ValueError, match="No GRIB messages matched"):
        local_herbie.download(":NOT_A_VARIABLE:", errors="raise")
    assert not list(local_herbie.save_dir.rglob("*.part"))
