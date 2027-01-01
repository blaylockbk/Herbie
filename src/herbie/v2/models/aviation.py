"""Templates of NOAA's turbulence and icing products for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class DAFS(HerbieModel):
    """
    Domestic Aviation Forecast System (DAFS): turbulence and icing at 3 km.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); every hour, and every 3 hours for
        Alaska.
    step : int
        Forecast lead time in hours (0–18, 1–18 for icing). Default: the first
        one.
    product : {'gtg', 'ifi'}, default 'gtg'
        ``'gtg'``  Turbulence (Graphical Turbulence Guidance).
        ``'ifi'``  In-flight icing.
    domain : {'conus', 'alaska'}, default 'conus'
        Alaska only has icing.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/dafs/
    * https://aviationweather.gov/gfa/
    """

    MODEL_NAME = "DAFS"
    MODEL_DESCRIPTION = "Domestic Aviation Forecast System: turbulence and icing"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/dafs/",
        "Forecast maps": "https://aviationweather.gov/gfa/",
    }

    PARAMS = {
        "product": {
            "default": "gtg",
            "valid": ["gtg", "ifi"],
            "aliases": {"turbulence": "gtg", "icing": "ifi"},
            "descriptions": {
                "gtg": "Turbulence (Graphical Turbulence Guidance)",
                "ifi": "In-flight icing",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "alaska"],
            "descriptions": {
                "conus": "Continental US, 3 km",
                "alaska": "Alaska, 3 km; only icing",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["gtg", "ifi", "turbulence", "icing"] | None = None,
        domain: Literal["conus", "alaska"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, domain=domain, **common)

    def _validate_params(self) -> None:
        if self.params["domain"] == "alaska" and self.params["product"] != "ifi":
            raise ValueError("DAFS only has product='ifi' for domain='alaska'.")

    def _cycles(self) -> Sequence[int]:
        return range(0, 24, 3 if self.params["domain"] == "alaska" else 1)

    def _steps(self) -> Sequence[int]:
        return range(1 if self.params["product"] == "ifi" else 0, 19)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        area = {"conus": "conus", "alaska": "ak"}[self.params["domain"]]
        name = f"{self.params['product']}.3km.{area}.f{self.step:03d}.grib2"
        return mirrors(
            f"dafs.{d:%Y%m%d}/dafs.t{d:%H}z.{name}", {"nomads": f"{NOMADS}/dafs/prod"}
        )


class CIP(HerbieModel):
    """
    Current Icing Product (CIP): where aircraft may collect ice right now.

    An analysis from satellites, radar, lightning, pilot reports and the RAP model:
    how likely icing is, how severe, and whether there are large drops, at 3 km
    and many heights.

    Parameters
    ----------
    date : str or datetime
        Time of the analysis (UTC), every hour.

    Examples
    --------
    >>> H = CIP.latest()

    References
    ----------
    * https://aviationweather.gov/gfa/#ice
    """

    MODEL_NAME = "CIP"
    MODEL_DESCRIPTION = "Current Icing Product"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis")
    MODEL_WEBSITES = {
        "Maps": "https://aviationweather.gov/gfa/#ice",
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/cip/prod/",
    }

    STEPS = (0,)

    PARAMS = {
        "product": {
            "default": "3km",
            "valid": ["3km"],
            "descriptions": {"3km": "Every field, continental US"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["3km"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        return mirrors(
            f"cip.{self.date:%Y%m%d}/cip.t{self.date:%H}z.3km.grib2",
            {"nomads": f"{NOMADS}/cip/prod"},
            index=[],
        )


class GTGN(HerbieModel):
    """
    Turbulence right now: Graphical Turbulence Guidance Nowcast (GTG-N).

    An analysis every 15 minutes of the turbulence that a medium-sized aircraft
    would feel, from measurements of airliners, pilot reports, lightning and the
    newest model forecast, at 3 km and many heights.

    Parameters
    ----------
    date : str or datetime
        Time of the analysis (UTC), at :00, :15, :30 or :45.

    Examples
    --------
    >>> H = GTGN("2026-12-24 12:15")

    References
    ----------
    * https://aviationweather.gov/gfa/#turb
    """

    MODEL_NAME = "GTGN"
    MODEL_DESCRIPTION = "Graphical Turbulence Guidance Nowcast"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis")
    MODEL_WEBSITES = {
        "Maps": "https://aviationweather.gov/gfa/#turb",
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/gtgn/prod/",
    }

    MINUTES = (0, 15, 30, 45)
    STEPS = (0,)

    PARAMS = {
        "product": {
            "default": "3km",
            "valid": ["3km"],
            "descriptions": {"3km": "Every height, continental US"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["3km"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        return mirrors(
            f"gtgn.{d:%Y%m%d}/{d:%H}/gtgn.t{d:%H%M}z.3km.grib2",
            {"nomads": f"{NOMADS}/gtgn/prod"},
            index=[],
        )
