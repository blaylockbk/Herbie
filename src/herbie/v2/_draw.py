"""
Draw one map for ``H.plot()``.

It is the figure of the VS Code extension, with the themes of EasyMap and the
colors of Herbie Paint. This imports Cartopy and Matplotlib, so ``_plot.py``
imports it when somebody makes a map.
"""

from __future__ import annotations

import textwrap
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

import cartopy.crs as ccrs
import matplotlib.pyplot as plt
import numpy as np
from cartopy.mpl.geoaxes import GeoAxes
from matplotlib.cm import ScalarMappable
from matplotlib.colors import BoundaryNorm, Colormap, Normalize
from matplotlib.patches import Patch
from matplotlib.patheffects import withStroke
from matplotlib.ticker import MaxNLocator
from matplotlib.transforms import Bbox

from herbie.toolbox.cartopy_tools import (
    EasyMap,
    _get_theme,
    _is_dark,
    _lonlat,
    _normalize_extent,
)
from herbie.v2._layers import (
    CENTER_COLORS,
    PLATE,
    Box,
    Contour,
    Layer,
    centers,
    contour_grid,
    kilometers,
    pressure_centers,
    wind_at,
)
from herbie.v2._styles import PAINTS, SCALES, Style, color_map, limits, pretty
from herbie.v2.logo import add_logo, logo_width

if TYPE_CHECKING:
    from matplotlib.artist import Artist
    from matplotlib.figure import Figure

    from herbie.paint import ColorScale

SIZE = (8.7, 8.0)
"""The largest map in inches. It has the shape of the area."""

_LIGHT = {
    "#7a0c3e": "#ffa3cf",
    "#5f3d12": "#e9bd85",
    "#14532d": "#9be8b4",
    CENTER_COLORS["H"]: "#8db8ff",
    CENTER_COLORS["L"]: "#ff8f99",
}
"""Colors of lines and letters, as they are on a dark map."""

_SCALES = {kind.name: kind for kind, _ in SCALES}


@dataclass(frozen=True)
class Lines:
    """A field to draw as contour lines."""

    look: Contour
    source: Layer


@dataclass(frozen=True)
class Barbs:
    """The parts of the wind to draw as barbs."""

    u: Layer
    v: Layer
    level: str


@dataclass(frozen=True)
class Picture:
    """What is on one map."""

    title: str
    when: str
    """The model, the run and the time that it is valid."""
    one: Layer
    """The field in color, or the one that says which area to show."""
    style: Style | None
    """How to color it; None if there are only lines."""
    lines: Sequence[Lines] = ()
    barbs: Barbs | None = None
    pressure: Layer | None = None
    """Where to find the highs and lows, if they are wanted."""


@dataclass(frozen=True)
class Look:
    """How all the maps look."""

    extent: Any = None
    crs: Any = None
    cmap: Any = None
    vmin: float | None = None
    vmax: float | None = None
    theme: str | None = None
    places: bool | int = False
    counties: bool = False
    logo: bool = True
    dpi: float | None = None


@dataclass
class _Sheet:
    """A map that is being drawn."""

    ax: Any
    map: EasyMap
    box: Box
    size: tuple[float, float]
    """Width and height of the map in inches."""
    own: bool
    """Whether Herbie made the figure, and can arrange it."""
    notes: list[str] = field(default_factory=list)
    outside: list[Artist] = field(default_factory=list)
    """What is around the map, and needs space in the figure."""

    @property
    def dark(self) -> bool:
        return _is_dark(self.map.theme_dict["figure"])

    @property
    def text(self) -> str:
        return self.map.theme_dict["text"]

    def color(self, usual: str) -> str:
        """Return a color that can be seen on this map."""
        if usual == "#000000":
            return self.text if self.dark else usual
        return _LIGHT.get(usual, usual) if self.dark else usual

    def halo(self, width: float) -> list[withStroke]:
        """Return what keeps lines and letters readable on any color."""
        mask = self.map.theme_dict["alpha_mask"]
        return [withStroke(linewidth=width, foreground=mask)]


def check_theme(theme: str | None) -> None:
    """Raise an error if there is no such theme."""
    _get_theme(theme)


