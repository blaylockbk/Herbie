"""RTMA and URMA model templates for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class RTMA(HerbieModel):
    """
    Real-Time Mesoscale Analysis (RTMA).

    High-resolution hourly analysis of surface conditions over the US.

    Parameters
    ----------
    date : str or datetime
        Analysis valid datetime (UTC).
    product : {'anl', 'err', 'ges', 'pcp', 'rqi'}, default 'anl'
        Product type:

        ``'anl'``  2D variational analysis.
        ``'err'``  Analysis forecast error.
        ``'ges'``  First-guess (short forecast).
        ``'pcp'``  Precipitation field; only CONUS.
        ``'rqi'``  Radar quality index, for the precipitation; only CONUS.

        Aliases: ``analysis→anl``, ``error→err``, ``forecast→ges``,
        ``guess→ges``, ``precipitation→pcp``.
    domain : str, default 'conus'
        Analysis domain: ``'conus'``, ``'alaska'``, ``'hawaii'``, ``'guam'``
        or ``'puertorico'``.

    See Also
    --------
    RTMA_RU : The same for CONUS, every 15 minutes.
    URMA : The same, six hours later, with more observations.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/rtma/
    * https://registry.opendata.aws/noaa-rtma/
    """

    MODEL_NAME = "RTMA"
    MODEL_DESCRIPTION = "Real-Time Mesoscale Analysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis")
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/rtma/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/rtma.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-rtma/",
    }

    STEPS = [0]
    FIRST_RUN = datetime(2013, 3, 19)

    PARAMS = {
        "product": {
            "default": "anl",
            "valid": ["anl", "err", "ges", "pcp", "rqi"],
            "aliases": {
                "analysis": "anl",
                "error": "err",
                "forecast": "ges",
                "guess": "ges",
                "precipitation": "pcp",
            },
            "descriptions": {
                "anl": "2D variational analysis",
                "err": "Analysis forecast error",
                "ges": "First-guess (short forecast)",
                "pcp": "Precipitation field; only CONUS",
                "rqi": "Radar quality index, for the precipitation; only CONUS",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "alaska", "hawaii", "guam", "puertorico"],
            "descriptions": {
                "conus": "Continental US (2.5 km)",
                "alaska": "Alaska (3 km)",
                "hawaii": "Hawaii (2.5 km)",
                "guam": "Guam (2.5 km)",
                "puertorico": "Puerto Rico (1.25 km)",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "anl",
            "err",
            "ges",
            "pcp",
            "rqi",
            "analysis",
            "error",
            "forecast",
            "guess",
            "precipitation",
        ]
        | None = None,
        domain: Literal["conus", "alaska", "hawaii", "guam", "puertorico"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, domain=domain, **common)

    _PREFIX = {
        "conus": "rtma2p5",
        "alaska": "akrtma",
        "hawaii": "hirtma",
        "guam": "gurtma",
        "puertorico": "prrtma",
    }

    def _validate_params(self) -> None:
        product, domain = self.params["product"], self.params["domain"]
        if product in ("pcp", "rqi") and domain != "conus":
            raise ValueError(
                f"RTMA product={product!r} is not available for {domain!r}, "
                "only for domain='conus'."
            )

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        domain = self.params["domain"]
        prefix = self._PREFIX[domain]
        ending = {"conus": ".grb2_wexp", "alaska": "_3p0.grb2"}.get(domain, ".grb2")
        name = {
            "pcp": f"rtma2p5.{d:%Y%m%d%H}.pcp.184.grb2",
            "rqi": f"rqirtma.{d:%Y%m%d%H}.grb2",
        }.get(product, f"{prefix}.t{d:%H}z.2dvar{product}_ndfd{ending}")
        return mirrors(
            f"{prefix}.{d:%Y%m%d}/{name}",
            {
                "aws": aws("noaa-rtma-pds"),
                "nomads": f"{NOMADS}/rtma/prod",
            },
        )


class RTMA_RU(HerbieModel):
    """
    Rapidly updated Real-Time Mesoscale Analysis (RTMA-RU).

    Analysis of surface conditions over the CONUS every 15 minutes.

    Parameters
    ----------
    date : str or datetime
        Analysis valid datetime (UTC), on a quarter of an hour.
    product : {'anl', 'ges'}, default 'anl'
        Analysis, or the first guess it started from.

    Examples
    --------
    >>> H = RTMA_RU("2026-12-22 12:15")
    >>> RTMA_RU.latest()

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/rtma/
    * https://registry.opendata.aws/noaa-rtma/
    """

    MODEL_NAME = "RTMA_RU"
    MODEL_DESCRIPTION = "Real-Time Mesoscale Analysis every 15 minutes"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis")
    MODEL_WEBSITES = RTMA.MODEL_WEBSITES

    MINUTES = (0, 15, 30, 45)
    STEPS = [0]
    FIRST_RUN = datetime(2017, 12, 13)

    PARAMS = {
        "product": {
            "default": "anl",
            "valid": ["anl", "ges"],
            "aliases": {"analysis": "anl", "forecast": "ges", "guess": "ges"},
            "descriptions": {
                "anl": "2D variational analysis",
                "ges": "First guess (short forecast)",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["anl", "ges", "analysis", "forecast", "guess"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        return mirrors(
            f"rtma2p5_ru.{d:%Y%m%d}/rtma2p5_ru.t{d:%H%M}z.2dvar{product}_ndfd.grb2",
            {
                "aws": aws("noaa-rtma-pds"),
                "nomads": f"{NOMADS}/rtma/prod",
            },
        )


class RTMA_AK(HerbieModel):
    """Alaska Real-Time Mesoscale Analysis, the same as ``RTMA(domain="alaska")``."""

    MODEL_NAME = "RTMA_AK"
    MODEL_DESCRIPTION = "Alaska Real-Time Mesoscale Analysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis")
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/rtma/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/rtma.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-rtma/",
    }

    STEPS = [0]
    FIRST_RUN = datetime(2013, 3, 19)

    PARAMS = {
        "product": {
            "default": "anl",
            "valid": ["anl", "err", "ges"],
            "aliases": {"analysis": "anl", "error": "err", "forecast": "ges"},
            "descriptions": {
                "anl": "2D variational analysis",
                "err": "Analysis forecast error",
                "ges": "First guess (short forecast)",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["anl", "err", "ges", "analysis", "error", "forecast"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        return mirrors(
            f"akrtma.{d:%Y%m%d}/akrtma.t{d:%H}z.2dvar{product}_ndfd_3p0.grb2",
            {
                "aws": aws("noaa-rtma-pds"),
                "nomads": f"{NOMADS}/rtma/prod",
            },
        )


class URMA(HerbieModel):
    """
    CONUS Un-Restricted Mesoscale Analysis (URMA).

    Like RTMA but uses a longer data-assimilation window for improved
    accuracy.  Updated once per hour.

    Parameters
    ----------
    date : str or datetime
        Analysis valid datetime (UTC).
    product : str, default 'anl'
        ``'anl'``, ``'err'`` or ``'ges'``, as for RTMA. Also:

        ``'pcp_01h'``  1-hour precipitation; CONUS and Puerto Rico.
        ``'pcp_06h'``  6-hour precipitation at 00, 06, 12 and 18 UTC; not for
        Hawaii.
        ``'snow_06h'``  6-hour snowfall at 00, 06, 12 and 18 UTC, since
        19 July 2020; only CONUS.
        ``'snow_24h'``  24-hour snowfall at 12 UTC; only CONUS. Snowfall is made
        once a day at about 19 UTC, for the day before, and corrected for a week.
        ``'minRH'``  Minimum relative humidity (08 UTC run only).
        ``'maxRH'``  Maximum relative humidity (20 UTC run only).
    pcp_type : {'wexp', 'mask'}, default 'wexp'
        Precipitation on the expanded domain, or masked. Only used for
        ``'pcp_01h'`` and ``'pcp_06h'`` of CONUS.
    domain : {'conus', 'alaska', 'hawaii', 'puertorico'}, default 'conus'
        Analysis domain.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/rtma/
    * https://registry.opendata.aws/noaa-rtma/
    """

    MODEL_NAME = "URMA"
    MODEL_DESCRIPTION = "NOAA Un-Restricted Mesoscale Analysis"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Analysis")
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/rtma/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/rtma.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-rtma/",
    }

    STEPS = [0]
    FIRST_RUN = datetime(2014, 1, 28)

    PARAMS = {
        "domain": {
            "default": "conus",
            "valid": ["conus", "alaska", "hawaii", "puertorico"],
            "descriptions": {
                "conus": "Continental US (2.5-km)",
                "alaska": "Alaska (3.0-km)",
                "hawaii": "Hawaii (2.5-km)",
                "puertorico": "Puerto Rico",
            },
        },
        "product": {
            "default": "anl",
            "valid": [
                "anl",
                "err",
                "ges",
                "pcp_01h",
                "pcp_06h",
                "snow_06h",
                "snow_24h",
                "minRH",
                "maxRH",
            ],
            "aliases": {
                "analysis": "anl",
                "error": "err",
                "forecast": "ges",
                "guess": "ges",
            },
            "descriptions": {
                "anl": "2D variational analysis",
                "err": "Analysis forecast error",
                "ges": "First guess (short forecast)",
                "pcp_01h": "1-hour precipitation; CONUS and Puerto Rico",
                "pcp_06h": "6-hour precipitation, every 6 hours; not for Hawaii",
                "snow_06h": "6-hour snowfall, every 6 hours; only CONUS",
                "snow_24h": "24-hour snowfall, 12 UTC only; only CONUS",
                "minRH": "Minimum relative humidity; 08 UTC only",
                "maxRH": "Maximum relative humidity; 20 UTC only",
            },
        },
        "pcp_type": {
            "help": "Area with precipitation; only for pcp_01h and pcp_06h of CONUS",
            "default": "wexp",
            "valid": ["wexp", "mask"],
            "descriptions": {
                "wexp": "Expanded domain",
                "mask": "Masked",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "anl",
            "err",
            "ges",
            "pcp_01h",
            "pcp_06h",
            "snow_06h",
            "snow_24h",
            "minRH",
            "maxRH",
            "analysis",
            "error",
            "forecast",
            "guess",
        ]
        | None = None,
        domain: Literal["conus", "alaska", "hawaii", "puertorico"] | None = None,
        pcp_type: Literal["wexp", "mask"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, product=product, domain=domain, pcp_type=pcp_type, **common
        )

    _PREFIX = {
        "conus": "urma2p5",
        "alaska": "akurma",
        "hawaii": "hiurma",
        "puertorico": "prurma",
    }
    _SUFFIX = {
        "conus": "_ndfd.grb2_wexp",
        "alaska": "_ndfd_3p0.grb2",
        "hawaii": "_ndfd.grb2",
        "puertorico": "_ndfd.grb2",
    }

    def _validate_params(self) -> None:
        product, domain = self.params["product"], self.params["domain"]
        domains = {
            "pcp_01h": ("conus", "puertorico"),
            "pcp_06h": ("conus", "alaska", "puertorico"),
            "snow_06h": ("conus",),
            "snow_24h": ("conus",),
        }.get(product, (domain,))
        if domain not in domains:
            raise ValueError(
                f"URMA product={product!r} is not available for {domain!r}, "
                f"only for domain={' or '.join(map(repr, domains))}."
            )

    def _cycles(self) -> Sequence[int]:
        hours = {
            "minRH": [8],
            "maxRH": [20],
            "pcp_06h": range(0, 24, 6),
            "snow_06h": range(0, 24, 6),
            "snow_24h": [12],
        }
        return hours.get(self.params["product"], self.CYCLES)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        domain = self.params["domain"]
        prefix, suffix = self._PREFIX[domain], self._SUFFIX[domain]
        if product in ("anl", "err", "ges"):
            name = f"{prefix}.t{d:%H}z.2dvar{product}{suffix}"
        elif product in ("minRH", "maxRH"):
            name = f"{prefix}.t{d:%H}z.{product}{suffix}"
        elif product.startswith("snow"):
            prefix = "pcpurma"
            name = f"snowfall_wexp.{d:%Y%m%d%H}.{product.removeprefix('snow_')}.grb2"
        elif domain != "conus":
            area = {"alaska": "ak", "puertorico": "pr"}[domain]
            hours = product.removeprefix("pcp_")
            name = f"pcpurma_{area}.{d:%Y%m%d%H}.{hours}.grb2"
        else:
            name = f"{prefix}.{d:%Y%m%d%H}.{product}.{self.params['pcp_type']}.grb2"
        return mirrors(
            f"{prefix}.{d:%Y%m%d}/{name}",
            {
                "aws": aws("noaa-urma-pds"),
                "nomads": f"{NOMADS}/urma/prod",
            },
        )
