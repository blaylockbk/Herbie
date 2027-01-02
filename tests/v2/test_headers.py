"""Files without an index: listing their fields from the start of each message."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from herbie.v2 import DataNotFoundError, SourceUnavailableError, _headers, scan
from herbie.v2._inventory import (
    _eccodes_index,
    _level_text,
    _read_eccodes,
    _step_text,
    read_remote_headers,
    threshold,
)
from herbie.v2._scan import _web_address
from herbie.v2._sources import GribSource

from .conftest import fake_message

eccodes = pytest.importorskip("eccodes")

PATH = "/main/fake.2026122212.f06.grib2"
TMP, UGRD, VGRD, ETSRG = (0, 0, 0), (0, 2, 2), (0, 2, 3), (10, 3, 193)


def message(variable=TMP, level=2, *, step=6, values=2000, edition=2) -> bytes:
    """Make a real GRIB message with incompressible data."""
    handle = eccodes.codes_grib_new_from_samples(f"regular_ll_sfc_grib{edition}")
    try:
        if edition == 2:
            eccodes.codes_set(handle, "centre", "kwbc")
            keys = ("discipline", "parameterCategory", "parameterNumber")
            for key, value in zip(keys, variable, strict=True):
                eccodes.codes_set(handle, key, value)
            eccodes.codes_set(handle, "typeOfLevel", "heightAboveGround")
            eccodes.codes_set(handle, "level", level)
            eccodes.codes_set(handle, "forecastTime", step)
            eccodes.codes_set(handle, "Ni", values // 10)
            eccodes.codes_set(handle, "Nj", 10)
            eccodes.codes_set(handle, "bitsPerValue", 16)
            data = [(i * 7919 + level) % 65521 for i in range(values)]
            eccodes.codes_set_values(handle, [float(v) for v in data])
        return eccodes.codes_get_message(handle)
    finally:
        eccodes.codes_release(handle)


def pair(first: bytes, second: bytes) -> bytes:
    """Pack two fields in one message, as NCEP does with U and V."""
    position = 16
    while second[position + 4] != 4:  # Sections 1 and 3 are shared.
        position += int.from_bytes(second[position : position + 4], "big")
    body = first[16:-4] + second[position:]
    return first[:8] + (16 + len(body)).to_bytes(8, "big") + body


@pytest.fixture
def publish(server, tmp_path):
    """Return a function that serves a file and checks how it is read."""

    def run(data: bytes) -> pl.DataFrame:
        server.files[PATH] = data
        local = tmp_path / "whole.grib2"
        local.write_bytes(data)
        url = server.url + PATH
        found = read_remote_headers(url, len(data))
        expected = _read_eccodes(_eccodes_index(local), url)
        assert found.equals(expected)
        for start, end in found.select("start_byte", "end_byte").rows():
            assert data[start : start + 4] == b"GRIB"
            assert data[end - 3 : end + 1] == b"7777"
        return found

    return run


def test_the_same_as_an_index_of_the_whole_file(publish):
    """Names, levels, times and byte ranges are those of the real file."""
    found = publish(message() + message(level=80, step=7) + message(ETSRG, 0))
    assert found["param"].to_list() == ["2t", "t", "etsrg"]
    assert found["variable"].to_list() == ["TMP", "TMP", "ETSRG"]
    levels = ["2 m above ground", "80 m above ground", "0 m above ground"]
    assert found["level"].to_list() == levels


@pytest.mark.parametrize(
    ("kind", "first", "second", "text"),
    [
        ("isobaricInhPa", (0, 101320), None, "1013.2 mb"),
        ("isobaricInPa", (0, 1), None, "0.01 mb"),
        ("pressureFromGroundLayer", (0, 18000), (0, 0), "180-0 mb above ground"),
        ("depthBelowLandLayer", (1, 1), (1, 4), "0.1-0.4 m below ground"),
        ("depthBelowLand", (0, 0), None, "0 m underground"),
        ("sigmaLayer", (2, 33), (0, 1), "0.33-1 sigma layer"),
        (
            "potentialVorticity",
            (9, 1000 - 2**31),
            None,
            "PV=-1e-06 (Km^2/kg/s) surface",
        ),
        ("isothermal", (0, 263), None, "263 K level"),
        ("surface", (0, 2), None, "surface"),
        ("middleCloudTop", None, None, "middle cloud top level"),
        ("cloudBase", None, None, "cloud base"),
        ("lowCloudLayer", None, None, "low cloud layer"),
        ("isobaricInhPa", None, None, "7 mb"),
        ("isobaricInPa", None, None, "0.07 mb"),
    ],
)
def test_levels_are_written_as_in_the_index_files_of_noaa(kind, first, second, text):
    """With all digits, and in mb. The last two are GRIB1, which has only ``level``."""
    keys = {"level": "7" if first is None and "isobaric" in kind else "0"}
    for which, surface in (("First", first), ("Second", second)):
        if surface:
            keys[f"scaleFactorOf{which}FixedSurface"] = str(surface[0])
            keys[f"scaledValueOf{which}FixedSurface"] = str(surface[1])
    assert _level_text(keys.get, kind) == text


def test_a_damaged_file_does_not_spoil_the_next(tmp_path):
    """Older versions of ecCodes then find nothing in good files."""
    good, bad = tmp_path / "good.grib2", tmp_path / "bad.grib2"
    good.write_bytes(message() + message(UGRD, 10))
    bad.write_bytes(fake_message(1))
    for _ in range(2):
        with pytest.raises(RuntimeError, match="ecCodes"):
            _eccodes_index(bad)
        assert len(_eccodes_index(good).splitlines()) == 2


def test_two_fields_in_one_message(publish):
    """The second field is found, although it comes after the data of the first."""
    both = pair(message(UGRD, 10), message(VGRD, 10))
    found = publish(message() + both + message(level=80))
    assert found["param"].to_list() == ["2t", "10u", "10v", "t"]
    assert found["grib_message"].to_list() == [1, 2, 2, 3]


def test_bulletin_headings_and_padding(publish):
    """Text before a message, and zeros at the end, are skipped."""
    heading = b"\x01\r\r\n001\r\r\nOUUS41 KWNO 231200\r\r\n"
    data = b"".join(heading + message(level=level) for level in (2, 3, 4))
    assert publish(data + bytes(300)).height == 3


@pytest.mark.parametrize("parts", [2, 5, 8])
def test_large_files_are_read_in_parts(publish, server, monkeypatch, parts):
    """The parts fit together, wherever a message happens to begin."""
    monkeypatch.setattr(_headers, "_PART", 1)
    monkeypatch.setattr(_headers, "MAX_PARTS", parts)
    monkeypatch.setattr(_headers, "_LARGE", 3000)
    data = b"".join(message(level=n, values=500 + 90 * n) for n in range(2, 32))
    assert publish(data).height == 30


def test_data_that_looks_like_a_message(publish, monkeypatch):
    """A part that starts reading at a wrong place is read again."""
    monkeypatch.setattr(_headers, "_PART", 1)
    monkeypatch.setattr(_headers, "MAX_PARTS", 2)
    trap = bytearray(message(level=3, values=8000))
    inner = message(level=99, values=100)
    middle = len(trap) // 2 + 500
    trap[middle : middle + len(inner)] = inner
    assert publish(message() + bytes(trap) + message(level=4)).height == 3


def test_what_cannot_be_read_says_why(server, monkeypatch):
    """The user then has to download the whole file."""
    url = server.url + PATH

    def read(data: bytes):
        server.files[PATH] = data
        return read_remote_headers(url, len(data))

    with pytest.raises(DataNotFoundError, match="not a complete GRIB2"):
        read(message(edition=1))
    with pytest.raises(DataNotFoundError, match="does not start with"):
        read(b"<html>page not found</html>" * 50)
    with pytest.raises(ValueError, match="Damaged"):
        read(message()[:16] + bytes(3000))
    monkeypatch.setattr(_headers, "MAX_REQUESTS", 12)
    monkeypatch.setattr(_headers, "_LARGE", 5000)
    with pytest.raises(DataNotFoundError, match="about 20 large messages"):
        read(message() * 20)
    server.faults[PATH] = ["ignore-range"]
    with pytest.raises(SourceUnavailableError, match="parts of a file"):
        read(message())


def test_searching_and_downloading_without_an_index(fake, server):
    """A model whose files have no index works like any other."""
    messages = [message(), message(UGRD, 10), message(level=80)]
    server.files[PATH] = b"".join(messages)
    model = fake.ncep()
    model.SOURCES["main"] = GribSource(server.url + PATH, index_suffixes=[])
    assert model.inventory(":TMP:80 m above ground").height == 1  # Translated.
    assert model.inventory(pl.col("variable") == "TMP").height == 2
    assert "80 m above ground" in repr(model.contents())
    assert model.idx_source == "headers"
    assert model.download(":10u:").read_bytes() == messages[1]


def test_a_file_is_scanned_only_once(fake, server):
    """The result is saved, and used as long as the file is the same."""
    server.files[PATH] = message() + message(UGRD, 10) + message(level=80)

    def look(**options) -> tuple[pl.DataFrame, int]:
        """Return the inventory, and how many parts of the file were read."""
        model = fake.ncep(**options)
        model.SOURCES["main"] = GribSource(server.url + PATH, index_suffixes=[])
        server.requests.clear()
        return model.inventory(), server.count("GET")[PATH]

    first, requests = look()
    assert first.height == 3
    assert requests
    again, requests = look()
    assert again.equals(first)
    assert not requests
    assert look(overwrite=True)[1]

    (saved,) = fake.ncep().local_path.parent.glob("*")
    assert saved.name.endswith(".scan.index")
    saved.write_text("not a scan", encoding="utf-8")
    assert look()[1], "a damaged result is made again"
    assert not look()[1]

    server.files[PATH] += message(level=100)
    changed, requests = look()
    assert (changed.height, bool(requests)) == (4, True), "the file has changed"


def test_when_a_saved_scan_is_not_used(server, tmp_path):
    """A new file can have the same size as the old one."""
    server.files[PATH] = data = message() * 2
    saved = tmp_path / "folder" / "x.scan.index"

    def scan(path: Path, modified: str) -> int:
        server.requests.clear()
        url = server.url + PATH
        found = read_remote_headers(url, len(data), save_to=path, modified=modified)
        assert found.height == 2
        return server.count("GET")[PATH]

    assert scan(saved, "Monday")
    assert not scan(saved, "Monday")
    assert scan(saved, "Tuesday")
    blocked = tmp_path / "file"
    blocked.write_bytes(b"")
    assert scan(blocked / "x.scan.index", ""), "not being able to save is no error"


def test_scan_shows_the_file_and_not_its_index(fake, server):
    """A field that the index does not have is found, and nothing is saved."""
    first, second = message(), message(UGRD, 10)
    server.files[PATH] = first + second
    server.files[f"{PATH}.idx"] = b"1:0:d=2026122212:TMP:2 m above ground:6 hour fcst:"
    model = fake.ncep()
    assert model.inventory().height == 1
    assert model.scan()["param"].to_list() == ["2t", "10u"]
    assert model.scan(":UGRD:").height == 1
    missing = model.scan().join(model.inventory(), on="start_byte", how="anti")
    assert missing["start_byte"].to_list() == [len(first)]
    assert not list(model.save_dir.rglob("*.index"))

    server.requests.clear()
    model.scan()
    assert server.count("GET")[PATH], "it is read again each time"
    assert model.inventory().height == 1, "the index is still used"


def test_scan_reads_the_saved_file_if_there_is_one(fake, server):
    """No server is asked, and no index is made."""
    server.files[PATH] = message() + message(UGRD, 10)
    model = fake.ncep()
    path = model.download()
    server.requests.clear()
    found = fake.ncep().scan()
    assert found["param"].to_list() == ["2t", "10u"]
    assert found["source"].unique().to_list() == [str(path)]
    assert not server.requests


def test_scan_remembers_a_file_without_an_index(fake, server):
    """The inventory then need not read all of it once more."""
    server.files[PATH] = message() + message(UGRD, 10)
    model = fake.ncep(priority="main")
    model.SOURCES["main"] = GribSource(server.url + PATH, index_suffixes=[])
    model.scan()
    server.requests.clear()
    assert model.inventory().height == 2
    assert not server.count("GET")[PATH]


def test_scan_any_file(server, tmp_path, capsys):
    """An address or a path is enough."""
    data = message() + pair(message(UGRD, 10), message(VGRD, 10))
    server.files["/some/file"] = data
    local = tmp_path / "file.grib2"
    local.write_bytes(data)
    remote = scan(f"{server.url}/some/file")
    assert remote["param"].to_list() == ["2t", "10u", "10v"]
    for file in (local, str(local)):
        assert scan(file).drop("source").equals(remote.drop("source"))
    assert scan(local, ":10v:").height == 1
    assert scan(local, "nothing", verbose=False).is_empty()
    assert [path.name for path in tmp_path.iterdir()] == ["file.grib2"]


def test_what_cannot_be_scanned(fake, server, tmp_path):
    """The error tells which file it was, and why."""
    server.files["/page"] = b"<html>not a file</html>" * 50
    server.files["/cut"] = (message() + message(UGRD, 10))[:-500]
    with pytest.raises(DataNotFoundError, match="/page could not be listed: It does"):
        scan(f"{server.url}/page")
    with pytest.raises(DataNotFoundError, match="There is no file .*/missing"):
        scan(f"{server.url}/missing")
    with pytest.raises(FileNotFoundError):
        scan(tmp_path / "missing.grib2")
    with pytest.raises(DataNotFoundError, match="No GRIB file found"):
        fake.ncep().scan()
    with pytest.warns(UserWarning, match="ends before its last field is complete"):
        assert scan(f"{server.url}/cut").height == 2


@pytest.mark.parametrize(
    ("address", "url"),
    [
        ("s3://bucket/a/b.grib2", "https://bucket.s3.amazonaws.com/a/b.grib2"),
        ("gs://bucket/a/b", "https://storage.googleapis.com/bucket/a/b"),
        ("https://x.org/a", "https://x.org/a"),
        ("a/b.grib2", "a/b.grib2"),
    ],
)
def test_addresses_of_buckets(address, url):
    """Public buckets are read through their web address."""
    assert _web_address(address) == url


def test_a_missing_file_is_still_missing(fake, server):
    """Without a file there is nothing to read, and the usual error says so."""
    with pytest.raises(DataNotFoundError, match="No index found"):
        fake.ncep().inventory()


@pytest.mark.parametrize(
    ("kind", "lower", "upper", "text"),
    [
        (3, (2, 254), (None, None), "> 2.54"),
        (0, (0, 5), (None, None), "< 5"),
        (4, (None, None), (1, 5), "< 0.5"),
        (2, (0, 1), (0, 3), "1 to 3"),
        (1, (None, None), (None, 7), "> 7"),
        (1, (None, None), (None, None), None),
    ],
)
def test_thresholds(kind, lower, upper, text):
    """Limits that are marked as missing are no numbers; one is 2147483647."""
    missing = str(2**31 - 1)
    values = {"probabilityType": str(kind)}
    for name, (factor, value) in {"Lower": lower, "Upper": upper}.items():
        values[f"scaleFactorOf{name}Limit"] = missing if factor is None else str(factor)
        values[f"scaledValueOf{name}Limit"] = missing if value is None else str(value)
    assert threshold(values.get) == text


@pytest.mark.parametrize(
    ("first", "length", "text"),
    [("6", None, "from ecCodes"), ("-2147483647", "23", "-1-22")],
)
def test_periods_that_began_before_the_run(first, length, text):
    """The first day of an air quality forecast starts at -1 h, not in 1958."""
    values = {"forecastTime": first, "lengthOfTimeRange": length}
    assert _step_text((values | {"stepRange": "from ecCodes"}).get) == text


@pytest.mark.parametrize(
    ("suffixes", "advice"),
    [([], "Download the whole file"), ([".idx"], "The file exists without an index")],
)
def test_why_the_fields_cannot_be_listed(fake, server, monkeypatch, suffixes, advice):
    """The file is there, so the message says how to use it all the same."""
    monkeypatch.setattr(_headers, "MAX_REQUESTS", 5)
    monkeypatch.setattr(_headers, "_LARGE", 5000)
    server.files[PATH] = message() * 20
    model = fake.ncep(priority="main")
    model.SOURCES["main"] = GribSource(server.url + PATH, index_suffixes=suffixes)
    with pytest.raises(DataNotFoundError) as caught:
        model.inventory()
    text = " ".join([str(caught.value), *getattr(caught.value, "__notes__", [])])
    assert advice in text
    assert "about 20 large messages" in text
    assert model.download().read_bytes() == server.files[PATH]
    assert model.inventory().height == 20


def test_no_file_at_a_source_without_an_index(fake, server):
    """The address of the file is what is missing, not that of an index."""
    model = fake.ncep()
    for name in model.SOURCES:
        model.SOURCES[name] = GribSource(f"{server.url}/{name}", index_suffixes=[])
    with pytest.raises(DataNotFoundError, match="^No GRIB file found"):
        model.inventory()


def test_reading_headers_shows_progress(fake, server, monkeypatch):
    """It can take a while, so it says how far it is."""
    said = []
    monkeypatch.setattr("rich.status.Status.update", lambda _, text: said.append(text))
    server.files[PATH] = message() * 3
    model = fake.ncep(verbose=True)
    model.SOURCES["main"] = GribSource(server.url + PATH, index_suffixes=[])
    assert model.inventory().height == 3
    assert "3 messages, 100%" in said[-1]


@pytest.mark.parametrize("length", [0, 8, 15, 30])
def test_a_message_with_a_wrong_length(server, length):
    """One of 0 bytes must not be read again and again for ever."""
    server.files["/a"] = b"GRIB\0\0\0\x02" + length.to_bytes(8, "big") + bytes(3000)
    with pytest.raises(ValueError, match="Damaged GRIB message at byte 0"):
        _headers.read_headers(f"{server.url}/a", 3016)


@pytest.mark.parametrize("keep", [16, 18, 20, 30, 100])
def test_a_file_that_ends_in_its_first_message(fake, server, keep):
    """The error says what is wrong, and is one that Herbie knows."""
    server.files[PATH] = message()[:keep]
    with pytest.raises(DataNotFoundError) as caught:
        fake.ncep().inventory()
    assert "Damaged GRIB message" in " ".join(caught.value.__notes__)


def test_a_field_without_its_grid(server):
    """Section 4 needs the one before it."""
    section = (40).to_bytes(4, "big") + b"\x04" + bytes(35)
    length = (16 + len(section) + 4).to_bytes(8, "big")
    server.files["/a"] = b"GRIB\0\0\0\x02" + length + section + b"7777"
    with pytest.raises(ValueError, match="Damaged"):
        _headers.read_headers(f"{server.url}/a", len(server.files["/a"]))
