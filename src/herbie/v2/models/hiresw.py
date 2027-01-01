"""HIRESW and HREF model templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class HIRESW(HerbieModel):
    """
    NOAA High-Resolution Window (HIRESW) Forecast System.

    ~2.5-km or 5-km domains using ARW or FV3 dynamic cores. Only Guam still
    runs. RRFS replaced CONUS, Alaska, Hawaii and Puerto Rico on 2026-11-03.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
        Runs at 00 and 12 UTC.
    step : int, default 0
        Forecast lead time in hours (0–48 for ARW, 0–60 for FV3).
    product : str, default 'arw_2p5km'
        Dynamical core and resolution:

        ``'arw_2p5km'``  ARW 2.5-km.
        ``'fv3_2p5km'``  FV3 2.5-km.
        ``'arw_5km'``    ARW 5-km.
        ``'fv3_5km'``    FV3 5-km.

    domain : str, default 'guam'
        Geographic domain: ``'guam'``, ``'conus'``, ``'ak'``, ``'hi'``, ``'pr'``.
    member : int, default 1
        Member of the ARW core. Guam only has the first.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/hiresw/
    """

    MODEL_NAME = "HIRESW"
    MODEL_DESCRIPTION = "NOAA High-Resolution Window Forecast System"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hiresw/",
        "Service change notice": "https://www.weather.gov/media/notification/pdf_2026/scn26-48_RRFS_and_REFS_Implementation.pdf",
    }

    CYCLES = (0, 12)

    PARAMS = {
        "product": {
            "default": "arw_2p5km",
            "valid": ["arw_2p5km", "fv3_2p5km", "arw_5km", "fv3_5km"],
            "descriptions": {
                "arw_2p5km": "ARW core, 2.5 km",
                "fv3_2p5km": "FV3 core, 2.5 km",
                "arw_5km": "ARW core, 5 km",
                "fv3_5km": "FV3 core, 5 km",
            },
        },
        "domain": {
            "default": "guam",
            "valid": ["guam", "conus", "ak", "hi", "pr"],
            "aliases": {
                "alaska": "ak",
                "hawaii": "hi",
                "puertorico": "pr",
            },
            "descriptions": {
                "guam": "Guam; the only one that still runs",
                "conus": "Contiguous US; ended on 2026-11-03",
                "ak": "Alaska; ended on 2026-11-03",
                "hi": "Hawaii; ended on 2026-11-03",
                "pr": "Puerto Rico; ended on 2026-11-03",
            },
        },
        "member": {
            "help": "Member of the ARW core; Guam only has the first",
            "default": 1,
            "valid": [1, 2],
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["arw_2p5km", "fv3_2p5km", "arw_5km", "fv3_5km"] | None = None,
        domain: Literal[
            "guam", "conus", "ak", "hi", "pr", "alaska", "hawaii", "puertorico"
        ]
        | None = None,
        member: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, product=product, domain=domain, member=member, **common
        )

    def _steps(self) -> Sequence[int]:
        return range(61 if self.params["product"].startswith("fv3") else 49)

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        if self.params["domain"] != "guam":
            reasons.append("HIRESW only still runs for Guam. Use RRFS instead.")
        elif self.params["member"] == 2:
            reasons.append("HIRESW has no second member for Guam.")
        return reasons

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        domain = self.params["domain"] + ("mem2" if self.params["member"] == 2 else "")
        return mirrors(
            f"hiresw.{d:%Y%m%d}/"
            f"hiresw.t{d:%H}z.{product}.f{self.step:02d}.{domain}.grib2",
            {"nomads": f"{NOMADS}/hiresw/prod"},
        )


class HREF(HerbieModel):
    """
    NOAA High-Resolution Ensemble Forecast (HREF).

    ~3-km ensemble blending HRRR, NAM, and HiResW members. It ended on 2026-11-03,
    and no public archive is known, so its files cannot be downloaded any more.
    REFS replaces it.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
        Runs at 00/12Z (CONUS + Hawaii) and 06/18Z (CONUS + Alaska + PR).
    step : int, default 1
        Forecast lead time in hours (1–48).
    product : str, default 'mean'
        Ensemble product:

        ``'mean'``  Arithmetic mean of all members.
        ``'pmmn'``  Probability-matched mean (full domain).
        ``'lpmm'``  Localised probability-matched mean.
        ``'sprd'``  Ensemble spread.
        ``'prob'``  Probabilistic output.
        ``'eas'``   Ensemble Agreement Scale probability.
        ``'avrg'``  Average of mean and pmmn (precipitation only).

    domain : {'conus', 'ak', 'hi', 'pr'}, default 'conus'

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/href/
    """

    MODEL_NAME = "HREF"
    MODEL_DESCRIPTION = "NOAA High-Resolution Ensemble Forecast"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "End of HREF": "https://www.weather.gov/media/notification/pdf_2026/SCN26-47_Retirement_of_NAM_SREF_HREF_HiresW_NAM_MOS_aad.pdf",
        "Replaced by REFS": "https://www.weather.gov/media/notification/pdf_2026/scn26-48_RRFS_and_REFS_Implementation.pdf",
    }

    CYCLES = range(0, 24, 6)
    FIRST_STEP = 1
    STEPS = range(1, 49)
    LAST_RUN = datetime(2026, 11, 3, 12)
    REPLACED_BY = "REFS"

    PARAMS = {
        "product": {
            "default": "mean",
            "valid": ["mean", "pmmn", "lpmm", "avrg", "sprd", "prob", "eas"],
            "descriptions": {
                "mean": "Arithmetic mean of all members",
                "pmmn": "Probability-matched mean (full domain)",
                "lpmm": "Localised probability-matched mean",
                "avrg": "Average of mean and pmmn (precipitation only)",
                "sprd": "Ensemble spread",
                "prob": "Probabilistic output",
                "eas": "Ensemble Agreement Scale probability",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "ak", "hi", "pr"],
            "aliases": {"alaska": "ak", "hawaii": "hi", "puertorico": "pr"},
            "descriptions": {
                "conus": "Contiguous US",
                "ak": "Alaska; runs at 06 and 18 UTC",
                "hi": "Hawaii; runs at 00 and 12 UTC",
                "pr": "Puerto Rico; runs at 06 and 18 UTC",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["mean", "pmmn", "lpmm", "avrg", "sprd", "prob", "eas"]
        | None = None,
        domain: Literal["conus", "ak", "hi", "pr", "alaska", "hawaii", "puertorico"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, domain=domain, **common)

    def _cycles(self) -> Sequence[int]:
        cycles = {"hi": (0, 12), "ak": (6, 18), "pr": (6, 18)}
        return cycles.get(self.params["domain"], self.CYCLES)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        name = f"{self.params['domain']}.{self.params['product']}.f{self.step:02d}"
        return mirrors(
            f"href.{d:%Y%m%d}/ensprod/href.t{d:%H}z.{name}.grib2",
            {"nomads": f"{NOMADS}/href/prod"},
        )
