"""Color scales of `herbie.paint`."""

import inspect
import itertools
import pickle
import warnings

import numpy as np
import pytest

mpl = pytest.importorskip("matplotlib")
mpl.use("Agg")

import matplotlib.pyplot as plt

from herbie import paint

SCALES = [
    scale
    for scale in vars(paint).values()
    if inspect.isclass(scale)
    and issubclass(scale, paint.ColorScale)
    and scale is not paint.ColorScale
]
EVERY_UNIT = [(scale, unit) for scale in SCALES for unit in scale.steps]

# How to get from the original unit to the others: value * factor + offset.
CONVERSIONS = {
    ("F", "C"): (5 / 9, -32 * 5 / 9),
    ("F", "K"): (5 / 9, 273.15 - 32 * 5 / 9),
    ("mph", "m/s"): (0.44704, 0),
    ("mph", "kt"): (0.868976, 0),
    ("mph", "km/h"): (1.609344, 0),
    ("kt", "m/s"): (0.514444, 0),
    ("in", "mm"): (25.4, 0),
    ("in", "cm"): (2.54, 0),
    ("in", "m"): (0.0254, 0),
    ("ft", "m"): (0.3048, 0),
}


@pytest.fixture
def ax():
    """Axes that are closed after the test."""
    yield plt.figure(figsize=(6, 4)).add_subplot()
    plt.close("all")


@pytest.mark.parametrize(("scale", "unit"), EVERY_UNIT)
def test_steps_of_every_unit(scale, unit):
    """There is one color between two steps, and the steps are short numbers."""
    bounds = scale(unit).bounds
    assert len(bounds) == len(scale.colors) + 1
    assert (np.diff(bounds) > 0).all()
    if unit != "m":  # Rain in m needs many decimals.
        assert all(len(f"{bound:g}".lstrip("-")) <= 5 for bound in bounds)


@pytest.mark.parametrize(
    ("scale", "unit"), [(s, u) for s, u in EVERY_UNIT if u != next(iter(s.steps))]
)
def test_steps_are_close_to_the_original(scale, unit):
    """They are rounded, but not by more than half a unit or a few percent."""
    original = next(iter(scale.steps))
    factor, offset = CONVERSIONS[original, unit]
    exact = scale(original).bounds * factor + offset
    whole = unit in {"C", "K", "m/s", "kt", "km/h"}
    assert scale(unit).bounds == pytest.approx(
        exact, rel=0.06, abs=0.5 if whole else 1e-9
    )


@pytest.mark.parametrize(("scale", "unit"), EVERY_UNIT)
def test_colors_of_every_step(scale, unit):
    """The middle of a step has exactly its color, also with smooth colors."""
    one = scale(unit)
    middles = (one.bounds[1:] + one.bounds[:-1]) / 2
    wanted = mpl.colors.to_rgba_array(scale.colors)
    steps, smooth = one.kwargs2, one.kwargs
    assert np.array_equal(steps["cmap"](steps["norm"](middles)), wanted)
    assert np.allclose(smooth["cmap"](smooth["norm"](middles)), wanted, atol=0.06)


@pytest.mark.parametrize("name", ["kwargs", "kwargs2"])
def test_values_outside_of_the_scale(name):
    """They have the last color, but there is none where there is no ice."""
    ice = paint.NWSPrecipitationIce("mm")
    cmap, norm = getattr(ice, name).values()
    values = np.ma.masked_invalid([0.0, np.nan, 999.0, 10.0])  # As in every plot.
    values[3] = np.ma.masked
    hidden, missing, above, masked = cmap(norm(values))
    assert hidden[3] == missing[3] == masked[3] == 0
    assert mpl.colors.to_hex(above) == ice.colors[-1]

    wind = paint.NWSWindSpeed("kt")
    cmap, norm = getattr(wind, name).values()
    assert mpl.colors.to_hex(cmap(norm(300.0))) == wind.colors[-1]


@pytest.mark.parametrize(
    ("scale", "text", "unit"),
    [
        (paint.NWSTemperature, "K", "K"),
        (paint.NWSTemperature, "degC", "C"),
        (paint.NWSTemperature, "°F", "F"),
        (paint.NWSWindSpeed, "m s**-1", "m/s"),
        (paint.NWSWindSpeed, "m s-1", "m/s"),
        (paint.NWSWindSpeed, "meter / second", "m/s"),
        (paint.NWSWindSpeed, "knots", "kt"),
        (paint.NWSPrecipitation, "kg m**-2", "mm"),
        (paint.RadarReflectivity, "dB", "dBZ"),
        (paint.AQIPm25, "µg m-3", "ug/m3"),
    ],
)
def test_names_of_units(scale, text, unit):
    """Those in files and of MetPy are understood."""
    assert scale(text).unit == unit


def test_unknown_unit():
    """The message says which units there are."""
    with pytest.raises(ValueError, match='"mph", "m/s", "kt", "km/h"'):
        paint.NWSWindSpeed("K")


def test_default_unit():
    """Without a unit, it is the one that the class had before."""
    assert repr(paint.NWSWindSpeed()) == 'NWSWindSpeed("m/s")'
    for scale in SCALES:
        assert scale().units.replace("°", r"$\degree$") == scale.units


