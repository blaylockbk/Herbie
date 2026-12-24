"""Index parsing, searching and byte-range grouping."""

from __future__ import annotations

from datetime import datetime
from io import StringIO

import polars as pl
import pytest

from herbie.v2._inventory import create_download_groups, read_index
from herbie.v2.models.ecmwf import IFS
from herbie.v2.models.hrrr import HRRR
from tests.v2.conftest import FIXTURES

phase1 = pytest.mark.xfail(reason="fixed in phase 1 (correct core)")


def load(name: str) -> pl.DataFrame:
    """Read a saved index."""
    style = "eccodes" if name.endswith(".index") else "wgrib2"
    return read_index(
        StringIO((FIXTURES / name).read_text()), style, source_url="file.grib2"
    )


def model_with_index(cls, name: str, **kwargs):
    """Return a model whose inventory is a saved index."""
    model = cls("2026-12-22 12:00", step=6, verbose=False, **kwargs)
    model.__dict__["_index_df"] = load(name)
    return model


def v1_search(name: str, search: str) -> list[int]:
    """Return start bytes selected by the real v1 search code."""
    from herbie import Herbie

    model = object.__new__(Herbie)
    model.IDX_STYLE = "eccodes" if name.endswith(".index") else "wgrib2"
    model.idx = FIXTURES / name
    model.idx_source = "local"
    model.grib = "file.grib2"
    model.verbose = False
    model.model, model.product, model.fxx = "test", "test", 6
    model.date = datetime(2026, 12, 22, 12)
    df = model.index_as_dataframe
    return df[df.search_this.str.contains(search)].start_byte.astype(int).to_list()


NCEP_INDEXES = sorted(p.name for p in FIXTURES.glob("*.idx"))
ECMWF_INDEXES = sorted(p.name for p in FIXTURES.glob("*.index"))


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(n, marks=phase1 if n.startswith("rap") else ())
        for n in NCEP_INDEXES
    ],
)
def test_every_ncep_index_line_becomes_a_row(name):
    """Real NCEP indexes parse without losing messages."""
    lines = (FIXTURES / name).read_text().split()
    df = load(name)
    assert df.height == (FIXTURES / name).read_text().strip().count("\n") + 1
    assert lines
    assert df["start_byte"].null_count() == 0
    assert df["reference_time"].null_count() == 0


@phase1
def test_submessages_share_one_byte_range():
    """``12.1`` and ``12.2`` are two fields stored in one GRIB message."""
    df = load("rap_awp130pgrb_f06.idx")
    pair = df.filter(pl.col("grib_message") == 12)
    assert pair["submessage"].to_list() == [1, 2]
    assert pair["variable"].to_list() == ["UGRD", "VGRD"]
    assert pair["start_byte"].n_unique() == 1
    assert pair["end_byte"].n_unique() == 1
    following = df.filter(pl.col("grib_message") == 13)["start_byte"][0]
    assert pair["end_byte"][0] == following - 1


@phase1
def test_requesting_one_submessage_fetches_the_message_once():
    """Sub-messages collapse to a single range, never an empty one."""
    df = load("rap_awp130pgrb_f06.idx").filter(pl.col("grib_message") == 12)
    groups = create_download_groups(df)
    assert groups.height == 1
    assert groups["end_byte"][0] > groups["start_byte"][0]


@pytest.mark.parametrize("name", ECMWF_INDEXES)
@phase1
def test_ecmwf_end_byte_is_inclusive(name):
    """A message of length N at offset 0 ends at byte N - 1."""
    df = load(name).sort("start_byte")
    following = df["start_byte"].shift(-1).drop_nulls()
    assert ((following - 1) == df["end_byte"].head(df.height - 1)).all()


@phase1
def test_grouping_follows_bytes_not_message_numbers():
    """A gap between consecutive message numbers must not be downloaded."""
    df = pl.DataFrame(
        {
            "grib_message": [1, 2, 3],
            "start_byte": [0, 500, 600],
            "end_byte": [99, 599, 699],
            "source": ["a", "a", "a"],
        }
    )
    groups = create_download_groups(df)
    assert groups.select("start_byte", "end_byte").rows() == [(0, 99), (500, 699)]


@phase1
def test_grouping_keeps_files_apart():
    """Ranges from different files are never merged."""
    df = pl.DataFrame(
        {
            "grib_message": [1, 2, 1, 2],
            "start_byte": [0, 100, 0, 100],
            "end_byte": [99, None, 99, None],
            "source": ["a", "a", "b", "b"],
        }
    )
    groups = create_download_groups(df)
    assert groups.select("source", "start_byte", "end_byte").rows() == [
        ("a", 0, None),
        ("b", 0, None),
    ]


@pytest.mark.parametrize(
    "search",
    [
        "TMP:2 m above ground",
        pytest.param(":TMP:2 m", marks=phase1),
        pytest.param(":TMP:", marks=phase1),
        ":500 mb:",
        "[UV]GRD:10 m",
        pytest.param(":[UV]GRD:10 m above", marks=phase1),
        "(?:TMP|RH):.* mb",
        pytest.param("6 hour fcst:$", marks=phase1),
    ],
)
def test_ncep_search_matches_v1(search):
    """A v1 search string selects the same messages in v2."""
    name = "hrrr_sfc_f06.idx"
    expected = v1_search(name, search)
    assert expected, "the search should match something"
    found = model_with_index(HRRR, name).inventory(search)
    assert found["start_byte"].to_list() == expected


@pytest.mark.parametrize(
    "search",
    [
        ":2t:",
        "2t",
        ":sfc:",
        ":t:500:pl",
        ":[uv]:850:pl:",
        ":10[uv]:",
        "gh:500",
    ],
)
@phase1
def test_ecmwf_search_matches_v1(search):
    """ECMWF searches agree with v1, including fields without a level."""
    name = "ifs_oper_0p25_f006.index"
    expected = v1_search(name, search)
    assert expected, "the search should match something"
    found = model_with_index(IFS, name).inventory(search)
    assert found["start_byte"].to_list() == expected


def test_polars_filters_select_columns():
    """Polars expressions are applied exactly as written."""
    model = model_with_index(HRRR, "hrrr_sfc_f06.idx")
    one = model.inventory(pl.col("variable") == "TMP")
    assert set(one["variable"]) == {"TMP"}
    both = model.inventory(
        [pl.col("variable") == "TMP", pl.col("level") == "2 m above ground"]
    )
    assert both.height == 1


@phase1
def test_strings_and_polars_filters_combine():
    """A list may mix search strings and expressions; all must match."""
    model = model_with_index(HRRR, "hrrr_sfc_f06.idx")
    mixed = model.inventory(["TMP|RH", pl.col("level") == "2 m above ground"])
    assert sorted(mixed["variable"]) == ["RH", "TMP"]
