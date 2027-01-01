"""
Templates of the French weather service (Météo-France) for Herbie v2.

The fields of each model are split into packages, which are the products here:
``SP`` for the surface, ``HP`` for heights above the ground, ``IP`` for pressure
levels. The number after it, such as ``SP1``, separates the most used variables
from the others.

Models
------
AROME     France, 0.01° and 0.025°
AROME_OM  The French overseas territories, 0.025°
ARPEGE    Global, 0.25°, and Europe, 0.1°
MFWAM     Waves, global and around France

Data: https://meteofrance-pnt.s3.rbx.io.cloud.ovh.net
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

METEOFRANCE = "https://meteofrance-pnt.s3.rbx.io.cloud.ovh.net/pnt"

_GUIDE = "https://confluence-meteofrance.atlassian.net/wiki/spaces/OpenDataMeteoFrance/pages/621019138/"
_LICENSE = "https://static.data.gouv.fr/resources/licence-ouverte-2-0/20260911-071954/open-licence.pdf"

_AROME_PACKAGES = {
    "SP1": "Temperature, humidity, wind, gusts, pressure, precipitation, clouds",
    "SP2": "Dew point, cloud layers, CAPE, boundary layer, surface pressure",
    "SP3": "Radiation, heat fluxes, evaporation and stress at the surface",
    "HP1": "Wind, temperature, humidity and geopotential at heights",
    "HP2": "Dew point, moisture and turbulence at heights",
    "HP3": "Radar reflectivity at heights from 500 to 3000 m",
    "IP1": "Temperature, humidity, wind and geopotential on pressure levels",
    "IP2": "Cloud water, ice, rain, snow and cloud cover on pressure levels",
    "IP3": "Dew point, moisture, wind speed and direction on pressure levels",
    "IP4": "Turbulence and radar reflectivity on pressure levels",
    "IP5": "Vorticity, potential temperature, and levels of potential vorticity",
}


def _span(step: int, ends: Sequence[int], digits: int) -> str:
    """
    Return the hours of the file that contains *step*, such as ``07H12H``.

    The first file starts at hour 0, and *ends* are the last hours of all files.
    """
    first = 0
    for last in ends:
        if step <= last:
            break
        first = last + 1
    else:
        last = step  # There is no such file, as the schedule explains.
    return f"{first:0{digits}d}H{last:0{digits}d}H"


def _package(
    date: datetime, model: str, grid: str, package: str, hours: str
) -> dict[str, Source]:
    """Return the address of a package."""
    run = f"{date:%Y-%m-%dT%H:%M}:00Z"
    name = "__".join([model.replace("/", "-"), grid, package, hours, run])
    path = f"{run}/{model}/{grid}/{package}/{name}.grib2"
    return mirrors(path, {"meteofrance": METEOFRANCE}, index=[])


class AROME(HerbieModel):
    """
    AROME, the high-resolution model of Météo-France for France and its neighbors.

    The grid goes from 37.5°N to 55.4°N and from 12°W to 16°E. The server keeps the
    runs of the last two weeks.

    With ``resolution="0p025"`` a file has several hours: 0–6, 7–12, 13–18 and so
    on, to 49–51. ``step`` chooses the file with that hour in it; select the hour
    itself with a search, as in the example. With ``0p01`` each file has one hour.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC), every 3 hours; 00, 06, 12 or 18 UTC
        with ``boundary="ifs"``.
    step : int, default 0
        Forecast lead time in hours (0–51).
    product : str, default 'SP1'
        ``'SP1'``  Temperature, humidity, wind, gusts, pressure, precipitation.
        ``'SP2'``  Dew point, cloud layers, CAPE, boundary layer.
        ``'SP3'``  Radiation, heat fluxes and stress at the surface.
        ``'HP1'``, ``'HP2'``, ``'HP3'``  Heights above the ground: wind and
        temperature; moisture and turbulence; radar reflectivity.
        ``'IP1'`` to ``'IP5'``  Pressure levels: temperature, wind and
        geopotential; clouds and rain; moisture; turbulence and radar
        reflectivity; vorticity.
        With ``resolution="0p01"`` there are only ``HP1`` (to 100 m) and ``SP1``
        to ``SP3``, which have other variables than those of ``0p025``.
    resolution : {'0p025', '0p01'}, default '0p025'
        Grid: 0.025° (2.5 km) with all variables, or 0.01° (1.3 km).
    boundary : {'arpege', 'ifs'}, default 'arpege'
        The global model around AROME. ``'ifs'`` is a second forecast, made with the
        IFS of ECMWF; only with ``resolution="0p025"``.

    Examples
    --------
    >>> import polars as pl
    >>> from datetime import timedelta
    >>> H = AROME.latest(step=9)
    >>> nine_hours = pl.col("forecast_time") == timedelta(hours=9)
    >>> H.xarray(["TMP:2 m above ground", nine_hours])

    References
    ----------
    * https://www.data.gouv.fr/datasets/donnees-arome-resolution-0-025deg
    """

    MODEL_NAME = "AROME"
    MODEL_DESCRIPTION = "Météo-France high-resolution model for France"
    MODEL_ORIGIN = "Météo-France"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "Data at data.gouv.fr": "https://www.data.gouv.fr/datasets/donnees-arome-resolution-0-025deg",
        "Data guide (French)": _GUIDE,
        "License": _LICENSE,
    }

    CYCLES = range(0, 24, 3)
    STEPS = range(52)

    PARAMS = {
        "product": {
            "default": "SP1",
            "valid": list(_AROME_PACKAGES),
            "descriptions": _AROME_PACKAGES,
        },
        "resolution": {
            "default": "0p025",
            "valid": ["0p025", "0p01"],
            "descriptions": {
                "0p025": "0.025°, all variables; several hours in a file",
                "0p01": "0.01°, only HP1, SP1, SP2 and SP3; one hour in a file",
            },
        },
        "boundary": {
            "default": "arpege",
            "valid": ["arpege", "ifs"],
            "descriptions": {
                "arpege": "Inside the French global model; the main forecast",
                "ifs": "Inside the global model of ECMWF; only 0p025",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "SP1",
            "SP2",
            "SP3",
            "HP1",
            "HP2",
            "HP3",
            "IP1",
            "IP2",
            "IP3",
            "IP4",
            "IP5",
        ]
        | None = None,
        resolution: Literal["0p025", "0p01"] | None = None,
        boundary: Literal["arpege", "ifs"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            product=product,
            resolution=resolution,
            boundary=boundary,
            **common,
        )

    def _validate_params(self) -> None:
        if self.params["resolution"] == "0p025":
            return
        product = self.params["product"]
        if product not in ("SP1", "SP2", "SP3", "HP1"):
            raise ValueError(
                f"product={product!r} needs resolution='0p025'. With '0p01' there "
                "are only 'SP1', 'SP2', 'SP3' and 'HP1'."
            )
        if self.params["boundary"] == "ifs":
            raise ValueError("boundary='ifs' needs resolution='0p025'.")

    def _cycles(self) -> Sequence[int]:
        return range(0, 24, 6) if self.params["boundary"] == "ifs" else self.CYCLES

    def _build_sources(self) -> Mapping[str, Source]:
        if self.params["resolution"] == "0p01":
            grid, hours = "001", f"{self.step:02d}H"
        else:
            grid = "0025"
            hours = _span(self.step, [*range(6, 49, 6), 51], digits=2)
        model = "aromeifs" if self.params["boundary"] == "ifs" else "arome"
        return _package(self.date, model, grid, self.params["product"], hours)


class AROME_OM(HerbieModel):
    """
    AROME for the French overseas territories (outre-mer), at 0.025°.

    Each file has one hour. The server keeps the runs of the last two weeks.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC): 00, 06, 12 or 18 UTC.
    step : int, default 0
        Forecast lead time in hours (0–48). ``'HP3'`` and ``'IP4'``, which have
        the radar reflectivity, begin at step 1.
    product : str, default 'SP1'
        Package of variables: ``'SP1'`` to ``'SP3'`` for the surface, ``'HP1'`` to
        ``'HP3'`` for heights and ``'IP1'`` to ``'IP5'`` for pressure levels, as for
        ``AROME``.
    domain : str, default 'antilles'
        ``'antilles'``       Lesser Antilles and most of the Caribbean.
        ``'guyane'``         French Guiana.
        ``'indien'``         Réunion, Mayotte and the southwest Indian Ocean.
        ``'nouvelle-caledonie'``  New Caledonia.
        ``'polynesie'``      Tahiti and French Polynesia around it.

    References
    ----------
    * https://www.data.gouv.fr/datasets/donnees-arome-outre-mer-reunion-mayotte-resolution-0-025deg
    """

    MODEL_NAME = "AROME_OM"
    MODEL_DESCRIPTION = "Météo-France AROME for the French overseas territories"
    MODEL_ORIGIN = "Météo-France"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "Data at data.gouv.fr": "https://www.data.gouv.fr/datasets/donnees-arome-outre-mer-reunion-mayotte-resolution-0-025deg",
        "Data guide (French)": _GUIDE,
        "License": _LICENSE,
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(49)

    PARAMS = {
        "product": {
            "default": "SP1",
            "valid": list(_AROME_PACKAGES),
            "descriptions": _AROME_PACKAGES,
        },
        "domain": {
            "default": "antilles",
            "valid": [
                "antilles",
                "guyane",
                "indien",
                "nouvelle-caledonie",
                "polynesie",
            ],
            "descriptions": {
                "antilles": "Caribbean, 9.7–22.9°N, 75.3–51.7°W",
                "guyane": "French Guiana, 1.1–9.0°N, 56.8–46.3°W",
                "indien": "Réunion and Mayotte, 25.9–3.5°S, 32.8–67.6°E",
                "nouvelle-caledonie": "New Caledonia, 26.0–13.8°S, 158.5–171.5°E",
                "polynesie": "French Polynesia, 25.3–12.6°S, 157.5–144.5°W",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "SP1",
            "SP2",
            "SP3",
            "HP1",
            "HP2",
            "HP3",
            "IP1",
            "IP2",
            "IP3",
            "IP4",
            "IP5",
        ]
        | None = None,
        domain: Literal[
            "antilles", "guyane", "indien", "nouvelle-caledonie", "polynesie"
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, domain=domain, **common)

    def _steps(self) -> Sequence[int]:
        return range(1 if self.params["product"] in {"HP3", "IP4"} else 0, 49)

    def _build_sources(self) -> Mapping[str, Source]:
        folder = {
            "antilles": "ANTIL",
            "guyane": "GUYANE",
            "indien": "INDIEN",
            "nouvelle-caledonie": "NCALED",
            "polynesie": "POLYN",
        }[self.params["domain"]]
        return _package(
            self.date,
            f"arome-om/{folder}",
            "0025",
            self.params["product"],
            f"{self.step:03d}H",
        )


class ARPEGE(HerbieModel):
    """
    ARPEGE, the global model of Météo-France.

    Every file has many hours: 0–24, 25–48, 49–72 and 73–102 for the world, and
    0–12, 13–24 and so on to 97–102 for Europe. ``step`` chooses the file with that
    hour in it; select the hour itself with a search, as in the example. Files of
    pressure levels are large, up to 2.4 GB. The server keeps the runs of the last
    two weeks.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC): 00, 06, 12 or 18 UTC.
    step : int, default 0
        Forecast lead time in hours (0–102). After hour 48 most variables are
        only there every 3 hours.
    product : str, default 'SP1'
        ``'SP1'``  Temperature, humidity, wind, gusts, pressure, precipitation.
        ``'SP2'``  Dew point, cloud layers, radiation, CAPE, stress.
        ``'SP3'``  Kinds of precipitation, longwave radiation and soil; only with
        ``resolution="0p25"``.
        ``'HP1'``, ``'HP2'``  Heights above the ground: wind, temperature and
        pressure; moisture and turbulence.
        ``'IP1'`` to ``'IP4'``  Pressure levels: temperature, wind and
        geopotential; moisture and vertical velocity; clouds; vorticity.
    resolution : {'0p25', '0p1'}, default '0p25'
        Grid: the world at 0.25°, or Europe (20–72°N, 32°W–42°E) at 0.1°.

    Examples
    --------
    >>> import polars as pl
    >>> from datetime import timedelta
    >>> H = ARPEGE.latest(step=24)
    >>> one_day = pl.col("forecast_time") == timedelta(hours=24)
    >>> H.xarray(["PRMSL", one_day])

    References
    ----------
    * https://www.data.gouv.fr/datasets/donnees-arpege-resolution-0-25deg
    """

    MODEL_NAME = "ARPEGE"
    MODEL_DESCRIPTION = "Météo-France global model"
    MODEL_ORIGIN = "Météo-France"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "Data at data.gouv.fr": "https://www.data.gouv.fr/datasets/donnees-arpege-resolution-0-25deg",
        "Data guide (French)": _GUIDE,
        "License": _LICENSE,
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(103)

    PARAMS = {
        "product": {
            "default": "SP1",
            "valid": ["SP1", "SP2", "SP3", "HP1", "HP2", "IP1", "IP2", "IP3", "IP4"],
            "descriptions": {
                "SP1": "Temperature, humidity, wind, pressure, precipitation, clouds",
                "SP2": "Dew point, cloud layers, radiation, CAPE and stress",
                "SP3": "Kinds of precipitation, radiation and soil; only for 0p25",
                "HP1": "Wind, temperature, humidity and pressure at heights",
                "HP2": "Dew point, moisture, turbulence, geopotential at heights",
                "IP1": "Temperature, humidity, wind, geopotential; pressure levels",
                "IP2": "Dew point, moisture, vertical velocity on pressure levels",
                "IP3": "Cloud water, ice and cover, turbulence on pressure levels",
                "IP4": "Vorticity and potential temperature on pressure levels",
            },
        },
        "resolution": {
            "default": "0p25",
            "valid": ["0p25", "0p1"],
            "descriptions": {
                "0p25": "The world at 0.25°",
                "0p1": "Europe at 0.1°",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["SP1", "SP2", "SP3", "HP1", "HP2", "IP1", "IP2", "IP3", "IP4"]
        | None = None,
        resolution: Literal["0p25", "0p1"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, resolution=resolution, **common)

    def _validate_params(self) -> None:
        if self.params["product"] == "SP3" and self.params["resolution"] == "0p1":
            raise ValueError("product='SP3' needs resolution='0p25'.")

    def _build_sources(self) -> Mapping[str, Source]:
        if self.params["resolution"] == "0p25":
            grid, ends = "025", [24, 48, 72, 102]
        else:
            grid, ends = "01", [*range(12, 97, 12), 102]
        hours = _span(self.step, ends, digits=3)
        return _package(self.date, "arpege", grid, self.params["product"], hours)


class MFWAM(HerbieModel):
    """
    MFWAM, the wave model of Météo-France.

    Each file has one hour, with the height, period and direction of all waves,
    wind waves and swell, and the wind. The server keeps the runs of the last two
    weeks.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC): 00, 06, 12 or 18 UTC.
    step : int, default 1
        Forecast lead time in hours: 1 to 48, then every 3 hours to 102 for the
        world and 51 for France.
    domain : {'global', 'france'}, default 'global'
        The world at 0.1°, or France (38–53°N, 8°W–12°E) at 0.025°.

    References
    ----------
    * https://www.data.gouv.fr/datasets/donnees-de-modele-de-vagues-mfwam-resolution-0-025deg
    """

    MODEL_NAME = "MFWAM"
    MODEL_DESCRIPTION = "Météo-France wave model"
    MODEL_ORIGIN = "Météo-France"
    MODEL_TYPES = ("Global", "Regional")
    MODEL_WEBSITES = {
        "Data at data.gouv.fr": "https://www.data.gouv.fr/datasets/donnees-de-modele-de-vagues-mfwam-resolution-0-025deg",
        "Data guide (French)": _GUIDE,
        "License": _LICENSE,
    }

    FIRST_STEP = 1
    CYCLES = range(0, 24, 6)

    PARAMS = {
        "domain": {
            "default": "global",
            "valid": ["global", "france"],
            "descriptions": {
                "global": "The world at 0.1°",
                "france": "The seas around France at 0.025°",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        domain: Literal["global", "france"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, domain=domain, **common)

    def _steps(self) -> Sequence[int]:
        last = 102 if self.params["domain"] == "global" else 51
        return [*range(1, 49), *range(51, last + 1, 3)]

    def _build_sources(self) -> Mapping[str, Source]:
        grid = "01" if self.params["domain"] == "global" else "0025"
        hours = f"{self.step:03d}H"
        return _package(self.date, "vague-surcote/MFWAM", grid, "SP1", hours)