@pytest.mark.parametrize("orientation", ["horizontal", "vertical"])
@pytest.mark.parametrize("name", ["kwargs", "kwargs2"])
@pytest.mark.parametrize(("scale", "unit"), EVERY_UNIT)
def test_labels_do_not_overlap(ax, scale, unit, name, orientation):
    """Each label is at a step, and there is space between them."""
    one = scale(unit)
    values = np.linspace(one.bounds[0], one.bounds[-1], 12).reshape(3, 4)
    bar = one.colorbar(
        ax.pcolormesh(values, **getattr(one, name)), orientation=orientation
    )
    ax.figure.canvas.draw()
    axis = bar.ax.xaxis if orientation == "horizontal" else bar.ax.yaxis
    labels = axis.get_ticklabels()
    assert len(labels) >= 3
    for tick, label in zip(axis.get_ticklocs(), labels, strict=True):
        assert tick in one.bounds
        assert float(label.get_text().replace("−", "-")) == pytest.approx(tick)
    boxes = [label.get_window_extent() for label in labels]
    assert not any(a.overlaps(b) for a, b in itertools.pairwise(boxes))


def test_options_of_the_colorbar(ax):
    """The user can change all of them, and contours work too."""
    wind = paint.NWSWindSpeed("mph")
    values = np.linspace(0, 200, 30).reshape(5, 6)
    art = ax.contourf(values, levels=wind.bounds, extend="max", **wind.kwargs2)
    bar = wind.colorbar(art, label="Gusts", orientation="horizontal")
    assert bar.ax.get_xlabel() == "Gusts"
    assert bar.extend == "max"
    assert paint.NWSWindSpeed("mph").cbar_kwargs2["label"] == "Wind Speed (mph)"


@pytest.mark.parametrize(
    ("name", "nothing", "something"),
    [
        ("NWSPrecipitation", 0.1, 0.3),
        ("NWSPrecipitationSnow", 1, 3),
        ("NWSProbabilityOfPrecipitation", 5, 15),
        ("NWSProbabilityOfPrecipitationSnow", 5, 15),
        ("NWSProbabilityOfPrecipitationIce", 5, 15),
        ("NCARProbability", 3, 7),
    ],
)
def test_nothing_is_transparent_on_a_dark_map(name, nothing, something):
    """White would be the brightest color there."""
    light, dark = getattr(paint, name)(), getattr(paint, name)(dark=True)
    assert light.cmap2(light.norm2(nothing))[3] == 1
    assert dark.cmap2(dark.norm2(nothing))[3] == 0
    assert dark.cmap2(dark.norm2(-1))[3] == dark.cmap(dark.norm(0))[3] == 0
    assert dark.cmap2(dark.norm2(something)) == light.cmap2(light.norm2(something))
    assert repr(dark).endswith(", dark=True)")


def test_strongest_echo_on_a_dark_map():
    """Black is not visible there."""
    for dark, color in ((False, (0, 0, 0, 1)), (True, (1, 1, 1, 1))):
        echo = paint.RadarReflectivity(dark=dark)
        for value in (77, 90):
            assert echo.cmap2(echo.norm2(value)) == color
            assert echo.cmap(echo.norm(value + 3)) == color


def test_other_scales_stay_on_a_dark_map():
    """They have the same colors, and the class is never changed."""
    dark = paint.NWSWindSpeed("kt", dark=True)
    assert dark.colors.tolist() == paint.NWSWindSpeed.colors.tolist()
    assert paint.NWSPrecipitation.colors[0] == "#ffffff"


def test_colorbar_of_a_dark_scale(ax):
    """The transparent step shows the background."""
    for dark in (True, False):
        rain = paint.NWSPrecipitation(dark=dark)
        bar = rain.colorbar(ax.pcolormesh([[1, 2], [3, 4]], **rain.kwargs2))
        assert bar.ax.patch.get_visible() is not dark


def test_pickle():
    """Figures can be saved with pickle or made in another process."""
    rain = pickle.loads(pickle.dumps(paint.NWSPrecipitation("in")))
    norm = pickle.loads(pickle.dumps(rain.kwargs["norm"]))
    assert norm(1.0) == rain.norm(1.0)


# ── The attributes of the classes ──────────────────────────────────────────


def test_steps_of_the_classes_stay():
    """Figures of older code do not change."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        assert paint.NWSTemperature.norm2.boundaries[[0, -1]].tolist() == [-47.5, 47.5]
        assert paint.NWSWindSpeed.norm2.boundaries[[1, -1]].tolist() == [2.5, 80]
        assert paint.NWSWindSpeed.kwargs["norm"].vmax == 80
        assert paint.NWSTemperature.kwargs2["cmap"] == mpl.colormaps["nws.tmp"]
    assert paint.NWSPrecipitation.kwargs2["norm"].boundaries[3] == 6.25
    assert paint.NWSWindSpeed.cbar_kwargs2["spacing"] == "proportional"


@pytest.mark.parametrize("name", ["norm", "norm2", "kwargs", "kwargs2"])
def test_warning_about_rough_steps(name):
    """It points to the line of the user, and says what to write instead."""
    with pytest.warns(DeprecationWarning, match="160 mph is 80 m/s") as caught:
        getattr(paint.NWSWindSpeed, name)
    assert 'paint.NWSWindSpeed("m/s")' in str(caught[0].message)
    assert caught[0].filename == __file__


def test_no_warning_without_a_reason():
    """Classes with good steps are silent, and so is everything new."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert paint.NWSRelativeHumidity.kwargs2
        assert paint.NWSPrecipitation.kwargs2
        assert paint.NWSWindSpeed.cmap
        assert paint.NWSWindSpeed("kt").kwargs2
