"""Values at places, with ``ds.herbie.pick_points(return_as="dataframe")``."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
import xarray as xr

pytest.importorskip("sklearn", reason="pick_points needs the [extras]")
pytest.importorskip("narwhals", reason="return_as='dataframe' needs the [extras]")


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


def pick(ds, points, method="nearest", **options) -> pd.DataFrame:
    """Call ``pick_points`` without a tree from an earlier call."""
    options = {"use_cached_tree": False, "return_as": "dataframe"} | options
    return ds.herbie.pick_points(points, method=method, **options)


def distance_km(lat1, lon1, lat2, lon2):
    """Return the distance on a sphere, calculated in another way than Herbie does."""
    lat1, lon1, lat2, lon2 = map(np.deg2rad, (lat1, lon1, lat2, lon2))
    cosine = np.sin(lat1) * np.sin(lat2)
    cosine = cosine + np.cos(lat1) * np.cos(lat2) * np.cos(lon2 - lon1)
    return 6371 * np.arccos(np.clip(cosine, -1, 1))


# ── The nearest point ──────────────────────────────────────────────────────


def test_points_of_the_grid():
    """They have their own value, and no distance."""
    df = pick(
        grid([[1, 2], [3, 4]]), places((45, 100), (46, 100), (45, 101), (46, 101))
    )
    assert df.a.tolist() == [1, 3, 2, 4]
    np.testing.assert_allclose(df.point_grid_distance, 0, atol=0.01)


def test_a_place_between_points():
    """The coordinates of the place and of the grid point are both there."""
    (row,) = pick(grid([[1, 0], [0, 0]]), places((45.25, 100.25))).itertuples()
    assert (row.a, row.latitude, row.longitude) == (1, 45, 100)
    assert (row.point_latitude, row.point_longitude) == (45.25, 100.25)
    expected = distance_km(45.25, 100.25, 45, 100)
    assert row.point_grid_distance == pytest.approx(expected, rel=1e-4)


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
    assert result.point_stid.tolist() == ["a", "b", "c"]
    assert (result.valid_time == ds.valid_time.values).all()
    assert "gribfile_projection" not in result


def test_a_part_of_a_projected_grid(H):
    """Points are found by position, whatever the coordinates of x and y are."""
    ds = H.xarray("TMP:2 m", remove_grib=False)
    point = places((40, -100))
    whole = pick(ds, point)
    ds = ds.assign_coords(x=ds.x * 3000.5 - 1e6, y=ds.y * 3000.5)
    assert pick(ds, point).t2m.tolist() == whole.t2m.tolist()
    turned = ds.transpose("x", "y")
    assert pick(turned, point).t2m.tolist() == whole.t2m.tolist()


def test_several_neighbours(H):
    """A row for each of them, from the nearest one on."""
    df = pick(H.xarray("TMP:2 m", remove_grib=False), places((40, -100)), k=5)
    assert df.k.tolist() == [0, 1, 2, 3, 4]
    assert (np.diff(df.point_grid_distance) >= 0).all()


# ── The weighted mean ──────────────────────────────────────────────────────


def test_the_mean_of_the_corners():
    """One row for each place, without the coordinates of the neighbours."""
    df = pick(grid([[10, 20], [30, 40]]), places((45.5, 100.5), (45, 100)), "weighted")
    np.testing.assert_allclose(df.a, [25, 10], atol=0.1)
    nearest = pick(grid([[10, 20], [30, 40]]), places((45.5, 100.5), (45, 100)))
    np.testing.assert_allclose(df.point_grid_distance, nearest.point_grid_distance)
    assert df.columns.tolist() == [
        "point",
        "point_latitude",
        "point_longitude",
        "point_grid_distance",
        "a",
    ]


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
    df = pick(grid(values), places(place), "weighted", k=4)
    np.testing.assert_allclose(df.a, [expected])


# ── Places that are far away ───────────────────────────────────────────────


def test_far_places_are_removed(capsys):
    """The others keep their names, and their row numbers."""
    points = places((60, 0), (45, 100), stid=["far", "near"])
    df = pick(grid([[1, 2], [3, 4]]), points, max_distance=100)
    assert df.point_stid.tolist() == ["near"]
    assert df.point.tolist() == [1]
    assert df.index.tolist() == [0]
    assert df.a.tolist() == [1]
    assert "Removed 1 point(s) exceeding 100 km" in capsys.readouterr().out
    assert len(pick(grid([[1, 2], [3, 4]]), points, max_distance=0)) == 2
    with pytest.raises(ValueError, match="No valid points"):
        pick(grid([[1, 2], [3, 4]]), places((60, 0)))


@pytest.mark.parametrize("method", ["nearest", "weighted"])
def test_far_neighbours_are_left_out(method):
    """Places can have different numbers of them."""
    ds = grid([[1, 2], [3, 4]], (40, 41), (250, 251))
    # 75 km from the first place are none, from the second all 4, and from the third 1.
    points = places((60, 250.5), (40.5, 250.5), (40.05, 250.05), stid=list("fcn"))
    result = pick(ds, points, method, k=4, max_distance=75)
    if method == "weighted":
        assert result.point_stid.tolist() == ["c", "n"]
        np.testing.assert_allclose(result.a, [2.501365, 1], rtol=1e-6)
    else:
        assert result.point_stid.tolist() == ["c", "c", "c", "c", "n"]
        assert result.k.tolist() == [0, 1, 2, 3, 0]
        assert result.a.iloc[-1] == 1


# ── The table of places ────────────────────────────────────────────────────


def test_other_columns_are_kept():
    """The index of the table does not matter."""
    points = places((45, 100), (46, 101), stid=["KSLC", "KORD"], elevation=[1288, 204])
    points.index = [999, 5]
    df = pick(grid([[1, 2], [3, 4]]), points)
    assert df.index.tolist() == [0, 1]
    assert df.point_elevation.tolist() == [1288, 204]
    assert df.set_index("point_stid").a["KORD"] == 4


def test_the_result_is_like_the_table():
    """The kind of table, and the types of its columns, stay the same."""
    pl = pytest.importorskip("polars")
    pa = pytest.importorskip("pyarrow")
    ds = grid([[1, 2], [3, 4]]).assign_coords(step=np.timedelta64(6, "h"))
    points = pl.DataFrame(
        {
            "stid": ["KSLC", None],
            "latitude": [45, 46],
            "longitude": [100.0, 101.0],
            "kind": pl.Series(["a", "b"], dtype=pl.Enum(["a", "b"])),
        }
    )
    df = pick(ds, points)
    assert isinstance(df, pl.DataFrame)
    assert df.columns == [
        "point",
        "point_stid",
        "point_latitude",
        "point_longitude",
        "point_kind",
        "point_grid_distance",
        "latitude",
        "longitude",
        "step",
        "a",
    ]
    for name, dtype in points.schema.items():
        assert df.schema[f"point_{name}"] == dtype
        assert df[f"point_{name}"].to_list() == points[name].to_list()
    assert df["a"].to_list() == [1, 4]
    assert isinstance(df.schema["step"], pl.Duration)

    in_pandas = places((45, 100), (46, 101), kind=pd.Categorical(["a", "b"]))
    result = pick(ds, in_pandas)
    assert isinstance(result, pd.DataFrame)
    assert result.point_kind.dtype == "category"

    arrow = pick(ds, points.drop("kind").to_arrow())
    assert isinstance(arrow, pa.Table)
    assert arrow["a"].to_pylist() == [1, 4]


@pytest.mark.parametrize("method", ["nearest", "weighted"])
def test_other_dimensions_become_rows(method):
    """Ordered by place, then by the dimensions."""
    pl = pytest.importorskip("polars")
    one = grid([[1, 2], [3, 4]])
    ds = xr.concat([one, one * 10], dim=pd.Index([500, 850], name="level"))
    df = pick(ds, pl.from_pandas(places((45, 100), (46, 101))), method)
    assert df["point"].to_list() == [0, 0, 1, 1]
    assert df["level"].to_list() == [500, 850, 500, 850]
    np.testing.assert_allclose(df["a"], [1, 10, 4, 40])
    back = df.to_pandas().set_index(["point", "level"]).to_xarray()
    assert back.a.sel(point=1, level=850).item() == pytest.approx(40)


@pytest.mark.parametrize("name", ["lazy", "tuple"])
def test_only_tables_are_accepted(name):
    """The error says what to do with a LazyFrame."""
    pl = pytest.importorskip("polars")
    points = {"lazy": pl.LazyFrame({"latitude": [45]}), "tuple": (45, 100)}[name]
    with pytest.raises(TypeError, match="collect" if name == "lazy" else "DataFrame"):
        pick(grid([[1, 2], [3, 4]]), points)


@pytest.mark.parametrize(
    ("points", "options", "message"),
    [
        (places((95, 100)), {}, "latitude.*range"),
        (places((45, 400)), {}, "longitude.*range"),
        (places((np.nan, 100)), {}, "latitude.*nan"),
        (places((45, 100), grid_distance=[1]), {}, "Rename .'grid_distance'"),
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


@pytest.mark.parametrize("kinds", [("dataframe", "xarray"), ("xarray", "dataframe")])
def test_both_results_use_the_same_tree(moving, save_dir, capsys, kinds):
    """Whichever comes first, there is one tree for a grid."""
    ds, points = moving(10, 260), places((12, 263))
    for kind in kinds:
        result = pick(ds, points, use_cached_tree=True, return_as=kind)
        assert result.a.values.tolist() == [13]
    assert len(list((save_dir / "BallTree").iterdir())) == 1
    assert capsys.readouterr().out.count("Growing new BallTree") == 1


def test_a_tree_is_for_one_grid(moving, capsys):
    """The nests of the HAFS move, and still have the same model and size."""
    pick(moving(20, 260), places((20, 260)), use_cached_tree=True)
    df = pick(moving(10, 260), places((12, 263)), use_cached_tree=True)
    assert df.a.tolist() == [13]
    assert df.point_grid_distance[0] < 0.01
    assert capsys.readouterr().out.count("Growing new BallTree") == 2


# ── The same as the Dataset ────────────────────────────────────────────────


@pytest.mark.parametrize("method", ["nearest", "weighted"])
def test_the_values_are_those_of_the_dataset(H, method):
    """Only the kind of the result is different."""
    ds = H.xarray("TMP:2 m", remove_grib=False)
    points = places((40, -100), (32, -105), (42.3, -98.4), stid=["a", "b", "c"])
    table = pick(ds, points, method)
    dataset = pick(ds, points, method, return_as="xarray")
    np.testing.assert_allclose(table.t2m, dataset.t2m, rtol=1e-6)
    assert table.point_stid.tolist() == dataset.point_stid.values.tolist()
    if method == "nearest":
        for name in ("latitude", "longitude", "point_grid_distance"):
            np.testing.assert_allclose(table[name], dataset[name])
