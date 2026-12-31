"""Values at places as a Dataset, with ``ds.herbie.pick_points()``.

``test_pick_points_table.py`` has the tests of ``return_as="dataframe"``.
"""

from __future__ import annotations

import os
import warnings

import numpy as np
import pandas as pd
import pytest
import xarray as xr

import herbie

pytest.importorskip("sklearn", reason="pick_points needs the [extras]")


def grid(values, latitude=(45, 46), longitude=(100, 101), **attrs) -> xr.Dataset:
    """Return a regular grid with one variable."""
    return xr.Dataset(
        {"a": (("latitude", "longitude"), np.array(values, dtype=float))},
        coords={"latitude": list(latitude), "longitude": list(longitude)},
        attrs=attrs,
    )


def places(*pairs, **columns) -> pd.DataFrame:
    """Return a table of latitudes and longitudes."""
    table = pd.DataFrame(pairs, columns=["latitude", "longitude"])
    return table.assign(**columns)


def pick(ds, points, method="nearest", **options) -> xr.Dataset:
    """Call ``pick_points`` without a tree from an earlier call."""
    options = {"use_cached_tree": False, "return_as": "xarray"} | options
    return ds.herbie.pick_points(points, method=method, **options)


def distance_km(lat1, lon1, lat2, lon2):
    """Return the distance on a sphere, calculated in another way than Herbie does."""
    lat1, lon1, lat2, lon2 = map(np.deg2rad, (lat1, lon1, lat2, lon2))
    cosine = np.sin(lat1) * np.sin(lat2)
    cosine = cosine + np.cos(lat1) * np.cos(lat2) * np.cos(lon2 - lon1)
    return 6371 * np.arccos(np.clip(cosine, -1, 1))


# ── The kind of the result ─────────────────────────────────────────────────


def test_a_dataset_is_the_default_for_now():
    """With a warning that says how to choose, at the line of the user."""
    ds, points = grid([[1, 2], [3, 4]]), places((45, 100))
    with pytest.warns(FutureWarning, match="future release.*return_as=") as record:
        result = ds.herbie.pick_points(points, use_cached_tree=False)
    assert [warning.filename for warning in record] == [__file__]
    xr.testing.assert_identical(result, pick(ds, points, return_as="xarray"))


@pytest.mark.parametrize("kind", ["xarray", "dataframe"])
def test_no_warning_after_choosing(kind):
    """Neither for the old kind, nor for the new one."""
    if kind == "dataframe":
        pytest.importorskip("narwhals")
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        result = pick(grid([[1, 2], [3, 4]]), places((45, 100)), return_as=kind)
    assert isinstance(result, xr.Dataset if kind == "xarray" else pd.DataFrame)


def test_wrong_kinds():
    """The errors say what to do."""
    ds = grid([[1, 2], [3, 4]])
    with pytest.raises(ValueError, match="'xarray' or 'dataframe'"):
        pick(ds, places((45, 100)), return_as="polars")
    pl = pytest.importorskip("polars")
    with pytest.raises(TypeError, match="return_as='dataframe'"):
        pick(ds, pl.DataFrame({"latitude": [45], "longitude": [100]}))


# ── The nearest point ──────────────────────────────────────────────────────


def test_points_of_the_grid():
    """They have their own value, and no distance."""
    ds = pick(
        grid([[1, 2], [3, 4]]), places((45, 100), (46, 100), (45, 101), (46, 101))
    )
    assert ds.a.values.tolist() == [1, 3, 2, 4]
    np.testing.assert_allclose(ds.point_grid_distance, 0, atol=0.01)


def test_a_place_between_points():
    """The coordinates of the place and of the grid point are both there."""
    ds = pick(grid([[1, 0], [0, 0]]), places((45.25, 100.25)))
    assert (ds.a.item(), ds.latitude.item(), ds.longitude.item()) == (1, 45, 100)
    assert (ds.point_latitude.item(), ds.point_longitude.item()) == (45.25, 100.25)
    expected = distance_km(45.25, 100.25, 45, 100)
    assert ds.point_grid_distance.item() == pytest.approx(expected, rel=1e-4)