def draw(picture: Picture, look: Look, ax: Any = None) -> tuple[Figure, Any, EasyMap]:
    """Draw a map, in a figure of its own or on the axes of the user."""
    if ax is not None and not isinstance(ax, GeoAxes):
        raise TypeError(
            "ax must be a map. Make one with EasyMap().ax, or with "
            "plt.subplots(subplot_kw={'projection': crs})."
        )
    one, box = _area(picture.one, look, ax)
    sheet = _new_sheet(one, box, look) if ax is None else _on_axes(ax, box, look)
    figure = sheet.ax.get_figure(root=True)
    try:
        _fill(sheet, picture, look, one)
    except BaseException:
        if sheet.own:  # A notebook would show what is there of it.
            plt.close(figure)
        raise
    return figure, sheet.ax, sheet.map


def _fill(sheet: _Sheet, picture: Picture, look: Look, one: Layer) -> None:
    """Draw everything on a map, and around it."""
    ax, box = sheet.ax, sheet.box
    if not sheet.own and (look.extent is not None or ax.get_autoscalex_on()):
        ax.set_xlim(box[:2])
        ax.set_ylim(box[2:])

    part = one.crop(box)
    wide = (box[1] - box[0]) * kilometers(one.crs)
    _features(sheet, picture.style, look, wide)
    image = bar = None
    if picture.style is not None:
        image, bar = _paint(sheet, part, picture.style, look)
    for lines in picture.lines:
        _contours(sheet, lines, one.crs)
    if picture.barbs:
        _barbs(sheet, picture.barbs, one)
    if picture.pressure:
        _centers(sheet, picture.pressure, one)
    if look.places:
        density: Any = 3 if look.places is True else look.places
        sheet.map.PLACES(density=density)
        sheet.notes.append("Places: GeoNames (CC BY 4.0)")

    if sheet.own:
        _around(sheet, picture, look, image, bar)
    else:
        text = _wrapped(f"{picture.title}\n{picture.when}", sheet.size[0])
        sheet.ax.set_title(text, loc="left", fontsize=9)
        if image is not None and bar is not None:
            bar(image, ax=sheet.ax, orientation="horizontal", shrink=0.7, pad=0.04)


# ---------------------------------------------------------------------------
# The area
# ---------------------------------------------------------------------------


def _area(one: Layer, look: Look, ax: Any) -> tuple[Layer, Box]:
    """Return the field on the projection of the map, and the part to show."""
    if ax is not None:
        crs, free = ax.projection, ax.get_autoscalex_on()
        start = (*crs.x_limits, *crs.y_limits)
        if not free:
            start = (*sorted(ax.get_xlim()), *sorted(ax.get_ylim()))
        if look.extent is not None:
            start = _box_of(look.extent, crs)
        one = one.onto(crs, start)
        return one, _inside(start, one)
    if look.crs is not None:
        if not isinstance(look.crs, ccrs.Projection):
            raise TypeError("crs must be a projection of cartopy.crs.")
        start = (*look.crs.x_limits, *look.crs.y_limits)
        if look.extent is not None:
            start = _box_of(look.extent, look.crs)
        one = one.onto(look.crs, start)
        return one, _inside(start, one)
    if look.extent is None or (
        isinstance(look.extent, str) and look.extent == "global"
    ):
        return one, one.box
    if isinstance(one.crs, ccrs.PlateCarree):
        return _across(one, look.extent)
    return one, _inside(_box_of(look.extent, one.crs), one)


def _degrees_of(extent: Any) -> tuple[float, float, float, float]:
    """Return west, east, south and north, where east is always the larger one."""
    west, east, south, north = map(float, _normalize_extent(extent))
    if not (-90 <= south < north <= 90):
        raise ValueError(
            "extent must be (west, east, south, north) in degrees, such as "
            f"(-115, -105, 36, 43), and not {tuple(extent)}."
        )
    return west, east if east > west else east + 360, south, north


def _box_of(extent: Any, crs: Any) -> Box:
    """Return the area around an extent in the units of a projection."""
    if isinstance(extent, str) and extent == "global":
        return (*crs.x_limits, *crs.y_limits)
    if hasattr(extent, "coords"):
        lon, lat = _lonlat(extent)
    else:
        west, east, south, north = _degrees_of(extent)
        # Not quite to the edges, which can be on either side of a map.
        x = np.linspace(west, east, 181) + np.linspace(1e-6, -1e-6, 181)
        lon, lat = np.meshgrid(x, np.linspace(south, north, 91))
    points = crs.transform_points(PLATE, lon, lat)
    x, y = points[..., 0], points[..., 1]
    good = np.isfinite(x) & np.isfinite(y)
    if not good.any():
        raise ValueError("This projection does not have the area of extent=.")
    x, y = x[good], y[good]
    return float(x.min()), float(x.max()), float(y.min()), float(y.max())


