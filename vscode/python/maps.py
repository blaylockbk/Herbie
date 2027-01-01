"""
Put fields on maps: as finished figures, and as data for the interactive map.

Every field is first turned into a :class:`Layer`: an evenly spaced image on a
map projection, normally the one of the model itself. Nothing is interpolated
unless the points of a model are not evenly spaced on any known projection.
"""

from __future__ import annotations

import base64
import functools
import io
import math
import re
import sys
from ast import literal_eval
from dataclasses import dataclass, field, replace
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import badge
import cartopy.crs as ccrs
import cartopy.feature as cfeature
import cmocean
import cmweather  # noqa: F401  So does this.
import matplotlib as mpl
import numpy as np
import sun
from cmcrameri import cm
from contourpy import contour_generator
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.colors import (
    BoundaryNorm,
    LinearSegmentedColormap,
    ListedColormap,
    Normalize,
)
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from matplotlib.path import Path as MplPath
from matplotlib.patheffects import withStroke
from matplotlib.ticker import MaxNLocator
from matplotlib.transforms import Bbox

mpl.use("Agg")  # Herbie Paint loads pyplot, which must not look for a screen.
from special import SPECIALS
from special import make as make_special
from storms import CATEGORIES

from herbie import paint

# Keys that `layer` needs, besides those that Herbie reads.
READ_KEYS = [
    *("Nx", "Ny", "iScansNegatively", "jScansPositively", "jPointsAreConsecutive"),
    *("alternativeRowScanning", "iDirectionIncrementInDegrees"),
    "longitudeOfFirstGridPointInDegrees",
]

PLATE = ccrs.PlateCarree()
Box = tuple[float, float, float, float]
"""West, east, south and north edge, in the units of a projection."""


# ---------------------------------------------------------------------------
# Fields on a projection
# ---------------------------------------------------------------------------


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
        middle = self.crs.proj4_params.get("pm", 0) + cells * self.cell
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
    box = (
        (-180.0, 180.0)
        if whole and x[0] <= -180 + 1e-6
        else (x[0] - dx / 2, x[0] - dx / 2 + dx * len(x))
    )
    box = (*box, lat[0] - dy / 2, lat[-1] + dy / 2)
    crs = ccrs.PlateCarree(central_longitude=middle) if middle else PLATE
    return Layer(values, tuple(float(edge) for edge in box), crs, units, attrs)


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


def special_layer(item: dict[str, Any], parts: list[Layer]) -> Layer:
    """Combine fields of a file to one of the specialized plots."""
    first = parts[0]
    grids = {(part.key, part.box, part.values.shape) for part in parts}
    if len(grids) > 1:
        raise ValueError("The fields for this plot are on different grids.")
    recipe = SPECIALS[item["special"]]
    named = dict(zip(item["inputs"], parts, strict=True))
    values = {name: part.values for name, part in named.items()}
    if recipe.spatial:
        for name in [name for name in named if name in ("u", "ul")]:
            v = name.replace("u", "v")
            values[name], values[v] = along_grid(named[name], named[v])
        grid = grid_of(first.crs, first.box, first.values.shape)
        values = {name: grid.smooth(part) for name, part in values.items()}
        values["grid"] = grid
    # The steps of categories have the name of the colors as their unit.
    units = f"special.{item['special']}" if recipe.names else recipe.units
    return replace(first, values=make_special(item, values), units=units)


@dataclass(frozen=True, eq=False)
class Grid:
    """
    Distances between the cells of a grid, for changes over a distance.

    Projections stretch the map, so the distances are not the same everywhere. The
    formulas are those for any grid whose lines cross at right angles.
    """

    dx: np.ndarray
    """Meters to the next column; NaN next to the poles."""
    dy: np.ndarray
    """Meters to the next row."""
    lat: np.ndarray
    sigma: float
    """How much to smooth, in cells."""

    @property
    def coriolis(self) -> np.ndarray:
        """Return the vorticity of the earth in 1/s."""
        return 2 * 7.292e-5 * np.sin(np.radians(self.lat))

    def smooth(self, values: Any) -> np.ma.MaskedArray:
        """Smooth what is too small to be a front."""
        plain = np.ma.filled(values.astype("float64"), np.nan)
        return np.ma.masked_invalid(smooth(plain, self.sigma))

    def slope(self, values: Any) -> tuple[Any, Any]:
        """Return the change for each meter along the rows and the columns."""
        up, right = np.gradient(np.ma.filled(values, np.nan))
        return np.ma.masked_invalid(right / self.dx), np.ma.masked_invalid(up / self.dy)

    def strain(self, u: Any, v: Any) -> tuple[Any, Any, Any]:
        """Return how the wind stretches the air along both axes, and shears it."""
        (ux, uy), (vx, vy) = self.slope(u), self.slope(v)
        # The lines of the grid come closer to each other, as those to the pole.
        narrow = self.slope(self.dx)[1] / self.dx
        low = self.slope(self.dy)[0] / self.dy
        return ux + v * narrow, vy + u * low, vx + uy - u * narrow - v * low

    def divergence(self, u: Any, v: Any) -> Any:
        """Return the divergence of a wind along the grid."""
        x, y, _ = self.strain(u, v)
        return x + y

    def curl(self, u: Any, v: Any) -> Any:
        """Return the relative vorticity of a wind along the grid."""
        x = self.slope(v * self.dy)[0] / self.dy
        return x - self.slope(u * self.dx)[1] / self.dx


@functools.lru_cache(2)
def grid_of(crs: Any, box: Box, shape: tuple[int, int]) -> Grid:
    """Measure the grid of a layer on the earth."""
    x, y = np.meshgrid(centers(*box[:2], shape[1]), centers(*box[2:], shape[0]))
    place = np.radians(PLATE.transform_points(crs, x, y))
    lon, lat = place[..., 0], place[..., 1]
    sphere = np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)
    dx, dy = (
        6.371e6 * np.sqrt(sum(np.gradient(part, axis=axis) ** 2 for part in sphere))
        for axis in (1, 0)
    )
    lat = np.degrees(lat)
    dx = np.where(np.abs(lat) > 88, np.nan, dx)
    size = (box[1] - box[0]) / shape[1] * kilometers(crs)
    return Grid(dx, dy, lat, max(20 if size < 20 else 0, 0.6 * size) / size)


def along_grid(u: Layer, v: Layer) -> tuple[Any, Any]:
    """Return the wind along the rows and columns of its own grid."""
    to_grid = u.attrs.get("GRIB_uvRelativeToGrid") == 1
    if to_grid and u.regridded:
        raise ValueError(
            "The wind of this file is relative to its grid, and the grid is of a "
            "kind that is not supported, so this plot cannot be made."
        )
    if to_grid or isinstance(u.crs, ccrs.PlateCarree):
        return u.values, v.values
    turn = north_angle(u)
    sin, cos = np.sin(turn), np.cos(turn)
    return u.values * cos + v.values * sin, v.values * cos - u.values * sin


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


def barbs(u: Layer, v: Layer, crs: Any, box: Box) -> dict[str, Any]:
    """Return the wind for the interactive map, which chooses where to draw it."""
    cell = max(
        u.cell * kilometers(u.crs) / kilometers(crs),
        ((box[1] - box[0]) * (box[3] - box[2]) / 6e5) ** 0.5,
    )
    columns = max(2, round((box[1] - box[0]) / cell))
    rows = max(2, round((box[3] - box[2]) / cell))
    x, y = np.meshgrid(centers(*box[:2], columns), centers(*box[2:], rows))
    right, up, _ = wind_at(u, v, x, y, crs)

    def pack(part: np.ndarray) -> str:
        tenths = np.where(np.isfinite(part), np.round(part * 10), -32768)
        return base64.b64encode(tenths.astype("<i2").tobytes()).decode()

    return {
        "box": box,
        "rows": rows,
        "columns": columns,
        "u": pack(right),
        "v": pack(up),
    }


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

UNITS: dict[str, dict[str, tuple[float, float]]] = {
    "temperature": {"°C": (1, 0), "°F": (1.8, 32), "K": (1, 273.15)},
    "speed": {
        "m s-1": (1, 0),
        "kt": (3.6 / 1.852, 0),
        "mph": (3.6 / 1.609344, 0),
        "km h-1": (3.6, 0),
    },
    "water": {"mm": (1, 0), "in": (1 / 25.4, 0)},
    "rate": {"mm h-1": (1, 0), "in h-1": (1 / 25.4, 0)},
    "snow": {"cm": (1, 0), "in": (1 / 2.54, 0), "m": (0.01, 0)},
    "height": {"m": (1, 0), "ft": (1 / 0.3048, 0)},
    "geopotential": {"gpm": (1, 0), "dam": (0.1, 0), "ft": (1 / 0.3048, 0)},
    "visibility": {"km": (1, 0), "mi": (1 / 1.609344, 0)},
    "pressure": {"hPa": (1, 0), "inHg": (1 / 33.8639, 0)},
}
"""Units for each kind of quantity, as factor and offset from the first one."""


