"""GFS, GDAS, and GFSwave model templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import FTPPRD, NOMADS, aws, azure, google, mirrors
from herbie.v2._sources import GribSource, Source, ZarrCatalogEntry
from herbie.v2._typing import Common, DateLike, StepLike

# ---------------------------------------------------------------------------
# GFS  –  Main Deterministic Forecast
# ---------------------------------------------------------------------------


_HOURLY_THEN_3_HOURLY = [*range(121), *range(123, 385, 3)]

# Products that NCEI keeps: number of the grid, and its size in degrees.
_NCEI_GRIDS = {"pgrb2.0p50": (4, "0.5"), "pgrb2.1p00": (3, "1.0")}


class GFS(HerbieModel):
    """
    Global Forecast System (GFS) — NCEP global deterministic NWP model.

    NOAA's primary operational global model, produced four times per day
    (00, 06, 12, 18 UTC) on a global lat-lon grid with forecasts to 384 h.
    Data are available on three resolutions and in two parameter subsets
    (``pgrb2`` / ``pgrb2b``), a combined file (``pgrb2full``), and a
    surface-flux product on the native Gaussian grid (``sfluxgrb``).

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).  Must be on a 6-hourly boundary.
    step : int, default 0
        Forecast lead time in hours.  Valid range: 0–384.

        * For ``pgrb2.0p25`` / ``pgrb2b.0p25``: hourly f001–f120, then
          3-hourly f123–f384.
        * For all 0.50° and 1.00° products: f000 for analysis, then
          3-hourly f003, f006, … only (f001 and f002 are **not** produced).
        * For ``sfluxgrb``: hourly f000–f120, then 3-hourly f123–f384.
        * For ``pgrb2full.0p50``: f000 then 3-hourly f003–f384.

    product : str, default ``'pgrb2.0p25'``
        GRIB2 product/resolution combination.  See table below.

    Product table
    -------------
    *pgrb2* family (most commonly used parameters):

    +------------------+-----------------------------------------------------+
    | ``pgrb2.0p25``   | Common fields, global 0.25 deg lat-lon (default)    |
    | ``pgrb2.0p50``   | Common fields, global 0.50 deg lat-lon              |
    | ``pgrb2.1p00``   | Common fields, global 1.00 deg lat-lon              |
    +------------------+-----------------------------------------------------+

    *pgrb2b* family (supplementary / least commonly used parameters):

    +------------------+-----------------------------------------------------+
    | ``pgrb2b.0p25``  | Supplementary fields, 0.25 deg lat-lon              |
    | ``pgrb2b.0p50``  | Supplementary fields, 0.50 deg lat-lon              |
    | ``pgrb2b.1p00``  | Supplementary fields, 1.00 deg lat-lon              |
    +------------------+-----------------------------------------------------+

    *pgrb2full* (concatenation of pgrb2 + pgrb2b at 0.50 deg):

    +--------------------+---------------------------------------+
    | ``pgrb2full.0p50`` | All fields combined, 0.50 deg lat-lon |
    +--------------------+---------------------------------------+

    *sfluxgrb* (surface flux on the native T1534 semi-Lagrangian grid):

    +----------------+--------------------------------------------------------+
    | ``sfluxgrb``   | Surface flux fields; native Gaussian grid              |
    +----------------+--------------------------------------------------------+

    *anl* (the analysis itself, with fewer variables than f000):

    +---------------------+---------------------------------------------------+
    | ``pgrb2.0p25.anl``  | Common fields, 0.25 deg                           |
    | ``pgrb2.0p50.anl``  | Common fields, 0.50 deg                           |
    | ``pgrb2.1p00.anl``  | Common fields, 1.00 deg                           |
    | ``pgrb2b.0p25.anl`` | Supplementary fields, 0.25 deg                    |
    +---------------------+---------------------------------------------------+

    *goessimpgrb2* (what the GOES satellites would see):

    +-------------------------+-----------------------------------------------+
    | ``goessimpgrb2.0p25``   | Simulated brightness temperature, 0.25 deg    |
    | ``goessimpgrb2.grd221`` | The same on NCEP's grid 221 (North America,   |
    |                         | 32 km); no index                              |
    +-------------------------+-----------------------------------------------+

    Handy aliases for ``product``:

    +---------------+-----------------------+
    | ``'quarter'`` | ``pgrb2.0p25``        |
    | ``'half'``    | ``pgrb2.0p50``        |
    | ``'one'``     | ``pgrb2.1p00``        |
    | ``'0p25'``    | ``pgrb2.0p25``        |
    | ``'0p50'``    | ``pgrb2.0p50``        |
    | ``'1p00'``    | ``pgrb2.1p00``        |
    | ``'b0p25'``   | ``pgrb2b.0p25``       |
    | ``'b0p50'``   | ``pgrb2b.0p50``       |
    | ``'b1p00'``   | ``pgrb2b.1p00``       |
    | ``'full'``    | ``pgrb2full.0p50``    |
    | ``'sflux'``   | ``sfluxgrb``          |
    | ``'goes'``    | ``goessimpgrb2.0p25`` |
    | ``'anl'``     | ``pgrb2.0p25.anl``    |
    +---------------+-----------------------+

    Sources
    -------
    +-----------+--------------------------------------------------------------+
    | aws       | NOAA Big Data Program S3 (noaa-gfs-bdp-pds) -- recommended   |
    | nomads    | NCEP NOMADS HTTPS -- authoritative, ~2 days retention        |
    | ftpprd    | NCEP FTPPRD -- same data as NOMADS, alternate host           |
    | google    | Google Public Data (global-forecast-system GCS bucket)       |
    | azure     | Azure Open Datasets (noaagfs blob container)                 |
    | ncar_gdex | NCAR Geoscience Data Exchange d084001 -- 0.25 deg pgrb2      |
    |           | only, back to 2015-01-15; other file names, and no index     |
    | ncei      | NCEI archive -- 0.50 and 1.00 deg pgrb2 before 2021          |
    +-----------+--------------------------------------------------------------+

    Notes
    -----
    * ``aws`` is recommended: no rate limits, global CDN, wide history.
    * ``nomads`` and ``ftpprd`` only keep ~48 hours of data.
    * ``ncar_gdex`` uses a flat-directory layout with a different filename
      convention: ``gfs.0p25.YYYYMMDDHH.fFFF.grib2``.  Only 0.25 deg pgrb2.
    * ``azure`` keeps about three months, ``aws`` and ``google`` all runs since
      2021.
    * Before 2021, ``ncei`` has ``pgrb2.0p50`` (since 2007) and ``pgrb2.1p00``
      (since March 2004), but only f000, f003 and f006.

    References
    ----------
    NCO Products Inventory:
        https://www.nco.ncep.noaa.gov/pmb/products/gfs/
    GFS Overview (EMC):
        https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/gfs.php
    AWS Open Data Registry:
        https://registry.opendata.aws/noaa-gfs-bdp-pds/

    Examples
    --------
    >>> from herbie.v2 import GFS
    >>> H = GFS("2024-01-15 00:00", step=0)                          # 0.25 deg analysis
    >>> H = GFS("2024-01-15 12:00", step=48, product="0p50")         # 0.50 deg forecast
    >>> H = GFS("2024-01-15 00:00", step=24, product="pgrb2b.0p25")  # supplementary
    >>> H = GFS("2024-01-15 00:00", step=6,  product="sflux")        # surface flux
    >>> H.status()
    >>> H.inventory("TMP:2 m above ground")
    """

    MODEL_NAME = "GFS"
    MODEL_DESCRIPTION = "Global Forecast System -- NCEP deterministic global NWP"
    MODEL_ORIGIN = "NOAA"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/gfs/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/gfs.php",
        "Version history": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/gfs/implementations.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-gfs-bdp-pds/",
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/global-forecast",
        "NCAR archive": "https://gdex.ucar.edu/datasets/d084001/",
        "Zarr forecast": "https://dynamical.org/catalog/noaa-gfs-forecast/",
        "Zarr analysis": "https://dynamical.org/catalog/noaa-gfs-analysis/",
    }

    CYCLES = range(0, 24, 6)

    PARAMS = {
        "product": {
            "default": "pgrb2.0p25",
            "valid": [
                "pgrb2.0p25",
                "pgrb2.0p50",
                "pgrb2.1p00",
                "pgrb2b.0p25",
                "pgrb2b.0p50",
                "pgrb2b.1p00",
                "pgrb2full.0p50",
                "sfluxgrb",
                "goessimpgrb2.0p25",
                "goessimpgrb2.grd221",
                "pgrb2.0p25.anl",
                "pgrb2.0p50.anl",
                "pgrb2.1p00.anl",
                "pgrb2b.0p25.anl",
            ],
            "aliases": {
                # resolution shorthands -> pgrb2 (most common subset)
                "0p25": "pgrb2.0p25",
                "0p50": "pgrb2.0p50",
                "1p00": "pgrb2.1p00",
                # friendly resolution names
                "quarter": "pgrb2.0p25",
                "half": "pgrb2.0p50",
                "one": "pgrb2.1p00",
                # pgrb2b shorthands
                "b0p25": "pgrb2b.0p25",
                "b0p50": "pgrb2b.0p50",
                "b1p00": "pgrb2b.1p00",
                # combined and flux shorthands
                "full": "pgrb2full.0p50",
                "sflux": "sfluxgrb",
                "goes": "goessimpgrb2.0p25",
                "anl": "pgrb2.0p25.anl",
            },
            "descriptions": {
                "pgrb2.0p25": (
                    "Most common fields, 0.25 deg global lat-lon; "
                    "hourly f001-f120, 3-hourly f123-f384"
                ),
                "pgrb2.0p50": (
                    "Most common fields, 0.50 deg global lat-lon; "
                    "f000 analysis, then 3-hourly f003-f384"
                ),
                "pgrb2.1p00": (
                    "Most common fields, 1.00 deg global lat-lon; "
                    "f000 analysis, then 3-hourly f003-f384"
                ),
                "pgrb2b.0p25": (
                    "Supplementary/less common fields, 0.25 deg; "
                    "same time steps as pgrb2.0p25"
                ),
                "pgrb2b.0p50": (
                    "Supplementary/less common fields, 0.50 deg; "
                    "f000 analysis, then 3-hourly f003-f384"
                ),
                "pgrb2b.1p00": (
                    "Supplementary/less common fields, 1.00 deg; "
                    "f000 analysis, then 3-hourly f003-f384"
                ),
                "pgrb2full.0p50": (
                    "All fields (pgrb2 + pgrb2b combined), 0.50 deg; "
                    "f000 analysis, then 3-hourly f003-f384"
                ),
                "sfluxgrb": (
                    "Surface flux fields on native T1534 semi-Lagrangian Gaussian grid; "
                    "hourly f000-f120, 3-hourly f123-f384"
                ),
                "goessimpgrb2.0p25": (
                    "Simulated GOES satellite images (brightness temperature), "
                    "0.25 deg; 3-hourly f000-f180"
                ),
                "goessimpgrb2.grd221": (
                    "Simulated GOES satellite images, North America, 32 km; "
                    "3-hourly f000-f180"
                ),
                "pgrb2.0p25.anl": "Analysis, most common fields, 0.25 deg",
                "pgrb2.0p50.anl": "Analysis, most common fields, 0.50 deg",
                "pgrb2.1p00.anl": "Analysis, most common fields, 1.00 deg",
                "pgrb2b.0p25.anl": "Analysis, supplementary fields, 0.25 deg",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "pgrb2.0p25",
            "pgrb2.0p50",
            "pgrb2.1p00",
            "pgrb2b.0p25",
            "pgrb2b.0p50",
            "pgrb2b.1p00",
            "pgrb2full.0p50",
            "sfluxgrb",
            "goessimpgrb2.0p25",
            "goessimpgrb2.grd221",
            "pgrb2.0p25.anl",
            "pgrb2.0p50.anl",
            "pgrb2.1p00.anl",
            "pgrb2b.0p25.anl",
            "0p25",
            "0p50",
            "1p00",
            "quarter",
            "half",
            "one",
            "b0p25",
            "b0p50",
            "b1p00",
            "full",
            "sflux",
            "goes",
            "anl",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        product = self.params["product"]
        if product.endswith(".anl"):
            return [0]
        if product.startswith("goessimpgrb2"):
            return range(0, 181, 3)
        if product.endswith(("0p50", "1p00")):
            return range(0, 385, 3)
        return _HOURLY_THEN_3_HOURLY

    # ------------------------------------------------------------------
    # Zarr sources (cloud-optimised, no GRIB2 byte-range needed)
    # ------------------------------------------------------------------

    ZARR_SOURCES = {
        # ── dynamical.org analysis ─────────────────────────────────────────
        # Concatenation of the first 6 hours of every GFS forecast run,
        # providing a continuous hourly best-estimate analysis.
        # Dims: time × latitude × longitude
        # Time coverage: 2021-05-01 UTC to present, 1-hour steps.
        # Spatial: 0.25 deg global, longitude in [-180, 179.75].
        # License: CC BY 4.0
        # Citation: NOAA NWS NCEP GFS data processed by dynamical.org
        #   DOI: https://doi.org/10.5281/zenodo.18777399
        #
        # Variables (GRIB2 shortName in parentheses):
        #   temperature_2m (2t), minimum_temperature_2m (tmin),
        #   maximum_temperature_2m (tmax), relative_humidity_2m (2r),
        #   wind_u_10m (10u), wind_v_10m (10v),
        #   wind_u_100m (100u), wind_v_100m (100v),
        #   pressure_reduced_to_mean_sea_level (prmsl), pressure_surface (sp),
        #   precipitable_water_atmosphere (pwat), precipitation_surface (prate),
        #   percent_frozen_precipitation_surface (cpofp),
        #   categorical_rain_surface (crain), categorical_snow_surface (csnow),
        #   categorical_freezing_rain_surface (cfrzr),
        #   categorical_ice_pellets_surface (cicep),
        #   downward_short_wave_radiation_flux_surface (sdswrf),
        #   downward_long_wave_radiation_flux_surface (sdlwrf),
        #   total_cloud_cover_atmosphere (tcc),
        #   geopotential_height_cloud_ceiling (gh)
        ("dynamical", "analysis"): ZarrCatalogEntry(
            url="https://data.dynamical.org/noaa/gfs/analysis/latest.zarr",
            description=(
                "dynamical.org GFS analysis | 2021-05-01 to present | "
                "1-hr steps | 0.25 deg global | dims: time x latitude x longitude | "
                "21 surface variables | CC BY 4.0"
            ),
            open_kwargs={"chunks": "auto"},
        ),
        # ── dynamical.org forecast ─────────────────────────────────────────
        # Archive of complete GFS forecast runs from 2021-05-01 to present.
        # Dims: init_time × lead_time × latitude × longitude
        # init_time: every 6 h (00/06/12/18 UTC), 2021-05-01 to present.
        # lead_time: 0-120 h hourly, 123-384 h 3-hourly (matches pgrb2.0p25).
        # Spatial: 0.25 deg global, longitude in [-180, 179.75].
        # License: CC BY 4.0
        # NOTE: Icechunk v2 migration in progress; URL may change slightly.
        #   Subscribe to dynamical.org updates for breaking change notice.
        #
        # Same 21 atmospheric variables as the analysis store, plus:
        #   expected_forecast_length, ingested_forecast_length, valid_time
        ("dynamical", "forecast"): ZarrCatalogEntry(
            url="https://data.dynamical.org/noaa/gfs/forecast/latest.zarr",
            description=(
                "dynamical.org GFS forecast | inits 2021-05-01 to present | "
                "6-hr init cadence | 0-384 hr lead time | 0.25 deg global | "
                "dims: init_time x lead_time x latitude x longitude | "
                "21 surface variables | CC BY 4.0"
            ),
            open_kwargs={"chunks": "auto"},
        ),
    }

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        # The folder gained an ``atmos/`` level with GFS v16.
        atmos = "/atmos" if d >= datetime(2021, 3, 23) else ""
        folder = f"gfs.{d:%Y%m%d/%H}{atmos}"
        main = {
            "aws": aws("noaa-gfs-bdp-pds"),
            "nomads": f"{NOMADS}/gfs/prod",
            "ftpprd": f"{FTPPRD}/gfs/prod",
            "google": google("global-forecast-system"),
            "azure": azure("noaagfs", "gfs"),
        }
        if product == "sfluxgrb":
            name = f"gfs.t{d:%H}z.sfluxgrbf{self.step:03d}.grib2"
            return mirrors(f"{folder}/{name}", main)
        if product == "goessimpgrb2.grd221":
            name = f"gfs.t{d:%H}z.goessimpgrb2f{self.step:03d}.grd221"
            return mirrors(f"{folder}/{name}", main, index=[])
        if product.endswith(".anl"):
            return mirrors(f"{folder}/gfs.t{d:%H}z.{product}", main)

        sources = mirrors(f"{folder}/gfs.t{d:%H}z.{product}.f{self.step:03d}", main)
        if product == "pgrb2.0p25":
            # NCAR has a long archive with its own names.
            sources |= mirrors(
                f"{d:%Y/%Y%m%d}/gfs.0p25.{d:%Y%m%d%H}.f{self.step:03d}.grib2",
                {"ncar_gdex": "https://data.gdex.ucar.edu/d084001"},
                index=[],
            )
        elif product in _NCEI_GRIDS and d < datetime(2021, 1, 1) and self.step <= 6:
            sources["ncei"] = self._ncei()
        return sources

    def _ncei(self) -> Source:
        """Return the file of an older run at NCEI, which has its own names."""
        d = self.date
        number, grid = _NCEI_GRIDS[self.params["product"]]
        archive = (
            "https://www.ncei.noaa.gov/oa/prod-model/global-forecast-system/access"
        )
        run = f"{number}_{d:%Y%m%d_%H%M}_{self.step:03d}"
        if d >= datetime(2020, 5, 15):
            folder = f"grid-{number:03d}-{grid}-degree/analysis/{d:%Y%m/%Y%m%d}"
            return GribSource(f"{archive}/{folder}/gfs_{run}.grb2", [".inv"])
        # The files at 1 degree were GRIB1 until April 2017.
        ending = "grb" if number == 3 and d < datetime(2017, 4, 6) else "grb2"
        return GribSource(
            f"{archive}/historical/analysis/{d:%Y%m/%Y%m%d}/gfsanl_{run}.{ending}",
            [".inv"],
            index_replaces_extension=True,
        )


# ---------------------------------------------------------------------------
# GDAS  –  Global Data Assimilation System
# ---------------------------------------------------------------------------


class GDAS(HerbieModel):
    """
    Global Data Assimilation System (GDAS) — NCEP analysis and short-range.

    GDAS produces analyses and very short-range (0-9 h) forecasts four times
    per day.  It is the observation-assimilation backbone that initialises
    each GFS cycle.  Data are stored in the same AWS/GCS/Azure buckets as GFS
    but under a ``gdas.YYYYMMDD/HH/atmos/`` prefix.

    Parameters
    ----------
    date : str or datetime
        Analysis time (UTC).  Must be on a 6-hourly boundary.
    step : int, default 0
        Forecast lead time in hours.  Valid range: 0-9.
    product : str, default ``'pgrb2.0p25'``
        GRIB2 product.  See table below.

    Products
    --------
    +--------------------+----------------------------------------------------+
    | ``pgrb2.0p25``     | Pressure-level fields, global 0.25 deg lat-lon     |
    | ``pgrb2.1p00``     | Pressure-level fields, global 1.00 deg lat-lon     |
    | ``sfluxgrb``       | Surface flux, T574 Gaussian grid, f000-f009        |
    | ``pgrb2.1p00.anl`` | The analysis itself, 1.00 deg lat-lon              |
    +--------------------+----------------------------------------------------+

    Aliases: ``'0p25'`` -> ``pgrb2.0p25``, ``'1p00'`` -> ``pgrb2.1p00``,
    ``'sflux'`` -> ``sfluxgrb``, ``'anl'`` -> ``pgrb2.1p00.anl``.

    Sources: aws, nomads, ftpprd, google, azure

    Notes
    -----
    ``aws`` has many older files: 1.00 deg and surface flux since 2008, and
    0.25 deg since 22 June 2015. Until May 2016 the forecast is 3-hourly, and
    some days of 2015, 2016 and 2019 are missing.

    References
    ----------
    NCO Products Inventory:
        https://www.nco.ncep.noaa.gov/pmb/products/gfs/

    Examples
    --------
    >>> from herbie.v2 import GDAS
    >>> H = GDAS("2024-01-15 06:00", step=0)
    >>> H.inventory("TMP:500 mb")
    """

    MODEL_NAME = "GDAS"
    MODEL_DESCRIPTION = "Global Data Assimilation System -- NCEP analysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/gfs/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/gfs.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-gfs-bdp-pds/",
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/global-data-assimilation",
    }

    CYCLES = range(0, 24, 6)

    PARAMS = {
        "product": {
            "default": "pgrb2.0p25",
            "valid": ["pgrb2.0p25", "pgrb2.1p00", "sfluxgrb", "pgrb2.1p00.anl"],
            "aliases": {
                "0p25": "pgrb2.0p25",
                "1p00": "pgrb2.1p00",
                "sflux": "sfluxgrb",
                "anl": "pgrb2.1p00.anl",
            },
            "descriptions": {
                "pgrb2.0p25": (
                    "Pressure-level analysis/short forecast, global 0.25 deg lat-lon"
                ),
                "pgrb2.1p00": (
                    "Pressure-level analysis/short forecast, global 1.00 deg lat-lon"
                ),
                "sfluxgrb": "Surface flux fields on T574 Gaussian grid; f000-f009",
                "pgrb2.1p00.anl": "Analysis on pressure levels, 1.00 deg",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "pgrb2.0p25",
            "pgrb2.1p00",
            "sfluxgrb",
            "pgrb2.1p00.anl",
            "0p25",
            "1p00",
            "sflux",
            "anl",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        product = self.params["product"]
        if product.endswith(".anl"):
            return [0]
        hourly = product != "sfluxgrb" and self.date >= datetime(2016, 5, 11, 12)
        return range(0, 10, 1 if hourly else 3)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        # The folder gained an ``atmos/`` level with GFS v16.
        atmos = "/atmos" if d >= datetime(2021, 3, 23) else ""
        folder = f"gdas.{d:%Y%m%d/%H}{atmos}"
        main = {
            "aws": aws("noaa-gfs-bdp-pds"),
            "nomads": f"{NOMADS}/gfs/prod",
            "ftpprd": f"{FTPPRD}/gfs/prod",
            "google": google("global-forecast-system"),
            "azure": azure("noaagfs", "gfs"),
        }
        # The names were others before July 2017, June 2019 and January 2015.
        run = f"{'gdas' if d >= datetime(2017, 7, 19, 12) else 'gdas1'}.t{d:%H}z"
        if product == "sfluxgrb":
            digits = 3 if d >= datetime(2019, 6, 12, 12) else 2
            name = f"{run}.sfluxgrbf{self.step:0{digits}d}.grib2"
        elif product.startswith("pgrb2.1p00") and d < datetime(2015, 1, 15):
            part = "anl" if product.endswith(".anl") else f"f{self.step:02d}"
            name = f"{run}.pgrb{part}.grib2"
        elif product.endswith(".anl"):
            name = f"{run}.{product}"
        else:
            name = f"{run}.{product}.f{self.step:03d}"
        return mirrors(f"{folder}/{name}", main)


# ---------------------------------------------------------------------------
# GFSWave  –  GFS-coupled wave model (GFSwave)
# ---------------------------------------------------------------------------


class GFSWave(HerbieModel):
    """
    GFS-coupled wave model (GFSwave) -- replaced Multi-Grid WW3 on 2022-03-22.

    Provides significant wave height, period, direction, and related fields
    on several regional and global domains.  All domains cover f000-f384.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).  Must be on a 6-hourly boundary.
    step : int, default 0
        Forecast lead time in hours.  Valid range: 0-384.
    product : str, default ``'global.0p16'``
        Domain and resolution.  See table below.

    Products
    --------
    +-----------------+-------------------------------------------------------+
    | ``global.0p16`` | Global domain, 0.16 deg lat-lon (default)             |
    | ``global.0p25`` | Global domain, 0.25 deg lat-lon                       |
    | ``gsouth.0p25`` | Global South domain, 0.25 deg lat-lon                 |
    | ``arctic.9km``  | Arctic domain, ~9 km polar stereographic              |
    | ``epacif.0p16`` | East Pacific domain, 0.16 deg lat-lon                 |
    | ``wcoast.0p16`` | US West Coast domain, 0.16 deg lat-lon                |
    | ``atlocn.0p16`` | North Atlantic domain, 0.16 deg lat-lon               |
    +-----------------+-------------------------------------------------------+

    Aliases: ``'global'`` -> ``global.0p16``, ``'arctic'`` -> ``arctic.9km``,
    ``'epacif'`` -> ``epacif.0p16``, ``'wcoast'`` -> ``wcoast.0p16``,
    ``'atlocn'`` -> ``atlocn.0p16``.

    Notes
    -----
    * Files live under ``gfs.YYYYMMDD/HH/wave/gridded/`` on all archives.
    * The files are named ``gfswave.tCCz.<product>.fFFF.grib2``.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/gfs/ (wave section)

    Examples
    --------
    >>> from herbie.v2 import GFSWave
    >>> H = GFSWave("2024-01-15 00:00", step=24, product="atlocn.0p16")
    >>> H.inventory("HTSGW")
    >>> H = GFSWave("2024-01-15 00:00", step=0, product="arctic")
    """

    MODEL_NAME = "GFSWave"
    MODEL_DESCRIPTION = "GFS-coupled wave model (GFSwave)"
    MODEL_ORIGIN = "NOAA"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/gfs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-gfs-bdp-pds/",
    }

    CYCLES = range(0, 24, 6)
    STEPS = _HOURLY_THEN_3_HOURLY
    FIRST_RUN = datetime(2021, 3, 23)

    PARAMS = {
        "product": {
            "default": "global.0p16",
            "valid": [
                "global.0p16",
                "global.0p25",
                "gsouth.0p25",
                "arctic.9km",
                "epacif.0p16",
                "wcoast.0p16",
                "atlocn.0p16",
            ],
            "aliases": {
                "global": "global.0p16",
                "arctic": "arctic.9km",
                "epacif": "epacif.0p16",
                "wcoast": "wcoast.0p16",
                "atlocn": "atlocn.0p16",
            },
            "descriptions": {
                "global.0p16": "Global domain, 0.16 deg lat-lon",
                "global.0p25": "Global domain, 0.25 deg lat-lon",
                "gsouth.0p25": "Global South domain, 0.25 deg lat-lon",
                "arctic.9km": "Arctic domain, ~9 km polar stereographic grid",
                "epacif.0p16": "East Pacific domain, 0.16 deg lat-lon",
                "wcoast.0p16": "US West Coast domain, 0.16 deg lat-lon",
                "atlocn.0p16": "North Atlantic domain, 0.16 deg lat-lon",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "global.0p16",
            "global.0p25",
            "gsouth.0p25",
            "arctic.9km",
            "epacif.0p16",
            "wcoast.0p16",
            "atlocn.0p16",
            "global",
            "arctic",
            "epacif",
            "wcoast",
            "atlocn",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    _SYSTEM = "gfs"

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        name = (
            f"{self._SYSTEM}wave.t{d:%H}z.{self.params['product']}."
            f"f{self.step:03d}.grib2"
        )
        return mirrors(
            f"{self._SYSTEM}.{d:%Y%m%d/%H}/wave/gridded/{name}",
            {
                "aws": aws("noaa-gfs-bdp-pds"),
                "nomads": f"{NOMADS}/gfs/prod",
                "ftpprd": f"{FTPPRD}/gfs/prod",
                "google": google("global-forecast-system"),
                "azure": azure("noaagfs", "gfs"),
            },
        )


class GDASWave(GFSWave):
    """
    Waves of the Global Data Assimilation System (GDAS).

    Like ``GFSWave``, but made later, with more observations, and only nine
    hours of forecast.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00, 06, 12 or 18 UTC.
    step : int, default 0
        Forecast lead time in hours (0–9).
    product : str, default ``'global.0p16'``
        Domain and grid, the same as for ``GFSWave``.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/wave/
    * https://polar.ncep.noaa.gov/waves/
    """

    MODEL_NAME = "GDASWave"
    MODEL_DESCRIPTION = "Global wave analysis of GDAS"
    MODEL_ORIGIN = "NOAA"
    STEPS = range(10)
    _SYSTEM = "gdas"
