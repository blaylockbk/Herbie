"""
Canadian Meteorological Service (MSC) model templates for Herbie v2.

These models publish one GRIB2 message per file in a web directory,
so inventory is built from directory listings rather than index files.

Models
------
HRDPS  High Resolution Deterministic Prediction System  (2.5-km)
RDPS   Regional Deterministic Prediction System         (10-km)
GDPS   Global Deterministic Prediction System           (15-km)

Data: https://dd.weather.gc.ca/
License: https://eccc-msc.github.io/open-data/en/
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Literal, Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._sources import DirectorySource, Source
from herbie.v2._typing import Common, DateLike, StepLike


def _parse_msc_filename(fname: str) -> dict:
    """
    Extract metadata from an MSC GRIB2 filename.

    Example::
        20240615T00Z_MSC_HRDPS_TMP_AGL-2m_RLatLon0.0225_PT006H.grib2
    """
    meta: dict = {}
    # Step / forecast hour
    m = re.search(r"_PT(\d+)H", fname)
    if m:
        meta["step"] = int(m.group(1))
    # Resolution
    m = re.search(r"_R?LatLon([.\d]+)_", fname)
    if m:
        meta["resolution"] = m.group(1)
    return meta


def _datamart(model: HerbieModel, folder: str, grid: str) -> dict[str, Source]:
    """Return the folder of a run and step, with one file for each field."""
    d, step = model.date, f"{model.step:03d}"
    start = f"{d:%Y%m%dT%HZ}_MSC_{model.MODEL_NAME}_"
    # The variable ends at the first "_". The level can contain another one.
    pattern = (
        rf"(?P<filename>{re.escape(start)}"
        rf"(?P<variable>[\w.\-]+?)_(?P<level>[\w.\-]+)_"
        rf"{re.escape(grid)}_PT{step}H\.grib2)"
    )
    return {
        "msc": DirectorySource(
            url=f"https://dd.weather.gc.ca/{d:%Y%m%d}/WXO-DD/{folder}/{d:%H}/{step}/",
            file_pattern=pattern,
            parse_metadata=_parse_msc_filename,
        )
    }


class HRDPS(HerbieModel):
    """
    Canadian High Resolution Deterministic Prediction System (HRDPS).

    2.5-km deterministic model over Canada and the northern US.
    Data available for the last 30 days from the MSC Datamart.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–48).
    product : {'continental'}, default 'continental'
        Domain. The separate northern domain is no longer published.

    Notes
    -----
    Unlike NOAA models, each GRIB2 file contains a single variable/level
    combination.  ``H.inventory()`` lists *all* available files in the
    directory; use Polars expressions to filter by variable and level
    before calling ``H.download()``.

    References
    ----------
    * https://eccc-msc.github.io/open-data/en/msc-data/nwp_hrdps/readme_hrdps-datamart/
    """

    MODEL_NAME = "HRDPS"
    MODEL_DESCRIPTION = "Canadian High Resolution Deterministic Prediction System"
    MODEL_ORIGIN = "ECCC"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "About the model": "https://eccc-msc.github.io/open-data/en/msc-data/nwp_hrdps/readme_hrdps/",
        "File guide": "https://eccc-msc.github.io/open-data/en/msc-data/nwp_hrdps/readme_hrdps-datamart/",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(49)

    PARAMS = {
        "product": {
            "default": "continental",
            "valid": ["continental"],
            "descriptions": {"continental": "Continental domain; 2.5-km resolution"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["continental"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        folder = f"model_hrdps/{self.params['product']}/2.5km"
        return _datamart(self, folder, "RLatLon0.0225")


class RDPS(HerbieModel):
    """
    Canadian Regional Deterministic Prediction System (RDPS).

    10-km deterministic regional model.
    Data available for the last 30 days from the MSC Datamart.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–84).

    References
    ----------
    * https://eccc-msc.github.io/open-data/en/msc-data/nwp_rdps/readme_rdps-datamart/
    """

    MODEL_NAME = "RDPS"
    MODEL_DESCRIPTION = "Canadian Regional Deterministic Prediction System"
    MODEL_ORIGIN = "ECCC"
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {
        "About the model": "https://eccc-msc.github.io/open-data/en/msc-data/nwp_rdps/readme_rdps/",
        "File guide": "https://eccc-msc.github.io/open-data/en/msc-data/nwp_rdps/readme_rdps-datamart/",
    }

    CYCLES = range(0, 24, 6)
    STEPS = range(85)

    PARAMS = {}

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        return _datamart(self, "model_rdps/10km", "RLatLon0.09")


class GDPS(HerbieModel):
    """
    Canadian Global Deterministic Prediction System (GDPS).

    15-km deterministic global model.
    Data available for the last 30 days from the MSC Datamart.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–240).

    References
    ----------
    * https://eccc-msc.github.io/open-data/en/msc-data/nwp_gdps/readme_gdps-datamart/
    """

    MODEL_NAME = "GDPS"
    MODEL_DESCRIPTION = "Canadian Global Deterministic Prediction System"
    MODEL_ORIGIN = "ECCC"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "About the model": "https://eccc-msc.github.io/open-data/en/msc-data/nwp_gdps/readme_gdps/",
        "File guide": "https://eccc-msc.github.io/open-data/en/msc-data/nwp_gdps/readme_gdps-datamart/",
    }

    CYCLES = (0, 12)
    STEPS = range(241)

    PARAMS = {}

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        return _datamart(self, "model_gdps/15km", "LatLon0.15")