def measure(one: Layer, about: str, units: str) -> tuple[Layer, str]:
    """
    Return the field in the first unit of its kind, and the kind.

    *about* is the readable name, and *units* are those in the inventory. The
    kind is empty if there is nothing to choose.
    """

    def to(units: str, factor: float = 1, offset: float = 0) -> Layer:
        values = one.values
        if (factor, offset) != (1, 0):
            values = (values * factor + offset).astype("float32")
        return replace(one, values=values, units=units)

    # ecCodes gives a number or the name of a table if it does not know the units.
    if one.units.isdigit() or one.units in ("", "~", "unknown"):
        one = replace(one, units=units)
    match one.units:
        case "K" if about == "humidex":
            return to("°C"), "temperature"  # Labeled K, but the values are in °C.
        # A difference or a spread is not a temperature.
        case "K" if 150 < float(np.ma.filled(one.values.mean(), np.nan)) < 350:
            return to("°C", offset=-273.15), "temperature"
        case "m s-1":
            return one, "speed"
        case "kg m-2" if WATER.search(about):
            return to("mm"), "water"
        case "m of water equivalent" | "m of water":
            return to("mm", 1000), "water"
        case "m" if re.search("precipitation", about):
            return to("mm", 1000), "water"
        case "kg m-2 s-1" if WATER.search(about):
            return to("mm h-1", 3600), "rate"
        case "m" if re.search("snow ?(depth|fall)", about):
            return to("cm", 100), "snow"
        case "m" if "visibility" in about:
            return to("km", 0.001), "visibility"
        case "m":
            return one, "height"
        case "gpm":
            return one, "geopotential"
        case "Pa":
            return to("hPa", 0.01), "pressure"
        case "(0 - 1)" | "0-1" | "Proportion" if "cloud" in about:
            return to("%", 100), ""
        case "kg m-3" | "concentration" if MATTER.search(about):
            return to("µg m-3", 1e9), ""
        case "(10-6 g) m-3":
            return to("µg m-3"), ""
        case "dB":
            return to("dBZ"), ""
    return one, ""


WATER = re.compile("precipita|rain|snow|hail|ice pellets|ice accumulation")
MATTER = re.compile("mass density|particulate")


# ---------------------------------------------------------------------------
# Colors
# ---------------------------------------------------------------------------

DIVERGING = [
    *("vik", "roma", "broc", "cork", "bam", "lisbon", "tofino", "berlin"),
    *("vanimo", "managua"),
]


@dataclass(frozen=True)
class Paint:
    """A color map of Herbie Paint."""

    label: str
    bounds: dict[str, list[float]] = field(default_factory=dict)
    """Where the colors change, for each unit."""
    names: list[str] = field(default_factory=list)
    """What the numbers mean, if they are only numbers of categories."""
    hidden: str | None = None
    """Color of places without a value, such as the sea around terrain."""

    @property
    def smooth(self) -> bool:
        """
        Return False if the steps are uneven, so that they have to be shown.

        Even steps in °F are not quite even in °C, where they are rounded.
        """
        return not self.names and (
            not self.bounds
            or any(
                np.allclose(np.diff(b), b[1] - b[0], rtol=0.001)
                for b in self.bounds.values()
            )
        )


def _paints() -> dict[str, Paint]:
    """
    Collect the color maps of Herbie Paint, and where their colors change.

    The National Weather Service made most of them for American units. Herbie Paint
    has steps for other units too, which are close to those and short numbers.
    """
    # How Herbie Paint names the units. All units of a kind in `UNITS` are needed.
    in_units = {
        "°C": {"°C": "C", "°F": "F", "K": "K"},
        "m s-1": {"m s-1": "m/s", "kt": "kt", "mph": "mph", "km h-1": "km/h"},
        "mm": {"mm": "mm", "in": "in"},
        "snow": {"cm": "cm", "in": "in", "m": "m"},
        "m": {"m": "m", "ft": "ft"},
        "µg m-3": {"µg m-3": "ug/m3"},
    }
    result = {}
    for kind, base in (
        (paint.NWSTemperature, "°C"),
        (paint.NWSDewPointTemperature, "°C"),
        (paint.NWSWindChill, "°C"),
        (paint.NWSHeatIndex, "°C"),
        (paint.NWSRelativeHumidity, "%"),
        (paint.NWSWindSpeed, "m s-1"),
        (paint.NWSCloudCover, "%"),
        (paint.NWSPrecipitation, "mm"),
        (paint.NWSPrecipitationSnow, "snow"),
        (paint.NWSPrecipitationIce, "mm"),
        (paint.NWSProbabilityOfPrecipitation, "%"),
        (paint.NWSProbabilityOfPrecipitationSnow, "%"),
        (paint.NWSProbabilityOfPrecipitationIce, "%"),
        (paint.NCARProbability, "%"),
        (paint.NWSWaveHeight, "m"),
        (paint.RadarReflectivity, "dBZ"),
        (paint.AQIPm25, "µg m-3"),
        (paint.AQIOzone, "ppb"),
    ):
        bounds = {
            unit: [float(f"{step:.6g}") for step in kind.steps[known]]
            for unit, known in in_units.get(base, {base: base}).items()
        }
        result[kind.name] = Paint(kind.variable, bounds)
    for kind, label in (
        (paint.MODIS21, "Land use"),
        (paint.USGS24, "Land use, USGS"),
        (paint.SOIL16, "Soil type"),
    ):
        names = [item["label"] for item in kind.landuse.values()]
        steps = [float(n) for n in range(1, len(names) + 2)]
        result[kind.name] = Paint(label, {kind.name: steps}, names)
    for kind, label in (
        (paint.LandGreen, "Terrain"),
        (paint.LandTan, "Terrain"),
        (paint.LandBrown, "Terrain"),
        (paint.Water, "Water"),
        (paint.RadarRadialVelocity, "Radial velocity"),
        (paint.HerbieWhite, "Diverging"),
        (paint.HerbieTan, "Diverging"),
        (paint.HerbieBlack, "Diverging"),
    ):
        sea = "#97b6e1" if kind.name.startswith("land.") else None
        result[kind.name] = Paint(label, hidden=sea)
    for key, recipe in SPECIALS.items():
        name = f"special.{key}"
        steps = [float(b) for b in recipe.bounds]
        if recipe.names:
            steps = {name: [float(n) for n in range(1, len(recipe.names) + 2)]}
        elif recipe.kind:
            steps = {
                unit: [b * factor + offset for b in steps]
                for unit, (factor, offset) in UNITS[recipe.kind].items()
            }
        else:
            steps = {recipe.units: steps}
        result[name] = Paint(recipe.label, steps, list(recipe.names))
    return result


PAINTS = _paints()


# Made for reflectivity, and readable for people who are color-blind.
RADAR = ("ChaseSpectral", "HomeyerRainbow")
SATELLITE = ("ir_rgbv", "ir_drgb", "ir_tv1", "WVCIMSS", "wv_tpc")
"""
Color maps of MetPy for infrared and water vapor images, which begin with what is warm.

Not `ir_bd` and `ir_tpc`: their steps belong to temperatures that MetPy does not tell.
"""
WATER_VAPOR = re.compile(r"SBT1[12]3|SBTA(GR|\d\d)0?(8|9|10)")
"""The channels of GOES near 6 to 7 µm, which see the vapor and not the ground."""

_TEMPERATURE = ("cmo.thermal", "roma_r", "batlow", "cividis")
_PROBABILITY = ("cmo.amp", "davos_r", "viridis")
_PARTICLES = ("cmo.matter", "lajolla_r", "batlow")
SUGGESTED = {
    "nws.tmp": _TEMPERATURE,
    "nws.wind_chill": _TEMPERATURE,
    "nws.heat_index": _TEMPERATURE,
    "nws.dpt": ("cmo.haline", "bamako_r", "roma_r"),
    "nws.rh": ("davos_r", "cmo.haline_r", "bamako_r"),
    "nws.wind": ("cmo.speed", "devon_r", "lapaz_r", "viridis"),
    "nws.cloud": ("grayC_r", "oslo", "cmo.gray"),
    "nws.pcp": ("cmo.rain", "oslo_r", "davos_r"),
    "nws.pcp_snow": ("oslo_r", "cmo.ice_r", "devon_r"),
    "nws.pcp_ice": ("cmo.ice_r", "cmo.matter", "lapaz_r"),
    "nws.pop": _PROBABILITY,
    "nws.pop_snow": _PROBABILITY,
    "nws.pop_ice": _PROBABILITY,
    "ncar.probability": _PROBABILITY,
    "nws.wave": ("cmo.deep", "cmo.amp", "batlow"),
    "radar.reflectivity": (*RADAR, "hawaii_r", "batlow"),
    "aqi.pm25": _PARTICLES,
    "aqi.ozone": _PARTICLES,
    "land.green": ("grayC_r", "bamako", "cmo.turbid"),
    "romaO": ("cmo.phase", "vikO"),
    "vik": ("cmo.balance", "cmo.curl", "roma_r", "broc"),
    "ir_rgbv_r": ("ir_tv1_r", "ir_drgb_r", "WVCIMSS_r", "grayC", "roma_r"),
    "WVCIMSS_r": ("wv_tpc_r", "grayC", "roma_r"),
    "imola_r": ("cmo.rain", "oslo_r", "davos_r"),
    "davos_r": ("cmo.dense", "oslo_r"),
}
"""Scientific color maps that suit the same fields as the usual one."""


def color_map(name: str) -> Any:
    """Return a color map of Herbie Paint, or of one of the packages in `color_maps`."""
    plain = name.removesuffix("_r")
    if plain.startswith("special."):
        palette = SPECIALS[plain.removeprefix("special.")].palette()
        found = LinearSegmentedColormap.from_list(plain, palette)
        return found if plain == name else found.reversed()
    if plain in SATELLITE:
        found = _satellite(plain)
        return found if plain == name else found.reversed()
    if name not in cm.cmaps:
        found = mpl.colormaps[plain]
        return found if plain == name else found.reversed()
    return cm.cmaps[name]


@functools.cache
def _satellite(name: str) -> ListedColormap:
    """Read a color map of MetPy from its file, as MetPy itself takes seconds to load."""
    [folder] = find_spec("metpy").submodule_search_locations
    file = Path(folder, "plots", "colortable_files", f"{name}.tbl")
    lines = file.read_text("utf-8").splitlines()
    colors = [literal_eval(line) for line in lines if line.startswith(("(", '"', "'"))]
    return ListedColormap(colors, name)


