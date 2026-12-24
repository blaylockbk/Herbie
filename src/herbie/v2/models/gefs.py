"""Global Ensemble Forecast System templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, google, mirrors
from herbie.v2._sources import Source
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
        members; ``'avg'`` = ensemble mean; ``'spr'`` = spread. Not used for
        the aerosols, which have one forecast.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/gens/
    * https://registry.opendata.aws/noaa-gefs/
    """

    MODEL_NAME = "GEFS"
    MODEL_DESCRIPTION = "NOAA Global Ensemble Forecast System"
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
            "valid": list(range(31)) + ["avg", "spr"],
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
        product: Literal["atmos.5", "atmos.5b", "atmos.25", "wave", "chem.5", "chem.25"]
        | None = None,
        member: int | Literal["avg", "spr", "control", "mean", "spread"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, member=member, **common)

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
            member = {"avg": "mean", "spr": "spread"}[member]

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
            },
        )
