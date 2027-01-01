"""Templates of regional and foreign wave models for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class GLWU(HerbieModel):
    """
    Great Lakes wave model (GLWU).

    Each file has a whole run, so select the lead time with a search.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC): 01, 07, 13 or 19 UTC, and every
        hour for the short-range products.
    product : str, default 'grlc_2p5km'
        ``'grlc_2p5km'``  The long forecast, 2.5 km. ``_lc`` is the Lambert grid
        of the National Digital Forecast Database.
        ``'grlc_2p5km_sr'``, ``'grlc_2p5km_lc_sr'``  Short range, 2.5 km.
        ``'grlr_500m'``, ``'grlr_500m_lc'``  Short range, 500 m.

    Examples
    --------
    >>> H = GLWU("2026-12-22 13:00")
    >>> H.download(":HTSGW:surface:24 hour fcst")

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/wave/
    * https://polar.ncep.noaa.gov/waves/
    """

    MODEL_NAME = "GLWU"
    MODEL_DESCRIPTION = "Great Lakes wave model"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/wave/",
        "NCEP waves": "https://polar.ncep.noaa.gov/waves/",
    }

    PARAMS = {
        "product": {
            "default": "grlc_2p5km",
            "valid": [
                "grlc_2p5km",
                "grlc_2p5km_lc",
                "grlc_2p5km_sr",
                "grlc_2p5km_lc_sr",
                "grlr_500m",
                "grlr_500m_lc",
            ],
            "descriptions": {
                "grlc_2p5km": "To 6 days, 2.5 km, latitude-longitude",
                "grlc_2p5km_lc": "To 6 days, 2.5 km, Lambert grid of the NDFD",
                "grlc_2p5km_sr": "Short range, every hour, 2.5 km",
                "grlc_2p5km_lc_sr": "Short range, every hour, 2.5 km, Lambert",
                "grlr_500m": "Short range, every hour, 500 m",
                "grlr_500m_lc": "Short range, every hour, 500 m, Lambert",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "grlc_2p5km",
            "grlc_2p5km_lc",
            "grlc_2p5km_sr",
            "grlc_2p5km_lc_sr",
            "grlr_500m",
            "grlr_500m_lc",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _cycles(self) -> Sequence[int]:
        long = self.params["product"] in ("grlc_2p5km", "grlc_2p5km_lc")
        return range(1, 24, 6) if long else self.CYCLES

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        return mirrors(
            f"glwu.{d:%Y%m%d}/glwu.{self.params['product']}.t{d:%H}z.grib2",
            {"nomads": f"{NOMADS}/glwu/prod"},
        )


# {office: (region, place)}
_OFFICES = {
    "aer": ("ar", "Anchorage, Alaska"),
    "afg": ("ar", "Fairbanks, Alaska"),
    "ajk": ("ar", "Juneau, Alaska"),
    "alu": ("ar", "Aleutian Islands, Alaska"),
    "akq": ("er", "Wakefield, Virginia"),
    "box": ("er", "Boston, Massachusetts"),
    "car": ("er", "Caribou, Maine"),
    "chs": ("er", "Charleston, South Carolina"),
    "gyx": ("er", "Gray/Portland, Maine"),
    "ilm": ("er", "Wilmington, North Carolina"),
    "lwx": ("er", "Baltimore/Washington"),
    "mhx": ("er", "Morehead City, North Carolina"),
    "okx": ("er", "New York, New York"),
    "phi": ("er", "Philadelphia/Mount Holly"),
    "gum": ("pr", "Guam"),
    "hfo": ("pr", "Honolulu, Hawaii"),
    "bro": ("sr", "Brownsville, Texas"),
    "crp": ("sr", "Corpus Christi, Texas"),
    "hgx": ("sr", "Houston/Galveston, Texas"),
    "jax": ("sr", "Jacksonville, Florida"),
    "key": ("sr", "Key West, Florida"),
    "lch": ("sr", "Lake Charles, Louisiana"),
    "lix": ("sr", "New Orleans/Baton Rouge, Louisiana"),
    "mfl": ("sr", "Miami, Florida"),
    "mlb": ("sr", "Melbourne, Florida"),
    "mob": ("sr", "Mobile, Alabama and Pensacola, Florida"),
    "sju": ("sr", "San Juan, Puerto Rico"),
    "tae": ("sr", "Tallahassee, Florida"),
    "tbw": ("sr", "Tampa Bay, Florida"),
    "eka": ("wr", "Eureka, California"),
    "lox": ("wr", "Los Angeles/Oxnard, California"),
    "mfr": ("wr", "Medford, Oregon"),
    "mtr": ("wr", "San Francisco Bay Area/Monterey, California"),
    "pqr": ("wr", "Portland, Oregon"),
    "sew": ("wr", "Seattle, Washington"),
    "sgx": ("wr", "San Diego, California"),
}
_PLACES = {office: place for office, (_, place) in _OFFICES.items()}


class NWPS(HerbieModel):
    """
    Nearshore Wave Prediction System (NWPS).

    Waves near the coast, run by the forecast offices of the National Weather
    Service with their own winds. Each file has a whole run.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC). Each office runs it at its own
        hours, usually twice a day; ``NWPS.latest(office=…)`` finds the newest.
    office : str
        Forecast office, such as ``'box'`` (Boston) or ``'mfl'`` (Miami).
    grid : int, default 1
        ``1`` is the whole area of the office and ``2``–``5`` are smaller,
        finer areas, which not every office has. ``0`` follows wave systems in
        time.

    Examples
    --------
    >>> H = NWPS.latest(office="box")
    >>> H.contents()

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/nwps/
    * https://polar.ncep.noaa.gov/nwps/
    """

    MODEL_NAME = "NWPS"
    MODEL_DESCRIPTION = "Nearshore Wave Prediction System"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/nwps/",
        "Wave maps": "https://polar.ncep.noaa.gov/nwps/",
    }

    CYCLES = range(0, 24, 6)

    PARAMS = {
        "office": {
            "help": "Forecast office that ran the model; required",
            "default": None,
            "valid": [*_PLACES],
            "descriptions": _PLACES,
        },
        "grid": {
            "help": "Area; 2 to 5 are finer, and not every office has them",
            "default": 1,
            "valid": [0, 1, 2, 3, 4, 5],
            "descriptions": {
                0: "Wave systems followed in time",
                1: "The whole area of the office",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        office: Literal[
            "aer",
            "afg",
            "ajk",
            "alu",
            "akq",
            "box",
            "car",
            "chs",
            "gyx",
            "ilm",
            "lwx",
            "mhx",
            "okx",
            "phi",
            "gum",
            "hfo",
            "bro",
            "crp",
            "hgx",
            "jax",
            "key",
            "lch",
            "lix",
            "mfl",
            "mlb",
            "mob",
            "sju",
            "tae",
            "tbw",
            "eka",
            "lox",
            "mfr",
            "mtr",
            "pqr",
            "sew",
            "sgx",
        ]
        | None = None,
        grid: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, office=office, grid=grid, **common)

    def _validate_params(self) -> None:
        if "office" not in self.params:
            raise ValueError(
                "NWPS requires the forecast office, such as office='box'. "
                f"Choose one of {list(_OFFICES)}."
            )

    def _reasons(self) -> list[str]:
        return [
            *super()._reasons(),
            "Each office runs NWPS at its own hours, and has its own grids.",
        ]

    def _build_sources(self) -> Mapping[str, Source]:
        d, office, grid = self.date, self.params["office"], self.params["grid"]
        kind = "cg0_trkng" if grid == 0 else f"cg{grid}"
        return mirrors(
            f"{_OFFICES[office][0]}.{d:%Y%m%d}/{office}/{d:%H}/CG{grid}/"
            f"nwps.t{d:%H}z.{kind}.{office}.grib2",
            {"nomads": f"{NOMADS}/nwps/prod"},
            index=[],
        )


class FENSWave(HerbieModel):
    """
    Wave ensemble of the US Navy (FNMOC).

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); 00 or 12 UTC.
    step : int, default 0
        Forecast lead time in hours (0–240 every 3, 246–384 every 6).
    member : int, default 0
        Ensemble member, ``0``–``20``.

    See Also
    --------
    FENS : The ensemble of the atmosphere.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/wave/
    """

    MODEL_NAME = "FENSWave"
    MODEL_DESCRIPTION = "Wave ensemble of the US Navy (FNMOC)"
    MODEL_ORIGIN = "US Navy"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/wave/",
    }

    CYCLES = (0, 12)
    STEPS = [*range(0, 241, 3), *range(246, 385, 6)]

    PARAMS = {
        "member": {
            "help": "Ensemble member",
            "default": 0,
            "valid": list(range(21)),
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        member: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, member=member, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        name = (
            f"ENSEMBLE.halfDegree.OCN.fcst_et{self.params['member']:03d}."
            f"{self.step:03d}.{d:%Y%m%d%H}"
        )
        return mirrors(
            f"fens_wave.{d:%Y%m%d/%H}/{name}",
            {"nomads": f"{NOMADS}/fnmoc/prod"},
            index=[],
        )
