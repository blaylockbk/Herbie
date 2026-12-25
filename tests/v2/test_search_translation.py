"""One search string for NOAA and ECMWF files."""

from __future__ import annotations

import warnings

import polars as pl
import pytest

from herbie.v2 import GFS, HRRR, IFS, DataNotFoundError
from herbie.v2._search_map import PRESSURE_LEVEL, SURFACE, suggest, translate
from tests.v2.test_inventory import load, model_with_index

IFS_INDEX = "ifs_oper_0p25_f006.index"
GFS_INDEX = "gfs_0p25_f006.idx"

BOTH = [
    # NOAA search, ECMWF search, ECMWF fields, NOAA fields
    (":TMP:2 m above ground", ":2t:", ["2t"], ["TMP"]),
    (":TMP:2 m a", "^:2t:sfc", ["2t"], ["TMP"]),
    ("[UV]GRD:10 m above", ":10[uv]:", ["10u", "10v"], ["UGRD", "VGRD"]),
    ("HGT:500 mb", ":gh:500:pl", ["gh"], ["HGT"]),
    (":(?:UGRD|VGRD):850 mb:", ":[uv]:850:", ["u", "v"], ["UGRD", "VGRD"]),
    (":TMP:surface:", ":skt:", ["skt"], ["TMP"]),
    ("PRMSL", ":msl:", ["msl"], ["PRMSL"]),
    ("PWAT", ":tcwv:", ["tcwv"], ["PWAT"]),
]


@pytest.mark.parametrize(("noaa", "ecmwf", "params", "variables"), BOTH)
def test_the_same_search_works_on_both(noaa, ecmwf, params, variables):
    """Each search finds the equivalent fields in either kind of file."""
    ifs = model_with_index(IFS, IFS_INDEX)
    gfs = model_with_index(GFS, GFS_INDEX)
    for search in (noaa, ecmwf):
        assert sorted(ifs.inventory(search)["param"]) == params, search
        assert sorted(gfs.inventory(search)["variable"]) == variables, search


def test_translation_agrees_with_the_native_search():
    """A translated search gives the same rows as a native one."""
    ifs = model_with_index(IFS, IFS_INDEX)
    levels = "(?:1000|850|500)"
    assert ifs.inventory(f":TMP:{levels} mb").equals(ifs.inventory(f":t:{levels}:"))


def test_ensemble_members_can_be_selected():
    """Members use NOAA's notation too."""
    model = model_with_index(IFS, "ifs_enfo_0p25_f006_head.index")
    found = model.inventory(r":TMP:2 m above ground:6 hour fcst:ENS=\+(?:1|29):")
    assert set(found["param"]) == {"2t"}
    assert set(found["number"]) <= {"1", "29"}


def test_a_native_match_is_never_translated():
    """Translation is a fallback only."""
    gfs = model_with_index(GFS, GFS_INDEX)
    assert set(gfs.inventory("TMP:")["variable"]) >= {"TMP"}
    df = load(GFS_INDEX)
    assert (
        gfs.inventory("TMP").height
        == df.filter(pl.col("variable").str.contains("TMP")).height
    )


def test_translation_can_be_turned_off():
    """``translate=False`` gives exactly what the file calls it."""
    ifs = model_with_index(IFS, IFS_INDEX)
    assert ifs.inventory("TMP:2 m above ground", translate=False).is_empty()


def test_polars_filters_are_not_translated():
    """Expressions refer to columns, which differ, so they are left alone."""
    ifs = model_with_index(IFS, IFS_INDEX)
    assert ifs.inventory(pl.col("param") == "TMP").is_empty()
    mixed = ifs.inventory(["TMP", pl.col("levelist") == "500"])
    assert mixed["param"].to_list() == ["t"]


def test_different_units_are_pointed_out():
    """Rain in metres instead of millimetres is worth a warning."""
    ifs = model_with_index(IFS, IFS_INDEX)
    with pytest.warns(UserWarning, match="metres"):
        assert ifs.inventory("APCP")["param"].to_list() == ["tp"]
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        ifs.inventory("TMP:2 m")
        ifs.inventory(":tp:")


