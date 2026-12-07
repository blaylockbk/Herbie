"""
Register custom color maps.

Custom color maps for standard meteorological variables with the necessary
bounds, ticks, and labels for building the colorbar.

National Weather Service standard color maps:

- Source: Joseph Moore <joseph.moore@noaa.gov>
- Document: references/NWS Standard Color Curve Summary.pdf
  (April 2018 DRAFT / work-in-progress; not official NWS policy)

Notes on the NWS classes
------------------------
- ``bounds`` are expressed in the class's ``units`` (°C, m/s, mm, m, %), and
  are converted from the NWS native units (°F, mph, in, ft) with *exact*
  conversion factors.
- ``native_bounds`` / ``native_units`` hold the original NWS values. Use
  ``Class.native_kwargs()`` to plot data that is already in NWS native units.
- Bins the PDF defines as open-ended ("< -60", "> 120", "36+") are drawn as
  colorbar extensions (``extend``) rather than as finite-width bins.
- ``kwargs2`` / ``cbar_kwargs2`` give the segmented (discrete) colormap with
  *exactly* the RGB values from the PDF.
"""

try:
    import numpy as np
    import matplotlib as mpl
    import matplotlib.pyplot as plt
    import matplotlib.colors as mcolors
except ImportError:
    raise ImportError("herbie.paint requires matplotlib.")


# ======================================================================
# Exact unit conversions (NWS native units -> SI)
# ======================================================================
MPH_TO_MS = 0.44704  # miles per hour -> m/s (exact)
FT_TO_M = 0.3048  # feet -> m (exact)
IN_TO_MM = 25.4  # inches -> mm (exact)


def _f_to_c(f):
    """Convert degrees Fahrenheit to degrees Celsius (exact)."""
    return (np.asarray(f, dtype=float) - 32.0) * 5.0 / 9.0


# ======================================================================
# Helpers
# ======================================================================
_EXTEND_COUNT = {"neither": 0, "min": 1, "max": 1, "both": 2}


def make_custom_cmaps(
    name, colors, bounds: list = None, N: int = None, extend="neither", under=None
):
    """Register a continuous (``name``) and a segmented (``name + "2"``) colormap.

    Parameters
    ----------
    name : str
        Colormap name. The segmented version is registered as ``name + "2"``.
        Reversed versions (``name + "_r"``, ``name + "2_r"``) are also registered.
    colors : sequence of color
        One color per bin (plus one per extension for ``extend``).
    bounds : array-like, optional
        Bin edges. If given, returns ``(norm, norm2)`` where ``norm`` is a
        continuous ``Normalize`` and ``norm2`` is a ``BoundaryNorm`` that is
        paired with the segmented colormap (``name + "2"``).
    N : int, optional
        Number of colors in the segmented colormap (default: ``len(colors)``).
    extend : {"neither", "min", "max", "both"}
        Which ends of the colorbar are open-ended. The number of bins plus the
        number of extensions must equal the number of colors.
    under : color, optional
        Color for values below the lowest bound. By default matplotlib paints
        them with the lowest color; use ``"none"`` to leave them transparent.
    """
    if N is None:
        N = len(colors)

    if bounds is not None:
        bounds = np.asarray(bounds, dtype=float)
        n_bins = len(bounds) - 1 + _EXTEND_COUNT[extend]
        if n_bins != len(colors):
            raise ValueError(
                f"{name}: {len(bounds)} bounds with extend='{extend}' define "
                f"{n_bins} bins, but {len(colors)} colors were given."
            )

    linear_cmap = mcolors.LinearSegmentedColormap.from_list(name, colors)
    segment_cmap = mcolors.LinearSegmentedColormap.from_list(name + "2", colors, N=N)

    for cm in [linear_cmap, segment_cmap]:
        # When data is NaN, set color to transparent
        cm.set_bad("#ffffff00")
        if under is not None:
            cm.set_under(under)
        mpl.colormaps.register(cmap=cm, force=True)
        mpl.colormaps.register(cmap=cm.reversed(), force=True)

    if bounds is not None:
        return (
            mcolors.Normalize(bounds.min(), bounds.max()),
            # Pair with the *segmented* colormap so colors are exact.
            mcolors.BoundaryNorm(bounds, segment_cmap.N, extend=extend),
        )


