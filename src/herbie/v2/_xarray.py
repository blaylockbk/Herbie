"""
xarray loading for Herbie v2.

Dispatches on source type:
  GribSource / EccodesGribSource  →  cfgrib
  ZarrSource                      →  xarray.open_zarr
  DirectorySource                 →  cfgrib (after downloading matching files)

Public API
----------
load_xarray(local_file, *, engine, backend_kwargs) → xr.Dataset | xr.DataTree
open_zarr(source) → xr.Dataset
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal
from zlib import crc32

import numpy as np
import xarray as xr

from herbie.v2._contents import name_of
from herbie.v2._inventory import abbreviation, threshold

if TYPE_CHECKING:
    from herbie.v2._sources import ZarrCatalogEntry, ZarrSource


_CFGRIB_READ_KEYS = [
    "parameterName",
    "parameterUnits",
    "stepRange",
    "uvRelativeToGrid",
    "shapeOfTheEarth",
    "orientationOfTheGridInDegrees",
    "southPoleOnProjectionPlane",
    "LaDInDegrees",
    "LoVInDegrees",
    "Latin1InDegrees",
    "Latin2InDegrees",
    "latitudeOfSouthernPoleInDegrees",
    "longitudeOfSouthernPoleInDegrees",
    "radius",
    "earthMajorAxisInMetres",
    "earthMinorAxisInMetres",
]

# Coordinates that are spatial, temporal, or structural — not the vertical
# level type that causes cfgrib to split into separate datasets.
_SPLIT_SKIP_COORDS = frozenset(
    {
        "latitude",
        "longitude",
        "x",
        "y",
        "time",
        "step",
        "valid_time",
        "gribfile_projection",
        "number",  # ensemble member
        "realization",
    }
)


def _node_name(ds: xr.Dataset) -> str:
    """
    Name a DataTree node after its level coordinates.

    These are what kept cfgrib from merging this dataset with the others.

    Rules
    -----
    * Skip coordinates in ``_SPLIT_SKIP_COORDS``.
    * For array coordinates (multiple levels, e.g. pressure levels) use the
      coordinate name alone: ``"isobaricInhPa"``.
    * For scalar coordinates (single level, e.g. 2 m AGL) include the value:
      ``"heightAboveGround_2"``.
    * Multiple qualifying coordinates are joined with ``"__"``.
    * Falls back to ``"unknown"`` when no qualifying coordinate is found.
    """
    parts = []
    for name in sorted(ds.coords):
        if name in _SPLIT_SKIP_COORDS:
            continue
        coord = ds.coords[name]
        if coord.ndim == 0:
            raw = coord.values.item()
            val_str = (
                str(int(raw))
                if isinstance(raw, float) and raw.is_integer()
                else str(raw)
            )
            parts.append(f"{name}_{val_str}")
        else:
            parts.append(name)
    return "__".join(parts) if parts else "unknown"


def _make_datatree(datasets: list[xr.Dataset]) -> xr.DataTree:
    """
    Put cfgrib datasets in a DataTree, with nodes named after their level.

    Duplicate names (rare but possible) are disambiguated with a ``_N`` suffix.
    """
    mapping: dict[str, xr.Dataset] = {}
    seen: dict[str, int] = {}
    for ds in datasets:
        name = _node_name(ds)
        if name in mapping:
            seen[name] = seen.get(name, 1) + 1
            name = f"{name}_{seen[name]}"
        mapping[name] = ds
    return xr.DataTree.from_dict(mapping)


def join_options(
    names: list[str], parts: dict[tuple, xr.Dataset | xr.DataTree]
) -> xr.Dataset | xr.DataTree:
    """
    Join data that differs in the model options *names*.

    Values of one option, with the same fields on the same grid, become a
    dimension. Anything else becomes a DataTree with a branch for each.
    """
    datasets = [
        ds.drop_vars("number", errors="ignore")
        for ds in parts.values()
        if isinstance(ds, xr.Dataset)
    ]
    if len(names) == 1 and len(datasets) == len(parts) and _same_shape(datasets):
        values = [key[0] for key in parts]
        if len({type(value) for value in values}) > 1:
            values = [str(value) for value in values]
        joined = xr.concat(
            datasets,
            dim=xr.DataArray(values, dims=names[0], name=names[0]),
            join="outer",
            coords="minimal",
            compat="override",
            combine_attrs="drop_conflicts",
        )
        # A run or step that the first part lacks has no valid time yet.
        if {"valid_time", "time", "step"} <= set(joined.coords):
            attrs = joined["valid_time"].attrs
            joined = joined.assign_coords(valid_time=joined["time"] + joined["step"])
            joined["valid_time"].attrs = attrs
        return joined

    branches: dict[str, xr.Dataset] = {}
    for key, ds in parts.items():
        branch = "__".join(
            str(value) if len(names) == 1 else f"{name}={value}"
            for name, value in zip(names, key, strict=True)
        ).replace("/", "-")
        if isinstance(ds, xr.Dataset):
            branches[branch] = ds
        else:
            for node in ds.subtree:
                branches[f"{branch}/{node.path.strip('/')}".rstrip("/")] = (
                    node.to_dataset()
                )
    return xr.DataTree.from_dict(branches)


def _same_shape(datasets: list[xr.Dataset]) -> bool:
    """Return True if all have the same fields, levels and grid."""

    def fixed(ds: xr.Dataset) -> dict[str, xr.DataArray]:
        skip = {"time", "step", "valid_time", "gribfile_projection"}
        return {str(k): c.variable for k, c in ds.coords.items() if k not in skip}

    first = datasets[0]
    # A lone run or step is a plain coordinate, which can only be shared.
    alone = [name for name in ("time", "step") if name not in first.dims]
    return all(
        set(ds.data_vars) == set(first.data_vars)
        and fixed(ds).keys() == fixed(first).keys()
        and all(c.equals(fixed(first)[k]) for k, c in fixed(ds).items())
        and all(
            name not in ds.dims
            and (name in ds.coords) == (name in first.coords)
            and (name not in ds.coords or ds[name].equals(first[name]))
            for name in alone
        )
        and all(name in ds.dims for name in ("time", "step") if name not in alone)
        for ds in datasets
    )


def load_xarray(
    local_file: Path,
    *,
    engine: Literal["cfgrib", "gribberish"] = "cfgrib",
    backend_kwargs: dict | None = None,
) -> xr.Dataset | xr.DataTree:
    """
    Open a local GRIB file (or subset file) with an xarray backend.

    ``cfgrib`` returns a Dataset for one hypercube or a DataTree for multiple
    hypercubes. ``gribberish`` always opens the file as a DataTree.

    ``backend_kwargs`` are passed to ``cfgrib.open_datasets`` for the
    cfgrib engine and to ``xarray.open_datatree`` for gribberish.
    """
    if engine == "gribberish":
        if find_spec("gribberish") is None:
            raise ImportError(
                "The gribberish engine is optional. Install it with "
                "`pip install 'herbie-data[gribberish]'` (requires Python 3.12+)."
            )
        return xr.open_datatree(
            local_file,
            engine="gribberish",
            **(backend_kwargs or {}),
        )

    if engine != "cfgrib":
        raise ValueError(
            f"Unknown xarray engine {engine!r}. Choose 'cfgrib' or 'gribberish'."
        )

    import cfgrib

    bk = dict(backend_kwargs or {})
    bk.setdefault("indexpath", "")
    bk.setdefault("read_keys", _CFGRIB_READ_KEYS)
    bk.setdefault("errors", "raise")

    try:
        with _better_cfgrib() as hidden, warnings.catch_warnings():
            # cfgrib does not yet name the defaults of xarray that will change.
            warnings.filterwarnings("ignore", category=FutureWarning, module="cfgrib")
            datasets = cfgrib.open_datasets(
                local_file,
                backend_kwargs=bk,
                decode_timedelta=True,
            )
    except Exception as error:
        error.add_note(
            "cfgrib cannot read this file. It may work with engine='gribberish', "
            "after: pip install 'herbie-data[gribberish]'"
        )
        raise

    datasets = [_finish(ds) for ds in datasets]
    if hidden:
        warnings.warn(
            f"{len(hidden)} fields are missing here, because cfgrib cannot tell them from "
            "others with the same variable, level and time. Open them separately "
            "with a search that matches only them, or use engine='gribberish'.",
            UserWarning,
            stacklevel=3,
        )

    if len(datasets) == 1:
        return datasets[0]

    return _make_datatree(datasets)


# ---------------------------------------------------------------------------
# What cfgrib does not do by itself
# ---------------------------------------------------------------------------

_cfgrib_lock = Lock()
_PERCENTILE, _PROBABILITY, _STATISTIC = (6, 10), (5, 9), (2, 12)
"""Product definition templates of GRIB2, for a moment and for a period."""
_STATISTICS = {
    2: ("std", "Standard deviation"),
    3: ("std", "Normalized standard deviation"),
    4: ("spread", "Spread"),
    7: ("iqr", "Interquartile range"),
    8: ("min", "Minimum"),
    9: ("max", "Maximum"),
}
"""What an ensemble was reduced to. The mean keeps the name of the variable."""
_MARK = "herbie_percentile"


@contextmanager
def _better_cfgrib() -> Generator[set[str]]:
    """
    Let cfgrib tell apart fields that it otherwise takes for the same.

    Yields a set, which holds a code for each field that is still left out.

    - Variables without a name in ecCodes are all called ``unknown``, and of those
      at the same level only one is kept. Here they get NCEP's abbreviation.
    - Percentiles, and probabilities of several thresholds, look like repetitions
      of one field. Here percentiles become a dimension, and the threshold becomes
      a part of the variable's name. So does the kind of statistic, such as the
      spread of an ensemble.
    - Mercator grids, used for Hawaii, Guam and Puerto Rico, become one long row of
      points. Here they have the dimensions y and x, as other projections do.
    - The seconds of a radar scan are cut off, with an error message for each.
    - Finding the latitudes and longitudes of a radar mosaic takes several seconds.

    cfgrib is only changed for a moment, because other code may rely on what it does
    by itself.
    """
    dataset: Any = import_module("cfgrib.dataset")

    grids: Any = getattr(dataset, "GRID_TYPES_2D_NON_DIMENSION_COORDS", None)
    keys: Any = import_module("cfgrib.cfmessage").COMPUTED_KEYS
    read_attributes = dataset.read_data_var_attrs
    build_coordinates = dataset.build_geography_coordinates
    build_variable = dataset.build_variable_components
    hidden: set[str] = set()

    def attributes(first: Any, extra_keys: list[str]) -> dict[str, Any]:
        return read_attributes(first, extra_keys) | _attributes(first)

    def coordinates(first: Any, *args: Any, **kwargs: Any) -> Any:
        large = _read(first, "numberOfPoints", 0) > _LARGE_GRID
        return build_coordinates(_Quick(first) if large else first, *args, **kwargs)

    def variable(index: Any, *args: Any, **kwargs: Any) -> Any:
        parts = build_variable(index, *args, **kwargs)
        hidden.update(_hidden_fields(index, parts[1].data.field_id_index))
        return parts

    with _cfgrib_lock:
        before = dict(keys)
        add_grid = isinstance(grids, set) and "mercator" not in grids
        if add_grid:
            grids.add("mercator")
        keys.update({name: (read, _read_only) for name, read in _READERS.items()})
        dataset.read_data_var_attrs = attributes
        dataset.build_geography_coordinates = coordinates
        dataset.build_variable_components = variable
        try:
            yield hidden
        finally:
            dataset.build_variable_components = build_variable
            dataset.read_data_var_attrs = read_attributes
            dataset.build_geography_coordinates = build_coordinates
            keys.clear()
            keys.update(before)
            if add_grid:
                grids.discard("mercator")


def _read_only(*_args: Any) -> None:
    raise NotImplementedError("Herbie only reads GRIB files.")


def _must_read(message: Any, key: str) -> Any:
    """Return what ecCodes says, without the changes made here, or raise KeyError."""
    from cfgrib.messages import Message

    # cfgrib often hands over a message wrapped in another object.
    return Message.__getitem__(getattr(message, "context", message), key)


def _read(message: Any, key: str, default: Any = None) -> Any:
    try:
        return _must_read(message, key)
    except KeyError:
        return default


_LARGE_GRID = 5_000_000


class _Quick:
    """A field on a large latitude-longitude grid, whose axes need no searching."""

    def __init__(self, message: Any) -> None:
        self._message = message

    def __getitem__(self, key: str) -> Any:
        axis = {
            "distinctLatitudes": ("latitude", "Ny"),
            "distinctLongitudes": ("longitude", "Nx"),
        }.get(key)
        if axis is None or self._message["gridType"] != "regular_ll":
            return self._message[key]
        name, count = axis
        first = self._message[f"{name}OfFirstGridPointInDegrees"]
        last = self._message[f"{name}OfLastGridPointInDegrees"]
        if name == "longitude" and first > last:
            return self._message[key]
        return np.linspace(first, last, self._message[count])


def _numbers(message: Any) -> str:
    keys = ("discipline", "parameterCategory", "parameterNumber")
    return "-".join(str(_read(message, key, "")) for key in keys)


def _is_unnamed(message: Any) -> bool:
    return _read(message, "shortName") == "unknown" and _read(message, "edition") == 2


def _event(message: Any) -> str | None:
    """Return which event a probability is for, such as ``> 0.254``."""
    if _read(message, "productDefinitionTemplateNumber") not in _PROBABILITY:
        return None
    # Some variables are probabilities by definition, and have the right name.
    if (
        _read(message, "centre") == "ecmf"
        or "probab" in _known_name(message)[1].lower()
    ):
        return None

    def get(key: str) -> str | None:
        value = _read(message, key)
        return None if value is None else str(value)

    return threshold(get)


def _known_name(message: Any) -> tuple[str, str, str]:
    """Return the variable's short name, name and units."""
    if not _is_unnamed(message):
        name = _read(message, "cfVarName", "unknown")
        if name in ("unknown", "undef"):
            name = _read(message, "shortName", "unknown")
        return name, _read(message, "name", ""), _read(message, "units", "")
    number = _numbers(message)
    short = abbreviation(number, _read(message, "centre"))
    if short is None:
        return "var_" + number.replace("-", "_"), "unknown", "unknown"
    name, units = name_of(short, ("mrms", "ndfd", "ncep"))
    return short, name or short, units or "unknown"


