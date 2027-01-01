"""
Units and colors that suit each variable.

``H.plot()`` and the VS Code extension both use this. It imports Matplotlib, so the
other modules import it when somebody makes a map.
"""

from __future__ import annotations

import functools
import re
from ast import literal_eval
from dataclasses import dataclass, field, replace
from importlib.util import find_spec
from pathlib import Path
from typing import Any

import matplotlib as mpl
import numpy as np
from matplotlib.colors import ListedColormap

from herbie import paint
from herbie.v2._layers import Layer

# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

UNITS: dict[str, dict[str, tuple[float, float]]] = {
    "temperature": {"°C": (1, 0), "°F": (1.8, 32), "K": (1, 273.15)},
    "speed": {
        "m s-1": (1, 0),
        "kt": (3.6 / 1.852, 0),
        "mph": (3.6 / 1.609344, 0),
        "km h-1": (3.6, 0),
    },
    "water": {"mm": (1, 0), "in": (1 / 25.4, 0)},
    "rate": {"mm h-1": (1, 0), "in h-1": (1 / 25.4, 0)},
    "snow": {"cm": (1, 0), "in": (1 / 2.54, 0), "m": (0.01, 0)},
    "height": {"m": (1, 0), "ft": (1 / 0.3048, 0)},
    "geopotential": {"gpm": (1, 0), "dam": (0.1, 0), "ft": (1 / 0.3048, 0)},
    "visibility": {"km": (1, 0), "mi": (1 / 1.609344, 0)},
    "pressure": {"hPa": (1, 0), "inHg": (1 / 33.8639, 0)},
}
"""Units for each kind of quantity, as factor and offset from the first one."""


def measure(one: Layer, about: str, units: str) -> tuple[Layer, str]:
    """
    Return the field in the first unit of its kind, and the kind.

    *about* is the readable name, and *units* are those in the inventory. The
    kind is empty if there is nothing to choose.
    """

    def to(units: str, factor: float = 1, offset: float = 0) -> Layer:
        values = one.values
        if (factor, offset) != (1, 0):
            values = (values * factor + offset).astype("float32")
        return replace(one, values=values, units=units)

    # ecCodes gives a number or the name of a table if it does not know the units.
    if one.units.isdigit() or one.units in ("", "~", "unknown"):
        one = replace(one, units=units)
    match one.units:
        case "K" if about == "humidex":
            return to("°C"), "temperature"  # Labeled K, but the values are in °C.
        # A difference or a spread is not a temperature.
        case "K" if 150 < float(np.ma.filled(one.values.mean(), np.nan)) < 350:
            return to("°C", offset=-273.15), "temperature"
        case "m s-1":
            return one, "speed"
        case "kg m-2" if WATER.search(about):
            return to("mm"), "water"
        case "m of water equivalent" | "m of water":
            return to("mm", 1000), "water"
        case "m" if re.search("precipitation", about):
            return to("mm", 1000), "water"
        case "kg m-2 s-1" if WATER.search(about):
            return to("mm h-1", 3600), "rate"
        case "m" if re.search("snow ?(depth|fall)", about):
            return to("cm", 100), "snow"
        case "m" if "visibility" in about:
            return to("km", 0.001), "visibility"
        case "m":
            return one, "height"
        case "gpm":
            return one, "geopotential"
        case "Pa":
            return to("hPa", 0.01), "pressure"
        case "(0 - 1)" | "0-1" | "Proportion" if "cloud" in about:
            return to("%", 100), ""
        case "kg m-3" | "concentration" if MATTER.search(about):
            return to("µg m-3", 1e9), ""
        case "(10-6 g) m-3":
            return to("µg m-3"), ""
        case "dB":
            return to("dBZ"), ""
    return one, ""


WATER = re.compile("precipita|rain|snow|hail|ice pellets|ice accumulation")


MATTER = re.compile("mass density|particulate")


