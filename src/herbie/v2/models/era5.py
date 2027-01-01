"""
ERA5 template for Herbie v2.

The files are NetCDF, with one variable and many times each, so Herbie reads
only the part that is needed. See ``_netcdf.py``.

Data: https://registry.opendata.aws/nsf-ncar-era5/
License: https://apps.ecmwf.int/datasets/licences/copernicus/
"""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Self, Unpack

from herbie.v2._errors import DataNotFoundError
from herbie.v2._hosts import aws
from herbie.v2._listing import list_all
from herbie.v2._netcdf import NetCDFModel
from herbie.v2._sources import BucketSource, Source, ZarrCatalogEntry
from herbie.v2._times import is_several, parse_duration
from herbie.v2._typing import Common, DateLike, StepLike
from herbie.v2._variables import name_of

_BUCKET = aws("nsf-ncar-era5")
_FOLDERS = {
    "sfc": "e5.oper.an.sfc",
    "pl": "e5.oper.an.pl",
    "vinteg": "e5.oper.an.vinteg",
    "accumu": "e5.oper.fc.sfc.accumu",
    "instan": "e5.oper.fc.sfc.instan",
    "meanflux": "e5.oper.fc.sfc.meanflux",
    "minmax": "e5.oper.fc.sfc.minmax",
    "invariant": "e5.oper.invariant",
}
_LEVELS = {
    "pl": "pressure levels",
    "vinteg": "entire atmosphere",
    "invariant": "constant",
}
_FORECASTS = ("accumu", "instan", "meanflux", "minmax")
_NAME = (
    r"e5\.oper\.[\w.]+?\.\d+_\d+_(?P<variable>\w+)\.ll025\w\w"
    r"\.(?P<start>\d{10})_(?P<end>\d{10})\.nc"
)


def _time(text: str) -> datetime:
    return datetime.strptime(text, "%Y%m%d%H")


def _parse_name(
    groups: dict[str, str], *, run: datetime | None, product: str
) -> dict[str, Any] | None:
    """Return the columns for a file, or None if it does not have the run."""
    start, end = _time(groups["start"]), _time(groups["end"])
    if product in _FORECASTS:
        end -= timedelta(hours=12)  # It is where the next file starts.
    if run is not None and product != "invariant" and not start <= run <= end:
        return None
    name, units = name_of(groups["variable"], ["era5"])
    return {
        "variable": groups["variable"],
        "level": _LEVELS.get(product, "surface"),
        "name": name or None,
        "units": units or None,
    }


