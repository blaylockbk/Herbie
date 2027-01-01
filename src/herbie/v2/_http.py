"""All network access for Herbie v2.

Every request goes through :func:`open_url`, which reuses connections, retries
temporary failures, respects per-server limits and signs Azure URLs.
"""

from __future__ import annotations

import gzip
import logging
import random
import time
import zlib
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any, Literal
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter

from herbie.v2 import _azure
from herbie.v2._errors import (
    DataNotFoundError,
    DownloadError,
    SourceUnavailableError,
)

log = logging.getLogger(__name__)

ATTEMPTS = 6
"""Tries per request. AWS's copy of ECMWF data often answers "slow down"."""
CHECK_ATTEMPTS = 4
"""Tries when only asking whether a file exists."""
BACKOFF = 0.5
"""Seconds before the first retry; doubles for each one after that."""
TIMEOUT = (10, 60)
"""Seconds to wait for a connection, and for the next bytes to arrive."""

RETRY_STATUS = frozenset({408, 429, 500, 502, 503, 504})
MISSING_STATUS = frozenset({403, 404, 410})
"""S3 answers 403 for a missing file when listing a bucket is not allowed."""

RETRY_ERRORS = (
    requests.ConnectionError,
    requests.Timeout,
    requests.exceptions.ChunkedEncodingError,
    requests.exceptions.ContentDecodingError,
)


# ---------------------------------------------------------------------------
# Sessions and per-server limits
# ---------------------------------------------------------------------------


class _HostLimit:
    """Limit simultaneous requests, and optionally the rate, for one server."""

    def __init__(self, simultaneous: int, per_second: float | None = None) -> None:
        self._slots = BoundedSemaphore(simultaneous)
        self._interval = 1 / per_second if per_second else 0.0
        self._lock = Lock()
        self._next = 0.0

    @contextmanager
    def __call__(self) -> Generator[None]:
        with self._slots:
            if self._interval:
                with self._lock:
                    wait = self._next - time.monotonic()
                    self._next = max(self._next, time.monotonic()) + self._interval
                if wait > 0:
                    time.sleep(wait)
            yield


# NOMADS blocks clients that send more than 120 requests a minute.
_SLOW_HOSTS = {
    "nomads.ncep.noaa.gov": (4, 1.9),
    "ftpprd.ncep.noaa.gov": (4, 1.9),
    "data.ecmwf.int": (4, None),
    "dd.weather.gc.ca": (8, None),
    "nrlgodae1.nrlmry.navy.mil": (4, None),
    # Leaves requests unanswered for a minute after some hundred quick ones, and
    # its files have no index. With a limit, Herbie reads them in larger pieces.
    "data.gdex.ucar.edu": (4, 5.0),
}
_DEFAULT_LIMIT = (32, None)
_limits: dict[str, _HostLimit] = {}
_limits_lock = Lock()


def is_slow(url: str) -> bool:
    """Return True if the server limits how many requests one may send."""
    return _SLOW_HOSTS.get(host_of(url), _DEFAULT_LIMIT)[1] is not None


def _limit_for(host: str) -> _HostLimit:
    with _limits_lock:
        if host not in _limits:
            _limits[host] = _HostLimit(*_SLOW_HOSTS.get(host, _DEFAULT_LIMIT))
        return _limits[host]


class _IPv4Adapter(HTTPAdapter):
    """Connect with IPv4 only."""

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> None:
        """Bind to an IPv4 address, which rules out all others."""
        super().init_poolmanager(*args, source_address=("0.0.0.0", 0), **kwargs)


# These accept a connection with IPv6, but then never answer.
_ONLY_IPV4 = ("nrlgodae1.nrlmry.navy.mil",)


def _make_session() -> requests.Session:
    session = requests.Session()
    adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    for host in _ONLY_IPV4:
        session.mount(f"https://{host}/", _IPv4Adapter())
    # Compressed answers would make sizes and byte ranges meaningless.
    session.headers["Accept-Encoding"] = "identity"
    return session


_session = _make_session()


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def host_of(url: str) -> str:
    """Return the server name of *url*."""
    return urlsplit(url).hostname or url


def is_remote(source: str) -> bool:
    """Return True for a web address, False for a local path."""
    return source.startswith(("http://", "https://"))


def is_packed(source: str) -> bool:
    """Return True for a file that is compressed with gzip."""
    return is_remote(source) and source.endswith(".gz")


def tries() -> Iterator[int]:
    """Count the tries of a download, with a longer pause before each new one."""
    for attempt in range(ATTEMPTS):
        if attempt:
            pause(attempt - 1)
        yield attempt


def pause(attempt: int, response: requests.Response | None = None) -> None:
    """Wait before retry number *attempt* (0 is the first retry)."""
    # The random part keeps many threads from retrying at the same moment.
    delay = BACKOFF * 2**attempt * random.uniform(0.5, 1)
    if response is not None:
        asked = response.headers.get("Retry-After", "")
        if asked.isdigit():
            delay = max(delay, min(int(asked), 30))
    time.sleep(delay)