def _cbar_kwargs(
    variable,
    units,
    bounds,
    extend="neither",
    spacing="proportional",
    step=1,
    fmt=None,
):
    """Return ``(cbar_kwargs, cbar_kwargs2)`` for continuous/segmented colorbars."""
    cbar_kwargs = dict(label=f"{variable} ({units})")
    if extend != "neither":
        cbar_kwargs["extend"] = extend
    if fmt is not None:
        cbar_kwargs["format"] = fmt
    cbar_kwargs2 = cbar_kwargs | dict(spacing=spacing, ticks=np.asarray(bounds)[::step])
    return cbar_kwargs, cbar_kwargs2


class _NWSColormap:
    """Shared behavior for the NWS colormap classes."""

    @classmethod
    def native_kwargs(cls, segmented=True):
        """Return ``(kwargs, cbar_kwargs)`` for data in the NWS native units.

        Use this when your data is already in the units the NWS color curves
        were designed in (°F, mph, inches, feet) and you want round-number
        colorbar ticks.

        >>> kw, cb = paint.NWSTemperature.native_kwargs()
        >>> art = ax.pcolormesh(lon, lat, t2m_degF, **kw, transform=pc)
        >>> plt.colorbar(art, **cb)
        """
        bounds = np.asarray(getattr(cls, "native_bounds", cls.bounds), dtype=float)
        units = getattr(cls, "native_units", cls.units)
        extend = getattr(cls, "extend", "neither")
        cbar, cbar2 = _cbar_kwargs(
            cls.variable,
            units,
            bounds,
            extend,
            getattr(cls, "spacing", "proportional"),
            getattr(cls, "tick_step", 1),
        )
        if segmented:
            kwargs = dict(
                cmap=cls.cmap2,
                norm=mcolors.BoundaryNorm(bounds, cls.cmap2.N, extend=extend),
            )
            return kwargs, cbar2
        kwargs = dict(cmap=cls.cmap, norm=mcolors.Normalize(bounds.min(), bounds.max()))
        return kwargs, cbar


# ======================================================================
# National Weather Service proposed standard color curves (2018)
# ======================================================================
# Temperature colors (38 bins: "< -60", 36 five-degree bins, "> 120").
_NWS_TMP_COLORS = [
    "#91003f",
    "#ce1256",
    "#e7298a",
    "#df65b0",
    "#ff73df",
    "#ffbee8",
    "#ffffff",
    "#dadaeb",
    "#bcbddc",
    "#9e9ac8",
    "#756bb1",
    "#54278f",
    "#0d007d",
    "#0d3d9c",
    "#0066c2",
    "#299eff",
    "#4ac7ff",
    "#73d7ff",
    "#adffff",
    "#30cfc2",
    "#009996",
    "#125757",
    "#066d2c",
    "#31a354",
    "#74c476",
    "#a1d99b",
    "#d3ffbe",
    "#ffffb3",
    "#ffeda0",
    "#fed176",
    "#feae2a",
    "#fd8d3c",
    "#fc4e2a",
    "#e31a1c",
    "#b10026",
    "#800026",
    "#590042",
    "#280028",
]

# Apparent temperature: temperature colors, except one gray for 40-75 F
# (seven 5-degree bins). The PDF's heat-index slide lists 80-85 F as
# (254,217,118), but says "same colors as Temperature", which is (254,209,118);
# we follow the latter.
_NWS_APPARENT_TEMP_COLORS = (
    _NWS_TMP_COLORS[:21] + ["#dcdcdc"] * 7 + _NWS_TMP_COLORS[28:]
)

# Temperature bin edges, deg F. The first and last bins are open-ended.
_NWS_TMP_BOUNDS_F = np.arange(-60, 121, 5)


class NWSTemperature(_NWSColormap):
    name = "nws.tmp"
    units = r"$\degree$C"
    variable = "Temperature"
    native_units = r"$\degree$F"
    colors = np.array(_NWS_TMP_COLORS)
    extend = "both"  # "< -60" and "> 120" are open-ended
    tick_step = 2
    native_bounds = _NWS_TMP_BOUNDS_F
    bounds = _f_to_c(native_bounds)
    norm, norm2 = make_custom_cmaps(name, colors, bounds, extend=extend)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, extend, step=tick_step, fmt="%.1f"
    )


