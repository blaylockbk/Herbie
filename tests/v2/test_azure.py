"""ECMWF's Azure copy needs a temporary token; NOAA's does not."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
import requests

from herbie.v2 import IFS, DataNotFoundError, SourceUnavailableError, _azure, _http

ECMWF = "https://ai4edataeuwest.blob.core.windows.net/ecmwf/x/oper-fc.grib2"
NOAA = "https://noaahrrr.blob.core.windows.net/hrrr/x.grib2"


class Answer:
    """Stand-in for a token service or blob response."""

    def __init__(self, status: int = 200, body: dict | None = None) -> None:
        self.status_code = status
        self.headers = {"Content-Length": "10"}
        self._body = body

    def raise_for_status(self) -> None:
        """Do what requests does."""
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code))

    def json(self) -> dict:
        """Return the body, or fail as requests does when it is not JSON."""
        if self._body is None:
            raise requests.exceptions.JSONDecodeError("no", "", 0)
        return self._body

    def close(self) -> None:
        """Do nothing."""

    def __enter__(self):
        """Return itself."""
        return self

    def __exit__(self, *_args) -> None:
        """Do nothing."""


@pytest.fixture
def tokens(monkeypatch):
    """Replace the token service; returns the list of requests made to it."""
    made: list[str] = []

    def get(url, **_kwargs):
        made.append(url)
        expiry = datetime.now(UTC) + timedelta(hours=1)
        return Answer(
            body={"token": f"sig=SECRET{len(made)}", "msft:expiry": expiry.isoformat()}
        )

    monkeypatch.setattr(_azure.requests, "get", get)
    monkeypatch.setattr(_azure, "_tokens", {})
    return made


def test_only_the_ecmwf_container_is_signed(tokens):
    """NOAA files on Azure are public, so no token is requested."""
    assert _azure.sign(NOAA) == NOAA
    assert _azure.sign("https://example.test/ecmwf/x") == "https://example.test/ecmwf/x"
    assert not tokens
    assert _azure.sign(ECMWF) == ECMWF + "?sig=SECRET1"


def test_one_token_serves_the_whole_container(tokens):
    """Many files share a token."""
    for i in range(5):
        _azure.sign(f"{ECMWF}{i}")
    assert len(tokens) == 1


def test_an_expiring_token_is_replaced(tokens):
    """A token about to expire is not used."""
    _azure.sign(ECMWF)
    soon = datetime.now(UTC) + timedelta(minutes=2)
    _azure._tokens["ai4edataeuwest", "ecmwf"] = ("sig=OLD", soon)
    assert _azure.sign(ECMWF).endswith("SECRET2")


def test_a_rejected_token_is_renewed_once(tokens, monkeypatch):
    """A 403 leads to one new token, then the request succeeds."""
    sent: list[str] = []

    def request(_method, url, **_kwargs):
        sent.append(url)
        return Answer(403 if len(sent) == 1 else 200)

    monkeypatch.setattr(_http._session, "request", request)
    assert _http.check(ECMWF).exists is True
    assert [u.rpartition("=")[2] for u in sent] == ["SECRET1", "SECRET2"]


def test_a_missing_file_is_missing(tokens, monkeypatch):
    """404 stays "not found" and does not ask for another token."""
    monkeypatch.setattr(_http._session, "request", lambda *_a, **_k: Answer(404))
    assert _http.check(ECMWF).exists is False
    assert len(tokens) == 1


@pytest.mark.parametrize("answer", [Answer(), Answer(body={"no": 1}), Answer(429)])
def test_token_service_problems_are_explained(answer, monkeypatch):
    """No token means "could not check", with a suggestion."""
    monkeypatch.setattr(_azure, "_tokens", {})
    monkeypatch.setattr(_azure.requests, "get", lambda *_a, **_k: answer)
    with pytest.raises(SourceUnavailableError, match="priority="):
        _azure.sign(ECMWF)
    assert _http.check(ECMWF).exists is None


def test_the_token_is_never_shown(tokens, monkeypatch):
    """Displays and errors contain the plain URL only."""
    model = IFS("2026-12-22", step=6, priority="azure", verbose=False)

    def refuse(_method, url, **_kwargs):
        raise requests.ConnectionError(f"failed: {url}")

    monkeypatch.setattr(_http._session, "request", refuse)
    with pytest.raises(SourceUnavailableError) as caught:
        model.inventory()
    monkeypatch.setattr(_http._session, "request", lambda *_a, **_k: Answer())
    model.resolve("all")
    shown = f"{caught.value!r} {model!r} {model._repr_html_()} {model.grib} {model.idx}"
    assert "ai4edataeuwest" in shown
    assert "SECRET" not in shown

    monkeypatch.setattr(_http._session, "request", lambda *_a, **_k: Answer(404))
    with pytest.raises(DataNotFoundError) as missing:
        IFS("2026-12-22", priority="azure").download()
    assert "SECRET" not in str(missing.value)
