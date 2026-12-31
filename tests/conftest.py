"""What all tests share. Read ``tests/README.md`` first.

Tests without the marker ``live`` cannot reach the internet: one that tries fails,
and says which address it wanted.
"""

from __future__ import annotations

import atexit
import os
import shutil
import socket
import tempfile
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests
from requests.adapters import HTTPAdapter

from .fake_internet import (
    THIS_COMPUTER,
    FakeInternet,
    FakeServer,
    real_send,
    running_server,
)
from .outages import OutageReporter

# v1 reads its settings when it is imported. Use a folder that is thrown away, so
# that no test depends on, or changes, the files of whoever runs it.
HOME = Path(tempfile.mkdtemp(prefix="herbie-tests-"))
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
os.environ["HERBIE_CONFIG_PATH"] = str(HOME / "config")
os.environ.pop("HERBIE_SAVE_DIR", None)
(HOME / "config").mkdir()
(HOME / "config" / "config.toml").write_text(
    "[default]\n"
    'model = "hrrr"\nfxx = 0\noverwrite = false\nverbose = true\n'
    f"save_dir = '{HOME / 'data'}'\n",
    encoding="utf-8",
)
(HOME / "config" / ".v2-notice-shown").touch()


def pytest_configure(config: pytest.Config) -> None:
    """Report outages, and never send live requests from several processes."""
    config.pluginmanager.register(OutageReporter(), "herbie-outages")
    chosen = config.option.markexpr or ""
    if getattr(config.option, "numprocesses", None) and "live" in chosen:
        if "not live" not in chosen:
            raise pytest.UsageError(
                "Run live tests without -n: NOMADS blocks clients that send too many "
                "requests, and Herbie can only count them within one process."
            )


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_make_scheduler(config: pytest.Config, log):
    """Let idle processes take work from others, as a few tests take much longer."""
    from xdist.scheduler import WorkStealingScheduling

    return WorkStealingScheduling(config, log) if config.option.dist == "load" else None


@pytest.fixture
def server() -> Iterator[FakeServer]:
    """Run a small web server for the duration of one test."""
    with running_server() as state:
        yield state


@pytest.fixture
def web() -> Iterator[FakeInternet]:
    """Return an internet that only has the files that the test puts there."""
    internet = FakeInternet()
    yield internet
    internet.close()


@pytest.fixture
def refused_addresses() -> list[str]:
    """Return what this test asked for on the internet. Any address fails the test."""
    return []


@pytest.fixture(autouse=True)
def _internet(
    request, monkeypatch: pytest.MonkeyPatch, refused_addresses: list[str]
) -> Iterator[None]:
    """Keep all tests on this computer, except for live ones."""
    if request.node.get_closest_marker("live"):
        yield
        return

    web = request.getfixturevalue("web") if "web" in request.fixturenames else None
    refused = refused_addresses

    def send(adapter, prepared, **options):
        host = urlsplit(prepared.url).hostname
        if host in THIS_COMPUTER:
            return real_send(adapter, prepared, **options | {"proxies": {}})
        if web is not None:
            return web.send(adapter, prepared, **options)
        refused.append(prepared.url)
        raise requests.ConnectionError(f"Tests have no internet: {prepared.url}")

    find_address = socket.getaddrinfo

    def getaddrinfo(host, *args, **options):
        if host in THIS_COMPUTER or host in (None, "", "0.0.0.0", socket.gethostname()):
            return find_address(host, *args, **options)
        refused.append(str(host))
        raise socket.gaierror(f"Tests have no internet: {host}")

    monkeypatch.setattr(HTTPAdapter, "send", send)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    yield
    if refused:
        pytest.fail(
            f"This test wanted to reach {sorted(set(refused))}. Use the fixture `web`, "
            "or the marker `live` if it needs the real server.",
            pytrace=False,
        )
