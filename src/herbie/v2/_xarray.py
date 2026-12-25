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
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal

import xarray as xr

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
        with _more_grids(), warnings.catch_warnings():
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

    # Attach CF grid mapping
    for ds in datasets:
        _attach_crs(ds)

    if len(datasets) == 1:
        return datasets[0]

    return _make_datatree(datasets)


_grids_lock = Lock()


@contextmanager
def _more_grids() -> Generator[None]:
    """
    Let cfgrib return Mercator grids with the dimensions y and x.

    It does so for other projections, but gives these, which are used for Hawaii,
    Guam and Puerto Rico, as one long row of points. Its list is only changed for
    a moment, because other code may rely on what cfgrib does by itself.
    """
    import cfgrib.dataset

    known = getattr(cfgrib.dataset, "GRID_TYPES_2D_NON_DIMENSION_COORDS", None)
    with _grids_lock:
        if not isinstance(known, set) or "mercator" in known:
            yield
            return
        known.add("mercator")
        try:
            yield
        finally:
            known.discard("mercator")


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
