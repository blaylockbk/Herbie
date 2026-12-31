"""
Inventory (index file) parsing, searching and grouping for Herbie v2.

An inventory is a Polars DataFrame with one row per field. These columns are
the same for every model:

==================  ========  ==================================================
Column              Type      Meaning
==================  ========  ==================================================
``grib_message``    Int64     Number of the GRIB message in the file, from 1
``submessage``      Int64     Only present if messages hold several fields
``start_byte``      Int64     First byte of the message
``end_byte``        Int64     Last byte, inclusive; null means the end of the file
``reference_time``  Datetime  Model run (UTC)
``source``          String    URL or path of the GRIB file
==================  ========  ==================================================

The others depend on who made the index:

wgrib2 (NOAA)
    ``variable``, ``level``, ``forecast_time`` and sometimes ``field_0``,
    ``field_1``... such as probability thresholds. All are text.
eccodes (ECMWF)
    ``param``, ``levelist``, ``levtype``, ``number``, ``domain``, ``expver``,
    ``class``, ``type``, ``stream`` (text) and ``forecast_time`` (Duration).
eccodes, for files without an index
    The same, and ``variable`` and ``level`` as wgrib2 would write them.
directory (one file per field)
    Whatever the file names tell, such as ``variable`` and ``level``.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import re
import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from shutil import which
from threading import Lock
from typing import Any, Literal
from uuid import uuid4

import polars as pl

from herbie.v2 import _http, _search_map
from herbie.v2._errors import DataNotFoundError, SourceUnavailableError
from herbie.v2._headers import message_length, read_headers
from herbie.v2._sources import DirectorySource
from herbie.v2._variables import abbreviation

log = logging.getLogger(__name__)

Search = str | pl.Expr | Sequence[str | pl.Expr]
"""A regular expression, a Polars filter, or several that must all match."""

_WGRIB2 = which("wgrib2")
_FRONT_COLS = [
    "grib_message",
    "submessage",
    "start_byte",
    "end_byte",
    "reference_time",
    "source",
]
_WGRIB2_TEXT = ["variable", "level", "forecast_time"]
_ECCODES_TEXT = [
    "param",
    "levelist",
    "levtype",
    "number",
    "domain",
    "expver",
    "class",
    "type",
    "stream",
]
"""Columns searched for ECMWF, in the same order as Herbie v1."""


# ---------------------------------------------------------------------------
# Reading an index
# ---------------------------------------------------------------------------


def _tidy(df: pl.DataFrame) -> pl.DataFrame:
    """Put the common columns first and drop the others if they are empty."""
    front = [c for c in _FRONT_COLS if c in df.columns]
    rest = [c for c in df.columns if c not in front and df[c].null_count() < df.height]
    return df.select(front + rest)


def _read_wgrib2(raw: str, source_url: str) -> pl.DataFrame:
    """Parse ``<message>[.<sub>]:<byte>:d=<time>:<variable>:<level>:<step>:...``."""
    rows = [line.split(":") for line in raw.splitlines() if line.count(":") >= 2]
    if not rows:
        raise ValueError("The index is empty or is not a wgrib2 index.")

    names = ["number", "start_byte", "time", *_WGRIB2_TEXT]
    width = max(len(names), *(len(row) for row in rows))
    names += [f"field_{i}" for i in range(width - len(names))]
    columns = zip(*(row + [""] * (width - len(row)) for row in rows), strict=True)
    df = pl.DataFrame(dict(zip(names, columns, strict=True)))

    text = [c for c in names if c not in ("number", "start_byte", "time")]
    df = df.with_columns(
        pl.col("number").str.extract(r"^(\d+)").cast(pl.Int64).alias("grib_message"),
        pl.col("number").str.extract(r"\.(\d+)$").cast(pl.Int64).alias("submessage"),
        pl.col("start_byte").cast(pl.Int64),
        pl.col("time")
        .str.strip_chars()
        .str.pad_end(14, "0")
        .str.to_datetime("d=%Y%m%d%H%M", strict=False)
        .alias("reference_time"),
        pl.col(text).replace("", None),
        pl.lit(source_url).alias("source"),
    )
    if df["submessage"].null_count() == df.height:
        df = df.drop("submessage")
    unnamed = df["variable"].drop_nulls().unique()
    df = df.with_columns(
        pl.col("variable").replace({text: _named(text) for text in unnamed})
    )

    # Fields in one message share its first byte, so the message ends where the
    # next *different* first byte begins.
    starts = df.select(pl.col("start_byte").unique().sort())
    ends = starts.with_columns((pl.col("start_byte").shift(-1) - 1).alias("end_byte"))
    df = df.join(ends, on="start_byte", how="left", maintain_order="left")
    return _tidy(df.drop("number", "time"))


_INTERNATIONAL = re.compile(
    r"var discipline=(\d+) master_table=\d+ parmcat=(\d+) parm=(\d+)"
)


def _named(variable: str) -> str:
    """
    Name a parameter that wgrib2 only gave by its numbers.

    It does so for all parameters if a centre, such as the US Navy, wrote a table
    version that wgrib2 does not know. Numbers below 192 mean the same in every
    version; the others belong to the centre and are left as they are.
    """
    match = _INTERNATIONAL.fullmatch(variable)
    if match is None or int(match[3]) >= 192:
        return variable
    return abbreviation("-".join(match.groups())) or variable


def _read_eccodes(raw: str, source_url: str) -> pl.DataFrame:
    """Parse ECMWF's index, which has one JSON object per line."""
    records = [json.loads(line) for line in raw.splitlines() if line.strip()]
    if not records:
        raise ValueError("The index is empty.")

    # Read every row before choosing columns: surface fields have no levelist,
    # so a level may first appear hundreds of rows into the file.
    df = pl.DataFrame(records, infer_schema_length=None)
    text = [c for c in df.columns if not c.startswith("_")]
    df = df.with_columns(pl.col(text).cast(pl.String))
    first = [c for c in _ECCODES_TEXT if c in text]
    others = [c for c in text if c not in {*first, "date", "time", "step"}]

    if df["_offset"].n_unique() < df.height:
        number = pl.col("_offset").rank("dense").cast(pl.Int64)
        sub = pl.int_range(1, pl.len() + 1).over("_offset").cast(pl.Int64)
        numbers = [number.alias("grib_message"), sub.alias("submessage")]
    else:
        numbers = [pl.int_range(1, pl.len() + 1, dtype=pl.Int64).alias("grib_message")]

    return _tidy(
        df.select(
            *numbers,
            pl.col("_offset").cast(pl.Int64).alias("start_byte"),
            (pl.col("_offset") + pl.col("_length") - 1)
            .cast(pl.Int64)
            .alias("end_byte"),
            (pl.col("date") + pl.col("time").str.zfill(4))
            .str.to_datetime("%Y%m%d%H%M", strict=False)
            .alias("reference_time"),
            pl.lit(source_url).alias("source"),
            *first,
            *others,
            # A field over a period, such as "0-24", ends at its last hour. Steps
            # like "15m" are only in indexes made with ecCodes.
            pl.duration(
                minutes=pl.col("step")
                .str.extract(r"(\d+)\D*$")
                .cast(pl.Int64, strict=False)
                * pl.when(pl.col("step").str.ends_with("m")).then(1).otherwise(60)
            ).alias("forecast_time"),
        )
    )


