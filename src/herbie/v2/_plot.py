"""
Maps of the fields in a file, as quick as opening them.

``H.plot()`` takes the same search as ``H.xarray()`` and draws a map for each field.
This chooses what goes on each map, reads it, and names the files. ``_draw.py``
draws, and ``_styles.py`` knows which colors and units suit a variable.

Cartopy and Matplotlib are only imported when somebody makes a plot.
"""

from __future__ import annotations

import re
import tempfile
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from importlib.util import find_spec
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, overload

import polars as pl

from herbie.v2 import _http
from herbie.v2._config import plot_settings
from herbie.v2._console import console
from herbie.v2._errors import DataNotFoundError, HerbieError
from herbie.v2._fields import (
    SPEEDS,
    Field,
    Wind,
    best_pressure,
    fields_of,
    is_aloft,
    is_height,
    is_pressure,
    lead_text,
    scale,
    wind_for,
    winds_in,
)
from herbie.v2._inventory import Search, filter_inventory, show_search

if TYPE_CHECKING:
    from cartopy.crs import Projection
    from matplotlib.colors import Colormap
    from matplotlib.figure import Figure

    from herbie.toolbox.cartopy_tools import EasyMap
    from herbie.v2._base import HerbieModel
    from herbie.v2._collection import HerbieCollection, OnError
    from herbie.v2._draw import Look, Picture
    from herbie.v2._layers import Layer
    from herbie.v2._table import Fields

PACKAGES = ("matplotlib", "cartopy", "cmcrameri")


def plot(
    self: HerbieModel | HerbieCollection,
    search: Fields | None = None,
    *,
    combine: bool = True,
    contours: bool | Search | None = None,
    barbs: bool | Search | None = None,
    highs_lows: bool | None = None,
    places: bool | Literal[1, 2, 3, 4, 5] | None = None,
    counties: bool | None = None,
    extent: Any = None,
    crs: Projection | None = None,
    units: str | Sequence[str] | None = None,
    cmap: str | Colormap | None = None,
    vmin: float | None = None,
    vmax: float | None = None,
    theme: str | None = None,
    title: str | None = None,
    logo: bool | None = None,
    ax: Any = None,
    save: bool | str | Path = False,
    dpi: float | None = None,
    sel: Mapping[str, Any] | None = None,
    errors: OnError = "warn",
    translate: bool = True,
    overwrite: bool | None = None,
    verbose: bool | None = None,
) -> Plots:
    """
    Draw a map for each field, with colors and units that suit it.

    It is for a quick look, like the maps of the VS Code extension. Notebooks show the
    maps by themselves; in a script, use ``.show()`` or ``save=True``::

        H.plot("TMP:2 m")
        H.plot(":(TMP:2 m|MSLMA)", places=True, extent=(-115, -105, 36, 43))
        H.inventory().filter(pl.col("level") == "500 mb").plot()

    The data is downloaded and kept, so that the next plot of it is quicker. This needs
    ``pip install 'herbie-data[v2,plot]'``.

    Parameters
    ----------
    search
        Which fields to draw, as for :meth:`inventory`.
    combine
        Draw fields on one map if they belong together:

        - Sea level pressure becomes contours on the other maps.
        - So does the height of a pressure level, on the other maps of that level.
        - Both parts of the wind become its speed, with wind barbs.

        Use False for a map of every field.
    contours
        Contour lines on the maps. By default, those of ``combine``. True also takes
        them from the file if you did not search for them: the height for fields on a
        pressure level, and the sea level pressure for others. A search, such as
        ``":HGT:500 mb"``, adds those fields as lines to every map. False draws none.
    barbs
        Wind barbs on the maps. By default, those of ``combine``. True takes the wind
        from the file, at the level of the field or else at 10 m. A search chooses the
        wind, such as ``":[UV]GRD:850 mb"``. False draws none.
    highs_lows
        Mark the highs (H) and lows (L) of the sea level pressure, which must be in the
        file.
    places
        Write the names of cities. A number from 1, for few, to 5 says how many.
    counties
        Draw the counties of the United States.
    extent
        The part of the map to show: ``(west, east, south, north)`` in degrees,
        ``"CONUS"``, or data of xarray to show the area of its grid.
    crs
        A projection of ``cartopy.crs``. The default is that of the model, where its
        grid points are drawn as they are.
    units
        Units to show, such as ``"F"`` or ``["F", "mph", "in"]``. Each is used for
        the fields that it fits.
    cmap, vmin, vmax
        Other colors, and the values for the first and the last one, in the units that
        are shown. A name can be from Matplotlib, Herbie Paint or Crameri.
    theme
        A theme of ``EasyMap``, such as ``"dark"``.
    title
        Write this above the map instead of the name of the field.
    logo
        Show the logo of Herbie.
    ax
        Draw on this map instead, or on these if there are several. They can be from
        ``EasyMap`` or Cartopy.
    save
        Save the maps as images. True puts them in the folder ``plots`` of
        ``save_dir``, under the same folders as the data, with names made from the file
        and the field. You can also give a folder, or the name of a file for one map;
        its ending chooses the format, such as ``.pdf``.
    dpi
        Dots per inch of the maps, for a larger image.
    sel
        Only for models with NetCDF files: the levels or the area to read, as for
        ``H.xarray()``, such as ``{"level": 500}``.
    errors
        For several files: what to do if one cannot be had. ``"warn"`` leaves it out,
        and ``"raise"`` stops.
    translate, overwrite, verbose
        Same as for :meth:`download`.

    Returns
    -------
    Plots
        All maps, in order. ``plots[0].ax`` is the map to add more to, ``plots.paths``
        are the saved files, and ``plots.save("folder")`` saves them later. With one
        map, ``plots.ax`` and ``plots.fig`` work too.

    Notes
    -----
    The section ``[plot]`` in ``herbie.toml`` sets defaults for ``theme``, ``places``,
    ``counties``, ``highs_lows``, ``units``, ``extent``, ``logo``, ``dpi`` and the
    folder ``save_dir``.
    """
    return _plot(
        self,
        search,
        combine=combine,
        contours=contours,
        barbs=barbs,
        highs_lows=highs_lows,
        units=units,
        title=title,
        ax=ax,
        save=save,
        sel=sel,
        errors=errors,
        translate=translate,
        overwrite=overwrite,
        verbose=verbose,
        look={
            "places": places,
            "counties": counties,
            "extent": extent,
            "theme": theme,
            "logo": logo,
            "dpi": dpi,
            "crs": crs,
            "cmap": cmap,
            "vmin": vmin,
            "vmax": vmax,
        },
    )


