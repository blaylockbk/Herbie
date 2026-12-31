"""Which file Herbie finds, and on which server."""

from __future__ import annotations

import logging

import pandas as pd
import pytest
import requests

from herbie import Herbie

from .conftest import HRRR_AWS, HRRR_GOOGLE, RUN

SIGNING = "https://planetarycomputer.microsoft.com/api/sas/v1/sign"
AWS = "noaa-hrrr-bdp-pds.s3.amazonaws.com"


def test_true_if_the_file_exists(H):
    """``if H:`` tells if there is a file."""
    assert H
    assert (H.grib_source, H.idx_source) == ("aws", "aws")
    missing = Herbie("2024-01-02", model="hrrr")
    assert not missing
    assert (missing.grib, missing.grib_source) == (None, None)
    assert (missing.idx, missing.idx_source) == (None, None)


def test_dates_can_be_given_in_several_ways(hrrr_file):
    """A run and a lead time, or a valid time and a lead time."""
    given = Herbie("2024-01-01 06:00", model="HRRR", fxx=0)
    valid = Herbie(valid_date="2024-01-01 06:00", model="hrrr", fxx="0h")
    assert given.grib == valid.grib == HRRR_AWS
    later = Herbie(valid_date="2024-01-02 06:00", model="hrrr", fxx="6h")
    assert (later.date, later.fxx) == (pd.Timestamp("2024-01-02"), 6)
    with pytest.raises(ValueError, match="`date` or `valid_date`"):
        Herbie(model="hrrr")


@pytest.mark.parametrize(
    "wrong", [{"date": "2100-01-01"}, {"date": RUN, "product": "no_such_product"}]
)
def test_mistakes_are_refused(wrong):
    """A run in the future, and a product that does not exist."""
    with pytest.raises(AssertionError, match="future|must be one of"):
        Herbie(wrong.pop("date"), model="hrrr", **wrong)


def test_the_old_name_of_ifs():
    """``ecmwf`` is now called ``ifs``."""
    with pytest.warns(DeprecationWarning, match="model='ifs'"):
        assert Herbie(RUN, model="ecmwf").model == "ifs"


def test_the_message_says_what_was_found(hrrr_file, capsys):
    """One line, unless ``verbose=False``."""
    H = Herbie(RUN, model="hrrr", verbose=True)
    found = capsys.readouterr().out
    assert "Found" in found
    assert "aws" in found
    Herbie("2024-01-02", model="hrrr", verbose=True)
    assert "Did not find" in capsys.readouterr().out
    assert "HRRR" in repr(H)
    assert "HRRR:sfc" in str(H)
    H.help()
    assert "High-Resolution Rapid Refresh" in capsys.readouterr().out
    H.tell_me_everything()
    assert "self.grib_source=aws" in capsys.readouterr().out


# ── Several servers ────────────────────────────────────────────────────────


def test_the_first_server_with_the_file_is_used(web, hrrr_file):
    """In the order of the template, or of ``priority``."""
    web[HRRR_GOOGLE] = hrrr_file.body
    assert Herbie(RUN, model="hrrr").grib_source == "aws"
    H = Herbie(RUN, model="hrrr", priority=["google", "aws"])
    # The index is found on its own, also on another server.
    assert (H.grib_source, H.idx_source) == ("google", "aws")
    assert not Herbie(RUN, model="hrrr", priority="nomads")


def test_nomads_is_not_asked_for_old_runs(web):
    """It keeps files for some days, and blocks who asks too often."""
    Herbie(RUN, model="hrrr", priority=["aws", "nomads"])
    assert not [url for _, url in web.requests if "nomads" in url]


@pytest.mark.parametrize(
    "error", [requests.exceptions.SSLError, requests.ConnectTimeout]
)
def test_a_server_that_fails_is_skipped(web, hrrr_file, caplog, error):
    """The others may have the file (#246), and the log tells what happened."""
    web[HRRR_GOOGLE] = hrrr_file.body
    web[HRRR_GOOGLE + ".idx"] = web[HRRR_AWS + ".idx"]
    web.take_down(AWS, error("self-signed certificate"))
    with caplog.at_level(logging.WARNING, logger="herbie.core"):
        H = Herbie(RUN, model="hrrr", priority=["aws", "google"])
    assert (H.grib_source, H.idx_source) == ("google", "google")
    assert "'aws'" in caplog.text


