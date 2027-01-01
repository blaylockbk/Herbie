"""Shared helpers for the offline v2 tests.

``fake`` makes small models whose files are on a server on this computer. For the
real models, use ``web`` of ``tests/conftest.py``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import pytest

pytest.importorskip("polars", reason="herbie.v2 needs the [v2] extra")

from herbie.v2._base import HerbieModel
from herbie.v2._sources import EccodesGribSource, GribSource

from ..fake_internet import FakeServer

FIXTURES = Path(__file__).parent / "fixtures"

# Arguments that some models cannot do without.
STORM = {
    "HAFSA": {"storm": "13l"},
    "HAFSB": {"storm": "13l"},
    "HWRF": {"storm": "zita08p"},
    "HMON": {"storm": "zita08p"},
    "NWPS": {"office": "box"},
}


def fake_message(number: int, size: int = 200) -> bytes:
    """
    Return bytes with a valid GRIB2 envelope (start, length and end marker).

    It begins with an empty section, so that ecCodes stops there. Before 2.51 it
    crashes on a wrong section, which a number from 3 to 7 would look like.
    """
    body = bytes(8) + bytes([number % 251]) * (size - 28)
    return b"GRIB\x00\x00\x00\x02" + size.to_bytes(8, "big") + body + b"7777"


FIELDS = [
    ("TMP", "2 m above ground"),
    ("RH", "2 m above ground"),
    ("UGRD", "10 m above ground"),
    ("VGRD", "10 m above ground"),
    ("TMP", "500 mb"),
]


@dataclass
class FakeData:
    """Factory for models whose files live on the fake server."""

    server: FakeServer
    save_dir: Path

    def add_ncep(self, path: str, reference: str = "2026122212") -> bytes:
        """Publish one GRIB file and its wgrib2 index."""
        messages = [fake_message(i, 200 + i) for i in range(1, len(FIELDS) + 1)]
        lines, offset = [], 0
        for i, (message, (variable, level)) in enumerate(
            zip(messages, FIELDS, strict=True), start=1
        ):
            lines.append(f"{i}:{offset}:d={reference}:{variable}:{level}:6 hour fcst:")
            offset += len(message)
        self.server.files[path] = b"".join(messages)
        self.server.files[path + ".idx"] = "\n".join(lines).encode()
        return self.server.files[path]

    def add_ecmwf(self, path: str) -> bytes:
        """Publish one GRIB file and its ECMWF index (extension replaced)."""
        common = {
            "domain": "g",
            "date": "20261222",
            "time": "1200",
            "expver": "0001",
            "class": "od",
            "type": "fc",
            "stream": "oper",
            "step": "6",
        }
        fields = [
            {"levtype": "sfc", "param": "2t"},
            {"levtype": "pl", "levelist": "500", "param": "t"},
            {"levtype": "sfc", "param": "10u"},
        ]
        body, lines = b"", []
        for i, extra in enumerate(fields, start=1):
            message = fake_message(i, 300 + i)
            record = common | extra | {"_offset": len(body), "_length": len(message)}
            lines.append(json.dumps(record))
            body += message
        self.server.files[path] = body
        index = path.removesuffix(".grib2") + ".index"
        self.server.files[index] = "\n".join(lines).encode()
        return body

    def ncep(self, date="2026-12-22 12:00", step: int = 6, **kwargs) -> HerbieModel:
        """Return an NCEP-style model with a primary and a backup source."""
        return self.ncep_class()(date, step=step, **self._defaults(kwargs))

    def ncep_class(self) -> type[HerbieModel]:
        """Return the model class used by :meth:`ncep`."""
        url = self.server.url

        class Fake(HerbieModel):
            """Fake NCEP model."""

            MODEL_NAME = "FAKE"
            MODEL_DESCRIPTION = "Fake model for tests"
            PARAMS: ClassVar[dict] = {
                "product": {"default": "sfc", "valid": ["sfc", "prs"]}
            }

            def _build_sources(self):
                name = f"fake.{self.date:%Y%m%d%H}.f{self.step:02d}.grib2"
                return {
                    "main": GribSource(f"{url}/main/{name}"),
                    "backup": GribSource(f"{url}/backup/{name}"),
                }

        return Fake

    def ecmwf(self, **kwargs) -> HerbieModel:
        """Return an ECMWF-style model."""
        url = self.server.url

        class FakeECMWF(HerbieModel):
            """Fake ECMWF model."""

            MODEL_NAME = "FAKE_ECMWF"
            PARAMS: ClassVar[dict] = {"product": {"default": "oper", "valid": ["oper"]}}

            def _build_sources(self):
                return {"main": EccodesGribSource(f"{url}/ec/oper-fc.grib2")}

        return FakeECMWF("2026-12-22 12:00", step=6, **self._defaults(kwargs))

    def _defaults(self, kwargs: dict) -> dict:
        return {"save_dir": self.save_dir, "verbose": False} | kwargs


@pytest.fixture(autouse=True)
def settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict:
    """Use the built-in settings, whatever the developer has configured."""
    from herbie.v2 import _config

    monkeypatch.setattr(
        _config, "CONFIG", _config._DEFAULTS | {"save_dir": str(tmp_path / "default")}
    )
    return _config.CONFIG


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Retry immediately, and do not limit the rate of requests to NOMADS."""
    from herbie.v2 import _http

    fast = {
        host: (simultaneous, rate and 1e6)
        for host, (simultaneous, rate) in _http._SLOW_HOSTS.items()
    }
    monkeypatch.setattr(_http, "BACKOFF", 0)
    monkeypatch.setattr(_http, "_SLOW_HOSTS", fast)
    monkeypatch.setattr(_http, "_limits", {})


@pytest.fixture
def fake(server: FakeServer, tmp_path: Path) -> FakeData:
    """Return a factory for fake models and their files."""
    return FakeData(server, tmp_path / "herbie-data")


@pytest.fixture
def ncep_file(fake: FakeData) -> bytes:
    """Publish the default NCEP file on the primary source."""
    return fake.add_ncep("/main/fake.2026122212.f06.grib2")


@pytest.fixture
def ecmwf_file(fake: FakeData) -> bytes:
    """Publish the default ECMWF file."""
    return fake.add_ecmwf("/ec/oper-fc.grib2")