def _plot(
    files: HerbieModel | HerbieCollection,
    search: Fields | None,
    *,
    combine: bool,
    contours: bool | Search | None,
    barbs: bool | Search | None,
    highs_lows: bool | None,
    units: str | Sequence[str] | None,
    title: str | None,
    ax: Any,
    save: bool | str | Path,
    sel: Mapping[str, Any] | None,
    errors: OnError,
    translate: bool,
    overwrite: bool | None,
    verbose: bool | None,
    look: Mapping[str, Any],
) -> Plots:
    _require_packages()
    from herbie.v2._collection import HerbieCollection

    settings = plot_settings()
    style = _look(look, settings)
    chosen_units = units_for(units if units is not None else settings["units"])
    several = isinstance(files, HerbieCollection)
    first = files[0] if several else files
    if verbose is None:
        verbose = first.verbose

    parts = _select(files, search, translate=translate, errors=errors)
    marked = settings["highs_lows"] if highs_lows is None else highs_lows
    sheets = [
        sheet
        for model, rows in parts
        for sheet in _sheets(
            _Chosen(model, rows, sel, translate),
            combine=combine,
            contours=contours,
            barbs=barbs,
            highs_lows=marked,
            must=highs_lows is not None,
        )
    ]
    axes = _axes(ax, len(sheets))
    saved = _check_target(save, len(sheets))
    _refuse_too_many(len(sheets), saved=saved)

    varying = files._varying() if several else []
    by_model: dict[int, list[_Sheet]] = {}
    for sheet in sheets:
        by_model.setdefault(id(sheet.model), []).append(sheet)
    readers = [
        _Reader(of_one[0].model, [f for sheet in of_one for f in sheet.fields], sel)
        for of_one in by_model.values()
    ]
    failed = _download(readers, overwrite=overwrite, verbose=verbose)
    if failed:
        if errors == "raise" or len(failed) == len(readers):
            raise failed[0][1]
        assert several
        files._report(failed, "downloaded", stop=False, stacklevel=4)

    keep_open = len(sheets) <= _most_open()
    names = _Names(varying)
    found: list[Plot] = []
    missing = {id(model) for model, _ in failed}
    for reader in readers:
        if id(reader.model) in missing:
            continue
        for sheet in by_model[id(reader.model)]:
            picture = sheet.picture(reader, chosen_units, varying)
            if title is not None:
                picture = replace(picture, title=title)
            where = axes[len(found)] if axes else None
            one = _draw(sheet, picture, style, where, names.of(sheet), settings)
            if saved:
                one.save(None if save is True else str(save))
                if verbose:
                    console.print(f"[dim]Saved → {one.path}[/dim]")
            if not keep_open:
                one.close()
            found.append(one)
        reader.forget()
    return Plots(found)


def _require_packages() -> None:
    missing = [name for name in PACKAGES if find_spec(name) is None]
    if missing:
        raise ImportError(
            f"Plots need {' and '.join(missing)}. Install everything for them with: "
            "pip install 'herbie-data[v2,plot]'"
        )


def _look(given: Mapping[str, Any], settings: Mapping[str, Any]) -> Look:
    """Return how the maps look: what the user gave, or else the settings."""
    from herbie.v2._draw import Look, check_theme

    chosen: dict[str, Any] = {
        name: settings.get(name) if value is None else value
        for name, value in given.items()
    }
    if chosen["places"] not in (False, True, 1, 2, 3, 4, 5):
        raise ValueError("places must be True, False, or a number from 1 to 5.")
    check_theme(chosen["theme"])
    return Look(**chosen)


