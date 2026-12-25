"""The sign "MADE BY Herbie" in the top right corner of every figure."""

import functools
import re
from pathlib import Path as File
from typing import Any

from matplotlib.offsetbox import AnnotationBbox, DrawingArea
from matplotlib.patches import PathPatch
from matplotlib.path import Path
from matplotlib.text import Text
from matplotlib.transforms import Affine2D

LOGO = File(__file__).parents[1] / "media" / "logo" / "herbie-light-mode.svg"
HEIGHT = 13.0
"""Height of the logo in points."""
_WORDS = 47.0
"""Space for the words before the logo, in points."""


@functools.cache
def logo() -> tuple[float, float, list[tuple[Path, str]]]:
    """Return the width, the height and the shapes of the logo, with their colors."""
    text = LOGO.read_text(encoding="utf-8")
    width, height = map(float, re.findall(r'viewBox="0 0 (\S+) (\S+)"', text)[0])
    shapes = re.findall(r'<path[^>]* d="([^"]+)" fill="([^"]+)"', text)
    return width, height, [(outline(shape), color) for shape, color in shapes]


def outline(shape: str) -> Path:
    """Read the shape of an SVG path that only has the commands M, L, H, V, C and Z."""
    points: list[tuple[float, float]] = []
    codes: list[int] = []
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


def width() -> float:
    """Return the width of the sign in points."""
    wide, high, _ = logo()
    return _WORDS + wide * HEIGHT / high


def add(fig: Any, corner: tuple[float, float], coords: Any, up: float = 0) -> None:
    """Put the sign on a figure, with its lower right corner at a place."""
    _, high, shapes = logo()
    scale = HEIGHT / high
    area = DrawingArea(width(), HEIGHT)
    area.add_artist(
        Text(0, HEIGHT * 0.2, "MADE BY", color="black", fontsize=8, fontweight="bold")
    )
    # In an SVG file, y goes down.
    place = Affine2D().scale(scale, -scale).translate(_WORDS, HEIGHT)
    for path, color in shapes:
        area.add_artist(PathPatch(place.transform_path(path), fc=color, lw=0))
    fig.add_artist(
        AnnotationBbox(
            *(area, corner, (0, up)),
            xycoords=coords,
            boxcoords="offset points",
            box_alignment=(1, 0),
            frameon=False,
            pad=0,
            annotation_clip=False,
        )
    )