def _attributes(message: Any) -> dict[str, Any]:
    """Return the attributes of a variable that cfgrib would not get right."""
    found: dict[str, Any] = {"GRIB_paramId": _must_read(message, "paramId")}
    event, statistic = _event(message), _statistic(message)
    special = event or statistic or _is_percentile(message)
    if not special and not _is_unnamed(message):
        return found
    short, name, units = _known_name(message)
    if _is_unnamed(message):
        found["GRIB_shortName"] = short
    if event is not None:
        words = event.replace(">", "gt").replace("<", "lt").replace(" ", "_")
        short = f"{short}_prob_{words}"
        name, units = f"Probability of {name} {event} {units}", "%"
    if statistic is not None:
        short = f"{short}_{statistic[0]}"
        name = f"{statistic[1]} of {name}"
    if _is_percentile(message):
        found[_MARK] = True
        short = f"{short}_percentile"
        name = f"Percentiles of {name}"
    return found | {
        "GRIB_cfVarName": short,
        "GRIB_name": name,
        "GRIB_units": units,
    }


def _statistic(message: Any) -> tuple[str, str] | None:
    """Return a short and a long name, unless it is a mean or a single value."""
    if _read(message, "productDefinitionTemplateNumber") not in _STATISTIC:
        return None
    return _STATISTICS.get(_read(message, "derivedForecast"))


