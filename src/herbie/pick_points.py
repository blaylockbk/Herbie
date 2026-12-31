"""Values of a grid at places, for ``ds.herbie.pick_points()``.

It finds the grid points that are nearest to each place with a BallTree, and
returns their values, or their distance-weighted mean, as a table. Tables of
Polars, pandas and others are read and written with Narwhals, so the result is of
the same kind as the table of places.
"""

from __future__ import annotations

import pickle
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import xarray as xr

try:
    import narwhals as nw
    from sklearn.neighbors import BallTree

    DEPENDENCIES_AVAILABLE = True
except ImportError:
    DEPENDENCIES_AVAILABLE = False

if TYPE_CHECKING:
    from narwhals.typing import IntoDataFrameT

DISTANCE = "point_grid_distance"


class GridPointPicker:
    """Find the values of a gridded Dataset at places on the Earth."""

    EARTH_RADIUS_KM = 6371

    def __init__(
        self,
        ds: xr.Dataset,
        cache_dir: Path | None = None,
        tree_name: str | None = None,
    ):
        """Initialize the point picker with a dataset.

        Parameters
        ----------
        ds : xr.Dataset
            The dataset containing gridded data
        cache_dir : Path, optional
            Directory for caching BallTree objects
        tree_name : str, optional
            Name for the BallTree cache file
        """
        if not DEPENDENCIES_AVAILABLE:
            raise ModuleNotFoundError(
                "pick_points requires scikit-learn and narwhals. Install them with: "
                "`pip install scikit-learn narwhals` or "
                "`pip install 'herbie-data[extras]'`"
            )

        self.cache_dir = cache_dir
        self.tree_name = tree_name or getattr(ds, "model", None)
        self.ds, latitude, longitude = prepare_dataset(ds)
        self.grid_dims = latitude.dims
        self.grid_shape = latitude.shape
        self.grid_points = np.column_stack(
            [latitude.values.ravel(), longitude.values.ravel()]
        )

    def pick_points(
        self,
        points: IntoDataFrameT,
        method: Literal["nearest", "weighted"] = "nearest",
        k: int | None = None,
        max_distance: float = 500,
        use_cached_tree: bool | Literal["replant"] = True,
    ) -> IntoDataFrameT:
        """Pick grid values at specified points.

        See ``HerbieAccessor.pick_points`` for the parameters and the result.
        """
        k = determine_k(method, k)
        table = read_points(points)
        latitude_longitude = validate_points(table)

        tree = self._get_ball_tree(use_cached_tree)
        distance, index = tree.query(np.deg2rad(latitude_longitude), k=k)
        distance *= self.EARTH_RADIUS_KM
        if max_distance <= 0:
            max_distance = np.inf

        # The neighbors are sorted, so the first one tells if there are any.
        is_near = distance[:, 0] <= max_distance
        if not is_near.all():
            report_far_points(table, distance[:, 0], is_near, max_distance)
        if not is_near.any():
            raise ValueError(
                "No valid points found after filtering. "
                "All points may exceed max_distance threshold."
            )
        distance, index = distance[is_near], index[is_near]

        dims = ("point", "k")
        places = np.unravel_index(index, self.grid_shape)
        ds = self.ds.isel(
            {
                name: xr.DataArray(place, dims=dims)
                for name, place in zip(self.grid_dims, places, strict=True)
            }
        ).assign_coords(
            {"point": np.flatnonzero(is_near), "k": np.arange(k)},
        )
        ds.coords[DISTANCE] = (dims, distance)
        # Read a file only once, as the steps below use the values several times.
        ds = ds.load()
        if method == "weighted":
            ds = weighted_mean(ds, max_distance)
        elif k == 1:
            ds = ds.isel(k=0, drop=True)
        return make_table(table, ds, max_distance)

    def _get_ball_tree(self, use_cached_tree: bool | Literal["replant"]) -> BallTree:
        """Get BallTree, from cache or newly created."""
        # Determine cache path
        cache_path = None
        if use_cached_tree and self.cache_dir and self.tree_name:
            # The last dimension comes first, as in the names of earlier versions.
            grid_size = "-".join(str(size) for size in reversed(self.grid_shape))
            cache_path = (
                self.cache_dir / "BallTree" / f"{self.tree_name}_{grid_size}.pkl"
            )
        elif use_cached_tree and not self.tree_name:
            print(
                "WARNING: BallTree caching disabled - tree_name not specified.\n"
                "         Provide tree_name parameter to enable caching."
            )

        # No caching requested, or not possible
        if cache_path is None:
            return create_ball_tree(self.grid_points)

        # Replant or doesn't exist
        if use_cached_tree == "replant" or not cache_path.exists():
            return create_ball_tree(self.grid_points, save_to=cache_path)

        # Load from cache
        tree = load_ball_tree(cache_path)

        # Grids of the same model and size can cover different areas
        if not is_tree_of_grid(tree, self.grid_points):
            print("INFO: Cached BallTree is for another grid, recreating...")
            tree = create_ball_tree(self.grid_points, save_to=cache_path)

        return tree


