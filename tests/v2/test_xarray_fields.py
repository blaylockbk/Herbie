"""No field may go missing, and every field gets a name, when opened with cfgrib."""

from __future__ import annotations

import threading
import warnings
from pathlib import Path

import numpy as np
import pytest

from herbie.v2._inventory import generate_local_index, read_index
from herbie.v2._variables import abbreviation
from herbie.v2._xarray import _better_cfgrib, load_xarray

eccodes = pytest.importorskip("eccodes")

SURFACE = {"typeOfLevel": "surface", "level": 0}
AIR_2M = {"typeOfLevel": "heightAboveGround", "level": 2}


def write(path: Path, *fields: dict) -> Path:
    """Write one message for each set of ecCodes keys; its data are its position."""
    with path.open("wb") as file:
        for position, keys in enumerate(fields):
            handle = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
            eccodes.codes_set(handle, "centre", "kwbc")
            keys = {"Ni": 4, "Nj": 3, "dataDate": 20261220} | keys
            # Another template resets the level, so that has to come last.
            for key in sorted(keys, key=lambda key: "evel" in key):
                eccodes.codes_set(handle, key, keys[key])
            eccodes.codes_set_values(handle, np.full(12, float(position)))
            eccodes.codes_write(handle, file)
            eccodes.codes_release(handle)
    return path


def number(discipline: int, category: int, parameter: int) -> dict:
    """Return the keys for a variable."""
    names = ("discipline", "parameterCategory", "parameterNumber")
    return dict(zip(names, (discipline, category, parameter), strict=True))


def probability(kind: int, limit: int) -> dict:
    """Return the keys for a probability; kind 3 is above and 4 is below."""
    name = "Lower" if kind == 3 else "Upper"
    return {
        "productDefinitionTemplateNumber": 5,
        "probabilityType": kind,
        f"scaleFactorOf{name}Limit": 0,
        f"scaledValueOf{name}Limit": limit,
    }


def test_variables_that_eccodes_does_not_know(tmp_path):
    """Smoke and dust in one column; cfgrib alone keeps only one of them."""
    path = write(
        tmp_path / "x.grib2",
        number(0, 20, 1) | SURFACE,
        number(0, 20, 102) | SURFACE,
    )
    ds = load_xarray(path)
    assert set(ds) == {"COLMD", "AOTK"}
    assert ds["COLMD"].mean() == 0
    assert ds["AOTK"].mean() == 1
    assert ds["COLMD"].attrs["units"] == "kg m-2"
    assert ds["COLMD"].attrs["GRIB_paramId"] == 0


def test_a_variable_that_nobody_knows(tmp_path):
    """Its numbers are a better name than none."""
    ds = load_xarray(write(tmp_path / "x.grib2", number(0, 20, 250) | SURFACE))
    assert list(ds) == ["var_0_20_250"]


def test_percentiles_are_a_dimension(tmp_path):
    """They have a name of their own, next to the mean or a single value."""
    percentile = AIR_2M | {"productDefinitionTemplateNumber": 6}
    path = write(
        tmp_path / "x.grib2",
        *(percentile | {"percentileValue": value} for value in (10, 50, 90)),
        AIR_2M,
    )
    ds = load_xarray(path)
    assert set(ds) == {"t2m", "t2m_percentile"}
    assert ds["percentile"].values.tolist() == [10, 50, 90]
    assert ds["t2m_percentile"].sel(percentile=90).mean() == 2
    assert ds["t2m"].dims == ("latitude", "longitude")
    assert ds["t2m"].mean() == 3

    one = load_xarray(write(tmp_path / "y.grib2", percentile | {"percentileValue": 5}))
    assert one["percentile"] == 5


def test_probabilities_have_their_threshold_in_the_name(tmp_path):
    """Otherwise only one threshold is left, and it looks like a temperature."""
    path = write(
        tmp_path / "x.grib2",
        AIR_2M | probability(3, 300),
        AIR_2M | probability(3, 310),
        AIR_2M | probability(4, 273),
        AIR_2M,
    )
    ds = load_xarray(path)
    assert set(ds) == {
        "t2m",
        "t2m_prob_gt_300",
        "t2m_prob_gt_310",
        "t2m_prob_lt_273",
    }
    hot = ds["t2m_prob_gt_310"]
    assert hot.mean() == 1
    assert hot.attrs["units"] == "%"
    assert hot.attrs["long_name"] == "Probability of 2 metre temperature > 310 K"
    assert ds["t2m"].attrs["units"] == "K"


