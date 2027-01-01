"""NAM model template for Herbie v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, mirrors
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike


class NAM(HerbieModel):
    """
    NOAA North America Mesoscale (NAM) model.

    Multiple domains and resolutions available.  Initialized four times
    daily (00, 06, 12, 18 UTC) with forecasts to 84 h, or 60 h for the nests.
    It ended on 2026-11-03; RRFS replaces it.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–84, or 0–60 for the nests).
    product : str, default 'conusnest.hiresf'
        Output domain and type.  Key options (``herbie list nam`` lists all):

        ``'conusnest.hiresf'``    CONUS 5-km.
        ``'firewxnest.hiresf'``   Fire Weather 1.33-km.
        ``'alaskanest.hiresf'``   Alaska 6-km.
        ``'awphys'``              CONUS 12-km (pressure levels).
        ``'awip12'``              CONUS 12-km (surface fields).
        ``'awip32'``              North America 32-km.

    References
    ----------
    * https://www.nco.ncep.noaa.gov/pmb/products/nam/
    """

    MODEL_NAME = "NAM"
    MODEL_DESCRIPTION = "NOAA North America Mesoscale Model"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "NCEP products": "https://www.nco.ncep.noaa.gov/pmb/products/nam/",
        "NCEP model page": "https://www.emc.ncep.noaa.gov/emc/pages/numerical_forecast_systems/nam.php",
        "AWS Open Data": "https://registry.opendata.aws/noaa-nam/",
        "NCEI": "https://www.ncei.noaa.gov/products/weather-climate-models/north-american-mesoscale",
    }

    CYCLES = range(0, 24, 6)
    FIRST_RUN = datetime(2021, 9, 16)
    LAST_RUN = datetime(2026, 11, 3, 18)
    REPLACED_BY = "RRFS"

    PARAMS = {
        "product": {
            "default": "conusnest.hiresf",
            "valid": [
                "conusnest.hiresf",
                "firewxnest.hiresf",
                "alaskanest.hiresf",
                "hawaiinest.hiresf",
                "priconest.hiresf",
                "awphys",
                "awip12",
                "awip20",
                "awip3d",
                "awp211",
                "awip32",
                "awak3d",
                "awp242",
                "awipak",
                "awiphi",
                "afwahi",
                "afwaca",
                "grbgrd",
                "bgrdsf",
                "bgrd3d",
                "goes218",
                "goes221",
                "goes243",
            ],
            "descriptions": {
                "conusnest.hiresf": "CONUS nest, 5 km (grid 227)",
                "firewxnest.hiresf": "Fire weather nest, 1.33 km over CONUS or 1.5 km over Alaska",
                "alaskanest.hiresf": "Alaska nest, 6 km",
                "hawaiinest.hiresf": "Hawaii nest, 3 km",
                "priconest.hiresf": "Puerto Rico nest, 3 km",
                "awphys": "CONUS 12 km (grid 218); pressure levels and some surface fields",
                "awip12": "CONUS 12 km (grid 218); surface fields",
                "awip20": "CONUS 20 km (grid 215)",
                "awip3d": "CONUS 40 km (grid 212)",
                "awp211": "CONUS 81 km (grid 211)",
                "awip32": "North America 32 km (grid 221)",
                "awak3d": "Alaska 11.25 km (grid 242); pressure levels",
                "awp242": "Alaska 11.25 km (grid 242); surface fields",
                "awipak": "Alaska 45 km (grid 216)",
                "awiphi": "Eastern North Pacific 40 km (grid 243)",
                "afwahi": "North Pacific 12 km (grid 182)",
                "afwaca": "Central America and Caribbean 12 km (grid 181)",
                "grbgrd": "Northern Hemisphere, polar stereographic (grid 104)",
                "bgrdsf": "Native 12 km grid of the model; surface fields",
                "bgrd3d": "Native 12 km grid of the model on 60 hybrid levels; steps 0 and 6",
                "goes218": "Simulated GOES brightness temperature, CONUS 12 km",
                "goes221": "Simulated GOES brightness temperature, North America 32 km",
                "goes243": "Simulated GOES brightness temperature, Eastern North Pacific 40 km",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal[
            "conusnest.hiresf",
            "firewxnest.hiresf",
            "alaskanest.hiresf",
            "hawaiinest.hiresf",
            "priconest.hiresf",
            "awphys",
            "awip12",
            "awip20",
            "awip3d",
            "awp211",
            "awip32",
            "awak3d",
            "awp242",
            "awipak",
            "awiphi",
            "afwahi",
            "afwaca",
            "grbgrd",
            "bgrdsf",
            "bgrd3d",
            "goes218",
            "goes221",
            "goes243",
        ]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _steps(self) -> Sequence[int]:
        product = self.params["product"]
        if product == "firewxnest.hiresf":
            return range(37)
        if product.endswith("nest.hiresf"):
            return range(61)
        if product == "bgrd3d":
            return [0, 6]
        if product == "awp211":
            return range(0, 85, 6)
        hourly = ("awphys", "awip12", "awip3d", "awip32", "grbgrd", "goes")
        if product.startswith(hourly):
            return [*range(37), *range(39, 85, 3)]
        return range(0, 85, 3)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        return mirrors(
            f"nam.{d:%Y%m%d}/nam.t{d:%H}z.{product}{self.step:02d}.tm00.grib2",
            {
                "aws": aws("noaa-nam-pds"),
                "nomads": f"{NOMADS}/nam/prod",
            },
        )