@pytest.mark.parametrize("wrap", ["to_180", "to_360"])
def test_a_projected_grid(H, wrap):
    """The latitudes have two dimensions, and longitudes come in two ways."""
    ds = getattr(H.xarray("TMP:2 m", remove_grib=False).herbie, wrap)()
    points = places((40, -100), (32, -105), (42.3, -98.4), stid=["a", "b", "c"])
    result = pick(ds, points)
    everywhere = [
        distance_km(row.latitude, row.longitude, ds.latitude, ds.longitude).values
        for row in points.itertuples()
    ]
    np.testing.assert_allclose(
        result.point_grid_distance, [d.min() for d in everywhere], rtol=1e-3
    )
    nearest = [ds.t2m.values.flat[d.argmin()] for d in everywhere]
    np.testing.assert_array_equal(result.t2m, nearest)
    assert result.point_stid.values.tolist() == ["a", "b", "c"]


def test_several_neighbours(H):
    """From the nearest one on, with a new dimension."""
    ds = pick(H.xarray("TMP:2 m", remove_grib=False), places((40, -100)), k=5)
    assert dict(ds.sizes) == {"point": 1, "k": 5}
    assert (np.diff(ds.point_grid_distance.squeeze()) >= 0).all()


# ── The weighted mean ──────────────────────────────────────────────────────


def test_the_mean_of_the_corners():
    """The variables lose the dimension of the neighbours, their places do not."""
    ds = pick(grid([[10, 20], [30, 40]]), places((45.5, 100.5)), "weighted")
    assert ds.a.item() == pytest.approx(25, abs=0.1)
    assert ds.a.dims == ("point",)
    for name in ("latitude", "longitude", "point_grid_distance"):
        assert ds[name].dims == ("k", "point") or ds[name].dims == ("point", "k")
    assert ds.point_latitude.dims == ("point",)


def test_the_mean_equals_a_direct_calculation():
    """On a grid with missing values, and with a largest distance."""
    rng = np.random.default_rng(0)
    lat, lon = np.arange(30, 45, 0.5), np.arange(250, 270, 0.5)
    values = rng.normal(280, 10, (lat.size, lon.size))
    values[rng.random(values.shape) < 0.2] = np.nan
    points = places(
        *zip(rng.uniform(31, 43, 40), rng.uniform(252, 268, 40), strict=True)
    )
    result = pick(grid(values, lat, lon), points, "weighted", k=4, max_distance=45)

    expected = []
    for y, x in points.to_numpy():
        distance = distance_km(y, x, lat[:, None], lon[None, :]).ravel()
        near = np.argsort(distance)[:4]
        near = near[(distance[near] <= 45) & ~np.isnan(values.ravel()[near])]
        found = values.ravel()[near]
        expected.append(
            np.average(found, weights=1 / distance[near]) if near.size else np.nan
        )
    np.testing.assert_allclose(result.a, expected, rtol=1e-6)


@pytest.mark.parametrize(
    ("values", "place", "expected"),
    [
        ([[100, 100], [np.nan, np.nan]], (45.5, 100.5), 100),
        ([[np.nan, np.nan], [np.nan, np.nan]], (45.5, 100.5), np.nan),
        # A missing value exactly at the place is not filled by the others.
        ([[np.nan, 20], [30, 40]], (45, 100), np.nan),
    ],
)
def test_missing_values_are_left_out_of_the_mean(values, place, expected):
    """They are not zero, and do not make all others missing."""
    ds = pick(grid(values), places(place), "weighted", k=4)
    np.testing.assert_allclose(ds.a.item(), expected)


# ── Places that are far away ───────────────────────────────────────────────


def test_far_places_are_removed():
    """With their names, so that the others keep theirs."""
    points = places((60, 0), (45, 100), stid=["far", "near"])
    ds = pick(grid([[1, 2], [3, 4]]), points, max_distance=100)
    assert ds.point_stid.values.tolist() == ["near"]
    assert ds.a.values.tolist() == [1]


