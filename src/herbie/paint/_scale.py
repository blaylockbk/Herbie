"""What all color scales of Herbie Paint have in common."""

import math
import warnings
from collections.abc import Callable, Iterable, Mapping
from typing import Any, ClassVar

import matplotlib as mpl
import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.contour import ContourSet
from matplotlib.ticker import FixedLocator

TRANSPARENT = "#ffffff00"

# How each unit is written on a colorbar.
LABELS = {
    "C": "°C",
    "F": "°F",
    "K": "K",
    "m/s": r"m s$\mathregular{^{-1}}$",
    "km/h": r"km h$\mathregular{^{-1}}$",
    "ug/m3": r"$\mu$g m$\mathregular{^{-3}}$",
}

# Other spellings, in lower case and without spaces. Those with "**" are of cfgrib,
# and the long ones of Pint and MetPy.
_SPELLINGS = {
    "C": "°c degc deg_c celsius degree_celsius degrees_celsius",
    "F": "°f degf deg_f fahrenheit degree_fahrenheit degrees_fahrenheit",
    "K": "degk kelvin",
    "m/s": "ms-1 ms**-1 ms^-1 mps meter/second",
    "km/h": "kmh-1 kmh**-1 kmh^-1 kmh kph kilometer/hour",
    "mph": "mi/h mile/hour mile_per_hour",
    "kt": "kts kn knot knots",
    "mm": "kgm-2 kgm**-2 kgm^-2 kg/m2 kg/m**2 kilogram/meter**2 millimeter millimeters",
    "cm": "centimeter centimeters",
    "m": "meter meters metre metres",
    "in": "inch inches",
    "ft": "foot feet",
    "%": "percent",
    "dBZ": "db",
    "ug/m3": "µg/m3 μg/m3 µgm-3 μgm-3 ugm-3 ugm**-3 µg/m**3 microgram/meter**3",
}
_UNITS = {
    spelling: unit
    for unit, others in _SPELLINGS.items()
    for spelling in (unit.lower(), *others.lower().split())
}


def whole(values: Iterable[float], convert: Callable[[float], float]) -> list[int]:
    """Convert values to another unit, and round them to whole numbers."""
    return [round(convert(value)) for value in values]


def make_custom_cmaps(name, colors, bounds=None, N: int | None = None):
    """Register a smooth color map, and one with N steps whose name ends with 2."""
    if N is None:
        N = len(colors)
    linear_cmap = mcolors.LinearSegmentedColormap.from_list(name, colors)
    segment_cmap = mcolors.LinearSegmentedColormap.from_list(name + "2", colors, N=N)

    # When data is NaN, set color to transparent
    linear_cmap = linear_cmap.with_extremes(bad=TRANSPARENT)
    segment_cmap = segment_cmap.with_extremes(bad=TRANSPARENT)

    for cm in [linear_cmap, segment_cmap]:
        mpl.colormaps.register(cmap=cm, force=True)
        mpl.colormaps.register(cmap=cm.reversed(), force=True)

    if bounds is not None:
        return (
            mcolors.Normalize(bounds.min(), bounds.max()),
            mcolors.BoundaryNorm(bounds, linear_cmap.N),
        )


class FittingTicks(FixedLocator):
    """Ticks at the steps of a scale: all, or every 2nd, 3rd... if there is no room."""

    def tick_values(self, vmin: float, vmax: float) -> np.ndarray:
        """Return the ticks. Both limits are ignored."""
        locs = np.asarray(self.locs)
        every = math.ceil(len(locs) / self._room(locs))
        # Keep the value that is closest to zero.
        return locs[np.abs(locs).argmin() % every :: every]

    def _room(self, locs: np.ndarray) -> float:
        """Return how many labels fit next to each other."""
        if self.axis is None:
            return len(locs)
        # Matplotlib counts with labels that are 3 times as wide as the font size,
        # and 2 times as high. Most are smaller here.
        if self.axis.axis_name == "x":
            widest = max(len(f"{loc:g}") for loc in locs)
            return max(self.axis.get_tick_space() * 3 / (0.6 * widest + 0.7), 1)
        return max(self.axis.get_tick_space() * 2 / 1.3, 1)


