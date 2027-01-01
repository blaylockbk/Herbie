"""
Cross-sections: the air between two places, from the ground up.

The server reads the pressure levels along the line; this module derives what the user
wants to see and draws it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import badge
import maps
import numpy as np
import points
import special
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patheffects import withStroke
from matplotlib.transforms import Bbox

COUNT = 201
"""Places along the line."""
ROWS = 161
"""Heights in the picture."""
EARTH = 6371.0
ENOUGH = 5
"""A variable with fewer pressure levels is not offered."""

# Which fields each kind can be, by the names of NCEP, ECMWF and Canada.
KINDS: dict[str, tuple[str, ...]] = {
    "t": ("TMP", "t", "AirTemp", "temperature_on_pressure_levels"),
    "td": ("DPT",),
    "rh": ("RH", "r", "RelativeHumidity", "relative_humidity_on_pressure_levels"),
    "q": ("SPFH", "q"),
    "u": ("UGRD", "u", "WindU"),
    "v": ("VGRD", "v", "WindV"),
}
MOIST = ("td", "rh", "q")


# ---------------------------------------------------------------------------
# The line
# ---------------------------------------------------------------------------


def line(
    start: tuple[float, float], end: tuple[float, float], count: int = COUNT
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """
    Return the shortest way between two places.

    That is the latitudes, the longitudes, the distances from the start in km, and
    the direction in radians from north.
    """

    def place(lat: float, lon: float) -> np.ndarray:
        a, b = np.radians([lat, lon])
        return np.array([np.cos(a) * np.cos(b), np.cos(a) * np.sin(b), np.sin(a)])

    a, b = place(*start), place(*end)
    angle = float(np.arctan2(np.linalg.norm(np.cross(a, b)), a @ b))
    if angle * EARTH < 10:
        raise ValueError("The two places are too close together. Choose others.")
    if angle > 3.1:
        raise ValueError(
            "The two places are on opposite sides of the earth, so there is no "
            "single shortest way. Choose others."
        )
    part = np.linspace(0, 1, count)[:, None]
    way = (np.sin((1 - part) * angle) * a + np.sin(part * angle) * b) / np.sin(angle)
    lat = np.degrees(np.arcsin(np.clip(way[:, 2], -1, 1)))
    lon = np.degrees(np.arctan2(way[:, 1], way[:, 0]))
    ahead = np.cross(np.cross(a, b), way)
    east = np.stack(
        [-np.sin(np.radians(lon)), np.cos(np.radians(lon)), np.zeros(count)], -1
    )
    north = np.cross(way, east)
    bearing = np.arctan2((ahead * east).sum(-1), (ahead * north).sum(-1))
    return lat, lon, part[:, 0] * angle * EARTH, bearing


# ---------------------------------------------------------------------------
# What can be shown
# ---------------------------------------------------------------------------


@dataclass
class Air:
    """The fields along the line: each kind has rows of values by their pressure."""

    rows: dict[str, dict[float, np.ndarray]]
    """In the units of the files; u and v are to the east and north, in m/s."""
    bearing: np.ndarray
    units: dict[str, str] = field(default_factory=dict)
    ground: np.ndarray | None = None
    """Pressure at the ground in hPa."""

    def stack(self, *kinds: str) -> tuple[np.ndarray, list[np.ndarray]]:
        """Return the pressures that all kinds have, and their values."""
        shared = set.intersection(*(set(self.rows[kind]) for kind in kinds))
        levels = sorted(shared, reverse=True)
        if len(levels) < 2:
            raise ValueError("There are too few levels for a cross-section.")
        return np.array(levels), [
            np.array([self.rows[kind][level] for level in levels]) for kind in kinds
        ]

    def moist(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Return the pressures, the temperature and the vapor pressure in hPa."""
        kind = next(kind for kind in MOIST if kind in self.rows)
        levels, (t, damp) = self.stack("t", kind)
        values = {"t": np.ma.masked_invalid(t), kind: np.ma.masked_invalid(damp)}
        return levels, t, special.vapor_at(values, "", levels[:, None])


Made = tuple[np.ndarray, Any]
"""Pressures, and the values at each."""


def _theta(air: Air) -> Made:
    levels, (t,) = air.stack("t")
    return levels, special.potential(t, levels[:, None])


def _theta_e(air: Air) -> Made:
    levels, t, e = air.moist()
    return levels, special.equivalent(t, e, levels[:, None])