def units_for(wanted: str | Sequence[str]) -> dict[str, str]:
    """
    Return the unit to show for each kind of quantity.

    >>> units_for(["F", "mph"])
    {'temperature': '°F', 'speed': 'mph'}
    """
    from herbie.v2._styles import UNITS

    spellings = {
        "f": "°f",
        "degf": "°f",
        "c": "°c",
        "degc": "°c",
        "kelvin": "k",
        "knots": "kt",
        "kts": "kt",
        "m/s": "ms-1",
        "ms^-1": "ms-1",
        "km/h": "kmh-1",
        "kph": "kmh-1",
        "inch": "in",
        "inches": "in",
        "mb": "hpa",
        "feet": "ft",
        "miles": "mi",
    }
    found: dict[str, str] = {}
    for text in [wanted] if isinstance(wanted, str) else wanted:
        plain = "".join(str(text).lower().split())
        plain = spellings.get(plain, plain)
        new = {
            kind: unit
            for kind, known in UNITS.items()
            for unit in known
            # "in" is for an amount of rain, and then for its rate as well.
            if "".join(unit.lower().split()) in (plain, f"{plain}h-1")
        }
        if not new:
            every = dict.fromkeys(unit for known in UNITS.values() for unit in known)
            raise ValueError(f"Unknown unit {text!r}. Choose from: {', '.join(every)}.")
        found |= {kind: unit for kind, unit in new.items() if kind not in found}
    return found


# ---------------------------------------------------------------------------
# What to draw
# ---------------------------------------------------------------------------


def _select(
    files: HerbieModel | HerbieCollection,
    search: Fields | None,
    *,
    translate: bool,
    errors: OnError,
) -> list[tuple[HerbieModel, pl.DataFrame]]:
    """Return the fields that match in each file."""
    from herbie.v2._base import HerbieModel

    if isinstance(files, HerbieModel):
        rows = files.inventory(search, translate=translate)
        if rows.is_empty():
            raise files._no_fields(search)
        return [(files, rows)]
    parts = files._select(
        search, unique_fields=False, errors=errors, translate=translate
    )
    if not parts:
        raise files._no_fields(search)
    # Without the columns that only tell the files apart.
    return [(p.model, p.rows.select(p.model._index_df.columns)) for p in parts]


class _Chosen:
    """The fields that the user chose in a file, and the others that can be added."""

    def __init__(
        self,
        model: HerbieModel,
        rows: pl.DataFrame,
        sel: Mapping[str, Any] | None,
        translate: bool,
    ) -> None:
        self.model, self._levels, self._translate = (
            model,
            (sel or {}).get("level"),
            translate,
        )
        self.fields = self._some(rows)
        if not self.fields:
            raise DataNotFoundError(
                f"These fields of {model!r} have no level {self._levels}. Leave out the "
                "level in sel= to see which ones there are."
            )
        self._all: list[Field] | None = None

    def _some(self, rows: pl.DataFrame) -> list[Field]:
        """Return the fields, without the levels of NetCDF files that are not wanted."""
        fields = fields_of(self.model, rows)
        level = self._levels
        if level is None:
            return fields
        if isinstance(level, slice):
            ends = [x for x in (level.start, level.stop) if x is not None]
            low = min(ends) if len(ends) > 1 else level.start
            high = max(ends) if len(ends) > 1 else level.stop
            return [
                f
                for f in fields
                if f.height is None
                or (
                    (low is None or f.height >= low)
                    and (high is None or f.height <= high)
                )
            ]
        wanted = (
            set(map(float, level)) if isinstance(level, Iterable) else {float(level)}
        )
        return [f for f in fields if f.height is None or f.height in wanted]

    @property
    def all(self) -> list[Field]:
        """Every field in the file."""
        if self._all is None:
            self._all = fields_of(self.model, self.model.inventory())
        return self._all

    def find(self, search: Search, what: str) -> list[Field]:
        """Return the fields of another search in the same file."""
        rows, _ = filter_inventory(
            self.model._index_df, search, translate=self._translate
        )
        if rows.is_empty():
            raise DataNotFoundError(
                f"No fields matched {what}={show_search(search)} in {self.model!r}. Use "
                "H.inventory() to see what is available."
            )
        return self._some(rows)


