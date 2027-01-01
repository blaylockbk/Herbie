"""
Translate search strings between NOAA (wgrib2) and ECMWF (ecCodes) names.

A search string is a regular expression, which is hard to rewrite reliably. So
the string is left alone and the *fields* are translated instead: every field
is also described the way the other centre would, and the search is matched
against that. ``TMP:2 m above ground`` then finds ECMWF's ``2t``, and
``[UV]GRD:(?:500|850) mb`` works just as well.

To teach Herbie another pair of names, add a line to ``SURFACE`` or
``PRESSURE_LEVEL``.
"""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

import polars as pl

_ATMOSPHERE = (
    "entire atmosphere (considered as a single layer)",
    "entire atmosphere",
)
_ACCUMULATED = (
    "ECMWF totals count from the start of the run, and IFS gives them in metres "
    "(AIFS in kg m-2); NOAA totals cover the period named in the inventory and are "
    "in kg m-2, which is the same as mm"
)
_RADIATION = "ECMWF gives the energy since the start of the run (J m-2); NOAA gives a flux (W m-2)"
_CLOUD = "IFS gives cloud cover as a fraction (0-1); AIFS and NOAA give a percentage"


@dataclass(frozen=True)
class Pair:
    """One quantity with its name at both centres."""

    param: str
    """ECMWF name."""
    variables: tuple[str, ...]
    """NOAA names, the most common first."""
    levels: tuple[str, ...]
    """NOAA level descriptions, the most common first."""
    note: str = ""
    """What is different about the values, if anything."""
    levtype: str = "sfc"
    levelist: str | None = None


def _pair(
    param: str,
    variables: str,
    levels: str | tuple[str, ...] = "surface",
    note: str = "",
    **kwargs: str,
) -> Pair:
    levels = (levels,) if isinstance(levels, str) else levels
    return Pair(param, tuple(variables.split()), levels, note, **kwargs)


SURFACE: tuple[Pair, ...] = (
    # Near the surface
    _pair("2t", "TMP", "2 m above ground"),
    _pair("2d", "DPT", "2 m above ground"),
    _pair("10u", "UGRD", "10 m above ground"),
    _pair("10v", "VGRD", "10 m above ground"),
    _pair("100u", "UGRD", "100 m above ground"),
    _pair("100v", "VGRD", "100 m above ground"),
    _pair(
        "10fg",
        "GUST",
        "surface",
        "ECMWF gives the strongest gust since the previous output time",
    ),
    _pair("mx2t3", "TMAX", "2 m above ground"),
    _pair("mx2t6", "TMAX", "2 m above ground"),
    _pair("mn2t3", "TMIN", "2 m above ground"),
    _pair("mn2t6", "TMIN", "2 m above ground"),
    _pair("skt", "TMP", "surface"),
    _pair("sp", "PRES", "surface"),
    _pair("msl", "PRMSL MSLMA MSLET", "mean sea level"),
    _pair("lsm", "LAND"),
    _pair("sithick", "ICETK"),
    # Water
    _pair("tp", "APCP", "surface", _ACCUMULATED),
    _pair("cp", "ACPCP", "surface", _ACCUMULATED),
    _pair("tprate", "PRATE"),
    _pair("ro", "WATR", "surface", _ACCUMULATED),
    _pair("sd", "WEASD", "surface", "ECMWF uses metres of water; NOAA uses kg m-2"),
    _pair("tcwv", "PWAT", _ATMOSPHERE),
    # Clouds and convection
    _pair("tcc", "TCDC", _ATMOSPHERE[::-1], _CLOUD),
    _pair("lcc", "LCDC", "low cloud layer", _CLOUD),
    _pair("mcc", "MCDC", "middle cloud layer", _CLOUD),
    _pair("hcc", "HCDC", "high cloud layer", _CLOUD),
    _pair("mucape", "CAPE", "255-0 mb above ground"),
    # Radiation and stress
    _pair("ssrd", "DSWRF", "surface", _RADIATION),
    _pair("strd", "DLWRF", "surface", _RADIATION),
    _pair("ssr", "NSWRS", "surface", _RADIATION),
    _pair("str", "NLWRS", "surface", _RADIATION),
    _pair(
        "ttr",
        "ULWRF",
        "top of atmosphere",
        _RADIATION + ", with the opposite sign",
    ),
    # Soil. The layers of the two centres have different depths.
    *(
        _pair(param, name, depths, note, levtype="sol", levelist=str(i))
        for param, name in (("sot", "TSOIL"), ("vsw", "SOILW"))
        for note in ("the soil layers of ECMWF and NOAA have different depths",)
        for i, depths in enumerate(
            (
                ("0-0.07 m below ground", "0-0.1 m below ground"),
                ("0.07-0.28 m below ground", "0.1-0.4 m below ground"),
                ("0.28-1 m below ground", "0.4-1 m below ground"),
                ("1-2.89 m below ground", "1-2 m below ground"),
            ),
            start=1,
        )
    ),
    # Waves
    _pair("swh", "HTSGW"),
    _pair("pp1d", "PERPW"),
    _pair("mwp", "MWSPER"),
)

