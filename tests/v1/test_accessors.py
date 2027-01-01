"""``ds.herbie``, except for ``pick_points``, which has its own file."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import xarray as xr

import herbie  # noqa: F401  (this adds the accessor)


@pytest.fixture
def temperature(H):
    """Return a field on the grid of the HRRR, with large steps between points."""
    return H.xarray("TMP:2 m", remove_grib=False)


@pytest.mark.parametrize(
    ("method", "given", "expected"),
    [
        ("to_180", [0, 90, 180, 270, 360], [0, 90, -180, -90, 0]),
        ("to_360", [-90, -180, 0, 90, 180], [270, 180, 0, 90, 180]),
    ],
)
def test_longitudes(method, given, expected):
    """From 0 to 360, or from -180 to 180."""
    ds = getattr(xr.Dataset({"longitude": given}).herbie, method)()
    assert ds.longitude.values.tolist() == expected


def test_center():
    """The mean of the coordinates, as longitude and latitude."""
    ds = xr.Dataset(coords={"longitude": [250, 260], "latitude": [30, 50]})
    assert ds.herbie.center == (255, 40)


def test_crs(temperature):
    """A projection for cartopy, in which the grid is regular."""
    pytest.importorskip("cartopy")
    pytest.importorskip("metpy")
    import cartopy.crs as ccrs

    crs = temperature.herbie.crs
    assert isinstance(crs, ccrs.LambertConformal)
    places = crs.transform_points(
        ccrs.PlateCarree(), temperature.longitude.values, temperature.latitude.values
    )
    distance = np.diff(places[:, :, 0], axis=1)
    np.testing.assert_allclose(distance, distance[0, 0], rtol=1e-3)


def test_polygon(temperature):
    """The border of the grid, on the map and in degrees."""
    pytest.importorskip("cartopy")
    pytest.importorskip("metpy")
    projected, degrees = temperature.herbie.polygon
    assert projected.is_valid
    west, _, east, _ = projected.bounds
    distance = (east - west) / (temperature.sizes["x"] - 1)
    rows, columns = temperature.sizes["y"] - 1, temperature.sizes["x"] - 1
    assert projected.area == pytest.approx(rows * columns * distance**2, rel=1e-3)
    assert degrees.bounds[1] == pytest.approx(float(temperature.latitude.min()))


@pytest.mark.parametrize(
    ("u", "v", "speed", "direction"),
    [
        ("u10", "v10", "si10", "wdir10"),
        ("u80", "v80", "si80", "wdir80"),
        ("u100", "v100", "si100", "wdir100"),
        ("u", "v", "ws", "wdir"),
    ],
)
@pytest.mark.parametrize("which", ["speed", "direction", "both"])
def test_with_wind(u, v, speed, direction, which):
    """The direction is where the wind comes from, and calm air has none."""
    ds = xr.Dataset({u: ("x", [0.0, 5, -3, 0]), v: ("x", [-5.0, 0, 4, 0])})
    result = ds.herbie.with_wind(which)
    expected = {
        "speed": {speed},
        "direction": {direction},
        "both": {speed, direction},
    }[which]
    assert set(result.data_vars) == {u, v} | expected
    if speed in result:
        np.testing.assert_allclose(result[speed], [5, 5, 5, 0])
        assert result[speed].attrs["units"] == "m s**-1"
    if direction in result:
        north, west, southeast = 0, 270, 143.130102
        np.testing.assert_allclose(result[direction], [north, west, southeast, np.nan])


@pytest.mark.parametrize("grid_mapping", [None, "spatial_ref"])
def test_with_wind_grid_mapping(grid_mapping, tmp_path):
    """Copied from the components, and left out if they have none."""
    attrs = {"grid_mapping": grid_mapping} if grid_mapping else {}
    names = [f"{c}{level}" for level in ("", 10, 80, 100) for c in "uv"]
    ds = xr.Dataset({name: ("x", [3.0, 4.0], attrs) for name in names})
    result = ds.herbie.with_wind()
    assert len(result) == 16
    for name in result:
        assert result[name].attrs.get("grid_mapping") == grid_mapping
    result.to_netcdf(tmp_path / "wind.nc")


def test_with_wind_but_there_is_none():
    """A warning, as the result has nothing new."""
    with pytest.warns(UserWarning, match="did not do anything"):
        xr.Dataset({"t2m": 280}).herbie.with_wind()


def test_plotting_is_not_there_yet():
    """The method exists, and says so."""
    with pytest.raises(NotImplementedError):
        xr.Dataset().herbie.plot()


@pytest.mark.filterwarnings("ignore:More than one time coordinate")
def test_nearest_points(temperature):
    """The old way to look up places still gives the same as the new one."""
    shapely = pytest.importorskip("shapely")
    pytest.importorskip("cartopy")
    pytest.importorskip("metpy")
    pytest.importorskip("sklearn")
    places = [(-100.0, 40.0), (-105.0, 32.0)]
    table = pd.DataFrame(places, columns=["longitude", "latitude"], index=["a", "b"])
    new = temperature.herbie.pick_points(
        table.reset_index(), use_cached_tree=False, return_as="xarray"
    )

    def old(points, names=None):
        with pytest.warns(DeprecationWarning, match="pick_points"):
            return temperature.copy().herbie.nearest_points(points, names)

    for ds in (
        old(table),
        old(places, ["a", "b"]),
        old(shapely.MultiPoint(places), ["a", "b"]),
    ):
        assert ds.point.values.tolist() == ["a", "b"]
        np.testing.assert_array_equal(ds.t2m, new.t2m)
    assert old(places[0], "one").t2m.values == new.t2m.values[0]
    with pytest.raises(ValueError, match="not understood"):
        old({"a": places[0]})