@dataclass
class _Sheet:
    """What goes on one map."""

    field: Field
    """The field in color, or the sea level pressure if there are only lines."""
    wind: Wind | None = None
    """What the speed in color is made from."""
    only_lines: bool = False
    lines: list[Field] = field(default_factory=list)
    barbs: Wind | None = None
    pressure: Field | None = None

    @property
    def model(self) -> HerbieModel:
        return self.field.model

    @property
    def fields(self) -> list[Field]:
        """Return everything that has to be read."""
        found = [*self.lines]
        found += self.wind.fields if self.wind else [self.field]
        found += self.barbs.fields if self.barbs else []
        found += [self.pressure] if self.pressure else []
        return found

    @property
    def title(self) -> str:
        """The name of the field, or of the wind."""
        if self.wind is None or self.wind.polar:
            return self.field.title
        one = replace(self.field, name="Wind speed", level=self.wind.level)
        return one.title

    def picture(
        self, reader: _Reader, units: dict[str, str], varying: Sequence[str]
    ) -> Picture:
        """Read the fields, in the units to show."""
        from herbie.v2._draw import Barbs, Lines, Picture, polar
        from herbie.v2._layers import CONTOURS, Contour, wind_speed
        from herbie.v2._styles import prepare

        about = self.field.about
        if self.wind and not self.wind.polar:
            u, v = (reader.get(one) for one in self.wind.fields)
            one = wind_speed(u, v)
            about |= {"variable": "WIND", "name": "Wind speed", "units": "m s-1"}
        else:
            one = reader.get(self.field)
        style = None
        if not self.only_lines:
            one, style = prepare(one, about, units)

        lines = []
        for item in self.lines:
            source = reader.get(item)
            if is_pressure(item):
                look = CONTOURS["mslp"]
            elif is_height(item):
                look = _height_lines(item)
            elif item.about["name"].lower() == "geopotential height":
                look = CONTOURS["terrain"]
            else:
                source, _ = prepare(source, item.about, units)
                look = Contour(item.title, source.units, 0, "#14532d")
            lines.append(Lines(look, source))
        wind = None
        if self.barbs:
            first, second = (reader.get(one) for one in self.barbs.fields)
            if self.barbs.polar:
                first, second = polar(first, second)
            wind = Barbs(first, second, self.barbs.level)
        return Picture(
            title=self.title,
            when=_when(self.field, varying),
            one=one,
            style=style,
            lines=lines,
            barbs=wind,
            pressure=reader.get(self.pressure) if self.pressure else None,
        )


def _height_lines(item: Field) -> Any:
    """Return the usual steps for the height of a pressure level."""
    from herbie.v2._layers import CONTOURS

    level = float(item.level.split()[0])
    every = 3 if level >= 700 else 6 if level >= 400 else 12
    return replace(CONTOURS["z500"], label=f"{item.level} height", every=every)


def _when(one: Field, varying: Sequence[str]) -> str:
    """Return the model, the run and the valid time for a title."""
    model = one.model
    about = [model.MODEL_NAME]
    for name, value in model.params.items():
        if name == "member" and value is not None:
            about.append(f"member {value}")
        elif name in varying and value is not None:
            about.append(str(value))
    valid = model.date + one.lead
    return (
        f"{' '.join(about)}   Run {model.date:%Y-%m-%d %H:%M} UTC   "
        f"{lead_text(one.lead)}   Valid {valid:%a %Y-%m-%d %H:%M} UTC"
    )


def _sheets(
    chosen: _Chosen,
    *,
    combine: bool,
    contours: bool | Search | None,
    barbs: bool | Search | None,
    highs_lows: bool,
    must: bool,
) -> list[_Sheet]:
    """Decide which maps to draw for a file, and what goes on each."""
    fields = chosen.fields
    winds = winds_in(fields) if combine else []
    # One map for each wind, even if a file tells it in two ways.
    shared: dict[tuple, _Sheet] = {}
    for wind in sorted(winds, key=lambda wind: wind.polar):
        speed = _speed_of(wind, fields)
        both = None if wind.polar or speed else wind
        sheet = _Sheet(speed or wind.first, wind=both, barbs=wind)
        sheet = shared.get(speed.key, sheet) if speed else sheet
        for one in [*wind.fields, *([speed] if speed else [])]:
            shared[one.key] = sheet
    sheets: list[_Sheet] = []
    for one in fields:
        sheet = shared.get(one.key) or _Sheet(one, only_lines=is_pressure(one))
        if not any(sheet is other for other in sheets):
            sheets.append(sheet)

    if combine and contours is not False:
        sheets = _put_together(sheets)
    _add_lines(sheets, chosen, contours)
    _add_barbs(sheets, chosen, barbs)
    if highs_lows:
        for sheet in sheets:
            shown = [f for f in [sheet.field, *sheet.lines] if is_pressure(f)]
            sheet.pressure = next(iter(shown), best_pressure(chosen.all, sheet.field))
            if sheet.pressure is None and must:
                raise DataNotFoundError(
                    f"{chosen.model!r} has no sea level pressure, which highs_lows "
                    "needs. Another product of this model may have it."
                )
    return sheets


def _speed_of(wind: Wind, fields: Sequence[Field]) -> Field | None:
    """Return the field with the speed of the same wind, if it was chosen too."""
    first = wind.first
    if wind.polar:
        return first
    return next(
        (
            one
            for one in fields
            if one.variable in SPEEDS
            and (one.moment, one.level, one.time, one.extra)
            == (first.moment, first.level, first.time, first.extra)
        ),
        None,
    )