def has_wrong_ranges(df: pl.DataFrame) -> bool:
    """
    Return True if messages overlap, so the index cannot be right.

    ECMWF published such indexes for the AIFS event probabilities in late 2026.
    """
    if "end_byte" not in df.columns or style_of(df) != "eccodes":
        return False
    ranges = df.select("start_byte", "end_byte").unique().sort("start_byte")
    overlap = ranges["start_byte"].shift(-1) <= ranges["end_byte"]
    return bool(overlap.any())


def read_directory(folder: DirectorySource) -> pl.DataFrame:
    """Turn a web page listing one-field files into an inventory."""
    rows: dict[str, dict] = {}
    names = _http.get_text(folder.url + folder.listing)
    for match in re.finditer(folder.file_pattern, names):
        meta = match.groupdict()
        name = meta.pop("filename", None) or match.group(0)
        if folder.parse_metadata:
            meta.update(folder.parse_metadata(name))
        # A listing normally names each file twice: in the link and as text.
        rows[name] = {
            "start_byte": 0,
            "end_byte": None,
            "source": folder.url.rstrip("/") + "/" + name,
            **meta,
            "filename": name,
        }
    if not rows:
        return pl.DataFrame()
    df = pl.DataFrame(
        list(rows.values()),
        infer_schema_length=None,
        schema_overrides={"start_byte": pl.Int64, "end_byte": pl.Int64},
    )
    return _tidy(df.with_columns(pl.lit(1, pl.Int64).alias("grib_message")))