class ERA5(NetCDFModel):
    """
    ECMWF Reanalysis v5 (ERA5), from the archive of NSF NCAR on AWS.

    Hourly global weather since 1940 on a grid of 0.25 degrees. New months are
    added about three months later.

    Parameters
    ----------
    date : str or datetime
        Date and hour (UTC). For ``accumu``, ``instan``, ``meanflux`` and
        ``minmax`` it is the start of a short forecast, at 06 or 18.
    step : int, default 0
        Always 0, except for the short forecasts, which have 1–12.
    product : str, default "sfc"
        ``sfc``, ``pl`` (37 pressure levels), ``vinteg`` (vertical integrals),
        ``accumu`` (accumulations, such as rain), ``instan``, ``meanflux``,
        ``minmax`` or ``invariant`` (constant fields, such as the land mask).

    Notes
    -----
    A file has one variable for a day, half a month or a month, and is up to
    1.3 GB large. Herbie only reads the chunks that hold the time you ask for.

    Rain from 06 to 07 UTC is ``step=1`` of the run at 06: accumulations start
    again every hour.

    References
    ----------
    * https://registry.opendata.aws/nsf-ncar-era5/
    * https://confluence.ecmwf.int/display/CKB/ERA5%3A+data+documentation

    Examples
    --------
    >>> ds = ERA5("2025-01-05 04:00").xarray(":2t:")
    >>> H = ERA5("2025-01-05 04:00", product="pl")
    >>> ds = H.xarray(":t:", sel={"level": 500})
    """

    MODEL_NAME = "ERA5"
    MODEL_ORIGIN = "ECMWF"
    MODEL_TYPES = ("Global", "Analysis")
    MODEL_DESCRIPTION = "ECMWF Reanalysis v5"
    MODEL_WEBSITES = {
        "About the data": "https://registry.opendata.aws/nsf-ncar-era5/",
        "Documentation": "https://confluence.ecmwf.int/display/CKB/ERA5%3A+data+documentation",
    }

    FIRST_RUN = datetime(1940, 1, 1)
    DELAY = timedelta(days=130)
    REMOTE_READ = True
    LEVELS = {
        "pressure levels": (
            *(1000, 975, 950, 925, 900, 875, 850, 825, 800, 775, 750, 700, 650),
            *(600, 550, 500, 450, 400, 350, 300, 250, 225, 200, 175, 150, 125),
            *(100, 70, 50, 30, 20, 10, 7, 5, 3, 2, 1),
        )
    }

    PARAMS = {
        "product": {
            "default": "sfc",
            "valid": list(_FOLDERS),
            "aliases": {"surface": "sfc", "pressure": "pl"},
            "descriptions": {
                "sfc": "Surface and single-level fields",
                "pl": "37 pressure levels from 1000 to 1 hPa",
                "vinteg": "Vertical integrals and their fluxes",
                "accumu": "Accumulations over an hour, such as rain and radiation",
                "instan": "Fields that only the forecast has, such as gusts",
                "meanflux": "Mean rates and fluxes over an hour",
                "minmax": "Highest and lowest values in an hour",
                "invariant": "Constant fields, such as the land-sea mask",
            },
        },
    }

    ZARR_SOURCES = {
        # ERA5 as Google's ARCO-ERA5 project has it, with all levels in one store.
        # License: Copernicus; https://github.com/google-research/arco-era5
        ("arco", "analysis"): ZarrCatalogEntry(
            url=(
                "gs://gcp-public-data-arco-era5/ar/full_37-1h-0p25deg-chunk-1.zarr-v3"
            ),
            description=(
                "ARCO-ERA5 by Google: hourly from 1940, 0.25 deg, 37 levels; "
                "dims: time × level × latitude × longitude"
            ),
            open_kwargs={"chunks": None},
            storage_options={"token": "anon"},
        ),
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "sfc",
            "pl",
            "vinteg",
            "accumu",
            "instan",
            "meanflux",
            "minmax",
            "invariant",
            "surface",
            "pressure",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    @property
    def _is_forecast(self) -> bool:
        return self.params["product"] in _FORECASTS

    def _cycles(self) -> Sequence[int]:
        return (6, 18) if self._is_forecast else range(24)

    def _steps(self) -> Sequence[int]:
        return range(1, 13) if self._is_forecast else [0]

    def _time_dims(self) -> tuple[str | None, str | None]:
        if self._is_forecast:
            return "forecast_initial_time", "forecast_hour"
        return "time", None

    def _part(self) -> float:
        # The times that are in the same chunk, compared with those in a file.
        parts = {"pl": 1 / 24, "sfc": 27 / 744, "vinteg": 27 / 744, "invariant": 1}
        return parts.get(self.params["product"], 1 / 30)

    @staticmethod
    def _prefix(product: str, run: datetime) -> str:
        if product == "invariant":
            return f"{_FOLDERS[product]}/197901/"
        return f"{_FOLDERS[product]}/{run:%Y%m}/"

    def _build_sources(self) -> Mapping[str, Source]:
        product = self.params["product"]
        parse = functools.partial(_parse_name, run=self.date, product=product)
        return {
            "aws": BucketSource(
                bucket=_BUCKET,
                prefix=self._prefix(product, self.date),
                file_pattern=_NAME,
                parse_metadata=parse,
            )
        }

    @classmethod
    def latest(
        cls,
        step: StepLike = None,
        *,
        look_back: str | timedelta = "365 days",
        **options: Any,
    ) -> Self:
        """
        Return the newest hour that is available for every variable.

        Parameters
        ----------
        step, look_back, **options
            Same as for other models. New months appear after about three months.
        """
        several = {"step": step} | options
        if any(is_several(v) for k, v in several.items() if k != "priority"):
            raise TypeError("latest() looks for one time; use its date for others.")
        now = datetime.now(UTC).replace(tzinfo=None)
        month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        while month >= (now - parse_duration(look_back)).replace(day=1, hour=0):
            model = cls(month, step, **options)
            source = model._buckets["aws"]
            product = model.params["product"]
            if product == "invariant":
                return cls(now.replace(minute=0, second=0, microsecond=0), **options)
            last: dict[str, datetime] = {}
            for name in list_all(source.bucket, source.prefix):
                found = _ends(name.rpartition("/")[2])
                if found:
                    variable, end = found
                    last[variable] = max(end, last.get(variable, end))
            if last:
                end = min(last.values())
                if product in _FORECASTS:
                    end -= timedelta(hours=12)
                return cls(end, step, **options)
            month = (month - timedelta(days=1)).replace(day=1)
        raise DataNotFoundError(f"No ERA5 files were found in the last {look_back}.")


def _ends(name: str) -> tuple[str, datetime] | None:
    """Return the variable of a file and the end in its name."""
    match = re.fullmatch(_NAME, name)
    return (match["variable"], _time(match["end"])) if match else None