def _put_together(sheets: list[_Sheet]) -> list[_Sheet]:
    """Turn the pressure, and heights, into lines on the other maps."""
    done: set[int] = set()
    for sheet in sheets:
        if sheet.only_lines or is_height(sheet.field):
            continue
        near = [s for s in sheets if s.field.moment == sheet.field.moment]
        for other in near:
            same = other.field.level == sheet.field.level
            if is_height(other.field) and same:
                sheet.lines.append(other.field)
                done.add(id(other))
                break
        if best := best_pressure((s.field for s in near), sheet.field):
            sheet.lines.append(best)
            done |= {id(s) for s in near if s.field is best}
    for sheet in sheets:  # Without another map, a height has both.
        if is_height(sheet.field):
            sheet.lines.insert(0, sheet.field)
    return [sheet for sheet in sheets if id(sheet) not in done]


def _add_lines(
    sheets: Iterable[_Sheet], chosen: _Chosen, contours: bool | Search | None
) -> None:
    """Add the contours that the user asked for."""
    found: list[Field] = []
    if contours is not None and not isinstance(contours, bool):
        found = chosen.find(contours, "contours")
    for sheet in sheets:
        if sheet.only_lines:
            sheet.lines.append(sheet.field)
        if contours is True:
            one = sheet.field
            heights = [
                f
                for f in chosen.all
                if is_height(f) and f.level == one.level and f.moment == one.moment
            ]
            best = heights[0] if heights else best_pressure(chosen.all, one)
            if best is None:
                wanted = "height" if is_aloft(one) else "sea level pressure"
                raise DataNotFoundError(
                    f"{chosen.model!r} has no {wanted} for contours. Choose a field of "
                    "this file, as in contours=':TMP:850 mb', or another product."
                )
            found = [best]
        sheet.lines += [
            f
            for f in found
            if f.moment == sheet.field.moment
            and f.key not in {line.key for line in sheet.lines}
        ]


def _add_barbs(
    sheets: Iterable[_Sheet], chosen: _Chosen, barbs: bool | Search | None
) -> None:
    """Add the wind barbs that the user asked for, or remove those of `combine`."""
    if barbs is None:
        return
    winds: list[Wind] = []
    if barbs is not False:
        every = chosen.all if barbs is True else chosen.find(barbs, "barbs")
        winds = winds_in(every)
        if not winds:
            where = "the file" if barbs is True else f"barbs={show_search(barbs)}"
            raise DataNotFoundError(
                f"Wind barbs need both parts of the wind, and {where} does not have "
                "them at the same level. An example is barbs=':[UV]GRD:10 m'."
            )
    for sheet in sheets:
        if barbs is True:
            sheet.barbs = sheet.barbs or wind_for(sheet.field, winds)
        else:
            same = [w for w in winds if w.first.moment == sheet.field.moment]
            sheet.barbs = wind_for(sheet.field, same) or next(iter(same), None)


# ---------------------------------------------------------------------------
# Limits on what can be drawn
# ---------------------------------------------------------------------------


def _most_open() -> int:
    import matplotlib as mpl

    return int(mpl.rcParams["figure.max_open_warning"]) or 1000


def _refuse_too_many(count: int, *, saved: bool) -> None:
    if count > _most_open() and not saved:
        raise ValueError(
            f"This would open {count} maps. Choose fewer fields, such as "
            "H.plot(':TMP:2 m'), or save the maps as files with save=True."
        )


def _axes(ax: Any, count: int) -> list[Any]:
    """Return the maps of the user as a list, or nothing if there are none."""
    if ax is None:
        return []
    if hasattr(ax, "axes") and hasattr(ax, "fig"):  # An EasyMapGrid
        ax = ax.axes
    found = list(ax.flat) if hasattr(ax, "flat") else ax
    found = list(found) if isinstance(found, (list, tuple)) else [found]
    found = [getattr(one, "ax", one) for one in found]
    if len(found) < count:
        raise ValueError(
            f"This makes {count} maps, and ax= has {len(found)}. Choose fewer fields, "
            "or give as many maps, such as EasyMap.subplots(1, 3)."
        )
    return found


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _download(
    readers: Sequence[_Reader], *, overwrite: bool | None, verbose: bool
) -> list[tuple[HerbieModel, HerbieError]]:
    """Get the data of all maps first, and return what failed."""
    from rich.progress import track

    alone = len(readers) == 1

    def get(reader: _Reader) -> HerbieError | None:
        try:
            reader.download(overwrite=overwrite, verbose=verbose and alone)
        except HerbieError as error:
            return error
        return None

    with ThreadPoolExecutor(8) as pool:
        results = list(
            track(
                pool.map(get, readers),
                description="[cyan]Downloading files",
                total=len(readers),
                console=console,
                transient=True,
                disable=alone or not verbose,
            )
        )
    return [
        (reader.model, error)
        for reader, error in zip(readers, results, strict=True)
        if error is not None
    ]


