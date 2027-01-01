"""
Write the Python code that makes the same image as a map of the page.

The script only needs Herbie and public packages. Formulas and helpers that are longer than a
few lines are copied from the source of this extension, with all that they need, so that they
cannot differ from what the page shows.
"""

from __future__ import annotations

import ast
import builtins
import functools
import inspect
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.request import urlretrieve

import cartopy.crs as ccrs
import maps
import metadata
import netcdf
import numpy as np
import points
import polars as pl
import special
import storms
import xarray as xr
from bulk import quoted
from maps import Box, centers

from herbie.v2 import _layers, _styles

WIDE = 96
"""Longer calls get a line for each argument."""


# ---------------------------------------------------------------------------
# What the page asks for
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Source:
    """A field in one file or in the files of all members."""

    file: dict
    """The request for the file; `options` are those of Herbie."""
    field: dict
    layer: Any
    """The field as it is in the file, or the first part of a derived one."""
    parts: list[tuple[str, str]]
    """The search and the name in xarray, for the field or each of its parts."""
    members: tuple = ()
    """The members to combine, or none for a single file."""
    member_option: bool = True
    """Whether each member has its own file, or a place in the search."""


@dataclass
class Picture:
    """Everything that is on an image."""

    title: str
    map: Any
    """The layer as it is shown, on the projection of the map."""
    look: Any
    box: Box
    main: Source
    norm: Any
    cmap: str
    valid: datetime
    other: Source | None = None
    """What is subtracted."""
    combine: str = ""
    """Empty, or `spread`, `minus`, `change`, or `error` for that of a forecast."""
    contours: dict[str, Source] = field(default_factory=dict)
    barbs: tuple[Source, dict] | None = None
    behind: str = ""
    """The other run of a difference. Its layers are faint."""
    faint_contours: dict[str, Source] = field(default_factory=dict)
    faint_barbs: tuple[Source, dict] | None = None
    counties: bool = False
    cities: list[tuple[str, float, float]] = field(default_factory=list)
    city_opacity: float = 1
    night: float | None = None
    track: Any = None
    point: tuple[float, float] | None = None
    line: list[tuple[float, float]] = field(default_factory=list)
    """Latitude and longitude of both ends of a cross-section."""
    missing: list[str] = field(default_factory=list)
    """What the image has and the code does not."""

    @property
    def names(self) -> list[str]:
        """Return the categories, if the values are only their numbers."""
        paint = maps.PAINTS.get(self.cmap.removesuffix("_r"))
        return paint.names if paint and hasattr(self.norm, "boundaries") else []


# ---------------------------------------------------------------------------
# Helpers that a script can get a copy of
# ---------------------------------------------------------------------------


def closest(
    values: Any, crs: Any, extent: Any, other: Any, area: Any, shape: Any
) -> Any:
    """Return the closest value for each cell of another grid."""
    x, y = np.meshgrid(centers(*area[:2], shape[1]), centers(*area[2:], shape[0]))
    place = crs.transform_points(other, x, y)
    x, y = place[..., 0], place[..., 1]
    left, right, low, high = extent
    if isinstance(crs, ccrs.PlateCarree) and right - left > 359:
        x = left + (x - left) % 360
    rows, columns = values.shape
    with np.errstate(invalid="ignore"):
        inside = (x >= left) & (x <= right) & (y >= low) & (y <= high)
    i = np.where(inside, (x - left) / (right - left) * columns, 0).astype(int)
    j = np.where(inside, (y - low) / (high - low) * rows, 0).astype(int)
    found = values[np.minimum(j, rows - 1), np.minimum(i, columns - 1)]
    return np.ma.masked_where(~inside, found)


def at_point(
    H: Any, search: str, name: str, place: tuple[float, float], zigzag: bool = False
) -> Any:
    """
    Read the grid point that is closest to a latitude and longitude.

    With *zigzag*, every second row runs backwards, which the coordinates do not say.
    """
    da = H.xarray(search)[name].squeeze()
    lat, lon = xr.broadcast(np.radians(da.latitude), np.radians(da.longitude))
    north, east = np.radians(place)
    # The square of the distance through the earth.
    far = (
        (np.cos(lat) * np.cos(lon) - np.cos(north) * np.cos(east)) ** 2
        + (np.cos(lat) * np.sin(lon) - np.cos(north) * np.sin(east)) ** 2
        + (np.sin(lat) - np.sin(north)) ** 2
    )
    closest = [int(i) for i in np.unravel_index(int(far.values.argmin()), far.shape)]
    if zigzag and closest[0] % 2:
        closest[1] = far.shape[1] - 1 - closest[1]
    return da.isel(dict(zip(far.dims, closest)))


def best_track(storm: str, name: str) -> pl.DataFrame:
    """Download the best tracks of NOAA once, and return that of one storm."""
    if not Path(name).is_file():
        folder = (
            "https://www.ncei.noaa.gov/data/"
            "international-best-track-archive-for-climate-stewardship-ibtracs/"
            "v04r01/access/csv/"
        )
        print(f"Downloading {name}")
        urlretrieve(folder + name, f"{name}.part")
        Path(f"{name}.part").replace(name)
    return (
        # The second line has the units.
        pl.scan_csv(name, infer_schema=False, skip_rows_after_header=1)
        .filter(
            pl.col("SID") == storm,
            # A spur is a second center that joins the storm or leaves it.
            ~pl.col("TRACK_TYPE").str.contains("spur"),
        )
        .select(
            time=pl.col("ISO_TIME").str.to_datetime("%Y-%m-%d %H:%M:%S"),
            lat=pl.col("LAT").str.strip_chars().cast(pl.Float64),
            lon=pl.col("LON").str.strip_chars().cast(pl.Float64),
            wind=pl.col("USA_WIND").str.strip_chars().cast(pl.Float64, strict=False),
            category=pl.col("USA_SSHS")
            .str.strip_chars()
            .cast(pl.Int8, strict=False)
            .fill_null(-5),
        )
        .sort("time")
        .collect()
    )


OWN = {path.stem for path in Path(__file__).parent.glob("*.py")}
"""The modules of this extension, which a script cannot import."""
SHARED = (_layers, _styles)
"""What `maps` takes from Herbie. It can change, so a script gets a copy of it."""