def test_the_mean_and_the_spread(tmp_path):
    """NBM and REFS have both, with the same name in ecCodes."""
    kind = AIR_2M | {"productDefinitionTemplateNumber": 2}
    path = write(
        tmp_path / "x.grib2",
        kind | {"derivedForecast": 0},
        kind | {"derivedForecast": 2},
        kind | {"derivedForecast": 4},
    )
    ds = load_xarray(path)
    assert set(ds) == {"t2m", "t2m_std", "t2m_spread"}
    assert ds["t2m_spread"].mean() == 2
    assert ds["t2m_spread"].attrs["long_name"] == "Spread of 2 metre temperature"


def test_seconds_are_kept(tmp_path, capfd):
    """Radar scans begin at any second; ecCodes cuts them off, and complains."""
    path = write(
        tmp_path / "x.grib2",
        number(209, 3, 28) | SURFACE | {"hour": 1, "minute": 2, "second": 40},
    )
    ds = load_xarray(path)
    assert str(ds["time"].values)[:19] == "2026-12-20T01:02:40"
    index = read_index(generate_local_index(path, "eccodes"), str(path))
    assert index["variable"].to_list() == ["MESH"]
    assert "ERROR" not in capfd.readouterr().err


def test_large_grids_have_the_same_coordinates(tmp_path, monkeypatch):
    """The quick way must give what ecCodes gives."""
    keys = AIR_2M | {
        "latitudeOfFirstGridPointInDegrees": 54.995,
        "latitudeOfLastGridPointInDegrees": 54.975,
        "longitudeOfFirstGridPointInDegrees": 230.005,
        "longitudeOfLastGridPointInDegrees": 230.035,
        "iDirectionIncrementInDegrees": 0.01,
        "jDirectionIncrementInDegrees": 0.01,
    }
    path = write(tmp_path / "x.grib2", keys)
    slow = load_xarray(path)
    from cfgrib import dataset

    dataset.GEOCACHE.clear()
    monkeypatch.setattr("herbie.v2._xarray._LARGE_GRID", 1)
    quick = load_xarray(path)
    dataset.GEOCACHE.clear()
    assert quick["latitude"].size == 3
    assert quick["longitude"].size == 4
    np.testing.assert_allclose(quick["latitude"], slow["latitude"], atol=1e-5)
    np.testing.assert_allclose(quick["longitude"], slow["longitude"], atol=1e-5)


def test_a_last_longitude_below_zero(tmp_path):
    """The Navy means 315 degrees; the values must not move to the west."""
    handle = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib1")
    keys = {"Ni": 8, "Nj": 3, "iDirectionIncrement": 45000}
    keys |= {"longitudeOfFirstGridPoint": 0, "longitudeOfLastGridPoint": -45000}
    for key, value in keys.items():
        eccodes.codes_set(handle, key, value)
    eccodes.codes_set_values(handle, np.tile(np.arange(8.0), 3))
    with (tmp_path / "x.grib").open("wb") as file:
        eccodes.codes_write(handle, file)
    eccodes.codes_release(handle)
    ds = load_xarray(tmp_path / "x.grib")
    assert ds["longitude"].values.tolist() == list(range(0, 360, 45))
    values = next(iter(ds.data_vars.values()))
    assert values.sel(longitude=45).values.tolist() == [1, 1, 1]


def test_fields_that_cannot_be_told_apart(tmp_path):
    """Say so instead of leaving one out; but an exact repetition is no loss."""
    mean = AIR_2M | {"productDefinitionTemplateNumber": 2, "derivedForecast": 0}
    other = mean | {"numberOfForecastsInEnsemble": 7}
    path = write(tmp_path / "x.grib2", mean, other)
    with pytest.warns(UserWarning, match="1 fields are missing here"):
        load_xarray(path)

    path = write(tmp_path / "y.grib2", AIR_2M, AIR_2M)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        load_xarray(path)


