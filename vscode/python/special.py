"""
Specialized plots, which show where values cross thresholds that matter.

Each recipe names the fields it needs. It is offered for every file that has them,
so the same recipe works for regional and global models, and for ensembles.
"""

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from itertools import product
from typing import Any

import numpy as np

KNOTS = 3.6 / 1.852
MPH = 3.6 / 1.609344
FEET = 1 / 0.3048
MILE = 1609.344

Values = dict[str, Any]
"""The values of each input of a recipe, by the names in INPUTS."""

# ---------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------

_M2, _M10 = r"2 m above ground", r"10 m above ground"
_M80, _M100 = r"80 m above ground", r"100 m above ground"
_ANY, _GROUND, _500 = r".*", r"surface", r"500 (mb|hPa)"
_AT = r"{level} (mb|hPa)"
_ON_LEVELS = {
    "t": ("TMP", "t", "AirTemp", "temperature_on_pressure_levels"),
    "td": ("DPT",),
    "rh": ("RH", "r", "RelativeHumidity", "relative_humidity_on_pressure_levels"),
    "q": ("SPFH", "q"),
    "u": ("UGRD", "u", "WindU"),
    "v": ("VGRD", "v", "WindV"),
    "z": (
        *("HGT", "gh", "GeopotentialHeight"),
        "geopotential_height_on_pressure_levels",
    ),
}

INPUTS: dict[str, list[tuple[str, str]]] = {
    "t": [
        ("TMP", _M2),
        ("AirTemp", _M2),
        ("2t", _ANY),
        ("temperature_at_screen_level", _ANY),
    ],
    "td": [
        ("DPT", _M2),
        ("DewPoint", _M2),
        ("2d", _ANY),
        ("temperature_of_dew_point_at_screen_level", _ANY),
    ],
    "rh": [
        ("RH", _M2),
        ("RelativeHumidity", _M2),
        ("2r", _ANY),
        ("relative_humidity_at_screen_level", _ANY),
    ],
    "u": [("UGRD", _M10), ("WindU", _M10), ("10u", _ANY)],
    "v": [("VGRD", _M10), ("WindV", _M10), ("10v", _ANY)],
    "speed": [
        ("WIND", _M10),
        ("WindSpeed", _M10),
        ("10si", _ANY),
        ("wind_speed_at_10m", _ANY),
    ],
    "gust": [
        *(("GUST", _GROUND), ("GUST", _M10), ("WindGust", _M10)),
        *(("10fg", _ANY), ("i10fg", _ANY), ("wind_gust_at_10m", _ANY)),
    ],
    "u500": [("UGRD", _500), ("WindU", _500), ("u", _500)],
    "v500": [("VGRD", _500), ("WindV", _500), ("v", _500)],
    "p": [("PRES", _GROUND), ("sp", _ANY), ("pressure_at_surface", _ANY)],
    "visibility": [
        ("VIS", _GROUND),
        ("vis", _ANY),
        ("visibility_at_screen_level", _ANY),
    ],
    # NOAA gives this above sea level, but the NBM above the ground.
    "ceiling_msl": [("HGT", "cloud ceiling")],
    "ceiling": [("CEIL", "cloud ceiling")],
    "terrain": [("HGT", _GROUND)],
    "cape": [
        ("CAPE", _GROUND),
        ("mucape", _ANY),
        ("CAPE", "180-0 mb above ground"),
        ("cape", _GROUND),
        ("CAPE_surface", _ANY),
    ],
    "srh1": [("HLCY", "1000-0 m above ground")],
    "helicity": [("MXUPHL", "5000-2000 m above ground")],
    "water": [("PWAT", r"entire atmosphere.*"), ("tcwv", _ANY)],
    "freezing_level": [("HGT", "0C isotherm")],
    "u100": [("UGRD", _M100), ("WindU", _M100), ("100u", _ANY)],
    "v100": [("VGRD", _M100), ("WindV", _M100), ("100v", _ANY)],
    "u80": [("UGRD", _M80), ("WindU", _M80)],
    "v80": [("VGRD", _M80), ("WindV", _M80)],
    "speed80": [("WIND", _M80), ("WindSpeed", _M80)],
    "sun": [
        ("DSWRF", _GROUND),
        ("radiation_flux_in_shortwave_total_downward_at_surface", _ANY),
    ],
    "rain": [("CRAIN", _GROUND)],
    "snow": [("CSNOW", _GROUND)],
    "ice": [("CICEP", _GROUND)],
    "glaze": [("CFRZR", _GROUND)],
    "ptype": [("ptype", _ANY)],
    "rate": [("tprate", _ANY)],
    # At the pressure level of a plot, and at fixed ones.
    **{
        f"{name}l": [(variable, _AT) for variable in variables]
        for name, variables in _ON_LEVELS.items()
    },
    **{
        f"{name}{level}": [(variable, rf"{level} (mb|hPa)") for variable in variables]
        for name, variables in _ON_LEVELS.items()
        for level in (1000, 925, 850, 700, 500, 300)
        if f"{name}{level}" not in ("u500", "v500")
    },
}
"""Variable and level of each input, by the names of NCEP, ECMWF and Canada."""

LONG = {"helicity": "max", "gust": "max", "sun": "ave"}
"""Inputs that may be the highest value or the average of some hours."""

# What can stand in for an input; the first choice that the file has is used.
CHOICES: dict[str, list[tuple[str, ...]]] = {
    "wind": [("u", "v"), ("speed",)],
    "gusts": [("gust",), ("u", "v"), ("speed",)],
    "moisture": [("rh",), ("td",)],
    "moist_l": [("tdl",), ("rhl",), ("ql",)],
    "moist_850": [("td850",), ("rh850",), ("q850",)],
    "moist_700": [("td700",), ("rh700",), ("q700",)],
    # For the transport of vapor through all of the air. Not every file goes to 300 hPa.
    **{
        f"flow_{level}": [
            (f"q{level}", f"u{level}", f"v{level}"),
            (f"td{level}", f"u{level}", f"v{level}"),
            (f"rh{level}", f"t{level}", f"u{level}", f"v{level}"),
            *([()] if level == 300 else []),
        ]
        for level in (1000, 925, 850, 700, 500, 300)
    },
    # The height of the hub of a turbine is about 80 to 120 m.
    "hub": [("u100", "v100"), ("u80", "v80"), ("speed80",)],
    "ceiling": [("ceiling",), ("ceiling_msl", "terrain")],
    "type": [("rain", "snow", "ice", "glaze"), ("ptype", "rate"), ("ptype",)],
}


# ---------------------------------------------------------------------------
# Formulas
# ---------------------------------------------------------------------------


def celsius(a: Values) -> Any:
    """Return the temperature at 2 m."""
    return a["t"] - 273.15


