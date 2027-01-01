"""Templates of NOAA's reanalyses for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import timedelta
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class CORe(HerbieModel):
    """
    Conventional Observation Reanalysis (CORe).

    A global reanalysis that only uses conventional observations and winds
    from satellites, with 80 members. NOMADS has the last seven days.

    Parameters
    ----------
    date : str or datetime
        Analysis valid datetime (UTC), every 3 hours.
    step : int, default 0
        ``3`` is only available for ``'pgb'``, at 00, 06, 12 and 18 UTC.
    product : {'pgb', 'spgb', 'flx'}, default 'pgb'
        ``'pgb'``   Pressure levels and surface, only the mean.
        ``'spgb'``  Pressure levels and surface, fewer fields, all members.
        ``'flx'``   Surface and fluxes, all members.
    member : int or str, default 'avg'
        ``1``–``80`` is one member, ``'avg'`` the mean and ``'stats'`` the
        statistics of the ensemble.

    Examples
    --------
    >>> H = CORe("2026-12-22 03:00", product="flx", member=12)
    >>> CORe.latest(look_back="7 days")

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/core/
    * https://www.cpc.ncep.noaa.gov/products/CORe/
    """

    MODEL_NAME = "CORe"
    MODEL_DESCRIPTION = "Conventional Observation Reanalysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global", "Analysis")
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/core/",
        "About the reanalysis": "https://www.cpc.ncep.noaa.gov/products/CORe/",
    }

    CYCLES = range(0, 24, 3)

    PARAMS = {
        "product": {
            "default": "pgb",
            "valid": ["pgb", "spgb", "flx"],
            "descriptions": {
                "pgb": "Pressure levels and surface, only the mean",
                "spgb": "Pressure levels and surface, fewer fields, all members",
                "flx": "Surface and fluxes, all members",
            },
        },
        "member": {
            "help": "Ensemble member, or a statistic of all",
            "default": "avg",
            "valid": [*range(1, 81), "avg", "stats"],
            "aliases": {"mean": "avg"},
            "descriptions": {
                "avg": "Ensemble mean",
                "stats": "Statistics of the ensemble; not for product pgb",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["pgb", "spgb", "flx"] | None = None,
        member: int | Literal["avg", "stats", "mean"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, member=member, **common)

    def _validate_params(self) -> None:
        if self.params["product"] == "pgb" and self.params["member"] != "avg":
            raise ValueError(
                "CORe product='pgb' only has member='avg'. "
                "The members are in product='spgb' and product='flx'."
            )

    def _steps(self) -> list[int]:
        main = self.date.hour % 6 == 0
        return [0, 3] if self.params["product"] == "pgb" and main else [0]

    def _build_sources(self) -> Mapping[str, Source]:
        d, product, member = self.date, self.params["product"], self.params["member"]
        # The folder 00 has the analyses of 03 and 06 UTC, and so on.
        folder = d - timedelta(hours=6 if d.hour % 6 == 0 else 3)
        text = {"avg": "ensmean", "stats": "ensstats"}.get(member, "")
        text = text or f"mem{member:03d}"
        kind = {"pgb": "nceppost", "spgb": "spost", "flx": "flx"}[product]
        if member == "stats":
            kind += "_stats"
        elif product != "flx":
            text += f".f{self.step:03d}" if self.step else ".anl"
        return mirrors(
            f"core.{folder:%Y%m%d/%H}/post/{kind}/core.t{d:%H}z.{product}.{text}.grib2",
            {"nomads": f"{NOMADS}/core/prod"},
        )