# ── The grid ───────────────────────────────────────────────────────────────


def prepare_dataset(
    ds: xr.Dataset,
) -> tuple[xr.Dataset, xr.DataArray, xr.DataArray]:
    """Return the dataset, and the latitude and longitude of every grid point."""
    # Only keep variables with dimensions
    ds = ds[[name for name in ds if ds[name].dims != ()]]
    # The map projection only has attributes, which a table cannot have.
    projections = {ds[name].attrs.get("grid_mapping") for name in ds}
    ds = ds.drop_vars(projections - {None}, errors="ignore")

    latitude, longitude = xr.broadcast(
        get_coordinate(ds, ["latitude", "lat"]),
        get_coordinate(ds, ["longitude", "lon"]),
    )
    return ds, latitude, longitude


def get_coordinate(ds: xr.Dataset, names: list[str]) -> xr.DataArray:
    """Get coordinate from dataset, trying multiple possible names."""
    for name in names:
        if name in ds.variables:
            return ds[name]
    raise KeyError(
        f"Dataset must contain one of {names}. "
        f"Available variables: {list(ds.variables)}"
    )


def create_ball_tree(grid_points: np.ndarray, save_to: Path | None = None) -> BallTree:
    """Create BallTree from the latitude and longitude of each grid point."""
    started = time.perf_counter()
    print("INFO: 🌱 Growing new BallTree...", end="", flush=True)

    tree = BallTree(np.deg2rad(grid_points), metric="haversine")

    print(f"🌳 Complete in {time.perf_counter() - started:.2f}s")

    if save_to:
        try:
            save_to.parent.mkdir(parents=True, exist_ok=True)
            with open(save_to, "wb") as f:
                pickle.dump(tree, f)
            print(f"INFO: Saved BallTree to {save_to}")
        except OSError as e:
            print(f"WARNING: Could not save BallTree: {e}")

    return tree


def load_ball_tree(path: Path) -> BallTree:
    """Load BallTree from pickle file."""
    try:
        with open(path, "rb") as f:
            return pickle.load(f)
    except (FileNotFoundError, pickle.UnpicklingError) as e:
        raise RuntimeError(f"Failed to load BallTree from {path}: {e}")


def is_tree_of_grid(tree: BallTree, grid_points: np.ndarray) -> bool:
    """Return True if the BallTree was made from these grid coordinates."""
    tree_points = np.asarray(tree.data)
    if tree_points.shape != grid_points.shape:
        return False
    difference = np.abs(tree_points - np.deg2rad(grid_points))
    # Longitudes of -100 and 260 are the same place
    difference[:, 1] = np.abs((difference[:, 1] + np.pi) % (2 * np.pi) - np.pi)
    return bool((difference < 1e-6).all())  # about 6 m


# ── The table of points ────────────────────────────────────────────────────


def read_points(points: Any) -> nw.DataFrame:
    """Return the user's table as a Narwhals DataFrame."""
    try:
        table = nw.from_native(points, eager_only=True)
    except TypeError:
        hint = " Call its collect() first." if hasattr(points, "collect") else ""
        raise TypeError(
            "points must be a DataFrame, such as one of Polars or pandas, not "
            f"{type(points).__module__}.{type(points).__qualname__}.{hint}"
        ) from None
    if "latitude" not in table.columns or "longitude" not in table.columns:
        raise ValueError(
            "points DataFrame must have 'latitude' and 'longitude' columns"
        )
    return table


def validate_points(table: nw.DataFrame) -> np.ndarray:
    """Return the latitude and longitude of the points, if they are possible."""
    latitude, longitude = (
        np.asarray(table[name].to_numpy(), dtype=float)
        for name in ("latitude", "longitude")
    )
    # A missing value is not in any range.
    is_valid = (latitude >= -90) & (latitude <= 90)
    if not is_valid.all():
        raise ValueError(
            f"All latitude values must be in range [-90, 90]. "
            f"Found invalid values: {latitude[~is_valid].tolist()}"
        )
    if not (
        ((longitude >= 0) & (longitude <= 360)).all()
        or ((longitude >= -180) & (longitude <= 180)).all()
    ):
        raise ValueError(
            "All longitude values must be in range [-180, 180] or [0, 360]. "
            "Mixed ranges or out-of-range values detected."
        )
    return np.column_stack([latitude, longitude])


