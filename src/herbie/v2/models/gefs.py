"""Global Ensemble Forecast System templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, azure, google, mirrors
from herbie.v2._sources import GribSource, Source
from herbie.v2._typing import Common, DateLike, StepLike


class GEFS(HerbieModel):
    """
    NOAA Global Ensemble Forecast System (GEFS).

    20–31 member ensemble.  Available since 2017 on AWS.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–384).
    product : str, default 'atmos.5'
        Output grid:

        ``'atmos.5'``   Half-degree primary atmospheric fields (~83 variables).
        ``'atmos.5b'``  Half-degree secondary fields (~500 variables).
        ``'atmos.25'``  Quarter-degree primary fields (~35 variables).
        ``'wave'``      Global wave products.
        ``'chem.5'``    Aerosols in 3D, half-degree; to 120 h.
        ``'chem.25'``   Aerosols in 2D, quarter-degree; to 120 h.

        Only the first two exist before 2020-09-23.

    member : int or str, default 0
        Ensemble member.  ``0`` = control run; ``1``–``30`` = perturbation
        members; ``'avg'`` = ensemble mean; ``'spr'`` = spread; ``'prob'`` =
        chance of high waves, only for ``'wave'``. Not used for the aerosols,
        which have one forecast.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/gens/
    * https://registry.opendata.aws/noaa-gefs/
    """

    MODEL_NAME = "GEFS"
    MODEL_DESCRIPTION = "NOAA Global Ensemble Forecast System"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/gens/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/gefs.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-gefs/",
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/global-ensemble-forecast",
        "Zarr forecast": "https://dynamical.org/catalog/noaa-gefs-forecast-35-day/",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2017, 1, 1)

    PARAMS = {
        "product": {
            "default": "atmos.5",
            "valid": ["atmos.5", "atmos.5b", "atmos.25", "wave", "chem.5", "chem.25"],
            "descriptions": {
                "atmos.5": "Half-degree primary atmos fields (~83 variables)",
                "atmos.5b": "Half-degree secondary atmos fields (~500 variables)",
                "atmos.25": "Quarter-degree primary atmos fields (~35 variables)",
                "wave": "Global wave products",
                "chem.5": "Aerosols in 3D, 0.5°",
                "chem.25": "Aerosols in 2D, 0.25°",
            },
        },
        "member": {
            "help": "Ensemble member, or a statistic of all; not used for chem",
            "default": 0,
            "valid": list(range(31)) + ["avg", "spr", "prob"],
            "aliases": {"control": 0, "mean": "avg", "spread": "spr"},
            "descriptions": {
                0: "Control run",
                "avg": "Ensemble mean",
                "spr": "Ensemble spread",
                "prob": "Probabilities; only for wave",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["atmos.5", "atmos.5b", "atmos.25", "wave", "chem.5", "chem.25"]
        | None = None,
        member: int
        | Literal["avg", "spr", "prob", "control", "mean", "spread"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, member=member, **common)

    def _validate_params(self) -> None:
        if self.params["member"] == "prob" and self.params["product"] != "wave":
            raise ValueError("GEFS member='prob' only exists for product='wave'.")

    def _steps(self) -> Sequence[int]:
        product = self.params["product"]
        if product == "atmos.25":
            return range(0, 241, 3)
        if product.startswith("chem"):
            return range(0, 121, 3)
        longest = 840 if self.date.hour == 0 and product != "wave" else 384
        return [*range(0, 241, 3), *range(246, longest + 1, 6)]

    def _build_sources(self) -> Mapping[str, Source]:
        d, step = self.date, self.step
        product, member = self.params["product"], self.params["member"]
        if isinstance(member, int):
            member = f"p{member:02d}" if member else "c00"
        elif product == "wave":
            member = {"avg": "mean", "spr": "spread"}.get(member, member)

        folder = f"gefs.{d:%Y%m%d/%H}"
        run = f"t{d:%H}z"
        if d < datetime(2018, 7, 27):
            paths = {
                "atmos.5": f"ge{member}.{run}.pgrb2af{step:03d}",
                "atmos.5b": f"ge{member}.{run}.pgrb2bf{step:03d}",
            }
        elif d < datetime(2020, 9, 23):
            paths = {
                "atmos.5": f"pgrb2a/ge{member}.{run}.pgrb2af{step:02d}",
                "atmos.5b": f"pgrb2b/ge{member}.{run}.pgrb2bf{step:02d}",
            }
        else:
            paths = {
                "atmos.5": f"atmos/pgrb2ap5/ge{member}.{run}.pgrb2a.0p50.f{step:03d}",
                "atmos.5b": f"atmos/pgrb2bp5/ge{member}.{run}.pgrb2b.0p50.f{step:03d}",
                "atmos.25": f"atmos/pgrb2sp25/ge{member}.{run}.pgrb2s.0p25.f{step:03d}",
                "wave": (
                    f"wave/gridded/gefs.wave.{run}.{member}.global.0p25."
                    f"f{step:03d}.grib2"
                ),
                "chem.5": f"chem/pgrb2ap5/gefs.chem.{run}.a3d_0p50.f{step:03d}.grib2",
                "chem.25": f"chem/pgrb2ap25/gefs.chem.{run}.a2d_0p25.f{step:03d}.grib2",
            }
        if product not in paths:
            raise ValueError(
                f"GEFS product={product!r} does not exist before 2020-09-23. "
                f"Choose one of {list(paths)}."
            )
        return mirrors(
            f"{folder}/{paths[product]}",
            {
                "aws": aws("noaa-gefs-pds"),
                "nomads": f"{NOMADS}/gens/prod",
                "google": google("gfs-ensemble-forecast-system"),
                "azure": azure("noaagefs", "gefs"),
            },
        )


_VARIABLES = {
    "acpcp_sfc": "Convective precipitation",
    "apcp_sfc": "Total precipitation",
    "cape_sfc": "CAPE",
    "cin_sfc": "Convective inhibition",
    "dlwrf_sfc": "Downward long-wave radiation at the surface",
    "dswrf_sfc": "Downward short-wave radiation at the surface",
    "gflux_sfc": "Ground heat flux",
    "gust_sfc": "Wind gust",
    "hgt_ceiling": "Height of the cloud ceiling",
    "hgt_hybr": "Geopotential height, lowest four model levels",
    "hgt_pres": "Geopotential height, pressure levels",
    "hgt_pres_abv700mb": "Geopotential height, above 700 mb; days 1–10",
    "hgt_sfc": "Height of the surface",
    "hlcy_hgt": "Storm-relative helicity",
    "lhtfl_sfc": "Latent heat flux",
    "ncpcp_sfc": "Large-scale precipitation",
    "pbl_hgt": "Height of the boundary layer",
    "pres_hybr": "Pressure, lowest four model levels",
    "pres_msl": "Mean sea level pressure",
    "pres_pvor": "Pressure at 2 PVU",
    "pres_sfc": "Surface pressure",
    "pvort_isen": "Potential vorticity on isentropic surfaces",
    "pwat_eatm": "Precipitable water",
    "rh_hybr": "Relative humidity, lowest four model levels",
    "sfcr_sfc": "Surface roughness",
    "shtfl_sfc": "Sensible heat flux",
    "soilw_bgrnd": "Soil moisture",
    "spfh_2m": "Specific humidity at 2 m",
    "spfh_pres": "Specific humidity, pressure levels",
    "spfh_pres_abv700mb": "Specific humidity, above 700 mb; days 1–10",
    "tcdc_eatm": "Total cloud cover",
    "tmax_2m": "Maximum temperature at 2 m",
    "tmin_2m": "Minimum temperature at 2 m",
    "tmp_2m": "Temperature at 2 m",
    "tmp_hybr": "Temperature, lowest four model levels",
    "tmp_pres": "Temperature, pressure levels",
    "tmp_pres_abv700mb": "Temperature, above 700 mb; days 1–10",
    "tmp_pvor": "Temperature at 2 PVU",
    "tmp_sfc": "Temperature of the surface",
    "tozne_eatm": "Total ozone",
    "tsoil_bgrnd": "Soil temperature",
    "uflx_sfc": "Eastward momentum flux",
    "ugrd_hgt": "Eastward wind at 10 m and 100 m",
    "ugrd_hybr": "Eastward wind, lowest four model levels",
    "ugrd_pres": "Eastward wind, pressure levels",
    "ugrd_pres_abv700mb": "Eastward wind, above 700 mb; days 1–10",
    "ugrd_pvor": "Eastward wind at 2 PVU",
    "ulwrf_sfc": "Upward long-wave radiation at the surface",
    "ulwrf_tatm": "Upward long-wave radiation at the top of the atmosphere",
    "uswrf_sfc": "Upward short-wave radiation at the surface",
    "vflx_sfc": "Northward momentum flux",
    "vgrd_hgt": "Northward wind at 10 m and 100 m",
    "vgrd_hybr": "Northward wind, lowest four model levels",
    "vgrd_pres": "Northward wind, pressure levels",
    "vgrd_pres_abv700mb": "Northward wind, above 700 mb; days 1–10",
    "vgrd_pvor": "Northward wind at 2 PVU",
    "vvel_pres": "Vertical velocity, pressure levels",
    "vvel_pres_abv700mb": "Vertical velocity, above 700 mb; days 1–10",
    "watr_sfc": "Water runoff",
    "weasd_sfc": "Water equivalent of the snow",
}
_Variable = Literal[
    "acpcp_sfc",
    "apcp_sfc",
    "cape_sfc",
    "cin_sfc",
    "dlwrf_sfc",
    "dswrf_sfc",
    "gflux_sfc",
    "gust_sfc",
    "hgt_ceiling",
    "hgt_hybr",
    "hgt_pres",
    "hgt_pres_abv700mb",
    "hgt_sfc",
    "hlcy_hgt",
    "lhtfl_sfc",
    "ncpcp_sfc",
    "pbl_hgt",
    "pres_hybr",
    "pres_msl",
    "pres_pvor",
    "pres_sfc",
    "pvort_isen",
    "pwat_eatm",
    "rh_hybr",
    "sfcr_sfc",
    "shtfl_sfc",
    "soilw_bgrnd",
    "spfh_2m",
    "spfh_pres",
    "spfh_pres_abv700mb",
    "tcdc_eatm",
    "tmax_2m",
    "tmin_2m",
    "tmp_2m",
    "tmp_hybr",
    "tmp_pres",
    "tmp_pres_abv700mb",
    "tmp_pvor",
    "tmp_sfc",
    "tozne_eatm",
    "tsoil_bgrnd",
    "uflx_sfc",
    "ugrd_hgt",
    "ugrd_hybr",
    "ugrd_pres",
    "ugrd_pres_abv700mb",
    "ugrd_pvor",
    "ulwrf_sfc",
    "ulwrf_tatm",
    "uswrf_sfc",
    "vflx_sfc",
    "vgrd_hgt",
    "vgrd_hybr",
    "vgrd_pres",
    "vgrd_pres_abv700mb",
    "vgrd_pvor",
    "vvel_pres",
    "vvel_pres_abv700mb",
    "watr_sfc",
    "weasd_sfc",
]


class GEFSReforecast(HerbieModel):
    """
    GEFS version 12 reforecast, 2000–2019.

    Forecasts of the past made with one version of the model, for finding
    its usual errors. Each file has one variable at all lead times.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00 UTC of any day from 2000 to
        2019.
    variable : str, default 'tmp_2m'
        Variable and level, such as ``'apcp_sfc'`` or ``'hgt_pres'``.
        Pressure levels above 700 mb have their own files at 0.5°, such as
        ``'hgt_pres_abv700mb'``.
    days : {'1-10', '10-16', '10-35'}, default '1-10'
        Part of the forecast. The first ten days are at 0.25°, later ones at
        0.5°. Runs of Wednesday go to day 35 (``'10-35'``), the others to day
        16 (``'10-16'``).
    member : int, default 0
        ``0`` is the control run, ``1``–``4`` are the perturbed members. Runs
        of Wednesday have ten.

    Examples
    --------
    >>> H = GEFSReforecast("2017-08-23", variable="apcp_sfc")
    >>> H.inventory(":72-78 hour acc")

    References
    ----------
    * https://registry.opendata.aws/noaa-gefs-reforecast/
    * https://noaa-gefs-retrospective.s3.amazonaws.com/Description_of_reforecast_data.pdf
    """

    MODEL_NAME = "GEFSReforecast"
    MODEL_DESCRIPTION = "GEFS version 12 reforecast, 2000–2019"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "AWS Open Data": "https://registry.opendata.aws/noaa-gefs-reforecast/",
        "Description": "https://noaa-gefs-retrospective.s3.amazonaws.com/Description_of_reforecast_data.pdf",
    }

    CYCLES = (0,)
    FIRST_RUN = datetime(2000, 1, 1)
    LAST_RUN = datetime(2019, 12, 31)

    PARAMS = {
        "variable": {
            "default": "tmp_2m",
            "valid": [*_VARIABLES],
            "descriptions": _VARIABLES,
        },
        "days": {
            "default": "1-10",
            "valid": ["1-10", "10-16", "10-35"],
            "descriptions": {
                "1-10": "First ten days, 0.25°",
                "10-16": "Up to day 16, 0.5°; not on Wednesdays",
                "10-35": "Up to day 35, 0.5°; only on Wednesdays",
            },
        },
        "member": {
            "help": "Ensemble member; 5–10 only on Wednesdays",
            "default": 0,
            "valid": list(range(11)),
            "aliases": {"control": 0},
            "descriptions": {0: "Control run"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        variable: _Variable | None = None,
        days: Literal["1-10", "10-16", "10-35"] | None = None,
        member: int | Literal["control"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, variable=variable, days=days, member=member, **common
        )

    def _reasons(self) -> list[str]:
        days, member = self.params["days"], self.params["member"]
        wednesday = self.date.weekday() == 2
        reasons = super()._reasons()
        if days != "1-10" and wednesday != (days == "10-35"):
            instead = "10-35" if wednesday else "10-16"
            reasons.append(f"A run of a {self.date:%A} has days={instead!r}.")
        if member > 4 and not wednesday:
            reasons.append("Only runs of Wednesday have more than 4 members.")
        if days != "1-10" and self.params["variable"].endswith("abv700mb"):
            reasons.append(
                "The files for levels above 700 mb only exist for days='1-10'."
            )
        return reasons

    def _build_sources(self) -> Mapping[str, Source]:
        d, member = self.date, self.params["member"]
        member = f"p{member:02d}" if member else "c00"
        name = f"{self.params['variable']}_{d:%Y%m%d%H}_{member}.grib2"
        return mirrors(
            f"GEFSv12/reforecast/{d:%Y/%Y%m%d%H}/{member}/"
            f"Days:{self.params['days']}/{name}",
            {"aws": aws("noaa-gefs-retrospective")},
        )


class GEFSWaveReforecast(HerbieModel):
    """
    GEFS version 12 wave reforecast, 2000–2019.

    Waves of the past made with one version of the model. Each file has all
    variables of a member at all lead times (about 1.8 GB), so take a subset.

    Parameters
    ----------
    date : str or datetime
        Day of the run, from 2000-01-08 to 2019. Runs start at 03 UTC.
    member : int, default 0
        ``0`` is the control run, ``1``–``4`` are the perturbed members. Runs
        of Wednesday have ten.

    Examples
    --------
    >>> H = GEFSWaveReforecast("2010-01-05 03:00")
    >>> H.download(":HTSGW:surface:24 hour fcst")

    References
    ----------
    * https://registry.opendata.aws/noaa-wave-ensemble-reforecast/
    """

    MODEL_NAME = "GEFSWaveReforecast"
    MODEL_DESCRIPTION = "GEFS version 12 wave reforecast, 2000–2019"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "AWS Open Data": "https://registry.opendata.aws/noaa-wave-ensemble-reforecast/",
        "NCEP waves": "https://polar.ncep.noaa.gov/waves/",
    }

    CYCLES = (3,)
    FIRST_RUN = datetime(2000, 1, 8)
    LAST_RUN = datetime(2019, 12, 31)

    PARAMS = {
        "member": {
            "help": "Ensemble member; 5–10 only on Wednesdays",
            "default": 0,
            "valid": list(range(11)),
            "aliases": {"control": 0},
            "descriptions": {0: "Control run"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        member: int | Literal["control"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, member=member, **common)

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        if self.params["member"] > 4 and self.date.weekday() != 2:
            reasons.append("Only runs of Wednesday have more than 4 members.")
        return reasons

    def _build_sources(self) -> Mapping[str, Source]:
        d, member = self.date, self.params["member"]
        member = f"p{member:02d}" if member else "c00"
        name = f"gefs.wave.{d:%Y%m%d}.{member}.global.0p25.grib2"
        bucket = aws("noaa-nws-gefswaves-reforecast-pds")
        return {
            "aws": GribSource(
                f"{bucket}/GEFSv12/reforecast/{d:%Y/%Y%m%d}/gridded/{name}",
                index_replaces_extension=True,
            )
        }
