"""Test that requests to a stalled server time out instead of hanging.

No network is used.
"""

import socket
import threading
import time
from unittest.mock import Mock, patch

import pytest
import requests

from herbie import Herbie
from herbie.core import download_with_requests


@pytest.fixture
def stalled_server(monkeypatch):
    """Return the URL of a local server that accepts connections but never replies."""
    # Keep any configured proxy out of the way of the local server.
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen()
    port = server.getsockname()[1]
    accepted = []
    stop = threading.Event()

    def accept():
        server.settimeout(0.2)
        while not stop.is_set():
            try:
                conn, _ = server.accept()
                accepted.append(conn)
            except OSError:
                continue

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}/file.grib2"
    stop.set()
    thread.join(timeout=2)
    for conn in accepted:
        conn.close()
    server.close()


def test_full_download_times_out_on_stalled_server(stalled_server, tmp_path):
    """A server that never responds raises instead of hanging forever."""
    start = time.monotonic()
    with pytest.raises(requests.exceptions.Timeout):
        download_with_requests(stalled_server, tmp_path / "out.grib2", timeout=0.5)
    assert time.monotonic() - start < 10


def test_full_download_uses_a_timeout_by_default(tmp_path):
    """download_with_requests passes a timeout to requests.get by default."""
    response = Mock()
    response.headers = {"content-length": "4"}
    response.raise_for_status = Mock()
    response.iter_content = lambda chunk_size=8192: iter([b"GRIB"])

    with patch("herbie.core.requests.get", return_value=response) as get:
        download_with_requests("https://example.com/f.grib2", tmp_path / "f.grib2")

    assert get.call_args.kwargs.get("timeout") == 30


class _Stop(Exception):
    """Raised by the fake requests.get to stop after the call is recorded."""


@pytest.mark.parametrize("idx_style", ["wgrib2", "eccodes"])
def test_index_request_uses_a_timeout(idx_style):
    """The index file request passes a timeout, for both index styles."""
    # Build the object by hand so no network is used.
    H = Herbie.__new__(Herbie)
    H.grib = "https://example.com/f.grib2"
    H.grib_source = "aws"
    H.idx = "https://example.com/f.grib2.idx"
    H.idx_source = "aws"
    H.IDX_STYLE = idx_style
    H.verbose = False

    with (
        patch("herbie.core.requests.get", side_effect=_Stop) as get,
        pytest.raises(_Stop),
    ):
        _ = H.index_as_dataframe

    assert get.call_args.kwargs.get("timeout") == 30


@pytest.mark.parametrize("method", ["_check_grib", "_check_idx"])
def test_source_checks_use_a_timeout(method):
    """The HEAD requests that look for files on each source pass a timeout."""
    H = Herbie.__new__(Herbie)
    H.verbose = False
    H.IDX_SUFFIX = [".grib2.idx"]

    with patch("herbie.core.requests.head", return_value=Mock(ok=False)) as head:
        getattr(H, method)("https://example.com/f.grib2")

    assert head.call_args.kwargs.get("timeout") == 30
