"""Servers that do not answer never fail a test, and never go unnoticed.

Weather servers are often slow or down, which says nothing about Herbie. So for the
tests with the marker ``live``:

- A test that could not reach its server is *skipped*, whatever it was doing.
- All outages are listed at the end, also those that Herbie got around with another
  try or another server. On GitHub they are also in the notes and the summary of the
  run.
- A server that has not answered several times in a row is left alone for a minute.
  One dead server then costs seconds, and not half a minute for each file.

A file that is missing on a server that answers is still a failure.

v1 of Herbie hides that a server did not answer, and says that the file does not
exist. Tests of v1 find out with :func:`watch`.
"""

from __future__ import annotations

import os
import re
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import requests
from requests.adapters import HTTPAdapter

BUSY = frozenset({429, 500, 502, 503, 504})
"""HTTP statuses that mean "not now", and not "there is no such file"."""
GIVE_UP_AFTER = 4
"""Failures in a row, without any answer, after which a server counts as down."""
ASK_AGAIN_AFTER = 60
"""Seconds until a server that was down gets another chance."""
CONNECT_TIMEOUT = 10
"""Longest time in seconds to wait for a connection."""

NO_ANSWER = (
    requests.ConnectionError,  # Also timeouts, certificates and proxies.
    requests.Timeout,
    requests.exceptions.ChunkedEncodingError,
    requests.exceptions.ContentDecodingError,
)


def host_of(url: str) -> str:
    """Return the name of the server."""
    return urlsplit(url).hostname or "unknown server"


class ServerDidNotAnswer(requests.ConnectionError):
    """It cannot be said if a file exists, as its server did not answer."""

    def __init__(self, url: str, kind: str) -> None:
        super().__init__(f"{url}: {kind}")
        self.url, self.kind = url, kind


def kind_of(error: BaseException) -> str:
    """Describe a failed request in a few words."""
    text = str(error)
    if isinstance(error, ServerDidNotAnswer):
        return error.kind
    if isinstance(error, requests.HTTPError) and error.response is not None:
        return f"HTTP {error.response.status_code}"
    if isinstance(error, requests.Timeout) or "timed out" in text:
        return "timed out"
    if isinstance(error, requests.exceptions.ProxyError):
        return "refused by the proxy"
    if isinstance(error, requests.exceptions.SSLError):
        return "bad certificate"
    if re.search("resolve|getaddrinfo|Name or service", text):
        return "name not found"
    if status := re.search(r"HTTP \d+", text):
        return status[0]
    return "no connection"


def explain(error: BaseException | None) -> str | None:
    """Return which server did not answer and why, or None for any other error."""
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        busy = (
            isinstance(error, requests.HTTPError)
            and error.response is not None
            and error.response.status_code in BUSY
        )
        # The name, as v2 cannot be imported without its extra packages.
        unavailable = type(error).__name__ == "SourceUnavailableError"
        if busy or unavailable or isinstance(error, NO_ANSWER):
            return f"{_host_in(error)}: {kind_of(error)}"
        error = error.__cause__ or error.__context__
    return None


def _host_in(error: BaseException) -> str:
    """Find the server that an error is about."""
    request = getattr(error, "request", None)
    if url := getattr(error, "url", None) or getattr(request, "url", None):
        return host_of(url)
    found = re.search(r"https?://([\w.-]+)|host='([\w.-]+)'", str(error))
    return (found[1] or found[2]) if found else "unknown server"


