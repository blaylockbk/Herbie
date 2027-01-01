"""Templates of gridded observations made at NCEP: precipitation, sea and ice."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class StageIV(HerbieModel):
    """
    Stage IV: precipitation from radar and gauges, checked by forecasters.

    Made by the twelve River Forecast Centers and joined by NCEP, on a grid of
    about 4.8 km. It is updated for several days, as more gauges report.

    Parameters
    ----------
    date : str or datetime
        End of the period in which the precipitation fell (UTC).
    product : {'01h', '06h', '24h'}, default '01h'
        Length of the period. 6 hours end at 00, 06, 12 and 18 UTC, and 24 hours
        at 12 UTC. Alaska has no ``'01h'``.
    domain : {'conus', 'alaska', 'puertorico'}, default 'conus'

    Notes
    -----
    NOMADS keeps two weeks. The archive since 2002 is at NCAR, where one has to
    log in: https://doi.org/10.5065/D69Z93M3

    Examples
    --------
    >>> H = StageIV("2026-12-22 12:00", product="24h")

    References
    ----------
    * https://www.emc.ncep.noaa.gov/emc/pages/infrastructure/stage-iv.php
    """

    MODEL_NAME = "StageIV"
    MODEL_DESCRIPTION = "Stage IV precipitation analysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis", "Observations")
    MODEL_WEBSITES = {
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/pcpanl/prod/",
        "Archive at NCAR": "https://doi.org/10.5065/D69Z93M3",
    }

    STEPS = (0,)

    PARAMS = {
        "product": {
            "default": "01h",
            "valid": ["01h", "06h", "24h"],
            "descriptions": {
                "01h": "One hour; not for Alaska",
                "06h": "Six hours, ending at 00, 06, 12 and 18 UTC",
                "24h": "A day, ending at 12 UTC",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "alaska", "puertorico"],
            "aliases": {"ak": "alaska", "pr": "puertorico"},
            "descriptions": {
                "conus": "Continental US",
                "alaska": "Alaska",
                "puertorico": "Puerto Rico",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["01h", "06h", "24h"] | None = None,
        domain: Literal["conus", "alaska", "puertorico", "ak", "pr"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, domain=domain, **common)

    def _cycles(self) -> Sequence[int]:
        return {"01h": range(24), "06h": range(0, 24, 6), "24h": (12,)}[
            self.params["product"]
        ]

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        if (self.params["domain"], self.params["product"]) == ("alaska", "01h"):
            reasons.append("Alaska only has '06h' and '24h'.")
        return reasons

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        area = {"conus": "conus", "alaska": "ak", "puertorico": "pr"}[
            self.params["domain"]
        ]
        return mirrors(
            f"pcpanl.{d:%Y%m%d}/st4_{area}.{d:%Y%m%d%H}.{product}.grb2",
            {"nomads": f"{NOMADS}/pcpanl/prod"},
            index=[],
        )


class CCPA(HerbieModel):
    """
    Climatology-Calibrated Precipitation Analysis (CCPA) of the continental US.

    Stage IV, adjusted so that over a long time it agrees with the daily gauge
    analysis of the Climate Prediction Center. The files appear 12 to 18 hours
    later.

    Parameters
    ----------
    date : str or datetime
        End of the period in which the precipitation fell (UTC).
    product : {'01h', '03h', '06h'}, default '06h'
        Length of the period. 3 hours end at 00, 03 … 21 UTC, and 6 hours at 00,
        06, 12 and 18 UTC.
    grid : str, default 'hrap'
        ``'hrap'``      4.8 km, the grid of Stage IV.
        ``'ndgd2p5'``   2.5 km, the grid of NBM and NDFD.
        ``'ndgd5p0'``   5 km.
        ``'0p125'``     0.125°.
        ``'0p5'``       0.5°.
        ``'1p0'``       1°.

    Examples
    --------
    >>> H = CCPA("2026-12-22 12:00", product="06h", grid="ndgd2p5")

    References
    ----------
    * https://doi.org/10.1175/JHM-D-11-0140.1
    """

    MODEL_NAME = "CCPA"
    MODEL_DESCRIPTION = "Climatology-Calibrated Precipitation Analysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis", "Observations")
    MODEL_WEBSITES = {
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/ccpa/prod/",
        "Article": "https://doi.org/10.1175/JHM-D-11-0140.1",
    }

    STEPS = (0,)

    PARAMS = {
        "product": {
            "default": "06h",
            "valid": ["01h", "03h", "06h"],
            "descriptions": {
                "01h": "One hour",
                "03h": "Three hours",
                "06h": "Six hours",
            },
        },
        "grid": {
            "default": "hrap",
            "valid": ["hrap", "ndgd2p5", "ndgd5p0", "0p125", "0p5", "1p0"],
            "descriptions": {
                "hrap": "4.8 km, the grid of Stage IV",
                "ndgd2p5": "2.5 km, the grid of NBM and NDFD",
                "ndgd5p0": "5 km",
                "0p125": "0.125°",
                "0p5": "0.5°",
                "1p0": "1°",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["01h", "03h", "06h"] | None = None,
        grid: Literal["hrap", "ndgd2p5", "ndgd5p0", "0p125", "0p5", "1p0"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, grid=grid, **common)

    def _cycles(self) -> Sequence[int]:
        return range(0, 24, int(self.params["product"][:2]))

    def _build_sources(self) -> Mapping[str, Source]:
        d, p = self.date, self.params
        # Hours 19 to 00 are in the folder 00 of the next day, and so on.
        folder = d + timedelta(hours=-d.hour % 6)
        return mirrors(
            f"ccpa.{folder:%Y%m%d}/{folder:%H}/"
            f"ccpa.t{d:%H}z.{p['product']}.{p['grid']}.conus.gb2",
            {"nomads": f"{NOMADS}/ccpa/prod"},
            index=[],
        )


class NSST(HerbieModel):
    """
    Sea surface temperature of the whole world, once a day.

    The analysis named RTG until 2020, now made from the near-surface sea
    temperature (NSST) of the Global Forecast System.

    Parameters
    ----------
    date : str or datetime
        Day of the analysis.
    product : {'0.083', '0.083_awips', '0.5'}, default '0.083'
        Grid spacing in degrees.

    Examples
    --------
    >>> H = NSST.latest(product="0.5")

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/sst/
    """

    MODEL_NAME = "NSST"
    MODEL_DESCRIPTION = "Sea surface temperature analysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global", "Analysis")
    MODEL_WEBSITES = {
        "List of files": "https://www.nco.ncep.noaa.gov/pmb/products/sst/",
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/nsst/prod/",
    }

    CYCLES = (0,)
    STEPS = (0,)

    PARAMS = {
        "product": {
            "default": "0.083",
            "valid": ["0.083", "0.083_awips", "0.5"],
            "descriptions": {
                "0.083": "1/12 of a degree, about 9 km",
                "0.083_awips": "The same, as sent to forecast offices",
                "0.5": "Half a degree",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["0.083", "0.083_awips", "0.5"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        return mirrors(
            f"nsst.{self.date:%Y%m%d}/rtgssthr_grb_{self.params['product']}.grib2",
            {"nomads": f"{NOMADS}/nsst/prod"},
        )


class SeaIce(HerbieModel):
    """
    Sea ice concentration from satellites, once a day.

    Parameters
    ----------
    date : str or datetime
        Day of the analysis.
    product : str, default '5min'
        ``'5min'``     The world, 1/12 of a degree.
        ``'30min'``    The world, half a degree.
        ``'north12'``  The Arctic, 12.7 km.
        ``'north'``    The Arctic, 25.4 km.
        ``'south12'``  The Antarctic, 12.7 km.
        ``'south'``    The Antarctic, 25.4 km.
        ``'engice'``   The world, half a degree, as used by the forecast models.

    Notes
    -----
    Values above 1 are codes: 1.57 is land, and 2.24 (in ``'north12'``) a place
    without data. ``ds.where(ds <= 1)`` removes them. In ``'5min'`` and
    ``'north12'``, land is 0, like open water.

    Examples
    --------
    >>> H = SeaIce.latest(product="north12")

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/omb/
    """

    MODEL_NAME = "SeaIce"
    MODEL_DESCRIPTION = "Sea ice concentration analysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global", "Analysis", "Observations")
    MODEL_WEBSITES = {
        "List of files": "https://www.nco.ncep.noaa.gov/pmb/products/omb/",
        "Files": (
            "https://nomads.ncep.noaa.gov/pub/data/nccf/com/seaice_analysis/prod/"
        ),
    }

    CYCLES = (0,)
    STEPS = (0,)

    PARAMS = {
        "product": {
            "default": "5min",
            "valid": [
                "5min",
                "30min",
                "north12",
                "north",
                "south12",
                "south",
                "engice",
            ],
            "descriptions": {
                "5min": "The world, 1/12 of a degree",
                "30min": "The world, half a degree",
                "north12": "The Arctic, 12.7 km",
                "north": "The Arctic, 25.4 km",
                "south12": "The Antarctic, 12.7 km",
                "south": "The Antarctic, 25.4 km",
                "engice": "The world, half a degree, as used by forecast models",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "5min", "30min", "north12", "north", "south12", "south", "engice"
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        name = {
            "5min": "seaice.t00z.5min.grb",
            "30min": "seaice.t00z.grb",
            "engice": "engice.t00z.grb",
        }.get(self.params["product"], f"seaice.t00z.{self.params['product']}psg")
        return mirrors(
            f"seaice_analysis.{self.date:%Y%m%d}/{name}.grib2",
            {"nomads": f"{NOMADS}/seaice_analysis/prod"},
            index=[],
        )