class _Reader:
    """Reads the fields of one file, each only once."""

    def __init__(
        self,
        model: HerbieModel,
        fields: Iterable[Field],
        sel: Mapping[str, Any] | None,
    ) -> None:
        from herbie.v2._netcdf import NetCDFModel

        self.model = model
        self._fields = list({one.key: one for one in fields}.values())
        self._sel = {k: v for k, v in (sel or {}).items() if k != "level"}
        self._is_netcdf = isinstance(model, NetCDFModel)
        if sel and not self._is_netcdf:
            raise ValueError(
                f"sel= is only for models with NetCDF files, and {model.MODEL_NAME} has "
                "GRIB files. Use extent= to show a part of the map."
            )
        self._layers: dict[tuple, Layer] = {}
        self._files: dict[str, Any] = {}
        self._places: dict[tuple[str, int], tuple[Path, int, int]] = {}

    def download(self, *, overwrite: bool | None, verbose: bool) -> None:
        """Get everything with few requests."""
        if self._is_netcdf:
            self._read_netcdf(overwrite=overwrite, verbose=verbose)
        else:
            self._find_messages(overwrite=overwrite, verbose=verbose)

    def get(self, one: Field) -> Layer:
        """Return a field as a layer."""
        if one.key not in self._layers:
            read = self._from_netcdf if self._is_netcdf else self._from_grib
            try:
                self._layers[one.key] = read(one)
            except ValueError as error:
                error.add_note(f"This was for {one.title} in {self.model!r}.")
                raise
        return self._layers[one.key]

    def forget(self) -> None:
        """Free the memory."""
        self._layers.clear()
        self._files.clear()

    # ── GRIB ───────────────────────────────────────────────────────────────

    def _find_messages(self, *, overwrite: bool | None, verbose: bool) -> None:
        """Download the messages, and find out where they are in the file."""
        from herbie.v2._inventory import create_download_groups

        columns = ["source", "start_byte", "end_byte"]
        wanted = pl.DataFrame(
            [{c: one.row.get(c) for c in columns} for one in self._fields],
            schema={"source": pl.String, "start_byte": pl.Int64, "end_byte": pl.Int64},
        ).unique()
        index = self.model._index_df
        rows = index.join(wanted, on=["source", "start_byte"], how="semi")
        rows = rows.select(columns).unique(["source", "start_byte"], keep="first")
        if not any(map(_http.is_remote, rows["source"])) and not overwrite:
            # The whole file is here, so nothing has to be copied.
            for source, start, end in rows.iter_rows():
                length = None if end is None else end - start + 1
                self._places[source, start] = (Path(source), start, length or 0)
            return
        # The order in which they are written.
        rows = index.join(rows, on=["source", "start_byte"], how="semi")
        order = [
            (source, start)
            for _, source, first, last in create_download_groups(rows).iter_rows()
            for start in rows.filter(
                pl.col("source") == source,
                pl.col("start_byte") >= first,
                True if last is None else pl.col("start_byte") <= last,
            )["start_byte"]
            .unique()
            .sort()
        ]
        lengths = {
            (source, start): None if end is None else end - start + 1
            for source, start, end in rows.select(columns).iter_rows()
        }
        path = self.model.download(rows, overwrite=overwrite, verbose=verbose)
        position = 0
        for key in order:
            start, length = _message_at(path, position, lengths[key])
            self._places[key] = (path, start, length)
            position = start + length

    def _from_grib(self, one: Field) -> Layer:
        from herbie.v2 import _xarray
        from herbie.v2._layers import NO_RADAR, READ_KEYS, layer

        path, start, length = self._places[one.row["source"], one.row["start_byte"]]
        if not length:
            start, length = _message_at(path, start, None)
        with tempfile.TemporaryDirectory() as folder, path.open("rb") as file:
            file.seek(start)
            message = Path(folder, "field.grib2")
            message.write_bytes(file.read(length))
            keys = [*_xarray._CFGRIB_READ_KEYS, *READ_KEYS]
            data = _xarray.load_xarray(message, backend_kwargs={"read_keys": keys})
            arrays = [array.load() for array in _arrays(data)]
            data.close()
        if not arrays:
            raise ValueError("The file has no field that can be shown.")
        # A message can hold several fields, such as both parts of the wind.
        found = arrays[min(one.row.get("submessage") or 1, len(arrays)) - 1]
        if len(arrays) > 1:
            letter = re.sub(r"[\d_]|Wind", "", one.variable)[:1].lower()
            found = next(
                (a for a in arrays if str(a.name).lower()[:1] == letter), found
            )
        if self.model.MODEL_NAME == "MRMS":
            found = found.where(~found.isin(NO_RADAR))
        return layer(found)

    # ── NetCDF ─────────────────────────────────────────────────────────────

    def _read_netcdf(self, *, overwrite: bool | None, verbose: bool) -> None:
        """Read each file once, with all the levels that are needed."""
        model: Any = self.model
        levels: dict[str, list[float]] = {}
        for one in self._fields:
            found = levels.setdefault(one.row["filename"], [])
            if one.height is not None:
                found.append(one.height)
        for name, heights in levels.items():
            sel = self._sel | ({"level": sorted(set(heights))} if heights else {})
            data = model.xarray(
                pl.col("filename") == name,
                sel=sel or None,
                overwrite=overwrite,
                verbose=verbose,
            )
            self._files[name] = _arrays(data)[0]

    def _from_netcdf(self, one: Field) -> Layer:
        import numpy as np

        from herbie.v2._layers import netcdf_layer

        found = self._files[one.row["filename"]]
        if one.height is not None:
            for name in ("isobaricInhPa", "heightAboveGround"):
                if name in found.dims:
                    found = found.sel({name: one.height}, method="nearest")
        found = found.squeeze()
        factor, units = scale(str(found.name), str(found.attrs.get("units", "")))
        values = np.asarray(found.values, "float32") * np.float32(factor)
        return netcdf_layer(values, found, units)