def pretty(units: str) -> str:
    """Write units as people do, such as m s$^{-1}$, for Matplotlib."""
    return re.sub(r"-(\d)", r"$^{-\1}$", units)


# ---------------------------------------------------------------------------
# Colors
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Paint:
    """A color map of Herbie Paint."""

    label: str
    bounds: dict[str, list[float]] = field(default_factory=dict)
    """Where the colors change, for each unit."""
    names: list[str] = field(default_factory=list)
    """What the numbers mean, if they are only numbers of categories."""
    hidden: str | None = None
    """Color of places without a value, such as the sea around terrain."""

    @property
    def smooth(self) -> bool:
        """
        Return False if the steps are uneven, so that they have to be shown.

        Even steps in °F are not quite even in °C, where they are rounded.
        """
        return not self.names and (
            not self.bounds
            or any(
                np.allclose(np.diff(b), b[1] - b[0], rtol=0.001)
                for b in self.bounds.values()
            )
        )


SATELLITE = ("ir_rgbv", "ir_drgb", "ir_tv1", "WVCIMSS", "wv_tpc")
"""
Color maps of MetPy for infrared and water vapor images, which begin with what is warm.

Not `ir_bd` and `ir_tpc`: their steps belong to temperatures that MetPy does not tell.
"""


WATER_VAPOR = re.compile(r"SBT1[12]3|SBTA(GR|\d\d)0?(8|9|10)")
"""The channels of GOES near 6 to 7 µm, which see the vapor and not the ground."""


SCALES: list[tuple[type[paint.ColorScale], str]] = [
    (paint.NWSTemperature, "°C"),
    (paint.NWSDewPointTemperature, "°C"),
    (paint.NWSWindChill, "°C"),
    (paint.NWSHeatIndex, "°C"),
    (paint.NWSRelativeHumidity, "%"),
    (paint.NWSWindSpeed, "m s-1"),
    (paint.NWSCloudCover, "%"),
    (paint.NWSPrecipitation, "mm"),
    (paint.NWSPrecipitationSnow, "snow"),
    (paint.NWSPrecipitationIce, "mm"),
    (paint.NWSProbabilityOfPrecipitation, "%"),
    (paint.NWSProbabilityOfPrecipitationSnow, "%"),
    (paint.NWSProbabilityOfPrecipitationIce, "%"),
    (paint.NCARProbability, "%"),
    (paint.NWSWaveHeight, "m"),
    (paint.RadarReflectivity, "dBZ"),
    (paint.AQIPm25, "µg m-3"),
    (paint.AQIOzone, "ppb"),
]
"""The scales of Herbie Paint with steps, and the first of their units."""


def _paints() -> dict[str, Paint]:
    """
    Collect the color maps of Herbie Paint, and where their colors change.

    The National Weather Service made most of them for American units. Herbie Paint
    has steps for other units too, which are close to those and short numbers.
    """
    # How Herbie Paint names the units. All units of a kind in `UNITS` are needed.
    in_units = {
        "°C": {"°C": "C", "°F": "F", "K": "K"},
        "m s-1": {"m s-1": "m/s", "kt": "kt", "mph": "mph", "km h-1": "km/h"},
        "mm": {"mm": "mm", "in": "in"},
        "snow": {"cm": "cm", "in": "in", "m": "m"},
        "m": {"m": "m", "ft": "ft"},
        "µg m-3": {"µg m-3": "ug/m3"},
    }
    result = {}
    for kind, base in SCALES:
        bounds = {
            unit: [float(f"{step:.6g}") for step in kind.steps[known]]
            for unit, known in in_units.get(base, {base: base}).items()
        }
        result[kind.name] = Paint(kind.variable, bounds)
    for kind, label in (
        (paint.MODIS21, "Land use"),
        (paint.USGS24, "Land use, USGS"),
        (paint.SOIL16, "Soil type"),
    ):
        names = [item["label"] for item in kind.landuse.values()]
        steps = [float(n) for n in range(1, len(names) + 2)]
        result[kind.name] = Paint(label, {kind.name: steps}, names)
    for kind, label in (
        (paint.LandGreen, "Terrain"),
        (paint.LandTan, "Terrain"),
        (paint.LandBrown, "Terrain"),
        (paint.Water, "Water"),
        (paint.RadarRadialVelocity, "Radial velocity"),
        (paint.HerbieWhite, "Diverging"),
        (paint.HerbieTan, "Diverging"),
        (paint.HerbieBlack, "Diverging"),
    ):
        sea = "#97b6e1" if kind.name.startswith("land.") else None
        result[kind.name] = Paint(label, hidden=sea)
    return result


