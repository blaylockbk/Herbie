"""
Values at points, and what can be drawn of them: time series and soundings.

The points are read straight from the GRIB messages. A time series can need
hundreds of files, and their whole grids would not fit in the memory.
"""

from __future__ import annotations

import base64
import io
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import badge
import eccodes
import maps
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.dates import AutoDateLocator, ConciseDateFormatter
from matplotlib.figure import Figure
from matplotlib.patches import Patch

from herbie.v2.logo import add_logo

EARTH = 6371.0
KNOTS = 3.6 / 1.852

# ---------------------------------------------------------------------------
# Values at points
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Places:
    """The grid points that are nearest to some places."""

    index: np.ndarray
    """Place in the values of a message, or -1 outside of the grid."""
    lat: np.ndarray
    lon: np.ndarray
    near: np.ndarray | None = None
    """Several grid points around each place, for values between them."""
    weights: np.ndarray | None = None


@dataclass(frozen=True)
class Message:
    """What one GRIB message says about some points."""

    name: str
    level: float
    """In hPa for a pressure level."""
    units: str
    values: np.ndarray
    """NaN where there is no value."""
    north: np.ndarray
    """Angle from the y axis of the grid to north, if the wind is relative to it."""
    places_inside: bool = True
    """Whether any of the points is on the grid."""


class Picker:
    """Reads the values of the nearest grid points, and remembers where they are."""

    def __init__(self, lock: threading.Lock | None = None) -> None:
        self._places: dict[tuple, Places] = {}
        self._lock = lock or threading.Lock()  # ecCodes does not like threads.

    def __call__(
        self,
        path: Path | str,
        points: list[tuple[float, float]],
        between: bool = False,
    ) -> list[Message]:
        """
        Return all messages of a file, in their order.

        The values are those of the nearest grid points, or *between* them.
        """
        found = []
        with self._lock, open(path, "rb") as file:
            eccodes.codes_grib_multi_support_on()  # Both parts of the wind in one.
            while (message := eccodes.codes_grib_new_from_file(file)) is not None:
                try:
                    found.append(self._read(message, points, between))
                finally:
                    eccodes.codes_release(message)
            eccodes.codes_grib_multi_support_reset_file(file)
        return found

    def _read(
        self, message: Any, points: list[tuple[float, float]], between: bool
    ) -> Message:
        def get(key: str, default: Any = None, kind: type | None = None) -> Any:
            try:
                return eccodes.codes_get(message, key, kind)
            except eccodes.CodesInternalError:
                return default

        key = (get("md5GridSection"), get("numberOfValues"), tuple(points), between)
        places = self._places.get(key)
        if places is None:
            find = around if between else nearest
            lat = eccodes.codes_get_array(message, "latitudes")
            lon = eccodes.codes_get_array(message, "longitudes")
            places = self._places[key] = find(lat, lon, get, points)
        inside = places.index >= 0
        values = np.full(len(points), np.nan)
        if inside.any():
            every = eccodes.codes_get_values(message)
            if get("bitmapPresent"):
                every[every == get("missingValue", kind=float)] = np.nan
            if places.near is None:
                values[inside] = every[places.index[inside]]
            else:
                parts = every[places.near[inside]] * places.weights[inside]
                values[inside] = parts.sum(axis=1)
        level = float(get("level", 0))
        if get("typeOfLevel") == "isobaricInPa":
            level /= 100
        units = get("units", "")
        if units in ("~", "unknown"):
            units = get("parameterUnits", "")
        if units.replace(" ", "") in ("Jkg-1", "Jkg**-1"):
            values[values == -999] = np.nan  # Canada: there is no CAPE.
        if get("discipline", 0) == 209:  # Radar mosaics of MRMS.
            values[np.isin(values, maps.NO_RADAR)] = np.nan
        north = np.zeros(len(points))
        if get("uvRelativeToGrid") and get("gridType") != "regular_ll":
            north = _north(get, places)
        return Message(
            *(get("shortName", ""), level, units.replace("**", "")),
            *(values, north, bool(inside.any())),
        )