def _humidity(air: Air) -> Made:
    if "rh" in air.rows:
        levels, (rh,) = air.stack("rh")
        return levels, np.clip(rh, 0, 100)
    levels, t, e = air.moist()
    return levels, np.ma.clip(100 * e / special.vapor(t - 273.15), 0, 100)


def _mixing(air: Air) -> Made:
    levels, _, e = air.moist()
    return levels, special.mixing_ratio(e, levels[:, None])


def _speed(air: Air) -> Made:
    levels, (u, v) = air.stack("u", "v")
    return levels, np.hypot(u, v)


def _along(air: Air) -> Made:
    levels, (u, v) = air.stack("u", "v")
    return levels, u * np.sin(air.bearing) + v * np.cos(air.bearing)


def _across(air: Air) -> Made:
    levels, (u, v) = air.stack("u", "v")
    # Into the picture: to the left of somebody who goes from the start to the end.
    return levels, v * np.sin(air.bearing) - u * np.cos(air.bearing)


@dataclass(frozen=True)
class Quantity:
    """Something that a cross-section can show."""

    label: str
    needs: tuple[str, ...]
    """Names in KINDS, or moist for any kind of humidity."""
    make: Callable[[Air], Made]
    units: str
    look: maps.Style | None = None
    """Colors, if those of the variable on a map do not fit."""
    about: str = ""
    every: float = 0
    """Between lines, in *line_units*; 0 if it is not offered as lines."""
    line_units: str = ""
    factor: float = 1
    offset: float = 0


_WIND = maps.Style("RdBu_r", centered=True, kind="speed", others=("vik", "PuOr_r"))
_WARMTH = maps.Style("roma_r", others=("batlow", "viridis", "cividis"))

QUANTITIES: dict[str, Quantity] = {
    "t": Quantity(
        *("Temperature", ("t",), lambda air: _one(air, "t"), "K"),
        every=5,
        line_units="°C",
        offset=-273.15,
    ),
    "theta": Quantity(
        *("Potential temperature", ("t",), _theta, "K", _WARMTH),
        "Air that does not gain or lose heat stays on these lines. Where they are "
        "close together, the air is stable; where they slope, there is a front.",
        every=4,
        line_units="K",
    ),
    "theta_e": Quantity(
        *("Equivalent potential temperature", ("t", "moist"), _theta_e, "K", _WARMTH),
        "Heat and moisture in one number. Where it gets lower with height, storms "
        "can form if the air is lifted.",
        every=4,
        line_units="K",
    ),
    "rh": Quantity(
        *("Relative humidity", ("t", "moist"), _humidity, "%"),
        every=20,
        line_units="%",
    ),
    "mixing": Quantity(
        *("Mixing ratio", ("t", "moist"), _mixing, "g kg-1"),
        maps.Style("davos_r", others=("viridis", "cividis", "batlow")),
        "How much vapor is in the air.",
        every=2,
        line_units="g kg-1",
    ),
    "speed": Quantity(
        *("Wind speed", ("u", "v"), _speed, "m s-1"),
        every=10,
        line_units="kt",
        factor=special.KNOTS,
    ),
    "across": Quantity(
        *("Wind across the section", ("u", "v"), _across, "m s-1", _WIND),
        "Red blows into the picture, away from you, and blue out of it.",
        every=10,
        line_units="kt",
        factor=special.KNOTS,
    ),
    "along": Quantity(
        *("Wind along the section", ("u", "v"), _along, "m s-1", _WIND),
        "Red blows from the start to the end, and blue the other way.",
        every=10,
        line_units="kt",
        factor=special.KNOTS,
    ),
}


def _one(air: Air, kind: str) -> Made:
    levels, (values,) = air.stack(kind)
    return levels, values


def needs(key: str, kinds: Any) -> list[str] | None:
    """Return the kinds of fields that a quantity needs, or None if one is missing."""
    if key.startswith("field:"):
        return [key] if key in kinds else None
    damp = next((kind for kind in MOIST if kind in kinds), None)
    found = [damp if need == "moist" else need for need in QUANTITIES[key].needs]
    if key == "rh" and damp == "rh":
        found = ["rh"]
    return found if all(kind in kinds for kind in found) else None


# ---------------------------------------------------------------------------
# Drawing
# ---------------------------------------------------------------------------


def up(pressure: Any) -> Any:
    """Return the place of a pressure in the picture, which is about its height."""
    return -np.log(np.asarray(pressure, float) / 1000)


