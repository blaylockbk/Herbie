"""Template of the National Digital Forecast Database for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, Unpack, get_args

from herbie.v2._errors import DataNotFoundError
from herbie.v2._hosts import aws, mirrors
from herbie.v2._listing import ListedModel, Listing, list_bucket
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike

if TYPE_CHECKING:
    from typing import Self

BUCKET = aws("noaa-ndfd-pds")

Product = Literal[
    "temp",
    "maxt",
    "mint",
    "apt",
    "td",
    "rhm",
    "maxrh",
    "minrh",
    "wbgt",
    "heatrisk",
    "wspd",
    "wdir",
    "wgust",
    "sky",
    "wx",
    "wwa",
    "pop12",
    "qpf",
    "ppi",
    "snow",
    "iceaccum",
    "snowratio",
    "snowlevel",
    "snow24e10",
    "snow24e90",
    "snow48e10",
    "snow48e90",
    "snow72e10",
    "snow72e90",
    "p24less0025",
    "waveh",
    "cig",
    "vis",
    "llwshgt",
    "llwsspd",
    "llwsdir",
    "fret",
    "fretdep",
    "frettot",
    "conhazo",
    "ptornado",
    "phail",
    "ptstmwinds",
    "pxtornado",
    "pxhail",
    "pxtstmwinds",
    "ptotsvrtstm",
    "ptotxsvrtstm",
    "critfireo",
    "dryfireo",
    "tcwspdabv34i",
    "tcwspdabv34c",
    "tcwspdabv50i",
    "tcwspdabv50c",
    "tcwspdabv64i",
    "tcwspdabv64c",
    "tcwt",
    "tcsst",
    "tcfrt",
    "tctt",
    "tmpabv14d",
    "tmpblw14d",
    "prcpabv14d",
    "prcpblw14d",
    "tmpabv30d",
    "tmpblw30d",
    "prcpabv30d",
    "prcpblw30d",
    "tmpabv90d",
    "tmpblw90d",
    "prcpabv90d",
    "prcpblw90d",
]


class _Element(NamedTuple):
    code: str
    """First two letters of the file name."""
    centre: str
    """Who issues it."""
    areas: str
    """Letters of the areas it is made for."""
    periods: str
    """8: days 1–3, 7: days 4–7, 6: days 8–14, 5: next month, 4: next seasons."""
    coarse: str
    """Areas that also have a coarser grid."""
    text: str


_ELEMENTS = {
    "temp": _Element("YE", "KWBN", "URSTA", "87", "UR", "Temperature"),
    "maxt": _Element("YG", "KWBN", "URSTA", "87", "UR", "Maximum temperature by day"),
    "mint": _Element("YH", "KWBN", "URSTA", "87", "UR", "Minimum temperature by night"),
    "apt": _Element(
        "YT",
        "KWBN",
        "URSTA",
        "87",
        "UR",
        "Apparent temperature: wind chill or heat index",
    ),
    "td": _Element("YF", "KWBN", "URSTA", "87", "UR", "Dew point"),
    "rhm": _Element("YR", "KWBN", "URSTA", "87", "UR", "Relative humidity"),
    "maxrh": _Element("ZQ", "KWBN", "URSTA", "87", "UR", "Maximum relative humidity"),
    "minrh": _Element("ZR", "KWBN", "URSTA", "87", "UR", "Minimum relative humidity"),
    "wbgt": _Element("ZG", "KWBN", "USTA", "87", "", "Wet bulb globe temperature"),
    "heatrisk": _Element("ZA", "KWBN", "U", "87", "", "HeatRisk, 0 to 4"),
    "wspd": _Element("YC", "KWBN", "URSTAY", "87", "UR", "Wind speed"),
    "wdir": _Element("YB", "KWBN", "URSTAY", "87", "UR", "Wind direction"),
    "wgust": _Element("YW", "KWBN", "URSTAY", "87", "UR", "Wind gust"),
    "sky": _Element("YA", "KWBN", "URSTA", "87", "UR", "Sky cover"),
    "wx": _Element(
        "YJ", "KWBN", "URSTA", "87", "UR", "Weather, as numbers for texts in the file"
    ),
    "wwa": _Element(
        "ZB",
        "KWBN",
        "URSTAY",
        "87",
        "UR",
        "Watches, warnings and advisories, as numbers for texts in the file",
    ),
    "pop12": _Element(
        "YD", "KWBN", "URSTA", "87", "UR", "Probability of precipitation in 12 hours"
    ),
    "qpf": _Element("YI", "KWBN", "URSA", "8", "UR", "Precipitation amount in 6 hours"),
    "ppi": _Element(
        "ZP", "KWBN", "U", "8", "", "Probability of precipitation in 1 hour"
    ),
    "snow": _Element("YS", "KWBN", "URS", "8", "UR", "Snowfall in 6 hours"),
    "iceaccum": _Element("YZ", "KWBN", "U", "8", "U", "Ice accumulation in 6 hours"),
    "snowratio": _Element("ZX", "KWBN", "URS", "8", "", "Snow to liquid ratio"),
    "snowlevel": _Element("YO", "KWBN", "U", "8", "", "Height of the snow level"),
    "snow24e10": _Element(
        "YP", "KWBN", "U", "8", "", "Snowfall in 24 hours, 10th percentile"
    ),
    "snow24e90": _Element(
        "YQ", "KWBN", "U", "8", "", "Snowfall in 24 hours, 90th percentile"
    ),
    "snow48e10": _Element(
        "YX", "KWBN", "U", "8", "", "Snowfall in 48 hours, 10th percentile"
    ),
    "snow48e90": _Element(
        "YY", "KWBN", "U", "8", "", "Snowfall in 48 hours, 90th percentile"
    ),
    "snow72e10": _Element(
        "ZJ", "KWBN", "U", "8", "", "Snowfall in 72 hours, 10th percentile"
    ),
    "snow72e90": _Element(
        "ZK", "KWBN", "U", "8", "", "Snowfall in 72 hours, 90th percentile"
    ),
    "p24less0025": _Element(
        "RH",
        "KWNH",
        "U",
        "7",
        "",
        "Probability of more than 6 mm of snow and sleet, as water, in 24 hours",
    ),
    "waveh": _Element("YK", "KWBN", "URSTAY", "87", "UR", "Significant wave height"),
    "cig": _Element("YM", "KWBN", "UA", "8", "", "Cloud ceiling"),
    "vis": _Element("YN", "KWBN", "UA", "8", "", "Visibility"),
    "llwshgt": _Element("ZT", "KWBN", "UA", "8", "", "Low-level wind shear, height"),
    "llwsspd": _Element("ZV", "KWBN", "UA", "8", "", "Low-level wind shear, speed"),
    "llwsdir": _Element("ZU", "KWBN", "UA", "8", "", "Low-level wind shear, direction"),
    "fret": _Element(
        "ZE", "KWBN", "U", "87", "", "Reference evapotranspiration by day"
    ),
    "fretdep": _Element(
        "ZL",
        "KWBN",
        "U",
        "87",
        "",
        "Reference evapotranspiration, difference from normal",
    ),
    "frettot": _Element(
        "ZZ", "KWBN", "U", "7", "", "Reference evapotranspiration, total of 7 days"
    ),
    "conhazo": _Element(
        "LM", "KWNS", "U", "8", "U", "Severe thunderstorm outlook category"
    ),
    "ptornado": _Element("LE", "KWNS", "U", "8", "U", "Probability of a tornado"),
    "phail": _Element("LF", "KWNS", "U", "8", "U", "Probability of hail of 1 inch"),
    "ptstmwinds": _Element(
        "LG", "KWNS", "U", "8", "U", "Probability of damaging thunderstorm winds"
    ),
    "pxtornado": _Element(
        "LH", "KWNS", "U", "8", "U", "Probability of a strong tornado"
    ),
    "pxhail": _Element("LI", "KWNS", "U", "8", "U", "Probability of hail of 2 inches"),
    "pxtstmwinds": _Element(
        "LJ", "KWNS", "U", "8", "U", "Probability of extreme thunderstorm winds"
    ),
    "ptotsvrtstm": _Element(
        "LK", "KWNS", "U", "87", "U", "Probability of any severe thunderstorm"
    ),
    "ptotxsvrtstm": _Element(
        "LL", "KWNS", "U", "8", "U", "Probability of any extreme thunderstorm"
    ),
    "critfireo": _Element(
        "LN", "KWNS", "U", "87", "U", "Probability of critical fire weather"
    ),
    "dryfireo": _Element(
        "LO", "KWNS", "U", "87", "U", "Probability of dry thunderstorms"
    ),
    "tcwspdabv34i": _Element(
        "LA", "KNHC", "UVX", "87", "U", "Probability of 34 kt winds in each period"
    ),
    "tcwspdabv34c": _Element(
        "LB", "KNHC", "UVX", "87", "U", "Probability of 34 kt winds from now on"
    ),
    "tcwspdabv50i": _Element(
        "LC", "KNHC", "UVX", "87", "U", "Probability of 50 kt winds in each period"
    ),
    "tcwspdabv50c": _Element(
        "LD", "KNHC", "UVX", "87", "U", "Probability of 50 kt winds from now on"
    ),
    "tcwspdabv64i": _Element(
        "LE", "KNHC", "UVX", "87", "U", "Probability of 64 kt winds in each period"
    ),
    "tcwspdabv64c": _Element(
        "LF", "KNHC", "UVX", "87", "U", "Probability of 64 kt winds from now on"
    ),
    "tcwt": _Element("ZW", "KWBN", "USA", "8", "", "Hurricane threat: wind"),
    "tcsst": _Element("ZS", "KWBN", "USA", "8", "", "Hurricane threat: storm surge"),
    "tcfrt": _Element("ZF", "KWBN", "USA", "8", "", "Hurricane threat: flooding rain"),
    "tctt": _Element("ZY", "KWBN", "USA", "8", "", "Hurricane threat: tornadoes"),
    "tmpabv14d": _Element(
        "ZX", "KWNC", "UR", "6", "UR", "Probability of warmer than normal, days 8 to 14"
    ),
    "tmpblw14d": _Element(
        "YX", "KWNC", "UR", "6", "UR", "Probability of colder than normal, days 8 to 14"
    ),
    "prcpabv14d": _Element(
        "ZY", "KWNC", "UR", "6", "UR", "Probability of wetter than normal, days 8 to 14"
    ),
    "prcpblw14d": _Element(
        "YY", "KWNC", "UR", "6", "UR", "Probability of drier than normal, days 8 to 14"
    ),
    "tmpabv30d": _Element(
        "ZX", "KWNC", "UR", "5", "UR", "Probability of warmer than normal, next month"
    ),
    "tmpblw30d": _Element(
        "YX", "KWNC", "UR", "5", "UR", "Probability of colder than normal, next month"
    ),
    "prcpabv30d": _Element(
        "ZY", "KWNC", "UR", "5", "UR", "Probability of wetter than normal, next month"
    ),
    "prcpblw30d": _Element(
        "YY", "KWNC", "UR", "5", "UR", "Probability of drier than normal, next month"
    ),
    "tmpabv90d": _Element(
        "ZX", "KWNC", "UR", "4", "UR", "Probability of warmer than normal, next seasons"
    ),
    "tmpblw90d": _Element(
        "YX", "KWNC", "UR", "4", "UR", "Probability of colder than normal, next seasons"
    ),
    "prcpabv90d": _Element(
        "ZY", "KWNC", "UR", "4", "UR", "Probability of wetter than normal, next seasons"
    ),
    "prcpblw90d": _Element(
        "YY", "KWNC", "UR", "4", "UR", "Probability of drier than normal, next seasons"
    ),
}

_AREAS = {
    "conus": "U",
    "alaska": "R",
    "hawaii": "S",
    "guam": "T",
    "puertorico": "A",
    "oceanic": "Y",
    "atlantic": "V",
    "pacific": "X",
}
_PERIODS = {"1-3": "8", "4-7": "7"}


class NDFD(ListedModel):
    """
    National Digital Forecast Database (NDFD): the official forecast of the NWS.

    What the forecasters of the National Weather Service expect, on a grid of
    2.5 km for the continental US, with the outlooks of the Storm Prediction
    Center, the National Hurricane Center and the Climate Prediction Center.

    Forecasts are issued when they are ready, usually every hour at about :46.
    Herbie uses the newest one that was issued up to ``date``. ``H.file_time``
    tells when that was.

    Parameters
    ----------
    date : str or datetime
        The newest forecast issued up to this time (UTC). Its lead times count
        from the next full hour.
    product : str, default 'temp'
        The element, one per file. See
        ``NDFD.PARAMS["product"]["descriptions"]`` for all of them:

        ``'temp'``          Temperature; also ``'maxt'``, ``'mint'``, ``'apt'``.
        ``'td'``            Dew point; ``'rhm'`` is relative humidity.
        ``'wspd'``          Wind speed; also ``'wdir'`` and ``'wgust'``.
        ``'pop12'``         Probability of precipitation in 12 hours.
        ``'qpf'``           Precipitation amount; ``'snow'`` is snowfall.
        ``'wwa'``           Watches, warnings and advisories.
        ``'conhazo'``       Severe thunderstorm outlook.
        ``'tcwspdabv34c'``  Probability of 34 kt winds in tropical cyclones.
        ``'tmpabv14d'``     Probability of a warm second week.
    domain : str, default 'conus'
        ``'conus'``, ``'alaska'``, ``'hawaii'``, ``'guam'`` or ``'puertorico'``;
        ``'oceanic'`` for wind and waves on the North Pacific; ``'atlantic'``
        and ``'pacific'`` for winds in tropical cyclones.
    period : {'1-3', '4-7'}, optional
        Days of the forecast. Default: the first ones that the element has. The
        second part is issued five times a day.
    grid : {'fine', 'coarse'}, default 'fine'
        2.5 or 5 km for the continental US, 3 or 6 km for Alaska.

    Notes
    -----
    A file has all lead times of its period. Choose some with a search, for
    example ``H.xarray(pl.col("forecast_time") <= timedelta(hours=12))``, or
    afterwards with ``ds.sel(step=...)``.

    The numbers of ``'wx'`` and ``'wwa'`` stand for texts, which are different in
    each file. Herbie does not read these texts.

    Examples
    --------
    >>> H = NDFD("2026-12-20 12:00")
    >>> H = NDFD("2026-12-20 12:00", product="maxt", period="4-7")
    >>> H = NDFD.latest(product="wspd", domain="alaska")

    References
    ----------
    * https://vlab.noaa.gov/web/mdl/ndfd
    * https://registry.opendata.aws/noaa-ndfd/
    """

    MODEL_NAME = "NDFD"
    MODEL_DESCRIPTION = "National Digital Forecast Database"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "About NDFD": "https://vlab.noaa.gov/web/mdl/ndfd",
        "Data on AWS": "https://registry.opendata.aws/noaa-ndfd/",
        "Graphical forecasts": "https://digital.weather.gov/",
    }

    TIME_FORMAT = "%Y%m%d%H%M"
    FIRST_RUN = datetime(2020, 4, 16)

    PARAMS = {
        "product": {
            "default": "temp",
            "valid": list(get_args(Product)),
            "descriptions": {name: item.text for name, item in _ELEMENTS.items()},
        },
        "domain": {
            "default": "conus",
            "valid": list(_AREAS),
            "descriptions": {
                "conus": "Continental US",
                "alaska": "Alaska",
                "hawaii": "Hawaii",
                "guam": "Guam",
                "puertorico": "Puerto Rico and the Virgin Islands",
                "oceanic": "North Pacific, 10 km; wind, waves and warnings",
                "atlantic": "Atlantic; only winds in tropical cyclones",
                "pacific": "Eastern Pacific; only winds in tropical cyclones",
            },
        },
        "period": {
            "help": "Days of the forecast; the first ones if not given",
            "default": None,
            "valid": ["1-3", "4-7"],
            "descriptions": {
                "1-3": "The next three days",
                "4-7": "The days after that, issued five times a day",
            },
        },
        "grid": {
            "default": "fine",
            "valid": ["fine", "coarse"],
            "descriptions": {
                "fine": "The best there is",
                "coarse": "5 km for the continental US, 6 km for Alaska",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Product | None = None,
        domain: Literal[
            "conus",
            "alaska",
            "hawaii",
            "guam",
            "puertorico",
            "oceanic",
            "atlantic",
            "pacific",
        ]
        | None = None,
        period: Literal["1-3", "4-7"] | None = None,
        grid: Literal["fine", "coarse"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date,
            step,
            product=product,
            domain=domain,
            period=period,
            grid=grid,
            **common,
        )
        if self.step:
            raise ValueError(
                "A file of NDFD has all lead times, so step is not possible. Select "
                "lead times with a search or with ds.sel(step=...)."
            )
        # wgrib2 may not know the names of these variables.
        self.index_fallback_method = "eccodes"

    @property
    def _element(self) -> _Element:
        return _ELEMENTS[self.params["product"]]

    def _validate_params(self) -> None:
        periods = self._element.periods
        if "period" not in self.params and periods[0] in _PERIODS.values():
            self.params["period"] = "1-3" if periods[0] == "8" else "4-7"

    @property
    def run_times(self) -> str:
        """When forecasts are issued, in words."""
        digit = self._digits[1]
        if digit in "54":
            return "about once a month"
        if digit == "6":
            return "every day at about 21:33 and 23:33 UTC"
        if self._element.centre != "KWBN":
            return "a few times a day"
        if digit == "7" and self.params["product"] != "wwa":
            return "at about 05:34, 11:33, 17:33, 21:33 and 23:33 UTC"
        return "every hour at about :46"

    def _minutes(self) -> Sequence[int]:
        return range(60)

    @property
    def _digits(self) -> str:
        """The two numbers in the file name, for the grid and the period."""
        first = "8" if self.params["grid"] == "coarse" else "9"
        return first + _PERIODS.get(
            self.params.get("period", ""), self._element.periods[0]
        )

    @property
    def _code(self) -> str:
        return f"{self._element.code}{_AREAS[self.params['domain']]}Z{self._digits}"

    def _build_sources(self) -> Mapping[str, Source]:
        name = (
            self.file_name
            or f"{self._code}_{self._element.centre}_{self.date:%Y%m%d%H%M}"
        )
        day = self.file_time or self.date
        return mirrors(
            f"wmo/{self.params['product']}/{day:%Y/%m/%d}/{name}",
            {"aws": BUCKET},
            index=[],
        )

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        name, domain, item = (
            self.params["product"],
            self.params["domain"],
            self._element,
        )
        if _AREAS[domain] not in item.areas:
            areas = [area for area, letter in _AREAS.items() if letter in item.areas]
            reasons.append(f"{name} is only made for {', '.join(areas)}.")
        elif self._digits[1] not in item.periods:
            reasons.append(f"{name} is not made for days {self.params['period']}.")
        elif self._digits[0] == "8" and _AREAS[domain] not in item.coarse:
            reasons.append(f"{name} has no coarse grid for {domain}.")
        elif (name, self._digits[1]) == ("wgust", "7") and self._code[2:] != "UZ97":
            reasons.append(
                "wgust for days 4-7 is only made for domain='conus' with grid='fine'."
            )
        return reasons

    # ── Finding the forecast ───────────────────────────────────────────────

    def _name_pattern(self) -> str:
        code = self._code
        if self.params["domain"] == "puertorico":
            # The same grid. Since 2022, the files with an 8 have every hour.
            code = f"{code[:4]}[89]{code[5:]}"
        return rf"{code}_[A-Z]{{4}}_(\d{{12}})"

    def _list(self, source: str, span: timedelta | None = None) -> Listing:
        product = self.params["product"]
        if self._digits[1] in "54":
            # Few files, so a whole month can be listed at a time.
            first = self.date.replace(day=1)
            folders = [f"{first:%Y/%m}/", f"{first - timedelta(days=1):%Y/%m}/"]
        else:
            days = [self.date - timedelta(days=back) for back in range(3)]
            folders = [f"{day:%Y/%m/%d}/{self._code[:4]}" for day in days]
        for folder in folders:
            files = list_bucket(BUCKET, f"wmo/{product}/{folder}")
            names = {name.rpartition("/")[2]: size for name, size in files.items()}
            if self._choose(self._times(names)):
                return names
        return {}

    def _choose(self, times: Mapping[str, datetime]) -> str | None:
        before = {name: time for name, time in times.items() if time <= self.date}
        # Of two issued together, the one with a lead time for every hour.
        return max(
            before, key=lambda name: (before[name], name[4] == "8"), default=None
        )

    @classmethod
    def latest(
        cls,
        step: StepLike = None,
        *,
        look_back: str | timedelta = "2 days",
        **options: Any,
    ) -> Self:
        """
        Return the newest forecast.

        Parameters
        ----------
        step, look_back
            Not used; the outlooks for months are issued once a month.
        **options
            Passed to the model, for example ``product=`` or ``domain=``.
        """
        now = datetime.now(UTC).replace(tzinfo=None, second=0, microsecond=0)
        newest = cls(now, step, **options)
        if not newest:
            reasons = " ".join(newest._reasons())
            raise DataNotFoundError(f"No forecast was found for {newest!r}. {reasons}")
        assert newest.file_time is not None
        newest.date = newest.file_time
        return newest
