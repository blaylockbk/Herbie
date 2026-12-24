"""Additional NOAA model templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

# ---------------------------------------------------------------------------
# NBM QMD
# ---------------------------------------------------------------------------


class NBMQMD(HerbieModel):
    """
    NOAA National Blend of Models — Quantile Mapping Downscaling (QMD).

    Parameters
    ----------
    date : str or datetime
        Model cycle datetime (UTC).
    step : int, default 1
        Forecast lead time in hours (1–214).
    product : {'co', 'ak', 'hi', 'gu', 'pr'}, default 'co'
        Domain (same as NBM).
    """

    MODEL_NAME = "NBMQMD"
    MODEL_DESCRIPTION = "NOAA National Blend of Models — QMD"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/blend/",
        "NOAA MDL": "https://vlab.noaa.gov/web/mdl/nbm",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nbm/",
    }

    FIRST_STEP = 1

    CYCLES = range(0, 24, 6)
    STEPS = range(1, 277)

    PARAMS = {
        "product": {
            "default": "co",
            "valid": ["co", "ak", "hi", "gu", "pr"],
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["co", "ak", "hi", "gu", "pr"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        name = f"blend.t{d:%H}z.qmd.f{self.step:03d}.{product}.grib2"
        return mirrors(
            f"blend.{d:%Y%m%d/%H}/qmd/{name}",
            {
                "nomads": f"{NOMADS}/blend/prod",
                "aws": aws("noaa-nbm-grib2-pds"),
            },
        )


# ---------------------------------------------------------------------------
# HREF
# ---------------------------------------------------------------------------


class HREF(HerbieModel):
    """
    NOAA High-Resolution Ensemble Forecast (HREF).

    ~3-km ensemble blending HRRR, NAM, and HiResW members.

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
    MODEL_WEBSITES = {
        "Replaced by REFS": "https://www.weather.gov/media/notification/pdf_2026/scn26-48_RRFS_and_REFS_Implementation.pdf",
    }

    CYCLES = range(0, 24, 6)
    FIRST_STEP = 1
    STEPS = range(1, 49)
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

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        name = f"{self.params['domain']}.{self.params['product']}.f{self.step:02d}"
        return mirrors(
            f"href.{d:%Y%m%d}/ensprod/href.t{d:%H}z.{name}.grib2",
            {"nomads": f"{NOMADS}/href/prod"},
        )


# ---------------------------------------------------------------------------
# CFS
# ---------------------------------------------------------------------------


class CFS(HerbieModel):
    """
    NOAA Climate Forecast System (CFS).

    Seasonal forecast model at ~100-km resolution.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours.
    product : {'time_series', '6_hourly', 'monthly_means'}, default '6_hourly'

    member : int, default 1
        Ensemble member (1–4).
    kind : {'pgbf', 'flxf', 'ocnh', 'ocnf', 'ipvf'}, default 'pgbf'
        Kind of file, for ``'6_hourly'`` and ``'monthly_means'``.
    variable : str, default 'tmp2m'
        Name of the variable, for ``'time_series'``.
    month : int, default 1
        For ``'monthly_means'``: 1 is the month of the run, 2 the next one.
    hour : {0, 6, 12, 18}, optional
        For ``'monthly_means'``: the mean at this hour only.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/cfs/
    * https://registry.opendata.aws/noaa-cfs/
    """

    MODEL_NAME = "CFS"
    MODEL_DESCRIPTION = "NOAA Climate Forecast System"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/cfs/",
        "About the model": "https://cfs.ncep.noaa.gov/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-cfs/",
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/climate-forecast-system",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2018, 10, 31)

    PARAMS = {
        "product": {
            "default": "6_hourly",
            "valid": ["time_series", "6_hourly", "monthly_means"],
            "descriptions": {
                "time_series": "CFS daily-mean time series (single variable per file)",
                "6_hourly": "CFS 6-hourly gridded output",
                "monthly_means": "CFS monthly-mean output",
            },
        },
        "member": {
            "default": 1,
            "valid": [1, 2, 3, 4],
        },
        "kind": {
            "default": "pgbf",
            "valid": ["flxf", "pgbf", "ocnh", "ocnf", "ipvf"],
            "descriptions": {
                "flxf": "Surface / radiative fluxes",
                "pgbf": "3D pressure-level fields, 1°",
                "ocnh": "3D ocean data, 0.5°",
                "ocnf": "3D ocean data, 1°",
                "ipvf": "3D isentropic-level fields, 1°",
            },
        },
        "variable": {"default": "tmp2m"},
        "month": {"default": 1, "valid": range(1, 11)},
        "hour": {"default": None, "valid": [0, 6, 12, 18]},
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["time_series", "6_hourly", "monthly_means"] | None = None,
        member: int | None = None,
        kind: Literal["flxf", "pgbf", "ocnh", "ocnf", "ipvf"] | None = None,
        variable: str | None = None,
        month: int | None = None,
        hour: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            product=product,
            member=member,
            kind=kind,
            variable=variable,
            month=month,
            hour=hour,
            **common,
        )

    def _build_sources(self) -> Mapping[str, Source]:
        d, kind = self.date, self.params["kind"]
        product, member = self.params["product"], f"{self.params['member']:02d}"
        if product == "time_series":
            variable = self.params["variable"]
            name = f"time_grib_{member}/{variable}.{member}.{d:%Y%m%d%H}.daily.grb2"
        elif product == "6_hourly":
            valid = f"{self.valid_date:%Y%m%d%H}"
            name = f"6hrly_grib_{member}/{kind}{valid}.{member}.{d:%Y%m%d%H}.grb2"
        else:
            months = d.year * 12 + d.month - 1 + self.params["month"] - 1
            month = f"{months // 12}{months % 12 + 1:02d}"
            hour = self.params.get("hour")
            end = "" if hour is None else f".{hour:02d}Z"
            name = (
                f"monthly_grib_{member}/{kind}.{member}.{d:%Y%m%d%H}.{month}."
                f"avrg.grib{end}.grb2"
            )
        return mirrors(
            f"cfs.{d:%Y%m%d/%H}/{name}",
            {
                "aws": aws("noaa-cfs-pds"),
                "nomads": f"{NOMADS}/cfs/prod",
            },
        )


# ---------------------------------------------------------------------------
# AIGFS  (AI Global Forecast System)
# ---------------------------------------------------------------------------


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
        "Announcement": "https://www.noaa.gov/news-release/noaa-deploys-new-generation-of-ai-driven-global-weather-models",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(0, 385, 6)

    PARAMS = {
        "product": {
            "default": "sfc",
            "valid": ["sfc", "pres"],
            "aliases": {"surface": "sfc", "pressure": "pres"},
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
            {"nomads": f"{NOMADS}/aigfs/prod"},
        )


# ---------------------------------------------------------------------------
# AIGEFS  (AI Global Ensemble Forecast System)
# ---------------------------------------------------------------------------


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
        },
        "member": {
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


# ---------------------------------------------------------------------------
# HGEFS  (Hybrid Global Ensemble Forecast System)
# ---------------------------------------------------------------------------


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