def color_maps() -> dict[str, Any]:
    """Return all color maps, each as 256 colors, by kind."""
    kinds: dict[str, dict[str, str]] = {
        "Herbie Paint": {n: "" for n in PAINTS if not n.startswith("special.")},
        "Specialized": {n: "" for n in PAINTS if n.startswith("special.")},
        "Radar (cmweather)": dict.fromkeys(RADAR, ""),
        "Satellite (MetPy)": dict.fromkeys(SATELLITE, ""),
        "Sequential (Crameri)": {},
        "Diverging (Crameri)": {},
        "Cyclic (Crameri)": {},
        "cmocean": {f"cmo.{name}": "" for name in cmocean.cm.cmapnames},
        "Matplotlib": dict.fromkeys(("viridis", "cividis", "plasma", "magma"), ""),
        "Diverging (Matplotlib)": dict.fromkeys(
            ("coolwarm", "RdBu", "PuOr", "BrBG"), ""
        ),
    }
    for name in sorted(cm.cmaps):
        if name.endswith(("_r", "S")) or name[-1].isdigit():
            continue
        kind = (
            "Diverging"
            if name in DIVERGING
            else "Cyclic"
            if name.endswith("O")
            else "Sequential"
        )
        kinds[f"{kind} (Crameri)"][name] = ""
    for names in kinds.values():
        for name in names:
            colors = color_map(name)(np.arange(256) / 255)[:, :3]
            table = (colors * 255).round().astype("uint8")
            names[name] = base64.b64encode(table.tobytes()).decode()
    paints = {
        name: {
            "label": item.label,
            "bounds": item.bounds,
            "names": item.names,
            "smooth": item.smooth,
            "hidden": item.hidden,
        }
        for name, item in PAINTS.items()
    }
    return {"kinds": kinds, "paints": paints}


@dataclass(frozen=True)
class Style:
    """How to color a field."""

    cmap: str = "batlow"
    centered: bool = False
    hide_below: float | None = None
    limits: tuple[float, float] | None = None
    others: tuple[str, ...] = ()
    """Other color maps that suit the field."""
    kind: str = ""
    """Kind of quantity, which is a key of UNITS, or empty."""
    difference: bool = False
    """Whether it is a change, so that 1 °C is 1.8 °F and not 33.8 °F."""

    @property
    def shows_land(self) -> bool:
        """Whether land is gray where the values are too low to show."""
        # What a map of terrain or soil leaves out is water.
        return self.hide_below is not None and self.cmap not in ("land.green", "soil16")

    def in_units(self, factor: float, offset: float) -> Style:
        """Return the same style for a field in other units."""

        def convert(value: float) -> float:
            return value * factor + offset

        return replace(
            self,
            hide_below=None if self.hide_below is None else convert(self.hide_below),
            limits=self.limits and (convert(self.limits[0]), convert(self.limits[1])),
        )


def style(variable: str, about: str, units: str, level: str, extra: str) -> Style:
    """
    Choose colors that suit the variable, from Herbie Paint if it has them.

    *about* is the readable name in small letters.
    """
    if "prob" in extra or extra.startswith(("<", ">")) or "probability" in about:
        ice = re.search("freezing|ice", about)
        kind = "_ice" if ice else "_snow" if "snow" in about else ""
        wet = kind or "precipitation" in about
        return Style(f"nws.pop{kind}" if wet else "ncar.probability", limits=(0, 100))
    if re.search("vegetation type|land use", about):
        return Style("modis21")
    if about == "soil type":
        return Style("soil16", hide_below=1)
    if "direction" in about and units.lower().startswith(("°", "deg")):
        return Style("romaO", limits=(0, 360))
    if units == "°C":
        if re.search("dew ?point", about):
            return Style("nws.dpt")
        if "wind chill" in about:
            return Style("nws.wind_chill")
        if re.search("heat index|apparent|humidex", about):
            return Style("nws.heat_index")
        if "brightness temperature" in about:
            # Cold cloud tops stand out. The limits stay, so that all times look alike.
            if WATER_VAPOR.fullmatch(variable):
                return Style("WVCIMSS_r", limits=(-78, -8))
            return Style("ir_rgbv_r", limits=(-90, 40))
        if re.search("potential|brightness", about):
            return Style("roma_r")
        return Style("nws.tmp")
    if units == "dBZ":
        return Style("radar.reflectivity", hide_below=5, limits=(5, 70))
    if re.search(
        "[uv]-component|eastward|northward|zonal|meridional|vertical velocity|vorticity"
        "|divergence",
        about,
    ) or variable.upper() in ("DZDT", "VVEL", "U", "V", "W", "VO", "D"):
        return Style("vik", centered=True)
    if units == "m s-1" and re.search("wind|gust", about):
        return Style("nws.wind")
    if units == "mm" and re.search("freezing rain|ice accumulation", about):
        return Style("nws.pcp_ice", hide_below=0.25)
    if units == "cm" and "snow" in about:
        return Style("nws.pcp_snow", hide_below=1e-6)
    if "precipitable" in about or variable.lower() == "tcwv":
        return Style("davos_r")
    # The colors for precipitation are not meant for snow, nor for rates.
    if units == "mm" and not re.search("snow|pellets|frozen", about):
        return Style("nws.pcp", hide_below=1e-6)
    if units in ("mm", "mm h-1"):
        # Not one that starts with white, which looks like water next to gray land.
        return Style("imola_r", hide_below=0.1)
    if units == "%":
        if "cloud cover" in about:
            return Style("nws.cloud", limits=(0, 100))
        if about.startswith("relative humidity"):
            return Style("nws.rh", limits=(0, 100))
        return Style("davos_r", limits=(0, 100))
    if units == "m" and re.search("wave|swell", about):
        return Style("nws.wave")
    if about == "geopotential height" and level == "surface":
        return Style("land.green", hide_below=0.5)
    if units == "µg m-3":
        return Style("aqi.pm25", hide_below=1)  # Clean air stays white.
    if units.startswith("ppb") and "ozone" in about:
        return Style("aqi.ozone")
    return Style()


# For fields that are mostly outside of what a color map of Herbie Paint shows,
# such as the temperature of the stratosphere.
INSTEAD = {
    "nws.tmp": "roma_r",
    "nws.dpt": "roma_r",
    "nws.wind": "devon_r",
    "aqi.pm25": "batlow",
}


def prepare(
    one: Layer, about: dict[str, str], units: dict[str, str] | None = None
) -> tuple[Layer, Style]:
    """
    Return the field in the units to show, and its style.

    *about* is the field in the inventory, and *units* has the unit that the user
    has chosen for each kind of quantity.
    """
    if "special" in about:
        recipe = SPECIALS[about["special"]]
        lowest = 1 if recipe.names else None if recipe.smooth else recipe.bounds[0]
        look = Style(f"special.{about['special']}", hide_below=lowest)
        return in_chosen_units(one, look, recipe.kind, units)
    name = about.get("name", "")
    if "derived" in about or not name:
        name = about["variable"]
    name, extra = name.lower(), about.get("extra", "")
    if "prob" in extra or extra.startswith(("<", ">")):
        one, kind = replace(one, units="%"), ""  # The files name the variable's.
    else:
        one, kind = measure(one, name, about.get("units", ""))
    look = style(about["variable"], name, one.units, about.get("level", ""), extra)
    look = replace(look, others=SUGGESTED.get(look.cmap, ("viridis", "cividis")))
    painted = PAINTS.get(look.cmap)
    if painted and painted.names:
        look = replace(look, others=())
        # Some models have averages of the numbers on the edges of areas.
        one = replace(one, values=np.ma.round(one.values), units=look.cmap)
    elif painted and look.cmap in INSTEAD and one.units in painted.bounds:
        bounds = painted.bounds[one.units]
        middle = float(np.ma.median(one.values[::4, ::4]))
        if not bounds[0] <= middle <= bounds[-1]:
            look = replace(look, cmap=INSTEAD[look.cmap])
    return in_chosen_units(one, look, kind, units)


def spread(
    one: Layer, about: dict[str, str], units: dict[str, str] | None = None
) -> tuple[Layer, Style]:
    """Return how far the members of an ensemble are apart, and its style."""
    name = about.get("name") or about["variable"]
    if "special" in about:
        kind = SPECIALS[about["special"]].kind
    elif one.units == "K":
        # It is not a temperature: 1 K is 1 °C.
        one, kind = replace(one, units="°C"), "temperature"
    else:
        one, kind = measure(one, name.lower(), about.get("units", ""))
    wanted = (units or {}).get(kind)
    if wanted in UNITS.get(kind, {}):
        factor = UNITS[kind][wanted][0]  # Without the offset.
        one = replace(one, values=one.values * factor, units=wanted)
    # A few extreme places must not make all else pale.
    some = one.values[::4, ::4].compressed()
    most = float(np.percentile(some, 99.5)) if some.size else 0
    look = Style(
        "lapaz_r",
        limits=(0, most or float(one.values.max()) or 1),
        others=("devon_r", "cmo.amp", "viridis"),
        kind=kind,
        difference=True,
    )
    return replace(one, values=one.values.astype("float32")), look


def choices(look: Style) -> dict[str, tuple[float, float]]:
    """Return the units to choose from, as factor and offset from the first one."""
    found = UNITS.get(look.kind, {})
    if look.difference:
        return {unit: (factor, 0) for unit, (factor, _) in found.items()}
    return found