def height(pressure: Any) -> Any:
    """Return the height in the standard atmosphere in km."""
    p = np.asarray(pressure, float)
    low = 44.3308 * (1 - (p / 1013.25) ** 0.190263)
    return np.where(p > 226.32, low, 11 + 6.3416 * np.log(226.32 / p))


def fill(levels: np.ndarray, values: Any, pressures: np.ndarray) -> np.ndarray:
    """Return the values at other pressures, between the levels; NaN beyond them."""
    from_top = up(levels)
    values = np.ma.filled(np.ma.asarray(values, dtype="float64"), np.nan)
    wanted = up(pressures)
    at = np.clip(np.searchsorted(from_top, wanted), 1, len(levels) - 1)
    part = (wanted - from_top[at - 1]) / (from_top[at] - from_top[at - 1])
    found = values[at - 1] * (1 - part)[:, None] + values[at] * part[:, None]
    found[(part < -1e-6) | (part > 1 + 1e-6)] = np.nan
    # The ground can be a little below the lowest level; the air there is like it.
    found[(pressures > levels[0]) & (pressures < levels[0] + 60)] = values[0]
    return found


def layer_of(key: str, air: Air, pressures: np.ndarray, p: dict) -> tuple[Any, Any]:
    """Return the shaded values as a layer, and their style."""
    if key.startswith("field:"):
        about = p["about"]
        made, units = _one(air, key), air.units.get(key, "")
        look = None
    else:
        item = QUANTITIES[key]
        about = {"variable": item.label, "name": item.label, "units": item.units}
        made, units, look = item.make(air), item.units, item.look
    values = np.ma.masked_invalid(fill(*made, pressures)).astype("float32")
    if values.count() == 0:
        raise ValueError("There are no values along this line.")
    one = maps.Layer(values, (0, 1, 0, 1), maps.PLATE, units)
    if look is None:
        return maps.prepare(one, about, p.get("units"))
    return maps.in_chosen_units(one, look, look.kind, p.get("units"))


STANDARD = (1000, 925, 850, 700, 600, 500, 400, 300, 250, 200, 150, 100, 70, 50)


