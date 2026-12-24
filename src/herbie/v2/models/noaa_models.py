"""NAM, NBM, GEFS, and RRFS model templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, google, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

# ---------------------------------------------------------------------------
# NAM
# ---------------------------------------------------------------------------


class NAM(HerbieModel):
    """
    NOAA North America Mesoscale (NAM) model.

    Multiple domains and resolutions available.  Initialized four times
    daily (00, 06, 12, 18 UTC) with forecasts to 60 h.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–60).
    product : str, default 'conusnest.hiresf'
        Output domain and type.  Key options:

        ``'conusnest.hiresf'``    CONUS 5-km.
        ``'firewxnest.hiresf'``   Fire Weather 1.33-km.
        ``'alaskanest.hiresf'``   Alaska 6-km.
        ``'awphys'``              NAM 218 AWIPS Grid 12-km (pressure levels).
        ``'awip12'``              NAM 218 AWIPS Grid 12-km (surface fields).

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/nam/
    """

    MODEL_NAME = "NAM"
    MODEL_DESCRIPTION = "NOAA North America Mesoscale Model"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/nam/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/nam.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nam/",
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/north-american-mesoscale",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2021, 9, 16)
    LAST_RUN = datetime(2026, 11, 3, 18)
    REPLACED_BY = "RRFS"

    PARAMS = {
        "product": {
            "default": "conusnest.hiresf",
            "valid": [
                "conusnest.hiresf",
                "firewxnest.hiresf",
                "alaskanest.hiresf",
                "hawaiinest.hiresf",
                "priconest.hiresf",
                "afwaca",
                "awphys",
                "awip12",
                "goes218",
                "bgrdsf",
                "bgrd3d",
                "awip32",
            ],
            "descriptions": {
                "conusnest.hiresf": "CONUS 5-km",
                "firewxnest.hiresf": "Fire Weather 1.33-km CONUS / 1.5-km Alaska",
                "alaskanest.hiresf": "Alaska 6-km",
                "hawaiinest.hiresf": "Hawaii 6-km",
                "priconest.hiresf": "Puerto Rico 3-km",
                "awphys": "CONUS 12-km; pressure-level fields",
                "awip12": "CONUS 12-km; surface fields",
                "awip32": "North American Master Grid 32-km",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "conusnest.hiresf",
            "firewxnest.hiresf",
            "alaskanest.hiresf",
            "hawaiinest.hiresf",
            "priconest.hiresf",
            "afwaca",
            "awphys",
            "awip12",
            "goes218",
            "bgrdsf",
            "bgrd3d",
            "awip32",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        product = self.params["product"]
        if product == "firewxnest.hiresf":
            return range(37)
        if product.endswith("nest.hiresf"):
            return range(61)
        if product in ("awphys", "awip12", "awip32"):
            return [*range(37), *range(39, 85, 3)]
        return range(0, 85, 3)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        return mirrors(
            f"nam.{d:%Y%m%d}/nam.t{d:%H}z.{product}{self.step:02d}.tm00.grib2",
            {
                "aws": aws("noaa-nam-pds"),
                "nomads": f"{NOMADS}/nam/prod",
            },
        )


# ---------------------------------------------------------------------------
# NBM
# ---------------------------------------------------------------------------


class NBM(HerbieModel):
    """
    NOAA National Blend of Models (NBM).

    Calibrated probabilistic guidance blending multiple NWP models
    and MOS.  Available at 13-km resolution.

    Parameters
    ----------
    date : str or datetime
        Model cycle datetime (UTC).
    step : int, default 1
        Forecast lead time in hours (1–214).  Note: step=0 is not provided.
    product : {'co', 'ak', 'hi', 'gu', 'pr'}, default 'co'
        Domain:

        ``'co'``  CONUS; 13-km.
        ``'ak'``  Alaska; 13-km.
        ``'hi'``  Hawaii; 13-km.
        ``'gu'``  Guam; 13-km.
        ``'pr'``  Puerto Rico; 13-km.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/blend/
    * https://registry.opendata.aws/noaa-nbm/
    """

    MODEL_NAME = "NBM"
    MODEL_DESCRIPTION = "NOAA National Blend of Models"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/blend/",
        "NOAA MDL": "https://vlab.noaa.gov/web/mdl/nbm",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nbm/",
    }

    FIRST_STEP = 1

    FIRST_RUN = datetime(2020, 5, 18)

    PARAMS = {
        "product": {
            "default": "co",
            "valid": ["co", "ak", "hi", "gu", "pr"],
            "descriptions": {
                "co": "CONUS 13-km",
                "ak": "Alaska 13-km",
                "hi": "Hawaii 13-km",
                "gu": "Guam 13-km",
                "pr": "Puerto Rico 13-km",
            },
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

    def _steps(self) -> Sequence[int]:
        if self.date.hour % 12 == 0:
            return [*range(1, 49), *range(51, 193, 3), *range(198, 265, 6)]
        return range(1, 265)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        name = f"blend.t{d:%H}z.core.f{self.step:03d}.{product}.grib2"
        return mirrors(
            f"blend.{d:%Y%m%d/%H}/core/{name}",
            {
                "nomads": f"{NOMADS}/blend/prod",
                "aws": aws("noaa-nbm-grib2-pds"),
            },
        )


# ---------------------------------------------------------------------------
# GEFS
# ---------------------------------------------------------------------------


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

    member : int or str, default 0
        Ensemble member.  ``0`` = control run; ``1``–``30`` = perturbation
        members; ``'avg'`` = ensemble mean; ``'spr'`` = spread.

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
                "chem.5": "Chemistry fields; 0.5°",
                "chem.25": "Chemistry fields; 0.25°",
            },
        },
        "member": {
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
            chem = f"chem/pgrb2ap25/gefs.chem.{run}.a2d_0p25.f{step:03d}.grib2"
            paths = {
                "atmos.5": f"atmos/pgrb2ap5/ge{member}.{run}.pgrb2a.0p50.f{step:03d}",
                "atmos.5b": f"atmos/pgrb2bp5/ge{member}.{run}.pgrb2b.0p50.f{step:03d}",
                "atmos.25": f"atmos/pgrb2sp25/ge{member}.{run}.pgrb2s.0p25.f{step:03d}",
                "wave": (
                    f"wave/gridded/gefs.wave.{run}.{member}.global.0p25."
                    f"f{step:03d}.grib2"
                ),
                "chem.5": chem,
                "chem.25": chem,
            }
        return mirrors(
            f"{folder}/{paths.get(product, paths['atmos.5'])}",
            {
                "aws": aws("noaa-gefs-pds"),
                "nomads": f"{NOMADS}/gens/prod",
                "google": google("gfs-ensemble-forecast-system"),
            },
        )