def _is_percentile(message: Any) -> bool:
    return _read(message, "productDefinitionTemplateNumber") in _PERCENTILE


def _param_id(message: Any) -> int:
    """Return a number for the variable; cfgrib joins all fields with the same."""
    number = _must_read(message, "paramId")
    kind = (
        _is_unnamed(message),
        _event(message),
        _is_percentile(message),
        _statistic(message),
    )
    if not any(kind):
        return number
    return 10**9 + crc32(f"{number} {_numbers(message)} {kind}".encode())


def _member(message: Any) -> Any:
    if _is_percentile(message):
        return _read(message, "percentileValue")
    return _must_read(message, "number")


def _data_time(message: Any) -> int:
    if not _read(message, "second", 0):
        return _must_read(message, "dataTime")
    return _read(message, "hour") * 100 + _read(message, "minute")


def _time(message: Any) -> int:
    from cfgrib.cfmessage import from_grib_date_time

    return from_grib_date_time(message) + _read(message, "second", 0)


_READERS: dict[str, Callable[[Any], Any]] = {
    "paramId": _param_id,
    "number": _member,
    "dataTime": _data_time,
    "time": _time,
}


def _finish(ds: xr.Dataset) -> xr.Dataset:
    """Tidy a dataset made by cfgrib, and describe its grid."""
    marks = [var.attrs.pop(_MARK, False) for var in ds.data_vars.values()]
    if any(marks) and "number" in ds.coords:
        ds = ds.rename(number="percentile")
        ds["percentile"].attrs = {"long_name": "percentile", "units": "%"}
    _attach_crs(ds)
    return ds