def test_nothing_is_found_if_all_servers_fail(web, hrrr_file):
    """No error, as if there were no file."""
    web.take_down(AWS, requests.ConnectionError("network is unreachable"))
    H = Herbie(RUN, model="hrrr", priority="aws")
    assert (H.grib, H.grib_source, H.idx) == (None, None, None)


def test_control_c_stops_the_search(web, hrrr_file):
    """It is not mistaken for a server that fails."""
    web.take_down(AWS, KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        Herbie(RUN, model="hrrr")


# ── Azure ──────────────────────────────────────────────────────────────────


@pytest.fixture
def signing(monkeypatch):
    """Answer requests to the signing service with ``signing.answer``."""

    class Service:
        asked: list[str] = []  # noqa: RUF012

        @staticmethod
        def answer(url):
            response = requests.Response()
            response.status_code = 200
            response._content = b'{"href": "' + url.encode() + b'?sig=abc"}'
            return response

    service = Service()
    service.asked = []
    get = requests.get

    def fake_get(url, **options):
        if not url.startswith(SIGNING):
            return get(url, **options)
        assert options["timeout"], "A silent service would stop Herbie for good."
        address = url.split("href=")[-1]
        service.asked.append(address)
        return service.answer(address)

    monkeypatch.setattr(requests, "get", fake_get)
    return service


def _reply(body: bytes, status=200):
    response = requests.Response()
    response.status_code, response._content = status, body
    return response


def test_files_on_azure_are_signed(web, signing, hrrr_file):
    """The address with its signature is the one that is used."""
    azure = HRRR_AWS.replace(AWS, "noaahrrr.blob.core.windows.net/hrrr")
    web[azure] = hrrr_file.body
    H = Herbie(RUN, model="hrrr", priority="azure")
    assert H.grib == f"{azure}?sig=abc"
    # Only the address of the index, as that of the file is not used here.
    signing.asked.clear()
    H.find_idx()
    assert signing.asked == [f"{azure.removesuffix('.grib2')}.grib2.idx"]


@pytest.mark.parametrize(
    "answer",
    [
        _reply(b'{"msg": "rate limited"}'),
        _reply(b"{}"),
        _reply(b"<html>Blocked</html>"),
        _reply(b"", 503),
    ],
    ids=["no-href", "empty", "not-json", "busy"],
)
def test_azure_is_skipped_without_a_signature(signing, hrrr_file, answer):
    """This once stopped the whole search."""
    signing.answer = lambda url: answer
    H = Herbie(RUN, model="hrrr", priority=["azure", "aws"])
    assert (H.grib_source, H.idx_source) == ("aws", "aws")
    with pytest.raises((ValueError, requests.HTTPError)):
        H._sign_azure_url("https://x.blob.core.windows.net/y")


# ── Files on this computer ─────────────────────────────────────────────────

LOCAL = {
    "hrrr": ("2024-08-10", "sfc", "index next to the file"),
    "gfs": ("2024-08-08", "pgrb2.0p25", "a file name without an extension"),
    "ifs": ("2024-08-05", "oper", "an index with another extension"),
    "rtma": ("2024-08-05", "anl", "another extension"),
}


@pytest.mark.parametrize("model", LOCAL)
def test_downloaded_files_are_used_again(web, model):
    """The file and its index are found without asking any server."""
    date, product, _ = LOCAL[model]
    options = {"model": model, "product": product}
    addresses = Herbie(date, **options)
    for url in addresses.SOURCES.values():
        web[url] = b"GRIB and more"
        base = url.removesuffix(".grib2")
        web[base + addresses.IDX_SUFFIX[0]] = (
            '{"date": "20240805", "time": "0000", "step": "0", "param": "2t", '
            '"_offset": 0, "_length": 13}'
            if model == "ifs"
            else "1:0:d=2024080500:TMP:2 m above ground:anl:"
        )
    H = Herbie(date, **options)
    H.download()
    assert len(H.inventory()) == 1

    web.requests.clear()
    again = Herbie(date, **options)
    assert (again.grib_source, again.idx_source) == ("local", "local")
    assert again.inventory().start_byte.tolist() == [0]
    assert not web.requests

    fresh = Herbie(date, **options, overwrite=True)
    assert fresh.grib_source != "local"
