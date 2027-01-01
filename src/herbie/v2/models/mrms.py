"""Template of the Multi-Radar/Multi-Sensor System for Herbie v2."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Literal, Unpack, get_args

from herbie.v2._hosts import aws, google, mirrors
from herbie.v2._listing import ListedModel, Listing, list_bucket, list_page
from herbie.v2._sources import Source
from herbie.v2._typing import Common, DateLike, StepLike
from herbie.v2._variables import name_of

BUCKET = aws("noaa-mrms-pds")
GOOGLE = google("noaa-mrms")
"""A copy of the bucket on AWS, since 21 July 2022."""
SERVER = "https://mrms.ncep.noaa.gov/data"

Product = Literal[
    "BREF_1HR_MAX",
    "BrightBandBottomHeight",
    "BrightBandTopHeight",
    "CREF_1HR_MAX",
    "EchoTop_18",
    "EchoTop_30",
    "EchoTop_50",
    "EchoTop_60",
    "FLASH_CREST_MAXSOILSAT",
    "FLASH_CREST_MAXSTREAMFLOW",
    "FLASH_CREST_MAXUNITSTREAMFLOW",
    "FLASH_HP_MAXSTREAMFLOW",
    "FLASH_HP_MAXUNITSTREAMFLOW",
    "FLASH_QPE_ARI01H",
    "FLASH_QPE_ARI03H",
    "FLASH_QPE_ARI06H",
    "FLASH_QPE_ARI12H",
    "FLASH_QPE_ARI24H",
    "FLASH_QPE_ARI30M",
    "FLASH_QPE_ARIMAX",
    "FLASH_QPE_FFG01H",
    "FLASH_QPE_FFG03H",
    "FLASH_QPE_FFG06H",
    "FLASH_QPE_FFGMAX",
    "FLASH_SAC_MAXSOILSAT",
    "FLASH_SAC_MAXSTREAMFLOW",
    "FLASH_SAC_MAXUNITSTREAMFLOW",
    "GaugeInflIndex_01H_Pass1",
    "GaugeInflIndex_01H_Pass2",
    "GaugeInflIndex_03H_Pass1",
    "GaugeInflIndex_03H_Pass2",
    "GaugeInflIndex_06H_Pass1",
    "GaugeInflIndex_06H_Pass2",
    "GaugeInflIndex_12H_Pass1",
    "GaugeInflIndex_12H_Pass2",
    "GaugeInflIndex_24H_Pass1",
    "GaugeInflIndex_24H_Pass2",
    "GaugeInflIndex_48H_Pass1",
    "GaugeInflIndex_48H_Pass2",
    "GaugeInflIndex_72H_Pass1",
    "GaugeInflIndex_72H_Pass2",
    "H50_Above_0C",
    "H50_Above_-20C",
    "H60_Above_0C",
    "H60_Above_-20C",
    "HeightCompositeReflectivity",
    "HeightLowLevelCompositeReflectivity",
    "LayerCompositeReflectivity_ANC",
    "LayerCompositeReflectivity_High",
    "LayerCompositeReflectivity_Low",
    "LayerCompositeReflectivity_Super",
    "LightningProbabilityNext30minGrid",
    "LightningProbabilityNext60minGrid",
    "LowLevelCompositeReflectivity",
    "LtgJumpGrid",
    "LtgJumpGrid_Max_005min",
    "LVL3_HighResVIL",
    "LVL3_HREET",
    "MergedAzShear_0-2kmAGL",
    "MergedAzShear_3-6kmAGL",
    "MergedBaseReflectivity",
    "MergedBaseReflectivityQC",
    "MergedReflectivityAtLowestAltitude",
    "MergedReflectivityComposite",
    "MergedReflectivityQC",
    "MergedReflectivityQCComposite",
    "MergedReflectivityQComposite",
    "MergedRhoHV",
    "MergedZdr",
    "MESH",
    "MESH_Max_30min",
    "MESH_Max_60min",
    "MESH_Max_120min",
    "MESH_Max_240min",
    "MESH_Max_360min",
    "MESH_Max_1440min",
    "Model_0degC_Height",
    "Model_SurfaceTemp",
    "Model_WetBulbTemp",
    "MultiSensor_QPE_01H_Pass1",
    "MultiSensor_QPE_01H_Pass2",
    "MultiSensor_QPE_03H_Pass1",
    "MultiSensor_QPE_03H_Pass2",
    "MultiSensor_QPE_06H_Pass1",
    "MultiSensor_QPE_06H_Pass2",
    "MultiSensor_QPE_12H_Pass1",
    "MultiSensor_QPE_12H_Pass2",
    "MultiSensor_QPE_24H_Pass1",
    "MultiSensor_QPE_24H_Pass2",
    "MultiSensor_QPE_48H_Pass1",
    "MultiSensor_QPE_48H_Pass2",
    "MultiSensor_QPE_72H_Pass1",
    "MultiSensor_QPE_72H_Pass2",
    "NLDN_CG_001min_AvgDensity",
    "NLDN_CG_005min_AvgDensity",
    "NLDN_CG_015min_AvgDensity",
    "NLDN_CG_030min_AvgDensity",
    "POSH",
    "PrecipFlag",
    "PrecipRate",
    "RadarAccumulationQualityIndex_01H",
    "RadarAccumulationQualityIndex_03H",
    "RadarAccumulationQualityIndex_06H",
    "RadarAccumulationQualityIndex_12H",
    "RadarAccumulationQualityIndex_24H",
    "RadarAccumulationQualityIndex_48H",
    "RadarAccumulationQualityIndex_72H",
    "RadarOnly_QPE_01H",
    "RadarOnly_QPE_03H",
    "RadarOnly_QPE_06H",
    "RadarOnly_QPE_12H",
    "RadarOnly_QPE_15M",
    "RadarOnly_QPE_24H",
    "RadarOnly_QPE_48H",
    "RadarOnly_QPE_72H",
    "RadarOnly_QPE_Since12Z",
    "RadarQualityIndex",
    "Reflectivity_0C",
    "Reflectivity_-5C",
    "Reflectivity_-10C",
    "Reflectivity_-15C",
    "Reflectivity_-20C",
    "ReflectivityAtLowestAltitude",
    "RotationTrack30min",
    "RotationTrack60min",
    "RotationTrack120min",
    "RotationTrack240min",
    "RotationTrack360min",
    "RotationTrack1440min",
    "RotationTrackML30min",
    "RotationTrackML60min",
    "RotationTrackML120min",
    "RotationTrackML240min",
    "RotationTrackML360min",
    "RotationTrackML1440min",
    "SeamlessHSR",
    "SeamlessHSRHeight",
    "SHI",
    "SyntheticPrecipRateID",
    "VII",
    "VIL",
    "VIL_Density",
    "VIL_Max_120min",
    "VIL_Max_1440min",
    "WarmRainProbability",
]

_REGIONS = {
    "conus": "CONUS",
    "alaska": "ALASKA",
    "hawaii": "HAWAII",
    "guam": "GUAM",
    "caribbean": "CARIB",
}
_VOLUMES = {
    "MergedReflectivityQC": "3DRefl",
    "MergedRhoHV": "3DRhoHV",
    "MergedZdr": "3DZdr",
}
"""Products at many heights, and their folder on NCEP's server."""
_LEVELS = [
    *(i / 4 for i in range(2, 12)),
    *(i / 2 for i in range(6, 18)),
    *map(float, range(9, 20)),
]

