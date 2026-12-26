"""Index parsing, searching and byte-range grouping."""

from __future__ import annotations

import json
import re
from datetime import datetime

import polars as pl
import pytest

from herbie.v2._inventory import (
    count_extra_fields,
    create_download_groups,
    filter_inventory,
    parse_index,
    read_index,
    search_key,
)
from herbie.v2._search_help import print_search_help
from herbie.v2.models.ecmwf import IFS
from herbie.v2.models.hrrr import HRRR
from tests.v2.conftest import FIXTURES


def load(name: str) -> pl.DataFrame:
    """Read a saved index."""
    return read_index(FIXTURES / name, "file.grib2")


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
    NCEP_INDEXES,
)
def test_every_ncep_index_line_becomes_a_row(name):
    """Real NCEP indexes parse without losing messages."""
    lines = (FIXTURES / name).read_text().split()
    df = load(name)
    assert df.height == (FIXTURES / name).read_text().strip().count("\n") + 1
    assert lines
    assert df["start_byte"].null_count() == 0
    assert df["reference_time"].null_count() == 0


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


def test_parameters_given_by_number_are_named():
    """The Navy's index has numbers; those of the centre itself stay numbers."""
    own = "var discipline=0 center=58 local_table=1 parmcat=1 parm=225"
    raw = (
        "1:0:d=2026122300:var discipline=0 master_table=34 parmcat=0 parm=0:10 mb:6\n"
        f"2:100:d=2026122300:{own}:surface:6 hour fcst:\n"
        "3:200:d=2026122300:var discipline=0 master_table=2 parmcat=7 parm=206:sfc:6\n"
    )
    names = parse_index(raw, "x")["variable"].to_list()
    assert names == ["TMP", own, raw.splitlines()[2].split(":")[3]]


def test_requesting_one_submessage_fetches_the_message_once():
    """Sub-messages collapse to a single range, never an empty one."""
    df = load("rap_awp130pgrb_f06.idx").filter(pl.col("grib_message") == 12)
    groups = create_download_groups(df)
    assert groups.height == 1
    assert groups["end_byte"][0] > groups["start_byte"][0]


@pytest.mark.parametrize("name", ECMWF_INDEXES)
def test_ecmwf_end_byte_is_inclusive(name):
    """A message of length N at offset 0 ends at byte N - 1."""
    df = load(name).sort("start_byte")
    following = df["start_byte"].shift(-1).drop_nulls()
    assert ((following - 1) == df["end_byte"].head(df.height - 1)).all()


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
        ":TMP:2 m",
        ":TMP:",
        ":500 mb:",
        "[UV]GRD:10 m",
        ":[UV]GRD:10 m above",
        "(?:TMP|RH):.* mb",
        "6 hour fcst:$",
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


def test_strings_and_polars_filters_combine():
    """A list may mix search strings and expressions; all must match."""
    model = model_with_index(HRRR, "hrrr_sfc_f06.idx")
    mixed = model.inventory(["TMP|RH", pl.col("level") == "2 m above ground"])
    assert sorted(mixed["variable"]) == ["RH", "TMP"]


def test_fields_packed_together_are_counted():
    """Asking for U only also brings V, and the user is told how many."""
    df = load("rap_awp130pgrb_f06.idx")
    wind = df.filter(pl.col("grib_message") == 12)
    assert count_extra_fields(df, wind.filter(pl.col("variable") == "UGRD")) == 1
    assert count_extra_fields(df, wind) == 0
    assert count_extra_fields(load("hrrr_sfc_f06.idx"), df.head(0)) == 0


def test_different_filters_have_different_cache_names():
    """Long filters differ even where their printed form is shortened."""
    levels = [f"{i} mb" for i in range(1000)]
    one = pl.col("level").is_in(levels)
    two = pl.col("level").is_in([*levels[:500], "x", *levels[501:]])
    assert search_key(one) != search_key(two)
    assert search_key(["TMP", one]) != search_key(one)


def test_an_index_that_does_not_fit_its_file(fake, server, ecmwf_file, monkeypatch):
    """ECMWF published such an index for the AIFS probabilities in late 2026."""
    good = server.files["/ec/oper-fc.index"]
    records = [json.loads(line) for line in good.splitlines()]
    records[1]["_offset"] -= 50
    bad = "\n".join(json.dumps(record) for record in records).encode()
    server.files["/ec/oper-fc.index"] = bad

    model = fake.ecmwf()
    with pytest.warns(UserWarning, match="does not fit its file"):
        assert model.inventory().height == 3

    # Once the whole file is here, an index made from it is used instead.
    def make(path, _method):
        index = path.with_name(path.name + ".index")
        index.write_bytes(good)
        return index

    monkeypatch.setattr("herbie.v2._base.generate_local_index", make)
    model.download()
    again = model.inventory(":t:")
    assert again["start_byte"].to_list() == [records[1]["_offset"] + 50]
    assert model.idx_source == "generated"
    assert model.download(":t:").read_bytes()[-4:] == b"7777"


@pytest.mark.parametrize(
    ("model", "tip"),
    [("ncep", "TMP:2 m above ground"), ("ecmwf", ":10[uv]:")],
)
def test_a_search_without_result_gives_tips(
    fake, ncep_file, ecmwf_file, capsys, model, tip
):
    """They are for the kind of names that the file has, and can be turned off."""
    H = getattr(fake, model)(verbose=True)
    assert H.inventory(r"\d{40}").is_empty()
    assert tip in capsys.readouterr().out
    H.verbose = False
    H.inventory(r"\d{40}")
    assert not capsys.readouterr().out


def test_tips_for_folders_use_names_that_exist(capsys):
    """Canada has its own names for variables, and not the same in every model."""
    print_search_help("directory")
    tips = re.findall(r'"([^"]+)" +→', capsys.readouterr().out)
    df = pl.DataFrame(
        {
            "variable": ["AirTemp", "TMP", "WindSpeed"],
            "level": ["AGL-2m", "AGL-2m", "IsbL-0500"],
            "filename": ["a", "b", "c"],
        }
    )
    assert len(tips) == 4
    for tip in tips:
        assert filter_inventory(df, tip)[0].height, tip