def _across(one: Layer, extent: Any) -> tuple[Layer, Box]:
    """Return a part of a map in degrees, which can go across its edge."""
    if hasattr(extent, "coords"):
        lon, lat = _lonlat(extent)
        # From the largest gap between the longitudes, all around the earth.
        around = np.unique(np.round(lon % 360, 6))
        gaps = np.diff(around, append=around[0] + 360)
        west = float(around[(int(np.argmax(gaps)) + 1) % len(around)])
        east = west + 360 - float(gaps.max())
        south, north = float(lat.min()), float(lat.max())
    else:
        west, east, south, north = _degrees_of(extent)
    width = min(east - west, 360)
    if width > 359:
        return one, _inside((*one.box[:2], south, north), one)

    def middle_on(layer: Layer) -> float:
        own = layer.crs.proj4_params.get("pm", 0)
        return ((west + east) / 2 - own + 180) % 360 - 180

    middle = middle_on(one)
    if middle - width / 2 < one.box[0] or middle + width / 2 > one.box[1]:
        one = one.centered(middle)
        middle = middle_on(one)
    return one, _inside((middle - width / 2, middle + width / 2, south, north), one)


def _inside(box: Box, one: Layer) -> Box:
    """Return the part of an area that the model has."""
    west, east = max(box[0], one.box[0]), min(box[1], one.box[1])
    south, north = max(box[2], one.box[2]), min(box[3], one.box[3])
    if west >= east or south >= north:
        raise ValueError("The model does not cover this area.")
    if min(east - west, north - south) < 3 * one.cell:
        raise ValueError(
            "This area has less than 3 grid points of the model. Choose a larger extent."
        )
    return west, east, south, north


def _new_sheet(one: Layer, box: Box, look: Look) -> _Sheet:
    aspect = (box[1] - box[0]) / (box[3] - box[2])
    height = min(SIZE[0] / aspect, SIZE[1])
    width = height * aspect
    # More than enough space around the map. At the end, the figure gets its size.
    fig = plt.figure(figsize=(width + 2, height + 4), dpi=look.dpi, layout="none")
    place = (1 / (width + 2), 2 / (height + 4), width / (width + 2))
    ax: Any = fig.add_axes((*place, height / (height + 4)), projection=one.crs)
    ax.set_xlim(box[:2])
    ax.set_ylim(box[2:])
    wide = (box[1] - box[0]) * kilometers(one.crs)
    scale = "110m" if wide > 15_000 else "50m" if wide > 1800 else "10m"
    thick = 0.5 if wide > 15_000 else 1.0 if wide > 1800 else 1.2
    theme: Any = look.theme
    on = EasyMap(scale, ax=ax, theme=theme, coastlines_kw={"linewidth": thick})
    return _Sheet(ax, on, box, (width, height), own=True)


def _on_axes(ax: Any, box: Box, look: Look) -> _Sheet:
    before = getattr(ax, "EasyMap", None)
    theme: Any = look.theme
    # The user chooses what is on their own map. A map without anything gets borders.
    on = before or EasyMap("50m", ax=ax, theme=theme).BORDERS().STATES()
    figure = ax.get_figure(root=True)
    place = ax.get_position()
    size = figure.get_size_inches()
    return _Sheet(
        ax, on, box, (place.width * size[0], place.height * size[1]), own=False
    )


def _features(sheet: _Sheet, style: Style | None, look: Look, wide: float) -> None:
    """Add borders, and land and water if the data leaves them visible."""
    on = sheet.map
    if sheet.own:
        small, large = wide < 1800, wide > 15_000
        on.BORDERS(linewidth=0.9 if small else 0.35 if large else 0.7)
        if not large:  # They would hide the colors.
            on.STATES(linewidth=0.8 if small else 0.5, alpha=0.8)
        if style is None or style.shows_land:
            on.OCEAN().LAND()
    if look.counties and wide < 15_000:
        on.COUNTIES(linewidth=0.3 if wide < 1800 else 0.15, alpha=0.7)


# ---------------------------------------------------------------------------
# Colors
# ---------------------------------------------------------------------------


