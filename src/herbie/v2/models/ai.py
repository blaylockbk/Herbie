"""Templates of NOAA's AI weather models for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class AIGFS(HerbieModel):
    """
    NOAA AI Global Forecast System (AIGFS).

    Machine-learning global NWP at 0.25° resolution.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours.
    product : {'sfc', 'pres'}, default 'sfc'
        Surface or pressure-level fields.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/aigfs/
    """

    MODEL_NAME = "AIGFS"
    MODEL_DESCRIPTION = "NOAA AI Global Forecast System"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/aigfs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nws-graphcastgfs-pds/",
        "Announcement": "https://www.noaa.gov/news-release/noaa-deploys-new-generation-of-ai-driven-global-weather-models",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(0, 385, 6)

    PARAMS = {
        "product": {
            "default": "sfc",
            "valid": ["sfc", "pres"],
            "aliases": {"surface": "sfc", "pressure": "pres"},
            "descriptions": {"sfc": "Surface fields", "pres": "Pressure levels"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["sfc", "pres", "surface", "pressure"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        name = f"aigfs.t{d:%H}z.{self.params['product']}.f{self.step:03d}.grib2"
        return mirrors(
            f"aigfs.{d:%Y%m%d/%H}/model/atmos/grib2/{name}",
            {
                "aws": aws("noaa-nws-graphcastgfs-pds"),
                "nomads": f"{NOMADS}/aigfs/prod",
            },
        )


class AIGEFS(HerbieModel):
    """
    NOAA AI Global Ensemble Forecast System (AIGEFS).

    Machine-learning global ensemble at 0.25° resolution, with 31 members.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–384).
    product : {'sfc', 'pres'}, default 'sfc'
        Surface or pressure-level fields.
    member : int or str, default 0
        Ensemble member. ``0`` is the control run, ``1``–``30`` are the
        perturbed members, ``'avg'`` is the mean and ``'spr'`` the spread.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/aigefs/
    * https://www.noaa.gov/news-release/noaa-deploys-new-generation-of-ai-driven-global-weather-models
    """

    MODEL_NAME = "AIGEFS"
    MODEL_DESCRIPTION = "NOAA AI Global Ensemble Forecast System"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/aigefs/",
        "Announcement": "https://www.noaa.gov/news-release/noaa-deploys-new-generation-of-ai-driven-global-weather-models",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(0, 385, 6)

    PARAMS = {
        "product": {
            "default": "sfc",
            "valid": ["sfc", "pres"],
            "aliases": {"surface": "sfc", "pressure": "pres"},
            "descriptions": {"sfc": "Surface fields", "pres": "Pressure levels"},
        },
        "member": {
            "help": "Ensemble member, or a statistic of all",
            "default": 0,
            "valid": [*range(31), "avg", "spr"],
            "aliases": {"control": 0, "mean": "avg", "spread": "spr"},
            "descriptions": {
                0: "Control run",
                "avg": "Ensemble mean",
                "spr": "Ensemble spread",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["sfc", "pres", "surface", "pressure"] | None = None,
        member: int | Literal["avg", "spr", "control", "mean", "spread"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, member=member, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product, member = self.date, self.params["product"], self.params["member"]
        if isinstance(member, int):
            folder = f"mem{member:03d}/model"
        else:
            folder = "ensstat/products"
            product = f"{product}.{member}"
        name = f"aigefs.t{d:%H}z.{product}.f{self.step:03d}.grib2"
        return mirrors(
            f"aigefs.{d:%Y%m%d/%H}/{folder}/atmos/grib2/{name}",
            {"nomads": f"{NOMADS}/aigefs/prod"},
        )


class HGEFS(HerbieModel):
    """
    NOAA Hybrid Global Ensemble Forecast System (HGEFS).

    Blends AI and physics-based ensemble output.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–384).
    product : {'pres', 'sfc'}, default 'pres'
    member : {'spr', 'avg'}, default 'spr'
        Ensemble statistic.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/hgefs/
    """

    MODEL_NAME = "HGEFS"
    MODEL_DESCRIPTION = "NOAA Hybrid Global Ensemble Forecast System"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hgefs/",
        "Announcement": "https://www.noaa.gov/news-release/noaa-deploys-new-generation-of-ai-driven-global-weather-models",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(0, 385, 6)

    PARAMS = {
        "product": {
            "default": "pres",
            "valid": ["pres", "sfc"],
            "aliases": {"pressure": "pres", "surface": "sfc"},
            "descriptions": {"pres": "Pressure levels", "sfc": "Surface fields"},
        },
        "member": {
            "default": "spr",
            "valid": ["spr", "avg"],
            "descriptions": {"spr": "Ensemble spread", "avg": "Ensemble average"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["pres", "sfc", "pressure", "surface"] | None = None,
        member: Literal["spr", "avg"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, member=member, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product, member = self.date, self.params["product"], self.params["member"]
        name = f"hgefs.t{d:%H}z.{product}.{member}.f{self.step:03d}.grib2"
        return mirrors(
            f"hgefs.{d:%Y%m%d/%H}/ensstat/products/atmos/grib2/{name}",
            {"nomads": f"{NOMADS}/hgefs/prod"},
        )