@functools.cache
def _definitions(first: str) -> dict[str, tuple[str, ast.stmt, str]]:
    """
    Return the text and the syntax of everything that can be copied, by its name.

    If two modules have the same name, that of the module *first* counts.
    """
    modules = [inspect.getmodule(closest), maps, *SHARED, special, points]
    wanted = (maps, *SHARED) if first == maps.__name__ else ()
    modules.sort(key=lambda m: m not in wanted and m.__name__ != first)
    private = {*OWN, *(module.__name__ for module in SHARED)}
    found: dict[str, tuple[str, ast.stmt, str]] = {}
    for module in modules:
        text = inspect.getsource(module)
        lines = text.splitlines()
        for node in ast.parse(text).body:
            match node:
                case ast.FunctionDef(name=name) | ast.ClassDef(name=name):
                    names = [name]
                case ast.Assign(targets=[ast.Name(id=name)]):
                    names = [name]
                case ast.Import() | ast.ImportFrom():
                    for item in node.names:
                        name = item.asname or item.name
                        one = type(node)(
                            **{**dict(ast.iter_fields(node)), "names": [item]}
                        )
                        where = getattr(node, "module", None)
                        if where not in private and name not in private:
                            found.setdefault(name, (ast.unparse(one), node, "import"))
                    continue
                case _:
                    continue
            begin = min(
                [node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))]
            )
            body = "\n".join(lines[begin - 1 : node.end_lineno])
            body = re.sub(r" +# (noqa|fmt)[^\n]*", "", body)
            for name in names:
                found.setdefault(name, (body, node, type(node).__name__))
    return found


def _names(node: ast.AST) -> set[str]:
    """Return the names that a piece of code takes from its module."""
    used, own = set(), set()
    for item in ast.walk(node):
        if isinstance(item, ast.arg):
            own.add(item.arg)
        elif isinstance(item, ast.FunctionDef) and isinstance(node, ast.FunctionDef):
            own.add(item.name)  # A function within a function.
        elif isinstance(item, ast.Name):
            (used if isinstance(item.ctx, ast.Load) else own).add(item.id)
    return used - own


def copied(wanted: Iterable[str], first: str = "") -> tuple[set[str], list[str]]:
    """Return the imports and the definitions that some names need, in the right order."""
    known = _definitions(first)
    imports: set[str] = set()
    done: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        if name in seen or name not in known or hasattr(builtins, name):
            return
        seen.add(name)
        text, node, kind = known[name]
        if kind == "import":
            imports.add(text)
            return
        for other in sorted(_names(node)):
            add(other)
        done.append(text)

    for name in wanted:
        add(name)
    return imports, done


# ---------------------------------------------------------------------------
# Pieces of code
# ---------------------------------------------------------------------------


def number(value: float) -> str:
    """Write a number without more digits than it needs."""
    return f"{float(value):.10g}"


def call(name: str, arguments: list[str], indent: str = "") -> str:
    """Write a call, on several lines if it is long."""
    line = f"{name}({', '.join(arguments)})"
    if len(indent) + len(line) <= WIDE:
        return line
    return "\n".join(
        [f"{name}(", *(f"{indent}    {a}," for a in arguments), f"{indent})"]
    )


def raw(text: str) -> str:
    """Write a search, as a raw string if it has a backslash."""
    return f'r"{text}"' if "\\" in text and '"' not in text else quoted(text)


class Code(str):
    """A search that is written as code, because it depends on the lead time."""

    __slots__ = ()


def projection(crs: Any) -> str:
    """Write the code for a projection of `maps.projection`."""
    get = crs.proj4_params.get
    globe = crs.globe
    earth = (
        f'ccrs.Globe(ellipse="{globe.ellipse}")'
        if globe.ellipse
        else f"ccrs.Globe(semimajor_axis={number(globe.semimajor_axis)}, "
        f"semiminor_axis={number(globe.semiminor_axis)}, ellipse=None)"
    )
    name = type(crs).__name__
    middle = number(get("lon_0", 0))
    match crs:
        case ccrs.PlateCarree():
            middle = number(get("pm", 0))
            return f"ccrs.PlateCarree({'' if middle == '0' else middle})"
        case ccrs.RotatedPole():
            pole = number((get("lon_0") - 180 + 180) % 360 - 180)
            return call(
                f"ccrs.{name}",
                [f"pole_longitude={pole}", f"pole_latitude={number(get('o_lat_p'))}"],
            )
        case ccrs.LambertConformal():
            more = [
                f"central_latitude={number(get('lat_0'))}",
                f"standard_parallels=({number(get('lat_1'))}, {number(get('lat_2'))})",
                *(["cutoff=30"] if crs.cutoff > 0 else []),
            ]
        case ccrs.Mercator():
            more = [f"latitude_true_scale={number(get('lat_ts', 0))}"]
        case ccrs.NorthPolarStereo() | ccrs.SouthPolarStereo():
            more = []
        case ccrs.LambertAzimuthalEqualArea():
            more = [
                f"central_latitude={number(get('lat_0'))}",
                *(
                    f"{name}={number(get(key))}"
                    for name, key in (
                        ("false_easting", "x_0"),
                        ("false_northing", "y_0"),
                    )
                    if get(key)
                ),
            ]
        case _:
            raise ValueError(f"There is no code for the projection {name}.")
    return call(
        f"ccrs.{name}", [f"central_longitude={middle}", *more, f"globe={earth}"]
    )


class Written:
    """Stands in for the values of a field, and writes down what is done with them."""

    def __init__(self, text: str, mean: float) -> None:
        """Begin with the name of a variable, and the mean of its values."""
        self.text, self._mean = text, mean

    def mean(self) -> float:
        """Return the mean, by which `maps.measure` knows a temperature."""
        return self._mean

    def astype(self, _: Any) -> Written:
        """Return the same, as the type does not matter here."""
        return self

    def __mul__(self, factor: float) -> Written:
        """Write a multiplication."""
        if factor == 1:
            return self
        text = f"({self.text})" if re.search(r" [+-] ", self.text) else self.text
        return Written(f"{text} * {number(factor)}", self._mean)

    def __add__(self, offset: float) -> Written:
        """Write an addition."""
        if offset == 0:
            return self
        sign = "-" if offset < 0 else "+"
        return Written(f"{self.text} {sign} {number(abs(offset))}", self._mean)


