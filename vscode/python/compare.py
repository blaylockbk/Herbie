"""
The same forecast from another model: its variable, its run and its lead time.

Models name their variables in different ways, start at different hours and do not have
the same lead times. This module only decides what fits; server.py looks for the files.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import datetime, timedelta

Window = tuple[datetime, datetime]
"""The hours that a total, an average or an extreme is for."""

_M2, _M10 = "2 m above ground", "10 m above ground"
_M80, _M100, _M200 = (f"{height} m above ground" for height in (80, 100, 200))
_SURFACE, _ALL = "surface", "all"

# What is the same, by the names of NCEP, ECMWF and Canada. The level counts too.
SAME = {
    "temperature": ("TMP", "t", "AirTemp", "temperature_on_pressure_levels"),
    "dew point": ("DPT", "DewPoint"),
    "humidity": ("RH", "r", "RelativeHumidity", "relative_humidity_on_pressure_levels"),
    "specific humidity": ("SPFH", "q"),
    "u": ("UGRD", "u", "WindU"),
    "v": ("VGRD", "v", "WindV"),
    "speed": (
        *("Wind speed", "WIND", "WindSpeed", "ws", "wind_speed_at_10m"),
        *("wind_speed_on_pressure_levels", "wind_speed_on_height_levels"),
    ),
    "direction": (
        *("Wind direction", "WDIR", "WindDir", "wdir", "wind_direction_at_10m"),
        *("wind_direction_on_pressure_levels", "wind_direction_on_height_levels"),
    ),
    "height": (
        "HGT",
        "gh",
        "GeopotentialHeight",
        "geopotential_height_on_pressure_levels",
    ),
    "vertical velocity": ("VVEL", "w"),
    "vorticity": ("ABSV",),
}

# These have the level in their name, or only one that matters.
ONLY = {
    "2t": ("temperature", _M2),
    "2d": ("dew point", _M2),
    "2r": ("humidity", _M2),
    "skt": ("temperature", _SURFACE),
    "RadiativeTemp": ("temperature", _SURFACE),
    "10u": ("u", _M10),
    "10v": ("v", _M10),
    "10si": ("speed", _M10),
    "100u": ("u", _M100),
    "100v": ("v", _M100),
    "200u": ("u", _M200),
    "200v": ("v", _M200),
    **dict.fromkeys(("GUST", "WindGust", "10fg", "i10fg"), ("gust", _ALL)),
    **dict.fromkeys(("APCP", "tp", "Precip-Accum", "Precip"), ("rain", _ALL)),
    **dict.fromkeys(("PRATE", "tprate", "PrecipRate"), ("rain rate", _ALL)),
    **dict.fromkeys(("ACPCP", "cp", "ConvectivePrecip-Accum"), ("showers", _ALL)),
    **dict.fromkeys(("MSLMA", "PRMSL", "MSLET", "msl"), ("sea level pressure", _ALL)),
    **dict.fromkeys(("SNOD", "sde", "SnowDepth"), ("snow depth", _ALL)),
    **dict.fromkeys(("PWAT", "tcwv"), ("water vapor", _ALL)),
    **dict.fromkeys(("tcc", "TotalCloudCover"), ("clouds", _ALL)),
    "sp": ("pressure", _SURFACE),
    "mucape": ("cape", _SURFACE),
    "vis": ("visibility", _SURFACE),
    # The Met Office. Its screen level is at 1.5 m.
    "temperature_at_screen_level": ("temperature", _M2),
    "temperature_of_dew_point_at_screen_level": ("dew point", _M2),
    "relative_humidity_at_screen_level": ("humidity", _M2),
    "temperature_at_surface": ("temperature", _SURFACE),
    "wind_gust_at_10m": ("gust", _ALL),
    "wind_gust_at_10m_max_1h": ("gust", _ALL),
    "wind_gust_at_10m_max_3h": ("gust", _ALL),
    "precipitation_accumulation_1h": ("rain", _ALL),
    "precipitation_rate": ("rain rate", _ALL),
    "pressure_at_mean_sea_level": ("sea level pressure", _ALL),
    "pressure_at_surface": ("pressure", _SURFACE),
    "cloud_amount_of_total_cloud": ("clouds", _ALL),
    "CAPE_surface": ("cape", _SURFACE),
    "visibility_at_screen_level": ("visibility", _SURFACE),
}

_KIND = {name: kind for kind, names in SAME.items() for name in names}

TOTALS = {"tp", "cp", "sf", "Precip-Accum", "ConvectivePrecip-Accum", "APCP", "ACPCP"}
"""Totals since the start of the run, if the file does not tell the hours."""

ODD = re.compile("prob|std|spread|percentile|%", re.IGNORECASE)
"""Fields of an ensemble that are not a forecast of the variable itself."""

MOST_BACK = timedelta(days=5)
"""Runs that are older than this are not compared."""
CLOSE = timedelta(hours=3)
"""How far the closest lead time may be off."""


def level_of(text: str) -> str:
    """Write a level the same way for all models."""
    return text.replace("hPa", "mb").strip()


def identity(field: dict) -> tuple[str, str]:
    """Return what a field is, and at which level, the same for all models."""
    level = level_of(field["level"])
    if field.get("special"):
        return f"special {field['special']}", level
    # Some files have the number of hours in the name.
    name = re.sub(r"-Accum\d+h$", "", field["variable"])
    if name in ONLY and not (name in ("GUST",) and "mb" in level):
        return ONLY[name]
    if name == "cape" and level == _SURFACE:  # ERA5; also of the most unstable air.
        return "cape", _SURFACE
    if name == "TCDC" and level.startswith("entire atmosphere"):
        return "clouds", _ALL
    if name == "Pressure" and "sea level" in level:
        return "sea level pressure", _ALL
    if name in ("PRES", "Pressure") and level == _SURFACE:
        return "pressure", _SURFACE
    if name == "CAPE" and level == _SURFACE:
        return "cape", _SURFACE
    if name == "VIS" and level == _SURFACE:
        return "visibility", _SURFACE
    return _KIND.get(name, name), level


def window(field: dict, run: datetime, step: int) -> Window | None:
    """
    Return the hours that a value is for, or None if it is for one moment.

    *step* can be of another file than the one of the field. A total since the start
    then ends there, and one of a few hours has the same length.
    """
    end = run + timedelta(hours=step)
    found = re.match(r"(\d+)-(\d+) (min|hour|day)\w* ", field.get("time") or "")
    if found:
        size = {"min": 1 / 60, "hour": 1, "day": 24}[found[3]]
        first, last = int(found[1]) * size, int(found[2]) * size
        return (run if first == 0 else end - timedelta(hours=last - first)), end
    if hours := re.search(r"-Accum(\d+)h$", field["variable"]):
        return end - timedelta(hours=int(hours[1])), end
    if field["variable"] in TOTALS:
        return run, end
    return None


def counterpart(
    field: dict, wanted: Window | None, fields: Iterable[dict], run: datetime, step: int
) -> dict | None:
    """
    Find the same variable in the file of another model.

    *wanted* are the hours of the first model. If there are several totals, the one for
    the same hours is best, and then the one of about the same length.
    """
    what = identity(field)
    odd = bool(ODD.search(field.get("extra", "")))
    found = [
        other
        for other in fields
        if identity(other) == what
        and (
            not ODD.search(other["extra"]) or (odd and other["extra"] == field["extra"])
        )
    ]

    def distance(other: dict) -> tuple:
        hours = window(other, run, step)
        if wanted is None or hours is None:
            fit = (wanted is not hours, 0.0)
        else:
            sizes = [(b - a).total_seconds() for a, b in (hours, wanted)]
            fit = (hours != wanted, abs(sizes[0] - sizes[1]))
        return *fit, other["extra"] != field.get("extra", "")

    best = min(found, key=distance, default=None)
    if best and field.get("limits") and best.get("special"):
        return best | {"limits": field["limits"]}
    return best


def candidates(
    runs: Iterable[tuple[datetime, list[int] | None]], valid: datetime, closest: bool
) -> list[tuple[datetime, int]]:
    """
    Return runs with the lead time for a valid time, the best one first.

    *runs* are the newest first, with None for lead times that are not known. With
    *closest*, runs that only have a time nearby come after all others.
    """
    exact, near = [], []
    for run, steps in runs:
        hours = (valid - run).total_seconds() / 3600
        if hours < 0:
            continue
        if steps is None or hours in steps:
            if hours == int(hours):
                exact.append((run, int(hours)))
        elif closest:
            step = min(steps, key=lambda s: (abs(s - hours), s), default=None)
            if step is not None and abs(step - hours) * 3600 <= CLOSE.total_seconds():
                near.append((run, step))
    return exact + near


def nearest(
    runs: Iterable[tuple[datetime, list[int] | None]], valid: datetime
) -> list[datetime]:
    """Return the last time before a valid time, and the first one after it."""
    times = {run + timedelta(hours=step) for run, steps in runs for step in steps or ()}
    before = max((time for time in times if time < valid), default=None)
    after = min((time for time in times if time > valid), default=None)
    return [time for time in (before, after) if time is not None]


def definition(names: tuple[str, str], fields: tuple[dict, dict]) -> str:
    """Say if two variables that are close to the same are not quite the same."""
    unstable = [field["variable"] in ("mucape", "cape") for field in fields]
    if unstable[0] == unstable[1]:
        return ""
    which = names[0] if unstable[0] else names[1]
    return f"The CAPE of {which} is that of the most unstable air, not of the surface."


def remarks(
    names: tuple[str, str],
    valid: datetime,
    other_valid: datetime,
    hours: tuple[Window | None, Window | None],
) -> str:
    """Say in which way the two forecasts are not for the same time."""
    told = []
    if minutes := round((other_valid - valid).total_seconds() / 60):
        size = abs(minutes)
        text = f"{size / 60:g} h" if size >= 60 else f"{size} min"
        when = "later" if minutes > 0 else "earlier"
        told.append(f"This is for {text} {when} than the one of {names[0]}.")
    mine, theirs = hours
    if mine and theirs and mine != theirs:
        spans = [f"{a:%m-%d %H:%M} to {b:%m-%d %H:%M}" for a, b in (theirs, mine)]
        told.append(f"For {spans[0]} UTC, but {names[0]} shows {spans[1]} UTC.")
    elif bool(mine) != bool(theirs):
        told.append("One of the two is for a moment, and the other one for some hours.")
    return " ".join(told)