def change(
    new: Layer, old: Layer, about: dict[str, str], units: dict[str, str] | None = None
) -> tuple[Layer, Style]:
    """Return how much a field changed from one forecast to another, and its style."""
    one, look = prepare(new, about)
    before, _ = prepare(old, about)
    if one.values.shape != before.values.shape or not np.allclose(one.box, before.box):
        raise ValueError("The two forecasts have different grids.")
    return _subtract(one, before, look, about, units)


SAME_UNITS = ({"m", "gpm"}, {"m s-1", "m/s"}, {"%", "percent"})


def difference(
    model: Layer,
    reference: Layer,
    about: tuple[dict[str, str], dict[str, str]],
    units: dict[str, str] | None = None,
) -> tuple[Layer, Style]:
    """
    Return how much a model differs from a reference, and its style.

    It is on the grid of the reference, with the closest value of the model. *about*
    has the field of the model and that of the reference.
    """
    # Only the part that the model covers.
    reference = reference.crop(model.covered(reference.crs, reference.box))
    one, _ = prepare(model.at_cells_of(reference), about[0])
    base, look = prepare(reference, about[1])
    names = {one.units, base.units}
    if len(names) > 1 and not any(names <= same for same in SAME_UNITS):
        raise ValueError(
            f"The two models have different units, {one.units} and {base.units}, so "
            "there is no difference to show."
        )
    return _subtract(replace(one, units=base.units), base, look, about[1], units)


SMALLEST = {
    "temperature": 3,
    "speed": 3,
    "water": 2,
    "rate": 2,
    "snow": 2,
    "height": 100,
    "geopotential": 10,
    "visibility": 5,
    "pressure": 2,
    "dBZ": 30,
    "%": 10,
    "°": 45,
    "J kg-1": 200,
}
"""
The smallest range of a difference, by kind in its first unit, or by unit.

Without these, tiny differences would have the strongest colors.
"""
ROUND = (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10)


def range_of(values: np.ma.MaskedArray, kind: str, units: str) -> float:
    """Return the largest difference that still has its own color, as a round number."""
    every = max(1, int((values.size / 1e6) ** 0.5))
    away = np.abs(values[::every, ::every].compressed())
    # Rain or snow is in few places, and the zeros of all others say nothing about it.
    away = away[away > 1e-3 * away.max(initial=0)]
    # A few extreme places must not make all else pale.
    most = float(np.percentile(away, 99)) if away.size else 0.0
    factor = UNITS.get(kind, {}).get(units, (1, 0))[0]
    most = max(most, SMALLEST.get(kind, SMALLEST.get(units, 0)) * factor)
    if not most:
        return float(np.ma.abs(values).max()) or 1.0
    size = 10.0 ** math.floor(math.log10(most))
    # The last digits of a computed number must not lead to the next step.
    step = next(step for step in ROUND if step * size >= most * (1 - 1e-6))
    return float(f"{step * size:.6g}")


def _subtract(
    one: Layer,
    before: Layer,
    look: Style,
    about: dict[str, str],
    units: dict[str, str] | None,
) -> tuple[Layer, Style]:
    """Subtract two layers on the same grid, and choose the colors for that."""
    painted = PAINTS.get(look.cmap)
    if painted and painted.names:
        raise ValueError("These are categories, so there is no difference to show.")
    if one.units == "dBZ":
        # Nothing on the radar is -10 or -20 in the files, which is no difference.
        one, before = (
            replace(x, values=np.ma.maximum(x.values, 0)) for x in (one, before)
        )
    values = one.values - before.values
    if not values.count():
        raise ValueError("The two have no values at the same places.")
    if one.units == "°" and "direction" in about["variable"].lower():
        values = (values + 180) % 360 - 180  # From 350° to 10° is 20°.
    kind, wanted = look.kind, (units or {}).get(look.kind)
    name = one.units
    if wanted in UNITS.get(kind, {}):
        values, name = values * UNITS[kind][wanted][0], wanted  # Without the offset.
    # Blue for more rain, snow or moisture, but red for more of all else.
    wet = kind in ("water", "rate", "snow") or re.search(
        "humid|rain|snow|precip|dew|moist",
        f"{about['variable']} {about['name']}".lower(),
    )
    most = range_of(values, kind, name)
    # Both ends of others, such as vik, are so dark that they look the same.
    look = Style(
        "coolwarm_r" if wet else "coolwarm",
        limits=(-most, most),
        others=("RdBu" if wet else "RdBu_r", "BrBG", "PuOr"),
        kind=kind,
        difference=True,
    )
    return replace(one, values=values.astype("float32"), units=name), look


def in_chosen_units(
    one: Layer, look: Style, kind: str, units: dict[str, str] | None
) -> tuple[Layer, Style]:
    """Change a field and its style to the unit that the user has chosen."""
    look = replace(look, kind=kind)
    wanted = (units or {}).get(kind)
    if wanted in UNITS.get(kind, {}) and wanted != one.units:
        factor, offset = UNITS[kind][wanted]
        values = (one.values * factor + offset).astype("float32")
        one = replace(one, values=values, units=wanted)
        look = look.in_units(factor, offset)
    look = replace(look, hide_below=least(look.cmap).get(one.units, look.hide_below))
    return one, look


def least(cmap: str) -> dict[str, float]:
    """Return the least precipitation that is shown, for each unit."""
    if cmap not in ("nws.pcp", "nws.pcp_snow"):
        return {}
    # The first color is white, for less than what can be measured.
    return {units: bounds[1] for units, bounds in PAINTS[cmap].bounds.items()}


def limits(values: np.ma.MaskedArray, look: Style) -> tuple[float, float]:
    """Return the values for the first and the last color."""
    if look.limits:
        return look.limits
    step = max(1, int((values.size / 1e6) ** 0.5))
    values = values[::step, ::step]
    if look.hide_below is not None:
        values = np.ma.masked_less(values, look.hide_below)
    shown = values.compressed()
    if shown.size == 0:
        return 0.0, 1.0
    low, high = (float(value) for value in np.percentile(shown, [0.5, 99.5]))
    if look.centered:
        high = max(abs(low), abs(high))
        low = -high
    return (low, high) if low < high else (low - 0.5, high + 0.5)


def normalize(
    values: np.ma.MaskedArray,
    look: Style,
    cmap: str,
    units: str,
    vmin: float | None = None,
    vmax: float | None = None,
) -> Normalize:
    """
    Return which value gets which color.

    `coloring` in media/preview.js does the same for the interactive map.
    """
    paint = PAINTS.get(cmap.removesuffix("_r"))
    bounds = paint.bounds.get(units) if paint else None
    if bounds and not paint.smooth and vmin is None and vmax is None:
        return BoundaryNorm(bounds, color_map(cmap).N)
    low, high = (
        (bounds[0], bounds[-1]) if bounds and paint.smooth else limits(values, look)
    )
    low, high = low if vmin is None else vmin, high if vmax is None else vmax
    if low >= high:
        raise ValueError("The lowest color value must be below the highest.")
    return Normalize(low, high)


# ---------------------------------------------------------------------------
# Coastlines and borders
# ---------------------------------------------------------------------------

LINES = {
    "coast": (cfeature.COASTLINE, 0.7),
    "borders": (cfeature.BORDERS, 0.5),
    # Every border is there only once, and not again along the coast.
    "states": (
        cfeature.NaturalEarthFeature(
            "cultural", "admin_1_states_provinces_lines", "10m"
        ),
        0.3,
    ),
}


def detail(crs: Any, box: Box) -> float:
    """Return how much lines may be simplified on a map, in degrees.

    On a map of the world, every detail would be too much to send and to draw.
    """
    return 0.01 if (box[1] - box[0]) * kilometers(crs) > 15_000 else 0


@functools.cache
def shapes(name: str, simpler: float = 0) -> list[Any]:
    """Return lines of Natural Earth, which are downloaded the first time."""
    from shapely import simplify

    # The coarser ones do not fit the finer lines of counties and of land.
    for size in ("10m", "50m"):
        try:
            found = [s for s in LINES[name][0].with_scale(size).geometries() if s]
            return list(simplify(found, simpler)) if simpler else found
        except OSError as error:
            print(f"No {name} at {size}: {error}", file=sys.stderr)
    return []


def shapes_near(name: str, crs: Any, box: Box, counties: bool = False) -> list[Any]:
    """Return the lines in an area; projecting those of the whole world is slow.

    With *counties*, those of the United States come from the same source as the
    lines of the counties, so that they are in the same places.
    """
    from shapely.geometry import box as rectangle

    west, east, south, north = around(crs, box)
    near = []
    covered = None
    found = shapes(name, detail(crs, box))
    if counties:
        covered, own = united_states()
        found = [*found, own[name]]
    for i, shape in enumerate(found):
        a, b, c, d = shape.bounds[0], shape.bounds[2], shape.bounds[1], shape.bounds[3]
        if d < south or c > north:
            continue
        if west <= east:
            if b < west or a > east:
                continue
            shape = shape.intersection(rectangle(west, south, east, north))
        if covered is not None and i < len(found) - 1 and covered.intersects(shape):
            shape = shape.difference(covered)
        if not shape.is_empty:
            near.append(shape)
    return near