PAINTS = _paints()
"""The color maps of Herbie Paint by name."""


def color_map(name: str) -> Any:
    """Return a color map of Herbie Paint, Crameri, MetPy or Matplotlib."""
    from cmcrameri import cm

    plain = name.removesuffix("_r")
    if name in cm.cmaps:
        return cm.cmaps[name]
    found = _satellite(plain) if plain in SATELLITE else mpl.colormaps[plain]
    return found if plain == name else found.reversed()


@functools.cache
def _satellite(name: str) -> ListedColormap:
    """Read a color map of MetPy from its file, as MetPy itself takes seconds to load."""
    metpy = find_spec("metpy")
    if metpy is None or not metpy.submodule_search_locations:
        raise ImportError(
            f"The colors {name} need MetPy. Install it with: pip install metpy"
        )
    file = Path(
        metpy.submodule_search_locations[0], "plots", "colortable_files", f"{name}.tbl"
    )
    lines = file.read_text("utf-8").splitlines()
    colors = [literal_eval(line) for line in lines if line.startswith(("(", '"', "'"))]
    return ListedColormap(colors, name)


# ---------------------------------------------------------------------------
# Styles
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Style:
    """How to color a field."""

    cmap: str = "batlow"
    centered: bool = False
    hide_below: float | None = None
    limits: tuple[float, float] | None = None
    others: tuple[str, ...] = ()
    """Other color maps that suit the field."""
    kind: str = ""
    """Kind of quantity, which is a key of UNITS, or empty."""
    difference: bool = False
    """Whether it is a change, so that 1 °C is 1.8 °F and not 33.8 °F."""

    @property
    def shows_land(self) -> bool:
        """Whether land is gray where the values are too low to show."""
        # What a map of terrain or soil leaves out is water.
        return self.hide_below is not None and self.cmap not in ("land.green", "soil16")

    def in_units(self, factor: float, offset: float) -> Style:
        """Return the same style for a field in other units."""

        def convert(value: float) -> float:
            return value * factor + offset

        return replace(
            self,
            hide_below=None if self.hide_below is None else convert(self.hide_below),
            limits=self.limits and (convert(self.limits[0]), convert(self.limits[1])),
        )


