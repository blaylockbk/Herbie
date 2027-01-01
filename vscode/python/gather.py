"""Write the code and the commands that download the fields of an image or a movie."""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

import bulk
import metadata

MOST_COMMANDS = 60
"""With more of them, the Python code is the better way."""


@dataclass
class Need:
    """The fields that are needed of one file."""

    model: str
    run: str
    step: int
    options: dict[str, Any]
    """Those of Herbie, also ``priority``."""
    fields: tuple[str, ...]
    """What they are, such as ``TMP 2 m above ground``."""
    searches: list[str]
    levels: tuple[float, ...] = ()
    """The levels to take of NetCDF files, which have many."""


@dataclass
class Group:
    """Files that need the same fields, which one call of Herbie can download."""

    model: str
    options: dict[str, Any]
    levels: tuple[float, ...] = ()
    files: list[tuple[str, int]] = field(default_factory=list)
    searches: dict[str, None] = field(default_factory=dict)
    members: list[Any] = field(default_factory=list)

    @property
    def runs(self) -> dict[str, list[int]]:
        """The lead times of each run."""
        found: dict[str, list[int]] = {}
        for run, step in self.files:
            found.setdefault(run, []).append(step)
        return found

    def rectangles(self) -> list[tuple[list[str], list[int]]]:
        """Return runs and lead times of which every combination is wanted."""
        found: dict[tuple[int, ...], list[str]] = {}
        for run, steps in self.runs.items():
            found.setdefault(tuple(steps), []).append(run)
        return [(runs, list(steps)) for steps, runs in found.items()]


def groups(needs: Iterable[Need]) -> list[Group]:
    """Put files together that need the same fields, and then members of an ensemble."""
    found: dict[str, Group] = {}
    for need in sorted(needs, key=lambda n: (n.run, n.step)):
        key = json.dumps(
            [need.model, need.options, need.fields, need.levels], sort_keys=True
        )
        one = found.setdefault(key, Group(need.model, need.options, need.levels))
        one.files.append((need.run, need.step))
        one.searches |= dict.fromkeys(need.searches)
    together: dict[str, Group] = {}
    for one in found.values():
        rest = {k: v for k, v in one.options.items() if k != "member"}
        key = json.dumps(
            [one.model, rest, one.files, [*one.searches], one.levels], sort_keys=True
        )
        first = together.setdefault(key, one)
        if "member" in one.options:
            first.members.append(one.options["member"])
    return list(together.values())


def commands(
    found: list[Group], more: dict[str, Any], combine: str = ""
) -> list[list[str]] | None:
    """
    Return the arguments of ``herbie`` for each command, or None if that does not work.

    One command makes one file, so *combine* needs everything in a single command.
    """
    from datetime import datetime

    result = []
    for one in found:
        for member in one.members or [None]:
            options = one.options | more
            if member is not None:
                options["member"] = member
            for runs, steps in one.rectangles():
                times = [datetime.strptime(run, "%Y-%m-%d %H:%M") for run in runs]
                words = bulk.words(one.model, times, steps, [*one.searches], options)
                if words is None:
                    return None
                if one.levels:
                    words += ["--sel", f"level={spelled(one.levels)}"]
                result.append(words)
    if len(result) > (1 if combine else MOST_COMMANDS):
        return None
    return [[*words, "--combine", combine] for words in result] if combine else result


def spelled(levels: Iterable[float]) -> str:
    """Write levels with commas between them."""
    return ",".join(f"{level:g}" for level in levels)


def call(one: Group, more: dict[str, Any]) -> str:
    """Return the code for the files of a group."""
    options = one.options | more
    if len(one.members) > 1:
        options["member"] = one.members
    parts = one.rectangles()
    words = "".join(f", {k}={bulk.quoted(v)}" for k, v in options.items())
    if len(parts) == 1:
        runs, steps = parts[0]
        return f"{one.model}({bulk.quoted(runs)}, step={bulk.spaced(steps)}{words})"
    files = ", ".join(f'("{run}", {step})' for run, step in one.files)
    if len(one.members) > 1:
        words = words.replace(f"member={bulk.quoted(one.members)}", "member=member")
        members = f" for member in {bulk.quoted(one.members)}"
    else:
        members = ""
    return (
        f"HerbieCollection([{one.model}(run, step{words}) "
        f"for run, step in [{files}]{members}])"
    )


def python_code(found: list[Group], more: dict[str, Any], combine: str = "") -> str:
    """Return a script that downloads the fields, each file alone or all into *combine*."""
    import netcdf

    from herbie.v2 import Herbie

    names = {one.model for one in found}
    by_variable = any(netcdf.is_netcdf(Herbie[name]) for name in names)
    if any(len(one.rectangles()) > 1 for one in found):
        names.add("HerbieCollection")
    is_joined = bool(combine) and len(found) > 1
    lines = [
        *metadata.inline(netcdf.PACKAGES if by_variable else ()),
        '"""Download the fields of an image or a movie."""',
        *(["", "from pathlib import Path"] if is_joined else []),
        "",
        f"from herbie.v2 import {', '.join(sorted(names))}",
        "",
    ]
    if len(found) > 1:
        lines.append("paths = []")
    for one in found:
        searches = "".join(f'r"{text}", ' for text in one.searches)
        lines += [f"H = {call(one, more)}", f"variables = [{searches}]"]
        levels = spelled(one.levels).replace(",", ", ")
        sel = f', sel={{"level": [{levels}]}}' if levels else ""
        if len(found) > 1:
            # One object has no option for errors, and always stops.
            is_one = len(one.files) == 1 and len(one.members) < 2 and by_variable
            stop = "" if is_one else ', errors="raise"'
            lines += [f'paths += H.download("|".join(variables){stop}{sel})', ""]
        elif combine:
            target = f'{bulk.quoted(combine)}, "|".join(variables)'
            lines.append(f'H.write_grib({target}, errors="raise")')
        else:
            lines.append(f'paths = H.download("|".join(variables){sel})')
    if is_joined:
        lines += [
            "# GRIB messages stand on their own, so files can be joined end to end.",
            f'with Path({bulk.quoted(combine)}).open("wb") as whole:',
            "    for path in paths:",
            "        whole.write(path.read_bytes())",
        ]
    return "\n".join(lines) + "\n"
