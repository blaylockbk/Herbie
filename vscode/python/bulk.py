"""Write the code that downloads many files, for the bulk download of the page."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from datetime import datetime
from typing import Any

import metadata

# The command prompt of Windows takes 8191 characters, and uvx needs some too.
LONGEST_COMMAND = 7000


def escape(text: str) -> str:
    """Escape what has a meaning in a regular expression, but leave spaces readable."""
    return re.sub(r"([.^$*+?{}\[\]\\|()])", r"\\\1", text)


def patterns(df: Any) -> list[str]:
    """Return for each field a search that finds it at every lead time of every run."""
    from herbie.v2._inventory import search_text

    texts = df.select(search_text(df).alias("text"))["text"].to_list()
    name = next((c for c in ("variable", "param") if c in df.columns), None)
    levels = [c for c in ("level", "levelist", "levtype") if c in df.columns]
    found = []
    for text, row in zip(texts, df.iter_rows(named=True), strict=True):
        parts = [str(row[c]) for c in levels if row[c] is not None]
        words = [str(row[name])] if name and row[name] is not None else []
        # The text begins with the variable and its level, and goes on with the time.
        for some in (words + parts, words):
            start = f":{':'.join(some)}:"
            if some and text.startswith(start):
                found.append(escape(start))
                break
        else:
            found.append(escape(text))
    return found


def spaced(numbers: Sequence[int]) -> str:
    """Write numbers as Python code: as a range if they are evenly spaced."""
    if len(numbers) > 2:
        step = numbers[1] - numbers[0]
        if list(numbers) == list(range(numbers[0], numbers[-1] + 1, step)):
            start = f"{numbers[0]}, " if numbers[0] or step > 1 else ""
            return f"range({start}{numbers[-1] + 1}{f', {step}' if step > 1 else ''})"
    return f"[{', '.join(map(str, numbers))}]"


def quoted(value: Any) -> str:
    """Write a value as Python code, with double quotes around text."""
    if isinstance(value, list):
        return f"[{', '.join(map(quoted, value))}]"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    return repr(value)


def python_code(
    model: str,
    first: datetime,
    last: datetime,
    minutes: Sequence[int],
    steps: Sequence[int],
    searches: Sequence[str],
    options: dict[str, Any],
) -> str:
    """Return a script that does the same as the page. *minutes* are those of a day."""
    if all(minute % 60 == 0 for minute in minutes):
        unit, times = "hour", [minute // 60 for minute in minutes]
    else:
        unit, times = "minute", list(minutes)
    import netcdf

    from herbie.v2 import Herbie

    packages = netcdf.PACKAGES if netcdf.is_netcdf(Herbie[model]) else ()
    lines = [
        *metadata.inline(packages),
        "# This installs what it needs and runs it: uv run download.py",
        "",
        "from datetime import datetime, timedelta",
        "",
        f"from herbie.v2 import {model}",
        "",
        f"first = datetime({first.year}, {first.month}, {first.day})",
        f"last = datetime({last.year}, {last.month}, {last.day})",
        "runs = [",
        f"    first + timedelta(days=day, {unit}s={unit})",
        "    for day in range((last - first).days + 1)",
        f"    for {unit} in {spaced(times)}",
        "]",
        "",
        f"H = {model}(",
        "    runs,",
        f"    step={spaced(steps)},",
        *(f"    {name}={quoted(value)}," for name, value in options.items()),
        ")",
        "",
        "# Files that do not exist are left out, with a warning.",
    ]
    if searches:
        lines += ["variables = [", *(f'    r"{text}",' for text in searches), "]"]
        lines.append('paths = H.download("|".join(variables))')
    else:
        lines.append("paths = H.download()")
    return "\n".join(lines) + "\n"


def words(
    model: str,
    runs: Sequence[datetime],
    steps: Sequence[int],
    searches: Sequence[str],
    options: dict[str, Any],
) -> list[str] | None:
    """Return the arguments of ``herbie``, or None if they would be too long."""
    pattern = "%Y%m%d%H%M" if any(run.minute for run in runs) else "%Y%m%d%H"
    result = ["download", "-m", model, "-d", *(f"{run:{pattern}}" for run in runs)]
    result += ["-f", *map(str, steps)]
    for name, value in options.items():
        if name == "priority":
            result += ["-p", *value]
        elif name == "save_dir":
            result += ["-o", str(value)]
        else:
            result.append(f"--{name}={value}")
    if searches:
        result += ["--subset", "|".join(searches)]
    return result if sum(len(word) + 3 for word in result) < LONGEST_COMMAND else None
