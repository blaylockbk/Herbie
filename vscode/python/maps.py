"""
Put fields on maps: as finished figures, and as data for the interactive map.

Every field is first turned into a :class:`Layer`. Those, and the units and colors for
each variable, are from Herbie, where ``H.plot()`` uses them too.
"""

from __future__ import annotations

import base64
import functools
import io
import math
import re
import sys
from dataclasses import dataclass, replace
from datetime import datetime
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

from herbie.v2 import _styles
from herbie.v2._layers import (  # noqa: F401  Others take them from here.
    CENTER_COLORS,
    CONTOURS,
    KNOTS,
    NO_RADAR,
    PLATE,
    READ_KEYS,
    Box,
    Layer,
    _degrees,
    _from_axes,
    average,
    centers,
    contour_grid,
    in_order,
    kilometers,
    middle_of,
    layer,
    north_angle,
    north_at,
    pressure_centers,
    projection,
    smooth,
    wind_at,
    wind_direction,
    wind_speed,
)
from herbie.v2._styles import (  # noqa: F401
    RADAR,
    SATELLITE,
    SUGGESTED,
    UNITS,
    Paint,
    Style,
    in_chosen_units,
    least,
    limits,
    measure,
    pretty,
)

# ---------------------------------------------------------------------------
# Wind
# ---------------------------------------------------------------------------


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
# Colors
# ---------------------------------------------------------------------------

DIVERGING = [
    *("vik", "roma", "broc", "cork", "bam", "lisbon", "tofino", "berlin"),
    *("vanimo", "managua"),
]


def _special_paints() -> dict[str, Paint]:
    """Return the same as `PAINTS` of Herbie for the specialized plots."""
    result = {}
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


PAINTS = _styles.PAINTS | _special_paints()


def color_map(name: str) -> Any:
    """Return a color map of Herbie Paint, or of one of the packages in `color_maps`."""
    plain = name.removesuffix("_r")
    if not plain.startswith("special."):
        return _styles.color_map(name)
    palette = SPECIALS[plain.removeprefix("special.")].palette()
    found = LinearSegmentedColormap.from_list(plain, palette)
    return found if plain == name else found.reversed()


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
    return _styles.prepare(one, about, units)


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
        middle = middle_of(crs)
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
