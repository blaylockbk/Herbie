"""
The Herbie logo, for your own Matplotlib figures.

>>> from herbie.v2.logo import add_logo
>>> fig, ax = plt.subplots()
>>> add_logo(ax)

The logo is drawn as shapes, so it stays sharp at any size and in PDF and SVG files.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path as File
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from matplotlib.axes import Axes
    from matplotlib.figure import Figure
    from matplotlib.offsetbox import AnnotationBbox
    from matplotlib.path import Path

__all__ = ["add_logo", "logo_width"]

LOGO = File(__file__).with_name("_logo.svg")
LOGO_DARK = File(__file__).with_name("_logo_dark.svg")
"""The logo for dark figures, with light letters."""


@functools.cache
def _shapes(*, dark: bool = False) -> tuple[float, float, list[tuple[Path, str]]]:
    """Return the width, the height and the shapes of the logo, with their colors."""
    text = (LOGO_DARK if dark else LOGO).read_text(encoding="utf-8")
    width, height = map(float, re.findall(r'viewBox="0 0 (\S+) (\S+)"', text)[0])
    shapes = re.findall(r'<path[^>]* d="([^"]+)" fill="([^"]+)"', text)
    return width, height, [(_outline(shape), color) for shape, color in shapes]


def _outline(shape: str) -> Path:
    """Read the shape of an SVG path that only has the commands M, L, H, V, C and Z."""
    from matplotlib.path import Path

    points: list[tuple[float, float]] = []
    codes: list[Any] = []
    for command, rest in re.findall(r"([A-Za-z])([^A-Za-z]*)", shape):
        numbers = [float(n) for n in re.findall(r"-?\d*\.?\d+", rest)]
        match command:
            case "M" | "L" | "C":
                new = list(zip(numbers[::2], numbers[1::2], strict=True))
                code = Path.CURVE4 if command == "C" else Path.LINETO
                codes += [code] * len(new)
                if command == "M":
                    codes[-len(new)] = Path.MOVETO
            case "H":
                new = [(x, points[-1][1]) for x in numbers]
                codes += [Path.LINETO] * len(new)
            case "V":
                new = [(points[-1][0], y) for y in numbers]
                codes += [Path.LINETO] * len(new)
            case "Z":
                new = [points[-1]]
                codes.append(Path.CLOSEPOLY)
            case _:
                raise ValueError(f"The logo has the unknown command {command}.")
        points += new
    return Path(points, codes)


def _space(words: str, height: float) -> float:
    """Return the space in points for the words before the logo."""
    if not words:
        return 0
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath

    font = FontProperties(weight="bold")
    text = TextPath((0, 0), words, size=height * 0.62, prop=font)
    return float(text.get_extents().x1) + height * 0.4


def logo_width(*, height: float = 13, words: str = "MADE BY") -> float:
    """Return the width of the words and the logo together, in points."""
    wide, high, _ = _shapes()
    return _space(words, height) + wide * height / high


def add_logo(
    where: Axes | Figure,
    corner: tuple[float, float] = (1, 1),
    *,
    offset: tuple[float, float] = (0, 7),
    height: float = 13,
    words: str = "MADE BY",
    dark: bool = False,
) -> AnnotationBbox:
    """
    Put the Herbie logo on a figure, by default above the right end of a plot.

    Parameters
    ----------
    where : Axes or Figure
        What the place is relative to.
    corner : tuple of float, default (1, 1)
        The place of the lower right corner of the logo, from (0, 0) at the
        lower left to (1, 1) at the upper right.
    offset : tuple of float, default (0, 7)
        Move the logo to the right and up, in points.
    height : float, default 13
        Height of the logo in points.
    words : str, default "MADE BY"
        What is written before the logo. Use ``""`` for the logo alone.
    dark : bool, default False
        Use the logo for dark figures. Its letters, and the words, are light.
    """
    try:
        from matplotlib.axes import Axes
    except ImportError as error:
        raise ImportError(
            "The logo needs Matplotlib. Install it with: pip install matplotlib"
        ) from error
    from matplotlib.offsetbox import AnnotationBbox, DrawingArea
    from matplotlib.patches import PathPatch
    from matplotlib.text import Text
    from matplotlib.transforms import Affine2D

    _, high, shapes = _shapes(dark=dark)
    scale, space = height / high, _space(words, height)
    area = DrawingArea(logo_width(height=height, words=words), height)
    if words:
        look: dict[str, Any] = {"fontsize": height * 0.62, "fontweight": "bold"}
        # Like the letters, which are the first shape.
        color = shapes[0][1] if dark else "black"
        area.add_artist(Text(0, height * 0.2, words, color=color, **look))
    # In an SVG file, y goes down.
    place = Affine2D().scale(scale, -scale).translate(space, height)
    for path, color in shapes:
        area.add_artist(PathPatch(place.transform_path(path), fc=color, lw=0))

    on_axes = isinstance(where, Axes)
    sign = AnnotationBbox(
        area,
        corner,
        offset,
        xycoords=where.transAxes if on_axes else "figure fraction",
        boxcoords="offset points",
        box_alignment=(1, 0),
        frameon=False,
        pad=0,
        annotation_clip=False,
    )
    figure: Any = where.figure if on_axes else where
    figure.add_artist(sign)
    return sign
