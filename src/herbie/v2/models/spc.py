"""Template of the Storm Prediction Center's guidance for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import timedelta
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class SPCPost(HerbieModel):
    """
    Calibrated thunder and severe weather guidance of the SPC.

    Chances of thunder, tornadoes, hail and damaging wind, made by the Storm
    Prediction Center from the ensembles GEFS and REFS.

    Parameters
    ----------
    date : str or datetime
        Run (UTC): 00, 06, 12 or 18 UTC, and 00 or 12 UTC for the products made
        from GEFS alone (``'gefsct'`` and ``'gefsmlp_…'``).
    step : int
        End of the period in hours, except for ``'refsct_full'``, where it is
        the start. Default: the first one of the product.
    product : str, default 'grefs_4hr'
        ``'grefs_4hr'``    Tornado, hail and wind in 4 hours.
        ``'grefs_day'``    Tornado, hail and wind until 12 UTC of the next day.
        ``'refsct_1hr'``   Thunder in 1 hour.
        ``'refsct_4hr'``   Thunder in 4 hours.
        ``'refsct_full'``  Thunder in 24 hours.
        ``'gefsct'``       Thunder in a day (12–12 UTC), to day 8.
        ``'gefsmlp_{severe,tor,hail,wind}_{std,sig}'``  Machine learning from
        GEFS: any severe weather for days 4–8, or one hazard for days 1–3;
        ``std`` for severe and ``sig`` for significant severe weather.
    lag : {0, 6}, default 0
        ``6`` for the file named after the ensemble run 6 hours earlier. Only for
        ``'grefs_4hr'`` and ``'grefs_day'``, and not for the 18 UTC run.

    References
    ----------
    * https://nomads.ncep.noaa.gov/pub/data/nccf/com/spc_post/prod/
    * https://www.spc.noaa.gov/exper/href/
    """

    MODEL_NAME = "SPCPost"
    MODEL_DESCRIPTION = "Thunder and severe weather guidance of the SPC"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "SPC ensemble viewer": "https://www.spc.noaa.gov/exper/href/",
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/spc_post/prod/",
    }

    CYCLES = range(0, 24, 6)

    PARAMS = {
        "product": {
            "default": "grefs_4hr",
            "valid": [
                "grefs_4hr",
                "grefs_day",
                "refsct_1hr",
                "refsct_4hr",
                "refsct_full",
                "gefsct",
                "gefsmlp_severe_std",
                "gefsmlp_severe_sig",
                "gefsmlp_tor_std",
                "gefsmlp_tor_sig",
                "gefsmlp_hail_std",
                "gefsmlp_hail_sig",
                "gefsmlp_wind_std",
                "gefsmlp_wind_sig",
            ],
            "descriptions": {
                "grefs_4hr": "Tornado, hail and wind in 4 hours, from GEFS and REFS",
                "grefs_day": "Tornado, hail and wind until 12 UTC of the next day, from GEFS and REFS",
                "refsct_1hr": "Thunder in 1 hour, from REFS",
                "refsct_4hr": "Thunder in 4 hours, from REFS",
                "refsct_full": "Thunder in the 24 hours after the lead time, from REFS",
                "gefsct": "Thunder in a day (12–12 UTC), from GEFS",
                "gefsmlp_severe_std": "Any severe weather in a day, machine learning, days 4–8",
                "gefsmlp_severe_sig": "The same, significant severe",
                "gefsmlp_tor_std": "Tornado in a day, machine learning, days 1–3",
                "gefsmlp_tor_sig": "The same, significant",
                "gefsmlp_hail_std": "Hail in a day, machine learning, days 1–3",
                "gefsmlp_hail_sig": "The same, significant",
                "gefsmlp_wind_std": "Wind in a day, machine learning, days 1–3",
                "gefsmlp_wind_sig": "The same, significant",
            },
        },
        "lag": {
            "help": "6 for the file named after the ensemble run 6 hours earlier; "
            "only for products grefs_4hr and grefs_day, not at 18 UTC",
            "default": 0,
            "valid": [0, 6],
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "grefs_4hr",
            "grefs_day",
            "refsct_1hr",
            "refsct_4hr",
            "refsct_full",
            "gefsct",
            "gefsmlp_severe_std",
            "gefsmlp_severe_sig",
            "gefsmlp_tor_std",
            "gefsmlp_tor_sig",
            "gefsmlp_hail_std",
            "gefsmlp_hail_sig",
            "gefsmlp_wind_std",
            "gefsmlp_wind_sig",
        ]
        | None = None,
        lag: int | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, lag=lag, **common)

    def _validate_params(self) -> None:
        product = self.params["product"]
        if self.params["lag"] and not product.startswith("grefs"):
            raise ValueError(
                f"SPCPost product={product!r} has no lag, only 'grefs_4hr' and "
                "'grefs_day'."
            )

    # Lead time of each day's file, and the hours it covers.
    _DAYS = {
        0: {36: 24, 60: 24},
        6: {30: 23, 54: 24},
        12: {24: 16, 48: 24},
        18: {18: 11, 42: 24},
    }

    def _cycles(self) -> Sequence[int]:
        if self.params["lag"]:
            return (0, 6, 12)
        return (0, 12) if self.params["product"].startswith("gefs") else self.CYCLES

    def _steps(self) -> Sequence[int]:
        product, noon = self.params["product"], self.date.hour == 12
        if product == "grefs_day":
            return [*self._DAYS.get(self.date.hour, self._DAYS[0])]
        if product == "gefsct":
            return range(24, 193, 24) if noon else range(36, 205, 24)
        if product.startswith("gefsmlp_severe"):
            return range(72, 193, 24) if noon else range(84, 205, 24)
        if product.startswith("gefsmlp"):
            return range(48, 73, 24) if noon else range(36, 85, 24)
        return {"refsct_1hr": range(1, 61), "refsct_full": range(60)}.get(
            product, range(4, 61)
        )

    def _build_sources(self) -> Mapping[str, Source]:
        d, step, product = self.date, self.step, self.params["product"]
        folder = "gefs_mlp" if "mlp" in product else product.partition("_")[0]
        if folder == "grefs":
            hours, lag = 4, self.params["lag"]
            if product == "grefs_day":
                hours = self._DAYS.get(d.hour, {}).get(step, 24)
                if lag and (d.hour, step) == (12, 24):
                    hours = 20
            product = f"grefs_{d - timedelta(hours=lag):%H}.{hours}hr"
        name = f"spc_post.t{d:%H}z.{product}.f{step:03d}.grib2"
        return mirrors(
            f"spc_post.{d:%Y%m%d}/{folder}/{name}",
            {"nomads": f"{NOMADS}/spc_post/prod"},
            index=[],
        )
