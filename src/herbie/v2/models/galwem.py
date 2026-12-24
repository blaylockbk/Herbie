"""Template of the US Air Force model for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class GALWEM(HerbieModel):
    """
    US Air Force global model (557th Weather Wing), as published on NOMADS.

    The Global Air-Land Weather Exploitation Model runs the Unified Model of
    the UK Met Office.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00 or 12 UTC.
    step : int, default 0
        Forecast lead time in hours (0–384 every 6).

    References
    ----------
    * https://nomads.ncep.noaa.gov/pub/data/nccf/com/557ww/prod/
    """

    MODEL_NAME = "GALWEM"
    MODEL_DESCRIPTION = "US Air Force global model (557th Weather Wing)"
    MODEL_WEBSITES = {
        "557th Weather Wing": "https://www.557weatherwing.af.mil/",
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/557ww/prod/",
    }

    CYCLES = (0, 12)
    STEPS = range(0, 385, 6)

    def __init__(
        self, date: DateLike, step: StepLike = None, **common: Unpack[Common]
    ) -> None:
        super().__init__(date, step, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        return mirrors(
            f"557ww.{d:%Y%m%d}/GLOBAL.grib2.{d:%Y%m%d%H}.{self.step:04d}",
            {"nomads": f"{NOMADS}/557ww/prod"},
        )
