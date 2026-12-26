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