def style(variable: str, about: str, units: str, level: str, extra: str) -> Style:
    """
    Choose colors that suit the variable, from Herbie Paint if it has them.

    *about* is the readable name in small letters.
    """
    if "prob" in extra or extra.startswith(("<", ">")) or "probability" in about:
        ice = re.search("freezing|ice", about)
        kind = "_ice" if ice else "_snow" if "snow" in about else ""
        wet = kind or "precipitation" in about
        return Style(f"nws.pop{kind}" if wet else "ncar.probability", limits=(0, 100))
    if re.search("vegetation type|land use", about):
        return Style("modis21")
    if about == "soil type":
        return Style("soil16", hide_below=1)
    if "direction" in about and units.lower().startswith(("°", "deg")):
        return Style("romaO", limits=(0, 360))
    if units == "°C":
        if re.search("dew ?point", about):
            return Style("nws.dpt")
        if "wind chill" in about:
            return Style("nws.wind_chill")
        if re.search("heat index|apparent|humidex", about):
            return Style("nws.heat_index")
        if "brightness temperature" in about:
            # Cold cloud tops stand out. The limits stay, so that all times look alike.
            if WATER_VAPOR.fullmatch(variable):
                return Style("WVCIMSS_r", limits=(-78, -8))
            return Style("ir_rgbv_r", limits=(-90, 40))
        if re.search("potential|brightness", about):
            return Style("roma_r")
        return Style("nws.tmp")
    if units == "dBZ":
        return Style("radar.reflectivity", hide_below=5, limits=(5, 70))
    if re.search(
        "[uv]-component|eastward|northward|zonal|meridional|vertical velocity|vorticity"
        "|divergence",
        about,
    ) or variable.upper() in ("DZDT", "VVEL", "U", "V", "W", "VO", "D"):
        return Style("vik", centered=True)
    if units == "m s-1" and re.search("wind|gust", about):
        return Style("nws.wind")
    if units == "mm" and re.search("freezing rain|ice accumulation", about):
        return Style("nws.pcp_ice", hide_below=0.25)
    if units == "cm" and "snow" in about:
        return Style("nws.pcp_snow", hide_below=1e-6)
    if "precipitable" in about or variable.lower() == "tcwv":
        return Style("davos_r")
    # The colors for precipitation are not meant for snow, nor for rates.
    if units == "mm" and not re.search("snow|pellets|frozen", about):
        return Style("nws.pcp", hide_below=1e-6)
    if units in ("mm", "mm h-1"):
        # Not one that starts with white, which looks like water next to gray land.
        return Style("imola_r", hide_below=0.1)
    if units == "%":
        if "cloud cover" in about:
            return Style("nws.cloud", limits=(0, 100))
        if about.startswith("relative humidity"):
            return Style("nws.rh", limits=(0, 100))
        return Style("davos_r", limits=(0, 100))
    if units == "m" and re.search("wave|swell", about):
        return Style("nws.wave")
    if about == "geopotential height" and level == "surface":
        return Style("land.green", hide_below=0.5)
    if units == "µg m-3":
        return Style("aqi.pm25", hide_below=1)  # Clean air stays white.
    if units.startswith("ppb") and "ozone" in about:
        return Style("aqi.ozone")
    return Style()


# Made for reflectivity, and readable for people who are color-blind.
RADAR = ("ChaseSpectral", "HomeyerRainbow")

_TEMPERATURE = ("cmo.thermal", "roma_r", "batlow", "cividis")
_PROBABILITY = ("cmo.amp", "davos_r", "viridis")
_PARTICLES = ("cmo.matter", "lajolla_r", "batlow")
SUGGESTED = {
    "nws.tmp": _TEMPERATURE,
    "nws.wind_chill": _TEMPERATURE,
    "nws.heat_index": _TEMPERATURE,
    "nws.dpt": ("cmo.haline", "bamako_r", "roma_r"),
    "nws.rh": ("davos_r", "cmo.haline_r", "bamako_r"),
    "nws.wind": ("cmo.speed", "devon_r", "lapaz_r", "viridis"),
    "nws.cloud": ("grayC_r", "oslo", "cmo.gray"),
    "nws.pcp": ("cmo.rain", "oslo_r", "davos_r"),
    "nws.pcp_snow": ("oslo_r", "cmo.ice_r", "devon_r"),
    "nws.pcp_ice": ("cmo.ice_r", "cmo.matter", "lapaz_r"),
    "nws.pop": _PROBABILITY,
    "nws.pop_snow": _PROBABILITY,
    "nws.pop_ice": _PROBABILITY,
    "ncar.probability": _PROBABILITY,
    "nws.wave": ("cmo.deep", "cmo.amp", "batlow"),
    "radar.reflectivity": (*RADAR, "hawaii_r", "batlow"),
    "aqi.pm25": _PARTICLES,
    "aqi.ozone": _PARTICLES,
    "land.green": ("grayC_r", "bamako", "cmo.turbid"),
    "romaO": ("cmo.phase", "vikO"),
    "vik": ("cmo.balance", "cmo.curl", "roma_r", "broc"),
    "ir_rgbv_r": ("ir_tv1_r", "ir_drgb_r", "WVCIMSS_r", "grayC", "roma_r"),
    "WVCIMSS_r": ("wv_tpc_r", "grayC", "roma_r"),
    "imola_r": ("cmo.rain", "oslo_r", "davos_r"),
    "davos_r": ("cmo.dense", "oslo_r"),
}
"""Scientific color maps that suit the same fields as the usual one."""