def project(shape: Any, crs: Any, box: Box) -> Any:
    """Return a shape near an area in its projection."""
    from shapely import GeometryCollection, segmentize, transform, union_all
    from shapely.affinity import translate
    from shapely.geometry import box as rectangle

    if crs == PLATE:
        return shape
    if isinstance(crs, ccrs.PlateCarree):
        # Only the middle is another one. Each side of the edge is moved for itself.
        middle = crs.proj4_params.get("pm", 0)
        area = rectangle(box[0], box[2], box[1], box[3])
        moved = (translate(shape, turn - middle) for turn in (-360, 0, 360))
        parts = [part.intersection(area) for part in moved if part.intersects(area)]
        return union_all(parts) if parts else GeometryCollection()
    west, east, _, _ = around(crs, box)
    if west <= east:
        # Far from the poles and the date line no line is cut, so its points are enough.
        # That is much faster than the way of Cartopy.
        def move(points: np.ndarray) -> np.ndarray:
            return crs.transform_points(PLATE, points[:, 0], points[:, 1])[:, :2]

        moved = transform(segmentize(shape, 0.25), move)
        if np.isfinite(moved.bounds).all():
            return moved
    return crs.project_geometry(shape, PLATE)


LAND_COLOR = "#e4e4e4"
"""Color of land without values; media/map.js has the same."""


@functools.cache
def _areas(name: str, simpler: float = 0) -> list[Any]:
    """Return the land or the lakes of Natural Earth, as valid polygons."""
    from shapely import get_parts, is_valid, make_valid, simplify

    for size in ("10m", "50m"):
        try:
            found = cfeature.NaturalEarthFeature("physical", name, size).geometries()
            parts = get_parts(list(found))
            if simpler:
                parts = simplify(parts, simpler)
            wrong = ~is_valid(parts)
            parts[wrong] = make_valid(parts[wrong])
            parts = get_parts(parts)
            return [part for part in parts if part.geom_type == "Polygon"]
        except OSError as error:
            print(f"No {name} at {size}: {error}", file=sys.stderr)
    return []


@functools.lru_cache(8)
def land(crs: Any, box: Box) -> dict[str, list[Any]]:
    """Return polygons of the land and the lakes in an area, in its projection."""
    from shapely import get_parts, make_valid
    from shapely.geometry import box as rectangle

    west, east, south, north = around(crs, box)
    near = rectangle(west, south, east, north) if west <= east else None
    frame = rectangle(box[0], box[2], box[1], box[3])
    result: dict[str, list[Any]] = {}
    for name in ("land", "lakes"):
        areas = result[name] = []
        for shape in _areas(name, detail(crs, box)):
            if shape.bounds[3] < south or shape.bounds[1] > north:
                continue
            if near is not None:
                shape = shape.intersection(near)
            if shape.is_empty:
                continue
            shape = project(shape, crs, box)
            for part in get_parts(make_valid(shape).intersection(frame)):
                if part.geom_type == "Polygon":
                    areas.append(part)
    return result


def land_rings(crs: Any, box: Box) -> dict[str, list[list[float]]]:
    """Return the land and the lakes as rings ``[x, y, x, y, …]`` for the page."""
    digits = 3 if _degrees(crs) else -1
    return {
        name: [
            np.round(np.asarray(ring.coords)[:, :2], digits).ravel().tolist()
            for area in areas
            for ring in (area.exterior, *area.interiors)
        ]
        for name, areas in land(crs, box).items()
    }


def _degrees(crs: Any) -> bool:
    return isinstance(crs, (ccrs.PlateCarree, ccrs.RotatedPole))


def kilometers(crs: Any) -> float:
    """Return the length of one unit of the projection, about."""
    return 111.2 if _degrees(crs) else 0.001


@functools.lru_cache(8)
def base_lines(
    crs: Any, box: Box, counties: bool = False
) -> dict[str, list[list[float]]]:
    """Return coastlines and borders as ``[x, y, x, y, …]`` for the page."""
    from shapely import get_parts, line_merge
    from shapely.geometry import box as rectangle

    x0, x1, y0, y1 = box
    frame = rectangle(x0, y0, x1, y1)
    digits = 3 if _degrees(crs) else -1
    result: dict[str, list[list[float]]] = {}
    for name in LINES:
        lines = result[name] = []
        for line in shapes_near(name, crs, box, counties):
            line = project(line, crs, box)
            line = line.intersection(frame)
            if line.geom_type == "MultiLineString":
                line = line_merge(line)
            for part in get_parts(line):
                if part.geom_type in ("LineString", "LinearRing"):
                    points = np.asarray(part.coords)[:, :2]
                    lines.append(np.round(points, digits).ravel().tolist())
    return result


@functools.cache
def _county_shapes() -> dict[str, list[Any]]:
    """Return the US counties of each state, which MetPy downloads the first time."""
    from cartopy.io.shapereader import Reader
    from metpy.cbook import get_test_data

    # About 5 MB, with details smaller than a cell of the finest models. The
    # finest scale is 18 MB and takes half a minute to prepare.
    name = "us_counties_5m"
    for end in ("cpg", "dbf", "prj", "shx"):
        get_test_data(f"{name}.{end}", as_file_obj=False)
    states: dict[str, list[Any]] = {}
    for county in Reader(get_test_data(f"{name}.shp", as_file_obj=False)).records():
        states.setdefault(county.attributes["STATEFP"], []).append(county.geometry)
    return states


@functools.cache
def _county_borders() -> dict[str, np.ndarray]:
    """Return the lines of US counties: all of them, those of states, and the edge.

    Neighbors have exactly the same points, so counting the pieces between two points is
    enough, and much faster than joining the areas.
    """
    from shapely import get_coordinates, get_parts, get_rings, line_merge, linestrings
    from shapely.geometry import MultiLineString

    pieces, owners = [], []
    for number, counties in enumerate(_county_shapes().values()):
        rings = get_rings(get_parts(counties))
        points, ring = get_coordinates(rings, return_index=True)
        same = ring[1:] == ring[:-1]
        ends = np.stack([points[:-1][same], points[1:][same]], axis=1)
        pieces.append(ends)
        owners.append(np.full(len(ends), number))
    ends, owner = np.concatenate(pieces), np.concatenate(owners)
    # The same piece has the opposite direction in the other county.
    turned = (ends[:, 0, 0] > ends[:, 1, 0]) | (
        (ends[:, 0, 0] == ends[:, 1, 0]) & (ends[:, 0, 1] > ends[:, 1, 1])
    )
    ends[turned] = ends[turned][:, ::-1]
    unique, which, count = np.unique(
        ends.reshape(-1, 4), axis=0, return_inverse=True, return_counts=True
    )
    which = which.ravel()
    lowest, highest = np.full(len(unique), len(owner)), np.zeros(len(unique), int)
    np.minimum.at(lowest, which, owner)
    np.maximum.at(highest, which, owner)

    def lines(chosen: np.ndarray) -> np.ndarray:
        if not chosen.any():
            return np.array([], dtype=object)
        parts = linestrings(unique[chosen].reshape(-1, 2, 2))
        return get_parts(line_merge(MultiLineString(list(parts))))

    return {
        "counties": lines(count > 0),
        "states": lines(lowest != highest),
        "edge": lines(count == 1),
    }


@functools.cache
def united_states() -> tuple[Any, dict[str, Any]]:
    """Return the area of the United States, and its lines made from the counties.

    The area is a little larger, to cover the lines of Natural Earth, which are up to
    about 2 km away from these.
    """
    from shapely import coverage_union_all, line_merge, prepare, simplify, union_all
    from shapely.geometry import MultiLineString

    found = _county_borders()
    edge = MultiLineString(list(found["edge"]))
    counties = [shape for state in _county_shapes().values() for shape in state]
    area = simplify(coverage_union_all(counties), 0.003).buffer(0.02, quad_segs=2)
    prepare(area)
    # The edge is a coast where no other country is near.
    borders = [line for line in shapes("borders") if area.intersects(line)]
    near = union_all(borders).intersection(area).buffer(0.03, quad_segs=2)
    lines = {
        "coast": edge.difference(near),
        "borders": edge.intersection(near),
        "states": MultiLineString(list(found["states"])),
    }
    return area, {
        name: line_merge(line) if line.geom_type == "MultiLineString" else line
        for name, line in lines.items()
    }


def counties_near(crs: Any, box: Box) -> list[Any]:
    """Return the borders of US counties in an area, in degrees."""
    from shapely import bounds

    west, east, south, north = around(crs, box)
    try:
        lines = _county_borders()["counties"]
    except (OSError, ValueError) as error:
        raise ValueError(f"The county lines could not be downloaded: {error}") from None
    a, b, c, d = bounds(lines).T
    near = (d >= south) & (b <= north)
    if west <= east:
        near &= (c >= west) & (a <= east)
    return list(lines[near])


@functools.lru_cache(8)
def county_lines(crs: Any, box: Box) -> list[list[float]]:
    """Return borders of US counties as ``[x, y, x, y, …]`` for the page."""
    from shapely import get_parts, line_merge
    from shapely.geometry import MultiLineString
    from shapely.geometry import box as rectangle

    near = counties_near(crs, box)
    if not near:
        return []
    lines = project(line_merge(MultiLineString(near)), crs, box)
    digits = 3 if _degrees(crs) else -1
    return [
        np.round(np.asarray(part.coords)[:, :2], digits).ravel().tolist()
        for part in get_parts(
            lines.intersection(rectangle(box[0], box[2], box[1], box[3]))
        )
        if part.geom_type == "LineString"
    ]


def around(crs: Any, box: Box) -> tuple[float, float, float, float]:
    """Return west, east, south and north of an area; west > east if unsure."""
    x, y = np.meshgrid(np.linspace(*box[:2], 40), np.linspace(*box[2:], 40))
    place = PLATE.transform_points(crs, x, y)
    lon, lat = place[..., 0], place[..., 1]
    good = np.isfinite(lon) & np.isfinite(lat)
    if not good.any():
        return 1, 0, -90, 90
    lon, lat = lon[good], lat[good]
    south, north = lat.min() - 2, lat.max() + 2
    if np.ptp(lon) > 300 or north > 88 or south < -88:
        return 1, 0, south, north
    return lon.min() - 3, lon.max() + 3, south, north