def _paint(sheet: _Sheet, part: Layer, style: Style, look: Look) -> tuple[Any, Any]:
    """Draw the values; return the image and what adds its colorbar or legend."""
    name = look.cmap or style.cmap
    plain = name.removesuffix("_r") if isinstance(name, str) else ""
    painted = PAINTS.get(plain)
    bounds = painted.bounds.get(part.units) if painted else None
    free = look.vmin is None and look.vmax is None
    scale: ColorScale | None = None
    values = part.values
    if look.cmap is None and style.hide_below is not None:
        values = np.ma.masked_less(values, style.hide_below)

    if painted and painted.names:
        colors = {
            "cmap": color_map(name),
            "norm": BoundaryNorm(
                list(next(iter(painted.bounds.values()))), len(painted.names)
            ),
        }
    elif painted and bounds and free and plain == name and plain in _SCALES:
        scale = _SCALES[plain](part.units, dark=sheet.dark)
        colors = scale.kwargs if painted.smooth else scale.kwargs2
    else:
        low, high = limits(part.values, style)
        if look.vmin is None and look.vmax is not None and low >= look.vmax:
            low = float(part.values.min())
        if look.vmax is None and look.vmin is not None and high <= look.vmin:
            high = float(part.values.max())
        low = low if look.vmin is None else look.vmin
        high = high if look.vmax is None else look.vmax
        if low >= high:
            raise ValueError("vmin must be less than vmax.")
        cmap = name if isinstance(name, Colormap) else _named(str(name))
        colors = {"cmap": cmap, "norm": Normalize(low, high)}

    if painted and painted.hidden:
        sheet.ax.set_facecolor(painted.hidden)
    image = sheet.ax.imshow(
        values,
        origin="lower",
        extent=part.box,
        zorder=1,
        # The number between two categories is another category.
        interpolation="nearest" if painted and painted.names else "antialiased",
        **colors,
    )
    # Cartopy shows the whole image, and not only the chosen area.
    sheet.ax.set_xlim(sheet.box[:2])
    sheet.ax.set_ylim(sheet.box[2:])

    if painted and painted.names:
        names = painted.names

        def legend(image: Any, **_options: Any) -> Any:
            return _legend(sheet, values, image, names)

        return image, legend

    def colorbar(image: Any, **options: Any) -> Any:
        return _colorbar(sheet, image, part, style, scale, **options)

    return image, colorbar


def _named(name: str) -> Any:
    try:
        return color_map(name)
    except KeyError:
        raise ValueError(
            f"Unknown color map {name!r}. Use a name of Matplotlib, Herbie Paint, "
            "such as 'nws.tmp', or Crameri, such as 'batlow'."
        ) from None


def _colorbar(
    sheet: _Sheet,
    image: ScalarMappable,
    part: Layer,
    style: Style,
    scale: ColorScale | None,
    **options: Any,
) -> Any:
    label = pretty(part.units)
    if scale is not None:
        bar = scale.colorbar(image, label=label, **options)
    else:
        assert image.norm is not None
        low, high = image.norm.vmin, image.norm.vmax
        shown = part.values.compressed()
        below = shown.size and shown.min() < low and style.hide_below is None
        above = shown.size and shown.max() > high
        ends = {(0, 0): "neither", (1, 0): "min", (0, 1): "max", (1, 1): "both"}
        bar = sheet.ax.get_figure(root=False).colorbar(
            image, extend=ends[bool(below), bool(above)], label=label, **options
        )
        if low == 0 and high == 360 and part.units.startswith(("°", "deg")):
            bar.set_ticks([0, 90, 180, 270, 360], labels=["N", "E", "S", "W", "N"])
            bar.set_label("From")
        else:
            bar.locator = MaxNLocator(6)
            bar.update_ticks()
    return bar


def _legend(sheet: _Sheet, values: Any, image: Any, names: Sequence[str]) -> Any:
    """Add a legend below the map with the categories that are on it."""
    numbers = np.unique(values.compressed()).astype(int)
    items = [
        Patch(
            facecolor=image.cmap(image.norm(n)),
            edgecolor=sheet.text,
            linewidth=0.4,
            label=names[n - 1],
        )
        for n in numbers
        if 1 <= n <= len(names)
    ]
    options: dict[str, Any] = {
        "handles": items,
        "loc": "upper left",
        "bbox_to_anchor": (0, -0.08 / sheet.size[1], 1, 0),
        "frameon": False,
        "fontsize": 8,
        "labelcolor": sheet.text,
        "borderpad": 0,
        "borderaxespad": 0,
        "handlelength": 1.3,
        "columnspacing": 1.5,
    }
    legend = None
    # As many columns as fit.
    for columns in range(min(len(items), 7), 0, -1):
        legend = sheet.ax.legend(ncols=columns, **options)
        if legend.get_window_extent().width <= sheet.size[0] * sheet.ax.figure.dpi:
            break
    return legend


