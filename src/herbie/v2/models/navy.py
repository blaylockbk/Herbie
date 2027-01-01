"""
NAVGEM model templates for Herbie v2.

NAVGEM          — Navy Global Environment Model (last two days, from NOMADS)
NAVGEM_GODAE    — The same model since 2013 (archive on the GODAE server)
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Unpack

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, mirrors
from herbie.v2._sources import DirectorySource, Source
from herbie.v2._typing import Common, DateLike, StepLike

# ---------------------------------------------------------------------------
# NAVGEM (recent — NOMADS)
# ---------------------------------------------------------------------------


class NAVGEM(HerbieModel):
    """
    Navy Global Environment Model (NAVGEM) — recent data from NOMADS.

    Approximately last two days available; ``NAVGEM_GODAE`` has older runs. No index is published, so Herbie reads
    the start of each field in the file to list them.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC).
    step : int, default 0
        Forecast lead time in hours (0–180).

    References
    ----------
    * https://nomads.ncep.noaa.gov/pub/data/nccf/com/fnmoc/prod/
    """

    MODEL_NAME = "NAVGEM"
    MODEL_DESCRIPTION = "Navy Global Environment Model — NOMADS (recent)"
    MODEL_ORIGIN = "US Navy"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "Files": "https://nomads.ncep.noaa.gov/pub/data/nccf/com/fnmoc/prod/",
    }

    CYCLES = range(0, 24, 6)
    STEPS = [*range(0, 25, 3), *range(30, 181, 6)]

    PARAMS = {}

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        return mirrors(
            f"navgem.{d:%Y%m%d}/navgem_{d:%Y%m%d%H}f{self.step:03d}.grib2",
            {"nomads": f"{NOMADS}/fnmoc/prod"},
            index=[],
        )


# ---------------------------------------------------------------------------
# NAVGEM (archive — GODAE server)
# ---------------------------------------------------------------------------

_ARCHIVE = "https://nrlgodae1.nrlmry.navy.mil/ftp/outgoing/fnmoc/models/navgem_0.5"

# The numbers in the GRIB files show that these mean the same. The other fields,
# such as those of aerosols, keep the name that the Navy uses.
_VARIABLES = {
    "abs_vort": "ABSV",
    "air_temp": "TMP",
    "cape": "CAPE",
    "cld_wtr": "CWAT",
    "conv_prcp": "ACPCP",
    "dwpt_dprs": "DEPR",
    "frz_ht": "HGT",
    "geop_ht": "HGT",
    "grnd_sea_temp": "TMP",
    "ice_cvrg": "ICEC",
    "ltnt_heat_flux": "LHTFL",
    "prcp_h20": "PWAT",
    "pres": "PRES",
    "pres_msl": "PRMSL",
    "rain_rate": "PRATE",
    "rltv_hum": "RH",
    "rltv_vort": "RELV",
    "snsb_heat_flux": "SHTFL",
    "snw_dpth": "SNOD",
    "sol_rad": "NSWRS",
    "stab_prcp": "NCPCP",
    "terr_ht": "HGT",
    "ttl_cld_cvr": "TCDC",
    "ttl_prcp": "APCP",
    "visib": "VIS",
    "vpr_pres": "VAPP",
    "wnd_strs_ucmp": "UFLX",
    "wnd_strs_vcmp": "VFLX",
    "wnd_ucmp": "UGRD",
    "wnd_vcmp": "VGRD",
    "wnd_vert_vel": "VVEL",
}
# The kinds of levels, in the words of wgrib2. The number is the height or
# pressure.
_LEVELS = {
    "0001": "surface",
    "0004": "0C isotherm",
    "0006": "max wind",
    "0007": "tropopause",
    "0008": "top of atmosphere",
    "0100": "{} mb",
    "0102": "mean sea level",
    "0105": "{} m above ground",
    "0200": "entire atmosphere",
    "0212": "low cloud layer",
    "0222": "middle cloud layer",
    "0232": "high cloud layer",
    "0250": "flight level {} ft",
}
_FIELD = re.compile(
    r"US058(?P<kind>\w{4})-GR\dmdl\.\d{4}_\d{4}_(?P<step>\d{3})00F0\w\w\d{10}_"
    r"(?P<level_type>\d{4})_(?P<level>\d{6})-\d{6}(?P<name>\w+?)"
    r"(?:_(?P<hours>\d\d))?(?:\.gr2)?"
)


def _describe(filename: str) -> dict[str, str]:
    """Say what is in a file of the archive, in the words of wgrib2."""
    field = _FIELD.fullmatch(filename)
    assert field, filename  # The folder only gives names that fit.
    step, name = int(field["step"]), field["name"]
    variable = _VARIABLES.get(name, name)
    if field["level_type"] == "0102" and name == "pres":
        variable = "PRMSL"  # Its name in the first years.
    # The names have ten times the level: 005000 is 500 mb.
    level = _LEVELS.get(field["level_type"], f"level type {field['level_type']}: {{}}")
    time = f"{step} hour fcst" if step else "anl"
    if field["hours"]:
        time = f"{step - int(field['hours'])}-{step} hour acc fcst"
    return {
        "variable": variable,
        "level": level.format(f"{int(field['level']) / 10:g}"),
        "forecast_time": time,
        "navy_name": name,
        "kind": field["kind"],
    }


class NAVGEM_GODAE(HerbieModel):
    """
    Navy Global Environment Model (NAVGEM) — archive on the GODAE server.

    All runs since February 2013 on a grid of 0.5 degrees. The archive has a file
    for each field, most of them in the older GRIB1 format. ``H.inventory()``
    lists them with the names of wgrib2, and ``H.download()`` joins the fields
    that you choose into one file.

    Until the end of November 2026, most fields end at 12 hours; later steps only have two or
    three fields. Since then, most fields are there for up to 180 hours.

    Parameters
    ----------
    date : str or datetime
        Model initialization datetime (UTC). The runs at 06 and 18 UTC begin in
        January 2024.
    step : int, default 0
        Forecast lead time in hours (0–180, every 3 hours).

    Notes
    -----
    The column ``navy_name`` has the name that the Navy uses, and ``kind`` the group:
    ``GMET`` for the atmosphere, ``GLND`` land, ``GOCN`` ocean, and ``GCOM`` for
    both. Aerosols only have the Navy's name, such as ``aero_optdep_du``.

    A total without a period, such as the ``APCP`` of a ``36 hour fcst``, is that of
    the last 12 hours.

    gribberish cannot read GRIB1; use cfgrib, which is the default.

    References
    ----------
    * https://nrlgodae1.nrlmry.navy.mil/
    """

    MODEL_NAME = "NAVGEM_GODAE"
    MODEL_DESCRIPTION = "Navy Global Environment Model — GODAE archive"
    MODEL_ORIGIN = "US Navy"
    MODEL_TYPES = ("Global",)
    MODEL_WEBSITES = {
        "GODAE": "https://nrlgodae1.nrlmry.navy.mil/",
        "Files": f"{_ARCHIVE}/",
    }

    STEPS = range(0, 181, 3)
    FIRST_RUN = datetime(2013, 2, 13)

    PARAMS = {}

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, **common)

    def _cycles(self) -> Sequence[int]:
        return range(0, 24, 6 if self.date.year >= 2024 else 12)

    def _build_sources(self) -> Mapping[str, Source]:
        d = self.date
        # The runs at 06 and 18 UTC have another code before the date.
        run = "RL" if d.hour % 12 == 0 else "OF"
        wanted = f"_{self.step:03d}00F0{run}{d:%Y%m%d%H}_"
        # A run can have 17,000 files. The server has a list of them, but writes it
        # late in the evening, when the run of 18 UTC has few files or none, and only
        # again after a month. Until then, let it look for those of this step.
        age = datetime.now(UTC).replace(tzinfo=None) - d
        new = age < timedelta(days=45)
        return {
            "godae": DirectorySource(
                url=f"{_ARCHIVE}/{d:%Y/%Y%m%d%H}/",
                listing=f"?P=*{wanted}*" if new else "index.asc",
                file_pattern=(
                    rf"US058\w{{4}}-GR\dmdl\.\d{{4}}_\d{{4}}{wanted}"
                    r"\d{4}_\d{6}-\d{6}\w+(?:\.gr2)?"
                ),
                parse_metadata=_describe,
                suffix=".grib",
            )
        }
