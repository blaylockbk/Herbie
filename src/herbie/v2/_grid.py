"""Names, positions and map projections of the grids in NetCDF files."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import TYPE_CHECKING, Any

from herbie.v2._errors import DownloadError

if TYPE_CHECKING:
    import numpy as np
    import xarray as xr
    from pyproj import Transformer


class OutsideGridError(ValueError):
    """No grid point is in the area that was asked for."""


PROJECTION = "gribfile_projection"
"""Where the ``ds.herbie`` accessor looks for the map projection."""

_NAMES = {
    "projection_x_coordinate": "x",
    "projection_y_coordinate": "y",
    "pressure": "isobaricInhPa",
    "level": "isobaricInhPa",
    "height": "heightAboveGround",
}
VERTICAL = ("isobaricInhPa", "heightAboveGround")


def main_variable(ds: xr.Dataset) -> str:
    """Return the name of the variable that the file is for."""
    shapes = {
        str(name): ds[name].ndim
        for name in ds.data_vars
        if ds[name].dtype.kind in "fiu"
        and not str(name).endswith(("_bnds", "_bounds"))
        and "grid_mapping_name" not in ds[name].attrs
        and ds[name].attrs.get("standard_name") != "status_flag"
    }
    if not shapes or max(shapes.values()) < 2:
        raise DownloadError("There is no variable on a grid in this file.")
    return max(shapes, key=lambda name: shapes[name])


def arrange(
    ds: xr.Dataset, native: str, name: str
) -> tuple[xr.Dataset, dict[str, str]]:
    """
    Keep one variable and its coordinates, with the names that all models have.

    Returns the Dataset and ``{old name: new name}`` of the dimensions. Nothing of
    the variable is read.
    """
    variable = ds[native]
    mapping = variable.attrs.get("grid_mapping") or variable.encoding.get(
        "grid_mapping"
    )
    projection = dict(ds[mapping].attrs) if mapping in ds.variables else {}
    projection.setdefault("grid_mapping_name", "latitude_longitude")
    if not {"semi_major_axis", "earth_radius"} & projection.keys():
        projection["earth_radius"] = 6371229.0

    new = variable.to_dataset(name=name).drop_encoding()
    renamed = {str(d): _NAMES[str(d)] for d in variable.dims if str(d) in _NAMES}
    new = new.rename(renamed)
    # The height of a sensor differs between variables, so it belongs to each.
    height = new.coords.get("height")
    if height is not None and height.ndim == 0:
        units = height.attrs.get("units", "m")
        new[name].attrs["height"] = f"{float(height):g} {units}"
    keep = {*new[name].dims, "latitude", "longitude"}
    new = new.drop_vars([c for c in new.coords if c not in keep])
    if "isobaricInhPa" in new.dims:
        pressure = new["isobaricInhPa"]
        factor = 0.01 if pressure.attrs.get("units") == "Pa" else 1.0
        new = new.assign_coords(
            isobaricInhPa=(
                "isobaricInhPa",
                (pressure.values.astype("float64") * factor).round(4),
                {
                    "units": "hPa",
                    "standard_name": "air_pressure",
                    "long_name": "pressure",
                },
            )
        )

    new[name].attrs["standard_name_in_file"] = native
    new[name].attrs["grid_mapping"] = PROJECTION
    new = new.assign_coords({PROJECTION: 0})
    new[PROJECTION].attrs = {
        key: value
        for key, value in projection.items()
        # The CF conventions have no place for these on a plain grid.
        if key != "long_name"
    }
    return new, renamed


# ---------------------------------------------------------------------------
# Choosing by coordinate
# ---------------------------------------------------------------------------


def find_places(
    ds: xr.Dataset, sel: Mapping[str, Any]
) -> tuple[dict[str, np.ndarray | int], np.ndarray | None]:
    """
    Return the positions along each dimension that *sel* chooses.

    The second result has the longitudes to use, if they were given in the other
    way of counting, such as -100 for a grid that has 260.
    """
    import numpy as np

    wanted = dict(sel)
    vertical = next((name for name in VERTICAL if name in ds.dims), None)
    for alias in ("level", "pressure", "height"):
        if alias in wanted and alias not in ds.dims:
            is_right = alias == "level" or _NAMES[alias] == vertical
            if vertical is None or not is_right:
                raise ValueError(_no_coordinate(ds, alias))
            wanted[vertical] = wanted.pop(alias)

    places: dict[str, np.ndarray | int] = {}
    longitudes = None
    if "x" in ds.dims and {"latitude", "longitude"} & wanted.keys():
        places |= _on_projection(
            ds, wanted.pop("latitude", None), wanted.pop("longitude", None)
        )
    for name, value in wanted.items():
        if name not in ds.dims:
            raise ValueError(_no_coordinate(ds, name))
        known = ds[name].values.astype("float64")
        if name == "longitude":
            places[name], longitudes = _longitude(known, value)
        elif isinstance(value, slice):
            places[name] = _between(known, value, name)
        elif name in VERTICAL:
            found = exactly(known, _numbers(value), name)
            places[name] = found if _is_several(value) else int(found[0])
        else:
            found = np.array([_nearest(known, v, name) for v in _numbers(value)])
            places[name] = found if _is_several(value) else int(found[0])
    return places, longitudes


def _no_coordinate(ds: xr.Dataset, name: str) -> str:
    variable = next(iter(ds.data_vars))
    names = [str(d) for d in ds.dims]
    if "x" in names:
        names += ["latitude", "longitude"]
    names += ["level"] if any(v in names for v in VERTICAL) else []
    return f"{variable} has no {name!r} to choose from, only: {', '.join(names)}."


def _is_several(value: Any) -> bool:
    return isinstance(value, Iterable)


def _numbers(value: Any) -> list[float]:
    return [float(v) for v in value] if isinstance(value, Iterable) else [float(value)]


def exactly(known: Any, wanted: Sequence[float], name: str) -> np.ndarray:
    """Return the positions of values that must exist."""
    import numpy as np

    known = np.asarray(known, "float64")
    places = []
    for value in wanted:
        near = int(np.argmin(np.abs(known - value)))
        if not np.isclose(known[near], value, rtol=1e-4, atol=1e-6):
            shown = ", ".join(f"{v:g}" for v in sorted(known))
            raise ValueError(f"There is no {name} {value:g}, only: {shown}.")
        places.append(near)
    return np.array(places)


def _nearest(known: np.ndarray, value: float, name: str) -> int:
    """Return the position of the nearest value, which must be close."""
    import numpy as np

    near = int(np.argmin(np.abs(known - value)))
    spacing = abs(known[1] - known[0]) if len(known) > 1 else np.inf
    if abs(known[near] - value) > spacing * 0.51:
        raise ValueError(
            f"{name} {value:g} is outside the grid, which goes from "
            f"{known.min():g} to {known.max():g}."
        )
    return near


def _between(known: np.ndarray, value: slice, name: str) -> np.ndarray:
    """Return the positions inside a range, whichever end comes first."""
    import numpy as np

    if value.step is not None:
        raise ValueError(f"A step in the slice for {name!r} is not possible.")
    ends = [v for v in (value.start, value.stop) if v is not None]
    low = min(ends) if len(ends) == 2 else value.start
    high = max(ends) if len(ends) == 2 else value.stop
    inside = np.ones(len(known), bool)
    if low is not None:
        inside &= known >= low - 1e-6
    if high is not None:
        inside &= known <= high + 1e-6
    return _some(np.flatnonzero(inside), known, name)


def _some(places: np.ndarray, known: np.ndarray, name: str) -> np.ndarray:
    if not len(places):
        raise OutsideGridError(
            f"No {name} is inside that range. The grid goes from {known.min():g} to "
            f"{known.max():g}."
        )
    return places


def _longitude(
    known: np.ndarray, value: Any
) -> tuple[np.ndarray | int, np.ndarray | None]:
    """Find longitudes, also from -180 to 180 on a grid from 0 to 360 and so on."""
    import numpy as np

    if isinstance(value, slice):
        if value.start is None or value.stop is None:
            return _between(known, value, "longitude"), None
        # From west to east, also across the end of the grid.
        width = value.stop - value.start
        if width >= 360:
            return np.arange(len(known)), None
        if width < 0:
            width %= 360
        offset = (known - value.start + 1e-6) % 360
        order = np.argsort(offset)
        order = _some(order[offset[order] <= width + 2e-6], known, "longitude")
        turns = np.floor((known[order] - value.start + 1e-6) / 360)
        return order, known[order] - 360 * turns

    wanted = np.array(_numbers(value))
    around = np.abs((known[:, None] - wanted + 180) % 360 - 180)
    places = around.argmin(axis=0)
    spacing = abs(known[1] - known[0]) if len(known) > 1 else np.inf
    if (far := around.min(axis=0) > spacing * 0.51).any():
        raise ValueError(
            f"longitude {wanted[far][0]:g} is outside the grid, which goes from "
            f"{known.min():g} to {known.max():g}."
        )
    turns = np.round((wanted - known[places]) / 360) * 360
    result = known[places] + turns
    if _is_several(value):
        return places, result
    return int(places[0]), result[0]


def as_index(places: Any) -> Any:
    """Return a slice for positions that follow each other; it is read faster."""
    import numpy as np

    if isinstance(places, int) or not len(places):
        return places
    if (np.diff(places) == 1).all():
        return slice(int(places[0]), int(places[-1]) + 1)
    return places


# ---------------------------------------------------------------------------
# Map projections
# ---------------------------------------------------------------------------


def _transformer(ds: xr.Dataset) -> Transformer:
    """Return what turns longitude and latitude into x and y of the grid."""
    from pyproj import CRS, Transformer

    grid = CRS.from_cf(ds[PROJECTION].attrs)
    assert grid.geodetic_crs is not None
    return Transformer.from_crs(grid.geodetic_crs, grid, always_xy=True)


def _on_projection(ds: xr.Dataset, latitude: Any, longitude: Any) -> dict[str, Any]:
    """Return the rows and columns for places on a grid with a map projection."""
    import numpy as np

    if latitude is None or longitude is None:
        raise ValueError(
            "On this grid, latitude and longitude can only be chosen together, or "
            "use x and y."
        )
    x, y = ds["x"].values.astype("float64"), ds["y"].values.astype("float64")
    kinds = {isinstance(latitude, slice), isinstance(longitude, slice)}
    if len(kinds) == 2 or _is_several(latitude) or _is_several(longitude):
        raise ValueError(
            "On this grid, latitude and longitude must be two numbers or two slices. "
            "For several places, use ds.herbie.pick_points()."
        )
    if kinds == {False}:
        to_x, to_y = _transformer(ds).transform(float(longitude), float(latitude))
        try:
            return {"x": _nearest(x, to_x, "x"), "y": _nearest(y, to_y, "y")}
        except ValueError:
            raise ValueError(
                f"The place {latitude:g}, {longitude:g} is outside the grid."
            ) from None

    lon, lat = _positions(ds)
    inside = np.ones(lat.shape, bool)
    for known, wanted in ((lat, latitude), (lon, longitude)):
        ends = [v for v in (wanted.start, wanted.stop) if v is not None]
        if len(ends) != 2:
            raise ValueError("Give both ends of the ranges for latitude and longitude.")
        if known is lon:  # -10 and 350 are the same.
            ends = [(v + 180) % 360 - 180 for v in ends]
        inside &= (known >= min(ends)) & (known <= max(ends))
    if not inside.any():
        raise OutsideGridError("No grid point is inside that box.")
    rows = np.flatnonzero(inside.any(axis=1))
    columns = np.flatnonzero(inside.any(axis=0))
    return {
        "y": np.arange(rows[0], rows[-1] + 1),
        "x": np.arange(columns[0], columns[-1] + 1),
    }


def _positions(ds: xr.Dataset) -> tuple[np.ndarray, np.ndarray]:
    """Return longitude and latitude of every point of a projected grid."""
    import numpy as np

    x, y = np.broadcast_arrays(ds["x"].values, ds["y"].values[..., None])
    if ds["y"].ndim == 0 or ds["x"].ndim == 0:
        x, y = np.broadcast_arrays(ds["x"].values, ds["y"].values)
    return _transformer(ds).transform(x, y, direction="INVERSE")


def add_positions(ds: xr.Dataset) -> xr.Dataset:
    """Add latitude and longitude to a projected grid."""
    if "x" not in ds.coords or "latitude" in ds.coords:
        return ds
    lon, lat = _positions(ds)
    dims = tuple(name for name in ("y", "x") if name in ds.dims)
    return ds.assign_coords(
        latitude=(dims, lat, {"units": "degrees_north", "standard_name": "latitude"}),
        longitude=(dims, lon, {"units": "degrees_east", "standard_name": "longitude"}),
    )