class NWSWindChill(_NWSColormap):
    """National Weather Service Wind Chill colormap properties.

    Identical to NWSHeatIndex.
    """

    name = "nws.wind_chill"
    units = r"$\degree$C"
    variable = "Wind Chill"
    native_units = r"$\degree$F"
    colors = np.array(_NWS_APPARENT_TEMP_COLORS)
    extend = "both"
    tick_step = 2
    native_bounds = _NWS_TMP_BOUNDS_F
    bounds = _f_to_c(native_bounds)
    norm, norm2 = make_custom_cmaps(name, colors, bounds, extend=extend)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, extend, step=tick_step, fmt="%.1f"
    )


class NWSHeatIndex(_NWSColormap):
    """Identical to NWSWindChill."""

    name = "nws.heat_index"
    units = r"$\degree$C"
    variable = "Heat Index"
    native_units = r"$\degree$F"
    colors = np.array(_NWS_APPARENT_TEMP_COLORS)
    extend = "both"
    tick_step = 2
    native_bounds = _NWS_TMP_BOUNDS_F
    bounds = _f_to_c(native_bounds)
    norm, norm2 = make_custom_cmaps(name, colors, bounds, extend=extend)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, extend, step=tick_step, fmt="%.1f"
    )


class NWSDewPointTemperature(_NWSColormap):
    name = "nws.dpt"
    units = r"$\degree$C"
    variable = "Dew Point"
    native_units = r"$\degree$F"
    colors = np.array(
        [
            "#3b2204",
            "#543005",
            "#8c520a",
            "#bf812d",
            "#cca854",
            "#dfc27d",
            "#e6d9b5",
            "#d3ebe7",
            "#a9dbd3",
            "#72b8ad",
            "#318c85",
            "#01665f",
            "#003c30",
            "#002921",
        ]
    )
    extend = "both"  # "< 0" and "> 80" are open-ended
    # NWS bounds in deg F
    native_bounds = np.array([0, 10, 20, 30, 40, 45, 50, 55, 60, 65, 70, 75, 80])
    bounds = _f_to_c(native_bounds)
    norm, norm2 = make_custom_cmaps(name, colors, bounds, extend=extend)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, extend, fmt="%.1f"
    )


# Names used in the documentation table
NWSDewPoint = NWSDewPointTemperature


class NWSRelativeHumidity(_NWSColormap):
    name = "nws.rh"
    units = "%"
    variable = "Relative Humidity"
    colors = np.array(
        [
            "#910022",
            "#a61122",
            "#bd2e24",
            "#d44e33",
            "#e36d42",
            "#fa8f43",
            "#fcad58",
            "#fed884",
            "#fff2aa",
            "#e6f49d",
            "#bce378",
            "#71b55c",
            "#26914b",
            "#00572e",
        ]
    )
    # The PDF lists 14 bins (its summary table says 15).
    bounds = np.array([0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60, 70, 80, 90, 100])
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(variable, units, bounds)


class NWSWindSpeed(_NWSColormap):
    name = "nws.wind"
    units = r"m s$\mathregular{^{-1}}$"
    variable = "Wind Speed"
    native_units = "mph"
    colors = np.array(
        [
            "#103f78",
            "#225ea8",
            "#1d91c0",
            "#41b6c4",
            "#7fcdbb",
            "#b4d79e",
            "#dfff9e",
            "#ffffa6",
            "#ffe873",
            "#ffc400",
            "#ffaa00",
            "#ff5900",
            "#ff0000",
            "#a80000",
            "#6e0000",
            "#ffbee8",
            "#ff73df",
        ]
    )
    extend = "max"  # "> 140" is open-ended
    # NWS bounds in mph
    native_bounds = np.array(
        [0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80, 100, 120, 140],
        dtype=float,
    )
    bounds = native_bounds * MPH_TO_MS
    norm, norm2 = make_custom_cmaps(name, colors, bounds, extend=extend)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, extend, fmt="%.1f"
    )