class _Stretch:
    """
    Give each step of a scale the same share of a smooth color map.

    Without this, the steps of rain up to 25 mm would share 2 % of the colors. These
    are methods of a class, and not small functions, so that a norm can be pickled.
    """

    def __init__(self, bounds: np.ndarray) -> None:
        self.bounds = bounds
        self.shares = np.linspace(0, 1, len(bounds))

    def forward(self, values: Any) -> np.ndarray:
        return self._interpolate(values, self.bounds, self.shares)

    def inverse(self, shares: Any) -> np.ndarray:
        return self._interpolate(shares, self.shares, self.bounds)

    @staticmethod
    def _interpolate(values: Any, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        values = np.ma.filled(np.ma.asarray(values, dtype=float), np.nan)
        # Continue in a straight line on both sides, where np.interp would stop.
        below = y[0] + (values - x[0]) * (y[1] - y[0]) / (x[1] - x[0])
        above = y[-1] + (values - x[-1]) * (y[-1] - y[-2]) / (x[-1] - x[-2])
        inside = np.interp(values, x, y)
        return np.where(values < x[0], below, np.where(values > x[-1], above, inside))


class _ForUnit:
    """
    An attribute of a scale that depends on the unit.

    On an object, such as `NWSWindSpeed("kt").kwargs2`, it is made for the unit of
    that object. On the class, such as `NWSWindSpeed.kwargs2`, it is what it was
    before the scales had units.
    """

    def __init__(self, warns: bool = False) -> None:
        self.warns = warns

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name

    def __get__(self, scale: "ColorScale | None", owner: "type[ColorScale]") -> Any:
        if scale is not None:
            return getattr(scale, f"_{self.name}")()
        if self.warns and owner._outdated:
            warnings.warn(
                f"paint.{owner.__name__}.{self.name} still works, but {owner._outdated}. "
                f'paint.{owner.__name__}("{owner.unit}") has better steps, in '
                f"{' or '.join(owner.steps)}. Use it for the colorbar, too.",
                DeprecationWarning,
                stacklevel=2,
            )
        return owner._old[self.name]


class ColorScale:
    """
    Colors for one variable, and where they change.

    Parameters
    ----------
    unit : str, optional
        The unit of the data, such as "m/s", "kt" or "mph". The steps are round
        numbers in every unit. Names in files are understood too, so that
        `NWSTemperature(ds.t2m.units)` works. `steps` has the units of each scale.
    dark : bool, default False
        For a dark map. The first step is transparent if its white means "nothing",
        such as no rain, and black at the end of a scale is white. Most scales have
        neither, and stay the same.

    Attributes
    ----------
    kwargs2, cbar_kwargs2 : dict
        For a plot with one color for each step, and for its colorbar.
    kwargs, cbar_kwargs : dict
        The same with smooth colors, which agree with the steps.
    bounds : numpy.ndarray
        Where the colors change.

    Examples
    --------
    >>> wind = paint.NWSWindSpeed("kt")
    >>> art = ax.pcolormesh(lon, lat, speed, **wind.kwargs2)
    >>> wind.colorbar(art, orientation="horizontal")
    """

    name: ClassVar[str]
    """Name of the smooth color map in Matplotlib. The one with steps ends with 2."""
    variable: ClassVar[str]
    colors: np.ndarray
    steps: ClassVar[Mapping[str, Iterable[float]]]
    """Where the colors change, for each unit. The first unit is the original one."""
    unit: str
    """The unit: a key of `steps`."""
    units: str
    """The unit as it is written on the colorbar."""
    bounds: np.ndarray

    cmap = _ForUnit()
    cmap2 = _ForUnit()
    norm = _ForUnit(warns=True)
    norm2 = _ForUnit(warns=True)
    kwargs = _ForUnit(warns=True)
    kwargs2 = _ForUnit(warns=True)
    cbar_kwargs = _ForUnit()
    cbar_kwargs2 = _ForUnit()

    _extend: ClassVar[str] = "neither"
    """The ends of the scale that values can pass: neither, min, max or both."""
    _hide_below: ClassVar[bool] = False
    """Whether values below the first step are left out, such as places without ice."""
    _dark: ClassVar[Mapping[int, str]] = {}
    """Other colors for a dark map, by their place in `colors`."""

    # For the attributes of the class, which stay as they were.
    _outdated: ClassVar[str] = ""
    """What is wrong with the steps of the class, if they should not be used."""
    _old_spacing: ClassVar[str] = "proportional"
    _old_ticks: ClassVar[slice] = slice(None)
    _old: ClassVar[dict[str, Any]]

    def __init_subclass__(cls) -> None:
        """Register the color maps, and make the attributes of the class."""
        super().__init_subclass__()
        norm, norm2 = make_custom_cmaps(cls.name, cls.colors, cls.bounds)
        cmap, cmap2 = plt.get_cmap(cls.name), plt.get_cmap(cls.name + "2")
        bar = {"label": f"{cls.variable} ({cls.units})"}
        ticks = cls.bounds[cls._old_ticks]
        cls._old = {
            "cmap": cmap,
            "cmap2": cmap2,
            "norm": norm,
            "norm2": norm2,
            "kwargs": {"cmap": cmap, "norm": norm},
            "kwargs2": {"cmap": cmap, "norm": norm2},
            "cbar_kwargs": bar,
            "cbar_kwargs2": bar | {"spacing": cls._old_spacing, "ticks": ticks},
        }

    def __init__(self, unit: str | None = None, *, dark: bool = False) -> None:
        if unit is not None:
            self.unit = self._find(unit)
        self.units = LABELS.get(self.unit, self.unit)
        self.bounds = np.array(self.steps[self.unit], dtype=float)
        self.dark = dark
        if dark and self._dark:
            colors = [str(color) for color in type(self).colors]
            for place, color in self._dark.items():
                colors[place] = color
            self.colors = np.array(colors)

    @classmethod
    def _find(cls, unit: str) -> str:
        spelling = "".join(str(unit).lower().split())
        found = _UNITS.get(spelling, spelling)
        if found not in cls.steps:
            known = ", ".join(f'"{name}"' for name in cls.steps)
            raise ValueError(
                f"{cls.__name__} has no steps for the unit {str(unit)!r}. "
                f"Convert your data to one of these: {known}."
            )
        return found

    def __repr__(self) -> str:
        """Return the code that makes this object."""
        dark = ", dark=True" if self.dark else ""
        return f'{type(self).__name__}("{self.unit}"{dark})'

    def _extremes(self, cmap: mcolors.Colormap) -> mcolors.Colormap:
        under = TRANSPARENT if self._hide_below else self.colors[0]
        return cmap.with_extremes(bad=TRANSPARENT, under=under, over=self.colors[-1])

    def _cmap(self) -> mcolors.Colormap:
        # Each color is in the middle of its step.
        middles = (np.arange(len(self.colors)) + 0.5) / len(self.colors)
        places = [0, *middles, 1]
        colors = [self.colors[0], *self.colors, self.colors[-1]]
        return self._extremes(
            mcolors.LinearSegmentedColormap.from_list(
                self.name, list(zip(places, colors)), N=512
            )
        )

    def _cmap2(self) -> mcolors.Colormap:
        return self._extremes(mcolors.ListedColormap(self.colors, self.name + "2"))

    def _norm(self) -> mcolors.Normalize:
        stretch = _Stretch(self.bounds)
        return mcolors.FuncNorm(
            (stretch.forward, stretch.inverse), self.bounds[0], self.bounds[-1]
        )

    def _norm2(self) -> mcolors.BoundaryNorm:
        return mcolors.BoundaryNorm(self.bounds, len(self.colors))

    def _kwargs(self) -> dict[str, Any]:
        return {"cmap": self.cmap, "norm": self.norm}

    def _kwargs2(self) -> dict[str, Any]:
        return {"cmap": self.cmap2, "norm": self.norm2}

    def _cbar_kwargs(self) -> dict[str, Any]:
        return {
            "label": f"{self.variable} ({self.units})",
            # A new one each time, as it belongs to one colorbar.
            "ticks": FittingTicks(self.bounds.tolist()),
            "format": "%g",
            "extend": self._extend,
        }

    def _cbar_kwargs2(self) -> dict[str, Any]:
        # Boxes of one size leave room for the labels of small steps.
        return self._cbar_kwargs() | {"spacing": "uniform"}

    def colorbar(self, mappable: Any, **kwargs: Any) -> Any:
        """
        Add a colorbar that fits this scale, and return it.

        Parameters
        ----------
        mappable
            What the plot returned, such as the result of `ax.pcolormesh()`.
        **kwargs
            Options of `matplotlib.figure.Figure.colorbar`, such as `ax`,
            `orientation` or `label`.
        """
        steps = isinstance(mappable.norm, mcolors.BoundaryNorm)
        options = self.cbar_kwargs2 if steps else self.cbar_kwargs
        if isinstance(mappable, ContourSet):
            del options["extend"]  # The contours know which ends are filled.
        figure = mappable.get_figure(root=False)
        colorbar = figure.colorbar(mappable, **options | kwargs)
        if self.dark:
            # A transparent step looks like the background, and not white.
            colorbar.ax.patch.set_visible(False)
        return colorbar
