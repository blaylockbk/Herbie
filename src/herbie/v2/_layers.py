"""
Fields as images on a map projection.

Every field is first turned into a :class:`Layer`: an evenly spaced image on a
map projection, normally the one of the model itself. Nothing is interpolated
unless the points of a model are not evenly spaced on any known projection.

``H.plot()`` and the VS Code extension both use this. It imports Cartopy, so the other
modules import it when somebody makes a map.
"""

from __future__ import annotations

import functools
import sys
from dataclasses import dataclass, field, replace
from typing import Any

import cartopy.crs as ccrs
import numpy as np

# ---------------------------------------------------------------------------
# Fields on a projection
# ---------------------------------------------------------------------------

# Keys that `layer` needs, besides those that Herbie reads.
READ_KEYS = [
    *("Nx", "Ny", "iScansNegatively", "jScansPositively", "jPointsAreConsecutive"),
    *("alternativeRowScanning", "iDirectionIncrementInDegrees"),
    "longitudeOfFirstGridPointInDegrees",
]


PLATE = ccrs.PlateCarree()


Box = tuple[float, float, float, float]
"""West, east, south and north edge, in the units of a projection."""


@dataclass(frozen=True)
class Layer:
    """An image on a map. The first row is the southernmost one."""

    values: np.ma.MaskedArray
    box: Box
    crs: Any
    units: str = ""
    attrs: dict[str, Any] = field(default_factory=dict)
    regridded: bool = False

    @property
    def key(self) -> str:
        """Text that is the same for all layers on the same projection."""
        return self.crs.to_wkt() if hasattr(self.crs, "to_wkt") else str(self.crs)

    @property
    def cell(self) -> float:
        """Width of a grid cell."""
        return (self.box[1] - self.box[0]) / self.values.shape[1]

    def coordinates(self) -> tuple[np.ndarray, np.ndarray]:
        """Return x and y of the centers of the cells."""
        rows, columns = self.values.shape
        return centers(self.box[0], self.box[1], columns), centers(
            self.box[2], self.box[3], rows
        )

    def around(self, lat: float, lon: float, reach: float) -> Layer:
        """Return a square around a place, which goes *reach* km to each side."""
        x, y = self.crs.transform_point(lon, lat, PLATE)
        dy = reach / kilometers(self.crs)
        dx = dy / max(0.2, np.cos(np.radians(lat))) if _degrees(self.crs) else dy
        one = self
        if x - dx < self.box[0] or x + dx > self.box[1]:
            one = self.centered(x)
            x, y = one.crs.transform_point(lon, lat, PLATE)
        return one.crop((x - dx, x + dx, y - dy, y + dy))

    def centered(self, x: float) -> Layer:
        """Return a map of the whole earth with another middle, so that no edge is near."""
        whole = self.box[1] - self.box[0]
        if not isinstance(self.crs, ccrs.PlateCarree) or not 359 < whole < 361:
            return self
        cells = round((x - (self.box[0] + self.box[1]) / 2) / self.cell)
        middle = middle_of(self.crs) + cells * self.cell
        return replace(
            self,
            values=np.ma.masked_invalid(np.roll(self.values, -cells, axis=1)),
            crs=ccrs.PlateCarree(central_longitude=(middle + 180) % 360 - 180),
        )

    def onto(self, crs: Any, box: Box) -> Layer:
        """
        Return this layer on the projection of another model, inside of *box*.

        Each place gets the closest value of the model, so none of them are changed.
        """
        if replace(self, crs=crs).key == self.key:
            return self
        box = self.covered(crs, box)
        width, height = box[1] - box[0], box[3] - box[2]
        # Finer than the model, so that its cells keep their shape.
        cell = self.cell * kilometers(self.crs) / kilometers(crs) / 3
        cell = max(cell, (width * height / 2e6) ** 0.5)
        shape = max(2, round(height / cell)), max(2, round(width / cell))
        j, i, inside = _places(self.crs, self.box, self.values.shape, crs, box, shape)
        values = np.ma.masked_where(~inside, self.values[j, i])
        partly = self.regridded or not inside.all()
        return replace(self, values=values, box=box, crs=crs, regridded=partly)

    def covered(self, crs: Any, box: Box) -> Box:
        """Return the part of an area on another projection that this layer has."""
        for _ in range(2):  # Only the part that the model has, first roughly.
            x, y = centers(*box[:2], 240), centers(*box[2:], 240)
            _, _, inside = self._cells(crs, x, y)
            if not inside.any():
                raise ValueError("The model does not cover this area.")
            (rows, columns), dx, dy = np.nonzero(inside), x[1] - x[0], y[1] - y[0]
            box = (
                max(box[0], float(x[columns.min()] - 1.5 * dx)),
                min(box[1], float(x[columns.max()] + 1.5 * dx)),
                max(box[2], float(y[rows.min()] - 1.5 * dy)),
                min(box[3], float(y[rows.max()] + 1.5 * dy)),
            )
        return box

    def at_cells_of(self, other: Layer) -> Layer:
        """Return the closest value for each cell of another layer."""
        shape = other.values.shape
        j, i, inside = _places(
            self.crs, self.box, self.values.shape, other.crs, other.box, shape
        )
        values = np.ma.masked_where(~inside, self.values[j, i])
        partly = other.regridded or self.regridded or not inside.all()
        return replace(
            self, values=values, box=other.box, crs=other.crs, regridded=partly
        )

    def _cells(self, crs: Any, x: np.ndarray, y: np.ndarray) -> tuple[Any, Any, Any]:
        """Return the row and column for each place of a grid, and if it has one."""
        points = self.crs.transform_points(crs, *np.meshgrid(x, y))
        x, y = points[..., 0], points[..., 1]
        left, right, low, high = self.box
        if _degrees(self.crs) and right - left > 359:
            x = left + (x - left) % 360
        rows, columns = self.values.shape
        with np.errstate(invalid="ignore"):
            inside = (x >= left) & (x <= right) & (y >= low) & (y <= high)
        i = np.where(inside, (x - left) / (right - left) * columns, 0).astype("int32")
        j = np.where(inside, (y - low) / (high - low) * rows, 0).astype("int32")
        return np.minimum(j, rows - 1), np.minimum(i, columns - 1), inside

    def crop(self, box: Box) -> Layer:
        """Return the cells that touch *box*."""
        (rows, columns), (x0, x1, y0, y1) = self.values.shape, self.box
        dx, dy = (x1 - x0) / columns, (y1 - y0) / rows
        left = int(np.clip((box[0] - x0) // dx, 0, columns - 1))
        right = int(np.clip(-((x0 - box[1]) // dx), left + 1, columns))
        low = int(np.clip((box[2] - y0) // dy, 0, rows - 1))
        high = int(np.clip(-((y0 - box[3]) // dy), low + 1, rows))
        part = (x0 + left * dx, x0 + right * dx, y0 + low * dy, y0 + high * dy)
        return replace(self, values=self.values[low:high, left:right], box=part)

    def sample(self, x: np.ndarray, y: np.ndarray, crs: Any) -> np.ndarray:
        """Return values at other places, between the points; NaN outside."""
        if crs != self.crs:
            points = self.crs.transform_points(crs, x, y)
            x, y = points[..., 0], points[..., 1]
        rows, columns = self.values.shape
        i = (x - self.box[0]) / (self.box[1] - self.box[0]) * columns - 0.5
        j = (y - self.box[2]) / (self.box[3] - self.box[2]) * rows - 0.5
        with np.errstate(invalid="ignore"):
            inside = (
                (i >= -0.5) & (i <= columns - 0.5) & (j >= -0.5) & (j <= rows - 0.5)
            )
        i = np.clip(np.where(inside, i, 0), 0, columns - 1)
        j = np.clip(np.where(inside, j, 0), 0, rows - 1)
        i0 = np.minimum(i.astype(int), max(columns - 2, 0))
        j0 = np.minimum(j.astype(int), max(rows - 2, 0))
        i1, j1 = np.minimum(i0 + 1, columns - 1), np.minimum(j0 + 1, rows - 1)
        a, b = i - i0, j - j0
        grid = self.values.filled(np.nan)
        south = grid[j0, i0] * (1 - a) + grid[j0, i1] * a
        north = grid[j1, i0] * (1 - a) + grid[j1, i1] * a
        return np.where(inside, south * (1 - b) + north * b, np.nan)


@functools.lru_cache(12)  # Five models, as they are and as differences.
def _places(
    own: Any,
    own_box: Box,
    own_shape: tuple[int, int],
    crs: Any,
    box: Box,
    shape: tuple[int, int],
) -> tuple[Any, Any, Any]:
    """Return the cells of one grid for those of another; the same for a whole movie."""
    empty = Layer(np.ma.empty(own_shape, "bool"), own_box, own)
    return empty._cells(crs, centers(*box[:2], shape[1]), centers(*box[2:], shape[0]))


def centers(start: float, end: float, count: int) -> np.ndarray:
    """Return the centers of *count* cells between two edges."""
    half = (end - start) / count / 2
    return np.linspace(start + half, end - half, count)


def projection(attrs: dict[str, Any], south: bool) -> Any:
    """Return the projection named by the GRIB keys, or None."""
    get = attrs.get
    ellipse = {4: "GRS80", 5: "WGS84"}.get(get("GRIB_shapeOfTheEarth", 6))
    globe = (
        ccrs.Globe(ellipse=ellipse)
        if ellipse
        else ccrs.Globe(semimajor_axis=6371229, semiminor_axis=6371229, ellipse=None)
    )
    try:
        match get("GRIB_gridType", ""):
            case "lambert":
                return ccrs.LambertConformal(
                    central_longitude=attrs["GRIB_LoVInDegrees"],
                    central_latitude=attrs["GRIB_LaDInDegrees"],
                    standard_parallels=(
                        attrs["GRIB_Latin1InDegrees"],
                        attrs["GRIB_Latin2InDegrees"],
                    ),
                    globe=globe,
                    cutoff=30 if south else -30,
                )
            case "polar_stereographic":
                kind = ccrs.SouthPolarStereo if south else ccrs.NorthPolarStereo
                return kind(
                    central_longitude=attrs["GRIB_orientationOfTheGridInDegrees"],
                    globe=globe,
                )
            case "mercator":
                return ccrs.Mercator(
                    central_longitude=get("GRIB_orientationOfTheGridInDegrees", 0),
                    latitude_true_scale=attrs["GRIB_LaDInDegrees"],
                    globe=globe,
                )
            case "rotated_ll":
                return ccrs.RotatedPole(
                    pole_longitude=attrs["GRIB_longitudeOfSouthernPoleInDegrees"] - 180,
                    pole_latitude=-attrs["GRIB_latitudeOfSouthernPoleInDegrees"],
                )
    except KeyError:
        pass
    return None


#: What radar mosaics write where nothing was measured, or where no radar reaches.
NO_RADAR = (-999, -99)


def layer(da: Any) -> Layer:
    """Return a field that was read with cfgrib as a layer."""
    attrs = dict(da.attrs)
    places = ("x", "y", "latitude", "longitude", "values")
    da = da.isel({dim: 0 for dim in da.dims if dim not in places})
    values = np.ma.masked_invalid(da.values.astype("float32"))
    values.mask = np.ma.getmaskarray(values)
    if values.count() == 0:
        raise ValueError("This field has no values to show.")
    units = attrs.get("units") or attrs.get("GRIB_units") or ""
    if units in ("~", "unknown"):
        units = attrs.get("GRIB_parameterUnits") or ""
    units = units.replace("**", "")
    if units.replace(" ", "") in ("Jkg-1", "Jkg^-1"):
        # The Canadian models write this where there is no CAPE.
        values = np.ma.masked_equal(values, -999)
        values.mask = np.ma.getmaskarray(values)
    if "latitude" not in da.coords:
        raise ValueError(
            "The places of the points of this grid are not known, so there is no map. "
            "Choose another product of this model."
        )
    lat, lon = np.asarray(da["latitude"]), np.asarray(da["longitude"])
    south = bool(lat.mean() < 0)

    rows, columns = attrs.get("GRIB_Ny"), attrs.get("GRIB_Nx")
    if not (rows and columns and rows * columns == values.size):
        return _regrid(values, lat, lon, units, attrs)
    ordered = in_order(values, rows, columns, attrs)
    if lat.ndim == 1 and values.ndim == 2:
        return _from_axes(ordered, lat, lon, units, attrs)
    crs = projection(attrs, south)
    box = crs and _edges(lat.ravel(), lon.ravel(), rows, columns, crs, attrs)
    if box:
        return Layer(ordered, box, crs, units, attrs)
    return _regrid(values, lat, lon, units, attrs)


def in_order(values, rows: int, columns: int, attrs: dict[str, Any]) -> Any:
    """
    Return rows from south to north, each from west to east.

    Files can have their points in 16 different orders, which these keys tell.
    cfgrib only knows some of them.
    """
    if attrs.get("GRIB_alternativeRowScanning"):
        if values.ndim == 2:  # cfgrib has turned every second row; undo that.
            values = values.copy()
            values[1::2] = values[1::2, ::-1]
        by_column = attrs.get("GRIB_jPointsAreConsecutive")
        values = values.reshape(-1, rows if by_column else columns).copy()
        values[1::2] = values[1::2, ::-1]
    if attrs.get("GRIB_jPointsAreConsecutive"):
        values = values.reshape(columns, rows).T
    else:
        values = values.reshape(rows, columns)
    if attrs.get("GRIB_iScansNegatively"):
        values = values[:, ::-1]
    return values if attrs.get("GRIB_jScansPositively") else values[::-1]


def _from_axes(values, lat, lon, units, attrs) -> Layer:
    lat = np.sort(lat)
    # The longitudes from west to east, whatever their order in the file is.
    step = attrs.get("GRIB_iDirectionIncrementInDegrees")
    if not step or not 0 < step < 90:
        step = float(np.median(np.abs(np.diff(lon))))
    first = attrs.get("GRIB_longitudeOfFirstGridPointInDegrees", float(lon[0]))
    if attrs.get("GRIB_iScansNegatively"):
        first -= step * (len(lon) - 1)
    if len(lon) * step > 359.9 and len(lon) * step < 360.1:
        step = 360 / len(lon)  # Increments such as 0.117 are rounded.
    lon = first + step * np.arange(len(lon))
    # Greenwich in the middle, unless the area crosses the date line.
    west = (lon + 180) % 360 - 180
    whole = len(lon) * step > 359
    middle = 0 if whole or np.ptp(west) < np.ptp(lon % 360) + 1e-6 else 180
    x = (lon - middle + 180) % 360 - 180
    x, first_at = np.unique(np.round(x, 6), return_index=True)
    values = values[:, first_at]
    dx = (x[-1] - x[0]) / (len(x) - 1)
    dy = (lat[-1] - lat[0]) / (len(lat) - 1)
    even = np.linspace(lat[0], lat[-1], len(lat))
    if np.abs(even - lat).max() > 0.3 * dy:  # Gaussian grids.
        nearest = np.abs(lat[None, :] - even[:, None]).argmin(axis=1)
        values = values[nearest]
    # On a map of the whole world, half a cell can be on the other side.
    west, east = (
        (-180.0, 180.0)
        if whole and x[0] <= -180 + 1e-6
        else (x[0] - dx / 2, x[0] - dx / 2 + dx * len(x))
    )
    south, north = lat[0] - dy / 2, lat[-1] + dy / 2
    box = (float(west), float(east), float(south), float(north))
    crs = ccrs.PlateCarree(central_longitude=middle) if middle else PLATE
    return Layer(values, box, crs, units, attrs)


def _edges(lat, lon, rows: int, columns: int, crs: Any, attrs: dict) -> Box | None:
    """Return the edges of the grid, if its points are evenly spaced on *crs*."""
    size = rows * columns
    # The corners, for files that go along rows and for those along columns, and
    # some other points to check that the grid is what it should be.
    corners = [0, size - 1, columns - 1, size - columns, rows - 1, size - rows]
    some = np.unique([*corners, *np.linspace(0, size - 1, 499).astype(int)])
    points = crs.transform_points(PLATE, lon[some], lat[some])
    if not np.isfinite(points).all():
        return None
    x, y = points[:, 0], points[:, 1]
    dx, dy = np.ptp(x) / (columns - 1), np.ptp(y) / (rows - 1)
    if not (dx and dy):
        return None
    i, j = (x - x.min()) / dx, (y - y.min()) / dy
    wrong = max(np.abs(i - i.round()).max(), np.abs(j - j.round()).max())
    if wrong > 0.3:
        print(f"The grid is not even: {wrong:.2f} cells", file=sys.stderr)
        return None
    # Only the first point is sure to be right: ecCodes places the others on the
    # wrong side of it for some orders.
    west = x[0] - dx * (columns - 1 if attrs.get("GRIB_iScansNegatively") else 0)
    low = y[0] - dy * (0 if attrs.get("GRIB_jScansPositively") else rows - 1)
    west, low = west - dx / 2, low - dy / 2
    return float(west), float(west + dx * columns), float(low), float(low + dy * rows)


def _regrid(values, lat, lon, units, attrs) -> Layer:
    """Put scattered points on a grid of latitude and longitude."""
    west = (lon + 180) % 360 - 180
    middle = (
        0 if np.ptp(west) <= np.ptp(lon % 360) + 1e-6 or np.ptp(west) > 350 else 180
    )
    mean, box = average(values, lat, lon, middle)
    crs = ccrs.PlateCarree(central_longitude=middle) if middle else PLATE
    return Layer(mean, box, crs, units, attrs, regridded=True)


def average(values: Any, lat: Any, lon: Any, middle: float) -> tuple[Any, Any]:
    """Average scattered points in cells of latitude and longitude."""
    values, lat, lon = values.ravel(), lat.ravel(), lon.ravel()
    x = (lon - middle + 180) % 360 - 180
    x0, y0 = float(x.min()), float(lat.min())
    width, height = float(np.ptp(x)) or 1.0, float(np.ptp(lat)) or 1.0
    size = max((width * height / values.size) ** 0.5 * 1.1, width / 2500)
    columns, rows = int(width / size) + 1, int(height / size) + 1
    good = ~np.ma.getmaskarray(values)
    cell = ((lat - y0) / size).astype(int) * columns + ((x - x0) / size).astype(int)
    count = np.bincount(cell[good], minlength=rows * columns).reshape(rows, columns)
    total = np.bincount(cell[good], values.data[good], minlength=rows * columns)
    total = total.reshape(rows, columns)
    for _ in range(2):  # Close the holes between the points.
        near_count, near_total = _neighbors(count), _neighbors(total)
        empty = (count == 0) & (near_count > 0)
        total = np.where(empty, near_total / np.maximum(near_count, 1), total)
        count = np.where(empty, 1, count)
    mean = np.ma.masked_where(count == 0, total / np.maximum(count, 1))
    return mean.astype("float32"), (x0, x0 + columns * size, y0, y0 + rows * size)


def _neighbors(a: np.ndarray) -> np.ndarray:
    b = np.pad(a, 1)
    return b[:-2, 1:-1] + b[2:, 1:-1] + b[1:-1, :-2] + b[1:-1, 2:]


def _degrees(crs: Any) -> bool:
    return isinstance(crs, (ccrs.PlateCarree, ccrs.RotatedPole))


def middle_of(crs: Any) -> float:
    """Return the longitude in the middle of a map in degrees."""
    known = crs.proj4_params
    return known.get("pm", known.get("lon_0", 0))  # Cartopy 0.25 has the second one.


def kilometers(crs: Any) -> float:
    """Return the length of one unit of the projection, about."""
    return 111.2 if _degrees(crs) else 0.001


def netcdf_layer(
    values: Any, grid: Any, units: str, attrs: dict[str, Any] | None = None
) -> Layer:
    """
    Return a field of a NetCDF file as a layer.

    *grid* is the data of xarray that it comes from, for the coordinates.
    """
    values = np.ma.masked_invalid(values)
    values.mask = np.ma.getmaskarray(values)
    if values.count() == 0:
        raise ValueError("This field has no values to show.")
    attrs = attrs or {}
    if "x" not in grid.dims:
        lat, lon = np.asarray(grid.latitude), np.asarray(grid.longitude)
        rows = values if lat[0] < lat[-1] else values[::-1]
        return _from_axes(rows, lat, lon, units, attrs)
    x, y = np.asarray(grid.x, float), np.asarray(grid.y, float)
    if y[0] > y[-1]:
        values = values[::-1]
    dx, dy = abs(x[-1] - x[0]) / (len(x) - 1), abs(y[-1] - y[0]) / (len(y) - 1)
    west, east = float(x.min() - dx / 2), float(x.max() + dx / 2)
    south, north = float(y.min() - dy / 2), float(y.max() + dy / 2)
    crs = netcdf_projection(grid["gribfile_projection"].attrs)
    return Layer(values, (west, east, south, north), crs, units, attrs)


def netcdf_projection(cf: dict[str, Any]) -> Any:
    """Return the projection that the attributes of a NetCDF file tell."""
    kind = cf.get("grid_mapping_name")
    if kind != "lambert_azimuthal_equal_area":
        raise ValueError(f"Maps on the projection {kind} are not possible yet.")
    if "semi_major_axis" in cf:
        axes = cf["semi_major_axis"], cf.get("semi_minor_axis", cf["semi_major_axis"])
    else:
        axes = cf["earth_radius"], cf["earth_radius"]
    return ccrs.LambertAzimuthalEqualArea(
        central_longitude=float(cf["longitude_of_projection_origin"]),
        central_latitude=float(cf["latitude_of_projection_origin"]),
        false_easting=float(cf.get("false_easting", 0)),
        false_northing=float(cf.get("false_northing", 0)),
        globe=ccrs.Globe(
            semimajor_axis=float(axes[0]), semiminor_axis=float(axes[1]), ellipse=None
        ),
    )


# ---------------------------------------------------------------------------
# Wind
# ---------------------------------------------------------------------------


def wind_speed(u: Layer, v: Layer) -> Layer:
    """Return the speed of the wind."""
    return replace(u, values=np.ma.hypot(u.values, v.values).astype("float32"))


def wind_direction(u: Layer, v: Layer) -> Layer:
    """
    Return where the wind comes from, in degrees clockwise from true north.

    Many models give the wind relative to the lines of their own grid, which
    only point north in the middle of the map. That is corrected here.
    """
    toward = np.ma.arctan2(u.values, v.values)
    if u.attrs.get("GRIB_uvRelativeToGrid") == 1 and not isinstance(
        u.crs, ccrs.PlateCarree
    ):
        toward = toward - north_angle(u)
    elif u.attrs.get("GRIB_uvRelativeToGrid") == 1 and u.regridded:
        raise ValueError(
            "The wind of this file is relative to its grid, and the grid is of a "
            "kind that is not supported, so the direction is not known."
        )
    values = (toward * (180 / np.pi) + 180) % 360
    return replace(u, values=values.astype("float32"), units="°")


def north_angle(on: Layer) -> np.ndarray:
    """Return the angle from the y axis to true north, clockwise, in radians."""
    return north_at(on.crs, *np.meshgrid(*on.coordinates()))[0]


def north_at(crs: Any, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return the angle from the y axis to true north at some places, and latitudes."""
    place = PLATE.transform_points(crs, x, y)
    lon, lat = place[..., 0], place[..., 1]
    # A small step to the north; from the south, to stay clear of the pole.
    step = np.where(lat > 89.9, -0.01, 0.01)
    there = crs.transform_points(PLATE, lon, lat + step)
    sign = np.sign(step)
    return np.arctan2((there[..., 0] - x) * sign, (there[..., 1] - y) * sign), lat


KNOTS = 3.6 / 1.852


def wind_at(
    u: Layer, v: Layer, x: np.ndarray, y: np.ndarray, crs: Any
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    Return the wind along the x and the y axis of a map in knots, and latitudes.

    The wind in a file is relative to true north or to the grid of the model.
    """
    right, up = (part.sample(x, y, crs) * KNOTS for part in (u, v))
    north, lat = north_at(crs, x, y)
    to_grid = u.attrs.get("GRIB_uvRelativeToGrid") == 1
    if to_grid and u.regridded:
        raise ValueError(
            "The wind of this file is relative to its grid, and the grid is of a "
            "kind that is not supported, so wind barbs cannot be drawn."
        )
    if to_grid and u.crs == crs:
        return right, up, lat
    turn = north
    if to_grid and not isinstance(u.crs, ccrs.PlateCarree):
        there = u.crs.transform_points(crs, x, y)
        turn = north - north_at(u.crs, there[..., 0], there[..., 1])[0]
    # Clockwise, as all directions here.
    sin, cos = np.sin(turn), np.cos(turn)
    return right * cos + up * sin, up * cos - right * sin, lat


# ---------------------------------------------------------------------------
# Contours
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Contour:
    """A kind of contour lines."""

    label: str
    units: str
    every: float
    """The step between two lines; 0 for about ten lines."""
    color: str
    dashed: bool = False
    fine: bool = False
    """Whether to keep the details and to draw thinner lines, from zero upwards."""


CONTOURS = {
    "mslp": Contour("Sea level pressure", "hPa", 4, "#000000"),
    "z500": Contour("500 mb height", "dam", 6, "#7a0c3e", dashed=True),
    "terrain": Contour("Terrain height", "m", 500, "#5f3d12", fine=True),
}


def contour_grid(
    kind: str | Contour, source: Layer, crs: Any, box: Box
) -> tuple[np.ndarray, np.ndarray, np.ma.MaskedArray, np.ndarray]:
    """
    Return x, y, smoothed values and levels for contours on another map.

    A :class:`Contour` with the units of *source* can have any other field too.
    """
    look = CONTOURS[kind] if isinstance(kind, str) else kind
    width, height = box[1] - box[0], box[3] - box[2]
    cell = max(width, height) / (1000 if look.fine else 600)
    x = centers(box[0], box[1], max(2, round(width / cell)))
    y = centers(box[2], box[3], max(2, round(height / cell)))
    values = source.sample(*np.meshgrid(x, y), crs)
    scale = {"Pa": 0.01, "hPa": 1, "gpm": 0.1, "m": 0.1}.get(source.units)
    if source.units in ("m2 s-2", "m2 s-2"):
        scale = 0.1 / 9.80665
    if source.units == look.units:
        scale = 1
    elif scale is None:
        raise ValueError(f"{look.label} has unknown units {source.units!r}.")
    elif look.units == "m":
        scale *= 10
    # Fine models show every mountain and storm in the pressure, which makes the
    # lines unreadable, so details smaller than about 50 km are smoothed.
    grid = source.cell * kilometers(source.crs)
    # On a map of the world, more detail than that cannot be seen either.
    wide = width * kilometers(crs)
    sigma = max(20 if grid < 13 else 0, 0.6 * grid, wide / 400)
    if look.fine:
        sigma = max(0.6 * grid, wide / 900)
    sigma /= cell * kilometers(crs)
    values = np.ma.masked_invalid(smooth(values * scale, sigma))
    if values.count() == 0:
        raise ValueError(f"{look.label} does not cover this area.")
    every = look.every * (2 if wide > 15_000 else 1)
    spread = float(values.max() - values.min())
    if not look.every:
        return x, y, values, _round_steps(float(values.min()), float(values.max()))
    if look.fine:
        # Round numbers, down to hills on a map of a small area.
        steps = [step for step in (500, 200, 100, 50, 20) if step <= every]
        every = next((step for step in [every, *steps] if spread >= 3 * step), 20)
    while not look.fine and spread < 3 * every and every > 1:
        every /= 2
    first = np.ceil(float(values.min()) / every) * every
    if look.fine:
        first = max(first, every)  # At zero, it would be the coast once more.
    return x, y, values, np.arange(first, float(values.max()) + every / 100, every)


def _round_steps(low: float, high: float) -> np.ndarray:
    """Return about ten round numbers between two values."""
    rough = (high - low) / 10
    if rough <= 0:
        return np.array([])
    power = 10 ** np.floor(np.log10(rough))
    every = next(n * power for n in (1, 2, 2.5, 5, 10) if n * power >= rough * 0.999)
    first = np.ceil(low / every) * every
    return np.arange(first, high + every / 100, every)


def smooth(values: np.ndarray, sigma: float) -> np.ndarray:
    """Smooth with a Gaussian of *sigma* cells, without spreading gaps."""
    if sigma < 0.3:
        return values
    reach = min(int(3 * sigma) + 1, max(values.shape))
    kernel = np.exp(-0.5 * (np.arange(-reach, reach + 1) / sigma) ** 2)
    good = np.isfinite(values)

    def blur(a: np.ndarray) -> np.ndarray:
        for _ in range(2):
            # In Fourier space, because the kernel can be as wide as the map.
            n = a.shape[1] + 2 * reach
            spectrum = np.fft.rfft(a, n, axis=1) * np.fft.rfft(kernel, n)
            a = np.fft.irfft(spectrum, n, axis=1)[:, reach : reach + a.shape[1]].T
        return a

    total, weight = blur(np.where(good, values, 0)), blur(good.astype(float))
    return np.where(good, total / np.maximum(weight, 1e-9), np.nan)


# ---------------------------------------------------------------------------
# Highs and lows
# ---------------------------------------------------------------------------

CENTER_COLORS = {"H": "#1746b0", "L": "#c8102e"}


RINGS = (150, 250, 350, 500, 700, 900)
"""Distances in km at which the pressure is compared with that of a center."""


APART = 450
"""Two highs, or two lows, that are closer in km are shown as one."""


def pressure_centers(source: Layer, crs: Any, box: Box) -> list[dict[str, Any]]:
    """
    Return the highs and lows of the sea level pressure, the strongest first.

    A center counts if there is a circle around it where the pressure is higher
    everywhere (or lower, for a high) by some hPa. The pressure is smoothed like
    that of the contours, so that the numbers agree with the lines.
    """
    x, y, values, _ = contour_grid("mslp", source, crs, box)
    grid = values.filled(np.nan)
    around = _degrees(crs) and box[1] - box[0] > 359
    needed = 2.0 if (box[1] - box[0]) * kilometers(crs) > 15_000 else 1.5
    angles = np.radians(np.arange(0, 360, 15))
    found = []
    for name, sign in (("H", 1), ("L", -1)):
        field = sign * grid
        padded = np.pad(field, 1, constant_values=np.nan)
        if around:
            padded[1:-1, 0], padded[1:-1, -1] = field[:, -1], field[:, 0]
        near = np.lib.stride_tricks.sliding_window_view(padded, (3, 3))
        rows, columns = np.nonzero(field >= near.max(axis=(2, 3)))
        if not len(rows):
            continue
        top = field[rows, columns]
        place = PLATE.transform_points(crs, x[columns], y[rows])
        lon, lat = place[:, 0], place[:, 1]
        depth = np.zeros(len(top))
        for ring in RINGS:
            outer_lon, outer_lat = _circle(lon, lat, ring, angles)
            points = crs.transform_points(PLATE, outer_lon, outer_lat)
            px, py = points[..., 0], points[..., 1]
            if around:
                px = box[0] + (px - box[0]) % (box[1] - box[0])
            with np.errstate(invalid="ignore"):
                i = np.floor((px - box[0]) / (box[1] - box[0]) * len(x))
                j = np.floor((py - box[2]) / (box[3] - box[2]) * len(y))
                inside = (i >= 0) & (i < len(x)) & (j >= 0) & (j < len(y))
            i, j = (np.where(inside, k, 0).astype(int) for k in (i, j))
            outer = np.where(inside, field[j, i], np.nan)
            # Near the edge of the map a part of the circle is not known.
            known = np.isfinite(outer)
            drop = top - np.where(known, outer, -np.inf).max(axis=1)
            enough = known.mean(axis=1) >= 2 / 3
            depth = np.where(enough, np.maximum(depth, drop), depth)
        kept: list[int] = []
        for n in np.argsort(-top):
            if depth[n] < needed:
                continue
            if all(_distance(lon[n], lat[n], lon[k], lat[k]) > APART for k in kept):
                kept.append(n)
        found += [
            {
                "kind": name,
                "x": float(x[columns[n]]),
                "y": float(y[rows[n]]),
                "value": round(float(sign * top[n])),
                "depth": round(float(depth[n]), 1),
            }
            for n in kept
        ]
    return sorted(found, key=lambda center: -center["depth"])


def _circle(lon: Any, lat: Any, ring: float, angles: Any) -> tuple[Any, Any]:
    """Return the points at a distance in km around each place, on a sphere."""
    far = ring / 6371
    north, east = np.radians(lat)[:, None], np.radians(lon)[:, None]
    up = np.sin(north) * np.cos(far) + np.cos(north) * np.sin(far) * np.cos(angles)
    side = np.sin(angles) * np.sin(far) * np.cos(north)
    turn = np.arctan2(side, np.cos(far) - np.sin(north) * up)
    return np.degrees(east + turn), np.degrees(np.arcsin(np.clip(up, -1, 1)))


def _distance(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    """Return the distance of two places in km."""
    a, b = np.radians(lat1), np.radians(lat2)
    turn = np.radians(lon2 - lon1)
    cosine = np.sin(a) * np.sin(b) + np.cos(a) * np.cos(b) * np.cos(turn)
    return float(6371 * np.arccos(np.clip(cosine, -1, 1)))
