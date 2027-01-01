"""Templates of the North American Ensemble Forecast System for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

_FROM_3 = [*range(3, 193, 3), *range(198, 385, 6)]
_FROM_0 = [0, *_FROM_3]

_GRIDS = {
    "0p50": "Global, 0.5°",
    "conus": "Continental US, 2.5 km, downscaled to RTMA",
    "alaska": "Alaska, 3 km, downscaled to RTMA",
}
_GRID_NAMES = {"conus": "conus_ext_2p5", "alaska": "alaska_3p0"}
_STATISTICS = {
    "avg": "Ensemble mean",
    "spr": "Ensemble spread",
    "mode": "Most likely value",
    "10pt": "10th percentile",
    "50pt": "Median",
    "90pt": "90th percentile",
}
_STATISTIC_ALIASES = {"mean": "avg", "spread": "spr", "median": "50pt"}

_WEBSITES = {
    "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/naefs/",
    "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/naefs.php",
    "About the products": "https://www.emc.ncep.noaa.gov/gmb/ens/NAEFS.html",
}


class NAEFS(HerbieModel):
    """
    North American Ensemble Forecast System (NAEFS).

    The bias-corrected GEFS and Canadian ensembles combined. Only a few common
    variables are included.

    The members are in ``GEFS_BC`` and ``CMCE``.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00 and 12 UTC, and for the
        regional grids also 06 and 18 UTC.
    step : int, default 3
        Forecast lead time in hours (3–192 every 3, 198–384 every 6).
    product : str, default 'bc'
        ``'bc'``    Bias-corrected forecast.
        ``'an'``    Climate percentile of the mean forecast.
        ``'anv'``   Mean forecast minus the climate average.
        ``'efi'``   Extreme forecast index.
        ``'dv'``    Downscaling vectors: what is added to the global forecast to
        get the regional ones. Only for the regional grids; one file per run.
    member : str, default 'avg'
        Statistic of the ensemble: ``'avg'``, ``'spr'``, ``'mode'``,
        ``'10pt'``, ``'50pt'`` or ``'90pt'``. Only used for ``'bc'``.
    grid : {'0p50', 'conus', 'alaska'}, default '0p50'
        Global grid, or downscaled to a region. The regions are only
        available for ``'bc'`` and ``'dv'``.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/naefs/
    """

    MODEL_NAME = "NAEFS"
    MODEL_DESCRIPTION = "North American Ensemble Forecast System"
    MODEL_ORIGIN = "NOAA + ECCC"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = _WEBSITES

    STEPS = _FROM_3

    PARAMS = {
        "product": {
            "default": "bc",
            "valid": ["bc", "an", "anv", "efi", "dv"],
            "descriptions": {
                "bc": "Bias-corrected forecast",
                "an": "Climate percentile of the mean forecast",
                "anv": "Mean forecast minus the climate average",
                "efi": "Extreme forecast index",
                "dv": "Downscaling vectors; only for grids conus and alaska",
            },
        },
        "member": {
            "help": "Statistic of the ensemble; only for product bc",
            "default": "avg",
            "valid": [*_STATISTICS],
            "aliases": _STATISTIC_ALIASES,
            "descriptions": _STATISTICS,
        },
        "grid": {
            "default": "0p50",
            "valid": [*_GRIDS],
            "descriptions": _GRIDS,
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["bc", "an", "anv", "efi", "dv"] | None = None,
        member: Literal[
            "avg", "spr", "mode", "10pt", "50pt", "90pt", "mean", "spread", "median"
        ]
        | None = None,
        grid: Literal["0p50", "conus", "alaska"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, product=product, member=member, grid=grid, **common
        )

    def _validate_params(self) -> None:
        regional = self.params["grid"] != "0p50"
        if regional and self.params["product"] not in ("bc", "dv"):
            raise ValueError(
                "The regional grids of NAEFS only exist for product='bc' and 'dv'."
            )
        if self.params["product"] == "dv" and not regional:
            raise ValueError(
                "NAEFS product='dv' only exists for grid='conus' and grid='alaska'."
            )

    def _steps(self) -> Sequence[int] | None:
        return None if self.params["product"] == "dv" else self.STEPS

    def _cycles(self) -> Sequence[int]:
        return (0, 12) if self.params["grid"] == "0p50" else range(0, 24, 6)

    def _build_sources(self) -> Mapping[str, Source]:
        d, step, member = self.date, self.step, self.params["member"]
        product, grid = self.params["product"], self.params["grid"]
        run = f"t{d:%H}z"
        if product == "dv":
            path = f"ndgd_gb2/dvrtma.{run}.{_GRID_NAMES[grid]}.grib2"
        elif grid != "0p50":
            name = f"naefs.{run}.ge{member}.f{step:03d}.{_GRID_NAMES[grid]}.grib2"
            path = f"ndgd_gb2/{name}"
        else:
            path = {
                "bc": f"pgrb2ap5_bc/naefs_ge{member}.{run}.pgrb2a.0p50_bcf",
                "an": f"pgrb2ap5_an/naefs_geavg.{run}.pgrb2a.0p50_anf",
                "anv": f"pgrb2ap5_an/naefs_geavg.{run}.pgrb2a.0p50_anvf",
                "efi": f"pgrb2ap5_an/naefs_geefi.{run}.pgrb2a.0p50_bcf",
            }[product] + f"{step:03d}"
        return mirrors(
            f"naefs.{d:%Y%m%d/%H}/{path}", {"nomads": f"{NOMADS}/naefs/prod"}, index=[]
        )


class GEFS_BC(HerbieModel):
    """
    Bias-corrected GEFS, one of the two parts of NAEFS.

    A few common variables of every GEFS member, corrected for the recent
    errors of the model.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00, 06, 12 or 18 UTC.
    step : int
        Forecast lead time in hours (3–192 every 3, 198–384 every 6). The
        members also have hour 0. Precipitation has 6–384 every 6, starting at
        24 for everything about 24 hours. Default: the first one of the product.
    product : str, default 'bc'
        ``'bc'``           Bias-corrected forecast.
        ``'an'``           Climate percentile of the forecast.
        ``'anv'``          Mean forecast minus the climate average.
        ``'efi'``          Extreme forecast index.
        ``'pqpf_06h'``     Chance of precipitation amounts in 6 hours.
        ``'pqpf_24h'``     Chance of precipitation amounts in 24 hours.
        ``'qpf_06h'``      Precipitation in 6 hours.
        ``'qpf_24h'``      Precipitation in 24 hours.
        ``'pqpf_24h_raw'`` ``'pqpf_24h'`` without the bias correction.
        ``'qpf_anv'``      Precipitation in 24 hours minus the climate average.
        ``'qpf_efi'``      Extreme forecast index of precipitation in 24 hours.
    member : int or str, default 0
        ``0`` is the control run, ``1``–``30`` are the perturbed members and
        ``'gfs'`` is the bias-corrected GFS (to 180 h). Statistics are
        ``'avg'``, ``'spr'``, ``'mode'``, ``'10pt'``, ``'50pt'`` and
        ``'90pt'``. Used for ``'bc'``, and except for the statistics for
        ``'an'`` (which also has ``'avg'``).
    grid : {'0p50', 'conus', 'alaska'}, default '0p50'
        Global grid, or downscaled to a region. The regions have the
        statistics of ``'bc'``, and ``'conus'`` also has the first four products
        of precipitation.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/naefs/
    """

    MODEL_NAME = "GEFS_BC"
    MODEL_DESCRIPTION = "Bias-corrected GEFS, as used in NAEFS"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = _WEBSITES

    CYCLES = range(0, 24, 6)

    PARAMS = {
        "product": {
            "default": "bc",
            "valid": [
                "bc",
                "an",
                "anv",
                "efi",
                "pqpf_06h",
                "pqpf_24h",
                "qpf_06h",
                "qpf_24h",
                "pqpf_24h_raw",
                "qpf_anv",
                "qpf_efi",
            ],
            "descriptions": {
                "bc": "Bias-corrected forecast",
                "an": "Climate percentile of the forecast",
                "anv": "Mean forecast minus the climate average",
                "efi": "Extreme forecast index",
                "pqpf_06h": "Chance of precipitation amounts in 6 hours",
                "pqpf_24h": "Chance of precipitation amounts in 24 hours",
                "qpf_06h": "Precipitation in 6 hours",
                "qpf_24h": "Precipitation in 24 hours",
                "pqpf_24h_raw": "pqpf_24h without the bias correction",
                "qpf_anv": "Precipitation in 24 hours minus the climate average",
                "qpf_efi": "Extreme forecast index of precipitation in 24 hours",
            },
        },
        "member": {
            "help": "Ensemble member, or a statistic of all; for products bc and an",
            "default": 0,
            "valid": [*range(31), "gfs", *_STATISTICS],
            "aliases": {"control": 0, **_STATISTIC_ALIASES},
            "descriptions": {
                0: "Control run",
                "gfs": "Bias-corrected GFS; to 180 h",
                **_STATISTICS,
            },
        },
        "grid": {
            "default": "0p50",
            "valid": [*_GRIDS],
            "descriptions": _GRIDS,
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "bc",
            "an",
            "anv",
            "efi",
            "pqpf_06h",
            "pqpf_24h",
            "qpf_06h",
            "qpf_24h",
            "pqpf_24h_raw",
            "qpf_anv",
            "qpf_efi",
        ]
        | None = None,
        member: int
        | Literal[
            "gfs",
            "avg",
            "spr",
            "mode",
            "10pt",
            "50pt",
            "90pt",
            "control",
            "mean",
            "spread",
            "median",
        ]
        | None = None,
        grid: Literal["0p50", "conus", "alaska"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, product=product, member=member, grid=grid, **common
        )

    def _validate_params(self) -> None:
        product, member = self.params["product"], self.params["member"]
        grid = self.params["grid"]
        rain = product in ("pqpf_06h", "pqpf_24h", "qpf_06h", "qpf_24h")
        if product == "an" and member in _STATISTICS and member != "avg":
            raise ValueError(f"GEFS_BC product='an' has no member={member!r}.")
        if grid == "0p50" or (rain and grid == "conus"):
            return
        if product != "bc":
            raise ValueError(f"GEFS_BC product={product!r} has no grid={grid!r}.")
        if member not in _STATISTICS:
            raise ValueError(
                f"GEFS_BC grid={grid!r} only has statistics: "
                f"member={' or '.join(map(repr, _STATISTICS))}."
            )

    def _steps(self) -> Sequence[int]:
        product, member = self.params["product"], self.params["member"]
        if "qpf" in product:
            return range(6 if product.endswith("06h") else 24, 385, 6)
        if product == "bc" and member not in _STATISTICS:
            return range(0, 181, 3) if member == "gfs" else _FROM_0
        return range(3, 181, 3) if member == "gfs" and product == "an" else _FROM_3

    def _build_sources(self) -> Mapping[str, Source]:
        d, step, member = self.date, self.step, self.params["member"]
        product, grid = self.params["product"], self.params["grid"]
        if isinstance(member, int):
            member = f"p{member:02d}" if member else "c00"
        run = f"t{d:%H}z"
        index: list[str] = []
        if name := {
            "pqpf_24h_raw": f"prcp_gb2/gepqpf.{run}.pgrb2a.0p50.24hf",
            "qpf_anv": f"prcp_bc_gb2/geprcp.{run}.pgrb2a.0p50.anvf",
            "qpf_efi": f"prcp_bc_gb2/geprcp.{run}.pgrb2a.0p50.efif",
        }.get(product):
            path = f"{name}{step:03d}"
        elif "qpf" in product:
            kind = "gepqpf" if product.startswith("p") else "geprcp"
            hours = product[-3:-1]
            if grid == "conus":
                name = f"{kind}.{run}.ndgd2p5_conus.{hours}hf{step:03d}.gb2"
                path = f"ndgd_prcp_gb2/{name}"
            else:
                path = f"prcp_bc_gb2/{kind}.{run}.pgrb2a.0p50.bc_{hours}hf{step:03d}"
        elif grid != "0p50":
            name = f"gefs.{run}.ge{member}.f{step:03d}.{_GRID_NAMES[grid]}.grib2"
            path = f"ndgd_gb2/{name}"
        elif product == "bc":
            path = f"pgrb2ap5_bc/ge{member}.{run}.pgrb2a.0p50_bcf{step:03d}"
            index = [".idx"]
        else:
            name = {
                "an": f"ge{member}.{run}.pgrb2a.0p50_anf",
                "anv": f"geavg.{run}.pgrb2a.0p50_anvf",
                "efi": f"geefi.{run}.pgrb2a.0p50_bcf",
            }[product]
            path = f"pgrb2ap5_an/{name}{step:03d}"
        return mirrors(
            f"gefs.{d:%Y%m%d/%H}/{path}",
            {"nomads": f"{NOMADS}/naefs/prod"},
            index=index,
        )


class CMCE(HerbieModel):
    """
    Canadian global ensemble on NOMADS, one of the two parts of NAEFS.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00 or 12 UTC.
    step : int, default 0
        Forecast lead time in hours (0–192 every 3, 198–384 every 6).
    product : {'raw', 'bc'}, default 'raw'
        The forecast as it is, or bias-corrected.
    member : int or str, default 0
        ``0`` is the control run and ``1``–``20`` are the perturbed members.
        ``'avg'`` is the mean and ``'spr'`` the spread, only for ``'raw'``.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/naefs/
    * https://eccc-msc.github.io/open-data/en/msc-data/nwp_geps/readme_geps/
    """

    MODEL_NAME = "CMCE"
    MODEL_DESCRIPTION = "Canadian global ensemble, as used in NAEFS"
    MODEL_ORIGIN = "ECCC"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/naefs/",
        "Canadian model page": "https://eccc-msc.github.io/open-data/en/msc-data/nwp_geps/readme_geps/",
    }

    CYCLES = (0, 12)
    STEPS = _FROM_0

    PARAMS = {
        "product": {
            "default": "raw",
            "valid": ["raw", "bc"],
            "descriptions": {"raw": "Forecast as it is", "bc": "Bias-corrected"},
        },
        "member": {
            "help": "Ensemble member, or a statistic of all (only for product raw)",
            "default": 0,
            "valid": [*range(21), "avg", "spr"],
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
        product: Literal["raw", "bc"] | None = None,
        member: int | Literal["avg", "spr", "control", "mean", "spread"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, member=member, **common)

    def _validate_params(self) -> None:
        member = self.params["member"]
        if self.params["product"] == "bc" and isinstance(member, str):
            raise ValueError(f"CMCE product='bc' has no member={member!r}, only 0–20.")

    def _build_sources(self) -> Mapping[str, Source]:
        d, step, member = self.date, self.step, self.params["member"]
        if self.params["product"] == "bc":
            path = (
                f"pgrb2ap5_bc/{d:%Y%m%d%H}_CMC_naefsbc_hr_latlon0p5x0p5_"
                f"P{step:03d}_{member:03d}.grib2"
            )
            index = []
        else:
            if isinstance(member, int):
                member = f"p{member:02d}" if member else "c00"
            path = f"pgrb2ap5/cmc_ge{member}.t{d:%H}z.pgrb2a.0p50.f{step:03d}"
            index = [".idx"]
        return mirrors(
            f"cmce.{d:%Y%m%d/%H}/{path}",
            {"nomads": f"{NOMADS}/naefs/prod"},
            index=index,
        )


class FENS(HerbieModel):
    """
    US Navy global ensemble (FNMOC, NAVGEM).

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00 or 12 UTC.
    step : int, default 0
        Forecast lead time in hours (0–192 every 3, 198–384 every 6; every 6
        hours for the 1° grid).
    member : int, default 0
        Ensemble member, ``0``–``20``.
    grid : {'0p50', '1p00'}, default '0p50'
        Global grid.

    See Also
    --------
    FENSWave : The wave ensemble of the same centre.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/naefs/
    """

    MODEL_NAME = "FENS"
    MODEL_DESCRIPTION = "US Navy global ensemble (FNMOC)"
    MODEL_ORIGIN = "US Navy"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/naefs/",
    }

    CYCLES = (0, 12)

    PARAMS = {
        "member": {
            "help": "Ensemble member",
            "default": 0,
            "valid": list(range(21)),
        },
        "grid": {
            "default": "0p50",
            "valid": ["0p50", "1p00"],
            "descriptions": {"0p50": "Global, 0.5°", "1p00": "Global, 1°"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        member: int | None = None,
        grid: Literal["0p50", "1p00"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, member=member, grid=grid, **common)

    def _steps(self) -> Sequence[int]:
        return _FROM_0 if self.params["grid"] == "0p50" else range(0, 385, 6)

    def _build_sources(self) -> Mapping[str, Source]:
        d, half = self.date, self.params["grid"] == "0p50"
        folder, kind = ("pgrb2ap5", "halfDegree.MET") if half else ("pgrb2a", "MET")
        name = (
            f"ENSEMBLE.{kind}.fcst_et{self.params['member']:03d}."
            f"{self.step:03d}.{d:%Y%m%d%H}"
        )
        return mirrors(
            f"fens.{d:%Y%m%d/%H}/{folder}/{name}",
            {"nomads": f"{NOMADS}/naefs/prod"},
            index=[".idx"] if half else [],
        )