class NWSCloudCover(_NWSColormap):
    name = "nws.cloud"
    units = "%"
    variable = "Cloud Cover"
    colors = np.array(
        [
            "#24a0f2",
            "#4eb0f2",
            "#80b7f8",
            "#a0c8ff",
            "#d2e1ff",
            "#e1e1e1",
            "#c9c9c9",
            "#a5a5a5",
            "#6e6e6e",
            "#505050",
        ]
    )
    bounds = np.linspace(0, 100, len(colors) + 1)
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(variable, units, bounds)


class NWSProbabilityOfPrecipitation(_NWSColormap):
    name = "nws.pop"
    units = "%"
    variable = "Probability of Precipitation"
    colors = np.array(
        [
            "#f5f5f5",
            "#e2f6da",
            "#d5f2ca",
            "#c0ebaf",
            "#98df7b",
            "#6fd349",
            "#43c634",
            "#23b70b",
            "#139e07",
            "#0b8403",
        ]
    )
    bounds = np.linspace(0, 100, len(colors) + 1)
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(variable, units, bounds)


class NWSProbabilityOfPrecipitationSnow(_NWSColormap):
    name = "nws.pop_snow"
    units = "%"
    variable = "Probability of Snow"
    colors = np.array(
        [
            "#f5f5f5",
            "#e3ebff",
            "#bdd6ff",
            "#94b8ff",
            "#66a3ff",
            "#3690ff",
            "#0a7afa",
            "#006bd6",
            "#004ead",
            "#002487",
        ]
    )
    bounds = np.linspace(0, 100, len(colors) + 1)
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(variable, units, bounds)


class NWSProbabilityOfPrecipitationIce(_NWSColormap):
    name = "nws.pop_ice"
    units = "%"
    variable = "Probability of Ice"
    colors = np.array(
        [
            "#f5f5f5",
            "#ffd9ed",
            "#ffaafa",
            "#ff83f9",
            "#ff57f7",
            "#ff37f5",
            "#e619f9",
            "#d500fd",
            "#a200ad",
            "#640087",
        ]
    )
    bounds = np.linspace(0, 100, len(colors) + 1)
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(variable, units, bounds)


# Names used in the documentation table
NWSProbabilityofPrecipitation = NWSProbabilityOfPrecipitation
NWSProbabilityofPrecipitationSnow = NWSProbabilityOfPrecipitationSnow
NWSProbabilityofPrecipitationIce = NWSProbabilityOfPrecipitationIce


class NWSPrecipitation(_NWSColormap):
    """National Weather Service precipitation amount colorbar properties.

    Also known as Quantitative Precipitation Forecast/Estimate (QPF/QPE).
    """

    name = "nws.pcp"
    units = "mm"
    variable = "Precipitation"
    native_units = "in"
    colors = np.array(
        [
            "#ffffff",
            "#c7e9c0",
            "#a1d99b",
            "#74c476",
            "#31a353",
            "#006d2c",
            "#fffa8a",
            "#ffcc4f",
            "#fe8d3c",
            "#fc4e2a",
            "#d61a1c",
            "#ad0026",
            "#700026",
            "#3b0030",
            "#4c0073",
            "#ffdbff",
        ]
    )
    spacing = "uniform"
    # NWS bounds in inches
    native_bounds = np.array(
        [0, 0.01, 0.1, 0.25, 0.5, 1, 1.5, 2, 3, 4, 6, 8, 10, 15, 20, 30, 50],
        dtype=float,
    )
    bounds = native_bounds * IN_TO_MM
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, spacing=spacing, fmt="%.1f"
    )


class NWSPrecipitationSnow(_NWSColormap):
    name = "nws.pcp_snow"
    units = "mm"
    variable = "Snow"
    native_units = "in"
    colors = np.array(
        [
            "#ffffff",
            "#bdd7e7",
            "#6baed6",
            "#3182bd",
            "#08519c",
            "#082694",
            "#ffff96",
            "#ffc400",
            "#ff8700",
            "#db1400",
            "#9e0000",
            "#690000",
            "#360000",
        ]
    )
    extend = "max"  # "36+" is open-ended
    spacing = "uniform"
    # NWS bounds in inches. The PDF's first bin is "0" (white); the 0.1 in
    # edge is the threshold used here to separate "none" from "< 1 in".
    native_bounds = np.array(
        [0, 0.1, 1, 2, 3, 4, 6, 8, 12, 18, 24, 30, 36], dtype=float
    )
    bounds = native_bounds * IN_TO_MM
    norm, norm2 = make_custom_cmaps(name, colors, bounds, extend=extend)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, extend, spacing, fmt="%.0f"
    )


