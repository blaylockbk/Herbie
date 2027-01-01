"""
Models with NetCDF files, such as ERA5 and those of the Met Office.

A file has one variable, often on many levels, and the rest of the extension wants fields
on one level, like the messages of a GRIB file. So each level becomes a field here. Its
``value`` is the name of the file and the level, as in ``t.nc#500``.

Some fields are not in the files, but other models have them and many plots need them:
both parts of the wind, from a file with its speed and one with its direction, and the
geopotential height of ERA5. The parts of the wind are two fields with the same ``value``,
``speed.nc+direction.nc#500``, and their number is ``sub``, as in a GRIB message with both.
"""

from __future__ import annotations

import copy
import re
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from herbie.v2._fields import (
    FRACTION,
    levels_in,
    scale,
    time_of,
    title_of,
)

PACKAGES = ("h5netcdf", "h5py")
"""What a script needs to read these files, besides Herbie."""

GRAVITY = 9.80665

# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------

WINDS = {10: "10", 100: "100", 200: "200"}
"""Heights in m that other models have in the name, such as 10u."""


# ---------------------------------------------------------------------------
# Fields
# ---------------------------------------------------------------------------


def is_netcdf(model: Any) -> bool:
    """Return True for a model whose files are NetCDF, or an object of one."""
    try:
        from herbie.v2._netcdf import NetCDFModel
    except ImportError:  # An older version of Herbie.
        return False
    kind = model if isinstance(model, type) else type(model)
    return issubclass(kind, NetCDFModel)


def whole_rows(model: Any, rows: Iterable[dict]) -> list[dict]:
    """Return a field for each file, with all of its levels."""
    found = []
    for row in rows:
        variable = row["variable"]
        name = row.get("name") or title_of(variable)
        # The names of the Met Office do not tell the units; reading a file does.
        units = (row.get("units") or "").replace("**", "")
        found.append(
            {
                "column": "filename",
                "value": row["filename"],
                "sub": 1,
                "variable": variable,
                "level": row.get("level") or "",
                "time": time_of(variable, name, model),
                "extra": "",
                "name": name,
                "units": units,
                "size": round((row["end_byte"] + 1) * min(1, model._part())),
            }
        )
    return found


def fields(model: Any) -> list[dict]:
    """Return a field for each variable and level, and those that are made from them."""
    rows = model.inventory().to_dicts()
    result: list[dict] = []
    winds: dict[tuple[str, str], dict[str, dict]] = {}
    for row, whole in zip(rows, whole_rows(model, rows), strict=True):
        levels = levels_in(model, row)
        for level, number in levels:
            one = whole | {
                "level": level,
                "size": round(whole["size"] / len(levels)),
                "value": row["filename"] + ("" if number is None else f"#{number:g}"),
            }
            result.append(one)
            if row["variable"] == "z":
                about = {"variable": "gh", "name": "Geopotential height"}
                result.append(one | about | {"units": "gpm", "sub": 2})
            if found := re.match(
                r"wind_(speed|direction)_(at_\d+m|on)", one["variable"]
            ):
                winds.setdefault((level, found[2]), {})[found[1]] = one
    # Only once for each level, if a file with many levels has it too.
    seen = {level for level, where in winds if where != "on"}
    for (level, where), parts in winds.items():
        if len(parts) == 2 and not (where == "on" and level in seen):
            result += wind_parts(level, parts["speed"], parts["direction"])
    return result


def wind_parts(level: str, speed: dict, direction: dict) -> list[dict]:
    """Return the parts of a wind that is given by its speed and direction."""
    height = re.fullmatch(r"(\d+) m above ground", level)
    known = WINDS.get(int(height[1]), "") if height else ""
    first, _, at = speed["value"].partition("#")
    second = direction["value"].partition("#")[0]
    value = f"{first}+{second}" + (f"#{at}" if at else "")
    both = {"value": value, "size": speed["size"] + direction["size"], "units": "m s-1"}
    return [
        speed
        | both
        | {
            "variable": f"{known}{part}",
            "sub": number,
            "name": f"{part.upper()} component of wind",
        }
        for number, part in enumerate("uv", 1)
    ]


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def places_of(value: str) -> tuple[list[str], float | None]:
    """Return the files and the level that the value of a field stands for."""
    files, _, level = value.partition("#")
    return files.split("+"), float(level) if level else None


@dataclass(frozen=True)
class Part:
    """A field that was read, with its units and the coordinates of its grid."""

    values: Any
    """Rows and columns, with NaN where nothing is known."""
    units: str
    name: str
    """What it is called in xarray, or the name that other models have for it."""
    grid: Any
    """The data of xarray that it comes from, for the coordinates."""


