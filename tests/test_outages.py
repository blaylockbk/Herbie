"""The tools of the tests: no internet without ``live``, and outages are reported."""

from __future__ import annotations

import http.client
import urllib.error
import urllib.request

import pytest
import requests

from . import outages
from .outages import ServerDidNotAnswer, Traffic, explain, watch

URL = "https://a.example/file"


@pytest.fixture
def run(pytester, monkeypatch):
    """Return a function that runs some tests in their own pytest, with our plugin."""
    for name in ("GITHUB_ACTIONS", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(outages, "TRAFFIC", Traffic())
    pytester.makeini("[pytest]\nmarkers = live: real servers\n")

    def start(code: str):
        header = (
            "import pytest, requests\n"
            "from tests.outages import ServerDidNotAnswer, watch\n"
        )
        pytester.makepyfile(header + code)
        return pytester.runpytest_inprocess(
            "-p", "no:cacheprovider", plugins=[outages.OutageReporter()]
        )

    return start


OUTAGES = """
@pytest.mark.live
@pytest.mark.parametrize("model", ["hrrr", "gfs"])
def test_silent(model):
    raise requests.ConnectTimeout("https://a.example/x: timed out")

@pytest.mark.live
def test_hidden():
    try:
        raise ServerDidNotAnswer("https://b.example/x", "HTTP 503")
    except requests.RequestException as error:
        raise RuntimeError("Processing failed") from error
"""


def test_outages_skip_live_tests_and_are_listed(run):
    """Also if Herbie raised another error because of it."""
    result = run(OUTAGES)
    result.assert_outcomes(skipped=3)
    result.stdout.fnmatch_lines(
        [
            "*servers that did not answer*",
            "a.example: timed out. This skipped 2 tests: hrrr, gfs",
            "b.example: HTTP 503. This skipped 1 test: test_hidden",
        ]
    )


def test_github_shows_the_outages(run, monkeypatch, tmp_path):
    """As notes on the run, and in its summary."""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    result = run(OUTAGES)
    result.stdout.fnmatch_lines(["::warning title=No answer::a.example: timed out.*"])
    assert "- b.example: HTTP 503" in (tmp_path / "summary.md").read_text("utf-8")


def test_real_failures_still_fail(run):
    """A missing file is not an outage, and offline tests have none at all."""
    result = run(
        """
@pytest.mark.live
def test_missing_file():
    assert not "a file"

@pytest.mark.live
def test_not_found():
    response = requests.Response()
    response.status_code = 404
    response.raise_for_status()

def test_offline():
    raise requests.ConnectionError("this test has no marker")
"""
    )
    result.assert_outcomes(failed=3)
    assert "did not answer" not in result.stdout.str()


def test_outages_without_a_skipped_test_are_listed_too(run):
    """Herbie found the file with another try or on another server."""
    outages.TRAFFIC.failed("https://c.example/x", "HTTP 503")
    result = run("def test_fine(): pass")
    result.assert_outcomes(passed=1)
    result.stdout.fnmatch_lines(
        ["Without any effect on the tests: c.example (1x HTTP 503)"]
    )


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (requests.ConnectTimeout(f"{URL} timed out"), "a.example: timed out"),
        (requests.exceptions.SSLError(URL), "a.example: bad certificate"),
        (requests.exceptions.ProxyError(URL), "a.example: refused by the proxy"),
        (requests.ConnectionError(URL), "a.example: no connection"),
        (ServerDidNotAnswer(URL, "HTTP 503"), "a.example: HTTP 503"),
        (ValueError("a mistake"), None),
        (None, None),
    ],
)
def test_what_counts_as_an_outage(error, expected):
    """And how it is described."""
    assert explain(error) == expected


@pytest.mark.parametrize(
    ("status", "outage"), [(404, False), (403, False), (503, True)]
)
def test_statuses(status, outage):
    """Only those that mean "not now"."""
    response = requests.Response()
    response.status_code, response.url = status, URL
    error = requests.HTTPError(f"{status} for {URL}", response=response)
    assert (explain(error) == f"a.example: HTTP {status}") is outage


@pytest.fixture
def send(monkeypatch):
    """Return a function that sends a request which has a given result."""
    traffic = Traffic()
    monkeypatch.setattr(outages, "TRAFFIC", traffic)
    sent = []

    def start(result, url=URL):
        def fake(adapter, request, **options):
            sent.append(options)
            if isinstance(result, Exception):
                raise result
            response = requests.Response()
            response.status_code = result
            return response

        monkeypatch.setattr(outages, "_real_send", fake)
        try:
            traffic.send(None, requests.Request("GET", url).prepare(), timeout=30)
        except requests.RequestException as error:
            return error
        return None

    start.traffic, start.sent = traffic, sent
    return start


def test_a_dead_server_is_left_alone_for_a_while(send, monkeypatch):
    """Otherwise each file of it would cost the time of a whole timeout."""
    clock = [0.0]
    monkeypatch.setattr(outages.time, "monotonic", lambda: clock[0])
    for _ in range(outages.GIVE_UP_AFTER + 2):
        send(requests.ConnectTimeout())
    assert len(send.sent) == outages.GIVE_UP_AFTER
    assert send(200, "https://other.example/") is None
    clock[0] = outages.ASK_AGAIN_AFTER + 1
    assert send(200) is None
    assert send(200) is None
    assert send.traffic.failures["a.example"].total() == outages.GIVE_UP_AFTER + 2


def test_connecting_does_not_take_long(send):
    """But the answer may."""
    send(200)
    assert send.sent[0]["timeout"] == (outages.CONNECT_TIMEOUT, 30)


def test_watching_for_answers_that_v1_hides(send):
    """Only of this thread, and without those that came with another try."""
    with watch() as unanswered:
        send(503, URL + "1")
        send(503, URL + "2")
        send(200, URL + "2")
        send(404, URL + "3")
    send(503, URL + "4")
    assert unanswered == {URL + "1": "HTTP 503"}


# ── No internet ────────────────────────────────────────────────────────────


def test_a_test_that_wants_the_internet_fails(refused_addresses):
    """Whichever way it tries, and also if Herbie hides the error."""
    with pytest.raises(requests.ConnectionError, match="no internet"):
        requests.get(URL, timeout=1)
    with pytest.raises((urllib.error.URLError, OSError)):
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(URL)
    with pytest.raises(OSError, match="no internet"):
        http.client.HTTPSConnection("b.example").connect()
    assert refused_addresses == [URL, "a.example", "b.example"]
    refused_addresses.clear()  # Or this test fails.


def test_the_fake_internet(web):
    """Files are at their real address, and all others are missing."""
    web[URL] = b"0123456789"
    assert requests.get(URL, timeout=1).content == b"0123456789"
    part = requests.get(URL, headers={"Range": "bytes=2-4"}, timeout=1)
    assert (part.status_code, part.content) == (206, b"234")
    assert requests.head(URL, timeout=1).headers["Content-Length"] == "10"
    assert requests.get(URL + "s", timeout=1).status_code == 404
    assert requests.get("https://b.example/file", timeout=1).status_code == 404
    assert web.asked("GET") == [URL, URL, URL + "s", "https://b.example/file"]

    web.fail(URL, "503", "drop")
    assert requests.get(URL, timeout=1).status_code == 503
    with pytest.raises(requests.exceptions.ChunkedEncodingError):
        requests.get(URL, timeout=1)
    assert requests.get(URL, timeout=1).ok

    web.take_down("a.example", requests.ConnectTimeout("down"))
    with pytest.raises(requests.ConnectTimeout, match="down"):
        requests.get(URL, timeout=1)
