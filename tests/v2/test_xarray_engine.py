"""Tests for optional xarray GRIB engines in the v2 API."""

import sys
from types import ModuleType
from typing import Any
from unittest.mock import Mock, patch

import numpy as np
import pytest
import xarray as xr

from herbie.v2._xarray import _get_cf_crs, load_xarray
from herbie.v2.models import GFS, HRRR, RAP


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


@pytest.mark.parametrize("engine", ["cfgrib", "gribberish"])
def test_a_missing_engine_says_how_to_install_it(tmp_path, monkeypatch, engine):
    """Give a helpful install command when an optional backend is absent."""
    monkeypatch.setattr("herbie.v2._xarray.find_spec", lambda _: None)

    with pytest.raises(ImportError, match=rf"herbie-data\[{engine}\]"):
        load_xarray(tmp_path / "subset.grib2", engine=engine)


def test_herbie_xarray_forwards_engine_to_loader(tmp_path, monkeypatch):
    """Expose the engine option on the model-level xarray method."""
    monkeypatch.setattr("herbie.v2._xarray.find_spec", lambda _: object())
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


def test_xarray_follows_the_overwrite_setting(fake, server, ncep_file):
    """``overwrite=True`` for the object counts here as it does for download()."""
    model = fake.ncep()
    model.download("TMP:2 m")
    server.requests.clear()
    with patch("herbie.v2._xarray.load_xarray"):
        model.xarray("TMP:2 m")
        assert not server.requests
        fake.ncep(overwrite=True).xarray("TMP:2 m")
        assert server.count("GET")
        server.requests.clear()
        fake.ncep(overwrite=True).xarray("TMP:2 m", overwrite=False)
        assert not server.requests


# ── Zarr ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("model", "product", "temperature"),
    [
        (GFS, "analysis", 273),
        (GFS, "forecast", 274),
        (HRRR, "analysis", 275),
        (HRRR, "forecast", 276),
    ],
)
def test_dynamical_reads_the_selected_product_after_legacy_zarr_is_gone(
    model: type[GFS] | type[HRRR],
    product: str,
    temperature: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Read a value from the right catalog dataset with xarray options intact."""
    temperatures = {
        "noaa-gfs-analysis": 273,
        "noaa-gfs-forecast": 274,
        "noaa-hrrr-analysis": 275,
        "noaa-hrrr-forecast-48-hour": 276,
    }

    def open_dataset(dataset_id: str, **kwargs: Any) -> xr.Dataset:
        dataset = xr.Dataset(
            {"temperature_2m": ("time", [temperatures[dataset_id]])},
            {"time": ("time", [0], {"units": "hours since 2025-01-01"})},
        )
        return xr.decode_cf(dataset, decode_times=kwargs["decode_times"])

    catalog = ModuleType("dynamical_catalog")
    monkeypatch.setattr(catalog, "open", open_dataset, raising=False)
    monkeypatch.setitem(sys.modules, "dynamical_catalog", catalog)
    monkeypatch.setattr(
        "herbie.v2._xarray.xr.open_zarr",
        Mock(side_effect=OSError("The legacy Zarr store is gone")),
    )

    with model.from_zarr("dynamical", product, decode_times=False) as ds:
        assert ds["temperature_2m"].sel(time=0).item() == temperature


def test_plain_zarr_source_passes_xarray_options(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A plain Zarr URL still gets the entry defaults and caller overrides."""
    from herbie.v2._sources import ZarrCatalogEntry

    entry = ZarrCatalogEntry(
        url="https://example.com/test.zarr",
        description="Test Zarr",
        open_kwargs={"chunks": "auto"},
    )
    monkeypatch.setattr(RAP, "ZARR_SOURCES", {("test", "analysis"): entry})
    opened = Mock()
    monkeypatch.setattr("herbie.v2._xarray.xr.open_zarr", opened)
    ds = RAP.from_zarr("test", "analysis", decode_times=False)
    assert ds is opened.return_value
    (url,), options = opened.call_args
    assert url == entry.url
    assert options["decode_times"] is False
    assert options["chunks"] == "auto"
    assert "Opening zarr" in capsys.readouterr().out


def test_the_zarr_stores_of_a_model_are_listed(capsys):
    """Everything that from_zarr() takes is in the table."""
    HRRR.list_zarr_sources()
    text = "".join(capsys.readouterr())
    for source, product in HRRR.ZARR_SOURCES:
        assert source in text
        assert product in text
    RAP.list_zarr_sources()
    assert "no Zarr sources" in "".join(capsys.readouterr())
    with pytest.raises(ValueError, match="dynamical"):
        HRRR.from_zarr("dynamicall")


def test_the_utah_archive_has_a_store_for_each_variable(monkeypatch):
    """Two groups of the store make one dataset."""
    s3fs = Mock()
    s3fs.S3Map = lambda path, s3: path
    monkeypatch.setitem(sys.modules, "s3fs", s3fs)
    opened = Mock()
    monkeypatch.setattr("herbie.v2._xarray.xr.open_mfdataset", opened)
    HRRR.from_zarr(
        "mesowest", "forecast", date="2021-01-01 06:00", variable="UGRD", level="10m"
    )
    folder = "hrrrzarr/sfc/20210101/20210101_06z_fcst.zarr/10m/UGRD"
    assert opened.call_args.args[0] == [folder, f"{folder}/10m"]
    with pytest.raises(ValueError, match="needs date="):
        HRRR.from_zarr("mesowest", "analysis")
    with pytest.raises(TypeError, match="varible"):
        HRRR.from_zarr("mesowest", "analysis", date="2021-01-01", varible="TMP")
