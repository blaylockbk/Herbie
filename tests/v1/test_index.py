"""Reading the indexes of GRIB files, which every search needs."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from herbie import Herbie

from ..fake_grib import FIELDS, GLOBAL_GRID, publish
from .conftest import HRRR_AWS

IFS = (
    "https://storage.googleapis.com/ecmwf-open-data/20240301/12z/ifs/0p25/oper/"
    "20240301120000-6h-oper-fc.grib2"
)


@pytest.fixture
def with_index(tmp_path):
    """Return a function that makes an object which reads a text as its index."""

    def make(text):
        H = Herbie("2011-04-27 18:00", model="rap_historical", product="analysis")
        H.idx = tmp_path / "test.inv"
        H.idx.write_text(text)
        H.idx_source = "local"
        return H

    return make


def test_an_index_of_ncep(H, hrrr_file):
    """One row for each message, with its place in the file."""
    df = H.inventory()
    assert df.grib_message.tolist() == list(range(1, len(FIELDS) + 1))
    assert df.start_byte.iloc[1] == len(hrrr_file.messages[0])
    assert (df.end_byte + 1).iloc[:-1].tolist() == df.start_byte.iloc[1:].tolist()
    assert pd.isna(df.end_byte.iloc[-1]), "It is not known where the last one ends."
    assert df.range.iloc[-1].endswith("-")
    assert (df.reference_time == pd.Timestamp("2024-01-01 06:00")).all()
    assert df.attrs["model"] == "hrrr"


def test_an_index_of_ecmwf(web):
    """These are written in another format."""
    messages = publish(web, IFS, datetime(2024, 3, 1, 12), 6, grid=GLOBAL_GRID)
    df = Herbie("2024-03-01 12:00", model="ifs", fxx=6).inventory()
    assert df.start_byte.iloc[1] == len(messages[0])
    assert df.param.tolist() == [field.ecmwf["param"] for field in FIELDS]
    assert (df.valid_time == pd.Timestamp("2024-03-01 18:00")).all()


def test_an_index_is_downloaded_once(web, H):
    """It is kept in memory, and saved for the next time."""
    H.inventory()
    H.inventory("TMP")
    assert web.asked("GET") == [HRRR_AWS + ".idx"]
    assert H.idx_source == "aws"
    assert Herbie(H.date, model="hrrr").idx_source == "local"


@pytest.mark.parametrize(
    ("search", "count"),
    [
        (None, len(FIELDS)),
        (":", len(FIELDS)),
        (":TMP:", 2),
        (":500 mb:", 2),
        ("TMP:2 m", 1),
        (":(?:U|V)GRD:10 m above", 2),
        (":.GRD:", 2),
        (":TMP:surface", 0),
    ],
)
def test_searching(H, search, count):
    """A search is a regular expression."""
    assert len(H.inventory(search)) == count


def test_help_if_nothing_was_found(H, capsys):
    """Only if it was asked for."""
    H.inventory("NOTHING")
    assert capsys.readouterr().out == ""
    H.inventory("NOTHING", verbose=True)
    assert "No GRIB messages found" in capsys.readouterr().out


def test_the_old_name_of_search(H):
    """``searchString`` still works everywhere."""
    with pytest.warns(DeprecationWarning, match="renamed `search`"):
        assert len(H.inventory(searchString="TMP:2 m")) == 1
    with pytest.warns(DeprecationWarning, match="renamed `search`"):
        path = H.get_localFilePath(searchString="TMP:2 m")
    with pytest.warns(DeprecationWarning, match="renamed `search`"):
        assert H.download(searchString="TMP:2 m") == path


def test_a_file_without_an_index(web, hrrr_file):
    """The error says what can be done."""
    del web[HRRR_AWS + ".idx"]
    H = Herbie("2024-01-01 06:00", model="hrrr")
    assert H.grib
    with pytest.raises(ValueError, match="Download the full file first"):
        H.inventory()


# ── Unusual indexes ────────────────────────────────────────────────────────

# From ruc2anl_252_20110427_1800_000.inv, the file of #437. It was written by wgrib,
# which is for GRIB1, and the descriptions have an open quote.
WGRIB = """\
230:21964390:D=2011042718:VGRD:10 m above gnd:kpds=34,105,10:anl:winds in grid direction:"v wind [m/s]
231:22040674:D=2011042718:TMP:2 m above gnd:kpds=11,105,2:anl:winds in grid direction:"Temp. [K]
238:22701648:D=2011042718:NCPCP:sfc:kpds=62,1,0:0-0hr acc:winds in grid direction:"Large scale precipitation [kg/m^2]
"""
WGRIB2 = """\
1:0:d=2011042718:TMP:2 m above ground:anl:
2:200:d=2011042718:APCP:surface:0-1 hour acc fcst:prob >0.254:
"""
# U and V wind in one message, as in files of the RAP and NAM (#192, #386).
SUBMESSAGES = """\
1:0:d=2026122900:HGT:100 mb:anl:
2.1:100:d=2026122900:UGRD:100 mb:anl:
2.2:100:d=2026122900:VGRD:100 mb:anl:
3:150:d=2026122900:TMP:100 mb:anl:
4.1:220:d=2026122900:UGRD:10 m above ground:anl:
4.2:220:d=2026122900:VGRD:10 m above ground:anl:
"""


def test_wgrib(with_index):
    """Each line is one message."""
    df = with_index(WGRIB).inventory()
    assert df.grib_message.tolist() == [230, 231, 238]
    assert df.range.tolist() == ["21964390-22040673", "22040674-22701647", "22701648-"]
    assert (df.reference_time == pd.Timestamp("2011-04-27 18:00")).all()
    assert df.variable.tolist() == ["VGRD", "TMP", "NCPCP"]
    assert df.level.tolist() == ["10 m above gnd", "2 m above gnd", "sfc"]
    assert df.forecast_time.tolist() == ["anl", "anl", "0-0hr acc"]


@pytest.mark.parametrize("search", ["TMP:2 m", ":TMP:2 m above gnd:anl:", "kpds=11,"])
def test_searching_wgrib(with_index, search):
    """The fields have the usual order in a search."""
    assert with_index(WGRIB).inventory(search).grib_message.tolist() == [231]


def test_wgrib2(with_index):
    """Some lines have more columns than others."""
    df = with_index(WGRIB2).inventory()
    assert (df.reference_time == pd.Timestamp("2011-04-27 18:00")).all()
    assert df.forecast_time.tolist() == ["anl", "0-1 hour acc fcst"]
    assert df.search_this.tolist() == [
        ":TMP:2 m above ground:anl:",
        ":APCP:surface:0-1 hour acc fcst:prob >0.254:",
    ]


# From blend.t12z.core.f006.co.grib2.idx of 2026-12-30.
NBM = """\
13:13065024:d=2026123012:CAPE:surface:6 hour fcst:
14:14331634:d=2026123012:CAPE:surface:6 hour fcst:ens std dev
70:67587712:d=2026123012:CAPE:surface:6 hour fcst:10% level
"""


def test_search_for_a_field_without_more_columns(with_index):
    """Empty columns are not in the text, so ``$`` finds only the forecast (#592)."""
    df = with_index(NBM).inventory(":CAPE:surface:6 hour fcst:$")
    assert df.grib_message.tolist() == [13]


def test_submessages(with_index):
    """Each one has the place of the whole message."""
    ranges = with_index(SUBMESSAGES).inventory()["range"].tolist()
    assert ranges == ["0-99", "100-149", "100-149", "150-219", "220-", "220-"]


def test_wgrib2_makes_the_missing_index_of_a_local_file(web, hrrr_file, monkeypatch):
    """If the program is installed."""
    text = web[HRRR_AWS + ".idx"].decode()
    del web[HRRR_AWS + ".idx"]
    Herbie("2024-01-01 06:00", model="hrrr").download()
    monkeypatch.setattr("herbie.core.wgrib2", "wgrib2")
    monkeypatch.setattr("herbie.core.wgrib2_idx", lambda path: text)
    H = Herbie("2024-01-01 06:00", model="hrrr")
    assert len(H.inventory()) == len(FIELDS)
    assert H.idx_source == "generated"
