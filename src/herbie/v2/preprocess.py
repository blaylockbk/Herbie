"""
Change data before it is saved or opened, for example to keep only a region.

Weather models cover a continent or the world, and a GRIB message can only be
downloaded whole. If you need a small part, ``preprocess`` cuts it out of each file
right after the download, so that the rest takes no place on your disk or in memory::

    from herbie.v2 import HRRR
    from herbie.v2.preprocess import earth_relative, region

    utah = region((-114, -109, 37, 42))

    H = HRRR("2026-12-20", step=range(19))
    H.download(":TMP:2 m", preprocess=utah)
    H.write_grib("utah.grib2", ":TMP:2 m", preprocess=utah)
    H.xarray(":TMP:2 m", preprocess=utah)
    H.xarray(":[UV]GRD:10 m", preprocess=[utah, earth_relative()])

There are two kinds:

- **Steps for GRIB files**, from this module. They need the ``wgrib2`` command, and
  work with ``download()``, ``write_grib()`` and ``xarray()``. Names that Herbie makes
  up for files say which steps were used.
- **Functions for Datasets**, which you write yourself. They take an
  :class:`xarray.Dataset` and return one, and only work with ``xarray()``::

      H.xarray(":TMP:2 m", preprocess=lambda ds: ds.sel(latitude=slice(42, 37)))
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from herbie.wgrib2 import wgrib2

if TYPE_CHECKING:
    import xarray as xr

__all__ = ["GribStep", "earth_relative", "region", "regrid", "wind_speed_direction"]


@dataclass(frozen=True)
class GribStep:
    """
    One change to a GRIB file.

    Use :func:`region` and the other functions of this module to get one. To make your
    own, write a function that reads the GRIB file ``path`` and writes ``output``::

        def smaller(path, output, bits):
            wgrib2.run(path, "-set_grib_max_bits", bits, "-set_grib_type", "c3",
                       "-grib_out", output)

        H.download(":TMP:", preprocess=GribStep("smaller", smaller, {"bits": 12}))

    Parameters
    ----------
    name
        What the step does, as a part of a file name.
    function
        Called with the path of a file, ``output=`` and the options.
    options
        Arguments for the function. A file that was made with other options is not
        used again, but Herbie does not notice a change in the function itself.
    label
        What is added to names of files. Default: the name, and a code for the options.
    needs_wgrib2
        Check that wgrib2 is installed before anything is downloaded.
    """

    name: str
    function: Callable[..., Any]
    options: Mapping[str, Any] = field(default_factory=dict)
    label: str = ""
    needs_wgrib2: bool = False

    def __post_init__(self) -> None:
        """Make up a label."""
        label = self.label or self.name
        if self.options and not self.label:
            text = repr(sorted(self.options.items()))
            code = hashlib.blake2b(text.encode(), digest_size=4).hexdigest()
            label = f"{self.name}-{code}"
        if set(label) & set('/\\:*?"<>| '):
            raise ValueError(f"{label!r} cannot be a part of a file name.")
        object.__setattr__(self, "label", label)


Function = Callable[["xr.Dataset"], "xr.Dataset"]
Preprocess = GribStep | Function | Sequence[GribStep | Function]
"""What ``xarray()`` takes. The other methods only take GRIB steps."""


# ---------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------


def region(extent: Sequence[float]) -> GribStep:
    """
    Keep only a box of longitudes and latitudes.

    The values at the grid points stay as they are. On a map projection, such as that
    of the HRRR, the result is the smallest rectangle of grid points that holds the
    whole box, so it also has some points outside of it. Latitudes always go from south
    to north, also if the original has them the other way, as the GFS and IFS do.

    Parameters
    ----------
    extent
        ``(lon_min, lon_max, lat_min, lat_max)``. Longitudes can be -180 to 180 or
        0 to 360, and the box can cross the 180th meridian: ``(170, -170, 50, 60)``.

    Examples
    --------
    >>> H.download(":TMP:2 m", preprocess=region((-114, -109, 37, 42)))
    """
    box = _extent(extent)
    west, east, south, north = box
    sides = [_degrees(west, "EW"), _degrees(east, "EW")]
    sides += [_degrees(south, "NS"), _degrees(north, "NS")]
    return GribStep(
        "region",
        _region,
        {"extent": box},
        label="-".join(["region", *sides]),
        needs_wgrib2=True,
    )


def earth_relative() -> GribStep:
    """
    Turn winds so that U is to the east and V to the north.

    On a map projection, such as that of the HRRR, they often point along the rows and
    columns of the grid. The search must find both U and V. Other fields stay as they
    are.

    Examples
    --------
    >>> H.download(":[UV]GRD:10 m", preprocess=earth_relative())
    """
    return GribStep("earth_relative", wgrib2.earth_relative, needs_wgrib2=True)


def wind_speed_direction() -> GribStep:
    """
    Replace U and V by the speed and direction of the wind.

    The search must find both U and V. **All other fields are left out.** The speed is
    ``WIND``, in m/s, and ``WDIR`` is the direction that the wind comes from, in
    degrees from north.

    Examples
    --------
    >>> H.download(":[UV]GRD:10 m", preprocess=wind_speed_direction())
    """
    return GribStep(
        "wind_speed_direction", wgrib2.wind_speed_direction, needs_wgrib2=True
    )


def regrid(
    *,
    extent: Sequence[float] | None = None,
    spacing: float | None = None,
    like: Path | str | None = None,
    grid: Sequence[str] | None = None,
    interpolation: Literal["bilinear", "bicubic", "neighbor", "budget"] = "bilinear",
) -> GribStep:
    """
    Interpolate to another grid.

    Choose it with ``extent`` and ``spacing``, with ``like``, or with ``grid``. Winds in
    the result are relative to the earth, and the search must find both U and V. Points
    outside of the original grid have no value.

    Parameters
    ----------
    extent, spacing
        The box of a latitude-longitude grid, ``(lon_min, lon_max, lat_min, lat_max)``,
        and the degrees between its points. It must be wider than 1 degree of longitude.
    like
        A GRIB2 file with the grid that you want.
    grid
        A grid in the three words of ``wgrib2 -new_grid``.
    interpolation
        Use ``"neighbor"`` for categories, such as the type of precipitation, and
        ``"budget"`` for precipitation and much coarser grids.

    Examples
    --------
    >>> box = (-114, -109, 37, 42)
    >>> H.download(":TMP:2 m", preprocess=regrid(extent=box, spacing=0.05))
    """
    if (extent is None) != (spacing is None):
        raise ValueError("extent and spacing must be used together.")
    if (extent is not None) + (like is not None) + (grid is not None) != 1:
        raise ValueError("Use extent and spacing, or like, or grid.")
    options: dict[str, Any] = {"interpolation": interpolation}
    if extent is not None and spacing is not None:
        options |= {"extent": _extent(extent), "spacing": float(spacing)}
    if grid is not None:
        options["grid"] = tuple(grid)
    label = ""
    if like is not None:
        file = Path(like).expanduser().resolve(strict=True)
        options["like"] = str(file)
        # Another file with the same name can have another grid.
        about = {**options, "changed": file.stat().st_mtime_ns}
        label = GribStep("regrid", wgrib2.regrid, about).label
    return GribStep("regrid", wgrib2.regrid, options, label=label, needs_wgrib2=True)


def _region(path: Path, *, output: Path, extent: tuple[float, ...]) -> None:
    wgrib2.subset(path, extent=extent, output=output)


def _extent(extent: Sequence[float]) -> tuple[float, ...]:
    """Check an extent now, and not only after a download."""
    box = tuple(float(side) for side in extent)
    if len(box) != 4:
        raise ValueError("extent must be (lon_min, lon_max, lat_min, lat_max).")
    west, east, south, north = box
    if not (-90 <= south < north <= 90):
        raise ValueError(
            f"The latitudes {south:g} and {north:g} are not possible. extent must be "
            "(lon_min, lon_max, lat_min, lat_max)."
        )
    if not (-180 <= west <= 360 and -180 <= east <= 360) or west == east:
        raise ValueError(
            f"The longitudes {west:g} and {east:g} are not possible. extent must be "
            "(lon_min, lon_max, lat_min, lat_max)."
        )
    return box


def _degrees(value: float, signs: str) -> str:
    """Write -114.5 as ``114.5W``."""
    return f"{abs(value)!r}".removesuffix(".0") + signs[value < 0]


# ---------------------------------------------------------------------------
# For the methods of the models
# ---------------------------------------------------------------------------


def split(
    preprocess: Preprocess | None, method: str
) -> tuple[list[GribStep], list[Function]]:
    """Return the steps for GRIB files and those for Datasets, or say what is wrong."""
    if preprocess is None:
        return [], []
    items = list(preprocess) if isinstance(preprocess, (list, tuple)) else [preprocess]
    steps: list[GribStep] = []
    functions: list[Function] = []
    for item in items:
        if isinstance(item, GribStep):
            if functions:
                raise ValueError(
                    f"The step {item.name!r} changes the GRIB file, so it must come "
                    "before the functions for Datasets."
                )
            steps.append(item)
        elif name := next((n for n in __all__ if item is globals()[n]), None):
            raise TypeError(f"Call {name}(...) to make a step.")
        elif callable(item):
            functions.append(item)
        else:
            raise TypeError(
                f"preprocess={item!r} is not possible. Use a step of "
                "herbie.v2.preprocess, such as region(extent)"
                + (", or a function for a Dataset." if method == "xarray" else ".")
            )
    if functions and method != "xarray":
        raise TypeError(
            f"{method}() saves GRIB files, so it takes the steps of "
            "herbie.v2.preprocess, such as region(extent). Functions for Datasets "
            "only work with xarray()."
        )
    if any(step.needs_wgrib2 for step in steps) and wgrib2.wgrib2 is None:
        hint = (
            " Without it, use a function for a Dataset, as in "
            "H.xarray(search, preprocess=lambda ds: ds.sel(...))."
        )
        raise FileNotFoundError(
            f"The step {steps[0].name!r} needs the wgrib2 command, which was not found. "
            "On Linux and macOS, install it with 'pixi global install wgrib2' and "
            f"restart Python. It is not available for Windows.{hint}"
        )
    return steps, functions


def suffix(steps: Sequence[GribStep]) -> str:
    """Return what the steps add to the name of a file."""
    return "".join(f"__{step.label}" for step in steps)


def run_steps(steps: Sequence[GribStep], path: Path, output: Path) -> None:
    """Write *output*, which is *path* after all steps."""
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".steps-") as folder:
        for number, step in enumerate(steps, start=1):
            new = output if number == len(steps) else Path(folder) / f"{number}.grib2"
            try:
                step.function(path, output=new, **step.options)
            except Exception as error:
                error.add_note(f"This happened in the step {step.name!r}.")
                raise
            path = new


def apply(
    functions: Sequence[Function], data: xr.Dataset | xr.DataTree
) -> xr.Dataset | xr.DataTree:
    """Call the functions with a Dataset, or with that of each node of a DataTree."""
    import xarray as xr

    def change(ds: xr.Dataset, name: str) -> xr.Dataset:
        for function in functions:
            try:
                ds = function(ds)
            except Exception as error:
                error.add_note(f"This happened in a function of preprocess{name}.")
                raise
            if not isinstance(ds, xr.Dataset):
                raise TypeError(
                    "A function of preprocess must return a Dataset, not "
                    f"{type(ds).__name__}."
                )
        return ds

    if not functions:
        return data
    if isinstance(data, xr.Dataset):
        return change(data, "")
    return xr.DataTree.from_dict(
        {
            node.path: change(node.to_dataset(), f", for the node {node.path!r}")
            for node in data.subtree
            if node.has_data
        }
    )
