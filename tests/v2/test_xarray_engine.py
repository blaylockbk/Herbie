"""Tests for optional xarray GRIB engines in the v2 API."""

from unittest.mock import Mock, patch

import numpy as np
import pytest
import xarray as xr

from herbie.v2._xarray import _get_cf_crs, load_xarray
from herbie.v2.models.hrrr import HRRR


def test_gribberish_opens_local_file_as_datatree(tmp_path, monkeypatch):
    """Pass gribberish options to xarray's DataTree opener."""
    grib_file = tmp_path / "subset.grib2"
    expected = object()
    open_datatree = Mock(return_value=expected)
    monkeypatch.setattr("herbie.v2._xarray.find_spec", lambda _: object())
    monkeypatch.setattr("herbie.v2._xarray.xr.open_datatree", open_datatree)

    result = load_xarray(
        grib_file,
        engine="gribberish",
        backend_kwargs={"collapse_groups": True},
    )

    assert result is expected
    open_datatree.assert_called_once_with(
        grib_file,
        engine="gribberish",
        collapse_groups=True,
    )


def test_gribberish_engine_explains_optional_install(tmp_path, monkeypatch):
    """Give a helpful install command when the optional backend is absent."""
    monkeypatch.setattr("herbie.v2._xarray.find_spec", lambda _: None)

    with pytest.raises(ImportError, match=r"herbie-data\[gribberish\]"):
        load_xarray(tmp_path / "subset.grib2", engine="gribberish")


def test_herbie_xarray_forwards_engine_to_loader(tmp_path):
    """Expose the engine option on the model-level xarray method."""
    model = HRRR("2025-01-01", save_dir=tmp_path, verbose=False)
    local_file = model._subset_path(None)
    local_file.parent.mkdir(parents=True, exist_ok=True)
    local_file.touch()
    expected = object()

    with patch(
        "herbie.v2._xarray.load_xarray",
        return_value=expected,
    ) as load:
        result = model.xarray(engine="gribberish", remove_grib=False)

    assert result is expected
    load.assert_called_once_with(
        local_file,
        engine="gribberish",
        backend_kwargs=None,
    )


def mercator_file(folder):
    """Write a small field on the grid of Hawaii."""
    eccodes = pytest.importorskip("eccodes")
    message = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    for key, value in {
        "gridType": "mercator",
        "shapeOfTheEarth": 6,
        "Ni": 4,
        "Nj": 3,
        "LaDInDegrees": 20.0,
        "latitudeOfFirstGridPointInDegrees": 18.072699,
        "longitudeOfFirstGridPointInDegrees": 198.474999,
        "latitudeOfLastGridPointInDegrees": 18.117636,
        "longitudeOfLastGridPointInDegrees": 198.546774,
        "DiInMetres": 2500,
        "DjInMetres": 2500,
        "jScansPositively": 1,
    }.items():
        eccodes.codes_set(message, key, value)
    eccodes.codes_set_values(message, np.arange(12.0))
    path = folder / "hawaii.grib2"
    with path.open("wb") as file:
        eccodes.codes_write(message, file)
    eccodes.codes_release(message)
    return path


def test_mercator_grids_have_two_dimensions(tmp_path):
    """Hawaii, Guam and Puerto Rico; cfgrib alone gives one row of points."""
    from cfgrib import dataset

    before = set(dataset.GRID_TYPES_2D_NON_DIMENSION_COORDS)
    ds = load_xarray(mercator_file(tmp_path))
    assert dict(ds.sizes) == {"y": 3, "x": 4}
    assert ds["latitude"].dims == ("y", "x")
    assert ds["gribfile_projection"].attrs["grid_mapping_name"] == "mercator"
    # Other users of cfgrib must not notice.
    assert before == dataset.GRID_TYPES_2D_NON_DIMENSION_COORDS


# A row of three neighbouring points of a real file for each kind of grid.
GRIDS = {
    "lambert": (
        2539.703,
        [33.614118, 33.617285, 33.620447],
        [245.90683, 245.933671, 245.960513],
        {
            "LaDInDegrees": 25.0,
            "LoVInDegrees": 265.0,
            "Latin1InDegrees": 25.0,
            "Latin2InDegrees": 25.0,
            "radius": 6371200.0,
        },
    ),
    "polar_stereographic": (
        2976.563,
        [53.092251, 53.101307, 53.110347],
        [189.443639, 189.4839, 189.524182],
        {
            "LaDInDegrees": 60.0,
            "orientationOfTheGridInDegrees": 210.0,
            "radius": 6371200.0,
        },
    ),
    "mercator": (
        2500.0,
        [19.770052, 19.770052, 19.770052],
        [200.389015, 200.41294, 200.436865],
        {"LaDInDegrees": 20.0, "radius": 6371200.0},
    ),
    "rotated_ll": (
        0.0225,
        [51.280772, 51.281036, 51.281288],
        [-115.54724, -115.511312, -115.475384],
        {
            "latitudeOfSouthernPoleInDegrees": -36.08852,
            "longitudeOfSouthernPoleInDegrees": 245.305142,
            "radius": 6371229,
        },
    ),
}


@pytest.mark.parametrize("kind", GRIDS)
def test_points_are_evenly_spaced_in_the_projection(kind):
    """That is only so if every number of the projection is right."""
    pyproj = pytest.importorskip("pyproj")
    spacing, latitude, longitude, keys = GRIDS[kind]
    attrs = {f"GRIB_{key}": value for key, value in keys.items()}
    ds = xr.Dataset(
        {"t2m": ("x", [0.0, 0.0, 0.0], attrs | {"GRIB_gridType": kind})},
        {"latitude": ("x", latitude), "longitude": ("x", longitude)},
    )
    crs = pyproj.CRS.from_cf(_get_cf_crs(ds))
    transformer = pyproj.Transformer.from_crs(crs.source_crs, crs, always_xy=True)
    x, y = transformer.transform(longitude, latitude)
    assert np.diff(x) == pytest.approx(spacing, rel=1e-4)
    assert np.diff(y) == pytest.approx(0, abs=spacing * 1e-4)


def test_an_unknown_grid_or_radius_does_no_harm():
    """The data is worth more than its projection."""
    attrs = {"GRIB_gridType": "ncep_32769"}
    assert _get_cf_crs(xr.Dataset({"t2m": ("x", [0.0], attrs)})) == {}
    attrs = {"GRIB_gridType": "mercator", "GRIB_LaDInDegrees": 20, "GRIB_radius": 4326}
    ds = xr.Dataset({"t2m": ("x", [0.0], attrs)}, {"longitude": ("x", [198.0])})
    assert _get_cf_crs(ds)["semi_major_axis"] == 6371229


def test_a_file_cfgrib_cannot_read_has_a_hint(tmp_path):
    """Some grids only work with the other reader."""
    path = tmp_path / "broken.grib2"
    path.write_bytes(b"nothing")
    with (
        patch("cfgrib.open_datasets", side_effect=ValueError("bad grid")),
        pytest.raises(ValueError, match="bad grid") as caught,
    ):
        load_xarray(path)
    assert "gribberish" in caught.value.__notes__[0]
