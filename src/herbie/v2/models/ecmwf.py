"""
ECMWF open-data model templates for Herbie v2.

IFS  — Integrated Forecast System (deterministic + ensemble)
AIFS — Artificial Intelligence Integrated Forecast System

Data license: © ECMWF, CC BY 4.0
https://creativecommons.org/licenses/by/4.0/
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import aws, azure, google, mirrors
from herbie.v2._sources import EccodesGribSource, Source
from herbie.v2._typing import Common, DateLike, StepLike

_HOSTS = {
    "google": google("ecmwf-open-data"),
    "aws": aws("ecmwf-forecasts", "eu-central-1"),
    "ecmwf": "https://data.ecmwf.int/forecasts",
    "azure": azure("ai4edataeuwest", "ecmwf"),
}


class IFS(HerbieModel):
    """
    ECMWF Integrated Forecast System (IFS) open data.

    The ECMWF open-data archive provides global NWP output at 0.1°
    resolution (0.25° from 2024-02-01 through 2026-10-19, and 0.4°
    before 2024-02-01).  Updated as new forecasts are published; not
    all lead times are available for all products.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime.  ECMWF runs at 00 and 12 UTC
        for ``oper``; 00, 06, 12, 18 UTC for ``scda``.
    step : int or str, default 0
        Forecast lead time in hours.

        * ``oper`` / ``wave`` — 0, 6, 12, …, 360 h
        * ``enfo`` / ``waef`` — 0, 6, 12, …, 360 h
        * ``scda`` / ``scwv`` — 0, 1, 2, …, 90 h (high-frequency)

    product : str, default 'oper'
        Forecast stream:

        ``'oper'``  Operational high-resolution, atmospheric fields.
        ``'enfo'``  Ensemble forecast, atmospheric fields.
        ``'wave'``  High-resolution wave forecast.
        ``'waef'``  Ensemble wave forecast.
        ``'scda'``  Short cut-off high-resolution (high-frequency).
        ``'scwv'``  Short cut-off wave (high-frequency).
        ``'mmsf'``  Multi-model seasonal forecast (ECMWF only).

        Aliases: ``operational→oper``, ``ensemble→enfo``.

    resolution : {'0p1', '0p25', '0p4-beta'}, optional
        Grid resolution. Defaults to the resolution available on the
        initialization date.
    level_type : {'sfc', 'pl'}, default 'sfc'
        Level type for 0.1° files, which are split into separate surface
        and pressure-level files. ``'surface'`` is an alias for ``'sfc'``;
        ``'prs'`` and ``'pressure'`` are aliases for ``'pl'``. Wave
        products use surface files.

    Examples
    --------
    >>> from herbie.v2 import IFS
    >>> H = IFS("2024-03-01", step=24, product="oper")
    >>> H.inventory("t:500")
    >>> ds = H.xarray("t:500")

    References
    ----------
    * https://confluence.ecmwf.int/display/DAC/ECMWF+open+data
    * https://creativecommons.org/licenses/by/4.0/
    """

    MODEL_NAME = "IFS"
    MODEL_DESCRIPTION = "ECMWF Open Data — Integrated Forecast System"
    MODEL_WEBSITES = {
        "ECMWF open data": "https://www.ecmwf.int/en/forecasts/datasets/open-data",
        "File guide": "https://confluence.ecmwf.int/display/DAC/ECMWF+open+data%3A+real-time+forecasts",
        "Parameter names": "https://codes.ecmwf.int/grib/param-db/",
        "AWS Open Data": "https://registry.opendata.aws/ecmwf-forecasts/",
        "License": "https://creativecommons.org/licenses/by/4.0/",
    }

    CYCLES = range(0, 24, 6)

    PARAMS = {
        "resolution": {
            "default": None,
            "valid": ["0p1", "0p25", "0p4-beta"],
        },
        "level_type": {
            "default": "sfc",
            "valid": ["sfc", "pl"],
            "aliases": {
                "surface": "sfc",
                "prs": "pl",
                "pressure": "pl",
            },
        },
        "product": {
            "default": "oper",
            "valid": ["oper", "enfo", "wave", "waef", "scda", "scwv", "mmsf"],
            "aliases": {
                "operational": "oper",
                "ensemble": "enfo",
                "high-frequency": "scda",
                "wave-ensemble": "waef",
                "wave-short-cutoff": "scwv",
                "seasonal": "mmsf",
            },
            "descriptions": {
                "oper": "Operational high-resolution forecast, atmospheric fields",
                "enfo": "Ensemble forecast, atmospheric fields",
                "wave": "High-resolution wave forecast",
                "waef": "Ensemble wave forecast",
                "scda": "Short cut-off high-resolution forecast (high-frequency)",
                "scwv": "Short cut-off wave forecast (high-frequency)",
                "mmsf": "Multi-model seasonal forecast (ECMWF model only)",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "oper",
            "enfo",
            "wave",
            "waef",
            "scda",
            "scwv",
            "mmsf",
            "operational",
            "ensemble",
            "high-frequency",
            "wave-ensemble",
            "wave-short-cutoff",
            "seasonal",
        ]
        | None = None,
        resolution: Literal["0p1", "0p25", "0p4-beta"] | None = None,
        level_type: Literal["sfc", "pl", "surface", "prs", "pressure"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            product=product,
            resolution=resolution,
            level_type=level_type,
            **common,
        )

    def _steps(self) -> Sequence[int]:
        # The long runs at 00 and 12 UTC go to day 15; the others stop at day 6.
        if self.date.hour % 12:
            return range(0, 145, 3)
        return [*range(0, 145, 3), *range(150, 361, 6)]

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        step = self.step
        product = self.params["product"]
        if d >= datetime(2026, 5, 12):
            product = {"scda": "oper", "scwv": "wave"}.get(product, product)

        resolution = self.params.get("resolution")
        if resolution is None:
            if d < datetime(2024, 2, 1):
                resolution = "0p4-beta"
            elif d < datetime(2026, 10, 20):
                resolution = "0p25"
            else:
                resolution = "0p1"
            self.params["resolution"] = resolution

        level_type = self.params["level_type"]
        if product in ("wave", "waef", "scwv"):
            level_type = "sfc"
        level_suffix = f"-{level_type}" if resolution == "0p1" else ""

        # Product suffix
        product_suffix = ("ef" if product in ("enfo", "waef") else "fc") + level_suffix

        # URL layout changed 2024-02-28 06Z
        if d < datetime(2024, 2, 28, 6):
            post_root = (
                f"{d:%Y%m%d/%Hz}/{resolution}/{product}"
                f"/{d:%Y%m%d%H%M%S}-{step}h-{product}-{product_suffix}.grib2"
            )
        else:
            post_root = (
                f"{d:%Y%m%d/%Hz}/ifs/{resolution}/{product}"
                f"/{d:%Y%m%d%H%M%S}-{step}h-{product}-{product_suffix}.grib2"
            )

        return mirrors(post_root, _HOSTS, kind=EccodesGribSource)


class AIFS(HerbieModel):
    """
    ECMWF Artificial Intelligence Integrated Forecast System (AIFS).

    Machine-learning global weather model trained on ERA5 and operational
    ECMWF analyses.  Became operational on 2025-02-25 at 0.25° resolution.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (00 or 12 UTC).
    step : int or str, default 0
        Forecast lead time in hours (0–240).
    product : {'oper', 'enfo'}, default 'oper'
        Forecast stream:

        ``'oper'``  Deterministic high-resolution forecast.
        ``'enfo'``  Ensemble forecast.
    member : {'pf', 'cf'}, default 'pf'
        Only for the ensemble: the file with the 50 perturbed members, or the
        control run.

    References
    ----------
    * https://www.ecmwf.int/en/about/media-centre/news/2025/ecmwfs-ai-forecasts-become-operational
    * https://confluence.ecmwf.int/display/DAC/ECMWF+open+data
    """

    MODEL_NAME = "AIFS"
    MODEL_DESCRIPTION = "ECMWF Open Data — AI Integrated Forecast System"
    MODEL_WEBSITES = {
        "Announcement": "https://www.ecmwf.int/en/about/media-centre/news/2025/ecmwfs-ai-forecasts-become-operational",
        "ECMWF open data": "https://www.ecmwf.int/en/forecasts/datasets/open-data",
        "File guide": "https://confluence.ecmwf.int/display/DAC/ECMWF+open+data%3A+real-time+forecasts",
        "Parameter names": "https://codes.ecmwf.int/grib/param-db/",
        "AWS Open Data": "https://registry.opendata.aws/ecmwf-forecasts/",
        "License": "https://creativecommons.org/licenses/by/4.0/",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(0, 361, 6)

    PARAMS = {
        "product": {
            "default": "oper",
            "valid": ["oper", "enfo"],
            "descriptions": {
                "oper": "Deterministic high-resolution forecast",
                "enfo": "Ensemble forecast",
            },
        },
        "member": {
            "default": None,
            "valid": ["pf", "cf"],
            "aliases": {"perturbed": "pf", "control": "cf"},
            "descriptions": {
                "pf": "The 50 perturbed members",
                "cf": "The control run",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["oper", "enfo"] | None = None,
        member: Literal["pf", "cf", "perturbed", "control"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, member=member, **common)

    def _validate_params(self) -> None:
        if self.params["product"] == "enfo":
            self.params.setdefault("member", "pf")
        elif "member" in self.params:
            raise ValueError("AIFS member= is only possible with product='enfo'.")

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        step = self.step
        product = self.params["product"]

        product_suffix = self.params.get("member", "fc")

        # Layout history
        if product == "enfo":
            post_root = (
                f"{d:%Y%m%d/%Hz}/aifs-ens/0p25/{product}"
                f"/{d:%Y%m%d%H%M%S}-{step}h-{product}-{product_suffix}.grib2"
            )
        elif d >= datetime(2025, 2, 25, 6):
            # Operational phase (current)
            post_root = (
                f"{d:%Y%m%d/%Hz}/aifs-single/0p25/{product}"
                f"/{d:%Y%m%d%H%M%S}-{step}h-{product}-{product_suffix}.grib2"
            )
        elif d >= datetime(2025, 2, 9, 12):
            # Pre-operational
            post_root = (
                f"{d:%Y%m%d/%Hz}/aifs-single/0p25/experimental/{product}"
                f"/{d:%Y%m%d%H%M%S}-{step}h-{product}-{product_suffix}.grib2"
            )
        else:
            post_root = (
                f"{d:%Y%m%d/%Hz}/aifs/0p25/{product}"
                f"/{d:%Y%m%d%H%M%S}-{step}h-{product}-{product_suffix}.grib2"
            )

        return mirrors(post_root, _HOSTS, kind=EccodesGribSource)