# ---------------------------------------------------------------------------
# Contours
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Contour:
    """A kind of contour lines."""

    label: str
    units: str
    every: float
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
    kind: str, source: Layer, crs: Any, box: Box
) -> tuple[np.ndarray, np.ndarray, np.ma.MaskedArray, np.ndarray]:
    """Return x, y, smoothed values and levels for contours on another map."""
    look = CONTOURS[kind]
    width, height = box[1] - box[0], box[3] - box[2]
    cell = max(width, height) / (1000 if look.fine else 600)
    x = centers(box[0], box[1], max(2, round(width / cell)))
    y = centers(box[2], box[3], max(2, round(height / cell)))
    values = source.sample(*np.meshgrid(x, y), crs)
    scale = {"Pa": 0.01, "hPa": 1, "gpm": 0.1, "m": 0.1}.get(source.units)
    if source.units in ("m2 s-2", "m2 s-2"):
        scale = 0.1 / 9.80665
    if scale is None:
        raise ValueError(f"{look.label} has unknown units {source.units!r}.")
    if look.units == "m":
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


def contour_lines(kind: str, source: Layer, crs: Any, box: Box) -> dict[str, Any]:
    """Return contour lines for the interactive map."""
    x, y, values, levels = contour_grid(kind, source, crs, box)
    maker = contour_generator(x, y, values)
    digits = 3 if _degrees(crs) else -1
    look = CONTOURS[kind]
    return {
        "label": look.label,
        "color": look.color,
        "dashed": look.dashed,
        "width": 0.8 if look.fine else 1.2,
        "lines": [
            {"level": float(level), "points": np.round(line, digits).ravel().tolist()}
            for level in levels
            for line in maker.lines(float(level))
            # Rings around single hills would only be dots.
            if not look.fine or np.ptp(line, axis=0).max() > 4 * (x[1] - x[0])
        ],
    }


def pretty(units: str) -> str:
    """Write units as people do, such as m s$^{-1}$, for Matplotlib."""
    return re.sub(r"-(\d)", r"$^{-\1}$", units)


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


def _draw_centers(ax: Any, centers: list[dict[str, Any]], box: Box, dots: float) -> int:
    """Write H and L with the pressure below, and return how many there are."""
    width, height = (box[1] - box[0]), (box[3] - box[2])
    taken: list[tuple[float, float]] = []
    for center in centers:
        across = (center["x"] - box[0]) / width
        up = (center["y"] - box[2]) / height
        if not (0.015 < across < 0.985 and 0.03 < up < 0.985):
            continue
        spot = across * dots, up * dots * height / width
        if any(abs(spot[0] - a) < 26 and abs(spot[1] - b) < 28 for a, b in taken):
            continue
        taken.append(spot)
        for text, size, down in (
            (center["kind"], 17, 0),
            (str(center["value"]), 8, 13),
        ):
            ax.annotate(
                text,
                (center["x"], center["y"]),
                (0, -down),
                textcoords="offset points",
                ha="center",
                va="center",
                fontsize=size,
                fontweight="bold",
                color=CENTER_COLORS[center["kind"]],
                path_effects=[withStroke(linewidth=2.5, foreground="white")],
                zorder=6,
            )
    return len(taken)


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


def interactive(one: Layer, look: Style) -> dict[str, Any]:
    """Return the values themselves, for a map that is drawn by the page."""
    step = int(np.ceil((one.values.size / 7e6) ** 0.5))
    values = one.values[::step, ::step]
    # A map without any value has no range either, and NaN is not valid JSON.
    some = values.compressed() if values.count() else np.zeros(1)
    low, high = float(some.min()), float(some.max())
    scale = (high - low) / 65534 or 1.0
    codes = np.ma.round((values.astype("float64") - low) / scale).filled(65535)
    # Latitude and longitude of some places, as points on a sphere, which can
    # be interpolated also at the poles and the date line.
    x = np.linspace(*one.box[:2], 129)
    y = np.linspace(*one.box[2:], 129)
    place = np.radians(PLATE.transform_points(one.crs, *np.meshgrid(x, y)))
    lon, lat = place[..., 0], place[..., 1]
    sphere = np.stack(
        [np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], axis=-1
    )
    first, last = limits(one.values, look)
    return {
        "key": one.key,
        "box": one.box,
        # Cells without values can be outside of the model.
        "regridded": one.regridded,
        "rows": values.shape[0],
        "columns": values.shape[1],
        "low": low,
        "scale": scale,
        "values": base64.b64encode(codes.astype("<u2").tobytes()).decode(),
        "sphere": base64.b64encode(sphere.astype("<f4").tobytes()).decode(),
        "units": one.units,
        "cmap": look.cmap,
        "vmin": first,
        "vmax": last,
        # Its range means nothing for other times, such as that of no difference.
        "flat": low == high,
        "hideBelow": look.hide_below,
        "least": least(look.cmap),
        "showsLand": look.shows_land,
        "kind": look.kind,
        "choices": choices(look),
        "suggested": look.others,
    }


@dataclass(frozen=True)
class Track:
    """The best track of a storm for a figure."""

    name: str
    #: Longitude, latitude and the color of the strength.
    points: list[tuple[float, float, str]]
    #: Where the storm was at the time of the forecast.
    now: tuple[float, float] | None
    #: The number of the storm in IBTrACS, and the year.
    id: str = ""
    year: int = 0


def track_on(crs: Any, box: Box, lon: Any, lat: Any) -> tuple[np.ndarray, np.ndarray]:
    """Return the places of a track on a map; NaN if the map cannot show them."""
    placed = crs.transform_points(PLATE, np.asarray(lon, float), np.asarray(lat, float))
    x, y = placed[:, 0], placed[:, 1]
    if _degrees(crs):
        x = box[0] + (x - box[0]) % 360
    lost = ~(np.isfinite(x) & np.isfinite(y))
    return np.where(lost, np.nan, x), np.where(lost, np.nan, y)


def region(
    crs: Any, box: Box, limits: tuple[float, float, float, float]
) -> tuple[float, float, float, float] | None:
    """Return west, south, east and north of a map within limits, or None."""
    x, y = np.meshgrid(np.linspace(*box[:2], 41), np.linspace(*box[2:], 41))
    place = PLATE.transform_points(crs, x, y)
    lon, lat = place[..., 0].ravel(), place[..., 1].ravel()
    good = np.isfinite(lon) & np.isfinite(lat)
    if not good.any():
        return None
    lon, lat = (lon[good] + 180) % 360 - 180, lat[good]
    west, south, east, north = limits
    # A map with the date line has both ends of the longitudes.
    edges = (lon.min(), lat.min(), lon.max(), lat.max())
    if edges[0] >= east or edges[2] <= west or edges[1] >= north or edges[3] <= south:
        return None
    return (
        round(float(max(edges[0], west)), 2),
        round(float(max(edges[1], south)), 2),
        round(float(min(edges[2], east)), 2),
        round(float(min(edges[3], north)), 2),
    )


def lines_on(crs: Any, box: Box, rings: list[np.ndarray]) -> list[np.ndarray]:
    """Return lines in degrees on a map, without those outside of it."""
    found = []
    for ring in rings:
        x, y = track_on(crs, box, ring[:, 0], ring[:, 1])
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            continue
        if x.max() < box[0] or x.min() > box[1] or y.max() < box[2] or y.min() > box[3]:
            continue
        if np.ptp(x) > (box[1] - box[0]) / 2 and _degrees(crs):
            continue  # Over the edge of a map of the world.
        found.append(np.column_stack([x, y]))
    return found


def line_around(
    crs: Any, box: Box, groups: list[list[np.ndarray]], lat: float, lon: float
) -> int | None:
    """Return the first group with a line around a place or within 10 km of it."""
    x, y = (float(part[0]) for part in track_on(crs, box, [lon], [lat]))
    reach = 10 / kilometers(crs)
    for i, group in enumerate(groups):
        for line in group:
            inside = MplPath(line).contains_point((x, y)) if len(line) > 2 else False
            if inside or np.hypot(*(line - (x, y)).T).min() < reach:
                return i
    return None


FIRE_COLOR = "#b00000"


def outline_lines(found: list[dict], crs: Any) -> dict[str, Any]:
    """Return the outlines of wildfires for the interactive map, like contours."""
    digits = 4 if _degrees(crs) else -1
    return {
        "label": "Wildfire outlines",
        "color": FIRE_COLOR,
        "dashed": False,
        "halo": True,
        "width": 1.8,
        "lines": [
            {
                "level": fire["name"],
                "dashed": fire["later"],
                "points": np.round(line, digits).ravel().tolist(),
            }
            for fire in found
            for line in fire["lines"]
        ],
    }


def _draw_fires(ax: Any, found: list[dict], box: Box) -> str:
    """Draw the outlines of wildfires, and return what they are for the notes."""
    seen = set()
    for fire in found:
        for line in fire["lines"]:
            x, y = line.T
            if x.max() < box[0] or x.min() > box[1]:
                continue
            if y.max() < box[2] or y.min() > box[3]:
                continue
            seen.add(fire["later"])
            ax.plot(
                *(x, y),
                color=FIRE_COLOR,
                linewidth=1,
                linestyle=(0, (4, 2)) if fire["later"] else "-",
                path_effects=[withStroke(linewidth=2.2, foreground="white")],
                zorder=6,
            )
    if not seen:
        return ""
    late = "; dashed: from a later time" if True in seen else ""
    return f"Wildfire outlines: NIFC{late}"


