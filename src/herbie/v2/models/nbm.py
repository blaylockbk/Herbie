"""National Blend of Models templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, google, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class NBM(HerbieModel):
    """
    NOAA National Blend of Models (NBM).

    Calibrated guidance blending multiple NWP models and MOS.

    Parameters
    ----------
    date : str or datetime
        Model cycle datetime (UTC).
    step : int, default 1
        Forecast lead time in hours (1–264).  Note: step=0 is not provided.
    product : {'co', 'ak', 'hi', 'gu', 'pr', 'oc', 'global'}, default 'co'
        Domain:

        ``'co'``      CONUS; 2.5 km.
        ``'ak'``      Alaska; 3 km.
        ``'hi'``      Hawaii; 2.5 km.
        ``'gu'``      Guam; 2.5 km.
        ``'pr'``      Puerto Rico; 1.25 km.
        ``'oc'``      Oceanic; 10 km.
        ``'global'``  Global; 50 km, every 6 h to 384 h at 00 and 12 UTC.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/blend/
    * https://registry.opendata.aws/noaa-nbm/
    """

    MODEL_NAME = "NBM"
    MODEL_DESCRIPTION = "NOAA National Blend of Models"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/blend/",
        "NOAA MDL": "https://vlab.noaa.gov/web/mdl/nbm",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nbm/",
    }

    FIRST_STEP = 1

    FIRST_RUN = datetime(2020, 5, 18)

    PARAMS = {
        "product": {
            "default": "co",
            "valid": ["co", "ak", "hi", "gu", "pr", "oc", "global"],
            "descriptions": {
                "co": "CONUS, 2.5 km",
                "ak": "Alaska, 3 km",
                "hi": "Hawaii, 2.5 km",
                "gu": "Guam, 2.5 km",
                "pr": "Puerto Rico, 1.25 km",
                "oc": "Oceanic, 10 km",
                "global": "Global, 50 km; only at 00 and 12 UTC",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["co", "ak", "hi", "gu", "pr", "oc", "global"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _cycles(self) -> Sequence[int]:
        return (0, 12) if self.params["product"] == "global" else self.CYCLES

    def _steps(self) -> Sequence[int]:
        product = self.params["product"]
        if product == "global":
            return range(6, 385, 6)
        # Every hour, then on hours divisible by 3 and by 6.
        run = self.date.hour
        if product == "oc" or run % 6 == 0:
            late = [s for s in range(49, 193) if (run + s) % 3 == 0]
            last = [s for s in range(193, 265) if (run + s) % 6 == 0]
            first = 3 if product == "oc" and run % 12 == 0 else 1
            return [*range(first, 49, first), *late, *last]
        return range(1, 265)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        # Version 4.0 gave the files other names, and an index.
        old = d < datetime(2020, 9, 29, 12)
        folder, kind = ("grib2", "master") if old else ("core", "core")
        name = f"blend.t{d:%H}z.{kind}.f{self.step:03d}.{product}.grib2"
        return mirrors(
            f"blend.{d:%Y%m%d/%H}/{folder}/{name}",
            {
                "nomads": f"{NOMADS}/blend/prod",
                "aws": aws("noaa-nbm-grib2-pds"),
                "google": google("national-blend-of-models"),
            },
            index=[] if old else None,
        )


class NBMQMD(HerbieModel):
    """
    NOAA National Blend of Models — Quantile Mapping Downscaling (QMD).

    Parameters
    ----------
    date : str or datetime
        Model cycle datetime (UTC).
    step : int, default 1
        Forecast lead time in hours (1–276). Domains other than CONUS have
        every hour to 48 h, every 3 h to 192 h, then every 6 h.
    product : {'co', 'ak', 'hi', 'gu', 'pr', 'oc'}, default 'co'
        Domain (same as NBM).
    """

    MODEL_NAME = "NBMQMD"
    MODEL_DESCRIPTION = "NOAA National Blend of Models — QMD"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/blend/",
        "NOAA MDL": "https://vlab.noaa.gov/web/mdl/nbm",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nbm/",
    }

    FIRST_STEP = 1

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2020, 9, 29, 6)

    PARAMS = {
        "product": {
            "default": "co",
            "valid": ["co", "ak", "hi", "gu", "pr", "oc"],
            "descriptions": {
                "co": "CONUS, 2.5 km",
                "ak": "Alaska, 3 km",
                "hi": "Hawaii, 2.5 km",
                "gu": "Guam, 2.5 km",
                "pr": "Puerto Rico, 1.25 km",
                "oc": "Oceanic, 10 km",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["co", "ak", "hi", "gu", "pr", "oc"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        if self.params["product"] == "co":
            return range(1, 277)
        return [*range(1, 49), *range(51, 193, 3), *range(198, 277, 6)]

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        name = f"blend.t{d:%H}z.qmd.f{self.step:03d}.{product}.grib2"
        return mirrors(
            f"blend.{d:%Y%m%d/%H}/qmd/{name}",
            {
                "nomads": f"{NOMADS}/blend/prod",
                "aws": aws("noaa-nbm-grib2-pds"),
                "google": google("national-blend-of-models"),
            },
        )