def vapor(celsius: Any) -> Any:
    """Return the vapor pressure of saturated air, in hPa (Magnus formula)."""
    return 6.112 * np.exp(17.625 * celsius / (celsius + 243.04))


def humidity(a: Values) -> Any:
    """Return the relative humidity at 2 m, in percent."""
    if "rh" in a:
        return np.ma.clip(a["rh"], 0, 100)
    return np.ma.clip(100 * vapor(a["td"] - 273.15) / vapor(celsius(a)), 0, 100)


def wind(a: Values) -> Any:
    """Return the sustained wind at 10 m, in m/s."""
    return np.ma.hypot(a["u"], a["v"]) if "u" in a else a["speed"]


def gusts(a: Values) -> Any:
    """Return the gusts, or the wind if the file has no gusts."""
    return a["gust"] if "gust" in a else wind(a)


def shear(a: Values) -> Any:
    """Return the difference of the wind between 10 m and 500 mb, in m/s."""
    return np.ma.hypot(a["u500"] - a["u"], a["v500"] - a["v"])


def steps(values: Any, bounds: list[float]) -> Any:
    """Return 0 below the first bound, 1 from there, 2 from the second and so on."""
    found = np.digitize(np.ma.filled(values, np.nan), bounds).astype("float32")
    # Python sorts "not a number" above everything.
    return np.ma.masked_array(found, np.ma.getmaskarray(values))


def both(one: Any, other: Any, strong: Any) -> Any:
    """Return 1 where only *one* is true, 2 for only *other*, 3 for both, 4 for strong."""
    one, other = one.astype("float32"), other.astype("float32")
    return one + 2 * other + one * other * strong


def heat_index(a: Values) -> Any:
    """Return the heat index of the National Weather Service, in °F."""
    t, r = celsius(a) * 1.8 + 32, humidity(a)
    simple = (0.5 * (t + 61 + (t - 68) * 1.2 + r * 0.094) + t) / 2
    full = (
        -42.379 + 2.04901523 * t + 10.14333127 * r - 0.22475541 * t * r
        - 6.83783e-3 * t**2 - 5.481717e-2 * r**2 + 1.22874e-3 * t**2 * r
        + 8.5282e-4 * t * r**2 - 1.99e-6 * t**2 * r**2
    )  # fmt: skip
    dry = (13 - r) / 4 * np.ma.sqrt(np.ma.clip(17 - abs(t - 95), 0, None) / 17)
    full = full - np.ma.where((r < 13) & (t >= 80) & (t <= 112), dry, 0)
    humid = (r - 85) / 10 * (87 - t) / 5
    full = full + np.ma.where((r > 85) & (t >= 80) & (t <= 87), humid, 0)
    return np.ma.where(simple >= 80, full, simple)


def wind_chill(a: Values) -> Any:
    """Return the wind chill in °C; it is the temperature if it is mild or calm."""
    t, speed = celsius(a), wind(a) * 3.6
    power = np.ma.power(np.ma.clip(speed, 0.001, None), 0.16)
    chill = 13.12 + 0.6215 * t - 11.37 * power + 0.3965 * t * power
    return np.ma.where((t <= 10) & (speed > 4.8), chill, t)


def wet_bulb(a: Values) -> Any:
    """Return the wet-bulb temperature in °C, by the formula of Stull (2011)."""
    t, r = celsius(a), np.ma.clip(humidity(a), 5, 99)
    return (
        t * np.ma.arctan(0.151977 * np.ma.sqrt(r + 8.313659))
        + np.ma.arctan(t + r)
        - np.ma.arctan(r - 1.676331)
        + 0.00391838 * np.ma.power(r, 1.5) * np.ma.arctan(0.023101 * r)
        - 4.686035
    )


def fosberg(a: Values) -> Any:
    """Return the Fosberg fire weather index."""
    t, h, speed = celsius(a) * 1.8 + 32, humidity(a), wind(a) * MPH
    moisture = np.ma.where(
        h < 10,
        0.03229 + 0.281073 * h - 0.000578 * h * t,
        np.ma.where(
            h <= 50,
            2.22749 + 0.160107 * h - 0.01478 * t,
            21.0606 + 0.005565 * h**2 - 0.00035 * h * t - 0.483199 * h,
        ),
    )
    m = np.ma.clip(moisture, 0, 30) / 30
    damping = 1 - 2 * m + 1.5 * m**2 - 0.5 * m**3
    return np.ma.clip(damping * np.ma.sqrt(1 + speed**2) / 0.3002, 0, 100)


def density_altitude(a: Values) -> Any:
    """Return the density altitude in feet, by the formula of the NWS."""
    kelvin, pressure = a["t"], a["p"] / 100
    damp = humidity(a) / 100 * vapor(celsius(a))
    rankine = kelvin / (1 - damp / pressure * (1 - 0.622)) * 1.8
    inches = pressure / 33.8639
    return 145366 * (1 - np.ma.power(17.326 * inches / rankine, 0.235))


def flight_category(a: Values) -> Any:
    """Return 1 for marginal VFR, 2 for IFR and 3 for low IFR."""
    miles = a["visibility"] / MILE
    ceiling = a["ceiling"] if "ceiling" in a else a["ceiling_msl"] - a["terrain"]
    # Without clouds there is no ceiling, which some models give as no value.
    feet = np.ma.masked_array(np.ma.filled(ceiling * FEET, 1e6))
    by_sight = (miles <= 5) * 1.0 + (miles < 3) + (miles < 1)
    by_cloud = (feet <= 3000) * 1.0 + (feet < 1000) + (feet < 500)
    return np.ma.maximum(by_sight, by_cloud)


def precipitation_type(a: Values) -> Any:
    """Return 1 rain, 2 snow, 3 ice pellets, 4 freezing rain and 5 a mixture."""
    if "ptype" in a:
        # Code table 4.201: 6 is wet snow, 7 rain and snow, 12 freezing drizzle.
        table = {1: 1, 3: 4, 5: 2, 6: 2, 7: 5, 8: 3, 12: 4}
        found = np.ma.zeros(a["ptype"].shape, "float32")
        for code, number in table.items():
            found = np.ma.where(np.ma.round(a["ptype"]) == code, number, found)
        if "rate" in a:
            # ECMWF gives a type for the smallest traces, which are almost everywhere.
            found = np.ma.where(a["rate"] * 3600 < 0.1, 0, found)
        return np.ma.masked_array(found, np.ma.getmaskarray(a["ptype"]))
    kinds = [a[name] >= 0.5 for name in ("rain", "snow", "ice", "glaze")]
    count = sum(kind.astype("float32") for kind in kinds)
    number = sum(kind.astype("float32") * (i + 1) for i, kind in enumerate(kinds))
    return np.ma.where(count > 1, 5, number)