@contextmanager
def open_url(
    url: str,
    *,
    method: Literal["GET", "HEAD"] = "GET",
    byte_range: tuple[int, int | None] | None = None,
    attempts: int | None = None,
) -> Generator[requests.Response]:
    """
    Send a request and yield the open, streaming response.

    Temporary failures are retried until a server answers. The status is *not*
    checked, except that one that asks for a retry is retried.

    Raises
    ------
    SourceUnavailableError
        No answer after every attempt.
    """
    attempts = attempts or ATTEMPTS
    headers = {}
    if byte_range is not None:
        start, end = byte_range
        headers["Range"] = f"bytes={start}-{'' if end is None else end}"

    renewed = False
    attempt = 0
    with _limit_for(host_of(url))():
        while True:
            response = None
            try:
                response = _session.request(
                    method,
                    _azure.sign(url),
                    headers=headers,
                    timeout=TIMEOUT,
                    stream=True,
                    allow_redirects=True,
                )
            except RETRY_ERRORS as error:
                # The original message can contain a signed URL.
                problem = type(error).__name__
                if isinstance(error, requests.ConnectTimeout):
                    attempt += 3  # a dead server; each try costs 10 seconds
            else:
                rejected = response.status_code in (401, 403, 409)
                if rejected and not renewed and _azure.container_of(url):
                    response.close()
                    _azure.forget(url)
                    renewed = True
                    continue
                if response.status_code not in RETRY_STATUS:
                    break
                problem = f"HTTP {response.status_code}"
                response.close()

            attempt += 1
            if attempt >= attempts:
                raise SourceUnavailableError(
                    f"{host_of(url)} did not answer ({problem}) for {url}"
                )
            log.debug("Retrying %s after %s", url, problem)
            pause(attempt - 1, response)

        with response:
            yield response


@dataclass(frozen=True)
class Check:
    """What is known about one remote file."""

    state: Literal["found", "missing", "unknown"]
    size: int | None = None
    ranges: bool = False
    """True when the server says it supports partial downloads."""
    detail: str = ""
    modified: str = ""
    """When the file was last changed, as the server writes it."""

    @property
    def exists(self) -> bool | None:
        """True, False, or None when the server could not be asked."""
        return {"found": True, "missing": False, "unknown": None}[self.state]


def check(url: str) -> Check:
    """Find out whether *url*, or a local file, exists, without downloading it."""
    if not is_remote(url):
        return _check_path(Path(url))
    try:
        with open_url(url, method="HEAD", attempts=CHECK_ATTEMPTS) as response:
            status = response.status_code
            if status == 200:
                size = response.headers.get("Content-Length")
                return Check(
                    "found",
                    int(size) if size and size.isdigit() else None,
                    response.headers.get("Accept-Ranges", "").lower() == "bytes",
                    modified=response.headers.get("Last-Modified", ""),
                )
        # The first answer is closed by now: this may need a second request.
        if status == 403 and _is_noaa(url):
            with open_url(url, attempts=CHECK_ATTEMPTS) as response:
                reason = _no_data_page(response)
        elif status in MISSING_STATUS:
            reason = f"HTTP {status}"
        else:
            reason = ""
        if reason:
            return Check("missing", detail=reason)
        return Check("unknown", detail=f"HTTP {status}")
    except SourceUnavailableError as error:
        return Check("unknown", detail=str(error))


def _check_path(path: Path) -> Check:
    try:
        if path.is_file():
            return Check("found", path.stat().st_size, ranges=True)
    except OSError as error:  # Such as a folder that one may not look into.
        return Check("unknown", detail=f"{path}: {error.strerror or error}")
    return Check("missing", detail=f"There is no file {path}")


def _is_noaa(url: str) -> bool:
    host = host_of(url)
    # The radar server uses 403 only for folders that it does not have.
    return host.endswith("ncep.noaa.gov") and not host.startswith("mrms.")


def _no_data_page(response: requests.Response) -> str:
    """
    Read why NOMADS answered 403, and return the reason if there is no file.

    It does so for some folders that do not exist yet or any more, with a page
    that says so, and also when it blocks a client for sending too many
    requests. Only the second (an empty answer here) is worth another try.
    """
    page = response.text.lower()
    if "future data" in page:
        return "HTTP 403, not yet available"
    if "old data" in page:
        return "HTTP 403, no longer available"
    return ""


def raise_for_status(response: requests.Response, url: str) -> None:
    """Turn an unsuccessful status into a Herbie error that names *url*."""
    status = response.status_code
    missing = status in MISSING_STATUS
    if status == 403 and _is_noaa(url):
        missing = bool(_no_data_page(response))
    if missing:
        raise DataNotFoundError(f"Not found (HTTP {status}): {url}")
    if status >= 400:
        raise SourceUnavailableError(f"{host_of(url)} answered HTTP {status} for {url}")


def get_bytes(url: str) -> bytes:
    """Download a small file into memory."""
    problem = ""
    for _ in tries():
        with open_url(url) as response:
            raise_for_status(response, url)
            try:
                return response.content
            except RETRY_ERRORS as error:
                problem = type(error).__name__
    raise SourceUnavailableError(f"Connection lost ({problem}) while reading {url}")


def get_text(url: str) -> str:
    """Download a small text file such as an index or a directory listing."""
    return get_bytes(url).decode("utf-8", errors="replace")


def get_unpacked(url: str) -> bytes:
    """Download a gzipped file into memory and unpack it."""
    try:
        return gzip.decompress(get_bytes(url))
    except (EOFError, OSError, zlib.error) as error:
        raise DownloadError(f"{url} is damaged: {error}") from None
