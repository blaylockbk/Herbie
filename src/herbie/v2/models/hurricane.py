"""
HAFS and HIRESW model templates for Herbie v2.

HAFSA / HAFSB  — Hurricane Analysis and Forecast System
HIRESW         — High-Resolution Window Forecast System
"""

from __future__ import annotations

import functools
import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2 import _http
from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, mirrors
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
        Storm number and basin, as in the file names: ``'14e'`` (``l`` for the
        Atlantic, ``e`` and ``c`` for the eastern and central Pacific, ``w``
        for the western Pacific). The ATCF storm ID (``'ep142026'``) works as
        well, and so does the name of a storm that is active now.
    product : str, default 'storm.atm'
        Output domain and field type:

        ``'storm.atm'``    Storm-following domain, atmospheric fields.
        ``'storm.sat'``    Storm-following domain, satellite-sim fields.
        ``'parent.atm'``   Parent domain, atmospheric fields.
        ``'parent.sat'``   Parent domain, satellite-sim fields.
        ``'parent.swath'`` Parent domain, max-wind swath; one file per run.
        ``'ww3'``          WAVEWATCH III wave output; one file per run.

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
                "ww3": "WaveWatch III wave output; one file per run",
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
                f"{self.MODEL_NAME} requires a 'storm' parameter: its number and "
                "basin (storm='14e'), its ATCF ID (storm='ep142026'), or the name "
                "of a storm that is active now."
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
        return storm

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
# HIRESW
# ---------------------------------------------------------------------------


class HIRESW(HerbieModel):
    """
    NOAA High-Resolution Window (HIRESW) Forecast System.

    ~2.5-km or 5-km domains using ARW or FV3 dynamic cores. Only Guam still
    runs. RRFS replaced CONUS, Alaska, Hawaii and Puerto Rico on 2026-08-31.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
        Runs at 00 and 12 UTC.
    step : int, default 0
        Forecast lead time in hours (0–48 for ARW, 0–60 for FV3).
    product : str, default 'arw_2p5km'
        Dynamical core and resolution:

        ``'arw_2p5km'``  ARW 2.5-km.
        ``'fv3_2p5km'``  FV3 2.5-km.
        ``'arw_5km'``    ARW 5-km.
        ``'fv3_5km'``    FV3 5-km.

    domain : str, default 'guam'
        Geographic domain: ``'guam'``, ``'conus'``, ``'ak'``, ``'hi'``, ``'pr'``.
    member : int, default 1
        Member of the ARW core. Guam only has the first.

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

    PARAMS = {
        "product": {
            "default": "arw_2p5km",
            "valid": ["arw_2p5km", "fv3_2p5km", "arw_5km", "fv3_5km"],
            "descriptions": {
                "arw_2p5km": "ARW core, 2.5 km",
                "fv3_2p5km": "FV3 core, 2.5 km",
                "arw_5km": "ARW core, 5 km",
                "fv3_5km": "FV3 core, 5 km",
            },
        },
        "domain": {
            "default": "guam",
            "valid": ["guam", "conus", "ak", "hi", "pr"],
            "aliases": {
                "alaska": "ak",
                "hawaii": "hi",
                "puertorico": "pr",
            },
            "descriptions": {
                "guam": "Guam; the only one that still runs",
                "conus": "Contiguous US; ended on 2026-08-31",
                "ak": "Alaska; ended on 2026-08-31",
                "hi": "Hawaii; ended on 2026-08-31",
                "pr": "Puerto Rico; ended on 2026-08-31",
            },
        },
        "member": {
            "help": "Member of the ARW core; Guam only has the first",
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
            "guam", "conus", "ak", "hi", "pr", "alaska", "hawaii", "puertorico"
        ]
        | None = None,
        member: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, product=product, domain=domain, member=member, **common
        )

    def _steps(self) -> Sequence[int]:
        return range(61 if self.params["product"].startswith("fv3") else 49)

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        if self.params["domain"] != "guam":
            reasons.append("HIRESW only still runs for Guam. Use RRFS instead.")
        elif self.params["member"] == 2:
            reasons.append("HIRESW has no second member for Guam.")
        return reasons

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        domain = self.params["domain"] + ("mem2" if self.params["member"] == 2 else "")
        return mirrors(
            f"hiresw.{d:%Y%m%d}/"
            f"hiresw.t{d:%H}z.{product}.f{self.step:02d}.{domain}.grib2",
            {"nomads": f"{NOMADS}/hiresw/prod"},
        )