def _arrays(data: Any) -> list[Any]:
    """Return every field in what xarray opened."""
    if hasattr(data, "subtree"):
        return [a for node in data.subtree for a in node.dataset.data_vars.values()]
    return list(data.data_vars.values())


def _message_at(path: Path, position: int, known: int | None) -> tuple[int, int]:
    """Return where the next GRIB message of a file starts, and its length."""
    from herbie.v2._headers import message_length

    with path.open("rb") as file:
        file.seek(position)
        head = file.read(1 << 16)
        begin = head.find(b"GRIB")
        if begin < 0:
            raise ValueError(
                f"{path} does not have all the fields that were asked for. Use "
                "overwrite=True to download it again."
            )
        length = message_length(head[begin : begin + 16]) or known
        if length is None:
            length = path.stat().st_size - position - begin
    return position + begin, length


# ---------------------------------------------------------------------------
# Names of files
# ---------------------------------------------------------------------------


def _check_target(save: bool | str | Path, count: int) -> bool:
    """Return whether to save the maps, if that is possible."""
    if isinstance(save, bool) or save is None:
        return bool(save)
    path = Path(save).expanduser()
    if not path.suffix or path.is_dir():
        return True
    from matplotlib.backend_bases import FigureCanvasBase

    known = FigureCanvasBase.get_supported_filetypes()
    if path.suffix[1:].lower() not in known:
        raise ValueError(
            f"{path.name} does not end like an image. Use one of these endings: "
            f"{', '.join(sorted(known))}."
        )
    if count > 1:
        raise ValueError(
            f"This makes {count} maps, which cannot all be {path.name}. Give a folder "
            "instead, or choose one field."
        )
    return True


def _default_folder(model: HerbieModel) -> Path:
    """Return the folder for plots, with the same folders in it as for the data."""
    base = plot_settings()["save_dir"]
    base = Path(base) if base else model.save_dir / "plots"
    try:
        return base / model.local_path.parent.relative_to(model.save_dir)
    except ValueError:
        return base


class _Names:
    """Makes a different name for every map."""

    def __init__(self, varying: Sequence[str]) -> None:
        self._varying, self._used = varying, Counter[tuple[Path, str]]()

    def of(self, sheet: _Sheet) -> str:
        """
        Return the name of the file with the variable and the level.

        An example is ``20261220_hrrr.t12z.wrfsfcf06__TMP__2_m_above_ground``.
        """
        from herbie.v2._collection import _name_part

        one, model = sheet.field, sheet.model
        parts = [self._stem(one)]
        parts.append("WIND" if sheet.wind else one.variable)
        parts.append(sheet.wind.level if sheet.wind else one.level)
        parts += [one.details, one.time if one.period else ""]
        when = one.row.get("forecast_time")
        if when is not None and one.lead != model.valid_date - model.date:
            parts.append("" if one.period else lead_text(one.lead))
        for name in self._varying:
            value = _name_part(model.params.get(name))
            if value.lower() not in parts[0].lower():
                parts.append(f"{name}-{value}")
        text = "__".join(filter(None, map(_name_part, parts)))
        key = _default_folder(model), text
        self._used[key] += 1
        return text if self._used[key] == 1 else f"{text}__{self._used[key]}"

    @staticmethod
    def _stem(one: Field) -> str:
        """Return the name of the file, with the date of the run if it lacks that."""
        from herbie.v2._netcdf import NetCDFModel

        model = one.model
        if isinstance(model, NetCDFModel):
            hours = (model.valid_date - model.date).total_seconds() / 3600
            return f"{model.MODEL_NAME}.{model.date:%Y%m%d%H}.f{hours:03g}"
        stem = re.sub(
            r"\.(grib2?|grb2?|gb2|bin)$", "", model.local_path.name, flags=re.IGNORECASE
        )
        if not re.search(rf"(?<!\d)0*{model.step}(?!\d)", stem):
            stem += f".f{model.step:03d}"
        day = f"{model.date:%Y%m%d}"
        return stem if day in stem else f"{day}_{stem}"


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------


