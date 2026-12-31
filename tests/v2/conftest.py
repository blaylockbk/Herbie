"""Shared helpers for the offline v2 tests.

Nothing here touches the internet. ``server`` is a real HTTP server on
localhost, so the download code is exercised end to end, including the ways
real servers misbehave.
"""

from __future__ import annotations

import json
import re
import threading
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
from urllib.parse import parse_qsl

import pytest

pytest.importorskip("polars", reason="herbie.v2 needs the [v2] extra")

from herbie.v2._base import HerbieModel
from herbie.v2._sources import EccodesGribSource, GribSource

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


@dataclass
class FakeServer:
    """A tiny web server whose files and failures are set by each test."""

    files: dict[str, bytes] = field(default_factory=dict)
    faults: dict[str, list[str]] = field(default_factory=dict)
    """Path -> failures to serve, one per GET, before behaving normally.

    ``"drop"`` closes the connection halfway, ``"ignore-range"`` answers a
    range request with the whole file, and a number is an HTTP status.
    """
    requests: list[tuple[str, str, str | None]] = field(default_factory=list)
    url: str = ""

    def list_files(self, folder: str, query: str) -> bytes | None:
        """List a folder as a web page, or everything below it as Amazon S3 does."""
        names = sorted(p.removeprefix(folder) for p in self.files if folder in p)
        ask = dict(parse_qsl(query))
        if "list-type" in ask:
            keys = [
                f"<Key>{escape(name)}</Key><Size>{len(self.files[folder + name])}</Size>"
                for name in names
                if name.startswith(ask["prefix"]) and name > ask.get("start-after", "")
            ]
            return "".join(keys[: int(ask["max-keys"])]).encode()
        links = [
            f'<a href="{escape(n)}">{escape(n)}</a>' for n in names if "/" not in n
        ]
        return "".join(links).encode() if links else None

    def count(self, method: str) -> Counter[str]:
        """Count requests per path for one HTTP method."""
        return Counter(path for m, path, _ in self.requests if m == method)


@pytest.fixture
def server() -> Iterator[FakeServer]:
    """Run a FakeServer for the duration of one test."""
    state = FakeServer()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args) -> None:
            pass

        def _send(self, status: int, body: bytes, headers=(), *, head=False) -> None:
            self.send_response(status)
            for key, value in headers:
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)

        def _handle(self, *, head: bool) -> None:
            path = self.path.split("?")[0]
            byte_range = self.headers.get("Range")
            state.requests.append((self.command, self.path, byte_range))
            queue = state.faults.get(path, [])
            # Numbers also answer a HEAD request; the others need a body.
            fault = queue.pop(0) if queue and (queue[0].isdigit() or not head) else None

            if fault and fault.isdigit():
                self._send(int(fault), b"", head=head)
                return
            body = state.files.get(path)
            if body is None and path.endswith("/"):
                body = state.list_files(path, self.path.partition("?")[2])
            if body is None:
                self._send(404, b"", head=head)
                return

            status, headers = 200, [("Accept-Ranges", "bytes")]
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", byte_range or "")
            if match and fault != "ignore-range":
                start = int(match[1])
                end = min(int(match[2] or len(body) - 1), len(body) - 1)
                headers.append(("Content-Range", f"bytes {start}-{end}/{len(body)}"))
                status, body = 206, body[start : end + 1]

            if fault == "drop":
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[: len(body) // 2])
                self.wfile.flush()
                self.close_connection = True
                return
            self._send(status, body, headers, head=head)

        def do_GET(self) -> None:
            self._handle(head=False)

        def do_HEAD(self) -> None:
            self._handle(head=True)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    thread = threading.Thread(target=httpd.serve_forever, args=(0.02,), daemon=True)
    thread.start()
    state.url = f"http://127.0.0.1:{httpd.server_port}"
    yield state
    httpd.shutdown()
    httpd.server_close()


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
    """Retry immediately, so failure tests are quick."""
    monkeypatch.setattr("herbie.v2._http.BACKOFF", 0)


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