def tornado(a: Values) -> Any:
    """Return the significant tornado parameter with fixed layers."""
    t, td = celsius(a), a["td"] - 273.15
    base = 125 * (t - td)  # Height of the cloud base in m.
    bulk = shear(a)
    return (
        np.ma.clip(a["cape"], 0, None) / 1500
        * np.ma.clip((2000 - base) / 1000, 0, 1)
        * np.ma.clip(a["srh1"], 0, None) / 150
        * np.ma.where(bulk < 12.5, 0, np.ma.clip(bulk / 20, 0, 1.5))
    )  # fmt: skip


def red_flag(a: Values, limits: dict[str, float]) -> Any:
    """Return where the air is dry, where it is windy, and where it is both."""
    speed = wind(a) * MPH
    windy = speed >= limits["wind"]
    return both(humidity(a) <= limits["humidity"], windy, speed >= limits["wind"] + 10)


def blizzard(a: Values) -> Any:
    """Return where snow or cold air comes with low visibility, strong wind, or both."""
    cold = (celsius(a) <= 1).astype("float32")
    hidden = a["visibility"] <= MILE / 4
    return cold * both(hidden, gusts(a) * MPH >= 35, np.zeros((), "float32"))


def severe(a: Values, limits: dict[str, float]) -> Any:
    """Return where there is energy for storms, shear to organize them, and both."""
    energy, bulk = a["cape"], shear(a) * KNOTS
    strong = energy >= 2.5 * limits["cape"]
    return both(energy >= limits["cape"], bulk >= limits["shear"], strong)


def saturation_deficit(a: Values) -> Any:
    """Return how much more vapor the air at 2 m could take, in kPa."""
    return (1 - humidity(a) / 100) * vapor(celsius(a)) / 10


def cloud_base(a: Values) -> Any:
    """Return the height where rising air from the ground makes clouds, in m."""
    e = humidity(a) / 100 * vapor(celsius(a))
    return np.ma.clip(125 * (celsius(a) - dewpoint(e)), 0, None)


# --- Moist air ---


def dewpoint(e: Any) -> Any:
    """Return the dew point in °C for a vapor pressure in hPa."""
    part = np.ma.log(np.ma.clip(e, 1e-4, None) / 6.112)
    return 243.04 * part / (17.625 - part)


def vapor_at(a: Values, name: str, pressure: Any) -> Any:
    """Return the vapor pressure in hPa on a level, whose inputs end with *name*."""
    if f"td{name}" in a:
        return vapor(a[f"td{name}"] - 273.15)
    if f"rh{name}" in a:
        rh = np.ma.clip(a[f"rh{name}"], 0, 100)
        return rh / 100 * vapor(a[f"t{name}"] - 273.15)
    q = np.ma.clip(a[f"q{name}"], 0, None)
    return q * pressure / (0.622 + 0.378 * q)


def mixing_ratio(e: Any, pressure: Any) -> Any:
    """Return the vapor in g for each kg of dry air."""
    return 622 * e / (pressure - e)


def equivalent(kelvin: Any, e: Any, pressure: Any) -> Any:
    """Return the equivalent potential temperature in K (Bolton 1980, equation 39)."""
    e = np.ma.minimum(np.ma.clip(e, 1e-4, None), vapor(kelvin - 273.15))
    r = mixing_ratio(e, pressure) / 1000
    dew = dewpoint(e) + 273.15
    condensed = 56 + 1 / (1 / (dew - 56) + np.ma.log(kelvin / dew) / 800)
    dry = np.ma.power(1000 / (pressure - e), 0.2854)
    theta = kelvin * dry * np.ma.power(kelvin / condensed, 0.28 * r)
    return theta * np.ma.exp((3036 / condensed - 1.78) * r * (1 + 0.448 * r))


def theta_e(a: Values) -> Any:
    """Return the equivalent potential temperature on a pressure level."""
    return equivalent(a["tl"], vapor_at(a, "l", a["level"]), a["level"])


def surface_theta_e(a: Values) -> Any:
    """Return the equivalent potential temperature at 2 m."""
    e = humidity(a) / 100 * vapor(celsius(a))
    return equivalent(a["t"], e, a["p"] / 100)


def moisture_transport(a: Values) -> Any:
    """Return the wind times the mixing ratio, in g/kg m/s."""
    moist = mixing_ratio(vapor_at(a, "l", a["level"]), a["level"])
    return moist * np.ma.hypot(a["ul"], a["vl"])


def vapor_transport(a: Values) -> Any:
    """Return the vapor that the wind carries through all of the air, in kg/m/s."""
    levels = [p for p in (1000, 925, 850, 700, 500, 300) if f"u{p}" in a]
    flows = []
    for p in levels:
        e = vapor_at(a, f"{p}", p)
        q = 0.622 * e / (p - 0.378 * e)
        flows.append((q * a[f"u{p}"], q * a[f"v{p}"]))
    ground = a["p"] / 100
    east = north = 0
    for i in range(len(levels) - 1):
        low, high = levels[i : i + 2]
        # Only the part of the layer that is above the ground.
        part = np.ma.clip((ground - high) / (low - high), 0, 1)
        weight = part * (low - high) * 100 / 9.80665
        (u1, v1), (u2, v2) = flows[i : i + 2]
        east = east + weight * (u2 + part * (u1 - u2) / 2)
        north = north + weight * (v2 + part * (v1 - v2) / 2)
    return np.ma.hypot(east, north)


# --- Layers of air ---


def lapse_rate(a: Values) -> Any:
    """Return how fast it gets colder from 700 to 500 mb, in °C/km."""
    return (a["t700"] - a["t500"]) / (a["z500"] - a["z700"]) * 1000


def k_index(a: Values) -> Any:
    """Return the K index, which tells how likely thunderstorms are."""
    low, middle = (dewpoint(vapor_at(a, f"{p}", p)) for p in (850, 700))
    return a["t850"] - a["t500"] + low - (a["t700"] - 273.15 - middle)


def total_totals(a: Values) -> Any:
    """Return the total totals index."""
    low = dewpoint(vapor_at(a, "850", 850))
    return a["t850"] - 273.15 + low - 2 * (a["t500"] - 273.15)


def energy_helicity(a: Values) -> Any:
    """Return the energy helicity index for the lowest 1 km."""
    return np.ma.clip(a["cape"], 0, None) * np.ma.clip(a["srh1"], 0, None) / 160_000


# --- Changes over a distance. These need a["grid"], a maps.Grid. ---


def potential(kelvin: Any, pressure: Any) -> Any:
    """Return the potential temperature in K."""
    return kelvin * np.ma.power(1000 / pressure, 0.2857)


def fronts(theta: Any, u: Any, v: Any, grid: Any) -> Any:
    """Return the frontogenesis of Petterssen in K for each 100 km and 3 hours."""
    x, y = grid.slope(theta)
    stretch_x, stretch_y, turn = grid.strain(u, v)
    steep = np.ma.hypot(x, y)
    change = -(x * x * stretch_x + y * y * stretch_y + x * y * turn)
    return change / np.ma.maximum(steep, 1e-9) * 1e5 * 10_800


