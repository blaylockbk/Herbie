"""Tests for reading the index files of old GRIB1 archives.

Those files were written by wgrib (`wgrib -v`), not by wgrib2. No network is used.
"""

import pandas as pd
import pytest

from herbie import Herbie, core

# Lines from ruc2anl_252_20110427_1800_000.inv, the file named in
# https://github.com/blaylockbk/Herbie/issues/437
WGRIB_INDEX = """\
230:21964390:D=2011042718:VGRD:10 m above gnd:kpds=34,105,10:anl:winds in grid direction:"v wind [m/s]
231:22040674:D=2011042718:TMP:2 m above gnd:kpds=11,105,2:anl:winds in grid direction:"Temp. [K]
238:22701648:D=2011042718:NCPCP:sfc:kpds=62,1,0:0-0hr acc:winds in grid direction:"Large scale precipitation [kg/m^2]
"""

WGRIB2_INDEX = """\
1:0:d=2011042718:TMP:2 m above ground:anl:
2:200:d=2011042718:APCP:surface:0-1 hour acc fcst:prob >0.254:
"""


@pytest.fixture
def herbie_with_index(tmp_path, monkeypatch):
    """Make a Herbie object that reads the given text as its local index file."""
    monkeypatch.setattr(core.Herbie, "_check_grib", lambda self, url: False)
    monkeypatch.setattr(core.Herbie, "_check_idx", lambda self, url: (False, None))

    def make(text):
        H = Herbie(
            "2011-04-27 18:00",
            model="rap_historical",
            product="analysis",
            save_dir=tmp_path,
            verbose=False,
        )
        H.idx = tmp_path / "test.inv"
        H.idx.write_text(text)
        H.idx_source = "local"
        return H

    return make


def test_wgrib_index(herbie_with_index):
    """Each line is one message, although the descriptions have an open quote."""
    df = herbie_with_index(WGRIB_INDEX).inventory()

    assert df.grib_message.tolist() == [230, 231, 238]
    assert df.range.tolist() == [
        "21964390-22040673",
        "22040674-22701647",
        "22701648-",
    ]
    assert (df.reference_time == pd.Timestamp("2011-04-27 18:00")).all()
    assert df.variable.tolist() == ["VGRD", "TMP", "NCPCP"]
    assert df.level.tolist() == ["10 m above gnd", "2 m above gnd", "sfc"]
    assert df.forecast_time.tolist() == ["anl", "anl", "0-0hr acc"]


@pytest.mark.parametrize("search", ["TMP:2 m", ":TMP:2 m above gnd:anl:", "kpds=11,"])
def test_wgrib_index_search(herbie_with_index, search):
    """A search finds the message with the usual order of the fields."""
    df = herbie_with_index(WGRIB_INDEX).inventory(search)
    assert df.grib_message.tolist() == [231]


def test_wgrib2_index_is_unchanged(herbie_with_index):
    """The index files of wgrib2 are read as before."""
    df = herbie_with_index(WGRIB2_INDEX).inventory()

    assert (df.reference_time == pd.Timestamp("2011-04-27 18:00")).all()
    assert df.forecast_time.tolist() == ["anl", "0-1 hour acc fcst"]
    assert df.search_this.tolist() == [
        ":TMP:2 m above ground:anl:",
        ":APCP:surface:0-1 hour acc fcst:prob >0.254:",
    ]


# Lines from blend.t12z.core.f006.co.grib2.idx of 2026-12-30
NBM_INDEX = """\
13:13065024:d=2026123012:CAPE:surface:6 hour fcst:
14:14331634:d=2026123012:CAPE:surface:6 hour fcst:ens std dev
70:67587712:d=2026123012:CAPE:surface:6 hour fcst:10% level
"""


def test_search_field_without_extra_columns(herbie_with_index):
    """Empty columns are not part of the search text, so `$` finds the forecast."""
    df = herbie_with_index(NBM_INDEX).inventory(":CAPE:surface:6 hour fcst:$")
    assert df.grib_message.tolist() == [13]