def nearest(
    lat: np.ndarray, lon: np.ndarray, get: Callable, points: list[tuple[float, float]]
) -> Places:
    """Find the nearest grid point of each place; *get* returns keys of the grid."""
    lat, lon = np.radians(lat), np.radians(lon)
    x, y, z = np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)
    by_column = get("jPointsAreConsecutive", 0)
    width = get("Ny" if by_column else "Nx", 0) or 0
    found = []
    for north, east in points:
        a, b = np.radians(north), np.radians(east)
        place = np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)
        # The square of the distance through the earth, which is exact for short ones.
        far = (x - place[0]) ** 2 + (y - place[1]) ** 2 + (z - place[2]) ** 2
        index = int(np.argmin(far))

        def gap(step: int, index: int = index) -> float:
            others = [k for k in (index - step, index + step) if 0 <= k < len(x)]
            return min(
                (
                    (x[index] - x[k]) ** 2
                    + (y[index] - y[k]) ** 2
                    + (z[index] - z[k]) ** 2
                    for k in others
                ),
                default=0.0,
            )

        # Half of the diagonal of a cell, and a little more.
        reach = gap(1) + (gap(width) if width else gap(1))
        found.append(index if far[index] <= 0.3 * reach + 1e-12 else -1)
    index = np.array(found)
    places = Places(index, np.degrees(lat[index]), np.degrees(lon[index]))
    if get("alternativeRowScanning") and width:
        # Every second row runs backwards, which ecCodes does not say.
        row, column = np.divmod(index, width)
        turned = np.where(row % 2, row * width + width - 1 - column, index)
        places = Places(np.where(index < 0, -1, turned), places.lat, places.lon)
    return places


def around(
    lat: np.ndarray, lon: np.ndarray, get: Callable, points: list[tuple[float, float]]
) -> Places:
    """
    Find the grid points around each place, and how much each one counts.

    A plane is fitted to eight of them, where the closest count most. That works for
    every kind of grid, and the values do not jump along a line.
    """
    from scipy.spatial import cKDTree

    def sphere(lat: np.ndarray, lon: np.ndarray) -> np.ndarray:
        a, b = np.radians(lat), np.radians(lon)
        return np.stack([np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)], -1)

    grid, wanted = sphere(lat, lon), sphere(*np.array(points, float).T)
    width = get("Ny" if get("jPointsAreConsecutive", 0) else "Nx", 0) or 0
    # Only the part of the grid near the line, because it can have millions of points.
    middle = wanted.mean(axis=0)
    reach = np.linalg.norm(wanted - middle, axis=1).max() * 1.05 + 0.1
    part = np.flatnonzero(((grid - middle) ** 2).sum(axis=1) < reach**2)
    count = len(points)
    if len(part) < 9:
        nothing = np.full(count, -1)
        return Places(nothing, *np.array(points, float).T, np.zeros((count, 8), int),
                      np.zeros((count, 8)))  # fmt: skip
    far, found = cKDTree(grid[part]).query(wanted, k=9)
    near = part[found]

    # In a plane that touches the earth at each place, in units of the farthest one.
    a, b = np.radians(np.array(points, float)).T
    east = np.stack([-np.sin(b), np.cos(b), np.zeros(count)], -1)
    north = np.stack([-np.sin(a) * np.cos(b), -np.sin(a) * np.sin(b), np.cos(a)], -1)
    away = (grid[near[:, :8]] - wanted[:, None]) / far[:, 8, None, None]
    x, y = (np.einsum("ijk,ik->ij", away, axis) for axis in (east, north))
    share = far[:, :8] / far[:, 8, None]
    # The ninth would count nothing, so that no value jumps when it is another one.
    root = (1 - share) / (share + 1e-6)
    plane = np.stack([np.ones_like(x), x, y], -1) * root[..., None]
    weights = np.linalg.pinv(plane, rcond=1e-9)[:, 0] * root

    # As in nearest(): a place is on the grid if it is inside of a cell.
    first, last = near[:, 0], len(lat) - 1

    def gap(step: int) -> np.ndarray:
        sides = [
            np.where((k < 0) | (k > last), first, k)
            for k in (first - step, first + step)
        ]
        squares = [((grid[first] - grid[k]) ** 2).sum(axis=1) for k in sides]
        return np.min([np.where(s == 0, np.inf, s) for s in squares], axis=0)

    size = gap(1) + (gap(width) if width else gap(1))
    index = np.where(far[:, 0] ** 2 <= 0.3 * size + 1e-12, first, -1)
    places = lat[first], lon[first]
    if get("alternativeRowScanning") and width:
        row, column = np.divmod(near, width)
        near = np.where(row % 2, row * width + width - 1 - column, near)
    return Places(index, *places, near[:, :8], weights)


