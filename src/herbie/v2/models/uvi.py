"""Template of the UV index forecast for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class UVI(HerbieModel):
    """
    Global forecast of the UV index.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); only 12 UTC.
    step : int
        Forecast lead time in hours: 1–120, and 48, 72, 96 or 120 for the
        products at solar noon. Default: the first one.
    product : str, default 'uv'
        ``'uv'``              UV index with the forecast clouds.
        ``'uvucs'``           UV index without clouds.
        ``'uv.noontime'``     With clouds, at solar noon.
        ``'uvucs.noontime'``  Without clouds, at solar noon.

    References
    ----------
    * https://www.cpc.ncep.noaa.gov/products/stratosphere/uv_index/
    """

    MODEL_NAME = "UVI"
    MODEL_DESCRIPTION = "Global forecast of the UV index"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "About the UV index": "https://www.cpc.ncep.noaa.gov/products/stratosphere/uv_index/",
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/uvi/prod/",
    }

    CYCLES = (12,)
    FIRST_STEP = 1

    PARAMS = {
        "product": {
            "default": "uv",
            "valid": ["uv", "uvucs", "uv.noontime", "uvucs.noontime"],
            "aliases": {"clear": "uvucs"},
            "descriptions": {
                "uv": "UV index with the forecast clouds",
                "uvucs": "UV index without clouds",
                "uv.noontime": "With clouds, at solar noon; one file per day",
                "uvucs.noontime": "Without clouds, at solar noon; one file per day",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["uv", "uvucs", "uv.noontime", "uvucs.noontime", "clear"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        noon = self.params["product"].endswith("noontime")
        return range(48, 121, 24) if noon else range(1, 121)

    def _build_sources(self) -> Mapping[str, Source]:
        d, step, product = self.date, self.step, self.params["product"]
        if product.endswith("noontime"):
            time = f"d{step // 24 - 1}"  # The file d1 is for hour 48.
        else:
            time = f"grbf{step:02d}"
        return mirrors(
            f"uvi.{d:%Y%m%d}/{product}.t{d:%H}z.{time}.grib2",
            {"nomads": f"{NOMADS}/uvi/prod"},
            index=[],
        )
