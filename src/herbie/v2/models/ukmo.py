"""
Met Office (United Kingdom) model templates for Herbie v2.

The files are NetCDF, with one variable each. See ``_netcdf.py``.

Models
------
UKMOGlobal  Global deterministic model  (10 km)
UKV         UK deterministic model      (2 km)

Data: https://registry.opendata.aws/met-office-global-deterministic/
      https://registry.opendata.aws/met-office-uk-deterministic/
License: CC BY-SA 4.0, British Crown copyright, the Met Office
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any, Unpack

from herbie.v2._hosts import aws
from herbie.v2._netcdf import NetCDFModel
from herbie.v2._sources import BucketSource, Source
from herbie.v2._typing import Common, DateLike, StepLike

_PERIOD = re.compile(r"(.+?)(?:_(max|min|mean|accumulation))-PT(\d+)H")
_LEVELS = (
    ("_on_pressure_levels", "pressure levels"),
    ("_on_height_levels", "height levels"),
    ("_at_mean_sea_level", "mean sea level"),
    ("_at_screen_level", "screen level"),
    ("_at_tropopause", "tropopause"),
    ("_at_surface", "surface"),
    ("_surface", "surface"),
)
_WORDS = {"mean": "mean", "max": "max", "min": "min", "accumulation": "accumulated"}


def _parse_name(groups: dict[str, str]) -> dict[str, Any]:
    """
    Read what the name of a file tells.

    >>> _parse_name({"variable": "wind_gust_at_10m_max-PT01H"})["variable"]
    'wind_gust_at_10m_max_1h'
    """
    field = groups["variable"]
    name, statistic = field, None
    if match := _PERIOD.fullmatch(field):
        name, kind, hours = match[1], match[2], int(match[3])
        field = f"{name}_{kind}_{hours}h"
        statistic = f"{_WORDS[kind]} over {hours} h"
    level = next((text for part, text in _LEVELS if part in name), None)
    if match := re.search(r"_at_(\d+)m$", name):
        level = f"{match[1]} m above ground"
    elif re.match("precipitation|rainfall|snowfall|hail_fall|snow_depth", name):
        level = "surface"
    return {"variable": field, "level": level, "statistic": statistic}


_FIRST_RUN = datetime(2024, 1, 1)
_KEEPS = timedelta(days=730)


def _met_office(model: NetCDFModel, folder: str) -> dict[str, Source]:
    """Return the files of a run and lead time."""
    minutes = int(model._lead.total_seconds() // 60)
    lead = f"PT{minutes // 60:04d}H{minutes % 60:02d}M"
    # The first time in the name of a file is the one that it is for.
    prefix = (
        f"{folder}/{model.date:%Y%m%dT%H%MZ}/{model.valid_date:%Y%m%dT%H%MZ}-{lead}-"
    )
    return {
        "aws": BucketSource(
            bucket=aws("met-office-atmospheric-model-data"),
            prefix=prefix,
            file_pattern=rf".*-{lead}-(?P<variable>[\w-]+)\.nc",
            parse_metadata=_parse_name,
        )
    }


_PRESSURE = (
    *(1000, 975, 950, 925, 900, 850, 800, 750, 700, 650, 600, 550, 500, 450, 400),
    *(375, 350, 325, 300, 275, 250, 225, 200, 175, 150, 125, 100, 70, 50, 40, 30),
    *(20, 10),
)
_HEIGHT = (
    *(5, 10, 20, 30, 40, 50, 60, 75, *range(100, 301, 25), 350, 400, 450, 500),
    *(600, 700, 800, 900, *range(1000, 4001, 125), 4500, 5000, 5500, 6000, 6750),
    7500,
)
_CLOUD_HEIGHT = (
    *(5, 10, 20, 30, 50, 75, *range(100, 301, 50), *range(400, 801, 100)),
    *(*range(1000, 4001, 250), 4500, 5000, 5500, 6000),
)


class UKMOGlobal(NetCDFModel):
    """
    Met Office global deterministic model.

    10-km global forecasts of the Unified Model, as NetCDF files with one variable
    each. Files stay on AWS for about two years.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC). Runs at 00, 06, 12 and 18.
    step : int, default 0
        Forecast lead time in hours. The runs at 00 and 12 go to 168, those at 06
        and 18 to 69. Every hour until 54, every 3 until 144, then every 6.

    Notes
    -----
    The data is licensed under CC BY-SA 4.0. Say that it is from the Met Office if
    you publish something made with it.

    References
    ----------
    * https://registry.opendata.aws/met-office-global-deterministic/

    Examples
    --------
    >>> H = UKMOGlobal("2026-12-28", step=6)
    >>> ds = H.xarray(":temperature_on_pressure_levels:", sel={"level": 500})
    """

    MODEL_NAME = "UKMOGlobal"
    MODEL_ORIGIN = "Met Office"
    MODEL_TYPES = ("Global",)
    MODEL_DESCRIPTION = "Met Office Global Deterministic Model"
    MODEL_WEBSITES = {
        "About the data": "https://registry.opendata.aws/met-office-global-deterministic/",
        "Met Office": "https://www.metoffice.gov.uk/research/approach/modelling-systems/unified-model",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = _FIRST_RUN
    KEEPS = _KEEPS
    LEVELS = {
        "pressure levels": (*_PRESSURE, 5, 2, 1, 0.4),
        "relative_humidity_on_pressure_levels": _PRESSURE,
        "wind_vertical_velocity_on_pressure_levels": _PRESSURE,
        "wet_bulb_potential_temperature_on_pressure_levels": _PRESSURE[:-6],
        "height levels": _CLOUD_HEIGHT,
    }

    def __init__(
        self, date: DateLike, step: StepLike = None, **common: Unpack[Common]
    ) -> None:
        super().__init__(date, step, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        return _met_office(self, "global-deterministic-10km")

    def _steps(self) -> Sequence[int]:
        steps = [*range(55), *range(57, 145, 3), *range(150, 169, 6)]
        last = 168 if self.date.hour in (0, 12) else 69
        return [step for step in steps if step <= last]


class UKV(NetCDFModel):
    """
    Met Office UK deterministic model (UKV).

    2-km forecasts for the UK and Ireland, as NetCDF files with one variable each.
    Files stay on AWS for about two years.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC). It runs every hour.
    step : int, default 0
        Forecast lead time in hours. The runs at 03 and 15 go to 120, those at 00,
        06, 09, 12, 18 and 21 to 54, and the others to 12.
    minute : {0, 15, 30, 45}, default 0
        Minutes after ``step``. Some variables near the ground, such as rain rate,
        are there every 15 minutes until 54 hours.

    Notes
    -----
    The data is licensed under CC BY-SA 4.0. Say that it is from the Met Office if
    you publish something made with it.

    References
    ----------
    * https://registry.opendata.aws/met-office-uk-deterministic/

    Examples
    --------
    >>> H = UKV("2026-12-28", step=6)
    >>> rain = UKV("2026-12-28", step=6, minute=15).xarray(":precipitation_rate:")
    """

    MODEL_NAME = "UKV"
    MODEL_ORIGIN = "Met Office"
    MODEL_TYPES = ("Regional",)
    MODEL_DESCRIPTION = "Met Office UK Deterministic Model"
    MODEL_WEBSITES = {
        "About the data": "https://registry.opendata.aws/met-office-uk-deterministic/",
        "Met Office": "https://www.metoffice.gov.uk/research/approach/modelling-systems/unified-model",
    }

    FIRST_RUN = _FIRST_RUN
    KEEPS = _KEEPS
    LEVELS = {
        "pressure levels": _PRESSURE,
        "wet_bulb_potential_temperature_on_pressure_levels": (850, 700, 500),
        "height levels": _HEIGHT,
        "cloud_amount_on_height_levels": _CLOUD_HEIGHT,
    }

    PARAMS = {
        "minute": {
            "default": 0,
            "valid": [0, 15, 30, 45],
            "help": "Minutes after the lead time; only a few variables have them.",
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        minute: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, minute=minute, **common)

    @property
    def valid_date(self) -> datetime:
        """The time the forecast is for: the run plus the lead time."""
        return super().valid_date + timedelta(minutes=self.params["minute"])

    def _build_sources(self) -> Mapping[str, Source]:
        return _met_office(self, "uk-deterministic-2km")

    def _steps(self) -> Sequence[int]:
        hour = self.date.hour
        last = 120 if hour in (3, 15) else 54 if hour % 3 == 0 else 12
        if self.params["minute"]:
            return range(min(last, 54))
        return range(last + 1)
