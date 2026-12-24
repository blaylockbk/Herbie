"""
Rapid Refresh Forecast System (RRFS) and its ensemble (REFS).

RRFS and REFS replace NAM, HREF, SREF, and HiresW effective August 31, 2026
(1200 UTC). Pre-implementation data on NOMADS starting ~June 9, 2026.

Classes
-------
RRFS               Deterministic RRFS — CONUS, Alaska, Hawaii, Puerto Rico, NA
RRFSFireWx         Deterministic RRFS — relocatable 1.5 km fire weather domain
REFS               RRFS Ensemble Forecast System (ensemble products)

References
----------
* https://www.nco.ncep.noaa.gov/pmb/products/rrfs/
* https://www.weather.gov/media/notification/pdf_2026/scn26-48_RRFS_and_REFS_Implementation.pdf
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, azure, google, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

# Operational implementation date: 1200 UTC August 31, 2026.
# Pre-implementation files live under .../para/; operational RRFS files use
# the versioned v1.0 path, while FireWx and REFS use .../prod/.
_RRFS_IMPL_DATE = datetime(2026, 8, 31, 12)

# Resolution string keyed by domain (used in filenames).
_DOMAIN_RESOLUTION = {
    "conus": "3km",
    "ak": "3km",
    "hi": "2p5km",
    "pr": "2p5km",
    "na": "13km",
}


class RRFS(HerbieModel):
    """
    Rapid Refresh Forecast System (RRFS) — Deterministic.

    3 km resolution for CONUS and Alaska; 2.5 km for Hawaii and Puerto Rico.
    Runs every 3 hours, to 84 h for the 00/06/12/18 UTC cycles and to 18 h for
    the others. Sub-hourly output (``'subh'``) is made every hour, for 1–18 h.
    North America (``'na'``) and the ensemble only run at 00/06/12/18 UTC.

    Replaces NAM and HiresW (except Guam) effective August 31, 2026.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours.
    product : str, default 'prslev'
        Output product type:

        ``'prslev'``           Pressure levels.
        ``'2dfld'``            Surface and diagnostic fields.
        ``'subh'``             The same every 15 minutes.
        ``'2dfld_awipsubset'`` Some fields for all of North America, at 3 km.
        ``'prslevnomads'``     Pressure levels of an ensemble member.
        ``'2dfldnomads'``      Surface fields of an ensemble member.
    domain : {'conus', 'ak', 'hi', 'pr', 'na'}, default 'conus'
        Output domain / grid. The ensemble has no ``'na'``;
        ``'2dfld_awipsubset'`` has nothing else.
    member : {1, 2, 3, 4, 5}, optional
        Ensemble member. ``'prslev'`` and ``'2dfld'`` then mean the files that
        the ensemble has. The ``*nomads`` products use member 1 if not given.

    Notes
    -----
    RRFS files are available from the NOAA open-data bucket and NOMADS.
    """

    MODEL_NAME = "RRFS"
    MODEL_DESCRIPTION = "Rapid Refresh Forecast System"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/rrfs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-rrfs-ops/",
        "NOAA GSL": "https://rapidrefresh.noaa.gov/RAP/",
        "Service change notice": "https://www.weather.gov/media/notification/pdf_2026/scn26-48_RRFS_and_REFS_Implementation.pdf",
    }

    FIRST_RUN = datetime(2026, 8, 12)

    PARAMS = {
        "product": {
            "default": "prslev",
            "valid": [
                "prslev",
                "prslevnomads",
                "2dfld",
                "2dfldnomads",
                "subh",
                "2dfld_awipsubset",
            ],
            "aliases": {
                "prs": "prslev",
                "pressure": "prslev",
                "sfc": "2dfld",
                "surface": "2dfld",
                "2d": "2dfld",
                "subhourly": "subh",
            },
            "descriptions": {
                "prslev": "3D pressure-level fields",
                "2dfld": "2D surface and diagnostic fields",
                "prslevnomads": "Pressure-level fields of an ensemble member",
                "2dfldnomads": "2D surface fields of an ensemble member",
                "subh": "2D surface fields — sub-hourly output",
                "2dfld_awipsubset": "Some 2D fields for North America at 3 km",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "ak", "hi", "pr", "na"],
            "aliases": {
                "alaska": "ak",
                "hawaii": "hi",
                "puerto_rico": "pr",
                "puerto rico": "pr",
            },
            "descriptions": {
                "conus": "Contiguous US — Lambert Conformal 3 km (1799×1059)",
                "ak": "Alaska — Polar Stereographic 3 km (1649×1105)",
                "hi": "Hawaii — Mercator 2.5 km (321×225)",
                "pr": "Puerto Rico — Mercator 2.5 km (544×310)",
                "na": "North America — 13 km",
            },
        },
        "member": {
            "help": "Ensemble member; the single forecast if not set",
            "default": None,
            "valid": [1, 2, 3, 4, 5],
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "prslev",
            "prslevnomads",
            "2dfld",
            "2dfldnomads",
            "subh",
            "2dfld_awipsubset",
            "prs",
            "pressure",
            "sfc",
            "surface",
            "2d",
            "subhourly",
        ]
        | None = None,
        domain: Literal[
            "conus",
            "ak",
            "hi",
            "pr",
            "na",
            "alaska",
            "hawaii",
            "puerto_rico",
            "puerto rico",
        ]
        | None = None,
        member: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, product=product, domain=domain, member=member, **common
        )

    def _validate_params(self) -> None:
        params = self.params
        ensemble = ("prslevnomads", "2dfldnomads")
        if params["product"] in ensemble:
            params.setdefault("member", 1)
        elif "member" in params:
            product = f"{params['product']}nomads"
            if product not in ensemble:
                raise ValueError(
                    f"The RRFS ensemble has no product={params['product']!r}; "
                    "choose 'prslev' or '2dfld'."
                )
            params["product"] = product
        if "member" in params and params["domain"] == "na":
            raise ValueError("The RRFS ensemble has no domain='na'.")
        if params["product"] == "2dfld_awipsubset":
            params["domain"] = "na"  # There is no other.

    def _cycles(self) -> Sequence[int]:
        if self.params["domain"] == "na" or "member" in self.params:
            return range(0, 24, 6)
        return range(0, 24, 1 if self.params["product"] == "subh" else 3)

    def _steps(self) -> Sequence[int]:
        if self.params["product"] == "subh":
            return range(1, 19)
        if self.params["product"] == "2dfld_awipsubset":
            return [*range(0, 61, 3), *range(66, 85, 6)]
        if "member" in self.params:
            return range(61)
        return range(85 if self.date.hour % 6 == 0 else 19)

    def _build_sources(self) -> Mapping[str, Source]:
        d, step = self.date, self.step
        product, domain = self.params["product"], self.params["domain"]
        member = self.params.get("member")

        grid = _DOMAIN_RESOLUTION[domain]
        if product == "subh":
            # Sub-hourly data is the 2D product with an extra suffix.
            product, grid = "2dfld", f"{grid}.subh"
        elif product == "2dfld_awipsubset":
            grid = "3km"
        folder, name = f"rrfs.{d:%Y%m%d/%H}", f"rrfs.t{d:%H}z"
        if member is not None:
            folder = f"rrfsens.{d:%Y%m%d/%H}/m{member:03d}"
            name += f".m{member:03d}"

        operational = d >= _RRFS_IMPL_DATE
        return mirrors(
            f"{folder}/{name}.{product}.{grid}.f{step:03d}.{domain}.grib2",
            {
                "aws": aws("noaa-rrfs-ops-pds" if operational else "noaa-rrfs-pds"),
                "nomads": f"{NOMADS}/rrfs/{'v1.0' if operational else 'para'}",
            },
        )


class RRFSFireWx(HerbieModel):
    """
    Rapid Refresh Forecast System — Fire Weather (RRFS-FireWx).

    A relocatable 1.5 km run over a 5×5-degree rotated lat-lon region.
    Grid location and exact dimensions vary by cycle (~561×354).
    No sub-hourly output for this domain.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours.
    product : {'prslev', '2dfld'}, default '2dfld'
        Output product type.

    Notes
    -----
    Fire weather files use a separate ``firewx.YYYYMMDD/CC/`` directory,
    distinct from the main ``rrfs.YYYYMMDD/CC/`` layout.
    """

    MODEL_NAME = "RRFSFireWx"
    MODEL_DESCRIPTION = "Rapid Refresh Forecast System — Fire Weather"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/rrfs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-rrfs-ops/",
        "Service change notice": "https://www.weather.gov/media/notification/pdf_2026/scn26-48_RRFS_and_REFS_Implementation.pdf",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(37)

    PARAMS = {
        "product": {
            "default": "2dfld",
            "valid": ["prslev", "2dfld"],
            "aliases": {
                "prs": "prslev",
                "pressure": "prslev",
                "sfc": "2dfld",
                "surface": "2dfld",
                "2d": "2dfld",
            },
            "descriptions": {
                "prslev": "3D pressure-level fields — 1.5 km",
                "2dfld": "2D surface and diagnostic fields — 1.5 km",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["prslev", "2dfld", "prs", "pressure", "sfc", "surface", "2d"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        stage = "prod" if d >= _RRFS_IMPL_DATE else "para"
        name = f"rrfs.t{d:%H}z.{product}.1p5km.f{self.step:03d}.firewx_lcc.grib2"
        return mirrors(
            f"firewx.{d:%Y%m%d/%H}/{name}",
            {
                "nomads": f"{NOMADS}/rrfs/{stage}",
                "aws": aws("noaa-rrfs-pds"),
                "google": google("rapid-refresh-forecast-system"),
                "azure": azure("noaarrfs", "rrfs"),
            },
        )


class REFS(HerbieModel):
    """
    RRFS Ensemble Forecast System (REFS).

    Combines RRFS deterministic and ensemble members (plus HRRR members for
    CONUS/AK) to produce ensemble products. Runs to 60 h for 00/06/12/18 UTC
    cycles only. Replaces HREF effective August 31, 2026.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC). Must be 00/06/12/18z.
    step : int, default 0
        Forecast lead time in hours (0–60).
    product : {'mean', 'sprd', 'pmmn', 'lpmm', 'avrg', 'prob', 'eas', 'ffri'}
        Ensemble product type. ``ffri`` is CONUS-only.
    domain : {'conus', 'ak', 'hi', 'pr'}, default 'conus'
        Output domain.

    Notes
    -----
    REFS files use a separate ``refs/`` directory hierarchy on NOMADS,
    distinct from the ``rrfs/`` hierarchy used by the deterministic system.
    Step is formatted as 2-digit ``fFF`` (vs. 3-digit ``fFFF`` for RRFS).
    """

    MODEL_NAME = "REFS"
    MODEL_DESCRIPTION = "RRFS Ensemble Forecast System"
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/refs/",
        "AWS Open Data": "https://registry.opendata.aws/noaa-rrfs-ops/",
        "Service change notice": "https://www.weather.gov/media/notification/pdf_2026/scn26-48_RRFS_and_REFS_Implementation.pdf",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(1, 61)
    FIRST_RUN = datetime(2026, 8, 12)

    PARAMS = {
        "product": {
            "default": "mean",
            "valid": ["mean", "sprd", "pmmn", "lpmm", "avrg", "prob", "eas", "ffri"],
            "aliases": {
                "average": "mean",
                "spread": "sprd",
                "prob_matched": "pmmn",
                "local_prob_matched": "lpmm",
                "flash_flood": "ffri",
            },
            "descriptions": {
                "mean": "Simple ensemble mean",
                "sprd": "Ensemble spread",
                "pmmn": "Probability-matched mean (full domain)",
                "lpmm": "Localized probability-matched mean",
                "avrg": "Combination of pmmn and mean fields",
                "prob": "Probabilistic output (% of members meeting threshold)",
                "eas": "Ensemble Agreement Scale probabilistic output",
                "ffri": "Flash flood and recurrence interval exceedance (CONUS only)",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "ak", "hi", "pr"],
            "aliases": {
                "alaska": "ak",
                "hawaii": "hi",
                "puerto_rico": "pr",
                "puertorico": "pr",
            },
            "descriptions": {
                "conus": "Contiguous US",
                "ak": "Alaska",
                "hi": "Hawaii",
                "pr": "Puerto Rico",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "mean",
            "sprd",
            "pmmn",
            "lpmm",
            "avrg",
            "prob",
            "eas",
            "ffri",
            "average",
            "spread",
            "prob_matched",
            "local_prob_matched",
            "flash_flood",
        ]
        | None = None,
        domain: Literal[
            "conus", "ak", "hi", "pr", "alaska", "hawaii", "puerto_rico", "puertorico"
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, domain=domain, **common)

    FIRST_STEP = 1

    def _validate_params(self) -> None:
        if (
            self.params.get("product") == "ffri"
            and self.params.get("domain") != "conus"
        ):
            raise ValueError(
                f"The 'ffri' product is only available for domain='conus', "
                f"got domain='{self.params.get('domain')}'."
            )

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        operational = d >= _RRFS_IMPL_DATE
        # Unlike RRFS, the lead time has two digits.
        name = f"{self.params['product']}.f{self.step:02d}.{self.params['domain']}"
        return mirrors(
            f"refs.{d:%Y%m%d/%H}/ensprod/refs.t{d:%H}z.{name}.grib2",
            {
                "nomads": f"{NOMADS}/refs/{'prod' if operational else 'para'}",
                "aws": aws("noaa-rrfs-ops-pds" if operational else "noaa-rrfs-pds"),
                "google": google("rapid-refresh-forecast-system"),
                "azure": azure("noaarrfs", "rrfs"),
            },
        )