@dataclass
class Traffic:
    """Which requests of this run were not answered."""

    failures: dict[str, Counter[str]] = field(
        default_factory=lambda: defaultdict(Counter)
    )
    """Server -> how often it failed in which way."""
    in_a_row: Counter[str] = field(default_factory=Counter)
    silent_since: dict[str, float] = field(default_factory=dict)
    lock: threading.Lock = field(default_factory=threading.Lock)
    watched: threading.local = field(default_factory=threading.local)

    def is_down(self, host: str) -> bool:
        """Tell if a request now would only waste time."""
        if self.in_a_row[host] < GIVE_UP_AFTER:
            return False
        return time.monotonic() - self.silent_since[host] < ASK_AGAIN_AFTER

    def failed(self, url: str, kind: str) -> None:
        """Remember a request without a useful answer."""
        with self.lock:
            self.failures[host_of(url)][kind] += 1
        for unanswered in getattr(self.watched, "all", ()):
            unanswered[url] = kind

    def answered(self, url: str) -> None:
        """Remember that a server is there."""
        self.in_a_row[host_of(url)] = 0
        for unanswered in getattr(self.watched, "all", ()):
            unanswered.pop(url, None)

    def send(self, adapter, request, **options) -> requests.Response:
        """Send a request, unless its server has been silent for too long."""
        url = request.url or ""
        host = host_of(url)
        if self.is_down(host):
            self.failed(url, "not asked again")
            raise ServerDidNotAnswer(url, "not asked again")
        timeout = options.get("timeout")
        connect, read = timeout if isinstance(timeout, tuple) else (timeout, timeout)
        options["timeout"] = (min(connect or CONNECT_TIMEOUT, CONNECT_TIMEOUT), read)
        try:
            response = _real_send(adapter, request, **options)
        except NO_ANSWER as error:
            self.in_a_row[host] += 1
            self.silent_since[host] = time.monotonic()
            self.failed(url, kind_of(error))
            raise
        if response.status_code in BUSY:
            self.failed(url, f"HTTP {response.status_code}")
        else:
            self.answered(url)
        return response


_real_send = HTTPAdapter.send
TRAFFIC = Traffic()


@contextmanager
def watch() -> Iterator[dict[str, str]]:
    """Collect the addresses that did not answer to this thread, and why.

    An address that answers after another try is not in it.
    """
    unanswered: dict[str, str] = {}
    TRAFFIC.watched.all = [*getattr(TRAFFIC.watched, "all", ()), unanswered]
    try:
        yield unanswered
    finally:
        TRAFFIC.watched.all.remove(unanswered)


# ── The pytest plugin ──────────────────────────────────────────────────────


def _short_name(item: pytest.Item) -> str:
    """Return the values of a test, or the name of one that has none."""
    values = getattr(item, "callspec", None)
    return values.id if values else item.name


class OutageReporter:
    """Skip live tests that could not reach their server, and list all outages."""

    def __init__(self) -> None:
        self.skipped: dict[str, list[str]] = defaultdict(list)
        """Server and problem -> the tests that could not run."""

    @pytest.hookimpl(wrapper=True)
    def pytest_runtestloop(self, session):
        """Record requests during the whole run, as some threads outlive a test."""
        with pytest.MonkeyPatch.context() as patch:
            if any(item.get_closest_marker("live") for item in session.items):
                patch.setattr(
                    HTTPAdapter, "send", lambda *a, **k: TRAFFIC.send(*a, **k)
                )
            return (yield)

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_makereport(self, item, call):
        """Turn a failure into a skip if a server did not answer."""
        report = yield
        if not (report.failed and call.excinfo and item.get_closest_marker("live")):
            return report
        if problem := explain(call.excinfo.value):
            self.skipped[problem].append(_short_name(item))
            file, line, _ = item.location
            report.outcome = "skipped"
            report.longrepr = (file, (line or 0) + 1, f"No answer from {problem}")
        return report

    def lines(self) -> Iterator[str]:
        """Write what happened, one line for each server."""
        for problem, tests in sorted(self.skipped.items()):
            some = ", ".join(tests[:4]) + (", ..." if len(tests) > 4 else "")
            count = f"{len(tests)} test{'s' if len(tests) > 1 else ''}"
            yield f"{problem}. This skipped {count}: {some}"
        others = [
            f"{host} ({', '.join(f'{n}x {kind}' for kind, n in kinds.most_common())})"
            for host, kinds in sorted(TRAFFIC.failures.items())
            if not any(problem.startswith(f"{host}:") for problem in self.skipped)
        ]
        if others:
            yield f"Without any effect on the tests: {', '.join(others)}"

    @pytest.hookimpl(trylast=True)
    def pytest_terminal_summary(self, terminalreporter) -> None:
        """List the outages at the end, and tell GitHub about them."""
        lines = list(self.lines())
        if not lines:
            return
        terminalreporter.section("servers that did not answer", yellow=True)
        for line in lines:
            terminalreporter.line(line)
        if os.getenv("GITHUB_ACTIONS"):
            for line in lines:
                # Shown at the top of the run, also to people who do not sign in.
                terminalreporter.line(f"::warning title=No answer::{line}")
        if summary := os.getenv("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as file:
                file.write("### Servers that did not answer\n\n")
                file.writelines(f"- {line}\n" for line in lines)