def draw(air: Air, title: str, p: dict, aside: tuple | None = None) -> dict:
    """
    Draw the section, and return its values for the pointer too.

    *aside* has the layer and the style of a map with the line, and its name.
    """
    lat, lon, far, _ = line(*ends(p))
    top = float(p["top"])
    ground = air.ground
    bottom = 1000.0
    if ground is not None:
        bottom = float(np.clip(np.nanmax(ground) + 8, 850, 1060))
    # In a movie, the colors, the axis and the edges are those of its first section.
    steady = p.get("steady") or {}
    bottom = steady.get("bottom", bottom)
    edges = np.linspace(up(bottom), up(top), ROWS + 1)
    pressures = 1000 * np.exp(-(edges[1:] + edges[:-1]) / 2)
    one, look = layer_of(p["shade"], air, pressures, p)
    look = maps.replace(
        look, limits=tuple(steady.get("limits") or maps.limits(one.values, look))
    )
    values = one.values
    if look.hide_below is not None:
        values = np.ma.masked_less(values, look.hide_below)

    wide, high = 9.4, 5.0
    more = 0 if aside is None else high + 1.2
    size = (wide + 2.2 + more, high + 3)
    fig = Figure(figsize=size, facecolor="white")
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes((1 / size[0], 1.9 / size[1], wide / size[0], high / size[1]))
    ax.set_facecolor("#f4f4f4" if look.hide_below is None else "white")
    colors = p.get("cmap") or look.cmap
    norm = maps.normalize(
        one.values, look, colors, one.units, p.get("vmin"), p.get("vmax")
    )
    image = ax.imshow(
        values,
        origin="lower",
        aspect="auto",
        extent=(0, far[-1], edges[0], edges[-1]),
        cmap=maps.color_map(colors),
        norm=norm,
        interpolation="antialiased",
    )
    heights = up(pressures)
    notes = []
    if key := p.get("lines"):
        item = QUANTITIES[key]
        drawn = fill(*item.make(air), pressures) * item.factor + item.offset
        drawn = np.ma.masked_invalid(drawn)
        if drawn.count():
            _contours(ax, far, heights, drawn, item)
            notes.append(
                f"{item.label} every {item.every:g} {maps.pretty(item.line_units)}"
            )
    if "t" in air.rows and p.get("freezing", True):
        cold = np.ma.masked_invalid(fill(*_one(air, "t"), pressures) - 273.15)
        if cold.count() and cold.min() < 0 < cold.max():
            ax.contour(far, heights, cold, [0], colors="#1746ff", linewidths=1.8)
            notes.append("Blue line: 0 °C")
    if p.get("barbs") and {"u", "v"} <= air.rows.keys():
        _barbs(ax, air, lat, far, (bottom, top))
        notes.append("Wind barbs: north is up, full barb 10 kt")
    if ground is not None:
        ax.fill_between(
            far, up(1100), up(ground), color="#6d5a48", edgecolor="#2b221a", zorder=5
        )
    else:
        notes.append("The file does not have the height of the ground")

    ax.set_xlim(0, far[-1])
    ax.set_ylim(up(bottom), up(top))
    shown = [level for level in STANDARD if top <= level <= bottom]
    ax.set_yticks(up(shown), [f"{level}" for level in shown], fontsize=8.5)
    ax.set_ylabel("Pressure (hPa)", fontsize=9)
    ax.set_xlabel("Distance (km)", fontsize=9, labelpad=1)
    ax.tick_params(labelsize=8.5)
    beside = ax.twinx()
    beside.set_ylim(ax.get_ylim())
    kilometers = [
        k
        for k in range(0, 31, 1 if top >= 400 else 2)
        if height(bottom) <= k <= height(top)
    ]
    grid = np.linspace(up(bottom), up(top), 400)
    places = np.interp(kilometers, height(1000 * np.exp(-grid)), grid)
    beside.set_yticks(places, [str(k) for k in kilometers], fontsize=8.5)
    beside.set_ylabel("Height in the standard atmosphere (km)", fontsize=9)
    for place, name, side in ((0, p["from"], "left"), (1, p["to"], "right")):
        letter = "A" if side == "left" else "B"
        text = (
            f"{letter}  {name['name']}"
            if side == "left"
            else f"{name['name']}  {letter}"
        )
        ax.annotate(
            text, (place, 0), (0, -27), xycoords="axes fraction",
            textcoords="offset points", ha=side, va="top", fontsize=9.5,
            fontweight="bold",
        )  # fmt: skip
    heading = ax.set_title(title, loc="left", fontsize=10)
    extent = heading.get_window_extent()
    fits = extent.width * 72 / fig.dpi + badge.width() + 12 < wide * 72
    badge.add(ax, (1, 1), 7 if fits else 12 + extent.height * 72 / fig.dpi)
    maps.color_bar(ax, image, one, look, (wide, high), down=0.86)
    for i, note in enumerate(notes):
        ax.annotate(
            note, (1, 0), (0, -46 - 10.5 * i), xycoords="axes fraction",
            textcoords="offset points", ha="right", va="top", fontsize=7.5,
        )  # fmt: skip
    if aside is not None:
        _map(fig, aside, (lat, lon), size, (wide + 2.2, 1.9), high)

    canvas.draw()
    edges_of = fig.get_tightbbox().padded(0.08)
    if aside is None and "crop" in steady:
        edges_of = Bbox.from_extents(*steady["crop"])
    place = ax.get_window_extent()
    (x0, y0), (x1, y1) = place.get_points() / fig.dpi
    step = max(1, ROWS // 80)
    clear = one.values.astype("float64").filled(np.nan)
    if ground is not None:
        clear[pressures[:, None] > ground[None, :]] = np.nan
    return {
        "image": points.image_of(fig, p, edges_of),
        "title": title,
        "units": one.units,
        "kind": look.kind,
        "cmap": look.cmap,
        "choices": maps.choices(look),
        "suggested": look.others,
        "steady": {
            "limits": list(look.limits),
            "bottom": bottom,
            "crop": [float(edge) for edge in edges_of.extents],
        },
        "frame": [
            (x0 - edges_of.x0) / edges_of.width,
            (x1 - edges_of.x0) / edges_of.width,
            (edges_of.y1 - y1) / edges_of.height,
            (edges_of.y1 - y0) / edges_of.height,
        ],
        "lat": np.round(lat, 4).tolist(),
        "lon": np.round(lon, 4).tolist(),
        "distance": np.round(far, 1).tolist(),
        "pressures": np.round(pressures[::step], 1).tolist(),
        # From the bottom up, one row for each pressure.
        "values": [
            [None if np.isnan(v) else float(f"{v:.4g}") for v in row]
            for row in clear[::step, ::2]
        ],
    }


def ends(p: dict) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return both ends of the line in a request."""
    return tuple((float(p[k]["lat"]), float(p[k]["lon"])) for k in ("from", "to"))


def _contours(ax: Any, x: np.ndarray, y: np.ndarray, values: Any, item: Any) -> None:
    low, high = float(values.min()), float(values.max())
    every = item.every
    levels = np.arange(np.ceil(low / every) * every, high + every / 100, every)
    # High up, the potential temperature rises so fast that the lines would touch.
    while len(levels) > 34:
        levels = levels[:24] if item.line_units == "K" else levels[::2]
    if not len(levels):
        return
    lines = ax.contour(x, y, values, levels, colors="#111111", linewidths=0.8)
    for label in ax.clabel(
        lines, levels[::2], fmt="%g", fontsize=7.5, inline_spacing=3
    ):
        label.set_clip_on(True)
        label.set_path_effects([withStroke(linewidth=2, foreground="#ffffffd0")])


def _barbs(ax: Any, air: Air, lat: np.ndarray, far: np.ndarray, ends: tuple) -> None:
    levels, (u, v) = air.stack("u", "v")
    chosen, last = [], -np.inf
    space = (up(ends[1]) - up(ends[0])) / 17
    for i, level in enumerate(levels):
        # Those at the top would be cut off.
        inside = up(ends[0]) < up(level) < up(ends[1]) - space / 3
        if inside and up(level) - last > space:
            chosen.append(i)
            last = up(level)
    if not chosen:
        return
    columns = np.linspace(0, len(far) - 1, 25).round().astype(int)[1:-1]
    x, y = np.meshgrid(far[columns], up(levels[chosen]))
    u, v = (part[np.ix_(chosen, columns)] * special.KNOTS for part in (u, v))
    if air.ground is not None:
        hidden = levels[chosen][:, None] > air.ground[columns][None, :]
        u, v = np.where(hidden, np.nan, u), np.where(hidden, np.nan, v)
    ax.barbs(
        *(x, y, np.ma.masked_invalid(u), np.ma.masked_invalid(v)),
        length=5.2,
        linewidth=0.55,
        flip_barb=np.broadcast_to(lat[columns] < 0, x.shape),
        sizes={"emptybarb": 0.12},
        color="#111111",
        path_effects=[withStroke(linewidth=1.6, foreground="#ffffffb0")],
        zorder=4,
    )


def _map(
    fig: Any, aside: tuple, way: tuple, size: tuple, corner: tuple, most: float
) -> None:
    """Draw the map with the line to the right of the section, at its upper edge."""
    one, look, name = aside
    ratio = (one.box[1] - one.box[0]) / (one.box[3] - one.box[2])
    wide, high = min(most, most * ratio), min(most, most / ratio)
    ax = fig.add_axes(
        (
            corner[0] / size[0],
            (corner[1] + most - high) / size[1],
            wide / size[0],
            high / size[1],
        ),
        projection=one.crs,
    )
    colors = look.cmap
    norm = maps.normalize(one.values, look, colors, one.units)
    values = one.values
    if look.hide_below is not None:
        values = np.ma.masked_less(values, look.hide_below)
    painted = maps.PAINTS.get(colors)
    image = ax.imshow(
        values, origin="lower", extent=one.box, cmap=maps.color_map(colors), norm=norm,
        interpolation="nearest" if painted and painted.names else "antialiased",
    )  # fmt: skip
    ax.set_xlim(one.box[:2])
    ax.set_ylim(one.box[2:])
    for kind, (_, thickness) in maps.LINES.items():
        ax.add_geometries(
            maps.shapes_near(kind, one.crs, one.box), crs=maps.PLATE,
            edgecolor="#1a1a1a", facecolor="none", linewidth=thickness,
        )  # fmt: skip
    x, y = maps.track_on(one.crs, one.box, way[1], way[0])
    halo = [withStroke(linewidth=4.5, foreground="white")]
    ax.plot(x, y, color="#e2192a", linewidth=2.2, path_effects=halo, zorder=7)
    for i, letter in ((0, "A"), (-1, "B")):
        ax.text(
            x[i], y[i], letter, fontsize=9, fontweight="bold", color="white",
            ha="center", va="center", zorder=8, clip_on=True,
            bbox={"boxstyle": "circle,pad=0.25", "facecolor": "#e2192a", "edgecolor": "white"},
        )  # fmt: skip
    ax.set_title(name, loc="left", fontsize=9)
    if not (painted and painted.names):
        maps.color_bar(ax, image, one, look, (wide, high))