def _north(get: Callable, places: Places) -> np.ndarray:
    keys = [
        *("shapeOfTheEarth", "gridType", "LoVInDegrees", "LaDInDegrees"),
        *("Latin1InDegrees", "Latin2InDegrees", "orientationOfTheGridInDegrees"),
        *("longitudeOfSouthernPoleInDegrees", "latitudeOfSouthernPoleInDegrees"),
    ]
    attrs = {f"GRIB_{key}": value for key in keys if (value := get(key)) is not None}
    crs = maps.projection(attrs, bool(places.lat.mean() < 0))
    if crs is None:
        return np.full(len(places.lat), np.nan)
    at = crs.transform_points(maps.PLATE, places.lon, places.lat)
    return maps.north_at(crs, at[..., 0], at[..., 1])[0]


def direction(u: Message, v: Message) -> np.ndarray:
    """Return where the wind comes from, in degrees from true north."""
    toward = np.arctan2(u.values, v.values) - u.north
    return (np.degrees(toward) + 180) % 360


# ---------------------------------------------------------------------------
# Time series
# ---------------------------------------------------------------------------

OLD = (201, 211, 223)
NEW = (29, 106, 203)
NEWEST = "#e2192a"


# The same as in media/points.js.
def run_color(place: int, count: int) -> str:
    """Return the color of a run: from pale to blue, and red for the newest."""
    if place == count - 1:
        return NEWEST
    part = 1 if count == 2 else place / max(1, count - 2)
    mixed = (round(a + (b - a) * part) for a, b in zip(OLD, NEW, strict=True))
    return "#" + "".join(f"{value:02x}" for value in mixed)


CONTROL = "#1d6acb"
MEMBERS = {
    "mean": {"color": NEWEST, "linewidth": 2.4},
    0: {"color": CONTROL, "linewidth": 1.2},
    "other": {"color": "#8a9bb0", "linewidth": 0.6, "alpha": 0.7},
}
RANGES = ("Middle half of the members", "10 to 90 %")
LEGEND = ("Mean", "Control run", "Members", *RANGES)


def _group(member: int | str) -> str:
    """Return what a line of an ensemble is called in the legend."""
    return {"mean": "Mean", 0: "Control run"}.get(member, "Members")


HEADER = 13
"""Points from the top of a figure to the bottom of the sign of Herbie."""


def image_of(fig: Figure, p: dict, edges: Any = "tight") -> str:
    """Return a figure as a file for the page."""
    file = io.BytesIO()
    fig.savefig(
        file, format=p.get("format", "png"), dpi=p.get("dpi", 130), bbox_inches=edges
    )
    return base64.b64encode(file.getvalue()).decode()