def test_soil_layers_do_not_pretend_to_match():
    """ECMWF's top layer is 7 cm deep, so NOAA's 10 cm layer is not there."""
    ifs = model_with_index(IFS, IFS_INDEX)
    assert ifs.inventory("TSOIL:0-0.1 m below ground").is_empty()
    with pytest.warns(UserWarning, match="different depths"):
        assert ifs.inventory("TSOIL").height == 4


def test_sea_level_pressure_goes_by_several_names():
    """HRRR calls it MSLMA."""
    hrrr = model_with_index(HRRR, "hrrr_sfc_f06.idx")
    assert hrrr.inventory(":msl:")["variable"].to_list() == ["MSLMA"]
    assert suggest(hrrr._index_df, "PRMSL") == [
        "PRMSL is not in this file; similar: MSLMA"
    ]


def test_hints_name_the_levels_that_exist():
    """A right variable at a wrong level lists the available levels."""
    hrrr = model_with_index(HRRR, "hrrr_sfc_f06.idx")
    (hint,) = suggest(hrrr._index_df, "TMP:600 mb")
    assert "TMP is in this file at: 500 mb" in hint
    with pytest.raises(DataNotFoundError, match="700 mb"):
        hrrr.download("TMP:600 mb")


def test_hints_leave_the_words_of_a_level_alone():
    """The level is right here, so only the variable needs a hint."""
    hrrr = load("hrrr_sfc_f06.idx")
    assert suggest(hrrr, "TEMP:2 m above ground") == [
        "TEMP is not in this file; similar: TMP"
    ]


def test_hints_translate_the_variable():
    """In an ECMWF file, a NOAA name is explained by its ECMWF fields."""
    (hint,) = suggest(load(IFS_INDEX), "TMP:640 mb")
    assert hint.startswith("TMP is here as: ")
    assert "2t:sfc" in hint


def test_bulk_requests_translate_too(fake, ecmwf_file):
    """FastHerbie finds ECMWF fields by their NOAA name."""
    from herbie.v2 import FastHerbie

    model = type(fake.ecmwf())
    fast = FastHerbie(
        "2026-12-22 12:00", model=model, step=6, save_dir=fake.save_dir, verbose=False
    )
    path = fast.download("TMP:(?:2 m|500 mb)|UGRD:10 m", verbose=False)
    assert path.read_bytes() == ecmwf_file
    assert fast.inventory("TMP:2 m", translate=False, verbose=False).is_empty()


def test_the_table_uses_names_that_exist():
    """Names on both sides appear in real files."""
    ecmwf = set(load(IFS_INDEX)["param"])
    noaa = set(load(GFS_INDEX)["variable"]) | set(load("hrrr_sfc_f06.idx")["variable"])
    # Not in the saved files: waves, and names used by other products.
    elsewhere = {"swh", "pp1d", "mwp", "mx2t6", "mn2t6"}
    assert {p.param for p in SURFACE} - ecmwf == elsewhere
    known_missing = {"NSWRS", "NLWRS", "HTSGW", "PERPW", "MWSPER"}
    assert {v for p in SURFACE for v in p.variables} - noaa == known_missing
    assert set(PRESSURE_LEVEL) <= ecmwf


def test_heights_that_ecmwf_has_no_name_for():
    """``EDPARM:sfc`` would not tell which of the heights was found."""
    levels = [f"{height} m above mean sea level" for height in (914, 10668)]
    df = pl.DataFrame(
        {
            "param": "EDPARM",
            "levtype": "sfc",
            "variable": "EDPARM",
            "level": levels,
            "typeOfLevel": "heightAboveSea",
        }
    )
    found = translate(df, "EDPARM:10668 m")
    assert found.rows == [1]
    assert found.names == ["EDPARM:10668 m above mean sea level"]
