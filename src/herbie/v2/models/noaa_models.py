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
    daily (00, 06, 12, 18 UTC) with forecasts to 84 h, or 60 h for the nests.
    It ended on 2026-11-03; RRFS replaces it.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–84, or 0–60 for the nests).
    product : str, default 'conusnest.hiresf'
        Output domain and type.  Key options (``herbie models nam`` lists all):

        ``'conusnest.hiresf'``    CONUS 5-km.
        ``'firewxnest.hiresf'``   Fire Weather 1.33-km.
        ``'alaskanest.hiresf'``   Alaska 6-km.
        ``'awphys'``              CONUS 12-km (pressure levels).
        ``'awip12'``              CONUS 12-km (surface fields).
        ``'awip32'``              North America 32-km.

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
                "awphys",
                "awip12",
                "awip20",
                "awip3d",
                "awp211",
                "awip32",
                "awak3d",
                "awp242",
                "awipak",
                "awiphi",
                "afwahi",
                "afwaca",
                "grbgrd",
                "bgrdsf",
                "bgrd3d",
                "goes218",
                "goes221",
                "goes243",
            ],
            "descriptions": {
                "conusnest.hiresf": "CONUS nest, 5 km (grid 227)",
                "firewxnest.hiresf": "Fire weather nest, 1.33 km over CONUS or 1.5 km over Alaska",
                "alaskanest.hiresf": "Alaska nest, 6 km",
                "hawaiinest.hiresf": "Hawaii nest, 3 km",
                "priconest.hiresf": "Puerto Rico nest, 3 km",
                "awphys": "CONUS 12 km (grid 218); pressure levels and some surface fields",
                "awip12": "CONUS 12 km (grid 218); surface fields",
                "awip20": "CONUS 20 km (grid 215)",
                "awip3d": "CONUS 40 km (grid 212)",
                "awp211": "CONUS 81 km (grid 211)",
                "awip32": "North America 32 km (grid 221)",
                "awak3d": "Alaska 11.25 km (grid 242); pressure levels",
                "awp242": "Alaska 11.25 km (grid 242); surface fields",
                "awipak": "Alaska 45 km (grid 216)",
                "awiphi": "Eastern North Pacific 40 km (grid 243)",
                "afwahi": "North Pacific 12 km (grid 182)",
                "afwaca": "Central America and Caribbean 12 km (grid 181)",
                "grbgrd": "Northern Hemisphere, polar stereographic (grid 104)",
                "bgrdsf": "Native 12 km grid of the model; surface fields",
                "bgrd3d": "Native 12 km grid of the model on 60 hybrid levels; steps 0 and 6",
                "goes218": "Simulated GOES brightness temperature, CONUS 12 km",
                "goes221": "Simulated GOES brightness temperature, North America 32 km",
                "goes243": "Simulated GOES brightness temperature, Eastern North Pacific 40 km",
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
            "awphys",
            "awip12",
            "awip20",
            "awip3d",
            "awp211",
            "awip32",
            "awak3d",
            "awp242",
            "awipak",
            "awiphi",
            "afwahi",
            "afwaca",
            "grbgrd",
            "bgrdsf",
            "bgrd3d",
            "goes218",
            "goes221",
            "goes243",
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
        if product == "bgrd3d":
            return [0, 6]
        if product == "awp211":
            return range(0, 85, 6)
        hourly = ("awphys", "awip12", "awip3d", "awip32", "grbgrd", "goes")
        if product.startswith(hourly):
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

    Calibrated guidance blending multiple NWP models and MOS.

    Parameters
    ----------
    date : str or datetime
        Model cycle datetime (UTC).
    step : int, default 1
        Forecast lead time in hours (1–264).  Note: step=0 is not provided.
    product : {'co', 'ak', 'hi', 'gu', 'pr', 'oc', 'global'}, default 'co'
        Domain:

        ``'co'``      CONUS; 2.5 km.
        ``'ak'``      Alaska; 3 km.
        ``'hi'``      Hawaii; 2.5 km.
        ``'gu'``      Guam; 2.5 km.
        ``'pr'``      Puerto Rico; 1.25 km.
        ``'oc'``      Oceanic; 10 km.
        ``'global'``  Global; 50 km, every 6 h to 384 h at 00 and 12 UTC.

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
            "valid": ["co", "ak", "hi", "gu", "pr", "oc", "global"],
            "descriptions": {
                "co": "CONUS, 2.5 km",
                "ak": "Alaska, 3 km",
                "hi": "Hawaii, 2.5 km",
                "gu": "Guam, 2.5 km",
                "pr": "Puerto Rico, 1.25 km",
                "oc": "Oceanic, 10 km",
                "global": "Global, 50 km; only at 00 and 12 UTC",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["co", "ak", "hi", "gu", "pr", "oc", "global"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _cycles(self) -> Sequence[int]:
        return (0, 12) if self.params["product"] == "global" else self.CYCLES

    def _steps(self) -> Sequence[int]:
        product = self.params["product"]
        if product == "global":
            return range(6, 385, 6)
        # Every hour, then on hours divisible by 3 and by 6.
        run = self.date.hour
        if product == "oc" or run % 6 == 0:
            late = [s for s in range(49, 193) if (run + s) % 3 == 0]
            last = [s for s in range(193, 265) if (run + s) % 6 == 0]
            first = 3 if product == "oc" and run % 12 == 0 else 1
            return [*range(first, 49, first), *late, *last]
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
