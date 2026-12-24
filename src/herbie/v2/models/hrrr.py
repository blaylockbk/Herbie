"""HRRR and HRRRAK model templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, azure, google, mirrors
from herbie.v2._sources import Source, ZarrCatalogEntry
from herbie.v2._times import parse_date
from herbie.v2._typing import Common, DateLike, StepLike

if TYPE_CHECKING:
    import xarray as xr

# ---------------------------------------------------------------------------
# Utah hrrrzarr store factory (per-variable, per-date access pattern)
# ---------------------------------------------------------------------------


def _utah_store(
    date=None,
    product: str = "analysis",
    variable: str = "TMP",
    level: str = "surface",
    **_,
) -> xr.Dataset:
    """
    Open one variable from the Utah/MesoWest HRRR Zarr PDS bucket.

    The hrrrzarr bucket stores each variable as a separate zarr group; two
    groups must be opened together with ``open_mfdataset``::

        hrrrzarr/sfc/{YYYYMMDD}/{YYYYMMDD}_{HH}z_anl.zarr/{level}/{variable}
        hrrrzarr/sfc/{YYYYMMDD}/{YYYYMMDD}_{HH}z_anl.zarr/{level}/{variable}/{level}

    Parameters
    ----------
    date
        Model initialisation datetime (required).
    product
        ``'analysis'`` (step=0) or ``'forecast'`` (step≥1).
    variable
        GRIB2 short name, e.g. ``'TMP'``, ``'UGRD'``, ``'REFC'``.
    level
        Level type: ``'surface'``, ``'pressure'``, ``'hybrid'``, etc.
    """
    import s3fs  # ty: ignore[import-not-found]
    import xarray as xr

    if date is None:
        raise ValueError(
            "source='mesowest' needs date=, for example date='2021-01-01 00:00'."
        )
    dt = parse_date(date)
    product_str = "anl" if product == "analysis" else "fcst"
    root = (
        f"hrrrzarr/sfc/{dt:%Y%m%d}/"
        f"{dt:%Y%m%d}_{dt:%H}z_{product_str}.zarr/{level}/{variable}"
    )

    s3 = s3fs.S3FileSystem(anon=True)

    def _map(path: str):
        return s3fs.S3Map(path, s3=s3)

    return xr.open_mfdataset(
        [_map(root), _map(f"{root}/{level}")],
        engine="zarr",
        combine="by_coords",
    )


class HRRR(HerbieModel):
    """
    High-Resolution Rapid Refresh (HRRR) — CONUS.

    NOAA's 3-km hourly convection-allowing model covering the
    contiguous United States.  Initialized every hour; forecasts extend
    to 18 h (48 h for the 00, 06, 12, and 18 UTC cycles).

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int or str, default 0
        Forecast lead time in hours (``0``–``18`` or ``0``–``48``).
        Text such as ``"6h"`` or ``"1 day"`` is also accepted.
    product : {'sfc', 'prs', 'nat', 'subh'}, default 'sfc'
        Output product type:

        ``'sfc'``
            2-D surface fields — the most commonly used product.
            ~100 variables, ~3-km horizontal resolution.
        ``'prs'``
            3-D pressure-level fields.
            ~700 variables across 50 pressure levels.
        ``'nat'``
            Native hybrid-sigma-level fields.
        ``'subh'``
            Sub-hourly (15-minute) output (step 00–18 only).

        Aliases: ``surface→sfc``, ``pressure→prs``,
        ``native→nat``, ``subhourly→subh``.
    priority : list of str, optional
        Source priority order.  Default: aws → google → nomads → azure → pando.
    save_dir : str or Path, optional
        Root directory for local file storage.
    overwrite : bool, default False
        Re-download even if a local copy already exists.

    Examples
    --------
    >>> from herbie.v2 import HRRR
    >>> H = HRRR("2024-06-15 18:00", step=6, product="sfc")
    >>> H.inventory("TMP:2 m above ground")
    >>> ds = H.xarray("TMP:2 m above ground")

    References
    ----------
    * https://rapidrefresh.noaa.gov/hrrr/
    * https://www.nco.ncep.noaa.gov/pmb/products/hrrr/
    * https://registry.opendata.aws/noaa-hrrr-pds/
    """

    MODEL_NAME = "HRRR"
    MODEL_DESCRIPTION = "High-Resolution Rapid Refresh — CONUS"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hrrr/",
        "NOAA GSL": "https://rapidrefresh.noaa.gov/hrrr/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-hrrr-pds/",
        "Utah archive": "https://mesowest.utah.edu/html/hrrr/",
        "Zarr forecast": "https://dynamical.org/catalog/noaa-hrrr-forecast-48-hour/",
        "Zarr analysis": "https://dynamical.org/catalog/noaa-hrrr-analysis/",
    }

    FIRST_RUN = datetime(2014, 7, 30)

    PARAMS = {
        "product": {
            "default": "sfc",
            "valid": ["sfc", "prs", "nat", "subh"],
            "aliases": {
                "surface": "sfc",
                "pressure": "prs",
                "native": "nat",
                "subhourly": "subh",
            },
            "descriptions": {
                "sfc": "2D surface-level fields; 3-km resolution",
                "prs": "3D pressure-level fields; 3-km resolution",
                "nat": "Native hybrid-sigma-level fields; 3-km resolution",
                "subh": "Sub-hourly (15-min) fields; 3-km resolution",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "sfc", "prs", "nat", "subh", "surface", "pressure", "native", "subhourly"
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        long = self.date.hour % 6 == 0 and self.params["product"] != "subh"
        return range(49 if long else 19)

    ZARR_SOURCES = {
        # ── dynamical.org ──────────────────────────────────────────────────
        # Continuous rolling archives. No date/step needed; slice with .sel().
        # Requires: xarray>=2025.1.2, zarr>=3.0.8
        ("dynamical", "analysis"): ZarrCatalogEntry(
            url="https://data.dynamical.org/noaa/hrrr/analysis/latest.zarr",
            description=(
                "dynamical.org HRRR analysis | 2014–present | 1-hr | dims: time × y × x"
            ),
            time_dim="time",
            lead_time_dim=None,
            open_kwargs={"chunks": "auto"},
        ),
        ("dynamical", "forecast"): ZarrCatalogEntry(
            url="https://data.dynamical.org/noaa/hrrr/forecast-48-hour/latest.zarr",
            description=(
                "dynamical.org HRRR 48-hr forecast | 2018–present | "
                "00/06/12/18Z only | dims: init_time × lead_time × y × x"
            ),
            time_dim="init_time",
            lead_time_dim="lead_time",
            open_kwargs={"chunks": "auto"},
        ),
        # ── Utah / MesoWest hrrrzarr (AWS Open Data) ───────────────────────
        # One zarr group per variable per date. Requires date=, variable=,
        # level= kwargs passed to from_zarr(). Also requires: pip install s3fs
        ("mesowest", "analysis"): ZarrCatalogEntry(
            url="s3://hrrrzarr/sfc/",
            description=(
                "Utah/MesoWest hrrrzarr | 2015–present | per-variable | "
                "pass date=, variable=, level= to from_zarr()"
            ),
            time_dim="time",
            storage_options={"anon": True},
            store_factory=lambda **kw: _utah_store(product="analysis", **kw),
        ),
        ("mesowest", "forecast"): ZarrCatalogEntry(
            url="s3://hrrrzarr/sfc/",
            description=(
                "Utah/MesoWest hrrrzarr | 2015–present | per-variable | "
                "pass date=, variable=, level= to from_zarr()"
            ),
            time_dim="time",
            storage_options={"anon": True},
            store_factory=lambda **kw: _utah_store(product="forecast", **kw),
        ),
    }

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        name = f"hrrr.t{d:%H}z.wrf{product}f{self.step:02d}.grib2"
        pando = f"hrrr/{product}/{d:%Y%m%d}/{name}"
        return {
            **mirrors(
                f"hrrr.{d:%Y%m%d}/conus/{name}",
                {
                    "aws": aws("noaa-hrrr-bdp-pds"),
                    "google": google("high-resolution-rapid-refresh"),
                    "nomads": f"{NOMADS}/hrrr/prod",
                    "azure": azure("noaahrrr", "hrrr"),
                },
            ),
            **mirrors(
                pando,
                {
                    "pando": "https://pando-rgw01.chpc.utah.edu",
                    "pando2": "https://pando-rgw02.chpc.utah.edu",
                },
            ),
        }


class HRRRAK(HerbieModel):
    """
    High-Resolution Rapid Refresh — Alaska (HRRR-AK).

    The Alaska domain version of the HRRR, running at 3-km resolution
    over Alaska and surrounding waters.  Initialized every 3 hours;
    forecasts extend to 48 h for the 00, 06, 12, and 18 UTC cycles and to 18 h
    for the others.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int or str, default 0
        Forecast lead time in hours (0–48, or 0–18).
    product : {'sfc', 'prs', 'nat', 'subh'}, default 'prs'
        Output product type (same options as HRRR).
    priority : list of str, optional
        Source priority.  Default: nomads → aws → google → azure.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/hrrr/
    """

    MODEL_NAME = "HRRRAK"
    MODEL_DESCRIPTION = "High-Resolution Rapid Refresh — Alaska"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hrrr/",
        "NOAA GSL": "https://rapidrefresh.noaa.gov/hrrr/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-hrrr-pds/",
        "Utah archive": "https://mesowest.utah.edu/html/hrrr/",
    }

    CYCLES = range(0, 24, 3)

    PARAMS = {
        "product": {
            "default": "prs",
            "valid": ["sfc", "prs", "nat", "subh"],
            "aliases": {
                "surface": "sfc",
                "pressure": "prs",
                "native": "nat",
                "subhourly": "subh",
            },
            "descriptions": {
                "sfc": "2D surface-level fields; 3-km resolution",
                "prs": "3D pressure-level fields; 3-km resolution",
                "nat": "Native hybrid-sigma-level fields; 3-km resolution",
                "subh": "Sub-hourly (15-min) fields; 3-km resolution",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "sfc", "prs", "nat", "subh", "surface", "pressure", "native", "subhourly"
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        long = self.date.hour % 6 == 0 and self.params["product"] != "subh"
        return range(49 if long else 19)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        name = f"hrrr.t{d:%H}z.wrf{product}f{self.step:02d}.ak.grib2"
        return {
            **mirrors(
                f"hrrr.{d:%Y%m%d}/alaska/{name}",
                {
                    "nomads": f"{NOMADS}/hrrr/prod",
                    "aws": aws("noaa-hrrr-bdp-pds"),
                    "google": google("high-resolution-rapid-refresh"),
                    "azure": azure("noaahrrr", "hrrr"),
                },
            ),
            **mirrors(
                f"hrrr/{product}/{d:%Y%m%d}/{name}",
                {"pando": "https://pando-rgw01.chpc.utah.edu"},
            ),
        }