_EVERY = [
    (r"NLDN_.*", 1),
    (r"MergedRhoHV|MergedZdr", 5),
    (r"FLASH_(CREST|HP|SAC)_.*", 10),
    (r"RadarOnly_QPE_15M", 15),
    (r"(MESH_Max_|VIL_Max_|RotationTrack(ML)?)(120|240|360|1440)min", 30),
    (r"[BC]REF_1HR_MAX|(GaugeInflIndex|Model|MultiSensor)_.*", 60),
    (r"RadarAccumulationQualityIndex_.*|WarmRainProbability", 60),
    (r"RadarOnly_QPE_(\d\dH|Since12Z)(?<!01H)", 60),
    (r".*", 2),
]
"""Minutes between two files, by product."""
_AT_THE_GROUND = re.compile(
    r"(BrightBand|FLASH|GaugeInfl|MultiSensor|NLDN|Precip|Radar|Seamless|Synthetic).*"
)
_SCANS = 5
"""Products that come at least this often begin at any second."""


class MRMS(ListedModel):
    """
    Multi-Radar/Multi-Sensor System (MRMS): radar mosaics and rainfall estimates.

    Observations of all weather radars of the United States and southern Canada,
    combined with gauges, lightning, satellites and models, at 1 km and mostly
    every 2 minutes.

    A file is made for each radar scan, which can begin at any second. Herbie looks
    for the scan nearest to ``date``, as long as it is no further away than the
    usual time between two scans. ``H.file_time`` tells which one it found.

    Parameters
    ----------
    date : str or datetime
        Time of the observation (UTC). For accumulations and maxima, the end of
        the period.
    product : str, default 'MergedReflectivityQCComposite'
        One of about 140; see ``MRMS.PARAMS["product"]["descriptions"]``. Some
        of them:

        ``'MergedReflectivityQCComposite'``  Composite reflectivity.
        ``'ReflectivityAtLowestAltitude'``   Reflectivity near the ground.
        ``'MergedReflectivityQC'``           Reflectivity at one of 33 heights.
        ``'PrecipRate'``                     Rain rate from radar.
        ``'RadarOnly_QPE_01H'``              Rain in the last hour, from radar.
        ``'MultiSensor_QPE_24H_Pass2'``      Rain in 24 hours, with gauges.
        ``'MESH_Max_1440min'``               Largest hail in 24 hours.
        ``'RotationTrack1440min'``           Low-level rotation in 24 hours.
        ``'EchoTop_18'``                     Height of the highest 18 dBZ echo.
        ``'FLASH_QPE_ARI01H'``               How rare the rain of an hour is.
    level : float, optional
        Height above sea level in km, 0.5–19. Only for the products
        ``'MergedReflectivityQC'``, ``'MergedRhoHV'`` and ``'MergedZdr'``, where
        it is 0.5 if not given.
    domain : {'conus', 'alaska', 'hawaii', 'guam', 'caribbean'}, default 'conus'
        Lightning, ``MergedRhoHV`` and ``MergedZdr`` are only made for the
        continental US. Alaska has no rotation products.

    Notes
    -----
    Negative numbers are codes, not measurements. For most products −1 or −99
    means that nothing was detected, and −3 or −999 that no radar covers the
    place. Mask them before you calculate, for example with
    ``ds.where(ds >= 0)``.

    The files on the servers are compressed with gzip. Herbie saves them unpacked.

    Examples
    --------
    >>> H = MRMS("2024-05-07 01:00")
    >>> H = MRMS("2024-05-07 01:00", product="PrecipRate")
    >>> H = MRMS("2024-05-07 01:00", product="MergedReflectivityQC", level=3)
    >>> H = MRMS.latest(domain="hawaii")

    References
    ----------
    * https://www.nssl.noaa.gov/projects/mrms/
    * https://registry.opendata.aws/noaa-mrms-pds/
    """

    MODEL_NAME = "MRMS"
    MODEL_DESCRIPTION = "Multi-Radar/Multi-Sensor observations"
    MODEL_ORIGIN = "NOAA"
    MODEL_TYPES = ("Regional", "Observations")
    MODEL_WEBSITES = {
        "About MRMS": "https://www.nssl.noaa.gov/projects/mrms/",
        "Products": "https://www.nssl.noaa.gov/projects/mrms/operational/tables.php",
        "Data on AWS": "https://registry.opendata.aws/noaa-mrms-pds/",
        "NCEP's live server": "https://mrms.ncep.noaa.gov/data/",
    }

    STEPS = (0,)
    FIRST_RUN = datetime(2020, 10, 14)

    PARAMS = {
        "product": {
            "default": "MergedReflectivityQCComposite",
            "valid": list(get_args(Product)),
            "descriptions": {
                name: name_of(name, ["mrms"])[0] for name in get_args(Product)
            },
        },
        "level": {
            "help": "Height in km, for products MergedReflectivityQC, MergedRhoHV "
            "and MergedZdr; 0.5 if not given",
            "default": None,
            "valid": _LEVELS,
            "descriptions": {},
        },
        "domain": {
            "default": "conus",
            "valid": list(_REGIONS),
            "aliases": {"puertorico": "caribbean"},
            "descriptions": {
                "conus": "Continental US and southern Canada",
                "alaska": "Alaska",
                "hawaii": "Hawaii",
                "guam": "Guam",
                "caribbean": "Puerto Rico and the Virgin Islands",
            },
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Product | None = None,
        level: float | None = None,
        domain: Literal["conus", "alaska", "hawaii", "guam", "caribbean", "puertorico"]
        | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(
            date, step, product=product, level=level, domain=domain, **common
        )
        # wgrib2 may not know the names of these variables.
        self.index_fallback_method = "eccodes"

    def _validate_params(self) -> None:
        if self.params["product"] in _VOLUMES:
            self.params.setdefault("level", 0.5)
        elif "level" in self.params:
            raise ValueError(
                f"level is only for {', '.join(_VOLUMES)}, "
                f"not for product={self.params['product']!r}."
            )

    @property
    def _every(self) -> int:
        """Minutes between two files."""
        name = self.params["product"]
        return next(
            minutes for pattern, minutes in _EVERY if re.fullmatch(pattern, name)
        )

    @property
    def run_times(self) -> str:
        """When files are made, in words."""
        if self._every == 1:
            return "every minute"
        if self._every <= _SCANS:
            return f"about every {self._every} minutes"
        return super().run_times

    def _minutes(self) -> Sequence[int]:
        return range(0, 60, 1 if self._every <= _SCANS else self._every)

    @property
    def _folder(self) -> str:
        """Name of the product together with its level."""
        name = self.params["product"]
        if name in _VOLUMES:
            return f"{name}_{self.params['level']:05.2f}"
        if name.startswith(("Ltg", "LightningProb")):
            return f"{name}_scale_1"
        return f"{name}_{'00.00' if _AT_THE_GROUND.fullmatch(name) else '00.50'}"

    @property
    def _live_folder(self) -> str:
        """Folder on NCEP's server."""
        name, region = self.params["product"], _REGIONS[self.params["domain"]]
        inside = "" if region == "CONUS" else f"{region}/"
        if name in _VOLUMES:
            return f"{_VOLUMES[name]}/{inside}{self._folder}"
        if not inside:
            name = name.replace("FLASH_", "FLASH/")
            name = re.sub("(Lightning.*)Grid", r"\1", name)
        return f"2D/{inside}{name}"

    def _build_sources(self) -> Mapping[str, Source]:
        name = self.file_name or f"MRMS_{self._folder}_{self.date:%Y%m%d-%H%M%S}.grib2"
        name = f"{name.removesuffix('.gz')}.gz"
        day = self.file_time or self.date
        region = _REGIONS[self.params["domain"]]
        path = f"{region}/{self._folder}/{day:%Y%m%d}/{name}"
        return {
            **mirrors(path, {"aws": BUCKET}, index=[]),
            **mirrors(f"{self._live_folder}/{name}", {"ncep": SERVER}, index=[]),
            **mirrors(path, {"google": GOOGLE}, index=[]),
        }

    def _reasons(self) -> list[str]:
        reasons = super()._reasons()
        name, domain = self.params["product"], self.params["domain"]
        conus_only = ("Ltg", "Lightning", "NLDN", "LVL3", "MergedRhoHV", "MergedZdr")
        if domain != "conus" and name.startswith(
            (*conus_only, "LayerCompositeReflectivity_ANC")
        ):
            reasons.append(f"{name} is only made for the continental US.")
        if domain == "alaska" and name.startswith(
            ("Rotation", "MergedAz", "FLASH_QPE_FFG")
        ):
            reasons.append(f"{name} is not made for Alaska.")
        return reasons

    # ── Finding the scan ───────────────────────────────────────────────────

    @property
    def _is_located(self) -> bool:
        return self._every > _SCANS or super()._is_located

    def _name_pattern(self) -> str:
        return rf"MRMS_{re.escape(self._folder)}_(\d{{8}}-\d{{6}})\.grib2(?:\.gz)?"

    def _list(self, source: str, span: timedelta | None = None) -> Listing:
        if source == "ncep":
            return list_page(f"{SERVER}/{self._live_folder}/")
        start = self.date - (span or timedelta(minutes=self._every))
        folder = f"{_REGIONS[self.params['domain']]}/{self._folder}/"
        files = list_bucket(
            GOOGLE if source == "google" else BUCKET,
            folder,
            after=f"{folder}{start:%Y%m%d}/MRMS_{self._folder}_{start:%Y%m%d-%H%M%S}",
            limit=1000 if span else 10,
        )
        return {name.rpartition("/")[2]: size for name, size in files.items()}

    def _choose(self, times: Mapping[str, datetime]) -> str | None:
        near = {name: abs(time - self.date) for name, time in times.items()}
        best = min(near, key=lambda name: near[name], default=None)
        if best is None or near[best] > timedelta(minutes=self._every):
            return None
        return best

    def _is_surely_right(self, time: datetime) -> bool:
        # Two scans are never much closer to each other than usual.
        return abs(time - self.date) < 0.4 * timedelta(minutes=self._every)