def determine_k(method: str, k: int | None) -> int:
    """Determine number of nearest neighbors based on method."""
    if method not in ("nearest", "weighted"):
        raise ValueError(f"Invalid method '{method}'. Must be 'nearest' or 'weighted'.")
    if k is not None:
        if not isinstance(k, int) or k < 1:
            raise ValueError("k must be a positive integer or None")
        return k

    return 1 if method == "nearest" else 4


def report_far_points(
    table: nw.DataFrame, distance: np.ndarray, is_near: np.ndarray, limit: float
) -> None:
    """Tell which points are too far from the grid."""
    print(
        f"WARNING: Removed {(~is_near).sum()} point(s) exceeding {limit} km threshold"
    )
    for row in np.flatnonzero(~is_near):
        latitude, longitude = table["latitude"][int(row)], table["longitude"][int(row)]
        print(f"  row {row}: {latitude=}, {longitude=}, {distance[row]:.0f} km away")


# ── The result ─────────────────────────────────────────────────────────────


def weighted_mean(ds: xr.Dataset, max_distance: float) -> xr.Dataset:
    """Return the inverse-distance weighted mean of the neighbors of each point.

    Neighbors with a missing value are left out, and the weights of the others are
    used. The result is NaN only if all neighbors are missing.

    A point that is exactly on a grid point gets the value of that one, also if it
    is NaN.

    Coordinates that differ between the neighbors, such as their latitude, are
    dropped. The distance is that to the nearest neighbor.
    """
    distance = ds[DISTANCE]
    nearest = distance.isel(k=0, drop=True)
    is_exact = nearest < 1e-10  # threshold for "zero" distance
    weights = xr.where(
        is_exact, ds["k"] == 0, 1 / distance.where(distance >= 1e-10)
    ).where(distance <= max_distance, 0)

    means = {
        name: values.weighted(weights.fillna(0)).mean("k")
        if "k" in values.dims
        else values
        for name, values in ds.data_vars.items()
    }
    differing = [name for name, coord in ds.coords.items() if "k" in coord.dims]
    return (
        ds.drop_vars(differing)
        .drop_dims("k")
        .assign(means)
        # The bare variable, as `nearest` has the coordinates of that neighbor.
        .assign_coords({DISTANCE: nearest.variable})
    )


def make_table(
    points: nw.DataFrame, ds: xr.Dataset, max_distance: float
) -> IntoDataFrameT:
    """Join the values at the points to the rows of the points.

    There is a row for each point and neighbor, and for each value of the other
    dimensions, such as the lead time. The columns of the points are taken from
    the user's table, so that they keep their exact types.
    """
    dims = [name for name in ds.dims if name not in ("point", "k")]
    neighbors = [name for name in ("k",) if name in ds.dims]
    values = ds.to_dataframe(dim_order=["point", *dims, *neighbors]).reset_index()
    if neighbors:
        values = values[values[DISTANCE] <= max_distance]

    rows = values["point"].to_numpy()
    asked = nw.maybe_reset_index(points[rows]).rename(
        {name: f"point_{name}" for name in points.columns}
    )
    found = {
        name: _plain(column.to_numpy(), points.implementation.is_pandas_like())
        for name, column in values.items()
        if name != "point"
    }
    if both := sorted(found.keys() & set(asked.columns)):
        raise ValueError(
            f"The result has its own columns {both}. Rename "
            f"{[name.removeprefix('point_') for name in both]} in the points."
        )
    # What describes a row comes before the values of the variables.
    first = [*neighbors, DISTANCE, "latitude", "longitude", *dims, *ds.coords]
    order = [name for name in dict.fromkeys([*first, *found]) if name in found]
    backend = points.implementation
    return nw.concat(
        [
            nw.from_dict({"point": rows}, backend=backend),
            asked,
            nw.from_dict({name: found[name] for name in order}, backend=backend),
        ],
        how="horizontal",
    ).to_native()


def _plain(values: np.ndarray, for_pandas: bool) -> np.ndarray | list:
    """Return the values of a column as something that every library can read."""
    if values.dtype == object:
        return values.tolist()
    # Polars has no times in whole seconds, which xarray can have.
    if (
        not for_pandas
        and values.dtype.kind in "mM"
        and np.datetime_data(values.dtype)[0] not in ("ms", "us", "ns")
    ):
        return values.astype(f"{values.dtype.kind}8[ms]")
    return values
