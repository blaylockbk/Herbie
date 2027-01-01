"""Templates of NOAA's storm surge and tide models for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class STOFS2D(HerbieModel):
    """
    Global storm surge and tide forecast (STOFS-2D-Global, before ESTOFS).

    Water levels near the coast of the US, from the ADCIRC model.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00, 06, 12 or 18 UTC.
    step : int, default 0
        Forecast lead time in hours (0–180). Not used for the products that
        have all hours in one file.
    region : str, default 'conus.east'
        ``'conus.east'``, ``'conus.west'``, ``'alaska'``, ``'hawaii'``,
        ``'guam'``, ``'northpacific'`` or ``'puertori'``.
    product : {'all', 'cwl', 'htp', 'swl'}, default 'all'
        ``'all'``  The three below, one file per hour.
        ``'cwl'``  Water level of tide and surge, all hours.
        ``'htp'``  Tide, all hours.
        ``'swl'``  Surge (water level without the tide), all hours.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/stofs/
    * https://registry.opendata.aws/noaa-gestofs/
    """

    MODEL_NAME = "STOFS2D"
    MODEL_DESCRIPTION = "Global storm surge and tide forecast"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/stofs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-gestofs/",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2020, 12, 30)

    PARAMS = {
        "region": {
            "default": "conus.east",
            "valid": [
                "conus.east",
                "conus.west",
                "alaska",
                "hawaii",
                "guam",
                "northpacific",
                "puertori",
            ],
            "descriptions": {
                "conus.east": "US East and Gulf Coasts",
                "conus.west": "US West Coast",
                "alaska": "Alaska",
                "hawaii": "Hawaii",
                "guam": "Guam",
                "northpacific": "North Pacific",
                "puertori": "Puerto Rico",
            },
        },
        "product": {
            "default": "all",
            "valid": ["all", "cwl", "htp", "swl"],
            "descriptions": {
                "all": "Water level, tide and surge, one file per hour",
                "cwl": "Water level of tide and surge, all hours",
                "htp": "Tide, all hours",
                "swl": "Surge (water level without the tide), all hours",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        region: Literal[
            "conus.east",
            "conus.west",
            "alaska",
            "hawaii",
            "guam",
            "northpacific",
            "puertori",
        ]
        | None = None,
        product: Literal["all", "cwl", "htp", "swl"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, region=region, product=product, **common)

    def _steps(self) -> Sequence[int] | None:
        return range(181) if self.params["product"] == "all" else None

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        system = "stofs_2d_glo" if d >= datetime(2023, 1, 8) else "estofs"
        part = f"f{self.step:03d}" if product == "all" else product
        name = f"{system}.t{d:%H}z.{self.params['region']}.{part}.grib2"
        return mirrors(
            f"{system}.{d:%Y%m%d}/{name}",
            {"aws": aws("noaa-gestofs-pds"), "nomads": f"{NOMADS}/stofs/prod"},
            index=[],
        )


class STOFS3D(HerbieModel):
    """
    Storm surge and tide forecast of the Atlantic and the Pacific (STOFS-3D).

    Water levels near the coast of the US, from the SCHISM model, which also
    includes rivers and the density of the water.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); only 12 UTC.
    step : int, default 0
        Forecast lead time in hours: 0–96 for the Atlantic (``'conus.east'``
        and ``'puertori'``), 0–48 for the Pacific (the other regions).
    region : str, default 'conus.east'
        ``'conus.east'``, ``'puertori'``, ``'conus.west'``, ``'alaska'``,
        ``'hawaii'``, ``'guam'`` or ``'northpacific'``.
    product : {'hourly', 'cwl'}, default 'hourly'
        One file per hour, or water level at all hours.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/stofs/
    * https://registry.opendata.aws/noaa-nos-stofs3d/
    """

    MODEL_NAME = "STOFS3D"
    MODEL_DESCRIPTION = "Storm surge and tide forecast, Atlantic and Pacific"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/stofs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nos-stofs3d/",
    }

    CYCLES = (12,)

    PARAMS = {
        "region": {
            "default": "conus.east",
            "valid": [
                "conus.east",
                "puertori",
                "conus.west",
                "alaska",
                "hawaii",
                "guam",
                "northpacific",
            ],
            "descriptions": {
                "conus.east": "US East and Gulf Coasts; from STOFS-3D-Atlantic",
                "puertori": "Puerto Rico; from STOFS-3D-Atlantic",
                "conus.west": "US West Coast; from STOFS-3D-Pacific",
                "alaska": "Alaska; from STOFS-3D-Pacific",
                "hawaii": "Hawaii; from STOFS-3D-Pacific",
                "guam": "Guam; from STOFS-3D-Pacific",
                "northpacific": "North Pacific; from STOFS-3D-Pacific",
            },
        },
        "product": {
            "default": "hourly",
            "valid": ["hourly", "cwl"],
            "descriptions": {
                "hourly": "One file per hour",
                "cwl": "Water level, all hours",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        region: Literal[
            "conus.east",
            "puertori",
            "conus.west",
            "alaska",
            "hawaii",
            "guam",
            "northpacific",
        ]
        | None = None,
        product: Literal["hourly", "cwl"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, region=region, product=product, **common)

    def _is_atlantic(self) -> bool:
        return self.params["region"] in ("conus.east", "puertori")

    def _steps(self) -> Sequence[int] | None:
        if self.params["product"] == "cwl":
            return None
        return range(97 if self._is_atlantic() else 49)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        ocean = "atl" if self._is_atlantic() else "pac"
        part = f"f{self.step:03d}" if product == "hourly" else product
        system = f"stofs_3d_{ocean}"
        name = f"{system}.t{d:%H}z.{self.params['region']}.{part}.grib2"
        archive = f"{aws('noaa-nos-stofs3d-pds')}/STOFS-3D-{ocean.title()}"
        return mirrors(
            f"{system}.{d:%Y%m%d}/{name}",
            {"aws": archive, "nomads": f"{NOMADS}/stofs/prod"},
            index=[],
        )


_GRIDS = {
    "conus": "Continental US, 2.5 km",
    "conus_625m": "Continental US, 625 m",
    "alaska": "Alaska, 3 km",
    "puertorico": "Puerto Rico, 625 m",
}
_GRID_NAMES = {
    "conus": "con2p5km",
    "conus_625m": "con625m",
    "alaska": "ala3km",
    "puertorico": "pr625m",
}


class ETSS(HerbieModel):
    """
    Extratropical storm surge forecast (ETSS), driven by the GFS.

    Each file has all lead times, to 102 hours.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00, 06, 12 or 18 UTC.
    product : str, default 'stormtide'
        ``'stormtide'``      Surge and tide together.
        ``'max.stormtide'``  Highest of the whole forecast.
        ``'stormsurge'``     Surge; not for ``'conus_625m'``.
        ``'tide'``           Tide; only for ``'conus_625m'``.
    grid : {'conus', 'conus_625m', 'alaska', 'puertorico'}, default 'conus'
        Area and grid.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/etss/
    * https://slosh.nws.noaa.gov/etsurge/
    """

    MODEL_NAME = "ETSS"
    MODEL_DESCRIPTION = "Extratropical storm surge forecast"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/etss/",
        "Forecast maps": "https://slosh.nws.noaa.gov/etsurge/",
    }

    CYCLES = range(0, 24, 6)

    PARAMS = {
        "product": {
            "default": "stormtide",
            "valid": ["stormtide", "max.stormtide", "stormsurge", "tide"],
            "descriptions": {
                "stormtide": "Surge and tide together",
                "max.stormtide": "Highest of the whole forecast",
                "stormsurge": "Surge; not for grid conus_625m",
                "tide": "Tide; only for grid conus_625m",
            },
        },
        "grid": {
            "default": "conus",
            "valid": [*_GRIDS],
            "descriptions": _GRIDS,
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["stormtide", "max.stormtide", "stormsurge", "tide"]
        | None = None,
        grid: Literal["conus", "conus_625m", "alaska", "puertorico"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, grid=grid, **common)

    def _validate_params(self) -> None:
        product, grid = self.params["product"], self.params["grid"]
        fine = grid == "conus_625m"
        if (product == "tide" and not fine) or (product == "stormsurge" and fine):
            raise ValueError(f"ETSS product={product!r} has no grid={grid!r}.")

    def _build_sources(self) -> Mapping[str, Source]:
        d, grid = self.date, _GRID_NAMES[self.params["grid"]]
        return mirrors(
            f"etss.{d:%Y%m%d}/etss.t{d:%H}z.{self.params['product']}.{grid}.grib2",
            {"nomads": f"{NOMADS}/petss/prod"},
            index=[],
        )


class PETSS(HerbieModel):
    """
    Probabilistic extratropical storm surge forecast (P-ETSS).

    Surge and tide together, driven by the members of an ensemble. Each file has
    all lead times, to 108 hours.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00, 06, 12 or 18 UTC.
    statistic : str, default 'mean'
        ``'mean'``, ``'max'`` or ``'min'`` of the members; the height exceeded
        with a chance of 10, 20, 30, 40, 50 or 90 % (``'e10'`` … ``'e90'``); or
        the chance of more than 0–10, 13 or 16 feet (``'gt0'`` … ``'gt16'``).
    period : str, default '1hr_inc_dat'
        ``'1hr_inc_dat'``  Each hour, above the datum.
        ``'6hr_inc_agl'``  Each 6 hours, above ground.
        ``'6hr_cum_agl'``  From the start to each 6 hours, above ground.
        ``'6hr_cum_dat'``  From the start to each 6 hours, above the datum.
    grid : {'conus', 'conus_625m', 'alaska', 'puertorico'}, default 'conus'
        Area and grid.
    ensemble : {'naefs', 'gefs'}, default 'naefs'
        Winds and pressure from GEFS and the Canadian ensemble, or from GEFS
        alone.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/petss/
    * https://slosh.nws.noaa.gov/petss/
    """

    MODEL_NAME = "PETSS"
    MODEL_DESCRIPTION = "Probabilistic extratropical storm surge forecast"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/petss/",
        "Forecast maps": "https://slosh.nws.noaa.gov/petss/",
    }

    CYCLES = range(0, 24, 6)

    PARAMS = {
        "statistic": {
            "default": "mean",
            "valid": [
                "mean",
                "max",
                "min",
                "e10",
                "e20",
                "e30",
                "e40",
                "e50",
                "e90",
                "gt0",
                "gt1",
                "gt2",
                "gt3",
                "gt4",
                "gt5",
                "gt6",
                "gt7",
                "gt8",
                "gt9",
                "gt10",
                "gt13",
                "gt16",
            ],
            "descriptions": {
                "mean": "Mean of the members",
                "max": "Highest of the members",
                "min": "Lowest of the members",
                "e10": "Height exceeded with a chance of 10 %",
                "e20": "Height exceeded with a chance of 20 %",
                "e30": "Height exceeded with a chance of 30 %",
                "e40": "Height exceeded with a chance of 40 %",
                "e50": "Height exceeded with a chance of 50 %",
                "e90": "Height exceeded with a chance of 90 %",
                "gt0": "Chance of more than 0 ft",
                "gt1": "Chance of more than 1 ft",
                "gt2": "Chance of more than 2 ft",
                "gt3": "Chance of more than 3 ft",
                "gt4": "Chance of more than 4 ft",
                "gt5": "Chance of more than 5 ft",
                "gt6": "Chance of more than 6 ft",
                "gt7": "Chance of more than 7 ft",
                "gt8": "Chance of more than 8 ft",
                "gt9": "Chance of more than 9 ft",
                "gt10": "Chance of more than 10 ft",
                "gt13": "Chance of more than 13 ft",
                "gt16": "Chance of more than 16 ft",
            },
        },
        "period": {
            "default": "1hr_inc_dat",
            "valid": ["1hr_inc_dat", "6hr_inc_agl", "6hr_cum_agl", "6hr_cum_dat"],
            "descriptions": {
                "1hr_inc_dat": "Each hour, above the datum",
                "6hr_inc_agl": "Each 6 hours, above ground",
                "6hr_cum_agl": "From the start to each 6 hours, above ground",
                "6hr_cum_dat": "From the start to each 6 hours, above the datum",
            },
        },
        "grid": {
            "default": "conus",
            "valid": [*_GRIDS],
            "descriptions": _GRIDS,
        },
        "ensemble": {
            "default": "naefs",
            "valid": ["naefs", "gefs"],
            "descriptions": {
                "naefs": "Driven by GEFS and the Canadian ensemble",
                "gefs": "Driven by GEFS alone",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        statistic: Literal[
            "e10",
            "e20",
            "e30",
            "e40",
            "e50",
            "e90",
            "gt0",
            "gt1",
            "gt2",
            "gt3",
            "gt4",
            "gt5",
            "gt6",
            "gt7",
            "gt8",
            "gt9",
            "gt10",
            "gt13",
            "gt16",
            "max",
            "mean",
            "min",
        ]
        | None = None,
        period: Literal["1hr_inc_dat", "6hr_inc_agl", "6hr_cum_agl", "6hr_cum_dat"]
        | None = None,
        grid: Literal["conus", "conus_625m", "alaska", "puertorico"] | None = None,
        ensemble: Literal["naefs", "gefs"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            statistic=statistic,
            period=period,
            grid=grid,
            ensemble=ensemble,
            **common,
        )

    def _build_sources(self) -> Mapping[str, Source]:
        d, p = self.date, self.params
        kind = "gefs_stormtide" if p["ensemble"] == "gefs" else "stormtide"
        name = f"{kind}_{p['statistic']}_{p['period']}.{_GRID_NAMES[p['grid']]}.grib2"
        return mirrors(
            f"petss.{d:%Y%m%d}/petss.t{d:%H}z.{name}",
            {"nomads": f"{NOMADS}/petss/prod"},
            index=[],
        )