@pytest.mark.parametrize("method", ["nearest", "weighted"])
def test_far_neighbours_are_left_out(method):
    """Places can have different numbers of them."""
    ds = grid([[1, 2], [3, 4]], (40, 41), (250, 251))
    # 75 km from the first place are none, from the second all 4, and from the third 1.
    points = places((60, 250.5), (40.5, 250.5), (40.05, 250.05), stid=list("fcn"))
    result = pick(ds, points, method, k=4, max_distance=75)
    assert result.point_stid.values.tolist() == ["c", "n"]
    assert result.point_grid_distance.notnull().sum("k").values.tolist() == [4, 1]
    if method == "weighted":
        np.testing.assert_allclose(result.a, [2.501365, 1], rtol=1e-6)
    else:
        assert result.a.count("k").values.tolist() == [4, 1]
        assert result.a.isel(point=1, k=0) == 1


# ── The table of places ────────────────────────────────────────────────────


def test_other_columns_are_kept():
    """As coordinates, which can be used to choose a station."""
    points = places((45, 100), (46, 101), stid=["KSLC", "KORD"], elevation=[1288, 204])
    points.index = [999, 5]
    ds = pick(grid([[1, 2], [3, 4]]), points)
    assert ds.point_elevation.values.tolist() == [1288, 204]
    assert ds.swap_dims(point="point_stid").sel(point_stid="KORD").a.item() == 4
    assert ds.to_dataframe().a.tolist() == [1, 4]


@pytest.mark.parametrize(
    ("points", "options", "message"),
    [
        (places((95, 100)), {}, "latitude.*range"),
        (places((45, 400)), {}, "longitude.*range"),
        (pd.DataFrame({"latitude": [45]}), {}, "latitude.*longitude"),
        (places((45, 100)), {"method": "invalid"}, "method"),
        (places((45, 100)), {"k": 0}, "positive integer"),
        (places((45, 100)), {"k": -1}, "positive integer"),
    ],
)
def test_mistakes_are_refused(points, options, message):
    """The error names what is wrong."""
    with pytest.raises(ValueError, match=message):
        pick(grid([[1, 2], [3, 4]]), points, **options)


# ── The tree is saved ──────────────────────────────────────────────────────


@pytest.fixture
def moving():
    """Return a function that makes a grid of one model that can be anywhere."""

    def make(latitude, longitude):
        steps = np.arange(5.0)
        values = np.arange(25).reshape(5, 5)
        return grid(values, latitude + steps, longitude + steps, model="moving")

    return make


def test_a_saved_tree_is_used_again(moving, save_dir, capsys):
    """Until a new one is asked for."""
    ds, points = moving(10, 260), places((12, 263))
    results = [pick(ds, points, use_cached_tree=True, tree_name="x") for _ in range(2)]
    xr.testing.assert_identical(*results)
    (tree,) = (save_dir / "BallTree").glob("x*.pkl")
    assert capsys.readouterr().out.count("Growing new BallTree") == 1
    os.utime(tree, (0, 0))
    pick(ds, points, use_cached_tree="replant", tree_name="x")
    assert tree.stat().st_mtime > 0


@pytest.mark.parametrize(
    ("latitude", "longitude", "trees"),
    [(20, 260, 2), (10, -100, 1)],
    ids=["another area", "same area"],
)
def test_a_tree_is_for_one_grid(moving, capsys, latitude, longitude, trees):
    """The nests of the HAFS move, and still have the same model and size."""
    pick(
        moving(latitude, longitude), places((latitude, longitude)), use_cached_tree=True
    )
    ds = pick(moving(10, 260), places((12, 263)), use_cached_tree=True)
    assert ds.a.item() == 13
    assert ds.point_grid_distance.item() < 0.01
    assert capsys.readouterr().out.count("Growing new BallTree") == trees


def test_trees_are_saved_with_the_data(moving, save_dir):
    """In the folder of the settings."""
    assert herbie.config["default"]["save_dir"] == save_dir
    pick(moving(10, 260), places((12, 263)), use_cached_tree=True)
    assert list((save_dir / "BallTree").iterdir())
