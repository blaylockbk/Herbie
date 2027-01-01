"""Template of NOAA's global ocean model for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class RTOFS(HerbieModel):
    """
    Real-Time Ocean Forecast System (RTOFS), the regional GRIB files.

    Temperature, salinity, currents and height of the sea surface at 1/12°.
    The global fields and those below the surface are only published as
    NetCDF, which Herbie does not read.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC); only 00 UTC.
    step : int, default 24
        Last hour in the file: ``24``, ``48`` or ``72`` for 24 hourly fields,
        or ``144`` for every third hour after 72.
    region : str, default 'west_atl'
        Area, such as ``'west_conus'`` or ``'gulf_alaska'``.
    product : {'forecast', 'nowcast'}, default 'forecast'
        ``'nowcast'`` has the day before the run, and only ``step=24``.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/rtofs/
    * https://registry.opendata.aws/noaa-rtofs/
    """

    MODEL_NAME = "RTOFS"
    MODEL_DESCRIPTION = "Real-Time Ocean Forecast System, surface by region"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/rtofs/",
        "AWS Open Data (NetCDF)": "https://registry.opendata.aws/noaa-rtofs/",
    }

    CYCLES = (0,)
    FIRST_STEP = 24

    PARAMS = {
        "region": {
            "default": "west_atl",
            "valid": [
                "west_atl",
                "west_conus",
                "trop_paci_lowres",
                "honolulu",
                "guam",
                "samoa",
                "gulf_alaska",
                "alaska",
                "bering",
                "arctic",
                "hudson_baffin",
            ],
            "descriptions": {
                "west_atl": "Western Atlantic",
                "west_conus": "US West Coast",
                "trop_paci_lowres": "Tropical Pacific, coarser",
                "honolulu": "Hawaii",
                "guam": "Guam",
                "samoa": "Samoa",
                "gulf_alaska": "Gulf of Alaska",
                "alaska": "Alaska",
                "bering": "Bering Sea",
                "arctic": "Arctic",
                "hudson_baffin": "Hudson Bay and Baffin Bay",
            },
        },
        "product": {
            "default": "forecast",
            "valid": ["forecast", "nowcast"],
            "descriptions": {
                "forecast": "Forecast",
                "nowcast": "The day before the run",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        region: Literal[
            "west_atl",
            "west_conus",
            "trop_paci_lowres",
            "honolulu",
            "guam",
            "samoa",
            "gulf_alaska",
            "alaska",
            "bering",
            "arctic",
            "hudson_baffin",
        ]
        | None = None,
        product: Literal["forecast", "nowcast"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, region=region, product=product, **common)

    def _steps(self) -> Sequence[int]:
        return [24] if self.params["product"] == "nowcast" else [24, 48, 72, 144]

    def _build_sources(self) -> Mapping[str, Source]:
        d, letter = self.date, self.params["product"][0]
        time = f"{letter}{self.step:03d}"
        return mirrors(
            f"rtofs.{d:%Y%m%d}/rtofs_glo.t{d:%H}z.{time}_{self.params['region']}_std.grb2",
            {"nomads": f"{NOMADS}/rtofs/prod"},
            index=[],
        )
