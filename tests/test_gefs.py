## Brian Blaylock
## February 9, 2022

"""Tests for downloading GEFS model."""

import pytest

from herbie import Herbie, config

save_dir = config["default"]["save_dir"] / "Herbie-Tests-Data/"


def test_gefs():
    H = Herbie(
        "2023-01-01 06:00",
        model="gefs",
        fxx=12,
        member="mean",
        save_dir=save_dir,
        overwrite=True,
    )

    assert H.grib, "GEFS grib2 file not found"
    assert H.idx, "GEFS index file not found"


def test_gefs_reforecast():
    H = Herbie(
        "2017-03-14",
        model="gefs_reforecast",
        fxx=12,
        member=0,
        variable_level="tmp_2m",
        save_dir=save_dir,
        overwrite=True,
    )

    assert H.grib, "GEFS grib2 file not found"
    assert H.idx, "GEFS index file not found"


@pytest.mark.parametrize(
    "date, fxx, member, path",
    [
        # Runs on Wednesday have 10 members and go to day 35.
        ("2000-01-05", 240, 10, "2000010500/p10/Days:1-10"),
        ("2000-01-05", 246, 0, "2000010500/c00/Days:10-35"),
        ("2000-01-05", 816, 9, "2000010500/p09/Days:10-35"),
        ("2019-12-25", 840, 10, "2019122500/p10/Days:10-35"),
        # Runs on other days have 4 members and go to day 16.
        ("2000-01-04", 240, 4, "2000010400/p04/Days:1-10"),
        ("2000-01-06", 246, 0, "2000010600/c00/Days:10-16"),
        ("2019-12-31", 384, 4, "2019123100/p04/Days:10-16"),
    ],
)
def test_gefs_reforecast_goes_further_on_wednesdays(date, fxx, member, path):
    H = Herbie(
        date,
        model="gefs_reforecast",
        fxx=fxx,
        member=member,
        variable_level="tmp_2m",
        save_dir=save_dir,
        overwrite=True,
    )
    assert f"/{path}/" in H.SOURCES["aws"]
    assert H.grib, "GEFS grib2 file not found"
    assert H.idx, "GEFS index file not found"
    assert len(H.inventory(f":{fxx} hour fcst")) == 1


@pytest.mark.parametrize("date, member", [("2000-01-04", 5), ("2000-01-05", 11)])
def test_gefs_reforecast_members_that_do_not_exist(date, member):
    with pytest.raises(ValueError, match="'member' must be 0 to"):
        Herbie(
            date,
            model="gefs_reforecast",
            fxx=12,
            member=member,
            variable_level="tmp_2m",
            save_dir=save_dir,
        )


def test_gefs_wave_reforecast_has_more_members_on_wednesdays():
    H = Herbie(
        "2010-01-06 03:00", model="gefs_wave_reforecast", member=10, save_dir=save_dir
    )
    assert H.grib, "GEFS grib2 file not found"
    assert H.idx, "GEFS index file not found"
    with pytest.raises(ValueError, match="'member' must be 0 to 4"):
        Herbie(
            "2010-01-05 03:00",
            model="gefs_wave_reforecast",
            member=5,
            save_dir=save_dir,
        )


def test_gefs_reforecast_parts_are_saved_in_different_files():
    """Both parts of the forecast have the same file name on the server."""
    first, second, later = (
        Herbie(
            "2000-01-05",
            model="gefs_reforecast",
            fxx=fxx,
            member=0,
            variable_level="tmp_2m",
            save_dir=save_dir,
        ).get_localFilePath()
        for fxx in (12, 240, 246)
    )
    assert first == second
    assert first != later


def test_gefs_chem5_uses_half_degree_path():
    """chem.5 must resolve to the 0.5° bucket path, not the 0.25° one."""
    H = Herbie(
        "2023-06-08 00:00",
        model="gefs",
        product="chem.5",
        member="c00",
        fxx=3,
        save_dir=save_dir,
    )
    assert "pgrb2ap5" in H.SOURCES["aws"]
    assert "a3d_0p50" in H.SOURCES["aws"]


@pytest.mark.parametrize("product", ["pres", "sfc", "pgrb2.0p25"])
@pytest.mark.parametrize("member", ["control", 3])
def test_eagle_ensemble(product, member):
    H = Herbie(
        "2025-09-01 12:00",
        model="eagle_ensemble",
        product=product,
        member=member,
        fxx=6,
        save_dir=save_dir,
        overwrite=True,
    )

    assert H.grib, "EAGLE ensemble grib2 file not found"
    assert H.idx, "EAGLE ensemble index file not found"
    assert len(H.inventory("TMP:2 m above")) == (0 if product == "pres" else 1)


@pytest.mark.parametrize("product", ["pres", "sfc", "pgrb2.0p25"])
def test_eagle_ensemble_local_file_is_unique_per_member(product):
    """The remote file name of pres and sfc doesn't have the member."""
    files = {
        Herbie(
            "2025-09-01",
            model="eagle_ensemble",
            product=product,
            member=member,
            save_dir=save_dir,
        ).get_localFilePath()
        for member in range(3)
    }
    assert len(files) == 3


@pytest.mark.parametrize("kwargs", [{}, {"member": 31}, {"member": "avg"}])
def test_eagle_ensemble_bad_member(kwargs):
    with pytest.raises(ValueError, match="integer from 0 to 30"):
        Herbie("2025-09-01", model="eagle_ensemble", save_dir=save_dir, **kwargs)
