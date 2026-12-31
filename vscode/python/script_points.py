"""
Write the Python code that makes the same time series or skew-T as the page.

A time series gets a short function for each variable. A skew-T gets a copy of the code in
points.py, so that its numbers cannot differ.
"""

from __future__ import annotations

import itertools
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import maps
from bulk import quoted, spaced
from script import Code, Script, Source, in_units, number, raw

# ---------------------------------------------------------------------------
# Searches that depend on the lead time
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Shifted:
    """A lead time in a text, or one that is some hours before it."""

    before: int

    def at(self, step: int) -> str:
        """Return the number for a lead time."""
        return str(step - self.before)

    @property
    def code(self) -> str:
        """Return the code in an f-string."""
        return f"{{step - {self.before}}}" if self.before else "{step}"


def _readings(text: str, step: int) -> list[list[str | Shifted]]:
    """Return the ways in which the numbers of a text can depend on the lead time."""
    choices: list[list[str | Shifted]] = []
    for part in re.split(r"(\d+)", text):
        found: list[str | Shifted] = [part]
        if part.isdigit() and str(int(part)) == part and 0 <= step - int(part) <= 24:
            found.append(Shifted(step - int(part)))
        choices.append(found)
    if len(choices) > 25:
        return [[text]]
    return [list(way) for way in itertools.islice(itertools.product(*choices), 512)]


