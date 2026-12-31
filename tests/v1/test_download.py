"""Downloading whole files and parts of them, also when servers misbehave."""

from __future__ import annotations

import logging
import socket
import threading
import time
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests

from herbie import Herbie
from herbie.core import download_with_requests

from ..fake_grib import (
    HGT_500,
    LAND,
    OROG,
    RH_2M,
    TMP_2M,
    TMP_500,
    UGRD_10M,
    VGRD_10M,
)
from .conftest import HRRR_AWS, HRRR_GOOGLE, RUN
from .test_index import SUBMESSAGES


def test_a_whole_file(H, hrrr_file, save_dir):
    """It is saved with the name that it has on the server."""
    file = H.download()
    assert file == save_dir / "hrrr" / "20240101" / "hrrr.t06z.wrfsfcf00.grib2"
    assert file.read_bytes() == hrrr_file.body


@pytest.mark.parametrize(
    ("search", "fields", "requests_sent"),
    [
        ("TMP:2 m", [TMP_2M], 1),
        (":(?:U|V)GRD:10 m", [UGRD_10M, VGRD_10M], 1),
        (":500 mb:", [HGT_500, TMP_500], 1),
        (":TMP:", [TMP_500, TMP_2M], 1),
        (":(?:HGT:500|RH|LAND)", [HGT_500, RH_2M, LAND], 3),
        # The last message ends where the file ends, also after others (#496).
        ("LAND", [LAND], 1),
        ("surface", [OROG, LAND], 1),
    ],
)
def test_a_part_of_a_file(web, H, hrrr_file, search, fields, requests_sent):
    """It has exactly these messages, and neighbours are downloaded together."""
    H.inventory()
    web.requests.clear()
    file = H.download(search)
    assert file.read_bytes() == hrrr_file.of(*fields)
    assert file.name.startswith("subset_")
    assert len(web.asked("GET")) == requests_sent


@pytest.mark.parametrize("search", ["TMP:2 m", ":(?:HGT:500|RH)", "surface"])
def test_a_part_of_a_local_file(web, H, hrrr_file, search):
    """It is not downloaded a second time."""
    H.download()
    remote = Herbie(RUN, model="hrrr", overwrite=True)
    remote.inventory()
    local = Herbie(RUN, model="hrrr")
    assert local.grib_source == "local"
    web.requests.clear()
    body = local.download(search).read_bytes()
    assert not web.requests
    assert body == remote.download(search, overwrite=True).read_bytes()


@pytest.mark.parametrize("search", [None, "TMP:2 m"])
def test_existing_files_are_only_replaced_if_asked(hrrr_file, search):
    """For whole files and for parts."""
    file = Herbie(RUN, model="hrrr").download(search)
    complete = file.read_bytes()
    file.write_bytes(b"old")
    assert Herbie(RUN, model="hrrr").download(search).read_bytes() == b"old"
    H = Herbie(RUN, model="hrrr")
    assert H.download(search, overwrite=True).read_bytes() == complete


@pytest.mark.xfail(
    raises=requests.exceptions.MissingSchema,
    strict=True,
    reason="H.grib is the local file after a download, but H.grib_source is not",
)
def test_the_same_object_can_download_again(H):
    """A mistake in v1: it takes the path of the local file for an address."""
    H.download()
    H.download(overwrite=True)


def test_another_folder(H, tmp_path):
    """``save_dir`` also works for a single download."""
    file = H.download("TMP:2 m", save_dir=tmp_path / "other")
    assert file.is_relative_to(tmp_path / "other" / "hrrr")


def test_another_server(web, H, hrrr_file):
    """``source`` replaces the server that was found."""
    web[HRRR_GOOGLE] = hrrr_file.body
    H.download(source="google")
    assert web.asked("GET") == [HRRR_GOOGLE]


def test_the_messages_show_the_progress(H, capsys):
    """What was asked for, and where it was saved."""
    H.download("TMP:2 m", verbose=True)
    assert "Saved the subset" in capsys.readouterr().out
    H.download(verbose=True)
    out = capsys.readouterr().out
    assert "100.00%" in out or "Download Progress" in out
    assert "Success" in out
    H.download(verbose=True, overwrite=False)
    assert "Already have local copy" in capsys.readouterr().out


@pytest.mark.parametrize("search", ["NOTHING:2 m", ":999999 mb"])
def test_a_search_without_a_result(H, save_dir, caplog, search):
    """No file, and no path to a file that is not there (#357)."""
    with caplog.at_level(logging.WARNING, logger="herbie.core"):
        assert H.download(search) is None
    assert "No GRIB messages matched" in caplog.text
    with pytest.raises(ValueError, match="No GRIB messages matched"):
        H.download(search, errors="raise")
    assert not [p for p in save_dir.rglob("*") if p.is_file() and p.suffix != ".idx"]


def test_a_missing_file(caplog):
    """A warning, or an error if asked for."""
    H = Herbie("2024-01-02", model="hrrr")
    with caplog.at_level(logging.WARNING, logger="herbie.core"):
        assert H.download() is None
    assert "GRIB2 file not found" in caplog.text
    with pytest.raises(ValueError, match="GRIB2 file not found"):
        H.download(errors="raise")