class NWSPrecipitationIce(_NWSColormap):
    """Ice accumulation. Values below 0.01 in are left transparent."""

    name = "nws.pcp_ice"
    units = "mm"
    variable = "Ice"
    native_units = "in"
    colors = np.array(
        [
            "#f3ea3b",
            "#ffc000",
            "#ff0000",
            "#c00000",
            "#9966ff",
            "#720ac8",
            "#24055b",
        ]
    )
    extend = "max"  # "2.00+" is open-ended
    spacing = "uniform"
    # NWS bounds in inches
    native_bounds = np.array([0.01, 0.1, 0.25, 0.5, 0.75, 1.0, 2.0], dtype=float)
    bounds = native_bounds * IN_TO_MM
    # The PDF defines no color for zero ice; don't paint it yellow ("caution").
    norm, norm2 = make_custom_cmaps(name, colors, bounds, extend=extend, under="none")
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, extend, spacing, fmt="%.1f"
    )


class NWSWaveHeight(_NWSColormap):
    name = "nws.wave"
    units = "m"
    variable = "Wave Height"
    native_units = "ft"
    colors = np.array(
        [
            "#ebfdff",
            "#abedf5",
            "#78cdd6",
            "#4bb8c4",
            "#55b59f",
            "#86d483",
            "#b0e890",
            "#ddff99",
            "#fed976",
            "#feb24c",
            "#fd8d3c",
            "#fc4e2a",
            "#e31a1c",
            "#bd0026",
            "#800026",
            "#5c002f",
            "#330023",
        ]
    )
    extend = "max"  # "60+" is open-ended
    # NWS bounds in feet
    native_bounds = np.array(
        [0, 1, 2, 3, 4, 5, 7, 10, 12, 15, 20, 25, 30, 35, 40, 50, 60], dtype=float
    )
    bounds = native_bounds * FT_TO_M
    norm, norm2 = make_custom_cmaps(name, colors, bounds, extend=extend)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs, cbar_kwargs2 = _cbar_kwargs(
        variable, units, bounds, extend, fmt="%.1f"
    )


# ======================================================================
# NCAR
# ======================================================================
class NCARProbability:
    """Ensemble probability.

    Based on the NCAR Ensemble probability colorscale.
    https://www2.mmm.ucar.edu/projects/ncar_ensemble/legacy/
    """

    name = "ncar.probability"
    units = "%"
    variable = "Probability"
    colors = np.array(
        [
            "#ffffff",
            "#d7e3ee",
            "#b5caff",
            "#8fb3ff",
            "#7f97ff",
            "#abcf63",
            "#e8f59e",
            "#fffa14",
            "#ffd121",
            "#ffa30a",
            "#ff4c00",
        ]
    )
    bounds = np.linspace(0, 100, len(colors) + 1)
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs = dict(label=f"{variable} ({units})")
    cbar_kwargs2 = cbar_kwargs | dict(spacing="proportional", ticks=bounds)


# ======================================================================
# Air Quality Index
# ======================================================================
class AQIPm25:
    """Colormap for PM2.5 air quality index.

    Based on AirNow `Air Quality Index <https://www.airnow.gov/aqi/aqi-basics/>`_
    and `Utah Division of Air Quality AQI <https://air.utah.gov/currentconditions.php>`_.
    """

    name = "aqi.pm25"
    units = r"$\mu$g m$\mathregular{^{-3}}$"
    variable = "Particular Mater"
    colors = np.array(
        [
            "#00e400",  # Green   - Good
            "#ffff00",  # Yellow  - Moderate
            "#ff7e00",  # Orange  - Sensitive Groups
            "#ff0000",  # Red     - Unhealthy
            "#99004c",  # Purple  - Hazardous
            "#4c0026",  # Maroon  - Very Unhealthy
        ]
    )
    bounds = np.array([0, 12.1, 35.5, 55.5, 150.5, 250.5, 300])
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs = dict(label=f"{variable} ({units})")
    cbar_kwargs2 = cbar_kwargs | dict(spacing="proportional", ticks=bounds)