#: The names that points.py knows, for the levels of a sounding.
SHORT = {
    "temperature_on_pressure_levels": "t",
    "relative_humidity_on_pressure_levels": "r",
}


def parts_of(arrays: Sequence[Any]) -> list[Part]:
    """Return the fields of one level that are in a file, or in one for each of two."""
    import numpy as np

    values = []
    for da in arrays:
        factor, units = scale(str(da.name), str(da.attrs.get("units", "")))
        own = np.asarray(da.values, "float32")
        values.append((own if factor == 1 else own * np.float32(factor), units))
    first = arrays[0]
    if len(arrays) == 2:
        (speed, units), (direction, _) = values
        toward = np.radians(direction)  # It is where the wind comes from.
        return [
            Part(-speed * np.sin(toward), units, "u", first),
            Part(-speed * np.cos(toward), units, "v", first),
        ]
    name = str(first.name)
    found = [Part(*values[0], name, first)]
    if name == "z" and values[0][1] == "m2 s-2":
        found.append(Part(values[0][0] / GRAVITY, "gpm", "gh", first))
    return found


def require_h5py() -> None:
    """Say why these files cannot be read, if the package for them is missing."""
    if sys.version_info >= (3, 15) and find_spec("h5py") is None:
        raise ValueError(
            "Models with NetCDF files need the package h5py, which the extension does "
            "not install on Python 3.15 yet. Choose an environment that has an older "
            "Python in the setting herbie.path."
        )


class Reader:
    """Reads fields of these files, and keeps what is slow to get."""

    def __init__(
        self, keep: Callable[[int], Any], lock: Callable[[str], Any], folder: Path
    ) -> None:
        """
        Begin with nothing.

        *keep* makes something that keeps some answers, and *lock* gives the lock for a
        name; both are those of server.py. Whole files go to *folder*, unless the user
        has downloaded them.
        """
        self._columns, self._maps, self._lock = keep(3), keep(8), lock
        self._folder = folder

    def _array(self, model: Any, file: str, sel: dict | None) -> Any:
        """Return the variable of a file."""
        import polars as pl

        require_h5py()
        if sel is None and not model.REMOTE_READ:
            rows = model.inventory(pl.col("filename") == file)
            if rows.height and not model._whole_path(rows["source"][0]).is_file():
                model = copy.copy(model)
                model.save_dir = self._folder
        with self._lock(f"{model.save_dir} {file} {sel}"):
            data = model.xarray(pl.col("filename") == file, sel=sel)
        return next(iter(data.data_vars.values()))

    def map(self, model: Any, field: dict) -> Part:
        """Return a field on the whole grid."""
        name = f"{model!r} {field['value']}"
        found = self._maps.get(name, lambda: self._map(model, field["value"]))
        return found[min(field.get("sub", 1), len(found)) - 1]

    def _map(self, model: Any, value: str) -> list[Part]:
        files, level = places_of(value)

        def read(file: str) -> Any:
            if level is None:
                return self._array(model, file, None)
            if not model.REMOTE_READ:
                return self._array(model, file, {"level": level})
            # All levels are in one piece, so another one is there at once.
            every = self._columns.get(
                f"{model!r} {file}", lambda: self._array(model, file, None)
            )
            return at_level(every, level)

        return parts_of([read(file) for file in files])

    def at(
        self,
        model: Any,
        values: Sequence[str],
        places: Sequence[tuple[float, float]],
        between: bool = False,
    ) -> dict[str, list[Any]]:
        """
        Return the fields of each value at some places, as those of GRIB messages.

        Only the surroundings of the places are read, and all levels of a file at once.
        """
        from concurrent.futures import ThreadPoolExecutor

        wanted: dict[tuple[str, ...], dict[str, float | None]] = {}
        for value in dict.fromkeys(values):
            files, level = places_of(value)
            wanted.setdefault(tuple(files), {})[value] = level
        boxes = around(places)

        def read(job: tuple[tuple[str, ...], list[int]]) -> Any:
            files, group = job
            levels = [x for x in wanted[files].values() if x is not None]
            sel = box_of([places[i] for i in group])
            if levels:
                sel["level"] = levels
            try:
                return [self._array(model, file, sel) for file in files]
            except ValueError as error:
                if type(error).__name__ != "OutsideGridError":
                    raise
                return None

        jobs = [(files, group) for files in wanted for group in boxes]
        with ThreadPoolExecutor(6) as pool:
            answers = dict(zip(map(str, jobs), pool.map(read, jobs), strict=True))
        found: dict[str, list[Any]] = {}
        known: dict[tuple, Any] = {}  # Where the places are on a grid.
        for files, levels in wanted.items():
            near = [(group, answers[str((files, group))]) for group in boxes]
            for value, level in levels.items():
                found[value] = messages(near, level, places, between, known)
        return found