# For fields that are mostly outside of what a color map of Herbie Paint shows,
# such as the temperature of the stratosphere.
INSTEAD = {
    "nws.tmp": "roma_r",
    "nws.dpt": "roma_r",
    "nws.wind": "devon_r",
    "aqi.pm25": "batlow",
}


def prepare(
    one: Layer, about: dict[str, str], units: dict[str, str] | None = None
) -> tuple[Layer, Style]:
    """
    Return the field in the units to show, and its style.

    *about* is the field in the inventory, and *units* has the unit that the user
    has chosen for each kind of quantity.
    """
    name = about.get("name", "")
    if "derived" in about or not name:
        name = about["variable"]
    name, extra = name.lower(), about.get("extra", "")
    if "prob" in extra or extra.startswith(("<", ">")):
        one, kind = replace(one, units="%"), ""  # The files name the variable's.
    else:
        one, kind = measure(one, name, about.get("units", ""))
    look = style(about["variable"], name, one.units, about.get("level", ""), extra)
    look = replace(look, others=SUGGESTED.get(look.cmap, ("viridis", "cividis")))
    painted = PAINTS.get(look.cmap)
    if painted and painted.names:
        look = replace(look, others=())
        # Some models have averages of the numbers on the edges of areas.
        one = replace(one, values=np.ma.round(one.values), units=look.cmap)
    elif painted and look.cmap in INSTEAD and one.units in painted.bounds:
        bounds = painted.bounds[one.units]
        middle = float(np.ma.median(one.values[::4, ::4]))
        if not bounds[0] <= middle <= bounds[-1]:
            look = replace(look, cmap=INSTEAD[look.cmap])
    return in_chosen_units(one, look, kind, units)


def in_chosen_units(
    one: Layer, look: Style, kind: str, units: dict[str, str] | None
) -> tuple[Layer, Style]:
    """Change a field and its style to the unit that the user has chosen."""
    look = replace(look, kind=kind)
    wanted = (units or {}).get(kind)
    if wanted in UNITS.get(kind, {}) and wanted != one.units:
        factor, offset = UNITS[kind][wanted]
        values = (one.values * factor + offset).astype("float32")
        one = replace(one, values=values, units=wanted)
        look = look.in_units(factor, offset)
    look = replace(look, hide_below=least(look.cmap).get(one.units, look.hide_below))
    return one, look


def least(cmap: str) -> dict[str, float]:
    """Return the least precipitation that is shown, for each unit."""
    if cmap not in ("nws.pcp", "nws.pcp_snow"):
        return {}
    # The first color is white, for less than what can be measured.
    return {units: bounds[1] for units, bounds in PAINTS[cmap].bounds.items()}


def limits(values: np.ma.MaskedArray, look: Style) -> tuple[float, float]:
    """Return the values for the first and the last color."""
    if look.limits:
        return look.limits
    step = max(1, int((values.size / 1e6) ** 0.5))
    values = values[::step, ::step]
    if look.hide_below is not None:
        values = np.ma.masked_less(values, look.hide_below)
    shown = values.compressed()
    if shown.size == 0:
        return 0.0, 1.0
    low, high = (float(value) for value in np.percentile(shown, [0.5, 99.5]))
    if look.centered:
        high = max(abs(low), abs(high))
        low = -high
    return (low, high) if low < high else (low - 0.5, high + 0.5)