def _hidden_fields(index: Any, places: Mapping[Any, Sequence[Any]]) -> set[str]:
    """
    Return the descriptions of fields that share their place with another one.

    cfgrib then keeps one of them and says nothing. Real repetitions, which some
    models have, are left out.
    """
    shown = {ids[0] for ids in places.values()}
    every = [item for _, ids in index.field_ids_index for item in ids]
    if len(every) == len(shown):
        return set()

    def description(item: Any) -> str:
        return str(_read(index.get_field(item), "md5Section4"))

    others = {description(item) for item in every if item not in shown}
    return others - {description(item) for item in shown}


def _attach_crs(ds: xr.Dataset) -> None:
    """Attach a ``gribfile_projection`` coordinate with CF grid mapping attrs."""
    try:
        cf_params = _get_cf_crs(ds)
    # Data without a map projection is still worth returning.
    except Exception:  # noqa: BLE001
        cf_params = {}

    ds.coords["gribfile_projection"] = None
    ds.coords["gribfile_projection"].attrs = cf_params

    for var in list(ds):
        ds[var].attrs.setdefault("grid_mapping", "gribfile_projection")


def _get_cf_crs(ds: xr.Dataset) -> dict[str, Any]:
    """
    Describe the grid with the attributes of the CF conventions.

    Return an empty dictionary for a grid that they cannot describe.
    """
    for var in ds.data_vars:
        attrs = ds[var].attrs
        if "GRIB_gridType" in attrs:
            break
    else:
        return {}

    def get(key: str) -> Any:
        return attrs[f"GRIB_{key}"]

    kind = get("gridType")
    if kind in ("regular_ll", "regular_gg"):
        return {"grid_mapping_name": "latitude_longitude"}
    if kind == "lambert":
        grid = {
            "grid_mapping_name": "lambert_conformal_conic",
            "standard_parallel": [get("Latin1InDegrees"), get("Latin2InDegrees")],
            "longitude_of_central_meridian": get("LoVInDegrees"),
            "latitude_of_projection_origin": get("LaDInDegrees"),
        }
    elif kind == "polar_stereographic":
        south = attrs.get("GRIB_southPoleOnProjectionPlane") == 1
        grid = {
            "grid_mapping_name": "polar_stereographic",
            "straight_vertical_longitude_from_pole": get(
                "orientationOfTheGridInDegrees"
            ),
            "latitude_of_projection_origin": -90.0 if south else 90.0,
            "standard_parallel": get("LaDInDegrees"),
        }
    elif kind == "mercator":
        # Any central longitude is right; the middle keeps the map in one piece.
        longitude = ds["longitude"]
        middle = (float(longitude.min()) + float(longitude.max())) / 2
        grid = {
            "grid_mapping_name": "mercator",
            "longitude_of_projection_origin": round(middle, 6),
            "standard_parallel": get("LaDInDegrees"),
        }
    elif kind == "rotated_ll":
        # GRIB gives the south pole of the rotated grid, CF the north pole.
        grid = {
            "grid_mapping_name": "rotated_latitude_longitude",
            "grid_north_pole_latitude": -get("latitudeOfSouthernPoleInDegrees"),
            "grid_north_pole_longitude": round(
                get("longitudeOfSouthernPoleInDegrees") % 360 - 180, 6
            ),
        }
    else:
        return {}
    return grid | _earth(attrs)