def _barb_row(ax: Any, barbs: list[dict], south: bool) -> None:
    """Draw wind barbs above the lines of a plot, at most 36 of them."""
    barbs = barbs[:: -(-len(barbs) // 36)]
    speed, angle = np.array([barb["wind"] for barb in barbs], dtype=float).T
    low, high = ax.get_ylim()
    ax.set_ylim(low, high + 0.3 * (high - low))
    ax.barbs(
        [datetime.strptime(barb["time"], "%Y-%m-%d %H:%M") for barb in barbs],
        np.full(len(barbs), 0.88),
        -speed * np.sin(np.radians(angle)),
        -speed * np.cos(np.radians(angle)),
        transform=ax.get_xaxis_transform(),
        length=5,
        pivot="middle",
        linewidth=0.6,
        flip_barb=south,
        sizes={"emptybarb": 0.12},
    )


def series_figure(p: dict) -> dict:
    """
    Draw time series that the page already has, one plot below the other.

    ``plots`` has a name, units and lines, which have a run, times and values.
    It can have barbs, with a time and the speed in knots and direction of the wind.
    """
    plots = p["plots"]
    fig = Figure(figsize=(9, 0.6 + 2.7 * len(plots)), layout="constrained")
    FigureCanvasAgg(fig)
    axes = fig.subplots(len(plots), 1, sharex=True, squeeze=False)[:, 0]
    fig.suptitle(p["title"], x=0.01, ha="left", fontsize=11)
    badge.add(fig, (0.995, 1), -HEADER)
    legend: dict[str, Any] = {}  # Of an ensemble, which is the same for all plots.
    for ax, plot in zip(axes, plots, strict=True):
        ax.set_title(plot["name"], loc="left", fontsize=9)
        ax.set_ylabel(maps.pretty(plot["units"]), fontsize=9)
        ax.grid(color="#dddddd", linewidth=0.6)
        ax.spines[["top", "right"]].set_visible(False)
        ax.tick_params(labelsize=8)
        lines = plot["lines"]
        for band in plot.get("bands", ()):
            times = [datetime.strptime(t, "%Y-%m-%d %H:%M") for t in band["times"]]
            edges = (np.array(band[key], dtype=float) for key in ("low", "high"))
            ax.fill_between(times, *edges, color=CONTROL, alpha=0.16, linewidth=0)
        members = [line.get("member") for line in lines]
        for i, line in enumerate(lines):
            times = [datetime.strptime(t, "%Y-%m-%d %H:%M") for t in line["times"]]
            values = [np.nan if v is None else v for v in line["values"]]
            last = i == len(lines) - 1
            member = members[i]
            style = {
                "color": run_color(i, len(lines)),
                "linewidth": 1.8 if last else 1.1,
            }
            if member is not None:
                style = MEMBERS.get(member, MEMBERS["other"])
            ax.plot(
                *(times, values),
                **style,
                linestyle="none" if plot.get("dots") else "-",
                markersize=4,
                marker="." if plot.get("dots") or len(times) < 2 else None,
                label=f"{line['run']} UTC" if member is None else _group(member),
            )
        if plot.get("barbs"):
            _barb_row(ax, plot["barbs"], plot.get("south", False))
        if any(member is not None for member in members):
            handles, labels = ax.get_legend_handles_labels()
            legend |= dict(zip(labels, handles, strict=True))
            if plot.get("bands"):
                shades = [Patch(color=CONTROL, alpha=alpha) for alpha in (0.3, 0.16)]
                legend |= zip(RANGES, shades, strict=True)
        elif len(lines) > 1:
            handles, labels = ax.get_legend_handles_labels()
            ends = dict.fromkeys([len(lines) - 1, 0])
            names = {len(lines) - 1: "Newest run: ", 0: "Oldest run: "}
            ax.legend(
                [handles[i] for i in ends],
                [names[i] + labels[i] for i in ends],
                fontsize=7,
                frameon=False,
                ncols=2,
                loc="lower right",
                bbox_to_anchor=(1, 1),
                borderpad=0,
            )
        locator = AutoDateLocator()
        ax.xaxis.set_major_locator(locator)
        ax.xaxis.set_major_formatter(ConciseDateFormatter(locator))
    axes[-1].set_xlabel(p.get("axis") or "Valid time (UTC)", fontsize=9)
    if legend:
        names = [name for name in LEGEND if name in legend]
        fig.legend(
            [legend[name] for name in names],
            names,
            fontsize=8,
            frameon=False,
            ncols=len(names),
            loc="outside lower center",
        )
    return {"image": image_of(fig, p)}


# ---------------------------------------------------------------------------
# Soundings
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Profile:
    """The air above a point, from the ground up."""

    pressure: np.ndarray
    """In hPa."""
    temperature: np.ndarray
    """In °C."""
    dewpoint: np.ndarray
    """In °C."""
    u: np.ndarray
    """In knots, relative to true north."""
    v: np.ndarray
    ground: bool
    """Whether the lowest level is the one at the surface."""


NAMES = {"t": "t", "dpt": "td", "r": "rh", "q": "q", "u": "u", "v": "v"}


def true_wind(u: Message, v: Message, at: int) -> tuple[float, float]:
    """Return the wind to the east and to the north in knots."""
    speed = np.hypot(u.values[at], v.values[at]) * KNOTS
    toward = np.arctan2(u.values[at], v.values[at]) - u.north[at]
    return float(speed * np.sin(toward)), float(speed * np.cos(toward))


def dewpoint(kelvin: float, rh: float) -> float:
    """Return the dew point in °C; the same formula as in special.vapor."""
    celsius = kelvin - 273.15
    # Models give 0 % high up, where the logarithm would not exist.
    part = np.log(np.clip(rh, 0.5, 100) / 100) + 17.625 * celsius / (celsius + 243.04)
    return float(243.04 * part / (17.625 - part))


def profile(messages: list[Message], ground: dict[str, float], at: int = 0) -> Profile:
    """Put the levels of a file in order; *ground* is that of `sort_levels`."""
    found: dict[float, dict[str, Message]] = {}
    for message in messages:
        if message.name in NAMES and np.isfinite(message.values[at]):
            found.setdefault(message.level, {})[NAMES[message.name]] = message
    levels: dict[float, dict[str, float]] = {}
    for pressure, level in found.items():
        levels[pressure] = {name: float(m.values[at]) for name, m in level.items()}
        if {"u", "v"} <= level.keys():
            wind = true_wind(level["u"], level["v"], at)
            levels[pressure] |= zip("uv", wind, strict=True)
    return sort_levels(levels, ground)


def sort_levels(
    levels: dict[float, dict[str, float]], ground: dict[str, float]
) -> Profile:
    """
    Put the levels in order, from the ground up.

    *levels* has the values at each pressure in hPa: t and td in K, rh in % or q in
    kg/kg, and u and v in knots. *ground* has the same at the surface, and p in Pa.
    Levels below the ground are left out.
    """
    surface = ground["p"] / 100 if {"p", "t"} <= ground.keys() else np.inf
    rows = []
    if np.isfinite(surface):
        td = (
            ground["td"] - 273.15
            if "td" in ground
            else dewpoint(ground["t"], ground["rh"])
            if "rh" in ground
            else np.nan
        )
        wind = ground.get("u", np.nan), ground.get("v", np.nan)
        rows.append((surface, ground["t"] - 273.15, td, *wind))
    for pressure in sorted(levels, reverse=True):
        level = levels[pressure]
        # A level at the ground would be there twice.
        if "t" not in level or pressure > surface - 1 or pressure < 50:
            continue
        kelvin = level["t"]
        if "td" in level:
            td = level["td"] - 273.15
        elif "rh" in level:
            td = dewpoint(kelvin, level["rh"])
        elif "q" in level:
            q = max(level["q"], 1e-9)
            part = np.log(q * pressure / (0.622 + 0.378 * q) / 6.112)
            td = 243.04 * part / (17.625 - part)
        else:
            td = np.nan
        both = {"u", "v"} <= level.keys()
        wind = (level["u"], level["v"]) if both else (np.nan, np.nan)
        rows.append((pressure, kelvin - 273.15, min(td, kelvin - 273.15), *wind))
    if len(rows) < 5:
        raise ValueError("There are too few levels at this point for a sounding.")
    columns = np.array(rows, dtype=float).T
    return Profile(*columns, ground=bool(np.isfinite(surface)))


def heights(one: Profile) -> np.ndarray:
    """Return the height of each level above the lowest one, in m."""
    t, p = one.temperature + 273.15, one.pressure
    vapor = 6.112 * np.exp(17.625 * one.dewpoint / (one.dewpoint + 243.04))
    virtual = t / (1 - np.nan_to_num(vapor) / p * 0.378)
    layers = (
        287.05 / 9.80665 * (virtual[1:] + virtual[:-1]) / 2 * np.log(p[:-1] / p[1:])
    )
    return np.concatenate([[0.0], np.cumsum(layers)])


def shear(one: Profile, top: float) -> float:
    """Return the difference of the wind up to a height in m, in knots."""
    z, good = heights(one), np.isfinite(one.u)
    if good.sum() < 2 or not good[0] or z[good][-1] < top:
        return np.nan
    u, v = (np.interp(top, z[good], part[good]) for part in (one.u, one.v))
    return float(np.hypot(u - one.u[good][0], v - one.v[good][0]))


def indices(one: Profile) -> list[tuple[str, float | None, str]]:
    """Return the usual numbers of a sounding: label, value and units."""
    from metpy import calc
    from metpy.units import units

    good = np.isfinite(one.dewpoint)
    p, t, td = (
        part[good] * unit
        for part, unit in (
            (one.pressure, units.hPa),
            (one.temperature, units.degC),
            (one.dewpoint, units.degC),
        )
    )
    found: list[tuple[str, float | None, str]] = []

    def add(names: list[tuple[str, str]], action: Callable[[], Any]) -> None:
        try:
            values = action()
        # MetPy cannot compute each number for every sounding; the others count.
        except Exception:  # noqa: BLE001
            values = [np.nan] * len(names)
        for (label, unit), value in zip(names, values, strict=True):
            number = float(getattr(value, "magnitude", value))
            found.append((label, number if np.isfinite(number) else None, unit))

    def cape(which: Callable) -> Callable[[], Any]:
        return lambda: [part.to("J/kg") for part in which(p, t, td)]

    first = "Surface" if one.ground else "Lowest level"
    add(
        [(f"{first} CAPE", "J/kg"), (f"{first} CIN", "J/kg")],
        cape(calc.surface_based_cape_cin),
    )
    add(
        [("Mixed layer CAPE", "J/kg"), ("Mixed layer CIN", "J/kg")],
        cape(calc.mixed_layer_cape_cin),
    )
    add(
        [("Most unstable CAPE", "J/kg"), ("Most unstable CIN", "J/kg")],
        cape(calc.most_unstable_cape_cin),
    )
    add([("LCL", "hPa")], lambda: [calc.lcl(p[0], t[0], td[0])[0]])
    add([("LFC", "hPa")], lambda: [calc.lfc(p, t, td)[0]])
    add([("Equilibrium level", "hPa")], lambda: [calc.el(p, t, td)[0]])
    add(
        [("Precipitable water", "mm")],
        lambda: [calc.precipitable_water(p, td).to("mm")],
    )
    add([("Shear 0-1 km", "kt")], lambda: [shear(one, 1000)])
    add([("Shear 0-6 km", "kt")], lambda: [shear(one, 6000)])
    return found


def skew_t(one: Profile, title: str, p: dict) -> dict:
    """Draw a skew-T for the page."""
    fig = Figure(figsize=SKEW_T_SIZE)
    FigureCanvasAgg(fig)
    draw_skew_t(fig, one, title)
    return {"image": image_of(fig, p), "title": title}


SKEW_T_SIZE = (10.5, 8)


def draw_skew_t(fig: Any, one: Profile, title: str) -> None:
    """Draw a skew-T with a hodograph and the numbers of the sounding."""
    from metpy import calc
    from metpy.plots import Hodograph, SkewT
    from metpy.units import units

    numbers = indices(one)
    skew = SkewT(fig, rotation=45, rect=(0.075, 0.06, 0.605, 0.85))
    ax = skew.ax
    ax.set_ylim(1050, 100)
    # Up to 40 °C, also in the cold, because the lines lean to the right.
    low = one.temperature[one.pressure > 700]
    ax.set_xlim(min(-40, low.min(initial=0) - 5), max(40, low.max(initial=0) + 10))
    levels = one.pressure * units.hPa
    faint = {"linewidths": 0.6, "alpha": 0.5, "linestyles": "-"}
    skew.plot_dry_adiabats(colors="#d49a6a", **faint)
    skew.plot_moist_adiabats(colors="#6aa870", **faint)
    skew.plot_mixing_lines(colors="#6a9fd4", linewidths=0.6, alpha=0.6)
    ax.axvline(0, color="#1d6acb", linewidth=0.9, linestyle="--")
    skew.plot(levels, one.temperature, "#d0142c", linewidth=2.2)
    skew.plot(levels, one.dewpoint, "#1f8a3b", linewidth=2.2)
    good = np.isfinite(one.dewpoint)
    try:
        inputs = levels[good], one.temperature[good], one.dewpoint[good]
        parcel = calc.parcel_profile(
            inputs[0], inputs[1][0] * units.degC, inputs[2][0] * units.degC
        ).to("degC")
        skew.plot(inputs[0], parcel, "#222222", linewidth=1.3, linestyle="--")
        t = inputs[1] * units.degC
        skew.shade_cape(inputs[0], t, parcel, alpha=0.25)
    # The sounding itself is still worth to be seen.
    except Exception as error:  # noqa: BLE001
        print(f"No parcel: {error}")
    # One barb for about every 25 hPa, or they would cover each other.
    shown, last = [], np.inf
    for i, pressure in enumerate(one.pressure):
        if (
            pressure >= 100
            and np.isfinite(one.u[i])
            and np.log(last / pressure) > 0.035
        ):
            shown.append(i)
            last = pressure
    if shown:
        skew.plot_barbs(levels[shown], one.u[shown], one.v[shown], length=6)
    ax.set_xlabel("Temperature (°C)")
    ax.set_ylabel("Pressure (hPa)")
    fig.text(0.075, 0.925, title, fontsize=11, va="bottom")
    add_logo(fig, (0.985, 1), offset=(0, -22))

    z = heights(one)
    low = np.isfinite(one.u) & (z <= 12_000)
    if low.sum() > 1:
        inset = fig.add_axes((0.735, 0.58, 0.25, 0.33))
        most = float(np.hypot(one.u[low], one.v[low]).max())
        reach = max(20, int(np.ceil(most / 20)) * 20)
        hodograph = Hodograph(inset, component_range=reach)
        hodograph.add_grid(increment=10 if reach <= 40 else 20, linewidth=0.6)
        bands = (
            (0, 3, "#d0142c"),
            (3, 6, "#1f8a3b"),
            (6, 9, "#e0a020"),
            (9, 12, "#1d6acb"),
        )
        for start, end, color in bands:
            inside = np.linspace(start * 1000, min(end * 1000, z[low][-1]), 40)
            if inside[-1] <= inside[0]:
                continue
            u, v = (np.interp(inside, z[low], part[low]) for part in (one.u, one.v))
            inset.plot(u, v, color=color, linewidth=1.8, label=f"{start}-{end} km")
        inset.tick_params(labelsize=7)
        inset.set_title("Hodograph (kt)", fontsize=9)
        inset.legend(fontsize=6.5, ncols=4, loc="upper center", frameon=False,
                     bbox_to_anchor=(0.5, -0.1), handlelength=1, columnspacing=0.8)  # fmt: skip
    for i, (label, value, unit) in enumerate(numbers):
        text = "none" if value is None else f"{value:,.0f} {unit}"
        fig.text(0.735, 0.47 - 0.028 * i, label, fontsize=9)
        fig.text(0.985, 0.47 - 0.028 * i, text, fontsize=9, ha="right")
    if not one.ground:
        fig.text(0.735, 0.1, "Without the values at the surface:\nlevels below the "
                 "ground may be shown.", fontsize=8, color="#a02020")  # fmt: skip
