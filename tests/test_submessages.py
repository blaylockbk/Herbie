"""Test subsets of GRIB files that pack two fields in one message.

RAP and NAM store U and V wind as submessages: the index has a line for each
(12.1 and 12.2), but both lines have the start byte of the same message.

In response to:
https://github.com/blaylockbk/Herbie/issues/192
https://github.com/blaylockbk/Herbie/issues/386
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from herbie import Herbie

HGT, WIND, TMP, LAST_WIND = b"\x01" * 100, b"\x02" * 50, b"\x03" * 70, b"\x04" * 30


@pytest.fixture
def local_herbie(tmp_path):
    """Herbie object pointing at a tiny local file with U and V in one message."""
    grib_path = tmp_path / "test.grib2"
    grib_path.write_bytes(HGT + WIND + TMP + LAST_WIND)
    idx_path = tmp_path / "test.grib2.idx"
    idx_path.write_text(
        "1:0:d=2026122900:HGT:100 mb:anl:\n"
        "2.1:100:d=2026122900:UGRD:100 mb:anl:\n"
        "2.2:100:d=2026122900:VGRD:100 mb:anl:\n"
        "3:150:d=2026122900:TMP:100 mb:anl:\n"
        "4.1:220:d=2026122900:UGRD:10 m above ground:anl:\n"
        "4.2:220:d=2026122900:VGRD:10 m above ground:anl:\n"
    )

    with (
        patch.object(Herbie, "find_grib", return_value=(str(grib_path), "local")),
        patch.object(Herbie, "find_idx", return_value=(str(idx_path), "local")),
    ):
        return Herbie("2026-12-29", model="rap", save_dir=tmp_path, verbose=False)


def test_submessages_share_one_byte_range(local_herbie):
    """Every submessage has the byte range of the whole message."""
    ranges = local_herbie.inventory()["range"].to_list()
    assert ranges == ["0-99", "100-149", "100-149", "150-219", "220-", "220-"]


@pytest.mark.parametrize(
    "search, expected",
    [
        ("UGRD:100 mb", WIND),
        ("VGRD:100 mb", WIND),
        (":[UV]GRD:100 mb", WIND),
        (":[UV]GRD:", WIND + LAST_WIND),
        (":(?:HGT|UGRD|TMP):100 mb", HGT + WIND + TMP),
        ("UGRD:10 m", LAST_WIND),
        (":.GRD:10 m", LAST_WIND),
    ],
)
def test_subset_has_the_whole_message_once(local_herbie, search, expected):
    """A message is in the subset once if any of its fields was requested."""
    result = local_herbie.download(search)
    assert result is not None
    assert Path(result).read_bytes() == expected