def template(texts: dict[int, str]) -> tuple[list[str | Shifted], dict[int, str]]:
    """Return what fits the most lead times, and the texts of the others."""

    def fits(way: list[str | Shifted], step: int) -> bool:
        text = "".join(w if isinstance(w, str) else w.at(step) for w in way)
        return text == texts[step]

    steps = sorted(texts)
    samples = {steps[0], steps[len(steps) // 2], steps[-1]}
    ways = [way for step in samples for way in _readings(texts[step], step)]
    best = max(ways, key=lambda way: sum(fits(way, step) for step in steps))
    return best, {step: texts[step] for step in steps if not fits(best, step)}


def search_code(
    found: dict[int, tuple[str | None, str | None]], name: str
) -> tuple[str, list[str]]:
    """
    Return the search for a field at every lead time, and the lines that it needs.

    *found* has for each lead time a search with the variable and its level, and one with
    the whole text, or None if that finds more than one field.
    """
    short = {one for one, _ in found.values()}
    if len(short) == 1 and None not in short:
        return short.pop() or "", []
    texts = {step: whole for step, (_, whole) in found.items() if whole}
    if len(texts) < len(found):
        raise ValueError(
            "The files have this variable more than once under the same name, so there "
            "is no search that finds only this one."
        )
    way, others = template(texts)
    varies = any(isinstance(part, Shifted) for part in way)
    member = any("{member}" in part for part in way if isinstance(part, str))
    text = "".join(part if isinstance(part, str) else part.code for part in way)
    code = f"f{raw(text)}" if varies or member else raw(text)
    if not others:
        return (Code(code) if varies or member else text), []
    marked = "f" if member else ""
    lines = [
        "# At these lead times, the field has another name",
        f"{name} = {{",
        *(f"    {step}: {marked}{raw(text)}," for step, text in others.items()),
        "}",
    ]
    return Code(f"{name}.get(step, {code})"), lines


# ---------------------------------------------------------------------------
# Time series
# ---------------------------------------------------------------------------


@dataclass
class Plot:
    """One variable of a time series."""

    title: str
    units: str
    kind: str
    source: Source
    """The searches can be `Code`, which uses the lead time and the member."""
    needs: list[str] = field(default_factory=list)
    """Lines that the searches need."""
    turn: float = 0
    """Angle from the y axis of the grid to north at the point, in degrees."""
    dots: bool = False
    barbs: bool = False


class PointScript(Script):
    """A script for one point."""

    turn: float = 0

    def __init__(self) -> None:
        """Begin with an empty script."""
        super().__init__(None)  # type: ignore[arg-type]
        self.imports = {"import matplotlib.pyplot as plt", "import numpy as np"}

    def reader(self, layer: Any) -> str:
        """Return the name of the function that reads the value at the point."""
        return "read"

    def turned(self, layer: Any) -> list[str]:
        """Return the lines that make a direction relative to true north."""
        if not self.turn:
            return []
        return [
            "# The wind is relative to the grid, which does not point north here.",
            f"toward = toward - np.radians({number(round(self.turn, 4))})",
        ]

    def wind(self, layer: Any) -> list[str]:
        """Return the lines that turn u and v to true north, in knots."""
        lines = ["speed, toward = np.hypot(u, v) * 3.6 / 1.852, np.arctan2(u, v)"]
        return [*lines, *self.turned(layer)]


def zigzag(layer: Any) -> str:
    """Return the argument of `at_point` for files with rows in turns."""
    return ", zigzag=True" if layer.attrs.get("GRIB_alternativeRowScanning") else ""


class Series(PointScript):
    """A time series at one point, with several runs or with the members of one."""

    def __init__(
        self,
        *,
        title: str,
        place: tuple[float, float],
        runs: dict[str, list[int]],
        plots: list[Plot],
        members: list[int] | None = None,
        view: str = "both",
        missing: list[str] | None = None,
    ) -> None:
        """Begin with an empty script; *view* is that of the page for members."""
        super().__init__()
        self.title, self.place, self.runs, self.plots = title, place, runs, plots
        self.members, self.view, self.missing = members, view, missing or []

    def write(self) -> str:
        """Return the whole script."""
        self.imports |= {
            "from concurrent.futures import ThreadPoolExecutor",
            "from datetime import datetime, timedelta",
            "from threading import Lock",
            "from matplotlib.dates import AutoDateLocator, ConciseDateFormatter",
        }
        self.models.add("DataNotFoundError")
        self.copy("at_point")
        self.files_and_place()
        names = [self.getter(i, plot) for i, plot in enumerate(self.plots)]
        self.follow()
        self.draw(names)
        return self.whole(self.title, "series.py", self.missing)

    def files_and_place(self) -> None:
        """Say which files are read, and where."""
        source = self.plots[0].source
        self.add("# The runs, and the lead times in hours", "runs = {")
        self.add(
            *(f'    "{run}": {spaced(steps)},' for run, steps in self.runs.items()), "}"
        )
        if self.members:
            self.add(f"members = {spaced(self.members)}")
        self.add(
            f"place = ({number(self.place[0])}, {number(self.place[1])})  # Latitude and longitude",
            "lock = Lock()  # ecCodes reads one file at a time",
            "",
            "",
        )
        options = {**(source.file.get("options") or {}), "verbose": False}
        one = source.file | {"run": Code("run"), "step": "step", "options": options}
        own = "member" if self.members and source.member_option else ""
        code = self.herbie(one, member=own).replace("\n", "\n    ")
        self.add(
            f"def open_file(run, step{', member' if self.members else ''}):",
            '    """Say which file has the forecast. This does not download it."""',
            f"    return {code}",
            "",
            "",
            "def read(H, search, name):",
            '    """Return the value at the place, as an array with one number."""',
            "    H.download(search)  # Several of these can run at the same time.",
            "    with lock:",
            f"        value = at_point(H, search, name, place{zigzag(source.layer)})",
            "    return np.ma.masked_invalid([value.item()])",
            "",
            "",
        )

    def getter(self, i: int, plot: Plot) -> str:
        """Add the function that reads one variable, and return its name."""
        word = re.sub(r"\W+", "_", plot.source.field["variable"]).strip("_").lower()
        name = f"get_{word or 'value'}"
        if any(f"def {name}(" in line for line in self.lines):
            name += f"_{i + 1}"
        self.turn = plot.turn
        if plot.needs:
            self.add(*plot.needs, "", "")
        given = "H, step, member" if self.members else "H, step"
        lines = self.value(plot.source, "H")
        look = maps.Style(kind=plot.kind)
        result = in_units(plot.source, look, plot.units)
        self.add(f"def {name}({given}):", f'    """{plot.title}, in {plot.units}."""')
        self.add(*(f"    {line}" for line in lines), f"    return {result}", "", "")
        if plot.barbs:
            u, v = self.value(plot.source, "H")[:2]
            self.add(
                f"def {name}_barbs({given}):",
                '    """Wind to the east and to the north, in knots."""',
                *(f"    {line}" for line in (u, v, *self.wind(plot.source.layer))),
                "    return np.ma.concatenate([speed * np.sin(toward), speed * np.cos(toward)])",
                "",
                "",
            )
        return name

    def follow(self) -> None:
        """Add the function that reads all files of a run."""
        if self.members:
            self.add(
                "def follow(get, run):",
                '    """Return the valid times, and a row with the values of each member."""',
                "",
                "    def one(member, step):",
                "        try:",
                "            values = get(open_file(run, step, member), step, member)",
                "            return np.ma.filled(values.astype(float), np.nan).item()",
                "        except DataNotFoundError:",
                "            return np.nan",
                "",
                "    steps = list(runs[run])",
                "    tasks = [(member, step) for member in members for step in steps]",
                "    with ThreadPoolExecutor(8) as pool:",
                "        found = list(pool.map(lambda task: one(*task), tasks))",
                "    values = np.array(found).reshape(len(members), len(steps))",
                "    start = datetime.fromisoformat(run)",
                "    times = np.array([start + timedelta(hours=step) for step in steps])",
                "    there = np.isfinite(values).any(axis=0)",
                "    return times[there], values[:, there]",
                "",
                "",
            )
            return
        self.add(
            "def follow(get, run):",
            '    """Return the valid times and the values of a run."""',
            "",
            "    def one(step):",
            "        try:",
            "            values = get(open_file(run, step), step)",
            "            return np.ma.filled(values.astype(float), np.nan)",
            "        except DataNotFoundError:",
            "            return None  # The file is missing, or the variable in it.",
            "",
            "    with ThreadPoolExecutor(8) as pool:",
            "        found = list(pool.map(one, runs[run]))",
            "    start = datetime.fromisoformat(run)",
            "    times = [start + timedelta(hours=step) for step in runs[run]]",
            "    pairs = [(t, v) for t, v in zip(times, found) if v is not None]",
            "    return [t for t, _ in pairs], np.array([v for _, v in pairs])",
            "",
            "",
        )

    def draw(self, names: list[str]) -> None:
        """Add the figure."""
        count = len(self.plots)
        self.add("plots = [")
        for name, plot in zip(names, self.plots, strict=True):
            units = maps.pretty(plot.units)
            self.add(f"    ({name}, {quoted(plot.title)}, {quoted(units)}),")
        self.add(
            "]",
            "fig, axes = plt.subplots(",
            f'    {count}, 1, figsize=(9, {0.6 + 2.7 * count:.1f}), sharex=True, squeeze=False, layout="constrained"',
            ")",
            f'fig.suptitle({quoted(self.title)}, x=0.01, ha="left", fontsize=11)',
            "add_logo(fig, (0.995, 1), offset=(0, -13))",
            "for ax, (get, title, units) in zip(axes[:, 0], plots):",
        )
        dots = [name for name, plot in zip(names, self.plots, strict=True) if plot.dots]
        some = "." if len(dots) == count else "-"
        if dots and len(dots) < count:
            self.add(f'    style = "." if get in ({", ".join(dots)},) else "-"')
        style = "style" if dots and len(dots) < count else f'"{some}"'
        (self.of_members if self.members else self.of_runs)(style, dots)
        self.add(
            '    ax.set_title(title, loc="left", fontsize=9)',
            "    ax.set_ylabel(units, fontsize=9)",
            '    ax.grid(color="#dddddd", linewidth=0.6)',
            '    ax.spines[["top", "right"]].set_visible(False)',
            "    ax.tick_params(labelsize=8)",
            "    locator = AutoDateLocator()",
            "    ax.xaxis.set_major_locator(locator)",
            "    ax.xaxis.set_major_formatter(ConciseDateFormatter(locator))",
            'axes[-1, 0].set_xlabel("Valid time (UTC)", fontsize=9)',
        )
        if self.members:
            self.add(
                "",
                "handles, labels = axes[0, 0].get_legend_handles_labels()",
                "names = dict(zip(labels, handles))",
                *(
                    [
                        "# Both ranges cover the middle half, so it is darker",
                        'names["Middle half of the members"] = Patch(color="#1d6acb", alpha=0.3)',
                    ]
                    if self.view != "lines" and not all(p.dots for p in self.plots)
                    else []
                ),
                "fig.legend(",
                "    names.values(),",
                "    names.keys(),",
                '    loc="outside lower center",',
                "    ncols=len(names),",
                "    fontsize=8,",
                "    frameon=False,",
                ")",
            )
        for i, (name, plot) in enumerate(zip(names, self.plots, strict=True)):
            if plot.barbs:
                self.barbs(i, name)
        self.add("", '# fig.savefig("series.png", dpi=300)', "plt.show()")

    def of_runs(self, style: str, dots: list[str]) -> None:
        """Add the lines of several runs."""
        many = len(self.runs) > 1
        if many:
            self.copy("run_color")
        self.add(
            f"    for i, run in enumerate(runs):{'  # The newest one is the last' if many else ''}",
            "        times, values = follow(get, run)",
            "        ax.plot(",
            f"            *(times, values, {style}),",
            f"            color={'run_color(i, len(runs))' if many else quoted('#e2192a')},",
            f"            linewidth={'1.8 if i == len(runs) - 1 else 1.1' if many else '1.8'},",
            "            markersize=4,",
            '            marker="." if len(times) < 2 else None,'
            if not dots
            else '            marker=".",'
            if len(dots) == len(self.plots)
            else '            marker="." if style == "." or len(times) < 2 else None,',
            '            label=f"{run} UTC",',
            "        )",
        )
        if many:
            self.add(
                "    handles, labels = ax.get_legend_handles_labels()",
                "    ax.legend(",
                "        [handles[-1], handles[0]],",
                '        [f"Newest run: {labels[-1]}", f"Oldest run: {labels[0]}"],',
                '        loc="lower right",',
                "        bbox_to_anchor=(1, 1),",
                "        ncols=2,",
                "        fontsize=7,",
                "        frameon=False,",
                "        borderpad=0,",
                "    )",
            )

    def of_members(self, style: str, dots: list[str]) -> None:
        """Add the lines and the ranges of an ensemble."""
        some = len(dots) not in (0, len(self.plots))
        every = len(dots) == len(self.plots)
        self.add(
            "    times, values = follow(get, next(iter(runs)))",
            "    enough = np.isfinite(values).sum(axis=0) > 1",
        )
        if self.view != "lines" and not every:
            self.imports.add("from matplotlib.patches import Patch")
            when = '    if style == "-":' if some else ""
            space = "        " if some else "    "
            self.add(
                *([when] if when else []),
                f"{space}for low, high, label in (",
                f'{space}    (25, 75, "Middle half of the members"),',
                f'{space}    (10, 90, "10 to 90 %"),',
                f"{space}):",
                f"{space}    edges = np.nanpercentile(values[:, enough], [low, high], axis=0)",
                f"{space}    ax.fill_between(",
                f"{space}        times[enough],",
                f"{space}        *edges,",
                f'{space}        color="#1d6acb",',
                f"{space}        alpha=0.16,",
                f"{space}        linewidth=0,",
                f"{space}        label=label,",
                f"{space}    )",
            )
        if self.view != "range" or dots:
            when = '    if style == ".":' if self.view == "range" and some else ""
            space = "        " if when else "    "
            control = (self.members or [None])[0] == 0
            shown = "zip(members, values)"
            self.add(*([when] if when else []))
            self.add(f"{space}for member, line in {shown}:")
            if control:
                self.add(
                    f"{space}    look = {{"
                    '"color": "#8a9bb0", "linewidth": 0.6, "alpha": 0.7, "label": "Members"}',
                    f"{space}    if member == 0:",
                    f'{space}        look = {{"color": "#1d6acb", "linewidth": 1.2, "zorder": 3, "label": "Control run"}}',
                )
            else:
                self.add(
                    f"{space}    look = {{"
                    '"color": "#8a9bb0", "linewidth": 0.6, "alpha": 0.7, "label": "Members"}'
                )
            self.add(f"{space}    ax.plot(times, line, {style}, markersize=4, **look)")
        mean = "np.nanmean(values[:, enough], axis=0)"
        around = [
            "angle = np.radians(values[:, enough])  # From 350° and 10°, the mean is 0°",
            "east, north = np.nanmean(np.sin(angle), axis=0), np.nanmean(np.cos(angle), axis=0)",
            "mean = np.degrees(np.arctan2(east, north)) % 360",
        ]
        if every:
            self.add(*(f"    {line}" for line in around))
        else:
            self.add(f"    mean = {mean}")
            if some:
                self.add(
                    '    if style == ".":', *(f"        {line}" for line in around)
                )
        self.add(
            f"    ax.plot(times[enough], mean, {style}, "
            'color="#e2192a", linewidth=2.4, markersize=4, zorder=4, label="Mean")'
        )

    def barbs(self, i: int, name: str) -> None:
        """Add the wind barbs of the newest run above the lines."""
        south = self.place[0] < 0
        self.add(
            "",
            "# Wind barbs of the newest run in knots, at most 36",
            f"ax = axes[{i}, 0]",
            f"times, wind = follow({name}_barbs, list(runs)[-1])",
            "some = slice(None, None, -(-len(times) // 36))",
            "low, high = ax.get_ylim()",
            "ax.set_ylim(low, high + 0.3 * (high - low))",
            "ax.barbs(",
            "    times[some],",
            "    np.full(len(times[some]), 0.88),",
            "    *wind[some].T,",
            "    transform=ax.get_xaxis_transform(),",
            "    length=5,",
            '    pivot="middle",',
            "    linewidth=0.6,",
            *(["    flip_barb=True,"] if south else []),
            '    sizes={"emptybarb": 0.12},',
            ")",
        )


# ---------------------------------------------------------------------------
# Skew-T
# ---------------------------------------------------------------------------


def level_search(own: list[str], short: list[str], texts: list[str]) -> str:
    """
    Return a search for one variable on several levels.

    *own* has the texts of its fields, *short* a search for each of them, and *texts* the
    texts of all fields in the file.
    """
    import bulk

    for searches in (short, [bulk.escape(text) for text in own]):
        parts = [re.split(r"(\d+(?:\.\d+)?)", search) for search in searches]
        # The level is the only number that differs.
        if len({len(part) for part in parts}) > 1:
            continue
        columns = [list(dict.fromkeys(column)) for column in zip(*parts, strict=True)]
        differs = [i for i, column in enumerate(columns) if len(column) > 1]
        if len(differs) != 1:
            continue
        i = differs[0]
        listed = f"({'|'.join(columns[i])})"
        for numbers in (r"\d+", r"\d{3,4}", listed):
            search = "".join([*(c[0] for c in columns[:i]), numbers, *(c[0] for c in columns[i + 1 :])])  # fmt: skip
            wanted = Counter(own)
            if Counter(t for t in texts if re.search(search, t)) == wanted:
                return search
    raise ValueError("There is no search that finds only the levels of this sounding.")


@dataclass
class Sounding:
    """What a skew-T is made of."""

    title: str
    place: tuple[float, float]
    file: dict
    levels: dict[str, tuple[str, str]]
    """The search and the name of each variable."""
    layer: Any
    ground_file: dict | None = None
    ground: dict[str, tuple[str, str]] = field(default_factory=dict)
    ground_layer: Any = None
    turn: float = 0
    """Angle from the y axis of the grid to north at the point, in degrees."""


class SkewT(PointScript):
    """The skew-T of one point and time."""

    def __init__(self, sounding: Sounding) -> None:
        """Begin with an empty script."""
        super().__init__()
        self.sounding = sounding
        self.turn = sounding.turn
        lists = [re.search(r"\(([\d.|]+)\)", s) for s, _ in sounding.levels.values()]
        same = {found and found[1] for found in lists}
        self.listed = same.pop() if len(same) == 1 else None

    def pressures(self) -> list[str]:
        """Return the line with the levels, if all searches have the same list."""
        if not self.listed:
            return []
        levels = sorted(self.listed.split("|"), key=float, reverse=True)
        return ["", f'pressures = "{"|".join(levels)}"  # In hPa']

    def search(self, search: str) -> str:
        """Return the code for the search of a variable."""
        if not self.listed:
            return raw(search)
        return f"f{raw(search.replace(self.listed, '{pressures}'))}"

    def write(self) -> str:
        """Return the whole script."""
        one = self.sounding
        self.copy("at_point", "sort_levels", "draw_skew_t")
        self.add(
            f"place = ({number(one.place[0])}, {number(one.place[1])})  # Latitude and longitude"
        )
        herbie = self.open(one.file, "H")
        coordinate = one.layer.attrs.get("GRIB_typeOfLevel", "isobaricInhPa")
        self.add(
            *self.pressures(),
            "",
            "# The levels: temperatures in K, relative humidity in %, and the wind in m/s.",
            "# Each search downloads whole maps, of which one point is used.",
            "searches = {",
            *(
                f'    "{key}": ({self.search(search)}, "{name}"),'
                for key, (search, name) in one.levels.items()
            ),
            "}",
            "levels = {}",
            "for key, (search, name) in searches.items():",
            f"    column = at_point({herbie}, search, name, place{zigzag(one.layer)})",
            f'    levels_there = column["{coordinate}"].values'
            + (" / 100" if coordinate == "isobaricInPa" else ""),
            "    for pressure, value in zip(levels_there.tolist(), column.values.tolist()):",
            "        if np.isfinite(value):",
            "            levels.setdefault(pressure, {})[key] = value",
        )
        if one.ground_file:
            more = zigzag(one.ground_layer)
            self.add("", "# The same at the ground, and the pressure there in Pa")
            ground = self.open(one.ground_file, "S")
            self.add("ground = {")
            for key, (search, name) in one.ground.items():
                self.add(
                    f'    "{key}": at_point({ground}, {raw(search)}, "{name}", place{more}).item(),'
                )
            self.add("}")
        else:
            self.add("ground = {}  # This model has no values there.")
        self.add(
            "",
            "# The wind in knots, relative to true north",
            "for level in [*levels.values(), ground]:",
            '    if {"u", "v"} <= level.keys():',
            '        u, v = level["u"], level["v"]',
            *(f"        {line}" for line in self.wind(one.layer)),
            '        level["u"], level["v"] = speed * np.sin(toward), speed * np.cos(toward)',
        )
        first, second = one.title.split("\n")
        self.add(
            "",
            "title = (",
            f"    {quoted(first)}",
            f"    {quoted(chr(10) + second)}",
            ")",
            "fig = plt.figure(figsize=(10.5, 8))",
            "draw_skew_t(fig, sort_levels(levels, ground), title)",
            "",
            '# fig.savefig("skewt.png", dpi=300, bbox_inches="tight")',
            "plt.show()",
        )
        return self.whole(one.title, "skewt.py", first="points")
