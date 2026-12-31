"""
Putting the datasets of cfgrib together, in one Dataset or a tidy DataTree.

cfgrib only joins variables that have exactly the same levels. Models often have
the temperature at more pressure levels than the humidity, for example, so cfgrib
makes a dataset for each list of levels. Here they become one again.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import xarray as xr
from xarray.backends import BackendArray
from xarray.core import indexing

# Coordinates that are spatial, temporal, or structural — not the vertical
# level type that causes cfgrib to split into separate datasets.
_NOT_A_LEVEL = frozenset(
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
_PRESSURE = "isobaricInhPa"


def make_tree(datasets: Sequence[xr.Dataset]) -> xr.Dataset | xr.DataTree:
    """
    Join the datasets of cfgrib, and put what does not fit in one in a DataTree.

    - Variables with several levels of the same kind become one dataset, with all
      of their levels. A variable is NaN at the levels that it does not have.
    - Variables at one pressure level join those with several. At other kinds of
      levels they stay apart, as nobody wants ``t2m`` to have a dimension for the
      height, which is NaN at 80 m.
    """
    groups: list[list[xr.Dataset]] = []
    # Those with several levels come first, as only they can take others in.
    for ds in sorted(datasets, key=lambda ds: _profile(ds) is None):
        for group in groups:
            if _belongs(group, ds):
                group.append(ds)
                break
        else:
            groups.append([ds])

    # As cfgrib sorted them, by the kind of level.
    place = {id(ds): number for number, ds in enumerate(datasets)}
    groups.sort(key=lambda group: min(place[id(ds)] for ds in group))
    joined = [_join(group) for group in groups]
    if len(joined) == 1:
        return joined[0]
    return xr.DataTree.from_dict(_named(joined))


# ── Names ──────────────────────────────────────────────────────────────────


def _named(datasets: Sequence[xr.Dataset]) -> dict[str, xr.Dataset]:
    """
    Give each dataset a name of its own.

    Datasets at the same level have a variable in common, such as the snow now and
    the snow of the last hours. The later ones also get the kind of their fields:
    ``"surface_0"`` and ``"surface_0_accum"``. A number alone would look like a level.
    """
    names: dict[str, xr.Dataset] = {}
    for ds in datasets:
        name = base = _node_name(ds)
        number = 1
        while name in names:
            name = f"{base}_{_kind(ds)}" + (f"_{number}" if number > 1 else "")
            number += 1
        names[name] = ds
    return names


def _node_name(ds: xr.Dataset) -> str:
    """
    Name a DataTree node after its level coordinates.

    These are what kept cfgrib from merging this dataset with the others.

    Rules
    -----
    * Skip coordinates in ``_NOT_A_LEVEL``.
    * For array coordinates (multiple levels, e.g. pressure levels) use the
      coordinate name alone: ``"isobaricInhPa"``.
    * For scalar coordinates (single level, e.g. 2 m AGL) include the value:
      ``"heightAboveGround_2"``.
    * Multiple qualifying coordinates are joined with ``"__"``.
    * Falls back to ``"unknown"`` when no qualifying coordinate is found.
    """
    parts = []
    for name in sorted(ds.coords, key=str):
        if name in _NOT_A_LEVEL:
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
            parts.append(str(name))
    return "__".join(parts) if parts else "unknown"


def _kind(ds: xr.Dataset) -> str:
    """Return what the fields are, such as ``instant``, ``accum`` or ``max``."""
    kinds = {str(v.attrs.get("GRIB_stepType", "")) for v in ds.data_vars.values()}
    return "-".join(sorted(kinds - {""})) or "other"


# ── What belongs together ──────────────────────────────────────────────────


def _level(ds: xr.Dataset) -> str | None:
    """Return the name of the level coordinate, if there is exactly one."""
    names = [str(n) for n in ds.coords if n not in _NOT_A_LEVEL and n != "percentile"]
    return names[0] if len(names) == 1 else None


def _profile(ds: xr.Dataset) -> str | None:
    """Return the name of the level coordinate, if there are several levels."""
    level = _level(ds)
    return level if level is not None and level in ds.dims else None


def _belongs(group: Sequence[xr.Dataset], ds: xr.Dataset) -> bool:
    """Return True if a dataset only differs in its levels from those of a group."""
    first = group[0]
    level = _profile(first)
    if level is None or _level(ds) != level:
        return False
    if level not in ds.dims and level != _PRESSURE:
        return False
    if any(not set(ds.data_vars).isdisjoint(other.data_vars) for other in group):
        return False
    if _attributes(first) != _attributes(ds):
        return False
    if set(first.coords) != set(ds.coords):
        return False
    return all(
        first[name].variable.equals(ds[name].variable)
        for name in first.coords
        if name != level
    )


def _attributes(ds: xr.Dataset) -> dict[Any, Any]:
    return {key: value for key, value in ds.attrs.items() if key != "history"}


# ── Joining ────────────────────────────────────────────────────────────────


def _join(group: Sequence[xr.Dataset]) -> xr.Dataset:
    """Put datasets that only differ in their levels in one."""
    if len(group) == 1:
        return group[0]
    name = _profile(group[0])
    assert name is not None
    # The one with the most levels says how they are described and sorted.
    longest = max(group, key=lambda ds: ds[name].size)
    own = [np.atleast_1d(ds[name].values) for ds in group]
    levels = np.unique(np.concatenate(own))
    if longest[name].values[0] > longest[name].values[-1]:
        levels = levels[::-1]
    place = {level: number for number, level in enumerate(levels.tolist())}

    variables: dict[Any, xr.Variable] = {}
    for ds, values in zip(group, own, strict=True):
        places = np.array([place[level] for level in values.tolist()])
        for key, var in ds.data_vars.items():
            variables[key] = _spread(var.variable, name, places, len(levels), longest)
    old = longest[name].variable
    coords = {key: coord.variable for key, coord in longest.coords.items()}
    coords[name] = xr.Variable(name, levels, old.attrs, old.encoding)
    joined = xr.Dataset(variables, coords, longest.attrs)
    joined.encoding = longest.encoding
    return joined


def _spread(
    var: xr.Variable, name: str, places: np.ndarray, size: int, longest: xr.Dataset
) -> xr.Variable:
    """Return a variable with *size* levels, of which it only has those in *places*."""
    if name in var.dims and np.array_equal(places, np.arange(size)):
        return var
    if name in var.dims:
        dims = var.dims
    else:
        # At the same position as in the other variables.
        other = next(v for v in longest.data_vars.values() if name in v.dims)
        dims = tuple(d for d in other.dims if d == name or d in var.dims)
    array = _WithGaps(var, dims, dims.index(name), places, size)
    # As xr.open_dataset() does it: read when needed, and only once.
    lazy: Any = indexing.LazilyIndexedArray(array)
    lazy = indexing.MemoryCachedArray(indexing.CopyOnWriteArray(lazy))
    return xr.Variable(dims, lazy, var.attrs, var.encoding)


class _WithGaps(BackendArray):
    """
    A variable that is NaN at some levels, and is still only read when needed.

    ``reindex()`` of xarray would read everything at once, which can be many
    gigabytes for a whole file.
    """

    def __init__(
        self,
        var: xr.Variable,
        dims: tuple[Any, ...],
        axis: int,
        places: np.ndarray,
        size: int,
    ) -> None:
        self.var = var
        self.dims = dims
        self.axis = axis
        self.source = np.full(size, -1)
        self.source[places] = np.arange(len(places))
        sizes = {**var.sizes, dims[axis]: size}
        self.shape = tuple(sizes[dim] for dim in dims)
        self.dtype = np.result_type(var.dtype, np.float32)

    def __getitem__(self, key: indexing.ExplicitIndexer) -> Any:
        return indexing.explicit_indexing_adapter(
            key, self.shape, indexing.IndexingSupport.OUTER, self._read
        )

    def _read(self, key: tuple[Any, ...]) -> np.ndarray:
        level = self.dims[self.axis]
        others = dict(zip(self.dims, key, strict=True))
        wanted = self.source[others.pop(level)]
        part = self.var.isel(others)
        # A number as the key removes the dimension.
        kept = [dim for dim in self.dims if dim in part.dims or dim == level]
        axis = kept.index(level)
        there = np.atleast_1d(wanted) >= 0
        sizes = {**part.sizes, level: len(there)}
        values = np.full([sizes[dim] for dim in kept], np.nan, dtype=self.dtype)
        if there.any():
            if level in part.dims:
                found = part.isel({level: np.atleast_1d(wanted)[there]}).values
            else:
                found = np.expand_dims(part.values, axis)
            values[(slice(None),) * axis + (there,)] = found
        return values if np.ndim(wanted) else values.take(0, axis=axis)