class AQIOzone:
    """Colormap for ozone air quality index.

    Based on AirNow `Air Quality Index <https://www.airnow.gov/aqi/aqi-basics/>`_
    and `Utah Division of Air Quality AQI <https://air.utah.gov/currentconditions.php>`_.
    """

    name = "aqi.ozone"
    units = "ppb"
    variable = "Ozone"
    colors = np.array(
        [
            "#00e400",  # Green   - Good
            "#ffff00",  # Yellow  - Moderate
            "#ff7e00",  # Orange  - Sensitive Groups
            "#ff0000",  # Red     - Unhealthy
            "#99004c",  # Purple  - Hazardous
            "#4c0026",  # Maroon  - Very Unhealthy
        ]
    )
    bounds = np.array([0, 55, 71, 86, 106, 201, 300])
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs = dict(label=f"{variable} ({units})")
    cbar_kwargs2 = cbar_kwargs | dict(spacing="proportional", ticks=bounds)


# ======================================================================
# Radar Colormaps
# ======================================================================
# I can't remember where I go these, but I didn't make them myself.
# Maybe I bsed these on PyArt?? I can't remember.


class RadarReflectivity:
    name = "radar.reflectivity"
    units = "dBZ"
    variable = "Reflectivity"
    colors = np.array(
        [
            "#00ecec",
            "#01b5f3",
            "#0021f6",
            "#00de20",
            "#00cb00",
            "#079300",
            "#fdf900",
            "#ebb700",
            "#fd9500",
            "#ff0400",
            "#d50000",
            "#c80021",
            "#ea11f4",
            "#6e3d90",
            "#000000",
        ]
    )
    bounds = np.linspace(0, 80, len(colors) + 1)
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs = dict(label=f"{variable} ({units})")
    cbar_kwargs2 = cbar_kwargs | dict(spacing="proportional", ticks=bounds)


class RadarRadialVelocity:
    name = "radar.velocity"
    units = r"m s$\mathregular{^{-1}}$"
    variable = "Radial Velocity"
    colors = np.array(
        [
            "#90009f",
            "#29b72d",
            "#00ed00",
            "#00cc00",
            "#00b100",
            "#008f00",
            "#0c740c",
            "#7d9177",
            "#947a77",
            "#810303",
            "#a10000",
            "#bc0000",
            "#dd0000",
            "#f30000",
            "#ff0000",
        ]
    )
    bounds = np.linspace(0, 80, len(colors) + 1)
    norm, norm2 = make_custom_cmaps(name, colors, bounds)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
    kwargs = dict(cmap=cmap, norm=norm)
    kwargs2 = dict(cmap=cmap2, norm=norm2)
    cbar_kwargs = dict(label=f"{variable} ({units})")
    cbar_kwargs2 = cbar_kwargs | dict(spacing="proportional", ticks=bounds)


# ======================================================================
# Terrain height and land cover
# ======================================================================


class LandTan:
    name = "land.tan"
    cmap = mcolors.LinearSegmentedColormap.from_list(
        name,
        [
            (0, "#f8b893"),
            (0.4, "#c0784f"),
            (0.6, "#97674c"),
            (0.85, "#6b3d22"),
            (1, "#dadada"),
        ],
    )
    cmap.set_bad("#97b6e1")
    plt.colormaps.register(cmap, force=True)


class LandBrown:
    name = "land.brown"
    cmap = mcolors.LinearSegmentedColormap.from_list(
        name,
        [
            (0, "#ffad7d"),
            (0.5, "#b46f46"),
            (1, "#6b3d22"),
        ],
    )
    cmap.set_bad("#97b6e1")
    plt.colormaps.register(cmap, force=True)


class LandGreen:
    name = "land.green"
    cmap = mcolors.LinearSegmentedColormap.from_list(
        name,
        [
            (0.0, "yellowgreen"),
            (0.03, "darkgreen"),
            (0.08, "forestgreen"),
            (0.45, "wheat"),
            (0.60, "tan"),
            (0.95, "sienna"),
            (1.00, "snow"),
        ],
    )
    cmap.set_bad("#97b6e1")
    plt.colormaps.register(cmap, force=True)


