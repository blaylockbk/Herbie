"""The sign "MADE BY Herbie" in the top right corner of every figure."""

from typing import Any

from herbie.v2.logo import add_logo
from herbie.v2.logo import logo_width as width

__all__ = ["add", "width"]


def add(where: Any, corner: tuple[float, float], up: float = 0) -> None:
    """Put the sign on a figure or a plot, with its lower right corner at a place."""
    add_logo(where, corner, offset=(0, up))