def frontogenesis(a: Values) -> Any:
    """Return the frontogenesis on a pressure level."""
    return fronts(potential(a["tl"], a["level"]), a["ul"], a["vl"], a["grid"])


def surface_frontogenesis(a: Values) -> Any:
    """Return the frontogenesis near the ground."""
    return fronts(potential(a["t"], a["p"] / 100), a["u"], a["v"], a["grid"])


def temperature_advection(a: Values) -> Any:
    """Return how fast the wind brings warmer air, in °C/h."""
    x, y = a["grid"].slope(a["tl"])
    return -(a["ul"] * x + a["vl"] * y) * 3600


def vorticity(a: Values) -> Any:
    """Return the absolute vorticity in 1e-5/s, positive for lows in both halves."""
    grid = a["grid"]
    return (grid.curl(a["ul"], a["vl"]) + grid.coriolis) * np.sign(grid.lat) * 1e5


def vorticity_advection(a: Values) -> Any:
    """Return how fast the wind brings more cyclonic air, in 1e-9/s²."""
    x, y = a["grid"].slope(vorticity(a))
    return -(a["ul"] * x + a["vl"] * y) * 1e4


def divergence(a: Values) -> Any:
    """Return the divergence of the wind on a level, in 1e-5/s."""
    return a["grid"].divergence(a["ul"], a["vl"]) * 1e5


def moisture_convergence(a: Values) -> Any:
    """Return how fast the wind gathers moisture near the ground, in g/kg/h."""
    moist = mixing_ratio(humidity(a) / 100 * vapor(celsius(a)), a["p"] / 100)
    return -a["grid"].divergence(a["u"] * moist, a["v"] * moist) * 3600


# ---------------------------------------------------------------------------
# Recipes
# ---------------------------------------------------------------------------


def hub_wind(a: Values) -> Any:
    """Return the wind at 100 or 80 m, where the hub of a turbine is, in m/s."""
    if "u100" in a:
        return np.ma.hypot(a["u100"], a["v100"])
    return np.ma.hypot(a["u80"], a["v80"]) if "u80" in a else a["speed80"]


def air_density(a: Values) -> Any:
    """Return the density of dry air at the hub in kg/m³, about 90 m up."""
    return a["p"] * 0.989 / (287.05 * a["t"])


def wind_power(a: Values) -> Any:
    """Return the power in the wind for each square meter that the blades cover."""
    return 0.5 * air_density(a) * hub_wind(a) ** 3


def turbine(a: Values, limits: dict[str, float]) -> Any:
    """Return the output of a typical turbine, in percent of the most it can give."""
    start, full, stop = (limits[name] for name in ("start", "full", "stop"))
    speed = hub_wind(a)
    # Thin air turns the blades less; IEC 61400-12 corrects the speed like this.
    felt = speed * np.ma.power(air_density(a) / 1.225, 1 / 3)
    part = (felt**3 - start**3) / max(full**3 - start**3, 1e-6)
    # The controls stop it by the real speed.
    return np.ma.where(speed >= stop, 0, 100 * np.ma.clip(part, 0, 1))


def turbine_trouble(a: Values, limits: dict[str, float]) -> Any:
    """Return 1 for too little wind, 2 for icing and 3 for a storm shutdown."""
    speed, t = hub_wind(a), celsius(a)
    # Below about -20 °C, there is hardly any liquid water left that could freeze on.
    ice = (t <= 0) & (t >= -20) & (humidity(a) >= limits["moist"])
    found = np.ma.where(speed < limits["start"], 1.0, 0.0)
    return np.ma.where(speed >= limits["stop"], 3.0, np.ma.where(ice, 2.0, found))


def solar(a: Values) -> Any:
    """
    Return the output of flat solar panels, in percent of their rated power.

    The rating is for 1000 W/m² and cells of 25 °C. Cells warm up in the sun and
    cool in the wind (Faiman), and lose 0.4 % for each degree (as in PVWatts).
    """
    cell = celsius(a) + a["sun"] / (25 + 6.84 * wind(a))
    return np.ma.clip(a["sun"] / 10 * (1 - 0.004 * (cell - 25)), 0, None)


def wind_and_sun(a: Values, limits: dict[str, float]) -> Any:
    """Return 1 for only wind power, 2 for only solar power and 3 for both."""
    blown, shone, output = turbine(a, limits), solar(a), limits["output"]
    return both(blown >= output, shone >= output, 0)


@dataclass(frozen=True)
class Special:
    """A recipe for a specialized plot."""

    group: str
    label: str
    needs: tuple[str, ...]
    """Names in INPUTS, or in CHOICES if there is more than one way."""
    make: Callable[..., Any]
    about: str
    """What it shows and which thresholds it uses, for the page."""
    colors: tuple[str, ...]
    bounds: tuple[float, ...] = ()
    """Where the colors change; for a gradient, only the first and the last value."""
    names: tuple[str, ...] = ()
    """The categories 1, 2, 3, … instead of bounds; 0 is not shown."""
    units: str = ""
    kind: str = ""
    """Kind of quantity in maps.UNITS, if the units can be changed."""
    limits: dict[str, float] = field(default_factory=dict)
    """Thresholds that the user can change."""
    title: str = ""
    """Added to the title, with the thresholds in it."""
    levels: tuple[int, ...] = ()
    """The pressure levels in hPa to choose from, for inputs that end with l."""
    spatial: bool = False
    """Whether it compares neighbors, so that it only exists on a map."""

    @property
    def smooth(self) -> bool:
        """Whether it has a gradient instead of steps."""
        return len(self.bounds) == 2

    def palette(self) -> list[tuple[float, str]]:
        """Return the colors and their places between 0 and 1."""
        if self.smooth:
            # Two gradients that meet in the middle.
            cold1, cold2, warm1, warm2 = self.colors
            return [(0, cold1), (0.5, cold2), (0.5, warm1), (1, warm2)]
        last = len(self.colors) - 1
        return [(i / last, color) for i, color in enumerate(self.colors)]


_FIRE, _COLD, _HEAT = "Fire weather", "Cold and winter", "Heat"
_POWER = "Wind and solar power"
_FLY, _STORM, _SEA = "Aviation", "Severe storms", "Moisture and sea"
_LIFT, _UPPER = "Fronts and lift", "Upper air"
_LOW = (925, 850, 700)
_COLD_WARM = ("#0b3a75", "#e6f0f8", "#fbeae2", "#8f1021")
_DRY_WET = ("#6b4410", "#f4ecdd", "#e2f1ee", "#04584c")
_SMOOTHED = "Details smaller than about 50 km are smoothed."
_BELOW = "Where the ground is above the level, it means nothing."
_STRONG = ("#fdf0a8", "#fdc13a", "#f2711c", "#e2192a", "#b3107a", "#5b1a8b")
_FREEZING = ("#08205c", "#8cc8ff", "#efefef", "#4a4a4a")
_PAIR = ("#e8c37a", "#8fc1e3", "#e2192a", "#8a0f5c")
_WIND = (
    *("#b7e3a1", "#f6e84a", "#fdb52e", "#f47a1f"),
    *("#e2192a", "#b3107a", "#5b1a8b"),
)
_WIND_KNOTS = (10, 15, 20, 25, 30, 35, 50, 64)

