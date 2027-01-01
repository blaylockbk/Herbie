"""Templates of NOAA's air quality models for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

_BUCKET = aws("noaa-nws-naqfc-pds")
_GRIDS = {"conus": ("CS", 227), "alaska": ("AK", 198), "hawaii": ("HI", 196)}
_DOMAINS = {
    "conus": "Continental US, 5 km",
    "alaska": "Alaska, 6 km",
    "hawaii": "Hawaii, 2.5 km",
}
_WEBSITES = {
    "AWS Open Data": "https://registry.opendata.aws/noaa-nws-naqfc-pds/",
    "Forecast maps": "https://airquality.weather.gov/",
}


class AQM(HerbieModel):
    """
    National air quality forecast of ozone and fine particles (AQM).

    Each file has one quantity for all lead times, to 72 hours. The hour is
    part of each field, so select it with a search.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 06 or 12 UTC.
    product : str, default 'ave_1hr_o3'
        ``'ave_1hr_o3'``     Ozone, mean of each hour.
        ``'ave_8hr_o3'``     Ozone, mean of 8 hours.
        ``'max_1hr_o3'``     Ozone, highest 1-hour mean of each day.
        ``'max_8hr_o3'``     Ozone, highest 8-hour mean of each day.
        ``'ave_1hr_pm25'``   Fine particles (PM2.5), mean of each hour.
        ``'ave_24hr_pm25'``  Fine particles, mean of each day.
        ``'max_1hr_pm25'``   Fine particles, highest 1-hour mean of each day.
    domain : {'conus', 'alaska', 'hawaii'}, default 'conus'
        Alaska and Hawaii start on 2024-05-14.
    bias_corrected : bool, default False
        Forecast corrected with recent observations. Only for CONUS.

    Examples
    --------
    >>> H = AQM("2026-12-22 12:00", product="max_8hr_o3", bias_corrected=True)

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/aqm/
    * https://registry.opendata.aws/noaa-nws-naqfc-pds/
    """

    MODEL_NAME = "AQM"
    MODEL_DESCRIPTION = "NOAA air quality forecast of ozone and fine particles"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/aqm/",
        **_WEBSITES,
    }

    CYCLES = (6, 12)
    FIRST_RUN = datetime(2020, 1, 1)

    PARAMS = {
        "product": {
            "default": "ave_1hr_o3",
            "valid": [
                "ave_1hr_o3",
                "ave_8hr_o3",
                "max_1hr_o3",
                "max_8hr_o3",
                "ave_1hr_pm25",
                "ave_24hr_pm25",
                "max_1hr_pm25",
            ],
            "descriptions": {
                "ave_1hr_o3": "Ozone, mean of each hour",
                "ave_8hr_o3": "Ozone, mean of 8 hours",
                "max_1hr_o3": "Ozone, highest 1-hour mean of each day",
                "max_8hr_o3": "Ozone, highest 8-hour mean of each day",
                "ave_1hr_pm25": "Fine particles (PM2.5), mean of each hour",
                "ave_24hr_pm25": "Fine particles, mean of each day",
                "max_1hr_pm25": "Fine particles, highest 1-hour mean of each day",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "alaska", "hawaii"],
            "descriptions": _DOMAINS,
        },
        "bias_corrected": {
            "help": "Corrected with recent observations; only for conus",
            "default": False,
            "valid": [False, True],
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "ave_1hr_o3",
            "ave_8hr_o3",
            "max_1hr_o3",
            "max_8hr_o3",
            "ave_1hr_pm25",
            "ave_24hr_pm25",
            "max_1hr_pm25",
        ]
        | None = None,
        domain: Literal["conus", "alaska", "hawaii"] | None = None,
        bias_corrected: bool | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            product=product,
            domain=domain,
            bias_corrected=bias_corrected,
            **common,
        )

    def _validate_params(self) -> None:
        if self.params["bias_corrected"] and self.params["domain"] != "conus":
            raise ValueError("AQM bias_corrected=True is only available for 'conus'.")

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        if self.params["domain"] != "conus" and self.date < datetime(2024, 5, 14):
            reasons.append("Alaska and Hawaii start on 2024-05-14.")
        return reasons

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        area, grid = _GRIDS[self.params["domain"]]
        product = self.params["product"]
        if self.params["bias_corrected"]:
            product += "_bc"
        version = 5 + (d >= datetime(2021, 7, 20)) + (d >= datetime(2024, 5, 14))
        name = f"aqm.t{d:%H}z.{product}"
        return {
            **mirrors(
                f"AQMv{version}/{area}/{d:%Y%m%d/%H}/{name}.{d:%Y%m%d}.{grid}.grib2",
                {"aws": _BUCKET},
                index=[],
            ),
            **mirrors(
                f"aqm.{d:%Y%m%d/%H}/{name}.{grid}.grib2",
                {"nomads": f"{NOMADS}/aqm/prod"},
                index=[],
            ),
        }


class Smoke(HerbieModel):
    """
    Smoke of wildfires, near the ground and in the column.

    The operational smoke forecast of the National Weather Service: from
    HYSPLIT until 28 June 2022 and from the RAP since then. Each file has all
    lead times. ``HRRR`` and ``RRFS`` also forecast smoke, at 3 km.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 03 UTC, and 06 UTC until 28 June
        2022.
    product : {'surface', 'column'}, default 'surface'
        Mean of each hour near the ground, or in the whole column. HYSPLIT gives
        the logarithm (base 10) of µg/m³ in the lowest 100 m and 5 km.
    domain : {'conus', 'alaska', 'hawaii'}, default 'conus'
        Area.

    References
    ----------
    * https://registry.opendata.aws/noaa-nws-naqfc-pds/
    * https://airquality.weather.gov/
    """

    MODEL_NAME = "Smoke"
    MODEL_DESCRIPTION = "Smoke forecast from the RAP, and before that HYSPLIT"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = _WEBSITES

    FIRST_RUN = datetime(2020, 1, 1)

    PARAMS = {
        "product": {
            "default": "surface",
            "valid": ["surface", "column"],
            "descriptions": {
                "surface": "Smoke near the ground",
                "column": "Smoke in the whole column",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "alaska", "hawaii"],
            "descriptions": _DOMAINS,
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["surface", "column"] | None = None,
        domain: Literal["conus", "alaska", "hawaii"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, domain=domain, **common)

    def _from_hysplit(self) -> bool:
        return self.date < datetime(2022, 6, 29)

    def _cycles(self) -> Sequence[int]:
        return (6,) if self._from_hysplit() else (3,)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        area, grid = _GRIDS[self.params["domain"]]
        kind = {"surface": "SfcSmoke", "column": "ColSmoke"}[self.params["product"]]
        if self._from_hysplit():
            folder, start = "HYSPLIT_Smoke", "hsp"
            kind = f"ave_1hr_{kind}"
        else:
            folder, start = "RAP_Smoke", "rap"
            kind = f"1hr_{kind}"
        name = f"{start}.t{d:%H}z.{kind}.{d:%Y%m%d}.{grid}.grib2"
        sources = mirrors(
            f"{folder}/{area}/{d:%Y%m%d/%H}/{name}", {"aws": _BUCKET}, index=[]
        )
        if not self._from_hysplit():
            layer = "sfc" if self.params["product"] == "surface" else "pbl"
            sources |= mirrors(
                f"rap.{d:%Y%m%d}/rap_smoke{area}.t{d:%H}z.{layer}.1hr_{grid}.grib2",
                {"nomads": f"{NOMADS}/rap/prod"},
                index=[],
            )
        return sources


class Dust(HerbieModel):
    """
    Wind-blown dust over the continental US, from HYSPLIT.

    Each file has all lead times. AWS has the runs from 2020 to 8 October 2022
    and NOMADS those of the last two days.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 06 or 12 UTC.
    product : {'surface', 'column'}, default 'surface'
        Mean of each hour in the lowest 100 m, or in the lowest 5 km. The unit
        is the logarithm (base 10) of µg/m³.
    grid : {'227', 'latlon'}, default '227'
        NCEP's grid 227 (5 km, Lambert), or latitude and longitude (0.1°), which
        only NOMADS has.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/hysplit/
    * https://registry.opendata.aws/noaa-nws-naqfc-pds/
    """

    MODEL_NAME = "Dust"
    MODEL_DESCRIPTION = "Forecast of wind-blown dust from HYSPLIT"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hysplit/",
        **_WEBSITES,
    }

    CYCLES = (6, 12)
    FIRST_RUN = datetime(2020, 1, 1)

    PARAMS = {
        "product": {
            "default": "surface",
            "valid": ["surface", "column"],
            "descriptions": {
                "surface": "Dust in the lowest 100 m",
                "column": "Dust in the lowest 5 km",
            },
        },
        "grid": {
            "default": "227",
            "valid": ["227", "latlon"],
            "descriptions": {
                "227": "Lambert, 5 km",
                "latlon": "Latitude and longitude, 0.1°; only on NOMADS",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["surface", "column"] | None = None,
        grid: Literal["227", "latlon"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, grid=grid, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, surface = self.date, self.params["product"] == "surface"
        kind, layer = ("SfcDust", "sfc") if surface else ("ColDust", "pbl")
        lambert = self.params["grid"] == "227"
        nomads = mirrors(
            f"dustcs.{d:%Y%m%d}/dustcs.t{d:%H}z.{layer}.1hr"
            f"{'_227' if lambert else ''}.grib2",
            {"nomads": f"{NOMADS}/hysplit/prod"},
            index=[],
        )
        if not lambert:
            return nomads
        name = f"hsp.t{d:%H}z.ave_1hr_{kind}.{d:%Y%m%d}.227.grib2"
        return {
            **mirrors(
                f"HYSPLIT_Dust/CS/{d:%Y%m%d/%H}/{name}", {"aws": _BUCKET}, index=[]
            ),
            **nomads,
        }