# ---------------------------------------------------------------------------
# Lines, barbs and letters
# ---------------------------------------------------------------------------


def _contours(sheet: _Sheet, lines: Lines, crs: Any) -> None:
    look = lines.look
    x, y, values, levels = contour_grid(look, lines.source, crs, sheet.box)
    if not len(levels):
        return
    drawn = sheet.ax.contour(
        *(x, y, values),
        levels,
        colors=sheet.color(look.color),
        linewidths=0.5 if look.fine else 0.9,
        linestyles="--" if look.dashed else "-",
        zorder=3,
    )
    drawn.set_path_effects(sheet.halo(1.2 if look.fine else 1.7))
    for label in sheet.ax.clabel(drawn, fmt="%g", fontsize=7, inline_spacing=3):
        label.set_clip_on(True)
        label.set_path_effects(sheet.halo(2))
    every = f" every {levels[1] - levels[0]:g}" if len(levels) > 1 else ""
    dash = "dashed" if look.dashed else "solid"
    sheet.notes.append(f"{look.label}{every} {pretty(look.units)} ({dash})")


def _barbs(sheet: _Sheet, wind: Barbs, one: Layer) -> None:
    """Draw wind barbs, with the same distance on paper for every area."""
    spacing, box = 0.34, sheet.box
    # Not closer than the points of the model, which would repeat them.
    cell = wind.u.cell * kilometers(wind.u.crs) / kilometers(one.crs)
    step = max(spacing * (box[1] - box[0]) / sheet.size[0], cell)
    columns, rows = (max(1, int((box[i + 1] - box[i]) / step)) for i in (0, 2))
    x, y = np.meshgrid(centers(*box[:2], columns), centers(*box[2:], rows))
    u, v, lat = wind_at(wind.u, wind.v, x, y, one.crs)
    good = np.isfinite(u) & np.isfinite(v)
    sheet.ax.barbs(
        *(x[good], y[good], u[good], v[good]),
        length=5.5,
        linewidth=0.5,
        color=sheet.color("#000000"),
        flip_barb=lat[good] < 0,
        sizes={"emptybarb": 0.08},
        zorder=4,
        path_effects=sheet.halo(1.3),
    )
    sheet.notes.append(f"Wind barbs: {wind.level}, full barb 10 kt")


def _centers(sheet: _Sheet, pressure: Layer, one: Layer) -> None:
    """Write H and L with the pressure below."""
    box = sheet.box
    width, height = box[1] - box[0], box[3] - box[2]
    dots = sheet.size[0] * 72
    taken: list[tuple[float, float]] = []
    # Those of the whole model, so that a part of the map shows the same ones.
    for center in pressure_centers(pressure, one.crs, one.box):
        across, up = (center["x"] - box[0]) / width, (center["y"] - box[2]) / height
        if not (0.015 < across < 0.985 and 0.04 < up < 0.975):
            continue
        spot = across * dots, up * dots * height / width
        if any(abs(spot[0] - a) < 26 and abs(spot[1] - b) < 28 for a, b in taken):
            continue
        taken.append(spot)
        for text, size, down in ((center["kind"], 17, 0), (center["value"], 8, 13)):
            sheet.ax.annotate(
                str(text),
                (center["x"], center["y"]),
                (0, -down),
                textcoords="offset points",
                ha="center",
                va="center",
                fontsize=size,
                fontweight="bold",
                color=sheet.color(CENTER_COLORS[center["kind"]]),
                path_effects=sheet.halo(2.5),
                zorder=102,
            )
    sheet.notes.append("H, L: sea level pressure in hPa")


# ---------------------------------------------------------------------------
# Around the map
# ---------------------------------------------------------------------------


def _write(sheet: _Sheet, text: str, corner: tuple, offset: tuple, **look: Any) -> Any:
    found = sheet.ax.annotate(
        text,
        corner,
        offset,
        xycoords="axes fraction",
        textcoords="offset points",
        color=sheet.text,
        annotation_clip=False,
        **look,
    )
    sheet.outside.append(found)
    return found