def at_level(da: Any, level: float) -> Any:
    """Return one level of a variable."""
    name = next(d for d in da.dims if d in ("isobaricInhPa", "heightAboveGround"))
    return da.sel({name: level}, method="nearest")


def around(places: Sequence[tuple[float, float]], most: float = 12) -> list[list[int]]:
    """Put places together that are close, so that one read is enough for them."""
    groups: list[list[int]] = []
    for i, (lat, lon) in enumerate(places):
        for group in groups:
            near = [places[k] for k in group]
            if all(
                abs(lat - a) < most and abs((lon - b + 180) % 360 - 180) < most
                for a, b in near
            ):
                group.append(i)
                break
        else:
            groups.append([i])
    return groups


def box_of(places: Sequence[tuple[float, float]]) -> dict[str, slice]:
    """Return the area around some places, with enough grid points on every side."""
    import numpy as np

    lat = np.array([place[0] for place in places])
    first = places[0][1]
    lon = np.array([(place[1] - first + 180) % 360 - 180 + first for place in places])
    # The meridians are close to each other near the poles.
    wide = 0.8 / max(0.05, float(np.cos(np.radians(np.abs(lat).max()))))
    west, east = float(lon.min()) - wide, float(lon.max()) + wide
    if west < -180:  # Herbie takes the box from west to east, around the earth.
        west, east = west + 360, east + 360
    return {
        "latitude": slice(
            max(-90, float(lat.min()) - 0.8), min(90, float(lat.max()) + 0.8)
        ),
        "longitude": slice(west, east),
    }


def messages(
    near: Sequence[tuple[list[int], Any]],
    level: float | None,
    places: Sequence[tuple[float, float]],
    between: bool,
    known: dict[tuple, Any],
) -> list[Any]:
    """
    Return the fields of a file at the places, which were read in groups.

    *known* keeps the places on each grid, because finding them takes the longest.
    """
    import numpy as np
    import points

    found: list[Any] = []
    for group, arrays in near:
        if arrays is None:
            continue
        if level is not None:
            arrays = [at_level(da, level) for da in arrays]
        own = parts_of(arrays)
        if not found:
            empty = np.full(len(places), np.nan)
            found = [
                points.Message(
                    *(SHORT.get(part.name, part.name), level or 0, part.units),
                    *(empty.copy(), np.zeros(len(places)), False),
                )
                for part in own
            ]
        lat, lon = np.asarray(own[0].grid.latitude), np.asarray(own[0].grid.longitude)
        if lat.ndim == 1:
            lat, lon = np.meshgrid(lat, lon, indexing="ij")
        key = (tuple(group), lat.shape, float(lat.flat[0]), float(lon.flat[0]))
        if (where := known.get(key)) is None:
            find = points.around if between else points.nearest
            width = {"Nx": lat.shape[1]}
            some = [places[i] for i in group]
            where = known[key] = find(lat.ravel(), lon.ravel(), width.get, some)
        inside = where.index >= 0
        for number, part in enumerate(own):
            every = part.values.ravel()
            values = np.full(len(group), np.nan)
            if where.near is None:
                values[inside] = every[where.index[inside]]
            else:
                values[inside] = (every[where.near] * where.weights).sum(axis=1)[inside]
            message = found[number]
            message.values[group] = values
            found[number] = replace(
                message, places_inside=message.places_inside or bool(inside.any())
            )
    nothing = np.full(len(places), np.nan)
    empty = points.Message("", level or 0, "", nothing, np.zeros(len(places)), False)
    return found or [empty, empty]


def layer(part: Part) -> Any:
    """Return a field as a layer on a map, with rows from south to north."""
    from herbie.v2 import _layers

    attrs = {"name": part.name, "netcdf": True}
    return _layers.netcdf_layer(part.values, part.grid, part.units, attrs)


# ---------------------------------------------------------------------------
# Which files exist
# ---------------------------------------------------------------------------


def saved(model: Any) -> list[Path]:
    """Return what was downloaded, which is one file for each variable."""
    return [path for path, _ in model._saved_files()]


def partial(model: Any) -> str:
    """Return how the names of files begin while they are downloaded, or nothing."""
    source = next(iter(model.SOURCES.values()))
    if source.prefix.endswith("/"):
        return ""  # Such files are written at once, and never whole.
    return str(model._whole_path(source.url))


