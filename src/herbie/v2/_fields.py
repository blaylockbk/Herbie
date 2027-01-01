"""
The fields of an inventory in words, and which of them belong together on a map.

Every kind of inventory has its own columns. Here each row becomes a :class:`Field`
with the same few texts, and each level of a NetCDF file becomes one as well.

``H.plot()`` uses this, and the VS Code extension uses the part about NetCDF files.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import polars as pl

from herbie.v2._contents import _centres, _level
from herbie.v2._variables import name_of

if TYPE_CHECKING:
    from herbie.v2._base import HerbieModel

# ---------------------------------------------------------------------------
# NetCDF files
# ---------------------------------------------------------------------------

#: The names of the Met Office that are not good English once the underscores are gone.
NAMES = {
    "cloud_amount_of_total_cloud": "Total cloud cover",
    "cloud_amount_of_high_cloud": "High cloud cover",
    "cloud_amount_of_medium_cloud": "Medium cloud cover",
    "cloud_amount_of_low_cloud": "Low cloud cover",
    "cloud_amount_of_total_convective_cloud": "Convective cloud cover",
    "cloud_amount_below_1000ft_ASL": "Cloud cover below 1000 ft above sea level",
    "cloud_amount": "Cloud cover",
    "temperature_of_dew_point": "Dew point temperature",
    "height_of_orography": "Geopotential height",
    "landsea_mask": "Land-sea mask",
    "wind_vertical_velocity": "Vertical velocity",
    "height_AGL_at_cloud_base_where_cloud_cover_2p5_oktas": "Height of the cloud base "
    "above ground, where clouds cover 2.5 oktas",
    "height_AGL_at_freezing_level": "Height of the freezing level above ground",
    "height_AGL_at_wet_bulb_freezing_level": "Height of the wet-bulb freezing level "
    "above ground",
}
_AT_LEVEL = re.compile(
    r"_(on_(pressure|height)_levels|at_(\d+m|screen_level|surface|tropopause"
    r"|mean_sea_level))$"
)
_HOURS = re.compile(r"_(max|min|mean|accumulation)_(\d+)h$")
_KINDS = {"max": "max", "min": "min", "mean": "ave", "accumulation": "acc"}

WATER = re.compile(r"^(precipitation|rainfall|snowfall|hail_fall|snow_depth_water)_")
"""Given as the depth of liquid water in m, or in m/s. Others use kg m-2, which is mm."""
FRACTION = re.compile("^(relative_humidity|cloud_amount|fog_fraction)")


def title_of(variable: str) -> str:
    """
    Return a readable name for a variable of the Met Office.

    >>> title_of("wind_gust_at_10m_max_1h")
    'Wind gust'
    """
    plain = _HOURS.sub("", variable)
    if variable != plain and "_accumulation_" in variable:
        plain += "_accumulation"
    plain = _AT_LEVEL.sub("", plain)
    for known in (variable, plain):
        if known in NAMES:
            return NAMES[known]
    if found := re.match("(CAPE|CIN)_(.+)", plain):
        kind = "available potential energy" if found[1] == "CAPE" else "inhibition"
        where = "" if found[2] == "surface" else f", {found[2].replace('_', ' ')}"
        return f"Convective {kind}{where}"
    if plain == "pressure" and variable.endswith("mean_sea_level"):
        return "Pressure reduced to mean sea level"
    words = plain.replace("_", " ")
    return words[:1].upper() + words[1:]


def scale(variable: str, units: str) -> tuple[float, str]:
    """
    Return by what to multiply the values of a file, and the units they then have.

    These are the units that GRIB files have, which the colors and formulas expect.
    """
    units = units.replace("**", "").strip()
    if units == "1" and FRACTION.match(variable):
        return 100, "%"
    if WATER.match(variable) and units in ("m", "m s-1"):
        return 1000, "kg m-2" if units == "m" else "kg m-2 s-1"
    if units == "m" and variable.startswith(("geopotential_height", "height_of_orog")):
        return 1, "gpm"
    return 1, {"(0-1)": "0-1", "degrees": "°", "1": "0-1"}.get(units, units)


def time_of(variable: str, name: str, model: Any) -> str:
    """Return the time as in an index file of NOAA, such as "5-6 hour acc fcst"."""
    minutes = round(model._lead.total_seconds() / 60)
    kind, hours = "", 1
    if found := _HOURS.search(variable):
        kind, hours = _KINDS[found[1]], int(found[2])
    else:
        # The short forecasts of ERA5 have values for the last hour.
        product = model.params.get("product")
        kind = {"accumu": "acc", "meanflux": "ave"}.get(product, "")
        if product == "minmax":
            kind = "min" if name.lower().startswith("minimum") else "max"
    first, unit = minutes - hours * 60, "min"
    if minutes % 60 == 0:
        minutes, first, unit = minutes // 60, first // 60, "hour"
    if kind and first >= 0:
        return f"{first}-{minutes} {unit} {kind} fcst"
    return f"{minutes} {unit} fcst" if minutes else "anl"


def levels_in(model: Any, row: dict) -> list[tuple[str, float | None]]:
    """Return the levels of a file: how other models write them, and their numbers."""
    kind = row.get("level") or ""
    levels = model.LEVELS.get(row["variable"]) or model.LEVELS.get(kind)
    if not levels:
        # The geopotential of the ground is a constant, and others look for it there.
        ground = row["variable"] in ("z", "height_of_orography")
        return [("surface" if ground else kind, None)]
    end = "hPa" if "pressure" in kind else "m above ground"
    return [(f"{level:g} {end}", level) for level in levels]


# ---------------------------------------------------------------------------
# Fields
# ---------------------------------------------------------------------------

_DETAIL = re.compile(r"field_\d+|threshold|number|member|percentile|probability|type")
_PERIOD = re.compile(r"(\d+)-(\d+) (min|hour|day)\w* (\w+)")
_MOMENT = re.compile(r"(\d+) (min|hour|day)")
_UNITS = {
    "min": timedelta(minutes=1),
    "hour": timedelta(hours=1),
    "day": timedelta(days=1),
}
_STATISTICS = {
    "acc": "accumulation",
    "ave": "average",
    "max": "maximum",
    "min": "minimum",
}


@dataclass(frozen=True)
class Field:
    """One field of a file, with the same texts for every kind of inventory."""

    model: HerbieModel
    row: Mapping[str, Any]
    """The row of the inventory."""
    variable: str
    level: str
    time: str
    """Such as ``6 hour fcst`` or ``0-6 hour acc fcst``, if the inventory tells it."""
    extra: str
    """What else tells fields apart, such as a threshold."""
    name: str
    """A readable name; empty if it is not known."""
    units: str
    height: float | None = None
    """The level in a NetCDF file that has several."""

    @property
    def key(self) -> tuple:
        """What no other field of the same file has."""
        return (
            self.row["source"],
            self.row["start_byte"],
            self.row.get("submessage") or 1,
            self.height,
        )

    @property
    def moment(self) -> tuple:
        """The same for fields that can be on one map."""
        when = self.row.get("forecast_time")
        return id(self.model), when if isinstance(when, timedelta) else None

    @property
    def lead(self) -> timedelta:
        """The lead time. Some files have several."""
        when = self.row.get("forecast_time")
        if isinstance(when, timedelta):
            return when
        if found := _PERIOD.match(self.time):
            return int(found[2]) * _UNITS[found[3]]
        if found := _MOMENT.match(self.time):
            return int(found[1]) * _UNITS[found[2]]
        return self.model.valid_date - self.model.date

    @property
    def period(self) -> str:
        """Such as ``F05–F06 accumulation``, or nothing for one moment."""
        found = _PERIOD.match(self.time)
        if found is None:
            return ""
        first, last = (int(found[i]) * _UNITS[found[3]] for i in (1, 2))
        what = _STATISTICS.get(found[4], found[4])
        return f"{lead_text(first)}–{lead_text(last)} {what}"

    @property
    def details(self) -> str:
        """Such as ``member 5`` or a threshold, for a title."""
        found = []
        for column, value in self.row.items():
            if value is None or value == "" or column == "type":
                continue
            if column in ("number", "member"):
                found.append(f"member {value}")
            elif column == "percentile":
                found.append(f"percentile {value}")
            elif _DETAIL.fullmatch(column) and not str(value).startswith("ENS="):
                found.append(str(value))
        return ", ".join(found)

    @property
    def about(self) -> dict[str, str]:
        """What the choice of units and colors depends on."""
        return {
            "variable": self.variable,
            "level": self.level,
            "extra": self.extra,
            "name": self.name,
            "units": self.units,
        }

    @property
    def title(self) -> str:
        """The variable and the level, as in ``Temperature, 2 m above ground``."""
        name = self.name or self.variable
        name = name[:1].upper() + name[1:]
        # The names of ECMWF have the height, and the level only says "surface".
        told = self.level == "surface" and re.search(r"\d+ m(et(re|er)s?)?\b", name)
        level = "" if told else self.level
        return ", ".join(filter(None, [name, level, self.details, self.period]))


def lead_text(lead: timedelta) -> str:
    """Return a lead time as in ``F06``, or ``F05:45``."""
    minutes = round(lead / timedelta(minutes=1))
    rest = f":{minutes % 60:02d}" if minutes % 60 else ""
    return f"F{minutes // 60:02d}{rest}"


def fields_of(model: HerbieModel, rows: pl.DataFrame) -> list[Field]:
    """Return the fields of an inventory of one file."""
    from herbie.v2._netcdf import NetCDFModel

    if isinstance(model, NetCDFModel):
        return list(_netcdf_fields(model, rows))
    rows = rows.with_columns(_level(rows).alias("_level"))
    centres = _centres(rows)
    details = [c for c in rows.columns if _DETAIL.fullmatch(c)]
    result = []
    for row in rows.iter_rows(named=True):
        variable = row.get("variable") or row.get("param") or row.get("filename") or "?"
        name, units = name_of(variable, centres)
        time = row.get("forecast_time")
        result.append(
            Field(
                model=model,
                row=row,
                variable=variable,
                level=row["_level"] or "",
                time=time if isinstance(time, str) else "",
                extra=" ".join(str(row[c]) for c in details if row[c]),
                name=name,
                units=units,
            )
        )
    return result


def _netcdf_fields(model: Any, rows: pl.DataFrame) -> Iterator[Field]:
    """Return a field for each level of each file."""
    for row in rows.iter_rows(named=True):
        name = row.get("name") or title_of(row["variable"])
        for level, number in levels_in(model, row):
            yield Field(
                model=model,
                row=row,
                variable=row["variable"],
                level=level,
                time=time_of(row["variable"], name, model),
                extra="",
                name=name,
                units=(row.get("units") or "").replace("**", ""),
                height=number,
            )


# ---------------------------------------------------------------------------
# Which fields belong together
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Wind:
    """Two fields that tell the wind at one level."""

    first: Field
    second: Field
    level: str
    polar: bool = False
    """Whether they are its speed and its direction, and not the parts u and v."""

    @property
    def fields(self) -> tuple[Field, Field]:
        """Both fields."""
        return self.first, self.second


_PARTS = {
    "UGRD": ("VGRD", ""),
    "u": ("v", ""),
    "10u": ("10v", "10 m above ground"),
    "100u": ("100v", "100 m above ground"),
    "200u": ("200v", "200 m above ground"),
    "WindU": ("WindV", ""),
}
"""Both parts of the wind for NCEP, ECMWF and Canada, and the height if the name has it."""

_POLAR = {
    "WIND": "WDIR",
    "ws": "wdir",
    "WindSpeed": "WindDir",
    "wind_speed_at_10m": "wind_direction_at_10m",
    "wind_speed_on_pressure_levels": "wind_direction_on_pressure_levels",
    "wind_speed_on_height_levels": "wind_direction_on_height_levels",
}
"""The speed and the direction."""

SPEEDS = {*_POLAR, "10si"}


def winds_in(fields: Iterable[Field]) -> list[Wind]:
    """Return the winds that are complete."""
    fields = list(fields)

    def key(field: Field, variable: str) -> tuple:
        return field.moment, variable, field.level, field.time, field.extra

    known = {key(field, field.variable): field for field in fields}
    found = []
    for field in fields:
        other, level = _PARTS.get(field.variable, ("", ""))
        if second := known.get(key(field, other)):
            found.append(Wind(field, second, level or field.level))
        elif second := known.get(key(field, _POLAR.get(field.variable, ""))):
            found.append(Wind(field, second, field.level, polar=True))
    return found


def wind_for(field: Field, winds: Sequence[Wind]) -> Wind | None:
    """Return the wind at the level of a field, or else near the ground."""
    same = [wind for wind in winds if wind.first.moment == field.moment]
    levels = [field.level]
    if not is_aloft(field):
        levels += ["10 m above ground", "AGL-10m"]
    for level in levels:
        at_level = [wind for wind in same if wind.level == level]
        if at_level:
            # The same member, and the wind at one moment rather than an average.
            return min(
                at_level,
                key=lambda wind: (
                    wind.first.extra != field.extra,
                    wind.polar,
                    bool(wind.first.period),
                ),
            )
    return None


def is_aloft(field: Field) -> bool:
    """Return True for a field on a pressure level."""
    return bool(re.fullmatch(r"[\d.]+ (mb|hPa)", field.level))


_PRESSURE = ("MSLMA", "PRMSL", "msl", "MSLET")
"""Sea level pressure, the best one for contours first."""


def is_pressure(field: Field) -> bool:
    """Return True for the sea level pressure."""
    if field.variable in _PRESSURE:
        return True
    name = field.name.lower()
    return (
        name.startswith(("pressure", "mean sea level pressure"))
        and "tendency" not in name
        and ("sea level" in field.level or "sea level" in name)
    )


def is_height(field: Field) -> bool:
    """Return True for the height of a pressure level."""
    names = ("geopotential height", "geopotential")
    return field.name.lower() in names and is_aloft(field)


def best_pressure(fields: Iterable[Field], beside: Field) -> Field | None:
    """Return the sea level pressure for the map of another field."""

    def order(field: Field) -> tuple:
        known = field.variable in _PRESSURE
        place = _PRESSURE.index(field.variable) if known else len(_PRESSURE)
        return field.extra != beside.extra, bool(field.period), place

    found = [f for f in fields if is_pressure(f) and f.moment == beside.moment]
    return min(found, key=order, default=None)
