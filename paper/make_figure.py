"""Draw access-patterns.png, the figure of paper.md about GRIB2 and Zarr.

The numbers are for the HRRR surface file hrrr.20261220/conus/hrrr.t12z.wrfsfcf06.grib2
on AWS. Run with: uv run --extra plot python paper/make_figure.py
"""

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

READ, REST, EDGE = "#257de0", "#e6e6e3", "#ffffff"
INK, QUIET = "#191919", "#666666"
POINT = "#f47230"

FIELDS = [
    "Composite reflectivity",
    "Wind gust, surface",
    "U wind, 500 hPa",
    "V wind, 500 hPa",
    "Snow depth",
    "Temperature, 2 m",
    "Dew point, 2 m",
    "U wind, 10 m",
    "Precipitation",
]
WANTED = "Temperature, 2 m"


def title(ax, letter, text, below):
    """Write the heading and the explanation of a panel."""
    ax.text(
        0,
        1.09,
        f"({letter}) {text}",
        transform=ax.transAxes,
        size=9.5,
        weight="bold",
        color=INK,
    )
    ax.text(
        0,
        -0.03,
        below,
        transform=ax.transAxes,
        size=8,
        color=QUIET,
        va="top",
        linespacing=1.35,
    )


def draw_file(ax):
    """Draw a GRIB2 file as a stack of messages, one of which is read."""
    for i, name in enumerate(FIELDS):
        y, wanted = len(FIELDS) - i, name == WANTED
        ax.add_patch(Rectangle((0, y), 1, 0.9, fc=READ if wanted else REST, ec="none"))
        ax.text(
            0.05, y + 0.43, name, size=8, va="center", color="white" if wanted else INK
        )
    ax.text(
        0.5, 0.45, "… about 170 fields", size=8, ha="center", va="center", color=QUIET
    )
    ax.set(xlim=(0, 1), ylim=(0, len(FIELDS) + 1))


def draw_times(ax, *, chunked):
    """Draw the grids of several times; a point is wanted at each of them."""
    n, size = 6, 1.0  # Chunks along a side, and the size of the grid
    cell = size / n
    times = 5
    spot = (5, 3)  # At the right, where the grids in front do not hide it
    for t in range(times):  # The first time is at the back.
        x0, y0 = (times - 1 - t) * 0.24, (times - 1 - t) * 0.24
        for i in range(n):
            for j in range(n):
                hit = (i, j) == spot
                fc = READ if hit or not chunked else REST
                ec = EDGE if chunked else fc
                ax.add_patch(
                    Rectangle(
                        (x0 + i * cell, y0 + j * cell),
                        cell,
                        cell,
                        fc=fc,
                        ec=ec,
                        lw=0.7,
                        zorder=t,
                    )
                )
        ax.add_patch(
            Rectangle(
                (x0, y0), size, size, fc="none", ec="white", lw=2.4, zorder=t + 0.1
            )
        )
        ax.add_patch(
            Rectangle((x0, y0), size, size, fc="none", ec=QUIET, lw=0.7, zorder=t + 0.2)
        )
        center = (x0 + (spot[0] + 0.5) * cell, y0 + (spot[1] + 0.5) * cell)
        ax.plot(*center, "o", ms=4.5, mfc=POINT, mec="white", mew=0.8, zorder=t + 0.3)
    ax.annotate(
        "",
        (1.96, 0.9),
        (1.12, 0.06),
        arrowprops={"arrowstyle": "<-", "color": QUIET, "lw": 1},
    )
    ax.text(
        1.62, 0.34, "time", size=8, color=QUIET, rotation=45, ha="center", va="center"
    )
    ax.set(xlim=(-0.03, 2.05), ylim=(-0.03, 2.05), aspect="equal")


fig, axes = plt.subplots(1, 3, figsize=(7.6, 3.5), width_ratios=[0.85, 1, 1])
fig.subplots_adjust(left=0.02, right=0.99, top=0.84, bottom=0.2, wspace=0.16)
for ax in axes:
    ax.axis("off")

draw_file(axes[0])
title(
    axes[0],
    "a",
    "One field of a GRIB2 file",
    "A byte range reads 1.2 MB\nof a file of 164 MB.",
)
draw_times(axes[1], chunked=False)
title(
    axes[1],
    "b",
    "One point, GRIB2",
    "Every value at the point (orange)\nneeds the whole grid of its time.",
)
draw_times(axes[2], chunked=True)
title(
    axes[2], "c", "One point, Zarr", "Only the chunks that contain\nthe point are read."
)

fig.savefig(Path(__file__).with_name("access-patterns.png"), dpi=300, facecolor="white")