def _earth(attrs: Mapping[Any, Any]) -> dict[str, float]:
    """Return the size of the Earth that the grid was made with."""
    names = [f"GRIB_earth{axis}AxisInMetres" for axis in ("Major", "Minor")]
    for keys in (names, ["GRIB_radius"] * 2):
        sizes = [attrs.get(key) for key in keys]
        # Some files have a value that cannot be right.
        sizes = [x for x in sizes if isinstance(x, (int, float)) and 6.3e6 < x < 6.4e6]
        if len(sizes) == 2:
            break
    else:
        sizes = [6371229.0] * 2  # the usual one of NCEP
    return {"semi_major_axis": float(sizes[0]), "semi_minor_axis": float(sizes[1])}


def open_zarr(source: ZarrSource) -> xr.Dataset:
    """Open a ZarrSource as an xarray Dataset."""
    return xr.open_zarr(
        source.url,
        consolidated=source.consolidated,
        storage_options=source.storage_options or None,
        **source.open_kwargs,
    )


def open_zarr_catalog(
    entry: ZarrCatalogEntry,
    **extra_kwargs,
) -> xr.Dataset:
    """
    Open a ``ZarrCatalogEntry`` as an ``xr.Dataset``.

    If the entry has a ``store_factory``, it is called with ``extra_kwargs``
    (e.g. ``date=``, ``variable=``, ``level=``).  If the factory returns an
    ``xr.Dataset`` it is handed back directly; otherwise its return value is
    treated as a zarr store and passed to ``xr.open_zarr``.

    Any remaining ``extra_kwargs`` that are not consumed by the factory are
    merged into the entry's ``open_kwargs`` and forwarded to ``xr.open_zarr``.
    """
    if entry.store_factory is not None:
        result = entry.store_factory(**extra_kwargs)
        if isinstance(result, xr.Dataset):
            return result
    else:
        result = entry.url

    with warnings.catch_warnings():
        if "chunks" not in extra_kwargs:
            # About the choice of xarray, so there is nothing the user can do.
            warnings.filterwarnings("ignore", "The specified chunks separate")
        return xr.open_zarr(
            result,
            consolidated=entry.consolidated,
            storage_options=entry.storage_options or None,
            **{**entry.open_kwargs, **extra_kwargs},
        )