def _draw(
    sheet: _Sheet,
    picture: Picture,
    look: Look,
    ax: Any,
    name: str,
    settings: Mapping[str, Any],
) -> Plot:
    from herbie.v2._draw import draw

    fig, axes, on = draw(picture, look, ax)
    return Plot(
        title=picture.title,
        name=f"{name}.png",
        folder=_default_folder(sheet.model),
        dpi=look.dpi or settings["dpi"] or 150,
        _drawn=(fig, axes, on),
    )


@dataclass
class Plot:
    """One map of ``H.plot()``."""

    title: str
    """The field that it shows."""
    name: str
    """A name for the file, made from that of the data and the field."""
    folder: Path
    """Where it is saved by default."""
    dpi: float = 150
    """Dots per inch of a saved image."""
    path: Path | None = None
    """Where it was saved."""
    _drawn: tuple[Figure, Any, EasyMap] | None = None

    def _get(self, which: int) -> Any:
        if self._drawn is None:
            raise ValueError(
                "This map was closed to free memory, as there were many. "
                + (f"Its image is {self.path}." if self.path else "")
            )
        return self._drawn[which]

    @property
    def fig(self) -> Figure:
        """The figure of Matplotlib."""
        return self._get(0)

    @property
    def ax(self) -> Any:
        """The axes of Cartopy, to add more to the map."""
        return self._get(1)

    @property
    def map(self) -> EasyMap:
        """The EasyMap, to add more elements, as in ``plot.map.ROADS()``."""
        return self._get(2)

    def save(
        self, where: Path | str | None = None, *, dpi: float | None = None
    ) -> Path:
        """
        Save the map, and return the file.

        *where* is a file or a folder. Without it, the map goes to the folder for plots,
        which is ``plots`` in ``save_dir`` unless ``herbie.toml`` says otherwise.
        """
        path = self.folder if where is None else Path(where).expanduser()
        if path.is_dir() or not path.suffix or where is None:
            path /= self.name
        path.parent.mkdir(parents=True, exist_ok=True)
        # The colors of a dark figure, whatever the settings of Matplotlib are.
        self.fig.savefig(path, dpi=dpi or self.dpi, facecolor=self.fig.get_facecolor())
        self.path = path
        return path

    def close(self) -> None:
        """Free the memory of the figure."""
        if self._drawn is not None:
            import matplotlib.pyplot as plt

            plt.close(self._drawn[0])
            self._drawn = None

    def __repr__(self) -> str:
        """Return the title, and the file if there is one."""
        return f"<Plot: {self.title}{f' ({self.path})' if self.path else ''}>"


class Plots(Sequence[Plot]):
    """
    The maps that ``H.plot()`` made, as a list.

    Each has the figure ``.fig``, the axes ``.ax`` and the EasyMap ``.map``. If there
    is only one map, they work here as well::

        plot = H.plot("TMP:2 m")
        plot.ax.scatter(-111.9, 40.8, transform=ccrs.PlateCarree())
        plot.save()
    """

    def __init__(self, plots: Iterable[Plot]) -> None:
        self._plots = list(plots)

    def __len__(self) -> int:
        """Return the number of maps."""
        return len(self._plots)

    @overload
    def __getitem__(self, place: int) -> Plot: ...
    @overload
    def __getitem__(self, place: slice) -> Plots: ...
    def __getitem__(self, place: int | slice) -> Plot | Plots:
        """Return one map, or several."""
        found = self._plots[place]
        return Plots(found) if isinstance(found, list) else found

    def __iter__(self) -> Iterator[Plot]:
        """Go through the maps."""
        return iter(self._plots)

    def _only(self, what: str) -> Plot:
        if len(self) != 1:
            raise ValueError(
                f"There are {len(self)} maps. Use plots[0].{what}, or go through them "
                "with a loop."
            )
        return self._plots[0]

    @property
    def fig(self) -> Figure:
        """The figure, if there is one map."""
        return self._only("fig").fig

    @property
    def ax(self) -> Any:
        """The axes, if there is one map."""
        return self._only("ax").ax

    @property
    def map(self) -> EasyMap:
        """The EasyMap, if there is one map."""
        return self._only("map").map

    @property
    def paths(self) -> list[Path]:
        """The images that were saved."""
        return [plot.path for plot in self if plot.path is not None]

    def save(
        self, where: Path | str | None = None, *, dpi: float | None = None
    ) -> list[Path]:
        """Save every map in a folder, by default the one for plots."""
        if where is not None and len(self) > 1 and Path(where).suffix:
            raise ValueError(
                f"There are {len(self)} maps, which cannot all be {where}. Give a "
                "folder instead."
            )
        return [plot.save(where, dpi=dpi) for plot in self]

    def show(self) -> None:
        """Open windows with the maps, in a script. Notebooks show them by themselves."""
        import matplotlib.pyplot as plt

        plt.show()

    def __repr__(self) -> str:
        """List the maps."""
        lines = [
            f"  {plot.title}{f' → {plot.path}' if plot.path else ''}" for plot in self
        ]
        count = f"{len(self)} map{'' if len(self) == 1 else 's'}"
        return "\n".join([f"<Plots: {count}>", *lines])