_OUTPUT = (
    *("#eef3c8", "#cfe8a0", "#9fd58a", "#5fbd83"),
    *("#2b9c8c", "#1d7396", "#1f4b8f", "#2a1f6b"),
)
_SUN = (
    *("#3d3a5c", "#6b4a7a", "#a55a78", "#d9705f"),
    *("#f2954a", "#f9bd4a", "#fbe06a", "#fff6b8"),
)
_TURBINE = {"start": 3, "full": 12, "stop": 25}

SPECIALS: dict[str, Special] = {
    "red_flag": Special(
        *(_FIRE, "Red flag conditions", ("t", "moisture", "wind"), red_flag),
        "Low relative humidity at 2 m together with strong wind at 10 m. Each NWS "
        "office has its own criteria, so set the ones for your area. This does not "
        "know how dry the fuels are, and is not a warning.",
        _PAIR,
        names=(
            *("Dry air only", "Strong wind only", "Red flag conditions"),
            "Red flag conditions, wind 10 mph above the limit",
        ),
        limits={"humidity": 15, "wind": 25},
        title="humidity ≤ {humidity:g} %, wind ≥ {wind:g} mph",
    ),
    "fosberg": Special(
        *(_FIRE, "Fosberg fire weather index", ("t", "moisture", "wind"), fosberg),
        "Combines temperature, humidity and wind, from 0 to 100. Fire weather is "
        "significant above about 50.",
        ("#fdf0a8", "#fed36a", "#fda33b", "#f0621f", "#cf1c1c", "#7d0b3a"),
        (20, 30, 40, 50, 60, 70, 100),
        units="index",
    ),
    "freezing": Special(
        *(_COLD, "Freezing temperature", ("t",), celsius),
        "Temperature at 2 m: blue below freezing and gray above it.",
        _FREEZING,
        (-32, 32),
        units="°C",
        kind="temperature",
    ),
    "wet_bulb": Special(
        *(_COLD, "Freezing wet-bulb temperature", ("t", "moisture"), wet_bulb),
        "Wet-bulb temperature at 2 m: blue below freezing and gray above it. Snow "
        "can reach the ground where it is near or below freezing, even if the air "
        "is warmer.",
        _FREEZING,
        (-32, 32),
        units="°C",
        kind="temperature",
    ),
    "ptype": Special(
        *(_COLD, "Precipitation type", ("type",), precipitation_type),
        "Rain, snow, ice pellets and freezing rain, as the model tells them apart.",
        ("#3aa845", "#3f8ee8", "#a05bd0", "#e2192a", "#f29ac0"),
        names=("Rain", "Snow", "Ice pellets", "Freezing rain", "Mixture"),
    ),
    "wind_chill": Special(
        *(_COLD, "Dangerous wind chill", ("t", "wind")),
        lambda a: steps(-wind_chill(a), [10, 28, 40, 48, 55]),
        "Wind chill by how soon skin can freeze, with the thresholds of Environment "
        "Canada: -10, -28, -40, -48 and -55 °C (14, -18, -40, -54 and -67 °F).",
        ("#bfe0f7", "#5aa2e0", "#7a55c7", "#c2269b", "#6b0030"),
        names=(
            "-10 to -28 °C: uncomfortable",
            "-28 to -40 °C: frostbite in 10 to 30 minutes",
            "-40 to -48 °C: frostbite in 5 to 10 minutes",
            "-48 to -55 °C: frostbite in 2 to 5 minutes",
            "Below -55 °C: frostbite in 2 minutes or less",
        ),
    ),
    "blizzard": Special(
        *(_COLD, "Blizzard conditions", ("t", "visibility", "gusts"), blizzard),
        "Visibility of ¼ mile or less together with wind or gusts of 35 mph, where "
        "it is not warmer than 1 °C. A blizzard also has to last three hours.",
        ("#b9b9e8", "#8fc1e3", "#e2192a"),
        names=(
            *("Visibility ≤ ¼ mi only", "Wind or gusts ≥ 35 mph only"),
            "Blizzard conditions",
        ),
    ),
    "heat_index": Special(
        *(_HEAT, "Heat index danger levels", ("t", "moisture")),
        lambda a: steps(heat_index(a), [80, 90, 103, 125]),
        "The categories of the National Weather Service for the shade: 80, 90, 103 "
        "and 125 °F (27, 32, 39 and 52 °C).",
        ("#fff07a", "#fdc13a", "#f2711c", "#b5121b"),
        names=(
            *("Caution: 80 to 90 °F", "Extreme caution: 90 to 103 °F"),
            *("Danger: 103 to 125 °F", "Extreme danger: 125 °F or more"),
        ),
    ),
    "flight": Special(
        *(_FLY, "Flight categories", ("visibility", "ceiling"), flight_category),
        "The worse of visibility and ceiling. MVFR: 3 to 5 mi or 1,000 to 3,000 ft. "
        "IFR: 1 to 3 mi or 500 to 1,000 ft. LIFR: less. VFR has no color.",
        ("#3f8ee8", "#e2192a", "#d63ad6"),
        names=("Marginal VFR", "IFR", "Low IFR"),
    ),
    "visibility": Special(
        *(_FLY, "Low visibility", ("visibility",)),
        lambda a: steps(-a["visibility"] / MILE, [-5, -3, -1, -0.5, -0.25]),
        "Visibility at the surface of 5, 3, 1, ½ and ¼ statute miles.",
        ("#b5daf5", "#6fa3e0", "#f6c445", "#ee6a1f", "#a3123c"),
        names=("3 to 5 mi", "1 to 3 mi", "½ to 1 mi", "¼ to ½ mi", "¼ mi or less"),
    ),
    "surface_wind": Special(
        *(_FLY, "Surface wind", ("wind",), lambda a: wind(a) * KNOTS),
        "Sustained wind at 10 m. An AIRMET is issued for 30 kt; 34 kt is a gale, 50 "
        "kt is severe and 64 kt is hurricane force.",
        *(_WIND, _WIND_KNOTS, (), "kt"),
    ),
    "gusts": Special(
        *(_FLY, "Surface gusts", ("gust",), lambda a: a["gust"] * KNOTS),
        "Gusts near the ground, with the same steps as for the surface wind. 50 kt "
        "is the limit for a severe thunderstorm.",
        *(_WIND, _WIND_KNOTS, (), "kt"),
    ),
    "density": Special(
        *(_FLY, "Density altitude", ("t", "p", "moisture"), density_altitude),
        "How high the airplane feels it is: the higher, the longer the takeoff and "
        "the weaker the climb.",
        (
            *("#d5ecc2", "#a9d18e", "#f6e84a", "#fdb52e"),
            *("#f47a1f", "#e2192a", "#a3123c", "#5b1a8b"),
        ),
        (2000, 3000, 4000, 5000, 6000, 7000, 8000, 10000, 12000),
        units="ft",
    ),
    "freezing_level": Special(
        *(_FLY, "Freezing level", ("freezing_level",)),
        lambda a: a["freezing_level"] * FEET / 1000,
        "Height of 0 °C above sea level. Clouds above it can cause icing.",
        (
            *("#2a1a6b", "#3a4fb8", "#3f8ee8", "#7cc7ee"),
            *("#c9ecf2", "#e4e4d0", "#d9c9a3", "#b99a6b"),
        ),
        (0, 2, 4, 6, 8, 10, 12, 15, 20),
        units="1000 ft",
    ),
    "severe": Special(
        *(_STORM, "Severe storm ingredients", ("cape", "u", "v", "u500", "v500")),
        severe,
        "Energy for storms (CAPE) together with wind shear that can organize them, "
        "here the difference of the wind between 10 m and 500 mb. It does not tell "
        "if storms will form.",
        _PAIR,
        names=(
            *("Enough CAPE only", "Enough shear only", "Both"),
            "Both, with 2.5 times the CAPE",
        ),
        limits={"cape": 1000, "shear": 40},
        title="CAPE ≥ {cape:g} J/kg, shear ≥ {shear:g} kt",
    ),
    "cape": Special(
        *(_STORM, "Instability", ("cape",), lambda a: a["cape"]),
        "CAPE: weak below 1000 J/kg, moderate to 2500, strong to 4000 and extreme "
        "above that.",
        ("#cfe8b0", "#f6e84a", "#fdb52e", "#ee6a1f", "#d0142c", "#8a0f5c"),
        (250, 500, 1000, 1750, 2500, 4000, 8000),
        units="J kg-1",
    ),
    "tornado": Special(
        *(
            _STORM,
            "Significant tornado parameter",
        ),
        ("cape", "srh1", "t", "td", "u", "v", "u500", "v500"),
        tornado,
        "CAPE, helicity of the lowest 1 km, height of the cloud base and shear in "
        "one number. Strong tornadoes are more common above 1. The shear is the "
        "difference of the wind between 10 m and 500 mb.",
        ("#fdf0a8", "#fdc13a", "#f2711c", "#e2192a", "#b3107a", "#5b1a8b"),
        (0.5, 1, 2, 3, 5, 8, 12),
        units="STP",
    ),
    "rotation": Special(
        *(_STORM, "Rotating storms", ("helicity",), lambda a: a["helicity"]),
        "Highest updraft helicity from 2 to 5 km in the last hour. From about 75 "
        "m² s⁻² in models with 3 km, storms may be supercells.",
        ("#c9d6e8", "#86b6e8", "#fdc13a", "#f2711c", "#d0142c", "#6b0f5c"),
        (25, 50, 75, 100, 150, 200, 400),
        units="m2 s-2",
    ),
    "ehi": Special(
        *(_STORM, "Energy helicity index", ("cape", "srh1"), energy_helicity),
        "CAPE times the helicity of the lowest 1 km. Rotating storms are more likely "
        "above 1, and strong tornadoes above 2.",
        *(_STRONG, (0.5, 1, 2, 3, 4, 6, 10)),
        units="EHI",
    ),
    "lapse_rate": Special(
        *(_STORM, "Lapse rate, 700 to 500 mb", ("t700", "t500", "z700", "z500")),
        lapse_rate,
        "How fast it gets colder with height. Above 7 °C/km, storms can grow strong; "
        "9.8 °C/km is the most that dry air keeps.",
        *(_STRONG, (5.5, 6, 6.5, 7, 7.5, 8, 9.8)),
        units="°C km-1",
    ),
    "k_index": Special(
        *(_STORM, "K index", ("t850", "t700", "t500", "moist_850", "moist_700")),
        k_index,
        "Heat and moisture up to 500 mb in one number. Thunderstorms are possible "
        "from about 20 and likely above 35. It means little where the ground is "
        "above 850 mb.",
        *(_STRONG, (15, 20, 25, 30, 35, 40, 50)),
        units="index",
    ),
    "total_totals": Special(
        *(_STORM, "Total totals index", ("t850", "t500", "moist_850"), total_totals),
        "Warm, moist air at 850 mb below cold air at 500 mb. Thunderstorms are "
        "possible from about 44, and can be severe above 50. It means little where "
        "the ground is above 850 mb.",
        *(_STRONG, (40, 44, 47, 50, 53, 56, 65)),
        units="index",
    ),
    "cloud_base": Special(
        *(_STORM, "Height of the cloud base (LCL)", ("t", "moisture"), cloud_base),
        "Where air that rises from the ground makes clouds, from the temperature and "
        "dew point at 2 m. Below 1000 m, tornadoes are more likely in strong storms.",
        ("#5b1a8b", "#1d7396", "#43b7b0", "#9fd58a", "#f6e84a", "#fdb52e", "#c98a4b"),
        (0, 250, 500, 1000, 1500, 2000, 3000, 6000),
        units="m",
        kind="height",
    ),
    "moisture_convergence": Special(
        *(_STORM, "Moisture convergence", ("t", "moisture", "p", "u", "v")),
        moisture_convergence,
        "Where the wind at 10 m gathers moisture (green), so that storms can start, "
        f"and where it carries it away (brown). {_SMOOTHED}",
        *(_DRY_WET, (-4, 4)),
        units="g kg-1 h-1",
        spatial=True,
    ),
    "frontogenesis": Special(
        *(_LIFT, "Frontogenesis", ("tl", "ul", "vl"), frontogenesis),
        "Where the wind makes fronts sharper, by Petterssen. Air rises on the warm "
        "side, which often makes bands of rain or snow. Values from about 5 are "
        f"strong. {_BELOW} {_SMOOTHED}",
        *(_STRONG, (1, 2, 4, 7, 10, 15, 30)),
        units="K (100 km)-1 (3 h)-1",
        levels=_LOW,
        spatial=True,
    ),
    "surface_frontogenesis": Special(
        *(_LIFT, "Frontogenesis near the ground", ("t", "p", "u", "v")),
        surface_frontogenesis,
        "Where the wind at 10 m makes fronts sharper, from the potential temperature "
        f"at 2 m. In mountains it mostly shows the terrain. {_SMOOTHED}",
        *(_STRONG, (1, 2, 4, 7, 10, 15, 30)),
        units="K (100 km)-1 (3 h)-1",
        spatial=True,
    ),
    "temperature_advection": Special(
        *(_LIFT, "Temperature advection", ("tl", "ul", "vl"), temperature_advection),
        f"Where the wind brings warmer air (red) or colder air (blue). "
        f"{_BELOW} {_SMOOTHED}",
        *(_COLD_WARM, (-3, 3)),
        units="°C h-1",
        levels=_LOW,
        spatial=True,
    ),
    "vorticity": Special(
        *(_LIFT, "Absolute vorticity", ("ul", "vl"), vorticity),
        "Rotation of the air with that of the earth. High values mark troughs and "
        "lows; the sign is turned in the southern half, so that they are the same "
        f"there. {_SMOOTHED}",
        *(_STRONG, (12, 16, 20, 24, 32, 40, 60)),
        units="10-5 s-1",
        levels=(500, 700, 850),
        spatial=True,
    ),
    "vorticity_advection": Special(
        *(_LIFT, "Vorticity advection", ("ul", "vl"), vorticity_advection),
        "Where the wind brings more cyclonic air (red). At 500 mb, that often means "
        f"rising air ahead of a trough. {_SMOOTHED}",
        *(_COLD_WARM, (-5, 5)),
        units="10-9 s-2",
        levels=(500, 700),
        spatial=True,
    ),
    "divergence": Special(
        *(_LIFT, "Divergence", ("ul", "vl"), divergence),
        "Where the air spreads out (red) or comes together (blue). Divergence near "
        f"the jet stream lets the air below it rise. {_SMOOTHED}",
        *(_COLD_WARM, (-8, 8)),
        units="10-5 s-1",
        levels=(200, 250, 300, 850),
        spatial=True,
    ),
    "theta_e": Special(
        *(_UPPER, "Equivalent potential temperature", ("tl", "moist_l"), theta_e),
        "Heat and moisture of the air in one number, by Bolton. High values are warm "
        f"and moist air, and sharp changes are fronts. {_BELOW}",
        *(("#14305c", "#cfe6f5", "#fff3c4", "#a3123c"), (240, 360)),
        units="K",
        levels=_LOW,
    ),
    "surface_theta_e": Special(
        *(
            _UPPER,
            "Equivalent potential temperature near the ground",
        ),
        *(("t", "moisture", "p"), surface_theta_e),
        "Heat and moisture of the air at 2 m in one number, by Bolton. Storms grow "
        "where it is high.",
        *(("#14305c", "#cfe6f5", "#fff3c4", "#a3123c"), (240, 360)),
        units="K",
    ),
    "jet": Special(
        *(_UPPER, "Jet stream", ("ul", "vl")),
        lambda a: np.ma.hypot(a["ul"], a["vl"]) * KNOTS,
        "Wind from 50 kt high up, where the jet streams are.",
        ("#c9ecf2", "#7cc7ee", "#3f8ee8", "#3a4fb8", "#7a55c7", "#c2269b", "#e2192a"),
        (50, 70, 90, 110, 130, 150, 175, 250),
        units="kt",
        levels=(200, 250, 300),
    ),
    "thickness": Special(
        *(_UPPER, "Thickness, 1000 to 500 mb", ("z500", "z1000")),
        lambda a: (a["z500"] - a["z1000"]) / 10,
        "Distance between two pressure levels, which is small in cold air. The color "
        "changes at 540 dam, which is an old rule for the line between rain and snow.",
        *(_FREEZING, (480, 600)),
        units="dam",
    ),
    "moisture_transport": Special(
        *(_SEA, "Moisture transport", ("tl", "moist_l", "ul", "vl")),
        moisture_transport,
        "Mixing ratio times wind speed. It shows the streams of moist air that feed "
        "storms and heavy rain.",
        ("#d3efc9", "#8fd6a8", "#43b7b0", "#2a83ba", "#2b4f9e", "#4b1d73"),
        (50, 100, 150, 200, 250, 300, 500),
        units="g kg-1 m s-1",
        levels=(850, 925, 700),
    ),
    "vapor_transport": Special(
        *(
            _SEA,
            "Integrated vapor transport (IVT)",
        ),
        ("p", *(f"flow_{p}" for p in (1000, 925, 850, 700, 500, 300))),
        vapor_transport,
        "The water vapor that the wind carries through all of the air, from the ground "
        "to 300 hPa, or to 500 hPa if the file has no moisture above. It shows "
        "atmospheric rivers: long, narrow bands with at least 250 kg/m/s. This uses up "
        "to 6 levels, so it is an estimate, and it downloads about 20 fields.",
        ("#ffe985", "#fdb43c", "#f2711c", "#d7263d", "#9c1f7c", "#4b1d73"),
        (250, 375, 500, 750, 1000, 1250, 1600),
        units="kg m-1 s-1",
    ),
    "vpd": Special(
        *(_FIRE, "Vapor pressure deficit", ("t", "moisture"), saturation_deficit),
        "How much more moisture the air at 2 m could take. The higher, the faster "
        "plants and fuels dry out.",
        ("#fdf0a8", "#fed36a", "#fda33b", "#f0621f", "#cf1c1c", "#7d0b3a"),
        (1, 1.5, 2, 3, 4, 5.5, 9),
        units="kPa",
    ),
    "moist": Special(
        *(_SEA, "Moist air and atmospheric rivers", ("water",)),
        lambda a: a["water"],
        "Precipitable water from 20 mm, the usual limit for an atmospheric river.",
        ("#d3efc9", "#8fd6a8", "#43b7b0", "#2a83ba", "#2b4f9e", "#4b1d73"),
        (20, 25, 30, 40, 50, 60, 80),
        units="mm",
        kind="water",
    ),
    "marine": Special(
        *(_SEA, "Marine wind categories", ("wind",)),
        lambda a: steps(wind(a) * KNOTS, [21, 34, 48, 64]),
        "Wind at 10 m by the marine warnings: 34, 48 and 64 kt. Small craft "
        "advisories start between 20 and 25 kt, depending on the region; here at 21.",
        ("#f6e84a", "#f2901c", "#d0142c", "#6b0f8c"),
        names=(
            *("Small craft: 21 to 33 kt", "Gale: 34 to 47 kt"),
            *("Storm: 48 to 63 kt", "Hurricane force: 64 kt or more"),
        ),
    ),
    "turbine": Special(
        *(_POWER, "Wind turbine output", ("hub", "t", "p"), turbine),
        "Output of a typical large turbine in percent of the most it can give, from "
        "the wind at 100 m, or at 80 m if there is no other. Set the speeds for "
        "your turbine: where it starts, where it reaches full power and where it "
        "stops to protect itself. Wakes and losses are not included.",
        _OUTPUT,
        (1, 10, 20, 35, 50, 65, 80, 95, 100),
        units="%",
        limits=dict(_TURBINE),
        title="starts at {start:g} m/s, full at {full:g}, stops at {stop:g}",
    ),
    "wind_power": Special(
        *(_POWER, "Wind power density", ("hub", "t", "p"), wind_power),
        "The power in the wind at 100 m, or at 80 m, for each square meter that the "
        "blades cover. It grows with the cube of the speed. No turbine can take "
        "more than 59 % of it.",
        _OUTPUT,
        (50, 100, 200, 400, 600, 800, 1200, 2000, 4000),
        units="W m-2",
    ),
    "turbine_trouble": Special(
        *(_POWER, "Wind turbine problems", ("hub", "t", "moisture"), turbine_trouble),
        "Where turbines stand still because the wind is too weak, or stop because "
        "it is too strong, and where ice can grow on the blades: from 0 to -20 °C "
        "at 2 m in air that is nearly saturated.",
        ("#d9b26a", "#4aa3df", "#e2192a"),
        names=("Too little wind", "Icing possible", "Shutdown in strong wind"),
        limits={"start": 3, "stop": 25, "moist": 95},
        title="wind < {start:g} or ≥ {stop:g} m/s, humidity ≥ {moist:g} %",
    ),
    "solar": Special(
        *(_POWER, "Solar panel output", ("sun", "t", "wind"), solar),
        "Output of panels that lie flat, in percent of their rated power. Heat "
        "lowers it and wind helps to cool them. Panels that are tilted or follow "
        "the sun give more when the sun is low. Some models, such as the GFS, only "
        "have the average sunshine of the last hours.",
        _SUN,
        (1, 10, 20, 30, 45, 60, 75, 90, 110),
        units="%",
    ),
    "wind_and_sun": Special(
        *(_POWER, "Wind and solar power together", ("hub", "sun", "t", "p", "wind")),
        wind_and_sun,
        "Where wind turbines, solar panels or both give at least a part of their "
        "rated power, to see where one makes up for the other.",
        ("#4a90c8", "#f5b83d", "#3d9a50"),
        names=("Only wind", "Only solar", "Both"),
        limits={"output": 30, **_TURBINE},
        title="at least {output:g} % of the rated power",
    ),
}