def test_cfgrib_is_left_as_it_was(tmp_path):
    """Other users of cfgrib must not notice."""
    from cfgrib import cfmessage, dataset

    before = (
        dict(cfmessage.COMPUTED_KEYS),
        dataset.read_data_var_attrs,
        dataset.build_geography_coordinates,
        dataset.build_variable_components,
    )
    load_xarray(write(tmp_path / "x.grib2", AIR_2M))
    with pytest.raises(FileNotFoundError):
        load_xarray(tmp_path / "missing.grib2")
    assert before == (
        cfmessage.COMPUTED_KEYS,
        dataset.read_data_var_attrs,
        dataset.build_geography_coordinates,
        dataset.build_variable_components,
    )


@pytest.mark.parametrize(
    ("numbers", "centre", "name"),
    [
        ("0-1-8", "kwbc", "APCP"),
        ("0-1-8", "8", "APCP"),
        ("0-19-217", "8", "wwa"),
        ("0-19-217", "kwbc", "SIPD"),
        ("0-19-250", "8", None),
        ("0-19-217", "fnmo", None),
        ("209-10-0", "161", "MergedReflectivityQCComposite"),
        ("209-0-0", "161", None),
    ],
)
def test_numbers_mean_different_things(numbers, centre, name):
    """From 192 on each office has its own list."""
    assert abbreviation(numbers, centre) == name


def test_fields_on_other_levels_become_branches(tmp_path):
    """The names of the branches say which level they are for."""
    path = write(
        tmp_path / "x.grib2",
        number(0, 0, 0) | AIR_2M,
        number(0, 0, 0) | SURFACE,
        number(0, 0, 0) | {"typeOfLevel": "isobaricInhPa", "level": 500},
        number(0, 0, 0) | {"typeOfLevel": "isobaricInhPa", "level": 850},
    )
    tree = load_xarray(path)
    assert set(tree.children) == {"heightAboveGround_2", "surface_0", "isobaricInhPa"}
    assert tree["isobaricInhPa"].to_dataset().sizes["isobaricInhPa"] == 2
    assert float(tree["surface_0/t"].mean()) == 1


def test_each_kind_of_level_has_one_branch(tmp_path):
    """No list of levels gets its own branch, and none replaces the one of 2 m."""

    def fields(parameter: dict, kind: str, *levels: int) -> list[dict]:
        return [parameter | {"typeOfLevel": kind, "level": n} for n in levels]

    air, wind, height = number(0, 0, 0), number(0, 2, 2), number(0, 3, 5)
    path = write(
        tmp_path / "x.grib2",
        *fields(air, "isobaricInhPa", 1000, 850, 500),
        *fields(wind, "isobaricInhPa", 1000, 850, 500, 250),
        *fields(height, "isobaricInhPa", 700),
        *fields(air, "heightAboveGround", 2),
        *fields(height, "heightAboveGround", 1, 2),
        *fields(number(0, 16, 195), "heightAboveGround", 1000, 4000),
    )
    tree = load_xarray(path)
    assert set(tree.children) == {
        "heightAboveGround_2",
        "heightAboveGround",
        "isobaricInhPa",
    }
    assert float(tree["heightAboveGround_2/t2m"].mean()) == 8
    levels = tree["isobaricInhPa"].to_dataset()
    assert levels.isobaricInhPa.values.tolist() == [1000, 850, 700, 500, 250]
    means = levels.mean(["latitude", "longitude"])
    np.testing.assert_array_equal(means.t, [0, 1, np.nan, 2, np.nan])
    np.testing.assert_array_equal(means.u, [3, 4, np.nan, 5, 6])
    np.testing.assert_array_equal(means.gh, [np.nan, np.nan, 7, np.nan, np.nan])


def test_two_threads_leave_cfgrib_as_it_was():
    """A thread that waits must not take the changes of the other for the original."""
    dataset = pytest.importorskip("cfgrib.dataset")
    original = dataset.build_geography_coordinates

    def use() -> None:
        with _better_cfgrib():
            pass

    waiting = threading.Thread(target=use)
    with _better_cfgrib():
        waiting.start()
        waiting.join(0.3)  # Long enough to arrive at the lock.
        assert waiting.is_alive()
    waiting.join()
    assert dataset.build_geography_coordinates is original
