"""Test the Herbie logo for figures."""

import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("matplotlib")
from matplotlib.colors import to_hex
from matplotlib.patches import PathPatch
from matplotlib.text import Text

from herbie.v2 import logo


def test_shapes_are_within_the_logo():
    """All shapes in the file of the logo are read."""
    width, height, shapes = logo._shapes()
    assert len(shapes) == 3
    for path, color in shapes:
        x, y = path.vertices.T
        assert -1 <= x.min() < x.max() <= width + 1
        assert -1 <= y.min() < y.max() <= height + 1
        assert color.startswith("#")


@pytest.mark.parametrize("words", ["MADE BY", ""])
def test_place(words):
    """The logo ends at the right end of a plot, and is above it."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    fig = Figure(dpi=72)
    renderer = FigureCanvasAgg(fig).get_renderer()
    ax = fig.add_axes((0.1, 0.1, 0.8, 0.8))
    box = logo.add_logo(ax, height=20, words=words).get_window_extent(renderer)
    plot = ax.get_window_extent(renderer)
    assert box.x1 == pytest.approx(plot.x1, abs=1)
    assert box.y0 == pytest.approx(plot.y1 + 7, abs=1)
    assert box.width == pytest.approx(logo.logo_width(height=20, words=words), abs=1)

    on_figure = logo.add_logo(fig, (1, 0), offset=(0, 0)).get_window_extent(renderer)
    assert (on_figure.x1, on_figure.y0) == pytest.approx((fig.bbox.x1, 0), abs=1)


def test_the_logo_for_dark_figures():
    """It is the official one, and the words have the color of its letters."""
    from matplotlib.figure import Figure

    def colors(**options):
        sign = logo.add_logo(Figure(), **options)
        words = next(text for text in sign.findobj(Text) if text.get_text())
        shapes = [to_hex(one.get_facecolor()) for one in sign.findobj(PathPatch)]
        return to_hex(words.get_color()), shapes

    bars = ["#1d6acb", "#e2192a"]
    assert colors() == ("#000000", ["#181818", *bars])
    assert colors(dark=True) == ("#eee8dc", ["#eee8dc", *bars])


@pytest.mark.parametrize(
    ("mode", "file"), [("light", logo.LOGO), ("dark", logo.LOGO_DARK)]
)
def test_the_files_are_those_of_the_documentation(mode, file):
    """A new logo must be copied to the package."""
    docs = Path(__file__).parents[2] / "docs" / "_static" / "logo_v2"
    official = (docs / f"herbie-{mode}-mode.svg").read_text(encoding="utf-8")
    assert file.read_text(encoding="utf-8") == official


def test_matplotlib_is_only_loaded_when_needed():
    """Importing the module is fast, and works without Matplotlib."""
    code = "import herbie.v2.logo, sys; print('matplotlib' in sys.modules)"
    done = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "False"