# ---------------------------------------------------------------------------
# What a file can show
# ---------------------------------------------------------------------------

# Not a value of the model itself, but a probability, a spread, a percentile, …
_STATISTIC = re.compile(r"prob|std|spread|%|level|<|>|percentile", re.IGNORECASE)
_AVERAGE = re.compile(r"\d-\d+.*\b(ave|acc|max|min)\b")


class Finder:
    """Finds the inputs of recipes among the fields of a file."""

    def __init__(self, fields: list[dict]) -> None:
        self.known: dict[tuple[str, str, str], list[dict]] = {}
        self.moments: dict[tuple[str, str], None] = {}
        for item in fields:
            if "derived" in item or _STATISTIC.search(item["extra"]):
                continue
            key = (item["variable"], item["time"], item["extra"])
            self.known.setdefault(key, []).append(item)
            if not _AVERAGE.search(item["time"]):
                self.moments[item["time"], item["extra"]] = None
        self.by_name: dict[tuple[str, str], list[dict]] = {}
        for (variable, _, extra), items in self.known.items():
            self.by_name.setdefault((variable, extra), []).extend(items)

    def find(self, name: str, time: str, extra: str, at: int = 0) -> dict | None:
        """Return the field for one of INPUTS, some of which are *at* a pressure."""
        for variable, level in INPUTS[name]:
            level = level.replace("{level}", str(at))
            items = list(self.known.get((variable, time, extra), ()))
            if name in LONG and not items:
                # Take the one that ends now, such as "5-6 hour max fcst" at 6 hours.
                end = re.match(r"(\d+) (hour|min)", time)
                items = [
                    item
                    for item in self.by_name.get((variable, extra), ())
                    if end
                    and re.match(rf"\d+-{end[1]} {end[2]} {LONG[name]}", item["time"])
                ]
            for item in items:
                if re.fullmatch(level, item["level"]):
                    return item
        return None

    def inputs(
        self, names: tuple[str, ...], time: str, extra: str, at: int = 0
    ) -> dict | None:
        """Return the fields for some of INPUTS or CHOICES, or None if one is missing."""
        found: dict[str, dict] = {}
        for need in names:
            for choice in CHOICES.get(need, [(need,)]):
                parts = {name: self.find(name, time, extra, at) for name in choice}
                if all(parts.values()):
                    found |= {name: part for name, part in parts.items() if part}
                    break
            else:
                return None
        return found


