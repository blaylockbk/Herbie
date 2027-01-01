"""Hurricane model templates for Herbie v2."""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2 import _http
from herbie.v2._base import HerbieModel
from herbie.v2._errors import DataNotFoundError, SourceUnavailableError
from herbie.v2._hosts import NOMADS, aws, mirrors
from herbie.v2._sources import Source
from herbie.v2._times import parse_date
from herbie.v2._typing import Common, DateLike, StepLike

# ---------------------------------------------------------------------------
# Storm lookup helpers
# ---------------------------------------------------------------------------


class _StormLookup:
    """Lazily fetch active storm IDs and names from the NOMADS HAFS directory."""

    @functools.cached_property
    def id_to_name(self) -> dict[str, str]:
        url = f"{NOMADS}/hafs/prod/inphfsa/"
        storms: dict[str, str] = {}
        for message in set(re.findall(r"message\d+", _http.get_text(url))):
            parts = _http.get_text(url + message).split(maxsplit=3)
            if len(parts) >= 3:
                storms[parts[1].lower()] = parts[2].lower()
        return storms

    @functools.cached_property
    def name_to_id(self) -> dict[str, str]:
        return {v: k for k, v in self.id_to_name.items()}


_STORMS = _StormLookup()


def _list_storms(folders: Sequence[str], pattern: str) -> list[str]:
    """Return what *pattern* finds in the first folder listing that has any."""
    problem = None
    for folder in folders:
        try:
            text = _http.get_text(folder)
        except DataNotFoundError:
            continue
        except SourceUnavailableError as error:
            problem = error
            continue
        if found := re.findall(pattern, text):
            return found
    if problem:
        raise problem
    return []


# ---------------------------------------------------------------------------
# HAFSA
# ---------------------------------------------------------------------------