def _around(
    sheet: _Sheet,
    picture: Picture,
    look: Look,
    image: Any,
    bar: Callable[..., Any] | None,
) -> None:
    """Add the title, the logo, the colorbar and the notes, and fit the figure."""
    ax, (width, height) = sheet.ax, sheet.size
    dots = 72 / ax.figure.dpi
    lines = [
        _write(sheet, picture.when, (0, 1), (0, 6), fontsize=8.5, va="bottom"),
        _write(
            *(sheet, picture.title, (0, 1), (0, 19)),
            fontsize=11,
            fontweight="bold",
            va="bottom",
        ),
    ]
    if look.logo:
        # Above the title if there is no space beside it.
        long = max(line.get_window_extent().width for line in lines) * dots
        up = 7 if long + logo_width() + 12 < width * 72 else 38
        sheet.outside.append(
            add_logo(ax, (1, 1), offset=(0, up), height=13, color=sheet.text)
        )

    used, below = 0.0, -6.0
    if image is not None and bar is not None:
        long = min(3.8, max(0.9 * width, 2.2))
        place = (0.1 / width, -0.21 / height, long / width, 0.11 / height)
        cax = ax.inset_axes(place)
        found = bar(image, cax=cax, orientation="horizontal")
        if hasattr(found, "ax"):
            used, below = long + 0.1, -46.0
            _small(found, sheet)
            sheet.outside.append(found.ax)
        else:
            cax.remove()
            if found is not None:
                sheet.outside.append(found)
                edge = found.get_window_extent().y0 - ax.get_window_extent().y0
                below = edge * dots - 4
    # Next to the colorbar, or below it if there is not enough space.
    beside = used and width - used > 3
    for i, note in enumerate(sheet.notes):
        corner = (1, 0) if beside else (0, 0)
        offset = (0, (-6 if beside else below) - 10 * i)
        side = "right" if beside else "left"
        _write(sheet, note, corner, offset, fontsize=7.5, va="top", ha=side)
    _fit(sheet)


def _wrapped(text: str, width: float) -> str:
    """Put what does not fit in a width, in inches, on more lines."""
    most, lines = int(width * 15), []
    for line in text.splitlines():
        first, *parts = line.split("   ")
        for part in parts:
            if len(first) + len(part) + 3 > most:
                lines.append(first)
                first = part
            else:
                first += f"   {part}"
        lines += textwrap.wrap(first, most) if "   " not in first else [first]
    return "\n".join(lines)


def _small(bar: Any, sheet: _Sheet) -> None:
    """Make the numbers and lines of a colorbar small, and light on a dark map."""
    color = sheet.text
    bar.ax.tick_params(
        labelsize=7.5, length=2, pad=1.5, width=0.5, color=color, labelcolor=color
    )
    bar.ax.minorticks_off()
    bar.outline.set_linewidth(0.5)
    bar.outline.set_edgecolor(color)
    bar.ax.xaxis.label.set(fontsize=8, color=color)
    bar.ax.xaxis.labelpad = 1


def _fit(sheet: _Sheet, pad: float = 0.1) -> None:
    """Give the figure the size that everything needs, without moving the map in it."""
    ax, fig = sheet.ax, sheet.ax.figure
    renderer = fig._get_renderer()
    boxes = [ax.get_window_extent(renderer)]
    for artist in sheet.outside:
        found = (
            artist.get_tightbbox(renderer)
            if hasattr(artist, "xaxis")
            else artist.get_window_extent(renderer)
        )
        if found is not None:
            boxes.append(found)
    whole, frame = Bbox.union(boxes), boxes[0]
    left = (frame.x0 - whole.x0) / fig.dpi + pad
    low = (frame.y0 - whole.y0) / fig.dpi + pad
    size = whole.width / fig.dpi + 2 * pad, whole.height / fig.dpi + 2 * pad
    fig.set_size_inches(*size)
    width, height = sheet.size
    ax.set_position((left / size[0], low / size[1], width / size[0], height / size[1]))


def polar(speed: Layer, direction: Layer) -> tuple[Layer, Layer]:
    """Return the parts u and v of a wind that is given by speed and direction."""
    toward = np.radians(direction.values)  # It is where the wind comes from.
    attrs = {k: v for k, v in speed.attrs.items() if k != "GRIB_uvRelativeToGrid"}
    u = replace(speed, values=-speed.values * np.ma.sin(toward), attrs=attrs)
    return u, replace(u, values=-speed.values * np.ma.cos(toward))