def _draw_track(ax: Any, track: Track, one: Layer, box: Box) -> bool:
    """Draw a best track, and tell whether it crosses the map."""
    lon, lat, colors = zip(*track.points, strict=True)
    x, y = track_on(one.crs, one.box, lon, lat)
    inside = (x >= box[0]) & (x <= box[1]) & (y >= box[2]) & (y <= box[3])
    if not inside.any():
        return False
    # A line across the whole map means that the track left on the other side.
    jumps = np.flatnonzero(np.abs(np.diff(x)) > (one.box[1] - one.box[0]) / 2) + 1
    ax.plot(
        np.insert(x, jumps, np.nan),
        np.insert(y, jumps, np.nan),
        color="#1a1a1a",
        linewidth=1.6,
        path_effects=[withStroke(linewidth=3.2, foreground="white")],
        zorder=7,
    )
    ax.scatter(
        *(x[inside], y[inside]),
        s=13,
        c=[color for color, seen in zip(colors, inside, strict=True) if seen],
        edgecolors="#1a1a1a",
        linewidths=0.6,
        zorder=8,
    )
    if track.now:
        here = track_on(one.crs, one.box, [track.now[0]], [track.now[1]])
        ax.scatter(
            *here,
            s=110,
            facecolors="none",
            edgecolors="white",
            linewidths=3.4,
            zorder=9,
        )
        ax.scatter(
            *here,
            s=110,
            facecolors="none",
            edgecolors="black",
            linewidths=1.6,
            zorder=9,
        )
    seen = {color for color, shown in zip(colors, inside, strict=True) if shown}
    # Several names have the gray of what is not a tropical cyclone.
    kinds = {color: "Other" for _, color in CATEGORIES.values() if color in seen}
    kinds |= {
        color: name
        for number, (name, color) in CATEGORIES.items()
        if color in seen and number > -3
    }
    legend = ax.legend(
        handles=[
            Patch(facecolor=color, edgecolor="#1a1a1a", linewidth=0.5, label=name)
            for color, name in kinds.items()
        ],
        title=f"Best track of {track.name}",
        loc="upper right",
        fontsize=6.5,
        title_fontsize=7,
        handlelength=1,
        handleheight=1,
        framealpha=0.85,
    )
    legend.set_zorder(10)
    return True


@dataclass(frozen=True)
class Barbs:
    """Wind barbs to draw on a figure."""

    u: Layer
    v: Layer
    level: str
    density: int = 3
    """From 1, for few barbs, to 5."""
    opacity: float = 0.8


@dataclass(frozen=True)
class Behind:
    """The layers of the other run of a difference, which are faint."""

    run: str
    contours: dict[str, Layer]
    wind: Barbs | None = None


FAINT_LINES = 0.55
"""The opacity of the contours of the other run."""
FAINT_BARBS = 0.4
"""The opacity of its wind barbs, as a part of that of the others."""

BARB_SPACING = (0.62, 0.46, 0.34, 0.27, 0.22)
"""Inches between wind barbs, for each density."""


@dataclass(frozen=True)
class Night:
    """The time for which the night is shaded, in UTC."""

    time: datetime
    opacity: float


