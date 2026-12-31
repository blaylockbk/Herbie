"""What the offline v1 tests share.

Every v1 test has the fixture ``web``: an internet without any files, except for those
that the test publishes. Files are saved in the temporary folder of the test.
"""

from __future__ import annotations

from datetime import datetime
from typing import NamedTuple

import pytest

from herbie import Herbie, config

from .. import fake_grib

RUN = datetime(2024, 1, 1, 6)
HRRR_AWS = (
    "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/"
    "hrrr.20240101/conus/hrrr.t06z.wrfsfcf00.grib2"
)
HRRR_GOOGLE = HRRR_AWS.replace(
    "noaa-hrrr-bdp-pds.s3.amazonaws.com",
    "storage.googleapis.com/high-resolution-rapid-refresh",
)


class HRRRFile(NamedTuple):
    """The published file of the HRRR run at 06 UTC on 1 January 2024."""

    url: str
    messages: list[bytes]

    @property
    def body(self) -> bytes:
        """The whole file."""
        return b"".join(self.messages)

    def of(self, *fields: fake_grib.Field) -> bytes:
        """Return the messages of some fields, in the order of the file."""
        numbers = sorted(fake_grib.FIELDS.index(field) for field in fields)
        return b"".join(self.messages[n] for n in numbers)


@pytest.fixture(autouse=True)
def save_dir(web, tmp_path, monkeypatch):
    """Save everything in a folder of the test, and return it."""
    folder = tmp_path / "data"
    monkeypatch.setitem(config["default"], "save_dir", folder)
    monkeypatch.setitem(Herbie.__init__.__kwdefaults__, "save_dir", folder)
    monkeypatch.setitem(Herbie.__init__.__kwdefaults__, "verbose", False)
    return folder


@pytest.fixture
def hrrr_file(web) -> HRRRFile:
    """Publish one HRRR file with real GRIB messages, and its index, on AWS."""
    return HRRRFile(HRRR_AWS, fake_grib.publish(web, HRRR_AWS, RUN, 0))


@pytest.fixture
def H(hrrr_file) -> Herbie:
    """Return the Herbie object for ``hrrr_file``."""
    return Herbie(RUN, model="hrrr")