PRESSURE_LEVEL: dict[str, str] = {
    "t": "TMP",
    "u": "UGRD",
    "v": "VGRD",
    "gh": "HGT",
    "r": "RH",
    "q": "SPFH",
    "w": "VVEL",
    "vo": "RELV",
    "d": "RELD",
}
"""ECMWF name -> NOAA name, for fields on pressure levels."""

_PRESSURE_PARAM = {variable: param for param, variable in PRESSURE_LEVEL.items()}


# ---------------------------------------------------------------------------
# Describing a field in the other style
# ---------------------------------------------------------------------------


def _noaa_time(hours: int | None, param: str) -> str:
    if hours is None:
        return ""
    if param in ("tp", "cp", "ro"):
        if hours and hours % 24 == 0:
            return f"0-{hours // 24} day acc fcst"
        return f"0-{hours} hour acc fcst"
    return "anl" if hours == 0 else f"{hours} hour fcst"


def _as_noaa(df: pl.DataFrame) -> Iterator[tuple[int, str, str]]:
    """Yield ``(row, NOAA description, note)`` for fields named by ECMWF."""
    by_param: dict[tuple[str, str | None], list[Pair]] = {}
    for pair in SURFACE:
        by_param.setdefault((pair.param, pair.levelist), []).append(pair)

    for row, item in enumerate(df.iter_rows(named=True)):
        param, level = item["param"], item.get("levelist")
        lead = item.get("forecast_time")
        hours = None if lead is None else int(lead.total_seconds() // 3600)
        ending = f"{_noaa_time(hours, param)}:"
        if number := item.get("number"):
            ending += f"ENS=+{number}:"

        if item.get("typeOfLevel") and item.get("variable"):
            # Made with ecCodes from a file without an index, often one of NOAA.
            yield row, f":{item['variable']}:{item['level']}:{ending}", ""
        if item.get("levtype") == "pl":
            if param in PRESSURE_LEVEL:
                yield row, f":{PRESSURE_LEVEL[param]}:{level} mb:{ending}", ""
            continue
        soil = level if item.get("levtype") == "sol" else None
        for pair in by_param.get((param, soil), []):
            # The first depth of a soil layer is ECMWF's own; claiming to have
            # NOAA's would be wrong.
            levels = pair.levels[:1] if pair.levtype == "sol" else pair.levels
            for variable in pair.variables:
                for name in levels:
                    yield row, f":{variable}:{name}:{ending}", pair.note


def _as_ecmwf(df: pl.DataFrame) -> Iterator[tuple[int, str, str]]:
    """Yield ``(row, ECMWF description, note)`` for fields named by NOAA."""
    present = set(df["variable"])
    by_field: dict[tuple[str, str], list[Pair]] = {}
    for pair in SURFACE:
        # Files can have sea level pressure computed in several ways; ECMWF has
        # one, so it stands for the most common one that is in the file.
        variable = next((v for v in pair.variables if v in present), None)
        for level in pair.levels:
            if variable:
                by_field.setdefault((variable, level), []).append(pair)

    for row, (variable, level) in enumerate(df.select("variable", "level").iter_rows()):
        for pair in by_field.get((variable, level), []):
            layer = f":{pair.levelist}" if pair.levelist else ""
            yield row, f":{pair.param}{layer}:{pair.levtype}:", pair.note
        pressure = re.fullmatch(r"([\d.]+) mb", level or "")
        if pressure and variable in _PRESSURE_PARAM:
            yield row, f":{_PRESSURE_PARAM[variable]}:{pressure[1]}:pl:", ""


@dataclass
class Translation:
    """The fields that match a search written for the other centre."""

    rows: list[int]
    names: list[str]
    """What was found, in the names used by this file."""
    notes: list[str] = field(default_factory=list)
    """Differences in meaning or units that the user should know about."""


def translate(df: pl.DataFrame, pattern: str) -> Translation | None:
    """Find *pattern* in descriptions made in the other style, or return None."""
    if "param" in df.columns:
        described, own = _as_noaa(df), ["param", "levelist", "levtype"]
        if "levelist" not in df.columns and "level" in df.columns:
            own = ["param", "level"]  # An index that Herbie made.
    elif {"variable", "level"} <= set(df.columns) and "filename" not in df.columns:
        described, own = _as_ecmwf(df), ["variable", "level"]
    else:
        return None

    text = pl.DataFrame(
        list(described),
        schema={"row": pl.Int64, "text": pl.String, "note": pl.String},
        orient="row",
    )
    found = text.filter(pl.col("text").str.contains(pattern))
    if found.is_empty():
        return None

    rows = found["row"].unique().sort().to_list()
    names = (
        df[rows]
        .select(
            pl.concat_str(
                [c for c in own if c in df.columns], separator=":", ignore_nulls=True
            ).alias("name")
        )["name"]
        .unique(maintain_order=True)
        .to_list()
    )
    notes = [n for n in found["note"].unique(maintain_order=True) if n]
    return Translation(rows, names, notes)


# ---------------------------------------------------------------------------
# Suggestions when nothing matches
# ---------------------------------------------------------------------------


def suggest(df: pl.DataFrame, pattern: str) -> list[str]:
    """Return hints for a search that matched nothing in this file."""
    name = next((c for c in ("variable", "param") if c in df.columns), None)
    if name is None or df.is_empty():
        return []
    level = "level" if name == "variable" else "levelist"
    names = df[name].drop_nulls().unique(maintain_order=True).to_list()
    upper = {n.upper(): n for n in names}
    words = [w for w in re.findall(r"[A-Za-z0-9]+", pattern) if not w.isdigit()]
    # Words of a level or a time, such as "above ground", are not misspelled names.
    usual = {
        word.upper()
        for column in (level, "forecast_time")
        if df.schema.get(column) == pl.String
        for text in df[column].drop_nulls().unique()
        for word in re.findall(r"[A-Za-z0-9]+", text)
    }

    hints = []
    for word in dict.fromkeys(words):
        if word.upper() in upper:
            found = upper[word.upper()]
            hint = f"{found} is in this file"
            if level in df.columns:
                levels = df.filter(pl.col(name) == found)[level].drop_nulls()
                shown = levels.unique(maintain_order=True).to_list()
                if shown:
                    more = " …" if len(shown) > 6 else ""
                    hint += f" at: {', '.join(shown[:6])}{more}"
            hints.append(hint)
            continue
        if word.upper() in usual:
            continue
        translation = translate(df, f":{word}:")
        if translation is not None:
            more = " …" if len(translation.names) > 6 else ""
            hints.append(f"{word} is here as: {', '.join(translation.names[:6])}{more}")
            continue
        siblings = [
            v
            for pair in SURFACE
            if word.upper() in pair.variables
            for v in pair.variables
            if v in names
        ]
        close = siblings or [
            upper[m] for m in difflib.get_close_matches(word.upper(), upper, 3, 0.7)
        ]
        if close and len(word) > 1:
            hints.append(f"{word} is not in this file; similar: {', '.join(close)}")
    return hints