def in_units(source: Source, look: Any, units: str, *, first: bool = False) -> str:
    """
    Return the change of `values` from the units of the file to those on the map.

    With *first*, it stops at the first unit of the quantity, before two are subtracted.
    """
    about, layer = source.field, source.layer
    name = "" if "derived" in about else about.get("name", "")
    name = name or about["variable"]
    values = Written("values", float(layer.values.mean()))
    extra = about.get("extra", "")
    if (
        "special" not in about
        and "prob" not in extra
        and not extra.startswith(("<", ">"))
    ):
        one = replace(layer, values=values)
        values = maps.measure(one, name.lower(), about.get("units", ""))[0].values
    if not first and units in (known := maps.UNITS.get(look.kind, {})):
        factor, offset = known[units]
        values = values * factor + (0 if look.difference else offset)
    return values.text


def colors(name: str) -> tuple[list[str], str]:
    """Return the imports and the code for a color map of `maps.color_map`."""
    plain = name.removesuffix("_r")
    if plain.startswith("special."):
        recipe = special.SPECIALS[plain.removeprefix("special.")]
        steps = [f'({number(place)}, "{color}")' for place, color in recipe.palette()]
        code = "\n".join(
            [
                "LinearSegmentedColormap.from_list(",
                f"    {quoted(recipe.label)},",
                "    [",
                *(f"        {step}," for step in steps),
                "    ],",
                ")",
            ]
        )
        if plain != name:
            code += ".reversed()"
        return ["from matplotlib.colors import LinearSegmentedColormap"], code
    if name in maps.cm.cmaps:
        return (
            [
                "import cmcrameri  # noqa: F401  The scientific color maps of Crameri",
                MPL,
            ],
            f'mpl.colormaps["cmc.{name}"]',
        )
    if plain in maps.SATELLITE:
        code = f'colortables.get_colortable("{name}")'
        return ["from metpy.plots import colortables"], code
    package = (
        "import cmocean  # noqa: F401  The color maps of cmocean"
        if plain.startswith("cmo.")
        else "import cmweather  # noqa: F401  The color maps of cmweather"
        if plain in maps.RADAR
        else "import herbie.paint  # noqa: F401  The color maps of Herbie Paint"
        if plain in maps.PAINTS
        else ""
    )
    code = f'mpl.colormaps["{plain}"]' + ("" if plain == name else ".reversed()")
    return [*filter(None, [package]), MPL], code


MPL = "import matplotlib as mpl"


# ---------------------------------------------------------------------------
# The script
# ---------------------------------------------------------------------------


