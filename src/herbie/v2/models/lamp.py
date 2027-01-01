"""Template of the Localized Aviation MOS Program for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class LAMP(HerbieModel):
    """
    Localized Aviation MOS Program (LAMP), on a grid.

    Statistical forecast of ceiling, visibility, wind, temperature, lightning
    and convection for the next day, at 2.5 km. It is updated every hour at half
    past, and every 15 minutes for ceiling and visibility.

    Parameters
    ----------
    date : str or datetime
        Run (UTC), at half past the hour: ``"2026-12-22 12:30"``. ``'subh'``
        also has runs at :00, :15 and :45.
    step : int, default 0
        Forecast lead time in hours (0–38 for ``'hourly'``, 0–6 for
        ``'subh'``). The other products have all hours in one file.
    product : str, default 'hourly'
        ``'hourly'``   Every element, one file per hour.
        ``'subh'``     Ceiling and visibility every 15 minutes.
        ``'fcsts'``    One variable at all hours.
        ``'hr00'``     One variable, conditions at the start.
        ``'ltg_prb'``  Chance of lightning; ``'ltg_pot'`` in four classes.
        ``'cnv_prb'``  Chance of convection; ``'cnv_pot'`` in four classes.
    domain : {'conus', 'alaska'}, default 'conus'
        Alaska only has ``'hourly'``.
    variable : str, default 't'
        Only for ``'fcsts'`` and ``'hr00'``, such as ``'cig'`` or ``'vis'``.
        ``'hr00'`` has no chances (``'cigp2'`` …).
    minute : {0, 15, 30, 45}, optional
        Only for ``'subh'``: minutes to add to the lead time. The first lead
        time is 15 minutes.

    Examples
    --------
    >>> H = LAMP("2026-12-22 12:30", step=6)
    >>> H = LAMP("2026-12-22 12:15", step=1, minute=45, product="subh")
    >>> H = LAMP.latest(product="fcsts", variable="cig")

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/lmp/
    * https://vlab.noaa.gov/web/mdl/lamp
    """

    MODEL_NAME = "LAMP"
    MODEL_DESCRIPTION = "Localized Aviation MOS Program"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/lmp/",
        "About LAMP": "https://vlab.noaa.gov/web/mdl/lamp",
    }

    MINUTES = (0, 15, 30, 45)

    PARAMS = {
        "product": {
            "default": "hourly",
            "valid": [
                "hourly",
                "subh",
                "fcsts",
                "hr00",
                "ltg_prb",
                "ltg_pot",
                "cnv_prb",
                "cnv_pot",
            ],
            "descriptions": {
                "hourly": "Every element, one file per hour",
                "subh": "Ceiling and visibility every 15 minutes, to 6 h",
                "fcsts": "One variable, all hours; continental US",
                "hr00": "One variable, conditions now; continental US",
                "ltg_prb": "Chance of lightning in each hour",
                "ltg_pot": "Lightning potential, in four classes",
                "cnv_prb": "Chance of convection in each hour",
                "cnv_pot": "Convection potential, in four classes",
            },
        },
        "domain": {
            "default": "conus",
            "valid": ["conus", "alaska"],
            "descriptions": {
                "conus": "Continental US, 2.5 km",
                "alaska": "Alaska, 3 km; only product hourly",
            },
        },
        "variable": {
            "help": "Only for products fcsts and hr00",
            "default": "t",
            "valid": [
                "t",
                "td",
                "wspd",
                "wdir",
                "wgst",
                "sky",
                "cig",
                "vis",
                "cigp2",
                "cigp3",
                "cigp5",
                "visp2",
                "visp4",
                "visp5",
            ],
            "descriptions": {
                "t": "Temperature",
                "td": "Dew point",
                "wspd": "Wind speed",
                "wdir": "Wind direction",
                "wgst": "Wind gust",
                "sky": "Sky cover",
                "cig": "Ceiling height",
                "vis": "Visibility",
                "cigp2": "Chance of a ceiling below 500 ft",
                "cigp3": "Chance of a ceiling below 1,000 ft",
                "cigp5": "Chance of a ceiling of 3,000 ft or less",
                "visp2": "Chance of visibility below 1 mile",
                "visp4": "Chance of visibility below 3 miles",
                "visp5": "Chance of visibility of 5 miles or less",
            },
        },
        "minute": {
            "help": "Minutes to add to the lead time, only for product subh",
            "default": None,
            "valid": [0, 15, 30, 45],
            "descriptions": {},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "hourly",
            "subh",
            "fcsts",
            "hr00",
            "ltg_prb",
            "ltg_pot",
            "cnv_prb",
            "cnv_pot",
        ]
        | None = None,
        domain: Literal["conus", "alaska"] | None = None,
        variable: Literal[
            "t",
            "td",
            "wspd",
            "wdir",
            "wgst",
            "sky",
            "cig",
            "vis",
            "cigp2",
            "cigp3",
            "cigp5",
            "visp2",
            "visp4",
            "visp5",
        ]
        | None = None,
        minute: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            product=product,
            domain=domain,
            variable=variable,
            minute=minute,
            **common,
        )

    def _validate_params(self) -> None:
        product, variable = self.params["product"], self.params["variable"]
        if self.params["domain"] == "alaska" and product != "hourly":
            raise ValueError(f"LAMP product={product!r} is not available for 'alaska'.")
        if product == "hr00" and variable.startswith(("cigp", "visp")):
            raise ValueError(
                f"LAMP variable={variable!r} is only available for product='fcsts'."
            )
        if product == "subh":
            first = 0 if self.step else 15
            self.params.setdefault("minute", first)
        elif self.params.pop("minute", None) is not None:
            raise ValueError("LAMP minute= is only for product='subh'.")

    @property
    def valid_date(self) -> datetime:
        """The time the forecast is for: the run plus the lead time."""
        return super().valid_date + timedelta(minutes=self.params.get("minute", 0))

    def _minutes(self) -> Sequence[int]:
        return self.MINUTES if self.params["product"] == "subh" else (30,)

    def _steps(self) -> Sequence[int] | None:
        return {"hourly": range(39), "subh": range(7)}.get(self.params["product"])

    def _build_sources(self) -> Mapping[str, Source]:
        d, step, product = self.date, self.step, self.params["product"]
        run = f"t{d:%H%M}z"
        if product.startswith(("ltg", "cnv")):
            return mirrors(
                f"lmp.{d:%Y%m%d}/lmp.{run}.1h_{product}.2p5km.grib2",
                {"nomads": f"{NOMADS}/lmp/prod"},
                index=[],
            )
        area = {"conus": "co", "alaska": "ak"}[self.params["domain"]]
        name = {
            "hourly": f"hourly.f{step:03d}.{area}",
            "subh": f"subh.f{step:02d}{self.params.get('minute', 0):02d}.co",
        }.get(product, f"{product}_{self.params['variable']}.g.co")
        return mirrors(
            f"glmp.{d:%Y%m%d}/glmp.{run}.{name}.grib2",
            {"nomads": f"{NOMADS}/glmp/prod"},
            index=[],
        )