def ground(fields: list[dict], extra: str) -> dict[str, dict]:
    """Return the fields at the surface that a sounding needs, if there are any."""
    finder = Finder(fields)
    for time, other in finder.moments:
        found = finder.inputs(("t", "p", "moisture"), time, other)
        if other == extra and found:
            return found | (finder.inputs(("u", "v"), time, other) or {})
    return {}


def available(fields: list[dict]) -> Iterator[dict]:
    """Yield the specialized plots that can be made of the fields of a file."""
    finder = Finder(fields)
    for key, recipe in SPECIALS.items():
        for at, (time, extra) in product(recipe.levels or (0,), finder.moments):
            parts = finder.inputs(recipe.needs, time, extra, at)
            if parts is None:
                continue
            first = next(iter(parts.values()))
            values = [part["value"] for part in parts.values()]
            yield {
                "column": first["column"],
                "value": list(dict.fromkeys(values)),
                "sub": 1,
                "variable": recipe.label,
                "level": first["level"] if at else "",
                "time": time,
                "extra": extra,
                "name": "made from "
                + ", ".join(dict.fromkeys(p["variable"] for p in parts.values())),
                "units": recipe.units,
                "derived": "special",
                "special": key,
                "group": recipe.group,
                "about": recipe.about,
                "categories": bool(recipe.names),
                "spatial": recipe.spatial,
                "limits": recipe.limits,
                "inputs": list(parts),
                "parts": list(parts.values()),
            }


def make(item: dict, values: Values) -> Any:
    """Return the values of a specialized plot."""
    recipe = SPECIALS[item["special"]]
    limits = recipe.limits | (item.get("limits") or {})
    if recipe.levels:
        values = values | {"level": float(item["level"].split()[0])}
    result = recipe.make(values, limits) if recipe.limits else recipe.make(values)
    return np.ma.masked_invalid(result).astype("float32")


def title(item: dict) -> str:
    """Return the name of a plot, with the thresholds that the user can change."""
    recipe = SPECIALS[item["special"]]
    limits = recipe.limits | (item.get("limits") or {})
    more = recipe.title.format(**limits)
    return f"{recipe.label}: {more}" if more else recipe.label