class Script:
    """Collects the lines of a script, and what they need."""

    def __init__(self, picture: Picture) -> None:
        """Begin with an empty script."""
        self.picture = picture
        self.imports = {
            "import cartopy.crs as ccrs",
            "import cartopy.feature as cfeature",
            "import matplotlib.pyplot as plt",
            "import numpy as np",
        }
        self.helpers: list[str] = []
        self.readers: dict[str, str] = {}
        """The functions that read a field, by the order of the points in the files."""
        self.lines: list[str] = []
        self.models: set[str] = set()
        self.is_netcdf = False
        self.files: dict[str, str] = {}
        """The names of the Herbie objects, by the code that makes them."""

    def add(self, *lines: str) -> None:
        """Add lines to the script."""
        self.lines += lines

    def copy(self, *names: str) -> None:
        """Copy functions of this extension to the script."""
        self.helpers += [name for name in names if name not in self.helpers]

    # --- Reading ---

    def herbie(self, file: dict, *, member: str = "") -> str:
        """Return the code for a Herbie object."""
        self.models.add(file["model"])
        options = {
            k: v for k, v in (file.get("options") or {}).items() if v not in (None, "")
        }
        if member:
            options.pop("member", None)
        if file.get("provider") and file["provider"] != "any":
            options["priority"] = [file["provider"]]
        return call(
            file["model"],
            [
                file["run"] if isinstance(file["run"], Code) else quoted(file["run"]),
                f"step={file['step']}",
                *(f"{name}={quoted(value)}" for name, value in options.items()),
                *([f"member={member}"] if member else []),
            ],
        )

    def open(self, file: dict, name: str) -> str:
        """Make a Herbie object, unless there is one for this file, and return its name."""
        code = self.herbie(file)
        if code not in self.files:
            taken = set(self.files.values())
            name = next(
                n
                for n in (name, *(f"{name}{i}" for i in range(2, 99)))
                if n not in taken
            )
            self.files[code] = name
            self.add(f"{name} = {code}")
        return self.files[code]

    def reader(self, layer: Any) -> str:
        """Return the name of a function that reads fields in the order of this one."""
        attrs = layer.attrs
        if attrs.get("netcdf"):
            return self.netcdf_reader(layer)
        given = "da = H.xarray(search)[name].squeeze()"
        plain = "np.ma.masked_invalid(da.values)"
        grid = attrs.get("GRIB_gridType", "")
        rows = not (
            attrs.get("GRIB_alternativeRowScanning")
            or attrs.get("GRIB_jPointsAreConsecutive")
        )
        middle = (
            number(layer.crs.proj4_params.get("pm", 0))
            if isinstance(layer.crs, ccrs.PlateCarree)
            else "0"
        )
        if layer.regridded:
            self.copy("average")
            about = "Read one field, and average its points in cells of latitude and longitude."
            body = [
                given,
                f"return average({plain}, da.latitude.values, da.longitude.values, {middle})[0]",
            ]
        elif not rows:
            self.copy("in_order")
            about = "Read one field, with rows from south to north."
            keys = ", ".join(f'"{key}"' for key in maps.READ_KEYS[:6])
            body = [
                "# The points are in an unusual order, which these keys tell.",
                f"keys = [{keys}]",
                'da = H.xarray(search, backend_kwargs={"read_keys": keys})[name].squeeze()',
                f"return in_order({plain}, da.GRIB_Ny, da.GRIB_Nx, da.attrs)",
            ]
        elif grid.startswith("regular") or isinstance(layer.crs, ccrs.PlateCarree):
            about = "Read one field, with rows from south to north and columns from west to east."
            shift = "" if middle == "0" else f" - {middle}"
            body = [
                given,
                f"west_to_east = (da.longitude{shift} + 180) % 360 - 180",
                'da = da.assign_coords(longitude=west_to_east).sortby(["latitude", "longitude"])',
            ]
            if grid == "regular_gg":
                body += [
                    "# Its rows are not evenly spaced, but those of an image are.",
                    "even = np.linspace(da.latitude[0], da.latitude[-1], da.latitude.size)",
                    'da = da.sel(latitude=even, method="nearest")',
                ]
            body.append(f"return {plain}")
        else:
            about = "Read one field, with rows from south to north."
            down = "" if attrs.get("GRIB_jScansPositively") else "::-1"
            back = ", ::-1" if attrs.get("GRIB_iScansNegatively") else ""
            turn = f"[{down or ':'}{back}]" if down or back else ""
            body = [given, f"return {plain}{turn}"]
        return self.keep_reader(about, body)

    def netcdf_reader(self, layer: Any) -> str:
        """Return the name of a function that reads one level of a NetCDF file."""
        is_plain = isinstance(layer.crs, ccrs.PlateCarree)
        middle = number(layer.crs.proj4_params.get("pm", 0)) if is_plain else "0"
        self.is_netcdf = True
        return self.keep_reader(
            "Read one field, with rows from south to north and columns from west to east.",
            netcdf.reader_code(not is_plain, middle),
        )

    def keep_reader(self, about: str, body: list[str]) -> str:
        """Return the name of the function with this code, and add it if it is new."""
        code = "\n".join([f'    """{about}"""', *(f"    {line}" for line in body)])
        if code not in self.readers:
            self.readers[code] = f"read{len(self.readers) + 1 if self.readers else ''}"
        return self.readers[code]

    def value(self, source: Source, herbie: str) -> list[str]:
        """Return the lines that make `values` from one Herbie object, in the units of the file."""
        about, layer = source.field, source.layer
        read = self.reader(layer)

        def get(part: tuple[str, str]) -> str:
            search, name = part
            if isinstance(search, netcdf.Search):
                return search.code(read, herbie)
            text = f"f{raw(search)}" if "{member}" in search else raw(search)
            if isinstance(search, Code):
                text = search
            return f'{read}({herbie}, {text}, "{name}")'

        if "derived" not in about:
            return [f"values = {get(source.parts[0])}"]
        if about["derived"] == "special":
            return self.recipe(source, get)
        lines = [
            f"{name} = {get(part)}"
            for name, part in zip("uv", source.parts, strict=True)
        ]
        if about["derived"] == "speed":
            return [*lines, "values = np.ma.hypot(u, v)"]
        lines.append("toward = np.ma.arctan2(u, v)")
        lines += self.turned(layer)
        return [*lines, "values = (np.degrees(toward) + 180) % 360"]

    def turned(self, layer: Any) -> list[str]:
        """Return the lines that make a direction relative to true north."""
        if layer.attrs.get("GRIB_uvRelativeToGrid") == 1 and not isinstance(
            layer.crs, ccrs.PlateCarree
        ):
            self.copy("north_at", "centers")
            return [
                "# The wind is relative to the grid, which only points north in the middle.",
                self.places("u.shape"),
                "toward = toward - north_at(data_crs, x, y)[0]",
            ]
        return []

    @staticmethod
    def places(shape: str) -> str:
        """Return the code for x and y of all cells."""
        return f"x, y = np.meshgrid(centers(*extent[:2], {shape}[1]), centers(*extent[2:], {shape}[0]))"

    def recipe(self, source: Source, get: Callable) -> list[str]:
        """Return the lines for a specialized plot, with its own formula."""
        about, layer = source.field, source.layer
        recipe = special.SPECIALS[about["special"]]
        inputs = about["inputs"]
        lines = [
            "a = {",
            *(
                f'    "{n}": {get(p)},'
                for n, p in zip(inputs, source.parts, strict=True)
            ),
            "}",
        ]
        if recipe.spatial:
            self.copy("grid_of", "centers")
            winds = [name for name in inputs if name in ("u", "ul")]
            earth = layer.attrs.get("GRIB_uvRelativeToGrid") != 1
            if winds and earth and not isinstance(layer.crs, ccrs.PlateCarree):
                self.copy("north_at")
                shape = f'a["{winds[0]}"].shape'
                lines += [
                    "# The wind is relative to true north; turn it to the rows and columns.",
                    self.places(shape),
                    "turn = north_at(data_crs, x, y)[0]",
                    "sin, cos = np.sin(turn), np.cos(turn)",
                ]
                for u in winds:
                    v = u.replace("u", "v")
                    lines.append(
                        f'a["{u}"], a["{v}"] = a["{u}"] * cos + a["{v}"] * sin, a["{v}"] * cos - a["{u}"] * sin'
                    )
            lines += [
                f'grid = grid_of(data_crs, extent, a["{inputs[0]}"].shape)',
                "a = {name: grid.smooth(part) for name, part in a.items()}",
                'a["grid"] = grid',
            ]
        if recipe.levels:
            lines.append(f'a["level"] = {number(float(about["level"].split()[0]))}')
        limits = recipe.limits | (about.get("limits") or {})
        given = "{" + ", ".join(f'"{k}": {number(v)}' for k, v in limits.items()) + "}"
        names, formula, uses = _formula(about["special"])
        self.copy(*uses)
        if formula:
            if len(names) > 1:
                lines.append(f"{names[1]} = {given}")
            result = formula if names[0] == "a" else f"({formula})"
        else:
            result = f"{names[0]}(a, {given})" if recipe.limits else f"{names[0]}(a)"
        return [*lines, f"values = np.ma.masked_invalid({result})"]

    def field(self, source: Source, name: str, converted: str) -> None:
        """Add the lines that make `values` from a source, with all of its members."""
        change = [f"values = {converted}"] if converted != "values" else []
        if not source.members:
            herbie = self.open(source.file, name)
            self.add(*self.value(source, herbie), *change)
            return
        members = list(source.members)
        even = members == list(range(members[0], members[-1] + 1))
        given = f"range({members[0]}, {members[-1] + 1})" if even else repr(members)
        self.add(
            "",
            "# This reads the files of all members, which can take a while.",
            "found = []",
        )
        one = source.file
        if not source.member_option:
            herbie = self.open(one, name)
        self.add(f"for member in {given}:")
        if source.member_option:
            herbie = name
            code = f"{name} = {self.herbie(one, member='member')}"
            self.add(*(f"    {line}" for line in code.splitlines()))
        self.add(*(f"    {line}" for line in self.value(source, herbie)))
        self.add("    found.append(values)")
        how = "std" if self.picture.combine == "spread" else "mean"
        self.add(f"values = np.ma.stack(found).{how}(axis=0)", *change)

    # --- Drawing ---

    def grid(self, layer: Any, shown: str = "") -> None:
        """Say where the values are."""
        self.add("", "# The grid of the model: its projection, and its edges there.")
        self.add(f"data_crs = {projection(layer.crs)}")
        self.add(
            f"extent = ({', '.join(map(number, layer.box))})  # West, east, south, north"
        )
        self.add("")

    def write(self) -> str:
        """Return the whole script."""
        p = self.picture
        self.grid(p.main.layer)
        same = p.map.key == p.main.layer.key
        converted = in_units(p.main, p.look, p.map.units, first=bool(p.other))
        if p.other:
            self.subtract(converted)
            same = p.map.key == p.other.layer.key
        else:
            self.field(p.main, "H", converted)
            if p.names:
                self.add("values = np.ma.round(values)")
        self.canvas(same)
        self.layers(same)
        self.finish()
        return self.text()

    def subtract(self, converted: str) -> None:
        """Add the lines for a change or for the difference between two models."""
        p = self.picture
        other = p.other
        assert other is not None
        base = in_units(other, p.look, p.map.units, first=True)
        factor = maps.UNITS.get(p.look.kind, {}).get(p.map.units, (1, 0))[0]
        if p.combine == "minus":
            self.field(p.main, "H", converted)
            shape = "x".join(map(str, other.layer.values.shape))
            self.copy("closest", "centers")
            self.add(
                "",
                "# The other model has its own grid.",
                "own_crs, own_extent, own = data_crs, extent, values",
            )
            self.grid(other.layer)
            self.field(other, "reference", base)
            self.add(
                "",
                f"# The closest value of the first model for each of the {shape} cells.",
                "own = closest(own, own_crs, own_extent, data_crs, extent, values.shape)",
                f"values = {self.less('own')}",
            )
        else:
            one, two = (
                ("new", "before") if p.combine == "change" else ("forecast", "analysis")
            )
            self.field(p.main, "H", converted)
            self.add(f"{one} = values", "")
            self.field(other, two, base)
            self.add("", f"values = {self.less(one)}")
        if p.map.units == "°" and "direction" in p.main.field["variable"].lower():
            self.add("values = (values + 180) % 360 - 180  # From 350° to 10° is 20°.")
        if factor != 1:
            self.add(f"values = values * {number(factor)}")

    def less(self, name: str) -> str:
        """Return the code that subtracts the values from others."""
        if self.picture.map.units != "dBZ":
            return f"{name} - values"
        # Without an echo it is -10 or less.
        return f"np.ma.maximum({name}, 0) - np.ma.maximum(values, 0)  # No echo is 0"

    def canvas(self, same: bool) -> None:
        """Add the axes and the values."""
        p = self.picture
        look = p.look
        imports, cmap = colors(p.cmap)
        self.imports.update(imports)
        if look.hide_below is not None:
            self.add(
                "values = np.ma.masked_less(values, "
                f"{number(look.hide_below)})  # Less than that is not shown."
            )
        self.add("", "# The map")
        self.add("crs = data_crs" if same else f"crs = {projection(p.map.crs)}")
        self.add(
            f"area = ({', '.join(map(number, p.box))})  # West, east, south, north"
        )
        aspect = (p.box[1] - p.box[0]) / (p.box[3] - p.box[2])
        height = min(8.7 / aspect, 8.0)
        width = height * aspect
        # Space in inches for the title and for what is below the map.
        # The logo is above the title if there is no space beside it.
        longest = max(map(len, p.title.split("\n")))
        self.beside = longest * 5.6 + 115 < width * 72
        above = 0.55 if self.beside else 0.8
        below = 0.3 + 0.18 * -(-len(p.names) // 3) if p.names else 0.65
        wide, high = max(width, 3.5) + 0.3, height + above + below
        place = 0.15 / wide, below / high, width / wide, height / high
        self.add(
            f"fig = plt.figure(figsize=({wide:.2f}, {high:.2f}))",
            f"ax = fig.add_axes(({', '.join(f'{part:.3f}' for part in place)}), projection=crs)",
            "ax.set_xlim(area[:2])",
            "ax.set_ylim(area[2:])",
            f'ax.set_facecolor("{"#f4f4f4" if look.hide_below is None else "white"}")',
            "",
            f"cmap = {cmap}",
        )
        bounds = getattr(p.norm, "boundaries", None)
        if bounds is not None:
            self.imports.add("from matplotlib.colors import BoundaryNorm")
            self.add(f"bounds = [{', '.join(map(number, bounds))}]")
            self.add("norm = BoundaryNorm(bounds, cmap.N)")
        else:
            self.imports.add("from matplotlib.colors import Normalize")
            self.add(f"norm = Normalize({p.norm.vmin:.5g}, {p.norm.vmax:.5g})")
        arguments = [
            "values",
            'origin="lower"',
            "extent=extent",
            "cmap=cmap",
            "norm=norm",
        ]
        if not same:
            arguments += ["transform=data_crs", "regrid_shape=1500"]
        if p.names:
            arguments.append('interpolation="nearest"')
        self.add(f"image = {call('ax.imshow', arguments)}")
        if not same:  # Cartopy makes the view as large as the image.
            self.add("ax.set_xlim(area[:2])", "ax.set_ylim(area[2:])")

    def layers(self, same: bool) -> None:
        """Add what is on top of the values."""
        p = self.picture
        across = (p.box[1] - p.box[0]) * maps.kilometers(p.map.crs)
        wide, small = across > 15_000, across < 1800
        scale = "50m" if wide else "10m"
        thick = 1.4 if small else 0.6 if wide else 1
        self.add("", "# Coasts and borders")
        for name, width in (("COASTLINE", 0.7), ("BORDERS", 0.5), ("STATES", 0.3)):
            if name == "STATES":
                if wide:
                    continue
                code = f'cfeature.NaturalEarthFeature("cultural", "admin_1_states_provinces_lines", "{scale}")'
            else:
                code = f'cfeature.{name}.with_scale("{scale}")'
            more = [
                code,
                'edgecolor="#1a1a1a"',
                'facecolor="none"',
                f"linewidth={number(width * thick)}",
            ]
            self.add(call("ax.add_feature", more))
        if p.counties and not wide:
            self.imports.add("from metpy.plots import USCOUNTIES")
            width = 0.3 if small else 0.12
            self.add(
                f'ax.add_feature(USCOUNTIES.with_scale("5m"), edgecolor="#1a1a1a", linewidth={width}, alpha=0.6)'
            )
        if p.look.shows_land:
            self.add("# Gray land where the values are not shown")
            for name, color in (("LAND", maps.LAND_COLOR), ("LAKES", "white")):
                self.add(
                    f'ax.add_feature(cfeature.{name}.with_scale("{scale}"), facecolor="{color}", edgecolor="none", zorder=-1)'
                )
        if p.night is not None:
            self.night(p.night)
        for kind, source in p.faint_contours.items():
            self.contour(kind, source, faint=True)
        if p.faint_barbs:
            self.wind(*p.faint_barbs, faint=True)
        for kind, source in p.contours.items():
            self.contour(kind, source)
        if p.barbs:
            self.wind(*p.barbs)
        if p.cities:
            self.towns()
        if p.track:
            self.storm()
        if p.line:
            lat, lon = zip(*p.line, strict=True)
            ends = [f"[{', '.join(map(number, part))}]" for part in (lon, lat)]
            self.add("", "# Where the cross-section is")
            more = [
                '"o-"',
                'color="black"',
                "linewidth=1.5",
                "transform=ccrs.Geodetic()",
            ]
            self.add(call("ax.plot", [*ends, *more]))
        if p.point:
            lat, lon = p.point
            self.add(
                "",
                f'ax.plot({number(lon)}, {number(lat)}, "o", color="white", markeredgecolor="black", '
                "transform=ccrs.PlateCarree())",
            )

    def night(self, opacity: float) -> None:
        """Shade the night, with a function of Cartopy."""
        t = self.picture.valid
        self.imports |= {
            "from datetime import datetime",
            "from cartopy.feature.nightshade import Nightshade",
        }
        when = f"datetime({t.year}, {t.month}, {t.day}, {t.hour}, {t.minute})"
        self.add("", "# Night at the valid time, where the sun is down")
        arguments = [
            when,
            "refraction=-0.833",
            'color="#26262e"',
            f"alpha={number(opacity)}",
        ]
        self.add(call("ax.add_feature", [call("Nightshade", arguments)]))

    def contour(self, kind: str, source: Source, faint: bool = False) -> None:
        """Draw contour lines of a field."""
        p, layer = self.picture, source.layer
        look = maps.CONTOURS[kind]
        *_, levels = maps.contour_grid(kind, layer, p.map.crs, p.box)
        if not len(levels):
            return
        scale = {"Pa": 0.01, "hPa": 1, "gpm": 0.1, "m": 0.1}.get(
            layer.units, 0.1 / 9.80665
        )
        scale *= 10 if look.units == "m" else 1
        cell = layer.cell * maps.kilometers(layer.crs)
        wide = (p.box[1] - p.box[0]) * maps.kilometers(p.map.crs)
        sigma = (
            max(0.6 * cell, wide / 900)
            if look.fine
            else max(20 if cell < 13 else 0, 0.6 * cell, wide / 400)
        )
        what = f", from the run {p.behind}" if faint else ""
        self.add(
            "",
            f"# {look.label} in {look.units}{what}, without details too small to read",
        )
        saved = self.lines
        self.lines = []
        self.field(source, "H", "values" if scale == 1 else f"values * {number(scale)}")
        own, self.lines = self.lines, saved
        self.add(*(re.sub(r"\bvalues\b(?!\()", "lines", line) for line in own))
        self.copy("smooth")
        self.add(
            f"lines = np.ma.masked_invalid(smooth(lines.filled(np.nan), {sigma / cell:.3g}))"
        )
        crs, extent = "data_crs", "extent"
        if layer.key != self.grid_layer.key or layer.box != self.grid_layer.box:
            crs, extent = f"{kind}_crs", f"{kind}_extent"
            self.add(f"{crs} = {projection(layer.crs)}")
            self.add(f"{extent} = ({', '.join(map(number, layer.box))})")
        self.copy("centers")
        every = levels[1] - levels[0] if len(levels) > 1 else look.every
        arguments = [
            f"centers(*{extent}[:2], lines.shape[1])",
            f"centers(*{extent}[2:], lines.shape[0])",
            "lines",
            f"levels=np.arange({number(levels[0])}, {number(levels[-1] + every / 2)}, {number(every)})",
            f'colors="{look.color}"',
            f"linewidths={0.6 if faint else 0.4 if look.fine else 0.8}",
            "linestyles=[(0, (3, 3))]"
            if faint
            else f'linestyles="{"--" if look.dashed else "-"}"',
        ]
        if faint:
            arguments.append(f"alpha={maps.FAINT_LINES}")
        if layer.key != p.map.key:
            arguments.append(f"transform={crs}")
        if faint:
            self.add(call("ax.contour", arguments))
            return
        self.add(f"drawn = {call('ax.contour', arguments)}")
        self.add('ax.clabel(drawn, fmt="%g", fontsize=7)')

    def wind(self, source: Source, chosen: dict, faint: bool = False) -> None:
        """Draw wind barbs in knots."""
        p, layer = self.picture, source.layer
        to_grid = layer.attrs.get("GRIB_uvRelativeToGrid") == 1
        spacing = maps.BARB_SPACING[min(max(chosen["density"], 1), 5) - 1]
        aspect = (p.box[1] - p.box[0]) / (p.box[3] - p.box[2])
        width = min(8.7, 8.0 * aspect)
        apart = spacing * (p.box[1] - p.box[0]) * maps.kilometers(p.map.crs) / width
        n = max(1, round(apart / (layer.cell * maps.kilometers(layer.crs))))
        self.copy("centers")
        what = f", from the run {p.behind}" if faint else ""
        self.add("", f"# Wind barbs in knots, {chosen['level']}{what}")
        for name, part in zip("uv", source.parts, strict=True):
            plain = {k: v for k, v in source.field.items() if k != "derived"}
            one = replace(source, field=plain, parts=[part])
            saved, self.lines = self.lines, []
            self.field(one, "H", "values")
            own, self.lines = self.lines, saved
            self.add(*(re.sub(r"\bvalues\b(?!\()", name, line) for line in own))
        crs, extent = "data_crs", "extent"
        if layer.key != self.grid_layer.key or layer.box != self.grid_layer.box:
            crs, extent = "wind_crs", "wind_extent"
            self.add(f"{crs} = {projection(layer.crs)}")
            self.add(f"{extent} = ({', '.join(map(number, layer.box))})")
        self.add(self.places("u.shape").replace("extent", extent))
        self.add(f"some = np.s_[{n // 2}::{n}, {n // 2}::{n}]  # Not all of them")
        self.add(
            "x, y, u, v = x[some], y[some], u[some] * 3.6 / 1.852, v[some] * 3.6 / 1.852"
        )
        same = layer.key == p.map.key
        if not same:
            self.add(f"place = crs.transform_points({crs}, x, y)")
            self.add("x0, y0, x, y = x, y, place[..., 0], place[..., 1]")
        if same and isinstance(layer.crs, ccrs.PlateCarree):
            self.add("lat = y")
        else:
            self.copy("north_at")
            self.add("turn, lat = north_at(crs, x, y)")
            if not (to_grid and same):
                self.add(
                    "# They are relative to true north, which is not up everywhere."
                )
                if to_grid and not isinstance(layer.crs, ccrs.PlateCarree):
                    self.add(f"turn = turn - north_at({crs}, x0, y0)[0]")
                self.add(
                    "sin, cos = np.sin(turn), np.cos(turn)",
                    "u, v = u * cos + v * sin, v * cos - u * sin",
                )
        opacity = chosen["opacity"] * (maps.FAINT_BARBS if faint else 1)
        edge = '    path_effects=[withStroke(linewidth=1.3, foreground="white")],'
        if not faint:
            self.imports.add("from matplotlib.patheffects import withStroke")
        self.add(
            "ax.barbs(",
            "    *(x, y, u, v),",
            f"    length={number(min(5.5, 3.2 + spacing * 7))},",
            "    linewidth=0.5,",
            f"    alpha={number(opacity)},",
            "    flip_barb=lat < 0,",
            '    sizes={"emptybarb": 0.08},',
            *([] if faint else [edge]),
            f"    zorder={3.9 if faint else 4},",
            ")",
        )

    def towns(self) -> None:
        """Write the names of cities."""
        p = self.picture
        self.imports.add("from matplotlib.patheffects import withStroke")
        self.add("", "# Cities from GeoNames (CC BY 4.0)", "cities = [")
        self.add(
            *(f"    ({quoted(n)}, {lon:.3f}, {lat:.3f})," for n, lon, lat in p.cities)
        )
        look = f"alpha={number(p.city_opacity)}, zorder=5"
        self.add(
            "]",
            "for name, lon, lat in cities:",
            "    x, y = crs.transform_point(lon, lat, ccrs.PlateCarree())",
            f'    ax.scatter(x, y, s=7, color="black", edgecolors="white", linewidths=0.6, {look})',
            "    ax.annotate(",
            "        name,",
            "        (x, y),",
            "        (4, 0),",
            '        textcoords="offset points",',
            '        va="center_baseline",',
            "        fontsize=7.5,",
            f"        {look},",
            '        path_effects=[withStroke(linewidth=1.8, foreground="white")],',
            "    )",
        )

    def storm(self) -> None:
        """Draw the best track of a storm, from the archive of NOAA."""
        track = self.picture.track
        when = self.picture.valid
        # The small file has the last three years, but not those before.
        recent = track.year >= datetime.now().year - 1
        name = f"ibtracs.{'last3years' if recent else 'since1980'}.list.v04r01.csv"
        self.copy("best_track")
        self.imports |= {
            "from datetime import datetime",
            "from matplotlib.patches import Patch",
        }
        self.add(
            "",
            f"# The best track of {track.name} from IBTrACS, with the category of each point",
            f'track = best_track("{track.id}", "{name}")'
            + ("" if recent else "  # 145 MB, only the first time"),
            "strength = {",
            *(
                f'    {k}: ("{name}", "{color}"),'
                for k, (name, color) in storms.CATEGORIES.items()
            ),
            "}",
            'color = [strength[c][1] for c in track["category"]]',
            'lon, lat = track["lon"].to_numpy(), track["lat"].to_numpy()',
            'ax.plot(lon, lat, color="black", linewidth=1, transform=ccrs.Geodetic(), zorder=6)',
            'ax.scatter(lon, lat, s=16, c=color, edgecolors="black", linewidths=0.4, '
            "transform=ccrs.PlateCarree(), zorder=7)",
            "there = [strength[c] for c in strength if c in set(track['category'])]",
            "patches = [Patch(facecolor=c, edgecolor='black', label=name) for name, c in dict(there).items()]",
            f"legend = ax.legend(handles=patches, title={quoted(f'Best track of {track.name} (IBTrACS)')}, "
            'loc="upper right", fontsize=7, title_fontsize=7)',
            "legend.set_zorder(9)",
        )
        if track.now:
            self.add(
                "",
                "# Where the storm was at the time of the forecast",
                f"valid = datetime({when.year}, {when.month}, {when.day}, {when.hour}, {when.minute})",
                'hours = [(time - valid).total_seconds() / 3600 for time in track["time"]]',
                "x = np.interp(0, hours, np.unwrap(lon, period=360))",
                "y = np.interp(0, hours, lat)",
                'ax.scatter(x, y, s=120, facecolors="none", edgecolors="black", '
                "transform=ccrs.PlateCarree(), zorder=8)",
            )

    def finish(self) -> None:
        """Add the title and the colors."""
        p = self.picture
        self.add("", "# Title and colors")
        first, second = p.title.split("\n")
        self.add(
            "title = (",
            f"    {quoted(first)}",
            f"    {quoted(chr(10) + second)}",
            ")",
            'ax.set_title(title, loc="left", fontsize=10)',
        )
        self.add("add_logo(ax)" if self.beside else "add_logo(ax, offset=(0, 38))")
        if p.names:
            self.imports.add("from matplotlib.patches import Patch")
            self.add(
                "names = [",
                *(f"    {quoted(name)}," for name in p.names),
                "]",
                "shown = np.unique(values.compressed()).astype(int)",
                "patches = [Patch(facecolor=cmap(norm(n)), label=names[n - 1]) for n in shown if 0 < n <= len(names)]",
                'fig.legend(handles=patches, loc="lower left", ncols=3, fontsize=8, frameon=False)',
            )
        else:
            shown = p.map.crop(p.box).values.compressed()
            low = shown.size and shown.min() < p.norm.vmin and p.look.hide_below is None
            high = shown.size and shown.max() > p.norm.vmax
            ends = {(0, 0): "neither", (1, 0): "min", (0, 1): "max", (1, 1): "both"}
            around = p.norm.vmin == 0 and p.norm.vmax == 360
            units = "Wind from" if around else maps.pretty(p.map.units)
            tall = min(8.0, 8.7 * (p.box[3] - p.box[2]) / (p.box[1] - p.box[0]))
            self.add(
                f"below = ax.inset_axes((0.01, {-0.21 / tall:.3f}, 0.44, {0.11 / tall:.3f}))",
                'bar = fig.colorbar(image, cax=below, orientation="horizontal", '
                f'extend="{ends[bool(low), bool(high)]}")',
                "bar.ax.tick_params(labelsize=8)",
                f"bar.set_label({quoted(units)}, fontsize=8)",
            )
            if around:
                self.add(
                    'bar.set_ticks([0, 90, 180, 270, 360], labels=["N", "E", "S", "W", "N"])'
                )
        self.add("", '# fig.savefig("map.png", dpi=300)', "plt.show()")

    @property
    def grid_layer(self) -> Any:
        """The layer whose grid is `extent` when the map is drawn."""
        p = self.picture
        return p.other.layer if p.combine == "minus" and p.other else p.main.layer

    def text(self) -> str:
        """Put all parts of the script together."""
        return self.whole(self.picture.title, "map.py", self.picture.missing)

    def whole(
        self, title: str, file: str, missing: Iterable[str] = (), first: str = ""
    ) -> str:
        """Put all parts together, with a header; *first* is that of `copied`."""
        more, definitions = copied(self.helpers, first)
        more = {line for line in more if not line.startswith("from herbie.v2")}
        imports = self.imports | more
        packages = ["matplotlib"]
        for name in ("cartopy", "cmcrameri", "cmocean", "cmweather", "metpy"):
            if any(
                re.match(rf"\s*(import|from) {name}\b", line)
                for part in (*imports, *definitions)
                for line in part.splitlines()
            ):
                packages.append(name)
        first_line, *others = title.replace("\\", "").split("\n")
        head = [
            *metadata.inline([*packages, *(netcdf.PACKAGES if self.is_netcdf else ())]),
            "",
            '"""',
            f"{first_line.rstrip('.')}.",
            "",
            *([*others, ""] if others else []),
            f"Written by Herbie Data for VS Code. Save it as {file}. This installs what it needs and runs it:",
            "",
            f"    uv run {file}",
        ]
        if missing:
            head += [
                "",
                f"The image also has these, which are not in this code: {', '.join(missing)}.",
            ]
        head.append('"""')
        own = (
            f"from herbie.v2 import {', '.join(sorted(self.models))}\n"
            "from herbie.v2.logo import add_logo"
        )
        standard = {
            "ast",
            "functools",
            "re",
            "dataclasses",
            "datetime",
            "typing",
            "collections",
            "threading",
            "concurrent",
            "pathlib",
            "urllib",
        }

        def kind(line: str) -> bool:
            return line.split()[1].split(".")[0] in standard

        def order(line: str) -> tuple:
            return line.startswith("from"), line.lower()

        first = sorted((i for i in imports if kind(i)), key=order)
        rest = sorted((i for i in imports if not kind(i)), key=order)
        parts = [
            "\n".join(head),
            *(["\n".join(first)] if first else []),
            "\n".join([*rest, "", own]),
        ]
        text = "\n\n".join(parts)
        readers = [
            f"def {name}(H, search, name{', level=None' if self.is_netcdf else ''}):\n{code}"
            for code, name in self.readers.items()
        ]
        was_block = None
        for piece in [*definitions, *readers]:
            is_block = re.match(r"(def|class|@)", piece)
            lines = 3 if is_block or was_block else 2 if was_block is None else 1
            text += "\n" * lines + piece
            was_block = is_block
        main = "\n".join(self.lines).strip("\n")
        return re.sub(r"\n{4,}", "\n\n\n", f"{text}\n\n\n{main}\n")


@functools.cache
def _formula(key: str) -> tuple[list[str], str, list[str]]:
    """
    Return how a specialized plot is calculated.

    That is the name of a function, or the names of the arguments and the text of a short
    formula; and the functions that it needs.
    """
    text = inspect.getsource(special)
    table = next(
        node.value
        for node in ast.parse(text).body
        if isinstance(node, ast.AnnAssign)
        and getattr(node.target, "id", "") == "SPECIALS"
    )
    assert isinstance(table, ast.Dict)
    recipe = next(
        v
        for k, v in zip(table.keys, table.values, strict=True)
        if getattr(k, "value", "") == key
    )
    short = [node for node in ast.walk(recipe) if isinstance(node, ast.Lambda)]
    if not short:
        name = special.SPECIALS[key].make.__name__
        return [name], "", [name]
    one = short[0]
    formula = ast.get_source_segment(text, one.body) or ast.unparse(one.body)
    return (
        [arg.arg for arg in one.args.args],
        " ".join(formula.split()),
        sorted(_names(one.body)),
    )


def write(picture: Picture) -> str:
    """Return a script that makes the same image."""
    return Script(picture).write()
