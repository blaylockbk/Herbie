"""Small files with real GRIB messages, and the indexes that come with them.

They have the variables, levels and map projections of the real models, on a grid
of a few hundred points. ecCodes writes them in some milliseconds, so everything
from the search to the map can be tested without a network.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import eccodes
import numpy as np

HRRR_GRID = {
    "gridType": "lambert",
    "shapeOfTheEarth": 6,
    "Ni": 18,
    "Nj": 11,
    "latitudeOfFirstGridPointInDegrees": 21.138123,
    "longitudeOfFirstGridPointInDegrees": 237.280472,
    "LoVInDegrees": 262.5,
    "LaDInDegrees": 38.5,
    "Latin1InDegrees": 38.5,
    "Latin2InDegrees": 38.5,
    "DxInMetres": 300_000,
    "DyInMetres": 300_000,
    "jScansPositively": 1,
}
"""The map projection of the HRRR, with a point every 300 instead of 3 km."""

GLOBAL_GRID = {
    "shapeOfTheEarth": 6,
    "Ni": 36,
    "Nj": 19,
    "latitudeOfFirstGridPointInDegrees": 90,
    "longitudeOfFirstGridPointInDegrees": 0,
    "latitudeOfLastGridPointInDegrees": -90,
    "longitudeOfLastGridPointInDegrees": 350,
    "iDirectionIncrementInDegrees": 10,
    "jDirectionIncrementInDegrees": 10,
}
"""The whole world, from north to south, with a point every 10 degrees."""

Values = Callable[[np.ndarray, np.ndarray], np.ndarray]


@dataclass(frozen=True)
class Field:
    """One field: how the indexes name it, its GRIB numbers, and its values."""

    ncep: str
    """Variable and level in an index of NCEP, such as ``TMP:2 m above ground``."""
    ecmwf: dict[str, str]
    """The same in an index of ECMWF."""
    keys: dict[str, int | str]
    values: Values

    def at(self, lat: float, lon: float) -> float:
        """Return the value that the field has at one place."""
        return float(self.values(np.asarray(lat), np.asarray(lon)))


def _keys(category: int, number: int, kind: str, level: int) -> dict[str, int | str]:
    return {
        "discipline": 0,
        "parameterCategory": category,
        "parameterNumber": number,
        "typeOfLevel": kind,
        "level": level,
    }


TMP_2M = Field(
    "TMP:2 m above ground",
    {"levtype": "sfc", "param": "2t"},
    _keys(0, 0, "heightAboveGround", 2),
    lambda lat, lon: 300 - lat / 2,
)
RH_2M = Field(
    "RH:2 m above ground",
    {"levtype": "sfc", "param": "2r"},
    _keys(1, 1, "heightAboveGround", 2),
    lambda lat, lon: 50 + lat / 10,
)
UGRD_10M = Field(
    "UGRD:10 m above ground",
    {"levtype": "sfc", "param": "10u"},
    _keys(2, 2, "heightAboveGround", 10),
    lambda lat, lon: 3 + 0 * lat,
)
VGRD_10M = Field(
    "VGRD:10 m above ground",
    {"levtype": "sfc", "param": "10v"},
    _keys(2, 3, "heightAboveGround", 10),
    lambda lat, lon: 4 + 0 * lat,
)
HGT_500 = Field(
    "HGT:500 mb",
    {"levtype": "pl", "levelist": "500", "param": "gh"},
    _keys(3, 5, "isobaricInhPa", 500),
    lambda lat, lon: 5800 - 5 * abs(lat),
)
TMP_500 = Field(
    "TMP:500 mb",
    {"levtype": "pl", "levelist": "500", "param": "t"},
    _keys(0, 0, "isobaricInhPa", 500),
    lambda lat, lon: 260 - lat / 4,
)
OROG = Field(
    "HGT:surface",
    {"levtype": "sfc", "param": "z"},
    _keys(3, 5, "surface", 0),
    lambda lat, lon: 100 + lat,
)
LAND = Field(
    "LAND:surface",
    {"levtype": "sfc", "param": "lsm"},
    {**_keys(0, 0, "surface", 0), "discipline": 2},
    lambda lat, lon: (lat > 35).astype(float),
)

FIELDS = (HGT_500, TMP_500, TMP_2M, RH_2M, UGRD_10M, VGRD_10M, OROG, LAND)
"""The fields of a file. The winds, and the first two, are next to each other."""


def message(field: Field, grid: dict, run: datetime, step: int) -> bytes:
    """Write one field as a GRIB2 message."""
    handle = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    try:
        when = {
            "centre": "kwbc",
            "dataDate": int(f"{run:%Y%m%d}"),
            "dataTime": int(f"{run:%H%M}"),
            "forecastTime": step,
        }
        # Any other key could reset the level, so that comes last.
        for key, value in (when | grid | field.keys).items():
            eccodes.codes_set(handle, key, value)
        # The places of the points are only known if there is a value for each.
        eccodes.codes_set_values(handle, [0.0] * (grid["Ni"] * grid["Nj"]))
        lat = eccodes.codes_get_array(handle, "latitudes")
        lon = eccodes.codes_get_array(handle, "longitudes")
        eccodes.codes_set(handle, "bitsPerValue", 20)
        eccodes.codes_set_values(handle, field.values(lat, lon).astype(float))
        return eccodes.codes_get_message(handle)
    finally:
        eccodes.codes_release(handle)


def grib_file(
    run: datetime, step: int, *, grid: dict = HRRR_GRID, fields=FIELDS
) -> list[bytes]:
    """Return the messages of a file."""
    return [message(field, grid, run, step) for field in fields]


def ncep_index(messages: list[bytes], run: datetime, step: int, fields=FIELDS) -> str:
    """Return the index that wgrib2 writes for a file."""
    lines, offset = [], 0
    when = f"{step} hour fcst" if step else "anl"
    for number, (data, field) in enumerate(zip(messages, fields, strict=True), 1):
        lines.append(f"{number}:{offset}:d={run:%Y%m%d%H}:{field.ncep}:{when}:\n")
        offset += len(data)
    return "".join(lines)


def ecmwf_index(messages: list[bytes], run: datetime, step: int, fields=FIELDS) -> str:
    """Return the index that ECMWF writes for a file."""
    common = {
        "domain": "g",
        "date": f"{run:%Y%m%d}",
        "time": f"{run:%H%M}",
        "expver": "0001",
        "class": "od",
        "type": "fc",
        "stream": "oper",
        "step": str(step),
    }
    lines, offset = [], 0
    for data, field in zip(messages, fields, strict=True):
        place = {"_offset": offset, "_length": len(data)}
        lines.append(json.dumps(common | field.ecmwf | place) + "\n")
        offset += len(data)
    return "".join(lines)


def publish(
    web, url: str, run: datetime, step: int, *, grid=HRRR_GRID, fields=FIELDS
) -> list[bytes]:
    """Put a file and its index on the fake internet, and return its messages.

    An address of ECMWF gets the index of ECMWF, and all others one of NCEP.
    """
    messages = grib_file(run, step, grid=grid, fields=fields)
    web[url] = b"".join(messages)
    if "ecmwf" in url:
        index = url.removesuffix(".grib2") + ".index"
        web[index] = ecmwf_index(messages, run, step, fields)
    else:
        web[url + ".idx"] = ncep_index(messages, run, step, fields)
    return messages
