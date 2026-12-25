"""
What is in a file: its fields grouped by variable, with readable names.

``H.contents()`` returns a :class:`Contents`. It is made from the inventory, so
it only needs the small index file, not the data.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Sequence
from importlib.resources import files
from typing import TYPE_CHECKING

import polars as pl

from herbie.v2._inventory import style_of

if TYPE_CHECKING:
    from rich.table import Table

_WGRIB2_DETAILS = re.compile(r"field_\d+")


def format_size(size: float | None) -> str:
    """Return a number of bytes as text, for example ``142.3 MB``."""
    if size is None:
        return "–"
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1000:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1000
    return f"{size:.1f} TB"


def plural(number: int, word: str) -> str:
    """Return ``1 field`` or ``1,200 fields``."""
    return f"{number:,} {word}{'' if number == 1 else 's'}"


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------


@functools.cache
def _names() -> dict[tuple[str, str], tuple[str, str]]:
    """Return ``{(centre, variable): (name, units)}``."""
    text = files("herbie.v2").joinpath("_variables.tsv").read_text(encoding="utf-8")
    rows = (line.split("\t") for line in text.splitlines()[1:])
    return {(centre, variable): (name, units) for centre, variable, name, units in rows}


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
        found = (_names().get((centre, key)) for centre in centres)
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


ALL_CENTRES = ["ecmwf", "ncep", "wgrib2", "ndfd", "mrms"]
"""Lists of names for files that were described by ecCodes."""


def _centres(df: pl.DataFrame) -> list[str]:
    """Return which lists of names to look in, in order."""
    style = style_of(df)
    if style == "directory":
        return ["msc", "ncep"]
    if style == "wgrib2":
        return ["ncep", "wgrib2"]
    # AIFS has other units than IFS for precipitation and clouds.
    if "model" in df.columns and df["model"].str.starts_with("aifs").any():
        return ["aifs", "ecmwf"]
    return ALL_CENTRES if "typeOfLevel" in df.columns else ["ecmwf"]


# ---------------------------------------------------------------------------
# Levels
# ---------------------------------------------------------------------------


def _level(df: pl.DataFrame) -> pl.Expr:
    """Return the level of each field as readable text."""
    style = style_of(df)
    if "typeOfLevel" in df.columns:
        return pl.col("level")  # Made with ecCodes, which says more than ECMWF's.
    if style == "eccodes":
        kind = pl.col("levtype")
        value = pl.col("levelist") if "levelist" in df.columns else pl.lit("")
        return (
            pl.when(kind == "pl")
            .then(value + pl.lit(" hPa"))
            .when(kind == "sol")
            .then(pl.lit("soil layer ") + value)
            .when(kind == "sfc")
            .then(pl.lit("surface"))
            .otherwise(pl.concat_str([kind, value], separator=" ", ignore_nulls=True))
        )
    if "level" not in df.columns:
        return pl.lit(None, pl.String)
    level = pl.col("level")
    if style == "directory":
        return (
            level.str.replace(r"^(?i:ISBL)[-_]0*(\d+)$", "$1 mb")
            .str.replace(r"^(?i:ISBL)-0*(\d+)to0*(\d+)$", "$1–$2 mb layer")
            .str.replace(r"^AGL-([\d.]+)m$", "$1 m above ground")
            .str.replace(r"^DBS-(\d+)(?:-|to)(\d+)cm$", "$1–$2 cm below ground")
            .str.replace(r"^PVU-([\d.]+)$", "$1 PVU surface")
            .str.replace(r"^(?i:ETAL)[-_](\d+)$", "eta level $1")
            .str.replace("^Sfc$", "surface")
            .str.replace("^MSL$", "mean sea level")
            .str.replace("^Tropopause$", "tropopause")
            .str.replace("^(?i:EATM)$", "entire atmosphere")
            .str.replace("^(?:NTAT|NTAtm)$", "top of atmosphere")
        )
    return level


def shorten_levels(levels: Sequence[str], limit: int = 4) -> str:
    """
    Return a list of levels in few words.

    >>> shorten_levels(["2 m above ground", "80 m above ground", "surface"])
    '2, 80 m above ground; surface'
    """
    groups: dict[str, list[str]] = {}
    for level in levels:
        text = level.removesuffix(" (considered as a single layer)")
        if match := re.fullmatch(r"([\d.]+) (.+)", text):
            groups.setdefault(" " + match[2], []).append(match[1])
        elif match := re.fullmatch(r"(soil layer) (\d+)", text):
            groups.setdefault(match[1] + " ", []).append(match[2])
        else:
            groups.setdefault(text, [])

    parts = []
    for text, values in groups.items():
        values = sorted(set(values), key=float)
        if not values:
            parts.append(text)
            continue
        if len(values) > limit:
            shown = f"{values[0]}–{values[-1]}"
            count = f" ({len(values)} levels)"
        else:
            shown, count = ", ".join(values), ""
        after = text.startswith(" ")
        parts.append((f"{shown}{text}" if after else f"{text}{shown}") + count)
    if len(parts) > limit:
        parts = [*parts[:limit], f"and {len(parts) - limit} more"]
    return "; ".join(parts)


def _shorten(values: Sequence[str], limit: int = 3) -> str:
    more = [f"and {len(values) - limit} more"] if len(values) > limit else []
    return "; ".join([*values[:limit], *more])


# ---------------------------------------------------------------------------
# Grouping
# ---------------------------------------------------------------------------


def _with_size(df: pl.DataFrame, file_size: int | None) -> pl.DataFrame:
    """Add the size of each message; null if the end of the last is not known."""
    end = pl.col("end_byte")
    if file_size is not None:
        end = end.fill_null(file_size - 1)
    size = end - pl.col("start_byte") + 1
    return df.with_columns(pl.when(size > 0).then(size).alias("size"))


def _total(df: pl.DataFrame) -> int | None:
    """Return the bytes of the messages these fields are in."""
    # Fields can share a message, which is downloaded once.
    sizes = df.unique(["source", "start_byte"])["size"].drop_nulls()
    return int(sizes.sum()) if len(sizes) else None


_SCHEMA = {
    "variable": pl.String,
    "name": pl.String,
    "units": pl.String,
    "levels": pl.List(pl.String),
    "times": pl.List(pl.String),
    "details": pl.List(pl.String),
    "fields": pl.Int64,
    "bytes": pl.Int64,
}


def _summarize(df: pl.DataFrame) -> pl.DataFrame:
    """Group an inventory, with its ``size`` column, by variable."""
    style = style_of(df)
    column = "param" if style == "eccodes" else "variable"
    if column not in df.columns:
        column = "filename"
    times = "forecast_time" if style == "wgrib2" else None
    # Anything else that tells fields apart, such as a probability threshold.
    details = [
        c for c in df.columns if _WGRIB2_DETAILS.fullmatch(c) and df[c].n_unique() > 1
    ]
    if style == "eccodes":
        details = [c for c in ("percentile", "threshold") if c in df.columns]
    if "number" in df.columns and df["number"].n_unique() > 1:
        details = ["number"]

    df = df.with_columns(_level(df).alias("level"))
    # The usual time of the file is no news; accumulations and averages are.
    usual = df[times].drop_nulls().mode().sort()[0] if times in df.columns else None

    centres = _centres(df)
    rows = []
    for (variable,), part in df.group_by(column, maintain_order=True):

        def unique(name: str, part: pl.DataFrame = part) -> list[str]:
            return part[name].drop_nulls().unique(maintain_order=True).to_list()

        periods = unique(times) if times in df.columns else []
        name, units = name_of(str(variable), centres)
        if not name and "name" in df.columns:
            name, units = part["name"][0] or "", part["units"][0] or ""
        if details == ["number"]:
            members = sorted(int(n) for n in unique("number"))
            notes = [f"members {members[0]}–{members[-1]}"] if members else []
            if members and part["number"].null_count():
                notes.append("control")
        else:
            notes = [value for detail in details for value in unique(detail)]
        rows.append(
            {
                "variable": str(variable),
                "name": name,
                "units": units,
                "levels": unique("level"),
                "times": [] if periods == [usual] else periods,
                "details": notes,
                "fields": part.height,
                "bytes": _total(part),
            }
        )
    return pl.DataFrame(rows, schema=_SCHEMA).sort(
        pl.col("variable").str.to_lowercase()
    )


_REGEX = re.compile(r"([\[\]()*+?{}|^$\\])")
_EXAMPLES = ("TMP", "AirTemp", "2t", "t", "HTSGW", "swh")


def example_search(df: pl.DataFrame) -> str | None:
    """Return a search string that finds something in this inventory."""
    if df.is_empty():
        return None
    style = style_of(df)
    names = ["param", "levelist"] if style == "eccodes" else ["variable", "level"]
    names = [name for name in names if name in df.columns]
    if not names:
        return None
    rows = df.select(names).unique(maintain_order=True)
    near = pl.lit(False)
    if names[-1] == "level":
        near = pl.col("level").is_in(["2 m above ground", "AGL-2m"])
    chosen = rows.filter(pl.col(names[0]).is_in(["TMP", "AirTemp"]) & near)
    for example in _EXAMPLES:
        if chosen.is_empty():
            chosen = rows.filter(pl.col(names[0]) == example)
    row = (rows if chosen.is_empty() else chosen).row(0)
    values = [_REGEX.sub(r"\\\1", value) for value in row if value]
    return f":{':'.join(values)}:"


# ---------------------------------------------------------------------------
# Result
# ---------------------------------------------------------------------------


class Contents:
    """
    The variables in a file, with their levels, number of fields and size.

    Notebooks and terminals show it as a table. ``to_polars()`` returns the
    same as a DataFrame.
    """

    def __init__(
        self,
        inventory: pl.DataFrame,
        title: str,
        *,
        file_size: int | None = None,
    ) -> None:
        self.title = title
        """The file, or files, that this is about."""
        self.fields = inventory.height
        """Number of fields."""
        self.example = example_search(inventory)
        """A search string that finds something in the file."""
        self.size: int | None = None
        """Bytes to download for all of them, if known."""
        self._table = pl.DataFrame(schema=_SCHEMA)
        if self.fields:
            inventory = _with_size(inventory, file_size)
            self.size = _total(inventory)
            self._table = _summarize(inventory)

    def to_polars(self) -> pl.DataFrame:
        """
        Return the contents as a DataFrame.

        The columns are ``variable``, ``name``, ``units``, ``levels``,
        ``times`` (only if they differ from the usual time of the file),
        ``details`` (such as members or thresholds), ``fields`` and ``bytes``.
        """
        return self._table

    def __len__(self) -> int:
        """Return the number of variables."""
        return self._table.height

    @property
    def summary(self) -> str:
        """The contents in a few words."""
        if not self.fields:
            return "no matching fields"
        text = f"{plural(len(self), 'variable')}, {plural(self.fields, 'field')}"
        return f"{text}, {format_size(self.size)}" if self.size else text

    def columns(self) -> list[str]:
        """Return the headings, without those that would be empty."""
        optional = {"Time": "times", "Details": "details"}
        shown = [
            heading
            for heading, column in optional.items()
            if self.fields and self._table[column].list.len().max()
        ]
        size = ["Size"] if self.size else []
        return ["Variable", "Name", "Units", "Levels", *shown, "Fields", *size]

    def rows(self) -> list[dict[str, str]]:
        """Return the table as text, ready to show."""
        if not self.fields:
            return []
        return [
            {
                "Variable": row["variable"],
                "Name": row["name"],
                "Units": row["units"],
                "Levels": shorten_levels(row["levels"]),
                "Time": _shorten([t.removesuffix(" fcst") for t in row["times"]]),
                "Details": _shorten(row["details"]),
                "Fields": f"{row['fields']:,}",
                "Size": format_size(row["bytes"]),
            }
            for row in self._table.iter_rows(named=True)
        ]

    def __rich__(self) -> Table:
        """Return the table for a terminal."""
        from herbie.v2._display import contents_table

        return contents_table(self)

    def __repr__(self) -> str:
        """Return the table as plain text."""
        from herbie.v2._display import plain_text

        return plain_text(self)

    def _repr_html_(self) -> str:
        from herbie.v2._html import contents_html

        return contents_html(self)