class Water:
    name = "water"
    cmap = mcolors.LinearSegmentedColormap.from_list(
        name,
        [
            (0.0, "mediumblue"),
            (0.8, "deepskyblue"),
            (1, "#97b6e1"),
        ],
    )
    plt.colormaps.register(cmap, force=True)
    plt.colormaps.register(cmap.reversed(), force=True)


class MODIS21:
    name = "modis21"
    landuse = {
        1: {"color": "#1a5e1a", "label": "Evergreen Needleleaf Forest"},
        2: {"color": "#2d7a3a", "label": "Evergreen Broadleaf Forest"},
        3: {"color": "#6aaa4e", "label": "Deciduous Needleleaf Forest"},
        4: {"color": "#8db85a", "label": "Deciduous Broadleaf Forest"},
        5: {"color": "#4e8c3a", "label": "Mixed Forests"},
        6: {"color": "#b5874a", "label": "Closed Shrublands"},
        7: {"color": "#cca96e", "label": "Open Shrublands"},
        8: {"color": "#c4b37a", "label": "Woody Savannas"},
        9: {"color": "#d9c46a", "label": "Savannas"},
        10: {"color": "#b8d48a", "label": "Grasslands"},
        11: {"color": "#5ba8a0", "label": "Permanent Wetlands"},
        12: {"color": "#e8d48a", "label": "Croplands"},
        13: {"color": "#c1553a", "label": "Urban and Built-Up"},
        14: {"color": "#d4c47a", "label": "Cropland/Natural Vegetation Mosaic"},
        15: {"color": "#e8e8e8", "label": "Snow and Ice"},
        16: {"color": "#c8b89a", "label": "Barren or Sparsely Vegetated"},
        17: {"color": "#4a7ab5", "label": "Water"},
        18: {"color": "#7a9e6e", "label": "Wooded Tundra"},
        19: {"color": "#a89e7a", "label": "Mixed Tundra"},
        20: {"color": "#c8bea8", "label": "Barren Tundra"},
        21: {"color": "#2362af", "label": "Lake"},
    }
    colors = np.array([v["color"] for k, v in landuse.items()])
    bounds = np.arange(1, len(landuse) + 2)  # 1..22 (22 edges, 21 bins)
    labels = np.array([f"{k}  " + v["label"] for k, v in landuse.items()])
    cmap = mcolors.LinearSegmentedColormap.from_list(name, colors, N=len(colors))
    norm = mcolors.BoundaryNorm(boundaries=bounds, ncolors=len(colors))
    plt.colormaps.register(cmap, force=True)
    cmap = plt.get_cmap(name)
    kwargs = dict(cmap=cmap, norm=norm)
    cbar_kwargs = dict(label="MODIS Landuse")
    cbar_kwargs2 = cbar_kwargs | dict(spacing="proportional", ticks=bounds)