class HAFSA(HerbieModel):
    """
    NOAA Hurricane Analysis and Forecast System — configuration A (HAFS-A).

    Coupled atmosphere–ocean–wave model for tropical cyclone prediction.
    Products are organized by storm and initialization time.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–126).
    storm : str
        Storm number and basin, as in the file names: ``'14e'`` (``l`` for the
        Atlantic, ``e`` and ``c`` for the eastern and central Pacific, ``w``
        for the western Pacific). The ATCF storm ID (``'ep142026'``) works as
        well, and so does the name of a storm that is active now.
        ``HAFSA.storms(date)`` lists the storms of a run.
    product : str, default 'storm.atm'
        Output domain and field type:

        ``'storm.atm'``    Storm-following domain, atmospheric fields.
        ``'storm.sat'``    Storm-following domain, satellite-sim fields.
        ``'parent.atm'``   Parent domain, atmospheric fields.
        ``'parent.sat'``   Parent domain, satellite-sim fields.
        ``'parent.swath'`` Parent domain, max-wind swath; one file per run.
        ``'ww3'``          WAVEWATCH III wave output; one file per run. Only for
                           Atlantic (l) and eastern or central Pacific (e, c)
                           storms.

    References
    ----------
    * https://wpo.noaa.gov/the-hurricane-analysis-and-forecast-system-hafs/
    * https://nomads.ncep.noaa.gov/pub/data/nccf/com/hafs/prod/
    """

    MODEL_NAME = "HAFSA"
    MODEL_DESCRIPTION = "Hurricane Analysis and Forecast System — A"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hafs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nws-hafs/",
        "HFIP": "https://hfip.org/hafs",
        "About the model": "https://wpo.noaa.gov/the-hurricane-analysis-and-forecast-system-hafs/",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(0, 127, 3)
    FIRST_RUN = datetime(2023, 6, 19)

    PARAMS = {
        "storm": {
            "help": 'Storm number and basin, such as "14e"; required',
            "default": None,
        },
        "product": {
            "default": "storm.atm",
            "valid": [
                "storm.atm",
                "storm.sat",
                "parent.atm",
                "parent.sat",
                "parent.swath",
                "ww3",
            ],
            "descriptions": {
                "storm.atm": "Storm-following domain, atmospheric fields",
                "storm.sat": "Storm-following domain, satellite-sim fields",
                "parent.atm": "Parent domain, atmospheric fields",
                "parent.sat": "Parent domain, satellite-sim fields",
                "parent.swath": "Parent domain, max-wind swath; one file per run",
                "ww3": "Waves (WAVEWATCH III); one file per run, storms l, e and c",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "storm.atm", "storm.sat", "parent.atm", "parent.sat", "parent.swath", "ww3"
        ]
        | None = None,
        storm: str | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, storm=storm, **common)

    _FLAVOR = "a"

    @classmethod
    def storms(cls, date: DateLike) -> list[str]:
        """
        List the storms of a run, as values for ``storm``.

        Examples
        --------
        >>> HAFSA.storms("2026-09-15")
        ['14e', ...]
        """
        d, system = parse_date(date), f"hfs{cls._FLAVOR}"
        found = _list_storms(
            [
                (
                    f"{aws('noaa-nws-hafs-pds')}/?list-type=2&delimiter=."
                    f"&prefix={system}/{d:%Y%m%d/%H}/"
                ),
                f"{NOMADS}/hafs/prod/{system}.{d:%Y%m%d/%H}/",
            ],
            r"[>/\"](\d\d[a-z])\.",
        )
        return sorted(set(found))

    def _resolve_storm(self, storm: str | None) -> str:
        if storm is None:
            raise ValueError(
                f"{self.MODEL_NAME} requires a 'storm' parameter: its number and "
                "basin (storm='14e'), its ATCF ID (storm='ep142026'), or the name "
                "of a storm that is active now. "
                f"{self.MODEL_NAME}.storms('{self.date:%Y-%m-%d %H:%M}') lists them."
            )
        # Name → ID lookup (only if the value looks like a pure name)
        if storm.isalpha():
            resolved = _STORMS.name_to_id.get(storm.lower())
            if resolved is None:
                available = list(_STORMS.name_to_id.keys())
                raise ValueError(
                    f"Storm name {storm!r} not found. "
                    f"Available active storms: {available}"
                )
            return resolved
        storm = storm.lower()
        if match := re.fullmatch(r"(al|ep|cp|wp)(\d\d)\d{4}", storm):
            return match[2] + {"al": "l"}.get(match[1], match[1][0])
        if not re.fullmatch(r"\d\d[a-z]", storm):
            raise ValueError(
                f"{storm!r} is not a storm. Give its number and basin (storm='14e'), "
                "its ATCF ID (storm='ep142026'), or its name if it is active now."
            )
        return storm

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        storm = self._resolve_storm(self.params.get("storm"))
        if self.params["product"] == "ww3" and storm[-1] not in "lec":
            reasons.append(
                "Waves are only forecast for Atlantic (l) and eastern or central "
                f"Pacific (e, c) storms, not for {storm!r}."
            )
        return reasons

    # These hold the whole run, so there is no lead time in their names.
    _WHOLE_RUN = ("parent.swath", "ww3")

    def _steps(self) -> Sequence[int] | None:
        return None if self.params["product"] in self._WHOLE_RUN else self.STEPS

    def _build_sources(self) -> Mapping[str, Source]:
        d, system = self.date, f"hfs{self._FLAVOR}"
        storm = self._resolve_storm(self.params.get("storm"))
        product = self.params["product"]
        name = f"{storm}.{d:%Y%m%d%H}.{system}.{product}"
        if product not in self._WHOLE_RUN:
            name += f".f{self.step:03d}"
        path = f"{d:%Y%m%d/%H}/{name}.grb2"
        return {
            **mirrors(f"{system}/{path}", {"aws": aws("noaa-nws-hafs-pds")}),
            **mirrors(f"{system}.{path}", {"nomads": f"{NOMADS}/hafs/prod"}),
        }


class HAFSB(HAFSA):
    """
    NOAA Hurricane Analysis and Forecast System — configuration B (HAFS-B).

    Uses a different physics configuration than ``HAFSA``.

    Parameters
    ----------
    date, step, storm, product
        Same as ``HAFSA``, but there is no wave output (``'ww3'``).
    """

    MODEL_NAME = "HAFSB"
    MODEL_DESCRIPTION = "Hurricane Analysis and Forecast System — B"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    _FLAVOR = "b"

    PARAMS = {
        "storm": HAFSA.PARAMS["storm"],
        "product": {
            "default": "storm.atm",
            "valid": [
                "storm.atm",
                "storm.sat",
                "parent.atm",
                "parent.sat",
                "parent.swath",
            ],
            "descriptions": {
                "storm.atm": "Storm-following domain, atmospheric fields",
                "storm.sat": "Storm-following domain, satellite-sim fields",
                "parent.atm": "Parent domain, atmospheric fields",
                "parent.sat": "Parent domain, satellite-sim fields",
                "parent.swath": "Parent domain, max-wind swath; one file per run",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "storm.atm", "storm.sat", "parent.atm", "parent.sat", "parent.swath"
        ]
        | None = None,
        storm: str | None = None,
        **common: Unpack[Common],
    ) -> None:
        super(HAFSA, self).__init__(date, step, product=product, storm=storm, **common)


# ---------------------------------------------------------------------------
# HWRF
# ---------------------------------------------------------------------------


class HWRF(HerbieModel):
    """
    Hurricane Weather Research and Forecasting system (HWRF).

    The model before HAFS, still run for some storms. Only on NOMADS, for the
    last two days.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–126 every 3; every 6 for ``'sat'``).
    storm : str
        Name, number and basin of the storm, as in the file names:
        ``'zita08p'``. Only the name (``'zita'``) or only the number and basin
        (``'08p'``) works too, but then Herbie asks the server for the other.
        ``HWRF.storms(date)`` lists the storms of a run.
    product : {'prs', 'sat', 'swath', 'ww3'}, default 'prs'
        ``'prs'``    Pressure levels and surface.
        ``'sat'``    Simulated satellite images.
        ``'swath'``  Strongest wind and total rain; one file per run.
        ``'ww3'``    Waves (WAVEWATCH III); one file per run, not for all storms.
    domain : {'core', 'storm', 'synoptic', 'global'}, default 'storm'
        Area and grid. Not used for ``'swath'`` and ``'ww3'``.

    Examples
    --------
    >>> HWRF.storms("2026-12-23")
    ['zita08p']
    >>> H = HWRF("2026-12-23", step=6, storm="zita08p", domain="core")

    See Also
    --------
    HMON : The other model before HAFS.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/hur/
    """

    MODEL_NAME = "HWRF"
    MODEL_DESCRIPTION = "Hurricane Weather Research and Forecasting system"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hur/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/hwrf.php",
    }

    CYCLES = range(0, 24, 6)
    _SYSTEM = "hwrf"

    PARAMS = {
        "storm": {
            "help": 'Name, number and basin of the storm, such as "zita08p"; required',
            "default": None,
        },
        "product": {
            "default": "prs",
            "valid": ["prs", "sat", "swath", "ww3"],
            "descriptions": {
                "prs": "Pressure levels and surface",
                "sat": "Simulated satellite images",
                "swath": "Strongest wind and total rain; one file per run",
                "ww3": "Waves (WAVEWATCH III); one file per run, not for all storms",
            },
        },
        "domain": {
            "help": "Area and grid; not used for products swath and ww3",
            "default": "storm",
            "valid": ["core", "storm", "synoptic", "global"],
            "descriptions": {
                "core": "Around the centre of the storm, 0.015°",
                "storm": "The storm, 0.015°",
                "synoptic": "The surroundings, 0.125°",
                "global": "Global, 0.25°",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        storm: str | None = None,
        product: Literal["prs", "sat", "swath", "ww3"] | None = None,
        domain: Literal["core", "storm", "synoptic", "global"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, storm=storm, product=product, domain=domain, **common
        )

    @classmethod
    def storms(cls, date: DateLike) -> list[str]:
        """List the storms of a run, as values for ``storm``."""
        d, system = parse_date(date), cls._SYSTEM
        folder = f"{NOMADS}/{system}/prod/{system}.{d:%Y%m%d/%H}/"
        return sorted(set(_list_storms([folder], r'"([a-z]+\d\d[a-z])\.\d{10}\.')))

    def _resolve_storm(self, storm: str | None) -> str:
        when, model = f"{self.date:%Y-%m-%d %H:%M}", self.MODEL_NAME
        if storm is None:
            raise ValueError(
                f"{model} requires a 'storm' parameter: its name, number and basin "
                f"(storm='zita08p'). {model}.storms('{when}') lists them."
            )
        storm = storm.lower()
        if re.fullmatch(r"[a-z]+\d\d[a-z]", storm):
            return storm
        known = self.storms(self.date)
        for full in known:
            if storm in (full[:-3], full[-3:]):
                return full
        raise ValueError(
            f"{model} has no storm {storm!r} in the run of {when}. "
            f"Available: {', '.join(known) or 'none'}."
        )

    def _steps(self) -> Sequence[int] | None:
        return {"prs": range(0, 127, 3), "sat": range(0, 127, 6)}.get(
            self.params["product"]
        )

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        name = f"{self._resolve_storm(self.params.get('storm'))}.{d:%Y%m%d%H}"
        if product in ("swath", "ww3"):
            name += f".{product}.grb2"
        else:
            grid = {
                "core": "core.0p015",
                "storm": "storm.0p015",
                "synoptic": "synoptic.0p125",
                "global": "global.0p25",
            }[self.params["domain"]]
            name += f".hwrf{product}.{grid}.f{self.step:03d}.grb2"
        return mirrors(f"hwrf.{d:%Y%m%d/%H}/{name}", {"nomads": f"{NOMADS}/hwrf/prod"})


class HMON(HWRF):
    """
    Hurricanes in a Multi-scale Ocean-coupled Non-hydrostatic model (HMON).

    Like ``HWRF`` a model from before HAFS that still runs for some storms. Only
    on NOMADS, for the last two days.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–126 every 3).
    storm : str
        Name, number and basin of the storm, as for ``HWRF``.
        ``HMON.storms(date)`` lists the storms of a run.
    domain : {'d1', 'd2', 'd3'}, default 'd3'
        Area and grid: the whole region (0.2°), the surroundings of the storm
        (0.06°), or the storm (0.02°).

    Examples
    --------
    >>> HMON.storms("2026-12-28")
    ['invest95l']
    >>> H = HMON("2026-12-28", step=6, storm="invest95l")

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/hur/
    """

    MODEL_NAME = "HMON"
    MODEL_DESCRIPTION = (
        "Hurricanes in a Multi-scale Ocean-coupled Non-hydrostatic model"
    )
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hur/",
    }

    STEPS = range(0, 127, 3)
    _SYSTEM = "hmon"

    PARAMS = {
        "storm": HWRF.PARAMS["storm"],
        "domain": {
            "help": "Area and grid",
            "default": "d3",
            "valid": ["d1", "d2", "d3"],
            "descriptions": {
                "d1": "The whole region, 0.2°",
                "d2": "The surroundings of the storm, 0.06°",
                "d3": "The storm, 0.02°",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        storm: str | None = None,
        domain: Literal["d1", "d2", "d3"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super(HWRF, self).__init__(date, step, storm=storm, domain=domain, **common)

    def _steps(self) -> Sequence[int] | None:
        return self.STEPS

    def _build_sources(self) -> Mapping[str, Source]:
        d, domain = self.date, self.params["domain"]
        storm = self._resolve_storm(self.params.get("storm"))
        grid = {"d1": "0p20", "d2": "0p06", "d3": "0p02"}[domain]
        name = f"{storm}.{d:%Y%m%d%H}.hmonprs.{domain}.{grid}.f{self.step:03d}.grb2"
        return mirrors(f"hmon.{d:%Y%m%d/%H}/{name}", {"nomads": f"{NOMADS}/hmon/prod"})
