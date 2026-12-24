"""
HAFS and HIRESW model templates for Herbie v2.

HAFSA / HAFSB  — Hurricane Analysis and Forecast System
HIRESW         — High-Resolution Window Forecast System
"""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping
from typing import Literal, Unpack

from herbie.v2 import _http
from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

# ---------------------------------------------------------------------------
# Storm lookup helper (shared by HAFSA and HAFSB)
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
        Storm identifier.  Either the 8-character ATCF storm ID
        (e.g. ``'al052023'``) or the storm name (e.g. ``'idalia'``).
        Names are resolved to IDs by querying the NOMADS directory.
    product : str, default 'storm.atm'
        Output domain and field type:

        ``'storm.atm'``    Storm-following domain, atmospheric fields.
        ``'storm.sat'``    Storm-following domain, satellite-sim fields.
        ``'parent.atm'``   Parent domain, atmospheric fields.
        ``'parent.sat'``   Parent domain, satellite-sim fields.
        ``'parent.swath'`` Parent domain, max-wind swath.
        ``'ww3'``          WAVEWATCH III wave output.

    References
    ----------
    * https://wpo.noaa.gov/the-hurricane-analysis-and-forecast-system-hafs/
    * https://nomads.ncep.noaa.gov/pub/data/nccf/com/hafs/prod/
    """

    MODEL_NAME = "HAFSA"
    MODEL_DESCRIPTION = "Hurricane Analysis and Forecast System — A"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hafs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nws-hafs/",
        "HFIP": "https://hfip.org/hafs",
        "About the model": "https://wpo.noaa.gov/the-hurricane-analysis-and-forecast-system-hafs/",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(0, 127, 3)

    PARAMS = {
        "storm": {
            "default": None,
            # Valid values are dynamic; validation is done in _build_sources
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
                "parent.swath": "Parent domain, max-wind swath",
                "ww3": "WaveWatch III wave output",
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

    def _resolve_storm(self, storm: str | None) -> str:
        if storm is None:
            raise ValueError(
                "HAFSA requires a 'storm' parameter.\n"
                "Pass the ATCF storm ID (e.g. storm='al052023') or the storm "
                "name (e.g. storm='idalia')."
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
        return storm.lower()

    def _build_sources(self) -> Mapping[str, Source]:
        d, system = self.date, f"hfs{self._FLAVOR}"
        storm = self._resolve_storm(self.params.get("storm"))
        name = f"{storm}.{d:%Y%m%d%H}.{system}.{self.params['product']}"
        return mirrors(
            f"{system}.{d:%Y%m%d/%H}/{name}.f{self.step:03d}.grb2",
            {"nomads": f"{NOMADS}/hafs/prod"},
        )


class HAFSB(HAFSA):
    """
    NOAA Hurricane Analysis and Forecast System — configuration B (HAFS-B).

    Identical interface to ``HAFSA``; uses a different physics configuration.

    Parameters
    ----------
    date, step, storm, product
        Same as ``HAFSA``.
    """

    MODEL_NAME = "HAFSB"
    MODEL_DESCRIPTION = "Hurricane Analysis and Forecast System — B"
    _FLAVOR = "b"


# ---------------------------------------------------------------------------
# HIRESW
# ---------------------------------------------------------------------------


class HIRESW(HerbieModel):
    """
    NOAA High-Resolution Window (HIRESW) Forecast System.

    Multiple ~2.5-km or 5-km domains using ARW or FV3 dynamic cores.
    Available for CONUS, Alaska, Hawaii, Puerto Rico, and Guam.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
        Runs at 00 and 12 UTC.
    step : int, default 0
        Forecast lead time in hours (0–48).
    product : str, default 'arw_2p5km'
        Dynamical core and resolution:

        ``'arw_2p5km'``  CONUS ARW 2.5-km.
        ``'fv3_2p5km'``  CONUS FV3 2.5-km.
        ``'arw_5km'``    CONUS ARW 5-km.
        ``'fv3_5km'``    CONUS FV3 5-km.

    domain : str, default 'conus'
        Geographic domain: ``'conus'``, ``'ak'``, ``'hi'``, ``'guam'``, ``'pr'``.
    member : int, default 1
        Member number (1 or 2; only 2 members for ARW).

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/hiresw/
    """

    MODEL_NAME = "HIRESW"
    MODEL_DESCRIPTION = "NOAA High-Resolution Window Forecast System"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/hiresw/",
        "Service change notice": "https://www.weather.gov/media/notification/pdf_2026/scn26-48_RRFS_and_REFS_Implementation.pdf",
    }

    CYCLES = (0, 12)
    STEPS = range(49)

    PARAMS = {
        "product": {
            "default": "arw_2p5km",
            "valid": ["arw_2p5km", "fv3_2p5km", "arw_5km", "fv3_5km"],
            "descriptions": {
                "arw_2p5km": "CONUS ARW 2.5-km",
                "fv3_2p5km": "CONUS FV3 2.5-km",
                "arw_5km": "CONUS ARW 5-km",
                "fv3_5km": "CONUS FV3 5-km",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "ak", "hi", "guam", "pr"],
            "aliases": {
                "alaska": "ak",
                "hawaii": "hi",
                "puertorico": "pr",
            },
        },
        "member": {
            "default": 1,
            "valid": [1, 2],
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["arw_2p5km", "fv3_2p5km", "arw_5km", "fv3_5km"] | None = None,
        domain: Literal[
            "conus", "ak", "hi", "guam", "pr", "alaska", "hawaii", "puertorico"
        ]
        | None = None,
        member: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, product=product, domain=domain, member=member, **common
        )

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        domain = self.params["domain"] + ("mem2" if self.params["member"] == 2 else "")
        return mirrors(
            f"hiresw.{d:%Y%m%d}/"
            f"hiresw.t{d:%H}z.{product}.f{self.step:02d}.{domain}.grib2",
            {"nomads": f"{NOMADS}/hiresw/prod"},
        )
