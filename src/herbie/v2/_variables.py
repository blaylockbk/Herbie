"""
Names of variables, from the tables in ``_variables.tsv``.

Each row of that file has a table, a variable, its name and its units. In the
tables ``number``, ``number-mrms`` and ``number-ndfd`` the variable is given by
its GRIB2 numbers and the name is the abbreviation that wgrib2 uses.
``scripts/update_variable_names.py`` updates those of NCEP.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Sequence
from importlib.resources import files


@functools.cache
def _table() -> dict[tuple[str, str], tuple[str, str]]:
    """Return ``{(table, variable): (name, units)}``."""
    text = files("herbie.v2").joinpath("_variables.tsv").read_text(encoding="utf-8")
    rows = (line.split("\t") for line in text.splitlines()[1:])
    return {(table, variable): (name, units) for table, variable, name, units in rows}


def _abbreviation(table: str, number: str) -> str | None:
    found = _table().get((table, number))
    return found[0] if found else None


_OWN_NUMBERS = {"cwao", "ecmf", "edzw", "egrr", "fnmo", "lfpw", "rjtd"}
"""Weather services whose numbers from 192 on are not those of NCEP."""


def abbreviation(number: str, centre: str | None = None) -> str | None:
    """
    Return the short name of a variable from its GRIB2 numbers.

    Parameters
    ----------
    number
        Discipline, category and number, such as ``"0-16-196"``.
    centre
        Who made the file, as ecCodes says it. Each may give its own meaning to
        the numbers from 192 on. The offices of the National Weather Service (8)
        do so for their forecasts.
    """
    if number.startswith("209-"):  # The radar products of MRMS.
        return _abbreviation("number-mrms", number)
    local = any(part.isdigit() and int(part) >= 192 for part in number.split("-"))
    if local and centre == "8":
        return _abbreviation("number-ndfd", number)
    if local and centre in _OWN_NUMBERS:
        return None
    return _abbreviation("number", number)


_BY_NUMBER = re.compile(r"var discipline=(\d+) .*parmcat=(\d+) parm=(\d+)")
_PERIODS = (
    (re.compile(r"Accum(\d+)h"), r"over \1 h"),
    (re.compile(r"Trend(\d+)h"), r"trend over \1 h"),
    (re.compile(r"Accum"), "accumulated"),
    (re.compile(r"Max"), "maximum"),
    (re.compile(r"Min"), "minimum"),
)


def name_of(variable: str, centres: Sequence[str]) -> tuple[str, str]:
    """Return the readable name and the units, or two empty texts."""
    if number := _BY_NUMBER.match(variable):
        # wgrib2 has no abbreviation for it, but NCEP's table may have a name.
        variable = "-".join(number.groups())

    def find(key: str) -> tuple[str, str] | None:
        found = (_table().get((centre, key)) for centre in centres)
        return next((item for item in found if item), None)

    if found := find(variable) or find(variable.partition("_")[0]):
        return found
    if "msc" in centres:
        # Canada adds the period to the name of the variable: Precip-Accum6h.
        first, _, rest = variable.partition("-")
        # Names such as SnowDepth can be read even if they are new.
        words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", first)
        known = find(first)
        if known or words != first:
            name, units = known or (words.capitalize(), "")
            for pattern, text in _PERIODS:
                if pattern.fullmatch(rest):
                    return f"{name}, {pattern.sub(text, rest)}", units
            return name, units
    return "", ""