class USGS24:
    """Colormap for 24-category USGS Landuse."""

    name = "usgs24"
    landuse = {
        1: {"color": "#c1553a", "label": "Urban and Built-up Land"},
        2: {"color": "#e8d48a", "label": "Dryland Cropland and Pasture"},
        3: {"color": "#eddc9f", "label": "Irrigated Cropland and Pasture"},
        4: {
            "color": "#d9c97f",
            "label": "Mixed Dryland/Irrigated Cropland and Pasture",
        },
        5: {"color": "#d4c47a", "label": "Cropland/Grassland Mosaic"},
        6: {"color": "#cdbb6c", "label": "Cropland/Woodland Mosaic"},
        7: {"color": "#b8d48a", "label": "Grassland"},
        8: {"color": "#cca96e", "label": "Shrubland"},
        9: {"color": "#e0cc7f", "label": "Mixed Shrubland/Grassland"},
        10: {"color": "#d9c46a", "label": "Savanna"},
        11: {"color": "#8db85a", "label": "Deciduous Broadleaf Forest"},
        12: {"color": "#6aaa4e", "label": "Deciduous Needleleaf Forest"},
        13: {"color": "#2d7a3a", "label": "Evergreen Broadleaf Forest"},
        14: {"color": "#1a5e1a", "label": "Evergreen Needleleaf Forest"},
        15: {"color": "#4e8c3a", "label": "Mixed Forests"},
        16: {"color": "#4a7ab5", "label": "Water Bodies"},
        17: {"color": "#5ba8a0", "label": "Herbaceous Wetlands"},
        18: {"color": "#6fb8af", "label": "Wooded Wetlands"},
        19: {"color": "#c8b89a", "label": "Barren or Sparsely Vegetated"},
        20: {"color": "#b5ab85", "label": "Herbaceous Tundra"},
        21: {"color": "#7a9e6e", "label": "Wooded Tundra"},
        22: {"color": "#9c9270", "label": "Mixed Tundra"},
        23: {"color": "#c8bea8", "label": "Barren Tundra"},
        24: {"color": "#e8e8e8", "label": "Snow and Ice"},
    }
    colors = np.array([v["color"] for k, v in landuse.items()])
    bounds = np.arange(1, len(landuse) + 2)  # 1..25 (25 edges, 24 bins)
    labels = np.array([f"{k}  " + v["label"] for k, v in landuse.items()])
    cmap = mcolors.LinearSegmentedColormap.from_list(name, colors, N=len(colors))
    norm = mcolors.BoundaryNorm(boundaries=bounds, ncolors=len(colors))
    plt.colormaps.register(cmap, force=True)
    cmap = plt.get_cmap(name)
    kwargs = dict(cmap=cmap, norm=norm)
    cbar_kwargs = dict(label="USGS Landuse")
    cbar_kwargs2 = cbar_kwargs | dict(spacing="proportional", ticks=bounds)


class SOIL16:
    """Colormap for 16-category Soil Dataset."""

    name = "soil16"
    landuse = {
        1: {"color": "#d4b483", "label": "Sand"},
        2: {"color": "#c8a46e", "label": "Loamy Sand"},
        3: {"color": "#b89458", "label": "Sandy Loam"},
        4: {"color": "#a07840", "label": "Silt Loam"},
        5: {"color": "#c8b89a", "label": "Silt"},
        6: {"color": "#8c6430", "label": "Loam"},
        7: {"color": "#7a5020", "label": "Sandy Clay Loam"},
        8: {"color": "#6e4818", "label": "Silty Clay Loam"},
        9: {"color": "#603c10", "label": "Clay Loam"},
        10: {"color": "#543008", "label": "Sandy Clay"},
        11: {"color": "#482800", "label": "Silty Clay"},
        12: {"color": "#3c2000", "label": "Clay"},
        13: {"color": "#5ba8a0", "label": "Organic Material"},
        14: {"color": "#4a7ab5", "label": "Water"},
        15: {"color": "#e8e8e8", "label": "Bedrock"},
        16: {"color": "#c8b89a", "label": "Other/Ice"},
    }
    colors = np.array([v["color"] for k, v in landuse.items()])
    bounds = np.arange(1, len(landuse) + 2)  # 1..17 (17 edges, 16 bins)
    labels = np.array([f"{k}  " + v["label"] for k, v in landuse.items()])
    cmap = mcolors.LinearSegmentedColormap.from_list(name, colors, N=len(colors))
    norm = mcolors.BoundaryNorm(boundaries=bounds, ncolors=len(colors))
    plt.colormaps.register(cmap, force=True)
    cmap = plt.get_cmap(name)
    kwargs = dict(cmap=cmap, norm=norm)
    cbar_kwargs = dict(label="Soil Categories")
    cbar_kwargs2 = cbar_kwargs | dict(spacing="proportional", ticks=bounds)


# ======================================================================
# Other
# ======================================================================

red = "#88211b"
blue = "#0c3576"
tan = "#f0ead2"
white = "#ffffff"
black = "#111111"


class HerbieWhite:
    name = "herbie.white"
    colors = [blue, white, red]
    make_custom_cmaps(name, colors, N=7)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")


class HerbieTan:
    name = "herbie.tan"
    colors = [blue, tan, red]
    make_custom_cmaps(name, colors, N=7)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")


class HerbieBlack:
    name = "herbie.black"
    colors = [blue, black, red]
    make_custom_cmaps(name, colors, N=7)
    cmap = plt.get_cmap(name)
    cmap2 = plt.get_cmap(name + "2")