def check_directory(folder: DirectorySource) -> _http.Check:
    """Find out whether a folder has files that belong to the model."""
    try:
        empty = read_directory(folder).is_empty()
    except DataNotFoundError as error:
        return _http.Check("missing", detail=str(error))
    except SourceUnavailableError as error:
        return _http.Check("unknown", detail=str(error))
    if empty:
        return _http.Check("missing", detail=f"No such files in {folder.url}")
    return _http.Check("found")


def parse_index(text: str, source_url: str) -> pl.DataFrame:
    """
    Turn the text of an index, from wgrib2 or ECMWF, into an inventory.

    ``source_url`` is the URL or path of the GRIB file that it describes.
    """
    if text.lstrip().startswith("{"):
        return _read_eccodes(text, source_url)
    return _read_wgrib2(text, source_url)


def read_index(index: str | Path, source_url: str) -> pl.DataFrame:
    """Read an index file, given by its URL or path; see :func:`parse_index`."""
    if _http.is_remote(str(index)):
        return parse_index(_http.get_text(str(index)), source_url)
    try:
        text = Path(index).read_text(encoding="utf-8")
    except FileNotFoundError:
        raise DataNotFoundError(f"There is no index {index}") from None
    return parse_index(text, source_url)


# ---------------------------------------------------------------------------
# Searching
# ---------------------------------------------------------------------------


def style_of(df: pl.DataFrame) -> Literal["wgrib2", "eccodes", "directory"]:
    """Return which kind of index an inventory came from."""
    if "param" in df.columns:
        return "eccodes"
    return "directory" if "filename" in df.columns else "wgrib2"


def search_text(df: pl.DataFrame) -> pl.Expr:
    """
    Return the text that search strings are matched against.

    It is the same as in Herbie v1: the descriptive columns joined by ``:``,
    with one at each end, for example ``:TMP:2 m above ground:6 hour fcst:``.
    Columns without a value are left out, so ECMWF's 2 m temperature reads
    ``:2t:sfc:g:0001:od:fc:oper:``.
    """
    if style_of(df) == "eccodes":
        columns = [c for c in _ECCODES_TEXT if c in df.columns]
    else:
        skip = {*_FRONT_COLS, "model_init_time"}
        columns = [c for c in df.columns if c not in skip]
    joined = pl.concat_str(
        [pl.col(c).cast(pl.String) for c in columns],
        separator=":",
        ignore_nulls=True,
    )
    return pl.lit(":") + joined + pl.lit(":")


def _as_list(search: Search | None) -> list[str | pl.Expr]:
    if search is None:
        return []
    one = isinstance(search, (str, pl.Expr, pl.DataFrame, pl.LazyFrame))
    items: list[Any] = [search] if one else list(search)
    for item in items:
        if isinstance(item, pl.DataFrame):
            raise TypeError(
                "A table of fields cannot be used here, or together with another "
                "search. Filter the table itself: table.filter(...)."
            )
        if isinstance(item, pl.LazyFrame):
            raise TypeError("Use collect() to make a DataFrame of the LazyFrame.")
        if not isinstance(item, (str, pl.Expr)):
            raise TypeError(
                "search must be a string, a Polars expression, or a list of them, "
                f"not {type(item).__name__}."
            )
    return items