def _draw_night(ax: Any, night: Night, part: Layer, box: Box) -> bool:
    """Shade where it is night. Return False if it is day on the whole map."""
    columns, rows = 400, 400
    x, y = np.meshgrid(centers(*box[:2], columns), centers(*box[2:], rows))
    place = PLATE.transform_points(part.crs, x, y)
    with np.errstate(invalid="ignore"):
        heights = sun.height(night.time, place[..., 1], place[..., 0])
    dark = sun.darkness(heights)
    if part.regridded:
        # Not where the model has no data.
        height, width = part.values.shape
        row, column = np.indices(dark.shape)
        empty = np.ma.getmaskarray(part.values)
        dark[empty[row * height // rows, column * width // columns]] = 0
    if not dark.any():
        return False
    shade = np.empty((rows, columns, 4))
    shade[..., :3] = sun.COLOR
    shade[..., 3] = dark * min(max(night.opacity, 0), 1)
    ax.imshow(shade, origin="lower", extent=box, zorder=0.5)
    lines = ax.contour(
        *(x, y, np.ma.masked_invalid(heights)),
        *([sun.SUNSET],),
        colors=[sun.COLOR],
        linewidths=1,
        linestyles="-",
    )
    lines.set_path_effects([withStroke(linewidth=2, foreground="#ffffffb0")])
    return True


def _draw_barbs(
    ax: Any, wind: Barbs, one: Layer, box: Box, width: float, faint: bool = False
) -> None:
    """Draw wind barbs, with the same distance on paper for every area."""
    spacing = BARB_SPACING[min(max(wind.density, 1), 5) - 1]
    # Not closer than the points of the model, which would repeat them.
    cell = wind.u.cell * kilometers(wind.u.crs) / kilometers(one.crs)
    step = max(spacing * (box[1] - box[0]) / width, cell)
    columns, rows = (max(1, int((box[i + 1] - box[i]) / step)) for i in (0, 2))
    x, y = np.meshgrid(centers(*box[:2], columns), centers(*box[2:], rows))
    u, v, lat = wind_at(wind.u, wind.v, x, y, one.crs)
    good = np.isfinite(u) & np.isfinite(v)
    ax.barbs(
        *(x[good], y[good], u[good], v[good]),
        length=min(5.5, 3.2 + spacing * 7),
        linewidth=0.5,
        color="#000000",
        alpha=min(max(wind.opacity, 0.05), 1) * (FAINT_BARBS if faint else 1),
        flip_barb=lat[good] < 0,
        sizes={"emptybarb": 0.08},
        zorder=3.9 if faint else 4,
        path_effects=[] if faint else [withStroke(linewidth=1.3, foreground="#ffffff")],
    )


@dataclass(frozen=True)
class Cities:
    """Names of cities to write on a figure."""

    places: Any
    """The table of `cities.on_map`."""
    density: int = 3
    """From 1, for few names, to 5."""
    opacity: float = 0.9


CITY_SPACE = (26, 14, 7, 3, 1)
"""Points around the name of a city, for each density."""


def choose_cities(
    cities: Cities, crs: Any, box: Box, width: float
) -> list[tuple[str, float, float]]:
    """Return the names that have enough space, the largest first, with x and y."""
    from cities import least

    density = min(max(cities.density, 1), 5)
    across = (box[1] - box[0]) * kilometers(crs)
    space = CITY_SPACE[density - 1]
    dots = width * 72 / (box[1] - box[0])  # Points for each unit of the projection.
    high = (box[3] - box[2]) * dots
    taken: list[tuple[float, float, float, float]] = []
    chosen: list[tuple[str, float, float]] = []
    for name, x, y, people in cities.places.iter_rows():
        if people < least(across, density) or len(taken) > 400:
            break
        left, down = (x - box[0]) * dots, (y - box[2]) * dots
        long = 7 + 4.4 * len(name)
        if left < 3 or left + long > width * 72 or not 5 < down < high - 5:
            continue
        place = (left - 3, left + long, down - 5, down + 5)
        if any(
            place[0] < b + space
            and place[1] > a - space
            and place[2] < d + space
            and place[3] > c - space
            for a, b, c, d in taken
        ):
            continue
        taken.append(place)
        chosen.append((name, x, y))
    return chosen


def _draw_cities(ax: Any, cities: Cities, one: Layer, box: Box, width: float) -> int:
    """Write the names of cities, and return how many there are."""
    chosen = choose_cities(cities, one.crs, box, width)
    for name, x, y in chosen:
        ax.annotate(
            name,
            (x, y),
            (4, 0),
            textcoords="offset points",
            va="center_baseline",
            fontsize=7.5,
            color="black",
            alpha=min(max(cities.opacity, 0.05), 1),
            path_effects=[withStroke(linewidth=1.8, foreground="white")],
            zorder=5,
        )
    if chosen:
        ax.scatter(
            *zip(*((x, y) for _, x, y in chosen), strict=True),
            s=7,
            c="black",
            edgecolors="white",
            linewidths=0.6,
            alpha=min(max(cities.opacity, 0.05), 1),
            zorder=5,
        )
    return len(chosen)


def color_bar(
    ax: Any,
    image: Any,
    part: Layer,
    look: Style,
    size: tuple[float, float],
    down: float = 0.21,
) -> float:
    """
    Draw a small color bar below the left of the map; return its width in inches.

    It ends *down* inches below the map.
    """
    width, height = size
    norm = image.norm
    low, high = norm.vmin, norm.vmax
    shown = part.values.compressed()
    below = shown.size and shown.min() < low and look.hide_below is None
    above = shown.size and shown.max() > high
    extend = {(0, 0): "neither", (1, 0): "min", (0, 1): "max", (1, 1): "both"}
    long = min(3.8, max(0.9 * width, 2.2))
    bar = ax.figure.colorbar(
        image,
        cax=ax.inset_axes((0.1 / width, -down / height, long / width, 0.11 / height)),
        orientation="horizontal",
        extend=extend[bool(below), bool(above)],
    )
    units = pretty(part.units)
    if isinstance(norm, BoundaryNorm):
        steps = [float(b) for b in norm.boundaries]
        # Every second number, if there is no space for all of them.
        every = int(np.ceil(len(steps) / (long * 3.2)))
        bar.set_ticks(steps[::every], labels=[f"{b:g}" for b in steps[::every]])
        bar.minorticks_off()
    elif low == 0 and high == 360:
        bar.set_ticks([0, 90, 180, 270, 360], labels=["N", "E", "S", "W", "N"])
        units = "Wind from"
    else:
        bar.locator = MaxNLocator(6)
        bar.update_ticks()
    bar.ax.tick_params(labelsize=7.5, length=2, pad=1.5, width=0.5)
    bar.outline.set_linewidth(0.5)
    bar.set_label(units, fontsize=8, labelpad=1)
    return long + 0.1


def _legend(
    ax: Any,
    values: np.ma.MaskedArray,
    norm: Any,
    cmap: Any,
    names: list[str],
    size: tuple[float, float],
) -> None:
    """Draw a legend below the map, with the categories that are on the map."""
    width, height = size
    numbers = np.unique(values.compressed()).astype(int)
    items = [
        Patch(
            facecolor=cmap(norm(n)),
            edgecolor="#1a1a1a",
            linewidth=0.4,
            label=names[n - 1],
        )
        for n in numbers
        if 1 <= n <= len(names)
    ]
    if not items:
        ax.annotate(
            "Nowhere on this map",
            (0, 0),
            (0, -6),
            xycoords="axes fraction",
            textcoords="offset points",
            va="top",
            fontsize=8,
        )
        return
    look = {
        "handles": items,
        "loc": "upper left",
        "bbox_to_anchor": (0, -0.08 / height, 1, 0),
        "frameon": False,
        "fontsize": 8,
        "borderpad": 0,
        "borderaxespad": 0,
        "handlelength": 1.3,
        "handleheight": 0.9,
        "columnspacing": 1.5,
    }
    # As many columns as fit, spread over the whole width of the map.
    for columns in range(min(len(items), 7), 0, -1):
        legend = ax.legend(ncols=columns, **look)
        if legend.get_window_extent().width <= width * ax.figure.dpi:
            break
    if len(items) > columns > 1:
        ax.legend(ncols=columns, mode="expand", **look)


def figure(
    one: Layer,
    look: Style,
    title: str,
    *,
    box: Box | None = None,
    overlays: dict[str, Layer] | None = None,
    wind: Barbs | None = None,
    behind: Behind | None = None,
    track: Track | None = None,
    counties: bool = False,
    fires: list[dict] | None = None,
    cities: Cities | None = None,
    night: Night | None = None,
    cmap: str | None = None,
    vmin: float | None = None,
    vmax: float | None = None,
    file_format: str = "png",
    dpi: int = 170,
) -> dict[str, Any]:
    """Return a finished figure, and where the map is in it."""
    if box:
        x0, x1 = (float(np.clip(x, *one.box[:2])) for x in sorted(box[:2]))
        y0, y1 = (float(np.clip(y, *one.box[2:])) for y in sorted(box[2:]))
        if min(x1 - x0, y1 - y0) < 3 * one.cell:
            raise ValueError(
                "That area is too small for this model. Draw a larger box."
            )
        box = (x0, x1, y0, y1)
    else:
        box = one.box
    part = one.crop(box)
    values = part.values
    colors = cmap or look.cmap
    norm = normalize(values, look, colors, one.units, vmin, vmax)
    painted = PAINTS.get(colors.removesuffix("_r"))
    names = painted.names if painted and isinstance(norm, BoundaryNorm) else []
    if look.hide_below is not None:
        values = np.ma.masked_less(values, look.hide_below)

    aspect = (box[1] - box[0]) / (box[3] - box[2])
    height = min(8.7 / aspect, 8.0)
    width = height * aspect
    # More than enough space below the map; what is not used is cut off.
    size = (width + 2, height + 4)
    fig = Figure(figsize=size, facecolor="white")
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes(
        (1 / size[0], 3.2 / size[1], width / size[0], height / size[1]),
        projection=one.crs,
    )
    ax.set_facecolor("#f4f4f4" if look.hide_below is None else "white")
    image = ax.imshow(
        values,
        origin="lower",
        extent=part.box,
        cmap=color_map(colors),
        norm=norm,
        # The number between two categories is another category.
        interpolation="nearest" if names else "antialiased",
    )
    ax.set_xlim(box[:2])
    ax.set_ylim(box[2:])

    across = (box[1] - box[0]) * kilometers(one.crs)
    small, wide = across < 1800, across > 15_000
    for name, (_, thickness) in LINES.items():
        if wide and name == "states":
            continue  # They would hide the colors.
        ax.add_geometries(
            shapes_near(name, one.crs, box, counties and not wide),
            crs=PLATE,
            edgecolor="#1a1a1a",
            facecolor="none",
            linewidth=thickness * (1.4 if small else 0.6 if wide else 1),
        )

    if counties and not wide:
        ax.add_geometries(
            counties_near(one.crs, box),
            crs=PLATE,
            edgecolor="#1a1a1a",
            facecolor="none",
            linewidth=0.3 if small else 0.12,
            alpha=0.75,
        )

    if look.shows_land:
        areas = land(one.crs, box)
        for name, color in (("land", LAND_COLOR), ("lakes", "white")):
            ax.add_geometries(
                areas[name],
                crs=one.crs,
                facecolor=color,
                edgecolor="none",
                zorder=-1,  # Below the values.
            )

    notes = []
    if night and _draw_night(ax, night, part, box):
        notes.append("Shaded: night at the valid time")
    for kind, source in (behind.contours if behind else {}).items():
        # Without numbers, which would hide those of the other lines.
        x, y, z, levels = contour_grid(kind, source, one.crs, box)
        if len(levels):
            ax.contour(
                *(x, y, z),
                levels,
                colors=CONTOURS[kind].color,
                linewidths=0.6,
                linestyles=[(0, (3, 3))],
                alpha=FAINT_LINES,
            )
    for kind, source in (overlays or {}).items():
        if kind == "centers":
            # Those of the whole map, so that a part of it shows the same ones.
            centers = pressure_centers(source, one.crs, one.box)
            _draw_centers(ax, centers, box, width * 72)
            notes.append("H, L: sea level pressure in hPa")
            continue
        kind_of = CONTOURS[kind]
        x, y, z, levels = contour_grid(kind, source, one.crs, box)
        if not len(levels):
            continue
        dash = "--" if kind_of.dashed else "-"
        thin = 0.4 if kind_of.fine else 0.8
        lines = ax.contour(
            *(x, y, z), levels, colors=kind_of.color, linewidths=thin, linestyles=dash
        )
        labels = ax.clabel(lines, fmt="%g", fontsize=7, inline_spacing=3)
        for label in labels:
            label.set_clip_on(True)
            label.set_path_effects([withStroke(linewidth=2, foreground="#ffffffd0")])
        every = f" every {levels[1] - levels[0]:g}" if len(levels) > 1 else ""
        look_text = "dashed" if kind_of.dashed else "solid"
        notes.append(f"{kind_of.label}{every} {kind_of.units} ({look_text})")

    text = ax.set_title(title, loc="left", fontsize=10)
    extent = text.get_window_extent()
    # Above the title if there is no space beside it.
    beside = extent.width * 72 / fig.dpi + badge.width() + 12 < width * 72
    up = 7 if beside else 12 + extent.height * 72 / fig.dpi
    badge.add(ax, (1, 1), up)
    if names:
        notes.clear()  # The numbers on the lines have to do; the legend needs the space.
    if wind:
        _draw_barbs(ax, wind, one, box, width)
        notes.append(f"Wind barbs: {wind.level}, full barb 10 kt")
    if behind and behind.wind:
        _draw_barbs(ax, behind.wind, one, box, width, faint=True)
    if behind and (behind.contours or behind.wind):
        what = [
            *(["dashed contours"] if behind.contours else []),
            *(["barbs"] if behind.wind else []),
        ]
        notes.append(f"Faint {' and '.join(what)}: run {behind.run}")
    if cities and _draw_cities(ax, cities, one, box, width):
        notes.append("City names: GeoNames (CC BY 4.0)")
    if fires and (note := _draw_fires(ax, fires, box)):
        notes.append(note)
    if track and _draw_track(ax, track, one, box):
        where = "; the circle is its place at the valid time" if track.now else ""
        notes.append(f"Best track: IBTrACS{where}")
    if names:
        _legend(ax, values, norm, color_map(colors), names, (width, height))
        used = 0.0
        below = -20  # Under the words that no category is on the map.
        if legend := ax.get_legend():
            edge = legend.get_window_extent().y0 - ax.get_window_extent().y0
            below = edge * 72 / fig.dpi - 4
    else:
        below = -44
        used = color_bar(ax, image, part, look, (width, height))
    # Next to the color bar, or below it if there is not enough space. The top right
    # corner is only for the sign.
    beside = bool(used) and width - used > 3
    for i, note in enumerate(notes):
        ax.annotate(
            note,
            (1 if beside else 0, 0),
            (0, (-6 if beside else below) - 10 * i),
            xycoords="axes fraction",
            textcoords="offset points",
            ha="right" if beside else "left",
            va="top",
            fontsize=7.5,
        )

    canvas.draw()
    edges = fig.get_tightbbox().padded(0.08)
    place = ax.get_window_extent()
    place = Bbox(place.get_points() / fig.dpi)
    file = io.BytesIO()
    fig.savefig(file, format=file_format, dpi=dpi, bbox_inches=edges)
    return {
        "image": base64.b64encode(file.getvalue()).decode(),
        "title": title,
        "cmap": look.cmap,
        # Without them, the colors have their own steps.
        "limits": None
        if isinstance(norm, BoundaryNorm)
        else [float(norm.vmin), float(norm.vmax)],
        "units": one.units,
        "kind": look.kind,
        "choices": choices(look),
        "suggested": look.others,
        "key": one.key,
        "box": box,
        "whole": box == one.box,
        # Edges of the map as parts of the image, from its top left corner.
        "frame": [
            (place.x0 - edges.x0) / edges.width,
            (place.x1 - edges.x0) / edges.width,
            (edges.y1 - place.y1) / edges.height,
            (edges.y1 - place.y0) / edges.height,
        ],
    }