def test_a_message_with_two_fields_is_downloaded_once(tmp_path):
    """U and V wind of the RAP and NAM are in one message (#192, #386)."""
    hgt, wind, tmp, last = (bytes([n]) * size for n, size in enumerate((100, 50, 70, 30)))
    H = Herbie("2024-12-29", model="rap")
    H.grib, H.idx = tmp_path / "test.grib2", tmp_path / "test.grib2.idx"
    H.grib_source = H.idx_source = "local"
    H.grib.write_bytes(hgt + wind + tmp + last)
    H.idx.write_text(SUBMESSAGES)
    for search, expected in {
        "UGRD:100 mb": wind,
        "VGRD:100 mb": wind,
        ":[UV]GRD:100 mb": wind,
        ":[UV]GRD:": wind + last,
        ":(?:HGT|UGRD|TMP):100 mb": hgt + wind + tmp,
        ":.GRD:10 m": last,
    }.items():
        file = H.download(search, overwrite=True)
        assert Path(file).read_bytes() == expected, search


# ── Servers that misbehave ─────────────────────────────────────────────────


def no_leftovers(folder):
    """Only the index is kept if a download fails (#535, #551)."""
    return all(p.suffix == ".idx" for p in folder.rglob("*") if p.is_file())


def test_a_lost_connection_leaves_nothing_behind(web, H, hrrr_file, save_dir):
    """The next call must not take half a file for a complete one."""
    web.fail(HRRR_AWS, "drop")
    with pytest.raises(requests.RequestException):
        H.download()
    assert no_leftovers(save_dir)
    assert H.grib == HRRR_AWS
    assert H.download().read_bytes() == hrrr_file.body


def test_a_part_that_fails_leaves_nothing_behind(web, H, hrrr_file, save_dir):
    """Also if the first of two pieces has arrived."""
    H.inventory()
    search = ":(?:HGT:500|RH)"
    get, left = requests.get, [1]

    def second_fails(*args, **options):
        if not left:
            web.fail(HRRR_AWS, "drop")
        else:
            left.pop()
        return get(*args, **options)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(requests, "get", second_fails)
        with pytest.raises(RuntimeError, match="Processing failed"):
            H.download(search)
    assert no_leftovers(save_dir)
    assert H.download(search).read_bytes() == hrrr_file.of(HGT_500, RH_2M)


def test_a_failed_update_keeps_the_old_file(web, H, save_dir):
    """``overwrite=True`` must not cost the file that was there."""
    file = H.download()
    file.write_bytes(b"old")
    web.fail(HRRR_AWS, "drop")
    with pytest.raises(requests.RequestException):
        Herbie(RUN, model="hrrr", overwrite=True).download()
    assert file.read_bytes() == b"old"
    assert not list(save_dir.rglob("*.part"))


@pytest.mark.parametrize("search", [None, "TMP:2 m"])
def test_a_short_answer_is_not_kept(H, save_dir, monkeypatch, search):
    """Some connections end early without an error."""
    H.inventory()
    short = Mock(
        status_code=206 if search else 200,
        headers={"content-length": "999", "Content-Range": "bytes 0-998/5000"},
        content=b"GRIB",
        iter_content=lambda chunk_size: iter([b"GRIB"]),
    )
    monkeypatch.setattr(requests, "get", lambda *a, **k: short)
    with pytest.raises((OSError, RuntimeError), match="Incomplete"):
        H.download(search)
    assert no_leftovers(save_dir)


def test_a_server_that_only_sends_whole_files(web, H, save_dir):
    """Otherwise each piece would be the whole file, and fill the disk (#514)."""
    H.inventory()
    web.fail(HRRR_AWS, "ignore-range")
    with pytest.raises(RuntimeError, match="Range request not honored"):
        H.download("TMP:2 m")
    assert no_leftovers(save_dir)


def test_others_can_read_the_files(H, tmp_path):
    """They have the same permissions as any new file."""
    normal = tmp_path / "normal"
    normal.touch()
    assert H.download().stat().st_mode == normal.stat().st_mode


# ── Timeouts ───────────────────────────────────────────────────────────────


@pytest.fixture
def silent_server():
    """Return the address of a server that accepts connections and never answers."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        accepted: list[socket.socket] = []

        def accept():
            try:
                while True:
                    accepted.append(listener.accept()[0])
            except OSError:
                return

        threading.Thread(target=accept, daemon=True).start()
        yield f"http://127.0.0.1:{listener.getsockname()[1]}/file.grib2"
        for connection in accepted:
            connection.close()


def test_a_silent_server_does_not_stop_herbie(silent_server, tmp_path):
    """The download ends with an error."""
    start = time.monotonic()
    with pytest.raises(requests.Timeout):
        download_with_requests(silent_server, tmp_path / "out.grib2", timeout=0.1)
    assert time.monotonic() - start < 5


def test_every_request_has_a_timeout(H, monkeypatch):
    """To find a file, to read its index, and to download it."""
    seen = []

    def record(function):
        def call(*args, **options):
            seen.append(options.get("timeout"))
            return function(*args, **options)

        return call

    monkeypatch.setattr(requests, "get", record(requests.get))
    monkeypatch.setattr(requests, "head", record(requests.head))
    fresh = Herbie(RUN, model="hrrr", overwrite=True)
    fresh.download("TMP:2 m")
    fresh.download()
    assert len(seen) >= 5
    assert set(seen) == {30}
