"""Template of NOAA's land analysis for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class NLDAS(HerbieModel):
    """
    North American Land Data Assimilation System (NLDAS), phase 2.

    Hourly analysis of the land surface: soil moisture, snow, evaporation and
    runoff of four land models, and the weather that drives them, at 1/8°.

    It appears about four days late, and NOMADS keeps two days. NASA has the
    archive since 1979.

    Parameters
    ----------
    date : str or datetime
        Analysis valid datetime (UTC), any hour.
    product : str, default 'noah'
        ``'force-a'``, ``'force-b'``  Weather that drives the models.
        ``'noah'``, ``'mosaic'``, ``'sac'``, ``'vic'``  Land models.
        ``'noah.STRM'`` and so on  Streamflow from that model.

    Examples
    --------
    >>> H = NLDAS.latest(look_back="7 days", product="noah")

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/nldas/
    * https://ldas.gsfc.nasa.gov/nldas
    """

    MODEL_NAME = "NLDAS"
    MODEL_DESCRIPTION = "North American Land Data Assimilation System"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis")
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/nldas/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/mmb/nldas/",
        "NASA": "https://ldas.gsfc.nasa.gov/nldas",
    }

    STEPS = [0]

    PARAMS = {
        "product": {
            "default": "noah",
            "valid": [
                "force-a",
                "force-b",
                "noah",
                "mosaic",
                "sac",
                "vic",
                "noah.STRM",
                "mosaic.STRM",
                "sac.STRM",
                "vic.STRM",
            ],
            "descriptions": {
                "force-a": "Weather that drives the models, primary",
                "force-b": "Weather that drives the models, secondary",
                "noah": "Noah land model",
                "mosaic": "Mosaic land model",
                "sac": "SAC-SMA land model",
                "vic": "VIC land model",
                "noah.STRM": "Streamflow from Noah",
                "mosaic.STRM": "Streamflow from Mosaic",
                "sac.STRM": "Streamflow from SAC",
                "vic.STRM": "Streamflow from VIC",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "force-a",
            "force-b",
            "noah",
            "mosaic",
            "sac",
            "vic",
            "noah.STRM",
            "mosaic.STRM",
            "sac.STRM",
            "vic.STRM",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        # The number after "f" is the hour of the day, not a lead time.
        if product.startswith("force"):
            name = f"nldas.t12z.{product}.grb2f{d:%H}"
        else:
            model, _, stream = product.partition(".")
            name = f"{model}.t12z.{stream + '.' if stream else ''}grbf{d:%H}"
        return mirrors(
            f"nldas.{d:%Y%m%d}/{name}", {"nomads": f"{NOMADS}/nldas/prod"}, index=[]
        )