def filter_inventory(
    df: pl.DataFrame,
    search: Search | None,
    *,
    translate: bool = True,
    extra: Mapping[str, pl.Expr] | None = None,
) -> tuple[pl.DataFrame, list[_search_map.Translation]]:
    """
    Return the rows that match every part of *search*.

    Expressions are applied exactly as written. A string that matches nothing
    is tried again with the names used by the other centre, NOAA or ECMWF; the
    second result says for which strings that was needed.

    *extra* holds more columns for the result. Expressions can use them too, but
    strings are matched without them.
    """
    items = _as_list(search)
    more = extra or {}
    if not items or df.is_empty():
        return df.with_columns(**more), []

    translations: list[_search_map.Translation] = []
    keep = pl.lit(True)
    text = df.select(search_text(df).alias("text"))["text"]
    for item in items:
        if isinstance(item, pl.Expr):
            keep &= item
            continue
        matches = text.str.contains(item)
        if translate and not matches.any():
            translation = _search_map.translate(df, item)
            if translation is not None:
                translations.append(translation)
                matches = pl.Series(range(df.height)).is_in(translation.rows)
        keep &= pl.lit(matches)
    return df.with_columns(**more).filter(keep), translations


def show_search(search: Search | pl.DataFrame | None) -> str:
    """Return a search as text for a message."""
    if isinstance(search, pl.DataFrame):
        return "the table"
    items = [i if isinstance(i, str) else str(i) for i in _as_list(search)]
    return repr(items[0]) if len(items) == 1 else repr(items)


def search_key(search: Search) -> str:
    """Return a short text that is always the same for the same search."""
    if isinstance(search, str):
        content = search.encode()
    else:
        # The printed form of an expression can be shortened, which would let
        # two different filters share a file, so use its complete form.
        content = b"\0".join(
            item.encode() if isinstance(item, str) else item.meta.serialize()
            for item in _as_list(search)
        )
    return hashlib.blake2b(content, digest_size=4).hexdigest()


def count_extra_fields(df: pl.DataFrame, selected: pl.DataFrame) -> int:
    """
    Count fields that will be downloaded although they were not selected.

    Several fields can be packed in one GRIB message (often U and V wind), and
    a message can only be downloaded whole.
    """
    if "submessage" not in df.columns or selected.is_empty():
        return 0
    together = df.join(
        selected.select("source", "grib_message").unique(),
        on=["source", "grib_message"],
        how="semi",
    )
    return together.height - selected.height


# ---------------------------------------------------------------------------
# Byte ranges
# ---------------------------------------------------------------------------


def create_download_groups(df: pl.DataFrame) -> pl.DataFrame:
    """
    Join selected messages that touch each other into single byte ranges.

    Works for one or many source files. Files keep the order in which they
    first appear in *df*; ranges within a file are sorted.

    Returns
    -------
    pl.DataFrame
        Columns ``download_group``, ``source``, ``start_byte``, ``end_byte``.
    """
    schema = {
        "download_group": pl.Int64,
        "source": pl.String,
        "start_byte": pl.Int64,
        "end_byte": pl.Int64,
    }
    if df.is_empty():
        return pl.DataFrame(schema=schema)

    ranges = (
        df.select("source", "start_byte", "end_byte")
        .with_row_index("order")
        .with_columns(pl.col("order").min().over("source"))
        .unique()
        .sort("order", "start_byte")
    )
    touches_previous = (pl.col("source") == pl.col("source").shift()) & (
        pl.col("start_byte") == pl.col("end_byte").shift() + 1
    )
    groups = (
        ranges.with_columns(
            (~touches_previous.fill_null(False))
            .cum_sum()
            .cast(pl.Int64)
            .alias("download_group")
        )
        .group_by("download_group", maintain_order=True)
        .agg(
            pl.col("source").first(),
            pl.col("start_byte").first(),
            pl.col("end_byte").last(),
        )
    )
    log.debug("Joined %d messages into %d ranges", df.height, groups.height)
    return groups


# ---------------------------------------------------------------------------
# Making an index for a local file
# ---------------------------------------------------------------------------

_multi_field_lock = Lock()


