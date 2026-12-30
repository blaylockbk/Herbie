"""Climate Forecast System template for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

# The files of product="time_series" in December 2026.
_CFS_SERIES = {
    "chi200": "Velocity potential at 200 hPa",
    "chi850": "Velocity potential at 850 hPa",
    "cprat": "Convective precipitation rate",
    "csdlf": "Downward longwave flux, clear sky",
    "csdsf": "Downward shortwave flux at the surface, clear sky",
    "csusf": "Upward shortwave flux at the surface, clear sky",
    "dlwsfc": "Downward longwave radiation at the surface",
    "dswsfc": "Downward shortwave radiation at the surface",
    "gflux": "Ground heat flux",
    "icecon": "Sea ice cover",
    "icethk": "Sea ice thickness",
    "ipv450": "Potential vorticity at 450 K",
    "ipv550": "Potential vorticity at 550 K",
    "ipv650": "Potential vorticity at 650 K",
    "lhtfl": "Latent heat flux",
    "nddsf": "Near infrared diffuse downward solar flux",
    "ocndt10c": "Depth of the 10 °C isotherm in the ocean",
    "ocndt15c": "Depth of the 15 °C isotherm in the ocean",
    "ocndt2.5c": "Depth of the 2.5 °C isotherm in the ocean",
    "ocndt20c": "Depth of the 20 °C isotherm in the ocean",
    "ocndt25c": "Depth of the 25 °C isotherm in the ocean",
    "ocndt28c": "Depth of the 28 °C isotherm in the ocean",
    "ocndt5c": "Depth of the 5 °C isotherm in the ocean",
    "ocnheat": "Ocean heat content",
    "ocnmld": "Ocean mixed layer depth",
    "ocnsal15": "Salinity 15 m below the sea surface",
    "ocnsal5": "Salinity 5 m below the sea surface",
    "ocnsild": "Depth of the ocean surface isothermal layer",
    "ocnslh": "Sea level height",
    "ocnsst": "Ocean temperature 5 m below the surface",
    "ocnt15": "Ocean potential temperature 15 m below the surface",
    "ocntchp": "Tropical cyclone heat potential",
    "ocnu15": "Ocean current, u-component at 15 m depth",
    "ocnu5": "Ocean current, u-component at 5 m depth",
    "ocnv15": "Ocean current, v-component at 15 m depth",
    "ocnv5": "Ocean current, v-component at 5 m depth",
    "ocnvv55": "Ocean vertical velocity at 55 m depth",
    "prate": "Precipitation rate",
    "pressfc": "Surface pressure",
    "prmsl": "Mean sea level pressure",
    "psi200": "Stream function at 200 hPa",
    "psi850": "Stream function at 850 hPa",
    "pwat": "Precipitable water",
    "q2m": "Specific humidity at 2 m",
    "q500": "Specific humidity at 500 hPa",
    "q700": "Specific humidity at 700 hPa",
    "q850": "Specific humidity at 850 hPa",
    "q925": "Specific humidity at 925 hPa",
    "runoff": "Surface water runoff",
    "shtfl": "Sensible heat flux",
    "snohf": "Snow phase change heat flux",
    "soilm1": "Volumetric soil moisture, 0-0.1 m below ground",
    "soilm2": "Volumetric soil moisture, 0.1-0.4 m below ground",
    "soilm3": "Volumetric soil moisture, 0.4-1 m below ground",
    "soilm4": "Volumetric soil moisture, 1-2 m below ground",
    "soilt1": "Soil temperature, 0-0.1 m below ground",
    "t1000": "Temperature at 1000 hPa",
    "t2": "Temperature at 2 hPa",
    "t200": "Temperature at 200 hPa",
    "t250": "Temperature at 250 hPa",
    "t50": "Temperature at 50 hPa",
    "t500": "Temperature at 500 hPa",
    "t700": "Temperature at 700 hPa",
    "t850": "Temperature at 850 hPa",
    "tcdcclm": "Total cloud cover",
    "tmax": "Maximum temperature at 2 m",
    "tmin": "Minimum temperature at 2 m",
    "tmp2m": "Temperature at 2 m",
    "tmphy1": "Temperature at hybrid level 1",
    "tmpsfc": "Surface temperature",
    "ulwsfc": "Upward longwave radiation at the surface",
    "ulwtoa": "Upward longwave radiation at the top of the atmosphere",
    "uswsfc": "Upward shortwave radiation at the surface",
    "uswtoa": "Upward shortwave radiation at the top of the atmosphere",
    "vddsf": "Visible diffuse downward solar flux",
    "vvel500": "Vertical velocity at 500 hPa",
    "weasd": "Snow depth as water",
    "wnd1000": "Wind at 1000 hPa",
    "wnd10m": "Wind at 10 m",
    "wnd200": "Wind at 200 hPa",
    "wnd250": "Wind at 250 hPa",
    "wnd500": "Wind at 500 hPa",
    "wnd700": "Wind at 700 hPa",
    "wnd850": "Wind at 850 hPa",
    "wnd925": "Wind at 925 hPa",
    "wndstrs": "Wind stress at the surface",
    "z1000": "Geopotential height at 1000 hPa",
    "z200": "Geopotential height at 200 hPa",
    "z500": "Geopotential height at 500 hPa",
    "z700": "Geopotential height at 700 hPa",
    "z850": "Geopotential height at 850 hPa",
}


class CFS(HerbieModel):
    """
    NOAA Climate Forecast System (CFS).

    Seasonal forecast model at ~100-km resolution.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours.
    product : {'time_series', '6_hourly', 'monthly_means'}, default '6_hourly'

        ``'6_hourly'``       Every 6 hours, one file per lead time.
        ``'monthly_means'``  One file per month; ``step`` is not used.
        ``'time_series'``    One variable for all lead times; ``step`` is not used.
    member : int, default 1
        Ensemble member (1–4).
    kind : {'pgbf', 'flxf', 'ocnh', 'ocnf', 'ipvf'}, default 'pgbf'
        Kind of file, for ``'6_hourly'`` and ``'monthly_means'``. ``'ocnh'``
        only exists as monthly means.
    variable : str, default 'tmp2m'
        Name of the variable, for ``'time_series'``; ``herbie list cfs``
        lists them.
    month : int, default 1
        For ``'monthly_means'``: 1 is the month of the run, 2 the next one.
    hour : {0, 6, 12, 18}, optional
        For ``'monthly_means'``: the mean at this hour only.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/cfs/
    * https://registry.opendata.aws/noaa-cfs/
    """

    MODEL_NAME = "CFS"
    MODEL_DESCRIPTION = "NOAA Climate Forecast System"
    MODEL_ORIGIN = "NOAA"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/cfs/",
        "About the model": "https://cfs.ncep.noaa.gov/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-cfs/",
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/climate-forecast-system",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2018, 10, 31)

    PARAMS = {
        "product": {
            "default": "6_hourly",
            "valid": ["time_series", "6_hourly", "monthly_means"],
            "descriptions": {
                "time_series": "All lead times, every 6 hours, of one variable",
                "6_hourly": "All variables of one lead time",
                "monthly_means": "All variables, averaged over one month",
            },
        },
        "member": {
            "help": "Ensemble member",
            "default": 1,
            "valid": [1, 2, 3, 4],
        },
        "kind": {
            "help": "Kind of file; not used for time_series",
            "default": "pgbf",
            "valid": ["flxf", "pgbf", "ocnh", "ocnf", "ipvf"],
            "descriptions": {
                "flxf": "Surface / radiative fluxes",
                "pgbf": "3D pressure-level fields, 1°",
                "ocnh": "3D ocean data, 0.5°; only monthly_means",
                "ocnf": "3D ocean data, 1°",
                "ipvf": "3D isentropic-level fields, 1°",
            },
        },
        "variable": {
            "help": "Name of the file; only for time_series",
            "default": "tmp2m",
            "descriptions": _CFS_SERIES,
        },
        "month": {
            "help": (
                "1 is the month of the run, 2 the next; a run has about 7; "
                "only for monthly_means"
            ),
            "default": 1,
            "valid": range(1, 11),
        },
        "hour": {
            "help": (
                "Mean at this hour (UTC) only, instead of all hours; "
                "only for monthly_means"
            ),
            "default": None,
            "valid": [0, 6, 12, 18],
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["time_series", "6_hourly", "monthly_means"] | None = None,
        member: int | None = None,
        kind: Literal["flxf", "pgbf", "ocnh", "ocnf", "ipvf"] | None = None,
        variable: str | None = None,
        month: int | None = None,
        hour: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            product=product,
            member=member,
            kind=kind,
            variable=variable,
            month=month,
            hour=hour,
            **common,
        )

    def _steps(self) -> Sequence[int] | None:
        if self.params["product"] != "6_hourly":
            return None  # These files hold all lead times, or a month.
        first = 6 if self.params["kind"] == "ocnf" else 0
        if self.params["member"] == 1:
            # To the end of the sixth month after the one of the run.
            months = self.date.year * 12 + self.date.month - 1 + 7
            end = datetime(months // 12, months % 12 + 1, 1)
            last = int((end - self.date).total_seconds() // 3600)
        else:
            last = 2448 if self.date.hour == 0 else 1080
        return range(first, last + 1, 6)

    def _validate_params(self) -> None:
        if self.params["kind"] == "ocnh" and self.params["product"] == "6_hourly":
            raise ValueError(
                "CFS kind='ocnh' only exists for product='monthly_means'. "
                "The 6-hourly ocean data are in kind='ocnf'."
            )

    def _build_sources(self) -> Mapping[str, Source]:
        d, kind = self.date, self.params["kind"]
        product, member = self.params["product"], f"{self.params['member']:02d}"
        if product == "time_series":
            variable = self.params["variable"]
            name = f"time_grib_{member}/{variable}.{member}.{d:%Y%m%d%H}.daily.grb2"
        elif product == "6_hourly":
            valid = f"{self.valid_date:%Y%m%d%H}"
            name = f"6hrly_grib_{member}/{kind}{valid}.{member}.{d:%Y%m%d%H}.grb2"
        else:
            months = d.year * 12 + d.month - 1 + self.params["month"] - 1
            month = f"{months // 12}{months % 12 + 1:02d}"
            hour = self.params.get("hour")
            end = "" if hour is None else f".{hour:02d}Z"
            name = (
                f"monthly_grib_{member}/{kind}.{member}.{d:%Y%m%d%H}.{month}."
                f"avrg.grib{end}.grb2"
            )
        return mirrors(
            f"cfs.{d:%Y%m%d/%H}/{name}",
            {
                "aws": aws("noaa-cfs-pds"),
                "nomads": f"{NOMADS}/cfs/prod",
            },
        )