def address(source: Any) -> str:
    """Return the address of the list of the files at a source."""
    from urllib.parse import quote

    return f"{source.bucket}/?list-type=2&prefix={quote(source.prefix, safe='')}"


class Listings:
    """Finds out which lead times have files, with few requests."""

    def __init__(self, keep: Callable[[int], Any]) -> None:
        """Begin with nothing."""
        self._known = keep(64)

    def exist(self, models: dict[int, Any], provider: str) -> dict[int, bool]:
        """Return for each lead time of a run if there are files."""
        from herbie.v2._listing import list_all

        sources = {step: model.SOURCES[provider] for step, model in models.items()}
        starts = {source.prefix for source in sources.values()}
        one = next(iter(sources.values()))
        if len(starts) == 1:
            # Files with many times: their names tell which ones.
            names = self._known.get(one.url, lambda: list_all(one.bucket, one.prefix))
            return {
                step: not models[step]._rows(source, names).is_empty()
                for step, source in sources.items()
            }
        folder = one.prefix.rpartition("/")[0] + "/"
        # The names of a lead time start alike, so the server can sum them up. It ends
        # with "M-" for the Met Office, as in 20261231T1200Z-PT0006H00M-.
        found = beginnings(one.bucket, folder, one.prefix[-2:])
        return {step: source.prefix in found for step, source in sources.items()}


def beginnings(bucket: str, folder: str, end: str) -> set[str]:
    """Return how the names of files in a folder begin, up to the first *end*."""
    import html
    from urllib.parse import quote

    from herbie.v2 import _http

    found: set[str] = set()
    more = ""
    while True:
        page = _http.get_text(
            f"{bucket}/?list-type=2&prefix={quote(folder, safe='')}"
            f"&delimiter={quote(end, safe='')}{more}"
        )
        names = re.findall(r"<CommonPrefixes><Prefix>(.*?)</Prefix>", page)
        found.update(map(html.unescape, names))
        token = re.search(r"<NextContinuationToken>(.*?)</NextContinuationToken>", page)
        if token is None:
            return found
        more = f"&continuation-token={quote(html.unescape(token[1]), safe='')}"


# ---------------------------------------------------------------------------
# Python code
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Search:
    """How a script reads a field: one variable, or two for a part of the wind."""

    variables: list[str]
    level: float | None
    factor: float = 1
    turn: str = ""
    """For a part of the wind: how it depends on the direction."""

    def code(self, read: str, herbie: str) -> str:
        """Return the call of the function *read* of a script."""
        level = "" if self.level is None else f", {self.level:g}"

        def one(variable: str) -> str:
            return f'{read}({herbie}, r":{variable}:", "{variable}"{level})'

        text = one(self.variables[0])
        if self.turn:
            text = f"-{text} * np.{self.turn}(np.radians({one(self.variables[1])}))"
        if self.factor != 1:
            text += f" * {self.factor:.10g}"
        return text


def search_of(model: Any, field: dict) -> Search:
    """Return how a script reads a field."""
    files, level = places_of(field["value"])
    names = {row["filename"]: row["variable"] for row in model.inventory().to_dicts()}
    variables = [names[file] for file in files]
    if len(variables) == 2:
        return Search(variables, level, turn="sin" if field["sub"] == 1 else "cos")
    if field["variable"] == "gh":
        return Search(variables, level, 1 / GRAVITY)
    units = "1" if FRACTION.match(variables[0]) else "m"
    return Search(variables, level, scale(variables[0], units)[0])


def searches_of(model: Any, parts: Iterable[dict]) -> tuple[list[str], list[float]]:
    """Return the searches for the files of some fields, and the levels in them."""
    names = {row["filename"]: row["variable"] for row in model.inventory().to_dicts()}
    searches: dict[str, None] = {}
    levels: dict[float, None] = {}
    for part in parts:
        files, level = places_of(part["value"])
        searches |= dict.fromkeys(f":{names[file]}:" for file in files)
        if level is not None:
            levels[level] = None
    return list(searches), sorted(levels, reverse=True)


def reader_code(is_projected: bool, middle: str) -> list[str]:
    """Return the function of a script that reads one field."""
    shift = "" if middle == "0" else f" - {middle}"
    order = (
        ['da = da.sortby(["y", "x"])']
        if is_projected
        else [
            f"west_to_east = (da.longitude{shift} + 180) % 360 - 180",
            'da = da.assign_coords(longitude=west_to_east).sortby(["latitude", "longitude"])',
        ]
    )
    return [
        'sel = None if level is None else {"level": level}',
        "da = H.xarray(search, sel=sel)[name].squeeze()",
        *order,
        "return np.ma.masked_invalid(da.values)",
    ]