def _wgrib2_index(grib_path: Path) -> str:
    assert _WGRIB2 is not None
    result = subprocess.run(
        [_WGRIB2, "-s", str(grib_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"wgrib2 failed ({result.returncode}):\n{result.stderr}")
    return result.stdout


def _import_eccodes() -> Any:
    try:
        import eccodes
    except ImportError:
        raise ImportError(
            "Making an index needs wgrib2 or the eccodes package. "
            "Install it with: pip install 'herbie-data[cfgrib]'"
        ) from None
    return eccodes


def _describe(eccodes: Any, handle: int) -> dict[str, str]:
    """Return what ecCodes knows about a field, named as in ECMWF's index."""

    def get(key: str) -> str | None:
        try:
            value = str(eccodes.codes_get(handle, key))
        except eccodes.CodesInternalError:
            return None
        return None if value in ("unknown", "undef", "MISSING") else value

    level_type = get("typeOfLevel")
    param, name, units = get("shortName"), get("name"), get("units")
    keys = ("discipline", "parameterCategory", "parameterNumber")
    number = "-".join(get(key) or "" for key in keys)
    variable = abbreviation(number, get("centre"))
    if param is None:
        # Many of NCEP's own variables have no name in ecCodes.
        param = variable or number
        name = units = None
    record = {
        "domain": get("domain"),
        "date": get("dataDate"),
        # Asking for "dataTime" makes ecCodes complain about seconds.
        "time": (get("hour") or "0").zfill(2) + (get("minute") or "0").zfill(2),
        "expver": get("expver"),
        "class": get("class"),
        "type": get("type"),
        "stream": get("stream"),
        "step": _step_text(get),
        "levelist": get("levelist"),
        "levtype": get("levtype") or level_type,
        "number": get("number"),
        "param": param,
        "variable": variable,
        "level": _level_text(get, level_type),
        "typeOfLevel": level_type,
        "percentile": get("percentileValue"),
        "threshold": threshold(get),
        "name": name,
        "units": units,
    }
    return {key: value for key, value in record.items() if value is not None}


def _step_text(get: Callable[[str], str | None]) -> str | None:
    """Return the lead time, such as ``6`` or ``0-6``."""
    first, length = int(get("forecastTime") or 0), get("lengthOfTimeRange")
    if first >= -(2**30):
        return get("stepRange")
    # A day that began before the run. GRIB marks a negative number with its
    # first bit, which ecCodes reads as part of the number.
    first = -(first + 2**31)
    return f"{first}-{first + int(length)}" if length else f"{first}"


_MISSING = {-127, 255, 2**31 - 1, 1 - 2**31, 2**32 - 1}
"""Numbers that mean "no value" in GRIB2, in one byte or four."""


_LEVELS = {
    "isobaricInhPa": "{} mb",
    "isobaricInPa": "{} mb",
    "isobaricLayer": "{}-{} mb",
    "pressureFromGroundLayer": "{}-{} mb above ground",
    "heightAboveGround": "{} m above ground",
    "heightAboveGroundLayer": "{}-{} m above ground",
    "heightAboveSea": "{} m above mean sea level",
    "depthBelowSea": "{} m below sea level",
    "depthBelowLand": "{} m below ground",
    "depthBelowLandLayer": "{}-{} m below ground",
    "hybrid": "{} hybrid level",
    "sigma": "{} sigma level",
    "sigmaLayer": "{}-{} sigma layer",
    "theta": "{} K isentropic level",
    "isothermal": "{} K level",
    "potentialVorticity": "PV={} (Km^2/kg/s) surface",
    "surface": "surface",
    "meanSea": "mean sea level",
    "nominalTop": "top of atmosphere",
    "isothermZero": "0C isotherm",
    "atmosphere": "entire atmosphere",
    "atmosphereSingleLayer": "entire atmosphere (considered as a single layer)",
    "highestTroposphericFreezing": "highest tropospheric freezing level",
    "lowestLevelWetBulb0": "lowest level of the wet bulb zero",
    "adiabaticCondensation": "level of adiabatic condensation from sfc",
    "freeConvection": "level of free convection",
    "equilibrium": "equilibrium level",
}
"""How wgrib2 writes the levels of ecCodes."""
_IN_PASCAL = {
    "isobaricInhPa",
    "isobaricInPa",
    "isobaricLayer",
    "pressureFromGroundLayer",
}
"""Levels that GRIB2 has in Pa, and wgrib2 writes in mb."""


def _surface(get: Callable[[str], str | None], which: str) -> float | None:
    """
    Return the exact value of the ``First`` or ``Second`` surface of a level.

    ecCodes rounds ``level`` to whole numbers. GRIB1 does not have these keys.
    """
    value, factor = (
        get(f"{key}Of{which}FixedSurface") for key in ("scaledValue", "scaleFactor")
    )
    if value is None or int(value) in _MISSING:
        return None
    number, power = int(value), int(factor or 0)
    if number < -(2**30):
        # GRIB marks a negative number with its first bit, which ecCodes reads as
        # part of the number.
        number = -(number + 2**31)
    return number / 10 ** (0 if power in _MISSING else power)


def _level_text(get: Callable[[str], str | None], kind: str | None) -> str | None:
    """Return the level as in a wgrib2 index, such as ``2 m above ground``."""
    if kind is None:
        return None
    if kind not in _LEVELS:
        words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", kind).lower()
        if " cloud " in words and not words.endswith("layer"):
            words += " level"
        value = get("level")
        return words if value in (None, "0") else f"{words} {value}"

    values = [_surface(get, "First"), _surface(get, "Second")]
    if kind in _IN_PASCAL:
        values = [None if value is None else value / 100 for value in values]
    exact = [None if value is None else f"{value:g}" for value in values]
    if kind == "depthBelowLand" and exact[0] == "0":
        return "0 m underground"
    keys = ("topLevel", "bottomLevel") if kind.endswith("Layer") else ("level",)
    whole = [get(key) for key in keys]
    if kind == "isobaricInPa" and exact[0] is None and whole[0]:
        whole = [f"{float(whole[0]) / 100:g}"]
    return _LEVELS[kind].format(
        *(a or b for a, b in zip(exact, whole, strict=False)),
    )


def threshold(get: Callable[[str], str | None]) -> str | None:
    """Return the condition of a probability, for example ``> 0.0254``."""
    kind = get("probabilityType")
    if kind is None or not kind.isdigit():
        return None

    def limit(which: str) -> str | None:
        value = get(f"scaledValueOf{which}Limit")
        factor = int(get(f"scaleFactorOf{which}Limit") or 0)
        if value is None or int(value) in _MISSING:
            return None
        return f"{int(value) / 10 ** (0 if factor in _MISSING else factor):g}"

    lower, upper = limit("Lower"), limit("Upper")
    if lower and upper and kind == "2":
        return f"{lower} to {upper}"
    # Tables: 0 below lower, 1 above upper, 3 above lower, 4 below upper.
    sign, value = {
        "0": ("<", lower),
        "1": (">", upper),
        "3": (">", lower),
        "4": ("<", upper),
    }.get(kind, ("", None))
    return f"{sign} {value}" if value else None


def _eccodes_index(grib_path: Path) -> str:
    """List a file with ecCodes, in the same format as ECMWF's index files."""
    eccodes = _import_eccodes()
    lines: list[str] = []
    # Reading several fields per message is a global switch in ecCodes, so only
    # one thread may use it, and it is put back afterwards.
    with _multi_field_lock, grib_path.open("rb") as file, grib_path.open("rb") as raw:
        eccodes.codes_grib_multi_support_on()
        # Before 2.51, a damaged file makes the files after it look empty.
        eccodes.codes_grib_multi_support_reset_file(file)
        try:
            while (handle := eccodes.codes_grib_new_from_file(file)) is not None:
                try:
                    offset = int(eccodes.codes_get(handle, "offset", int))
                    raw.seek(offset)
                    # With several fields in a message, ecCodes only tells the
                    # length of one. That of a very large GRIB1 file it does know.
                    length = message_length(raw.read(16)) or int(
                        eccodes.codes_get(handle, "totalLength", int)
                    )
                    span = {"_offset": offset, "_length": length}
                    lines.append(json.dumps(_describe(eccodes, handle) | span))
                finally:
                    eccodes.codes_release(handle)
        except eccodes.CodesInternalError as error:
            raise RuntimeError(f"ecCodes could not read {grib_path}: {error}") from None
        finally:
            eccodes.codes_grib_multi_support_off()
    if not lines:
        raise RuntimeError(f"ecCodes found no fields in {grib_path}.")
    return "\n".join(lines) + "\n"


_SCAN_FORMAT = 2
"""Raise this if saved scans must be made again, as their content has changed."""


def _read_scan(path: Path, key: dict[str, Any], url: str) -> pl.DataFrame | None:
    """Return the fields found by an earlier scan, if the file is still the same."""
    try:
        first, _, rest = path.read_text(encoding="utf-8").partition("\n")
        return _read_eccodes(rest, url) if json.loads(first) == key else None
    except (OSError, ValueError, pl.exceptions.PolarsError):
        return None  # There is none, or it is damaged.


def _save_scan(path: Path, text: str) -> None:
    """Save the result of a scan; it is only a convenience, so it may fail."""
    part = path.with_name(f"{path.name}.{uuid4().hex[:8]}.part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        part.write_text(text, encoding="utf-8", newline="\n")
        part.replace(path)
    except OSError as error:
        log.debug("Could not save %s: %s", path, error)
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)


def read_remote_headers(
    url: str,
    size: int,
    *,
    progress: Callable[[int, float], None] | None = None,
    save_to: Path | None = None,
    modified: str = "",
    overwrite: bool = False,
) -> pl.DataFrame:
    """
    Return the inventory of a remote file that has no index.

    Parameters
    ----------
    url, size
        Address and size of the file.
    progress
        Called with the number of messages read and the part of the file done.
    save_to
        Where the result is kept, so that the file is scanned only once. It is
        not used if the size or *modified* are no longer the same.
    modified
        When the file was last changed, according to the server.
    overwrite
        Scan the file even if there is a saved result.
    """
    key = {"format": _SCAN_FORMAT, "size": size, "modified": modified}
    if save_to and not overwrite:
        saved = _read_scan(save_to, key, url)
        if saved is not None:
            log.debug("Used the saved scan %s", save_to)
            return saved

    eccodes = _import_eccodes()
    lines: list[str] = []
    fields = read_headers(url, size, progress=progress)
    with _multi_field_lock:
        for offset, length, header in fields:
            handle = eccodes.codes_new_from_message(header)
            try:
                span = {"_offset": offset, "_length": length}
                lines.append(json.dumps(_describe(eccodes, handle) | span))
            finally:
                eccodes.codes_release(handle)
    text = "\n".join(lines)
    # With a single field, reading the file again is as quick as asking for it.
    if save_to and len(lines) > 1:
        _save_scan(save_to, f"{json.dumps(key)}\n{text}\n")
    return _read_eccodes(text, url)


def read_local_headers(
    path: Path, *, save_to: Path | None = None, overwrite: bool = False
) -> pl.DataFrame:
    """
    Return the inventory of a local file, without making an index next to it.

    The result is kept in *save_to* and used again while the file is the same,
    unless *overwrite* is True.
    """
    if save_to is None:
        return _read_eccodes(_eccodes_index(path), str(path))
    status = path.stat()
    key = {
        "format": _SCAN_FORMAT,
        "size": status.st_size,
        "modified": status.st_mtime_ns,
    }
    if not overwrite:
        saved = _read_scan(save_to, key, str(path))
        if saved is not None:
            return saved
    text = _eccodes_index(path)
    _save_scan(save_to, f"{json.dumps(key)}\n{text}")
    return _read_eccodes(text, str(path))


def generate_local_index(
    grib_path: str | Path,
    method: Literal["auto", "wgrib2", "eccodes"] = "auto",
    *,
    overwrite: bool = False,
) -> Path:
    """
    Write an index next to a local GRIB file and return its path.

    Parameters
    ----------
    grib_path
        Path to the local GRIB file.
    method
        ``"wgrib2"`` writes ``<file>.idx``; ``"eccodes"`` writes
        ``<file>.index`` with ECMWF's names for variables and levels.
        ``"auto"`` uses wgrib2 if it is installed, otherwise eccodes.
    overwrite
        Make the index again even if it exists.
    """
    grib_path = Path(grib_path)
    if method == "auto":
        method = "wgrib2" if _WGRIB2 else "eccodes"
    if method not in ("wgrib2", "eccodes"):
        raise ValueError(
            f"Unknown index method {method!r}. Use 'auto', 'wgrib2' or 'eccodes'."
        )

    suffix = ".idx" if method == "wgrib2" else ".index"
    path = grib_path.with_name(grib_path.name + suffix)
    if path.exists() and not overwrite:
        return path
    if method == "wgrib2" and not _WGRIB2:
        raise RuntimeError("index_fallback_method='wgrib2' but wgrib2 is not on PATH.")

    make = _wgrib2_index if method == "wgrib2" else _eccodes_index
    path.write_text(make(grib_path), encoding="utf-8", newline="\n")
    return path
