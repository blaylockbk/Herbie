"""RAP model templates for Herbie v2: current data and the NCEI archive."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, azure, google, mirrors
from herbie.v2._sources import GribSource, Source
from herbie.v2._typing import Common, DateLike, StepLike


class RAP(HerbieModel):
    """
    NOAA Rapid Refresh (RAP).

    13-km hourly mesoscale model covering North America.  Initialized
    every hour with forecasts to 21 h (51 h for the 03 and 15 UTC
    cycles).

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int or str, default 0
        Forecast lead time in hours (0–21, or 0–51 for 03/15Z).
    product : str, default 'awp130pgrb'
        Output grid and level type:

        ``'awp130pgrb'``  CONUS pressure levels; 13-km.
        ``'awp252pgrb'``  CONUS pressure levels; 20-km.
        ``'wrfprs'``      Full domain pressure levels; 13-km.
        ``'wrfnat'``      Full domain native levels; 13-km.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/rap/
    * https://registry.opendata.aws/noaa-rap/
    """

    MODEL_NAME = "RAP"
    MODEL_DESCRIPTION = "NOAA Rapid Refresh — CONUS"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/rap/",
        "NOAA GSL": "https://rapidrefresh.noaa.gov/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/rap.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-rap/",
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/rapid-refresh-update",
    }

    FIRST_RUN = datetime(2021, 2, 22)

    PARAMS = {
        "product": {
            "default": "awp130pgrb",
            "valid": [
                "awp130pgrb",
                "awp252pgrb",
                "awp236pgrb",
                "awp130bgrb",
                "awp252bgrb",
                "wrfprs",
                "wrfnat",
                "awip32",
                "awp242",
                "awp200",
                "awp243",
                "wrfmsl",
            ],
            "descriptions": {
                "awp130pgrb": "CONUS pressure levels; 13-km resolution",
                "awp252pgrb": "CONUS pressure levels; 20-km resolution",
                "awp236pgrb": "CONUS pressure levels; 40-km resolution",
                "awp130bgrb": "CONUS native levels; 13-km resolution",
                "awp252bgrb": "CONUS native levels; 20-km resolution",
                "wrfprs": "Full domain pressure levels; 13-km",
                "wrfnat": "Full domain native levels; 13-km",
                "awip32": "North American Master Grid; 32-km",
                "awp242": "Alaska quadruple resolution; 11-km",
                "awp200": "Puerto Rico pressure levels; 16-km",
                "awp243": "Eastern North America; 0.4°",
                "wrfmsl": "WRFMSL; 13-km",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "awp130pgrb",
            "awp252pgrb",
            "awp236pgrb",
            "awp130bgrb",
            "awp252bgrb",
            "wrfprs",
            "wrfnat",
            "awip32",
            "awp242",
            "awp200",
            "awp243",
            "wrfmsl",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        return range(52 if self.date.hour in (3, 9, 15, 21) else 22)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        return mirrors(
            f"rap.{d:%Y%m%d}/rap.t{d:%H}z.{product}f{self.step:02d}.grib2",
            {
                "aws": aws("noaa-rap-pds"),
                "nomads": f"{NOMADS}/rap/prod",
                "google": google("rapid-refresh"),
                "azure": azure("noaarap", "rap"),
            },
        )


class RAPHistorical(HerbieModel):
    """
    NOAA RAP and RUC archive at NCEI.

    The Rapid Update Cycle (RUC) from 2002 to April 2012, and the Rapid Refresh
    (RAP) since then, up to a few days ago. Some periods are missing, mostly for
    forecasts.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours. Analyses have steps 0 and 1.
    product : {'analysis', 'forecast'}, default 'analysis'
    grid : {'252', '130', '236', '211'}, default '252'
        Grid of the file:

        ``'252'``  20 km; the most complete part of the archive.
        ``'130'``  13 km; analyses since about 2007.
        ``'236'``  40 km; RUC forecasts of the early years.
        ``'211'``  80 km; RUC forecasts of the early years.

    References
    ----------
    * https://www.ncei.noaa.gov/products/weather-climate-models/rapid-refresh-update
    """

    MODEL_NAME = "RAPHistorical"
    MODEL_DESCRIPTION = "NOAA Rapid Refresh and RUC — NCEI archive"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/rapid-refresh-update",
        "Files": "https://www.ncei.noaa.gov/oa/prod-model/index.html",
    }

    FIRST_RUN = datetime(2002, 5, 1)
    PARAMS = {
        "product": {
            "default": "analysis",
            "valid": ["analysis", "forecast"],
            "descriptions": {
                "analysis": "Analyses, with steps 0 and 1",
                "forecast": "Forecasts; several years are missing",
            },
        },
        "grid": {
            "default": "252",
            "valid": ["252", "130", "236", "211"],
            "aliases": {"20km": "252", "13km": "130", "40km": "236", "80km": "211"},
            "descriptions": {
                "252": "20 km; the most complete part of the archive",
                "130": "13 km; analyses since about 2007",
                "236": "40 km; RUC forecasts of the early years",
                "211": "80 km; RUC forecasts of the early years",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["analysis", "forecast"] | None = None,
        grid: Literal["252", "130", "236", "211", "20km", "13km", "40km", "80km"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, grid=grid, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product, grid = self.date, self.params["product"], self.params["grid"]
        archive = "https://www.ncei.noaa.gov/oa/prod-model/rapid-refresh/access"
        folder = f"{product}/{d:%Y%m/%Y%m%d}"
        run = f"{d:%Y%m%d_%H%M}_{self.step:03d}"

        if d >= datetime(2020, 5, 16):
            size = {"130": "13km", "252": "20km"}.get(grid, "")
            path = f"rap-{grid}-{size}/{folder}/rap_{grid}_{run}.grb2"
            return {"ncei": GribSource(f"{archive}/{path}", [".inv"])}

        if d >= datetime(2012, 5, 2):
            names = {"ncei": f"rap_{grid}_{run}.grb2"}
        elif grid == "211":
            names = {"ncei": f"ruc_211_{run}.grb"}
        elif product == "analysis":
            grib2 = grid == "130" or d >= datetime(2012, 2, 11)
            names = {
                "ncei": f"ruc2anl_{grid}_{run}.{'grb2' if grib2 else 'grb'}",
                # The same data under another name, in the first years.
                "ncei_ruc2": f"ruc2_{grid}_{run}.grb",
            }
        else:
            names = {"ncei": f"ruc2_{grid}_{run}.grb"}
        return {
            source: GribSource(
                f"{archive}/historical/{folder}/{name}",
                [".inv"],
                index_replaces_extension=True,
            )
            for source, name in names.items()
        }
