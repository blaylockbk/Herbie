"""
Templates of the German weather service (DWD) for Herbie v2.

Every file on DWD's open data server holds one field, and says in its address
which one: variable, level, run, member and lead time. So the variable and its
level are options of these models. No indexes are published, and none are needed.

Models
------
ICON   Global, Europe, Germany (D2 and RUC), dust (ART), and their ensembles
AICON  Global machine learning model

Data: https://opendata.dwd.de/weather/nwp/v1/m/
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

DWD = "https://opendata.dwd.de/weather/nwp/v1/m"

_FOLDERS = {"pressure": 100, "model": 150, "soil": 106, "height": 103, "echo": 25}
"""Number of each type of level in the GRIB tables, which is also in the address."""

_EXAMPLES = {
    "pressure": "level=850 for 850 hPa",
    "model": "level=60 for the 60th model level, counted from the top",
    "soil": "level=0.02 for a depth of 2 cm",
    "height": "level=3000 for the lowest 3000 m",
    "echo": "level=18 for echoes of 18 dBZ",
}

_LEVELS = {
    "pressure": ("FI", "OMEGA", "RELHUM", "T", "U", "V", "DUST_MAX_TOTAL_MC_LAYER"),
    "model": (
        *("CLC", "DEN", "HHL", "P", "Q_SEDIM", "TKE", "W"),
        *("QC", "QC_DIA", "QG", "QH", "QI", "QI_DIA", "QR", "QS", "QV"),
        *("AER_DUST", "DUSTA", "DUSTA0", "DUSTB", "DUSTB0", "DUSTC", "DUSTC0"),
        "DUST_TOTAL_MC",
    ),
    "soil": ("SMI", "T_SO", "W_SO", "W_SO_ICE"),
    "height": ("SRH", "WSHEAR_U", "WSHEAR_V"),
    "echo": ("ECHOTOP", "ECHOTOPinM"),
}
"""The variables that have levels, by the type that is used if none is given."""
_LEVEL_TYPE = {name: kind for kind, names in _LEVELS.items() for name in names}

_ONLY_FIRST = {
    *("CLAT", "CLON", "ELAT", "ELON", "HHL", "HSURF", "FR_LAND", "FR_LAKE"),
    *("DEPTH_LK", "LAI", "PLCOV", "ROOTDP", "SOILTYP", "NDVIRATIO"),
}
"""Properties of the grid and the ground, which are only published for step 0."""

_EVERY_HOUR = {"ASWDIFD_S", "ASWDIR_S", "U_10M", "VMAX_10M", "V_10M"}
"""Variables of ICON-EU that stay hourly until the end."""

_VARIABLES = {
    "T_2M": "Temperature at 2 m",
    "TD_2M": "Dew point at 2 m",
    "RELHUM_2M": "Relative humidity at 2 m",
    "TMAX_2M": "Highest temperature at 2 m",
    "TMIN_2M": "Lowest temperature at 2 m",
    "U_10M": "Wind at 10 m, eastward",
    "V_10M": "Wind at 10 m, northward",
    "VMAX_10M": "Strongest gust at 10 m",
    "PMSL": "Pressure at mean sea level",
    "PS": "Pressure at the surface",
    "TOT_PREC": "Precipitation since the start of the run",
    "RAIN_GSP": "Rain resolved by the grid, since the start of the run",
    "RAIN_CON": "Convective rain, since the start of the run",
    "SNOW_GSP": "Snow resolved by the grid, since the start of the run",
    "SNOW_CON": "Convective snow, since the start of the run",
    "CLCT": "Total cloud cover",
    "CLCL": "Low cloud cover",
    "CLCM": "Middle cloud cover",
    "CLCH": "High cloud cover",
    "CAPE_ML": "CAPE of the mixed layer",
    "DBZ_CMAX": "Strongest radar reflectivity in the column; d2 and d2-ruc",
    "WW": "Weather code of the WMO",
    "H_SNOW": "Snow depth",
    "T_G": "Temperature of the ground",
    "HZEROCL": "Height of the freezing level",
    "ASWDIR_S": "Direct solar radiation, mean since the start of the run",
    "ASWDIFD_S": "Diffuse solar radiation, mean since the start of the run",
    "TQV": "Water vapor in the column",
    "DUST_TOTAL_MC_VI": "Dust in the column; art and art-eu",
    "T": "Temperature; level in hPa",
    "U": "Wind, eastward; level in hPa",
    "V": "Wind, northward; level in hPa",
    "FI": "Geopotential; level in hPa",
    "RELHUM": "Relative humidity; level in hPa",
    "OMEGA": "Vertical velocity; level in hPa",
    "QV": "Specific humidity; model level",
    "CLC": "Cloud cover; model level",
    "W": "Vertical wind; model level",
    "P": "Pressure; model level",
    "T_SO": "Temperature of the soil; depth in m",
    "W_SO": "Water in the soil; depth in m",
    "HSURF": "Height of the ground; only step 0",
    "FR_LAND": "Part of each cell that is land; only step 0",
    "CLAT": "Latitude of the center of each cell; only step 0",
    "CLON": "Longitude of the center of each cell; only step 0",
}

_AI_VARIABLES = {
    **{
        name: _VARIABLES[name]
        for name in ("T_2M", "RELHUM_2M", "U_10M", "V_10M", "PMSL", "PS", "TOT_PREC")
    },
    "T": "Temperature; model level",
    "U": "Wind, eastward; model level",
    "V": "Wind, northward; model level",
    "QV": "Specific humidity; model level",
    "P": "Pressure; model level",
}


def _use_level(params: dict[str, Any], kind: str | None) -> None:
    """
    Check the options ``level`` and ``level_type``.

    *kind* is the type of level the variable normally has, or None.
    """
    variable, level = params["variable"], params.get("level")
    kind = params.get("level_type", kind)
    if kind is None:
        if level is not None:
            raise ValueError(
                f"{variable} is not known to have levels, so level={level!r} is not "
                "possible. If it does have them, choose their level_type as well."
            )
        return
    if level is None:
        raise ValueError(
            f"{variable} is on several levels, and each has its own file. "
            f"Choose one, such as {_EXAMPLES[kind]}."
        )
    try:
        number = float(level)  # The command line gives 0.02 as text.
    except (TypeError, ValueError):
        raise ValueError(f"level={level!r} is not a number.") from None
    params["level"] = int(number) if number.is_integer() else number


def _source(
    folder: str,
    date: datetime,
    step: int,
    params: Mapping[str, Any],
    kind: str | None = None,
    minute: int = 0,
) -> dict[str, Source]:
    """Return the address of one field."""
    path = f"{folder}/p/{params['variable']}"
    kind = params.get("level_type", kind)
    if kind is not None:
        level = params["level"]
        if kind == "pressure":
            level = round(level * 100)  # In Pa.
        elif kind == "soil":
            level = float(level)  # The surface is 0.0.
        path += f"/lvt1/{_FOLDERS[kind]}/lv1/{level}"
    path += f"/r/{date:%Y-%m-%dT%H:%M}"
    if "member" in params:
        path += f"/e/{params['member']:02d}"
    path += f"/s/PT{step:03d}H{minute:02d}M.grib2"
    return mirrors(path, {"dwd": DWD}, index=[])


class ICON(HerbieModel):
    """
    ICON, the weather model of the German weather service (DWD).

    Each file has one field, so choose the ``variable`` and, if it has any, the
    ``level``. The server keeps the runs of the last 24 hours.

    The fields are not on a regular grid, but on the triangles of the model: a
    field is one long row of cells, the dimension ``values`` in xarray. Their
    latitudes and longitudes are fields of their own, ``CLAT`` and ``CLON``.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC): 00, 06, 12 and 18 UTC, every 3
        hours for ``eu`` and ``d2``, and every hour for ``d2-ruc``.
    step : int, default 0
        Forecast lead time in hours. It goes to 180 for ``global`` (120 at 06 and
        18 UTC), 120 for ``eu`` (51 at 03, 09, 15 and 21 UTC), 48 for ``d2`` and
        27 for ``d2-ruc``. Late steps are 3 hours apart.
    product : str, default 'global'
        ``'global'``  The world, 13 km (ensemble: 26 km).
        ``'eu'``      Europe, 6.5 km (ensemble: 13 km).
        ``'d2'``      Germany and its neighbors, 2 km.
        ``'d2-ruc'``  The same area; a new run with new observations every hour.
        ``'art'``     The world, with mineral dust (ICON-ART).
        ``'art-eu'``  Europe, with mineral dust.
    variable : str, default 'T_2M'
        DWD's name of the variable, in upper or lower case. Those in the list are
        only the most common; the server has all of them.
    level : float, optional
        For variables that have levels: pressure in hPa, number of the model level
        (1 is the highest), or depth in the soil in m. The ensembles, and some
        variables, only have a few of the levels.
    level_type : {'pressure', 'model', 'soil', 'height', 'echo'}, optional
        Type of the level. It is only needed if a variable has two types, and you
        want the other one: ``T``, ``U`` and ``V`` are read on pressure levels
        (model levels for ``art``), and ``CLC``, ``QV`` and ``W`` on model levels.
    member : int, optional
        Member of the ensemble: 1–40 for ``global`` and ``eu``, 1–20 for ``d2`` and
        ``d2-ruc``, 1–10 for ``art`` and ``art-eu``. Without it you get the single
        forecast, which has a finer grid for ``global`` and ``eu``.
    minute : int, default 0
        Minutes after the step. Some variables, such as ``TOT_PREC``, are there
        every 15 minutes for ``d2``, and every 5 minutes for ``d2-ruc``.

    Examples
    --------
    >>> ICON.latest(step=12).xarray()  # Temperature at 2 m
    >>> ICON.latest(step=12, product="eu", variable="T", level=850).xarray()
    >>> ICON.latest(product="d2", variable=["CLAT", "CLON"]).download()

    References
    ----------
    * https://www.dwd.de/EN/ourservices/opendata/opendata.html
    * https://www.dwd.de/DWD/forschung/nwv/fepub/icon_database_main.pdf
    """

    MODEL_NAME = "ICON"
    MODEL_DESCRIPTION = "German (DWD) global and regional model, with ensembles"
    MODEL_ORIGIN = "DWD"
    MODEL_TYPES = ("Global", "Regional")
    MODEL_WEBSITES = {
        "About the model": "https://www.dwd.de/EN/research/weatherforecasting/num_modelling/01_num_weather_prediction_modells/icon_description.html",
        "Variables": "https://www.dwd.de/DWD/forschung/nwv/fepub/icon_database_main.pdf",
        "DWD open data": "https://www.dwd.de/EN/ourservices/opendata/opendata.html",
    }

    CYCLES = (0, 6, 12, 18)

    PARAMS = {
        "product": {
            "default": "global",
            "valid": ["global", "eu", "d2", "d2-ruc", "art", "art-eu"],
            "descriptions": {
                "global": "The world, 13 km (ensemble: 26 km)",
                "eu": "Europe, 6.5 km (ensemble: 13 km)",
                "d2": "Germany and its neighbors, 2 km",
                "d2-ruc": "Germany and its neighbors, 2 km, a new run every hour",
                "art": "The world, with mineral dust (ICON-ART)",
                "art-eu": "Europe, with mineral dust (ICON-ART)",
            },
        },
        "variable": {
            "default": "T_2M",
            "help": "DWD's name of the variable",
            "descriptions": _VARIABLES,
        },
        "level": {
            "default": None,
            "help": "Pressure in hPa, number of the model level, or depth in m",
        },
        "level_type": {
            "default": None,
            "help": "Only needed if a variable has two types of levels",
            "valid": ["pressure", "model", "soil", "height", "echo"],
            "descriptions": {
                "pressure": "Pressure in hPa",
                "model": "Number of the model level; 1 is the highest",
                "soil": "Depth in m",
                "height": "Depth of the layer above the ground, in m",
                "echo": "Radar reflectivity in dBZ, for ECHOTOP",
            },
        },
        "member": {
            "default": None,
            "help": "Member of the ensemble; the single forecast if not set",
            "valid": range(1, 41),
        },
        "minute": {
            "default": 0,
            "help": "Minutes after the step, for some variables: every 15 minutes "
            "for d2, every 5 minutes for d2-ruc",
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["global", "eu", "d2", "d2-ruc", "art", "art-eu"] | None = None,
        variable: str | None = None,
        level: float | None = None,
        level_type: Literal["pressure", "model", "soil", "height", "echo"]
        | None = None,
        member: int | None = None,
        minute: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            product=product,
            variable=variable,
            level=level,
            level_type=level_type,
            member=member,
            minute=minute,
            **common,
        )

    @property
    def valid_date(self) -> datetime:
        """The time the forecast is for: the run, the lead time and the minutes."""
        return super().valid_date + timedelta(minutes=self.params["minute"])

    def _usual_level_type(self) -> str | None:
        """Return the type of level of the variable if none was chosen."""
        variable = self.params["variable"]
        if self.params["product"] in ("art", "art-eu") and variable in ("T", "U", "V"):
            return "model"
        return _LEVEL_TYPE.get(variable)

    def _validate_params(self) -> None:
        product, minute = self.params["product"], self.params["minute"]
        if self.params["variable"].islower():
            self.params["variable"] = self.params["variable"].upper()
        _use_level(self.params, self._usual_level_type())

        members = {"global": 40, "eu": 40, "d2": 20, "d2-ruc": 20}.get(product, 10)
        if self.params.get("member", 1) > members:
            raise ValueError(f"The ensemble of {product!r} has members 1 to {members}.")
        if minute not in range(0, 60, {"d2": 15, "d2-ruc": 5}.get(product, 60)):
            raise ValueError(
                f"minute={minute} is not possible for {product!r}. 'd2' has files "
                "every 15 minutes, 'd2-ruc' every 5 minutes, and the others none "
                "between the hours."
            )

    def _cycles(self) -> Sequence[int]:
        product = self.params["product"]
        if product == "d2-ruc":
            return range(24)
        if product == "d2" or (product == "eu" and "member" not in self.params):
            return range(0, 24, 3)
        return self.CYCLES

    def _steps(self) -> Sequence[int]:
        product, variable = self.params["product"], self.params["variable"]
        ensemble, hour = "member" in self.params, self.date.hour
        if variable in _ONLY_FIRST:
            return (0,)
        if product == "d2-ruc":
            return range(28)
        if product == "d2":
            return range(49)
        if product in ("eu", "art-eu"):
            if hour % 6:
                return range(52)
            if product == "eu" and not ensemble and variable in _EVERY_HOUR:
                return range(121)
        elif ensemble and hour % 12:
            return range(0, 121, 6)
        last = 120 if hour % 12 or product in ("eu", "art-eu") else 180
        # Every hour at first, and every 3 hours after that.
        hourly = 75 if ensemble else 51 if product == "art-eu" else 78
        return [*range(hourly + 1), *range(hourly + 3, last + 1, 3)]

    def _build_sources(self) -> Mapping[str, Source]:
        product = self.params["product"]
        folder = "icon" if product == "global" else f"icon-{product}"
        if "member" in self.params:
            folder += "-eps"
        return _source(
            folder,
            self.date,
            self.step,
            self.params,
            self._usual_level_type(),
            self.params["minute"],
        )


class AICON(HerbieModel):
    """
    AICON, the global machine learning model of the German weather service (DWD).

    Each file has one field, so choose the ``variable`` and, for ``T``, ``U``,
    ``V``, ``QV`` and ``P``, the ``level``. The server keeps the runs of the last 24
    hours.

    The fields are on the triangles of the global ICON: a field is one long row of
    cells. Their latitudes and longitudes are the variables ``CLAT`` and ``CLON``
    of the class ``ICON``, with the product ``global``.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC): 00, 06, 12 or 18 UTC.
    step : int, default 0
        Forecast lead time in hours, every 3 hours to 180 (120 at 06 and 18 UTC).
    variable : str, default 'T_2M'
        DWD's name of the variable, in upper or lower case.
    level : int, optional
        Model level, from 1 (the highest) to 13.

    Examples
    --------
    >>> AICON.latest(step=24, variable="TOT_PREC").xarray()
    >>> AICON.latest(step=24, variable="T", level=13).xarray()

    References
    ----------
    * https://www.dwd.de/EN/ourservices/opendata/opendata.html
    """

    MODEL_NAME = "AICON"
    MODEL_DESCRIPTION = "German (DWD) global machine learning model"
    MODEL_ORIGIN = "DWD"
    MODEL_TYPES = ("Global", "AI")
    MODEL_WEBSITES = {
        "DWD open data": "https://www.dwd.de/EN/ourservices/opendata/opendata.html",
    }

    CYCLES = (0, 6, 12, 18)

    PARAMS = {
        "variable": {
            "default": "T_2M",
            "help": "DWD's name of the variable",
            "descriptions": _AI_VARIABLES,
        },
        "level": {
            "default": None,
            "help": "Model level, 1 to 13; only for T, U, V, QV and P",
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        variable: str | None = None,
        level: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, variable=variable, level=level, **common)

    def _level_type(self) -> str | None:
        on_levels = self.params["variable"] in ("T", "U", "V", "QV", "P")
        return "model" if on_levels else None

    def _validate_params(self) -> None:
        self.params["variable"] = self.params["variable"].upper()
        _use_level(self.params, self._level_type())

    def _steps(self) -> Sequence[int]:
        return range(0, 121 if self.date.hour % 12 else 181, 3)

    def _build_sources(self) -> Mapping[str, Source]:
        return _source("aicon", self.date, self.step, self.params, self._level_type())
