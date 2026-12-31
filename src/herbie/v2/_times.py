"""Reading dates, lead times and durations given by the user."""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from datetime import date as Date
from typing import Any

import polars as pl

_EPOCH = datetime(1970, 1, 1)
_UNITS = {"week": "w", "day": "d", "hour": "h", "hr": "h", "minute": "m", "min": "m"}


def _kind(value: Any) -> str:
    """Return numpy's letter for the type of a numpy value, otherwise ''."""
    return getattr(getattr(value, "dtype", None), "kind", "")


def is_several(value: Any) -> bool:
    """Return True for a list, range, Series or array, but not for text."""
    return isinstance(value, Iterable) and not isinstance(value, (str, bytes, Date))


def parse_date(value: Any) -> datetime:
    """
    Return a time as a naive UTC datetime.

    Text must start with the year: ``2024-06-15 18:00``, ``2024-06-15T18Z``,
    ``2024/6/15``, ``20240615`` or ``2024061518``. A time zone is converted to
    UTC. Python, Polars, numpy and pandas values are accepted too.
    """
    parsed: Any = value
    if isinstance(value, str):
        parsed = _read_date(value)
    elif _kind(value) == "M":  # numpy.datetime64
        parsed = value.astype("datetime64[us]").item()

    # Not-a-time values are the only ones that differ from themselves.
    if not isinstance(parsed, Date) or parsed != parsed:  # noqa: PLR0124
        raise ValueError(
            f"date={value!r} is not a date Herbie can read. Use a datetime, or "
            "text that starts with the year, such as '2024-06-15 18:00'."
        )
    if not isinstance(parsed, datetime):
        return datetime(parsed.year, parsed.month, parsed.day)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC)
    # Built again so that a pandas Timestamp becomes an ordinary datetime.
    day = datetime(parsed.year, parsed.month, parsed.day)
    return day + timedelta(
        hours=parsed.hour,
        minutes=parsed.minute,
        seconds=parsed.second,
        microseconds=parsed.microsecond,
    )


def _read_date(text: str) -> datetime | None:
    # Polars would read 06/05/2024 as 6 May, so the year must come first.
    text = text.strip()
    if not re.match(r"\d{4}([-/]\d{1,2}[-/]\d|\d{4})", text):
        return None
    # Polars does not know compact dates, nor hours without minutes.
    text = re.sub(r"^(\d{4})(\d\d)(\d\d)[ T]?", r"\1-\2-\3 ", text).strip()
    text = re.sub(
        r"([ T]\d\d):?(\d\d)?(?=$|Z|[+-])",
        lambda match: f"{match[1]}:{match[2] or '00'}",
        text,
    )
    try:
        return pl.Series([text]).str.to_datetime(time_zone="UTC", time_unit="us").item()
    except pl.exceptions.PolarsError:
        return None


def parse_duration(value: Any) -> timedelta:
    """
    Return a length of time.

    Text is written as in Polars (``6h``, ``1d12h``, ``30m``) or in words
    (``6 hours``, ``1 day``). In both, ``m`` means minutes.
    """
    if isinstance(value, timedelta) and value == value:  # noqa: PLR0124
        return value
    if _kind(value) == "m":  # numpy.timedelta64
        value = value.astype("timedelta64[us]").item()
        if isinstance(value, timedelta):
            return value
    if isinstance(value, str):
        text = re.sub(
            r"(week|day|hour|hr|minute|min)s?",
            lambda match: _UNITS[match[1]],
            re.sub(r"[\s,]+", "", value.lower()),
        )
        if re.fullmatch(r"-?(\d+[wdhms])+", text):
            return pl.select(pl.lit(_EPOCH).dt.offset_by(text)).item() - _EPOCH
    raise ValueError(
        f"Cannot read {value!r} as a length of time. Use text such as '6h' or "
        "'1 day', or a timedelta."
    )


def parse_step(value: Any) -> int:
    """Return a lead time in whole hours."""
    hours: Any = value
    if _kind(value) in ("i", "u", "f"):
        hours = value.item()
    elif isinstance(value, str) and re.fullmatch(r"\s*[+-]?\d+(\.\d+)?\s*", value):
        hours = float(value)
    elif not isinstance(value, (int, float)):
        try:
            hours = parse_duration(value) / timedelta(hours=1)
        except ValueError:
            raise ValueError(
                f"Cannot read step={value!r}. Use hours (6) or text such as "
                "'6h' or '1 day'."
            ) from None
    if hours != hours or hours != int(hours) or hours < 0:  # noqa: PLR0124
        raise ValueError(
            f"step={value!r} is not possible: a lead time is a whole number of "
            "hours, 0 or more."
        )
    return int(hours)
