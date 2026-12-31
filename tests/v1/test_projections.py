"""The map projection that v1 gives to a dataset fits its latitudes and longitudes."""

from __future__ import annotations

import numpy as np
import pyproj
import pytest
import xarray as xr

from herbie.crs import get_cf_crs

# As in real files: the kind of grid, the radius of the Earth, and the projection.
ALASKA = ("polar_stereographic", 6_371_200, "+proj=stere +lat_0=90 +lat_ts=60")
MERCATOR = ("mercator", 6_371_200, "+proj=merc")
GRIDS = {
    "hrrrak": ("polar_stereographic", 6_371_229, ALASKA[2], 225, 60, 3000),
    "rtma_ak": (*ALASKA, 210, 60, 2976.56),
    "urma_ak": (*ALASKA, 210, 60, 2976.56),
    "rtma_hi": (*MERCATOR, 200, 20, 2500),
    "urma_hi": (*MERCATOR, 200, 20, 2500),
    "rtma_pr": (*MERCATOR, 294, 20, 1250),
    "urma_pr": (*MERCATOR, 294, 20, 1250),
    "rtma_gu": (*MERCATOR, 145, 20, 2500),
}


def dataset(model: str) -> xr.Dataset:
    """Return a dataset like those of cfgrib, on a small grid of the model."""
    kind, radius, text, center, parallel, spacing = GRIDS[model]
    if kind == "mercator":
        text += f" +lat_ts={parallel}"
    to_map = pyproj.Proj(f"{text} +lon_0={center} +R={radius}")
    x0, y0 = to_map(center - 2, 64 if kind == "polar_stereographic" else 18)
    x, y = np.meshgrid(x0 + spacing * np.arange(30), y0 + spacing * np.arange(20))
    longitude, latitude = to_map(x, y, inverse=True)
    attrs = {
        "GRIB_gridType": kind,
        "GRIB_shapeOfTheEarth": 6 if radius == 6_371_229 else 1,
        "GRIB_LaDInDegrees": float(parallel),
        "GRIB_orientationOfTheGridInDegrees": float(center),
        "grid_mapping": "gribfile_projection",
    }
    values = np.arange(x.size, dtype=float).reshape(x.shape)
    ds = xr.Dataset(
        {"t2m": (("y", "x"), values, attrs)},
        coords={
            "latitude": (("y", "x"), latitude),
            "longitude": (("y", "x"), longitude % 360),
        },
        attrs={"model": model},
    )
    ds.coords["gribfile_projection"] = None
    ds.coords["gribfile_projection"].attrs = get_cf_crs(ds)
    return ds


@pytest.mark.parametrize("model", GRIDS)
def test_points_are_evenly_spaced_on_the_map(model):
    """As they are in the file, if the projection is the right one."""
    pytest.importorskip("cartopy")
    pytest.importorskip("metpy")
    ds = dataset(model)
    crs = pyproj.CRS(ds.herbie.crs)
    to_map = pyproj.Transformer.from_crs(crs.geodetic_crs, crs, always_xy=True)
    x, y = to_map.transform(ds.longitude.values, ds.latitude.values)
    spacing = GRIDS[model][-1]
    np.testing.assert_allclose(np.diff(x, axis=1), spacing, atol=0.1)
    np.testing.assert_allclose(np.diff(y, axis=0), spacing, atol=0.1)


@pytest.mark.filterwarnings("ignore:The accessor `ds.herbie.nearest_points`")
def test_the_nearest_point_in_alaska():
    """It was in the Arctic Ocean for Fairbanks: the map had its center on the equator."""
    pytest.importorskip("cartopy")
    pytest.importorskip("metpy")
    ds = dataset("hrrrak")
    here = ds.isel(y=12, x=7)
    place = (float(here.longitude) - 360, float(here.latitude))
    found = ds.herbie.nearest_points(place)
    assert float(found.t2m.item()) == float(here.t2m)


def test_the_pole_is_in_the_attributes():
    """So that other packages also find it."""
    assert get_cf_crs(dataset("hrrrak"))["latitude_of_projection_origin"] == 90


def test_eagle_on_a_grid_of_degrees():
    """The files say 4326 m, the number of a coordinate system, like GraphCast."""
    attrs = {"GRIB_gridType": "regular_ll", "GRIB_shapeOfTheEarth": 1}
    ds = xr.Dataset({"t2m": ((), 0, attrs)}, attrs={"model": "eagle_ensemble"})
    assert get_cf_crs(ds)["grid_mapping_name"] == "latitude_longitude"


def test_the_colors_of_usgs24():
    """Every kind of land has its own color. Before, using them was an error."""
    pytest.importorskip("matplotlib")
    from herbie import paint

    colors = paint.USGS24.cmap(paint.USGS24.norm(np.arange(1, 25)))
    assert len(np.unique(colors, axis=0)) == 24
