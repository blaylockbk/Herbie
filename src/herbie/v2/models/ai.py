"""Templates of NOAA's AI weather models for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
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
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global", "AI")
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
        perturbed members, ``'avg'`` is the mean and ``'spr'`` the spread. The
        statistics are only on NOMADS, for the last two days.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/aigefs/
    * https://www.noaa.gov/news-release/noaa-deploys-new-generation-of-ai-driven-global-weather-models
    """

    MODEL_NAME = "AIGEFS"
    MODEL_DESCRIPTION = "NOAA AI Global Ensemble Forecast System"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global", "AI")
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/aigefs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nws-graphcastgfs-pds/",
        "Announcement": "https://www.noaa.gov/news-release/noaa-deploys-new-generation-of-ai-driven-global-weather-models",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(0, 385, 6)
    FIRST_RUN = datetime(2025, 6, 1)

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
        hosts = {"nomads": f"{NOMADS}/aigefs/prod"}
        if isinstance(member, int):
            folder = f"mem{member:03d}/model"
            archive = aws("noaa-nws-graphcastgfs-pds")
            hosts = {"aws": f"{archive}/EAGLE_ensemble", **hosts}
        else:
            folder = "ensstat/products"
            product = f"{product}.{member}"
        name = f"aigefs.t{d:%H}z.{product}.f{self.step:03d}.grib2"
        return mirrors(
            f"aigefs.{d:%Y%m%d/%H}/{folder}/atmos/grib2/{name}",
            hosts,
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
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global", "AI")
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


class HRRRCast(HerbieModel):
    """
    HRRRCast, an experimental AI version of the HRRR with an ensemble.

    A neural network of NOAA GSL that emulates the HRRR. Every hour it makes 18
    forecasts for the contiguous United States, on the 3-km grid of the HRRR. Each
    file has fields at the surface and on 20 pressure levels.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC). The files appear about five hours
        later, and are deleted after about two days.
    step : int, default 0
        Forecast lead time in hours: 0–48 for the runs at 00, 06, 12 and 18 UTC,
        and 0–18 for the others.
    member : int or str, default 0
        Ensemble member ``0``–``17``, or a statistic of all members: ``'avg'`` is
        the mean, ``'spr'`` the spread, and ``'prob'`` has probabilities, such as
        that of more than 25.4 mm of rain.

    Notes
    -----
    The files do not say which member they are, or that they have the mean or the
    spread. With ``member='spr'``, the variable ``t2m`` is the spread of the
    temperature, and not a temperature.

    Examples
    --------
    >>> from herbie.v2 import HRRRCast
    >>> H = HRRRCast.latest(step=6, member="avg")
    >>> ds = H.xarray(":TMP:2 m above ground")

    References
    ----------
    * https://github.com/NOAA-GSL/HRRRCast-live
    * https://gsl.noaa.gov/news/hrrrcast-version-3-new-release-of-noaas-experimental-regional-ai-forecast-model
    """

    MODEL_NAME = "HRRRCast"
    MODEL_DESCRIPTION = "Experimental AI version of the HRRR, with an ensemble"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "AI")
    MODEL_WEBSITES = {
        "Source code": "https://github.com/NOAA-GSL/HRRRCast-live",
        "Announcement": "https://gsl.noaa.gov/news/hrrrcast-version-3-new-release-of-noaas-experimental-regional-ai-forecast-model",
        "Files": "https://noaa-gsl-experimental-pds.s3.amazonaws.com/index.html#HRRRCast/",
    }

    PARAMS = {
        "member": {
            "help": "Ensemble member, or a statistic of all",
            "default": 0,
            "valid": [*range(18), "avg", "spr", "prob"],
            "aliases": {"mean": "avg", "spread": "spr", "probability": "prob"},
            "descriptions": {
                "avg": "Ensemble mean",
                "spr": "Ensemble spread",
                "prob": "Probabilities of being above or below thresholds",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        member: int
        | Literal["avg", "spr", "prob", "mean", "spread", "probability"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, member=member, **common)

    def _steps(self) -> Sequence[int]:
        return range(49 if self.date.hour % 6 == 0 else 19)

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        age = datetime.now(UTC).replace(tzinfo=None) - self.date
        if age > timedelta(days=1.5):
            reasons.append("The server only keeps the last two days of HRRRCast.")
        return reasons

    def _build_sources(self) -> Mapping[str, Source]:
        d, member = self.date, self.params["member"]
        if isinstance(member, int):
            member = f"m{member:02d}"
        return mirrors(
            f"HRRRCast/{d:%Y%m%d/%H}/hrrrcast.{member}.t{d:%H}z.pgrb2.f{self.step:02d}",
            {"aws": aws("noaa-gsl-experimental-pds")},
        )


class GraphCastGFS(HerbieModel):
    """
    GraphCast started from GFS analyses, NOAA's experiment before ``AIGFS``.

    Global forecast at 0.25° on 13 pressure levels, made with a version of
    GraphCast that was tuned with GFS data.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00, 06, 12 or 18 UTC.
    step : int
        Forecast lead time in hours, every 6 up to 384. Runs before July 2024
        end at 240, and runs before August 2024 start at 6. Default: the first
        one.

    References
    ----------
    * https://registry.opendata.aws/noaa-nws-graphcastgfs-pds/
    * https://github.com/NOAA-EMC/graphcast
    """

    MODEL_NAME = "GraphCastGFS"
    MODEL_DESCRIPTION = "GraphCast started from GFS analyses"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global", "AI")
    MODEL_WEBSITES = {
        "AWS Open Data": "https://registry.opendata.aws/noaa-nws-graphcastgfs-pds/",
        "Source code": "https://github.com/NOAA-EMC/graphcast",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2024, 2, 5, 12)
    LAST_RUN = datetime(2026, 5, 5, 18)
    REPLACED_BY = "AIGFS"

    def __init__(
        self, date: DateLike, step: StepLike = None, **common: Unpack[Common]
    ) -> None:
        super().__init__(date, step, **common)

    def _steps(self) -> Sequence[int]:
        first = 0 if self.date >= datetime(2024, 8, 1) else 6
        last = 384 if self.date >= datetime(2024, 7, 10) else 240
        return range(first, last + 1, 6)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        name = f"graphcastgfs.t{d:%H}z.pgrb2.0p25.f{self.step:03d}"
        return mirrors(
            f"graphcastgfs.{d:%Y%m%d/%H}/forecasts_13_levels/{name}",
            {"aws": aws("noaa-nws-graphcastgfs-pds")},
        )


class FourCastNetGFS(HerbieModel):
    """
    FourCastNet started from GFS analyses, an experiment of NOAA.

    Global forecast at 0.25°, made with version 2 of FourCastNet.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00, 06, 12 or 18 UTC.
    step : int
        Forecast lead time in hours, every 6 up to 240. Runs before 8 August
        2024 start at 6. Default: the first one.

    References
    ----------
    * https://registry.opendata.aws/noaa-nws-fourcastnetgfs/
    """

    MODEL_NAME = "FourCastNetGFS"
    MODEL_DESCRIPTION = "FourCastNet started from GFS analyses"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global", "AI")
    MODEL_WEBSITES = {
        "AWS Open Data": "https://registry.opendata.aws/noaa-nws-fourcastnetgfs/",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2024, 5, 2)
    LAST_RUN = datetime(2026, 3, 1, 18)
    REPLACED_BY = "AIGFS"

    def __init__(
        self, date: DateLike, step: StepLike = None, **common: Unpack[Common]
    ) -> None:
        super().__init__(date, step, **common)

    def _steps(self) -> Sequence[int]:
        return range(0 if self.date >= datetime(2024, 8, 8) else 6, 241, 6)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        name = f"fcngfs.t{d:%H}z.pgrb2.0p25.f{self.step:03d}"
        return mirrors(
            f"fcngfs.{d:%Y%m%d/%H}/{name}",
            {"aws": aws("noaa-nws-fourcastnetgfs-pds")},
        )
