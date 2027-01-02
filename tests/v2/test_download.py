"""Downloads against a local server, including servers that misbehave."""

from __future__ import annotations

import gzip
import sys
from contextlib import contextmanager
from io import BytesIO, TextIOWrapper

import polars as pl
import pytest
import requests

from herbie.v2 import DataNotFoundError, HerbieModel, _download, _http
from herbie.v2._download import download_file, download_groups, watching
from herbie.v2._errors import DownloadError, SourceUnavailableError
from herbie.v2._headers import message_length
from herbie.v2._sources import DirectorySource, safe_name

from .conftest import fake_message

MAIN = "/main/fake.2026122212.f06.grib2"
BACKUP = "/backup/fake.2026122212.f06.grib2"


def test_full_download(fake, ncep_file):
    """The local file is byte for byte the remote file."""
    assert fake.ncep().download().read_bytes() == ncep_file


def test_subset_download(fake, ncep_file):
    """Only the matching messages are written."""
    path = fake.ncep().download("TMP")
    assert path.read_bytes() == fake_message(1, 201) + fake_message(5, 205)


def test_second_download_uses_the_local_file(fake, server, ncep_file):
    """A file that is already here is not fetched again."""
    fake.ncep().download("TMP")
    server.requests.clear()
    fake.ncep().download("TMP")
    assert not server.requests


def test_a_program_can_watch_a_download(fake, ncep_file):
    """It hears of the bytes until all are here, and of nothing after that."""
    told = []
    with watching(lambda now, total: told.append((now, total))):
        fake.ncep().download()
        size = len(ncep_file)
        assert max(told) == (size, size)
        told.clear()
        fake.ncep().download()  # It is here already.
    fake.ncep(save_dir=fake.ncep().save_dir / "other").download()
    assert not told


def test_ecmwf_index_replaces_the_extension(fake, ecmwf_file):
    """``x.grib2`` has the index ``x.index``, and ranges are exact."""
    model = fake.ecmwf()
    assert model.inventory().height == 3
    assert model.download("2t").read_bytes() == fake_message(1, 301)


def test_falls_back_to_the_next_source(fake, server):
    """The backup is used when the primary does not have the file."""
    data = fake.add_ncep(BACKUP)
    model = fake.ncep()
    assert model.download().read_bytes() == data
    assert MAIN in server.count("HEAD")


def test_a_file_that_is_read_meanwhile(fake, ncep_file, monkeypatch):
    """Windows does not replace an open file. The same file is as good, others are not."""

    def refuse(part, dest):
        raise PermissionError(5, "Access is denied")

    model = fake.ncep()
    path = model.download(":TMP:")
    data = path.read_bytes()
    monkeypatch.setattr(_download, "REPLACE_PAUSE", 0)
    monkeypatch.setattr(_download.os, "replace", refuse)
    assert model.download(":TMP:", overwrite=True) == path
    assert path.read_bytes() == data
    path.write_bytes(b"something else")
    with pytest.raises(DownloadError, match="could not be written"):
        model.download(":TMP:", overwrite=True)
    assert not list(path.parent.glob("*.part"))


def test_a_dropped_connection_is_retried(fake, server, ncep_file):
    """A connection that dies halfway is tried again."""
    server.faults[MAIN] = ["drop", "drop"]
    assert fake.ncep().download().read_bytes() == ncep_file


def test_a_failed_download_leaves_nothing_behind(fake, server, ncep_file):
    """A partial file must never look like a finished one."""
    model = fake.ncep()
    model.resolve()
    server.faults[MAIN] = ["drop"] * 20
    with pytest.raises(Exception, match=r"."):
        model.download()
    assert not model.local_path.exists()
    assert not [p for p in fake.save_dir.rglob("*") if p.is_file()]


def test_a_server_ignoring_ranges_is_reported(fake, server, ncep_file):
    """The whole file is never saved as if it were the subset."""
    model = fake.ncep()
    model.inventory()
    server.faults[MAIN] = ["ignore-range"] * 20
    with pytest.raises(RuntimeError, match="[Rr]ange"):
        model.download("TMP:2 m")
    assert not [p for p in fake.save_dir.rglob("*") if p.is_file()]


def test_an_unreachable_server_is_not_reported_as_missing(fake, server, ncep_file):
    """HTTP 503 means "could not check", which differs from "not found"."""
    server.faults[MAIN] = ["503"] * 20
    server.faults[BACKUP] = ["503"] * 20
    with pytest.raises(Exception, match="could not be checked"):
        fake.ncep().download()


def test_a_range_that_is_not_grib_is_rejected(fake, server, ncep_file):
    """An index that disagrees with its file is caught."""
    index = server.files[MAIN + ".idx"].decode().replace("1:0:", "1:3:", 1)
    server.files[MAIN + ".idx"] = index.encode()
    with pytest.raises(Exception, match="GRIB"):
        fake.ncep().download("TMP:2 m")


def test_index_is_built_locally_when_none_is_published(fake, server, tmp_path):
    """A downloaded file without an index can still be searched."""
    eccodes = pytest.importorskip("eccodes")
    handle = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    server.files[MAIN] = eccodes.codes_get_message(handle)
    eccodes.codes_release(handle)
    fake.ncep().download()
    assert fake.ncep().inventory().height == 1


def test_progress_survives_a_lost_connection(fake, server, ncep_file, monkeypatch):
    """A retry asks only for the bytes that are still missing."""
    monkeypatch.setattr("herbie.v2._download.CHUNK", 10)
    model = fake.ncep()
    model.inventory()
    server.faults[MAIN] = ["drop"]
    server.requests.clear()
    assert model.download("TMP:2 m").read_bytes() == fake_message(1, 201)
    ranges = [r for method, _, r in server.requests if method == "GET"]
    assert ranges[0] == "bytes=0-200"
    assert ranges[1] != ranges[0]
    assert ranges[1].endswith("-200")


def test_long_ranges_are_split_and_reassembled(fake, ncep_file, monkeypatch):
    """Pieces fetched by different threads end up in the right place."""
    monkeypatch.setattr("herbie.v2._download.PIECE", 37)
    assert fake.ncep().download().read_bytes() == ncep_file


def test_missing_everywhere_is_not_found(fake):
    """404 from every source means the data does not exist."""
    with pytest.raises(DataNotFoundError, match="main, backup"):
        fake.ncep().download()
    assert not fake.ncep()


def test_data_published_later_is_found(fake):
    """An object that found nothing looks again the next time."""
    model = fake.ncep()
    assert not model
    fake.add_ncep(MAIN)
    assert model


def test_local_copy_is_used_for_subsets(fake, server, ncep_file):
    """After a full download no more data is fetched."""
    model = fake.ncep()
    model.download()
    server.requests.clear()
    assert model.download("TMP:2 m").read_bytes() == fake_message(1, 201)
    assert MAIN not in server.count("GET")


def test_a_chosen_source_is_used(fake, server, ncep_file):
    """``source=`` decides where the data comes from."""
    fake.add_ncep(BACKUP)
    fake.ncep().download("TMP:2 m", source="backup")
    assert BACKUP in server.count("GET")
    assert MAIN not in server.count("GET")


def test_overwrite_downloads_again(fake, server, ncep_file):
    """``overwrite=True`` replaces an existing file."""
    path = fake.ncep().download()
    path.write_bytes(b"old")
    assert fake.ncep().download().read_bytes() == b"old"
    assert fake.ncep().download(overwrite=True).read_bytes() == ncep_file


def test_one_file_per_field_models(fake, server):
    """A folder of one-field files behaves like a single file."""
    names = ["TMP_AGL-2m", "RH_AGL-2m", "TMP_ISBL_0500"]
    for i, name in enumerate(names):
        server.files[f"/dir/{name}.grib2"] = fake_message(i, 100 + i)
    links = "".join(f'<a href="{n}.grib2">{n}.grib2</a>' for n in names)
    server.files["/dir/"] = links.encode()

    class Folder(HerbieModel):
        """Model with a folder as its source."""

        MODEL_NAME = "FOLDER"

        def _build_sources(self):
            pattern = r"(?P<filename>(?P<variable>[A-Z]+)_(?P<level>[\w-]+)\.grib2)"
            return {"main": DirectorySource(server.url + "/dir/", pattern)}

    model = Folder("2026-12-22", save_dir=fake.save_dir, verbose=False)
    assert model.inventory()["variable"].to_list() == ["TMP", "RH", "TMP"]
    assert model.download("TMP").read_bytes() == fake_message(0, 100) + fake_message(
        2, 102
    )
    assert model.download().read_bytes().count(b"GRIB") == 3
    several = Folder(
        ["2026-12-22", "2026-12-23"], save_dir=fake.save_dir, verbose=False
    )
    joined = several.write_grib(fake.save_dir / "x.grib2", ":RH:", verbose=False)
    assert joined.read_bytes().count(b"GRIB") == 1


def test_the_inventory_is_kept_after_downloading_the_file(fake, server, ncep_file):
    """A subset is then cut from the local file, at the same byte ranges."""
    model = fake.ncep()
    model.inventory()
    path = model.download()
    server.requests.clear()
    subset = model.download(":RH:")
    assert not server.requests
    assert subset.read_bytes() in path.read_bytes()
    assert set(model.inventory()["source"]) == {str(path)}


def test_showing_an_object_never_uses_the_network(fake, server, ncep_file, capsys):
    """Printing or displaying is free, before and after checking sources."""
    model = fake.ncep()
    for known in (False, True):
        if known:
            model.resolve("all")
        server.requests.clear()
        repr(model)
        model.status()
        model._repr_html_()
        model.__rich__()
        assert not server.requests
    assert "main" in capsys.readouterr().out
    assert model.grib_source == "main"
    assert model.idx.endswith(".grib2.idx")


def test_a_busy_server_is_asked_again(fake, server, ncep_file):
    """AWS answers 503 "slow down" now and then; that is not a failure."""
    server.faults[MAIN + ".idx"] = ["503", "503", "503"]
    server.faults[MAIN] = ["503", "503"]
    model = fake.ncep(priority="main")
    assert model.download("TMP:2 m").read_bytes() == fake_message(1, 201)


@pytest.mark.parametrize(
    ("page", "state"),
    [
        ("<title>Request for Future Data</title>", "missing"),
        ("<title>Request for Old Data</title>", "missing"),
        ("<title>Access Denied</title> Over Rate Limit", "unknown"),
    ],
)
def test_nomads_says_why_it_refuses(monkeypatch, page, state):
    """A run that is not published yet is missing; a blocked client is not."""

    def answer(method, url, **_):
        response = requests.Response()
        response.status_code = 403
        response._content = b"" if method == "HEAD" else page.encode()
        response.raw = BytesIO()
        return response

    monkeypatch.setattr(_http._session, "request", answer)
    url = "https://nomads.ncep.noaa.gov/pub/data/nccf/com/gfs/prod/file"
    assert _http.check(url).state == state
    error = DataNotFoundError if state == "missing" else SourceUnavailableError
    with pytest.raises(error):
        _http.get_text(url)


def test_no_pause_after_the_last_try(server, monkeypatch):
    """Giving up must not take half a minute longer than needed."""
    pauses = []
    monkeypatch.setattr(_http, "pause", lambda attempt, *_: pauses.append(attempt))
    monkeypatch.setattr(_http, "ATTEMPTS", 3)
    server.files["/x"] = bytes(1000)
    server.faults["/x"] = ["drop"] * 3
    with pytest.raises(SourceUnavailableError, match="Connection lost"):
        _http.get_bytes(server.url + "/x")
    assert pauses == [0, 1]


@pytest.mark.parametrize(
    ("head", "length"),
    [
        (b"GRIB\0\0\0\x02" + (300).to_bytes(8, "big"), 300),
        (b"GRIB\0\x01\0\x01" + bytes(8), 256),
        # A length above 8 MB is written in another way, which ecCodes knows.
        (b"GRIB\x80\x01\0\x01" + bytes(8), None),
        (b"GRIB\0\0\0\x02", None),
        (b"BUFR\0\0\0\x02" + bytes(8), None),
    ],
)
def test_the_length_of_a_message(head, length):
    """GRIB1 and GRIB2 write it in different places."""
    assert message_length(head) == length


def test_source_is_one_of_the_names(fake, ncep_file, tmp_path):
    """And it cannot be combined with joining files."""
    with pytest.raises(ValueError, match="Available"):
        fake.ncep().download(source="mian")
    with pytest.raises(ValueError, match="priority="):
        fake.ncep().xarray("TMP", source="main", write_to=tmp_path / "x.grib2")


def grib(length: int, *, says: int | None = None, end: bytes = b"7777") -> bytes:
    """Return a message, which may lie about its length."""
    head = b"GRIB\0\0\0\x02" + (says or length).to_bytes(8, "big")
    return head + bytes(length - 20) + end


@pytest.mark.parametrize(
    ("data", "problem"),
    [
        (b"<html>" + bytes(100), "no GRIB marker"),
        (grib(100, says=5000), "cut off"),
        (grib(100, says=3), "cut off"),
        (grib(100) + b"GRIB\0\0\0", "cut off"),
        (grib(100, end=b"????"), "no end marker"),
        (grib(100) + bytes(30), None),
        (b"GRIB\x80\0\x01\x01" + bytes(100), None),
    ],
)
def test_what_an_index_points_to_is_checked(tmp_path, data, problem):
    """An index of another version of the file must not give a damaged subset."""
    source = tmp_path / "source.grib2"
    source.write_bytes(data)
    groups = pl.DataFrame(
        {"source": [str(source)], "start_byte": [0], "end_byte": [len(data) - 1]}
    )
    dest = tmp_path / "out.grib2"
    if problem is None:
        assert download_groups(groups, dest, verbose=False).read_bytes() == data
        return
    with pytest.raises(DownloadError, match=problem):
        download_groups(groups, dest, verbose=False)
    assert [path.name for path in tmp_path.iterdir()] == ["source.grib2"]


@pytest.mark.parametrize("last", [500, None])
def test_an_index_that_is_too_long_for_a_local_file(tmp_path, last):
    """The end of the file comes before the range does."""
    source = tmp_path / "source.grib2"
    source.write_bytes(grib(100))
    groups = pl.DataFrame(
        {"source": [str(source)], "start_byte": [200 if last is None else 0]}
    ).with_columns(pl.lit(last, pl.Int64).alias("end_byte"))
    with pytest.raises(DownloadError, match="index"):
        download_groups(groups, tmp_path / "out.grib2", verbose=False)


def test_messages_never_stop_a_download(fake, ncep_file, monkeypatch):
    """Windows writes to a file or pipe without the characters for → and ✓."""
    output = BytesIO()
    monkeypatch.setattr("sys.stdout", TextIOWrapper(output, "cp1252"))
    model = fake.ncep(verbose=True)
    assert model.download("TMP").is_file()
    model.inventory("nothing")
    sys.stdout.flush()
    text = output.getvalue().decode("cp1252")
    assert "? Done" in text
    assert "No fields matched" in text


@pytest.mark.parametrize("keep", [450, 407, 201 + 202 + 10])
def test_a_file_that_is_still_uploading_is_not_saved(fake, server, ncep_file, keep):
    """Otherwise, it would be taken for the whole file from then on."""
    server.files[MAIN] = ncep_file[:keep]
    H = fake.ncep()
    with pytest.raises(DownloadError, match="still be uploading"):
        H.download()
    assert not H.local_path.exists()
    server.files[MAIN] = ncep_file
    assert H.download().read_bytes() == ncep_file


def test_a_gzipped_file_that_is_not_complete(server, tmp_path):
    """The size of a packed file says nothing about what is in it."""
    server.files["/a.grib2.gz"] = gzip.compress(fake_message(1) + fake_message(2)[:90])
    with pytest.raises(DownloadError, match="middle of a message"):
        download_file(f"{server.url}/a.grib2.gz", tmp_path / "a", verbose=False)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "data",
    [
        b"\r\r\nHEADING\r\r\n" + fake_message(1) + b"heading" + fake_message(2),
        fake_message(1) + bytes(700),
        b"\x89HDF\r\n\x1a\n converted from GRIB to NetCDF",
        b"GRIB\xff\xff\xff\x01" + bytes(50),  # It does not say how long it is.
    ],
)
def test_what_else_a_whole_file_can_be(server, tmp_path, data):
    """Headings, padding and other kinds of files are no reason to refuse a file."""
    server.files["/a"] = data
    path = download_file(f"{server.url}/a", tmp_path / "a", verbose=False)
    assert path.read_bytes() == data


@pytest.mark.parametrize("tells", ["size", "time"])
def test_a_file_that_changes_meanwhile(fake, server, monkeypatch, tells):
    """A file is never put together from two versions."""
    monkeypatch.setattr(_download, "PIECE", 1000)
    old, new = fake_message(1, 9000), fake_message(2, 9000)
    server.files[MAIN], server.modified[MAIN] = old, "Tue, 22 Dec 2026 13:00:00 GMT"
    open_url, ranges = _http.open_url, []

    @contextmanager
    def opened(url, **options):
        if options.get("byte_range"):
            ranges.append(options["byte_range"])
        if len(ranges) == 4:
            server.files[MAIN] = new if tells == "time" else new + bytes(5)
            if tells == "time":
                server.modified[MAIN] = "Tue, 22 Dec 2026 13:05:00 GMT"
        with open_url(url, **options) as response:
            yield response

    monkeypatch.setattr(_http, "open_url", opened)
    H = fake.ncep()
    with pytest.raises(DownloadError, match="has changed while"):
        H.download(max_workers=1)
    assert not H.local_path.exists()


@pytest.mark.parametrize("suffix", [".idx", ".index"])
def test_an_old_index_goes_with_its_file(fake, server, ncep_file, suffix):
    """A new file has its fields at other places."""
    path = fake.ncep().download()
    old = path.with_name(path.name + suffix)
    old.write_bytes(server.files[MAIN + ".idx"])
    assert fake.ncep().inventory()["start_byte"][1] == 201

    messages = [fake_message(i, 900 + i) for i in range(1, 6)]
    server.files[MAIN] = b"".join(messages)
    starts = [0, 901, 1803, 2706, 3610]
    lines = server.files[MAIN + ".idx"].decode().splitlines()
    fields = [line.split(":", 2)[2] for line in lines]
    server.files[MAIN + ".idx"] = "\n".join(
        f"{i}:{start}:{field}"
        for i, (start, field) in enumerate(zip(starts, fields, strict=True), 1)
    ).encode()
    fake.ncep().download(overwrite=True)
    assert not old.exists()
    assert fake.ncep().download(":RH:").read_bytes() == messages[1]


@pytest.mark.parametrize("index", [b"", b"<html>Busy: try again</html>", b"1:x:d=2:T"])
def test_an_index_that_cannot_be_read(fake, server, ncep_file, index):
    """It can be empty while it is written; then another source is used."""
    server.files[MAIN + ".idx"] = index
    fake.add_ncep(BACKUP)
    H = fake.ncep()
    assert H.inventory().height == 5
    assert H.idx_source == "backup"


def test_an_empty_index_of_ecmwf_is_not_there_yet(fake, server, ecmwf_file):
    """The error is the one of a file without an index."""
    server.files["/ec/oper-fc.index"] = b""
    with pytest.raises(DataNotFoundError, match="No index found"):
        fake.ecmwf().inventory()


@pytest.mark.parametrize("name", ["a/../../b", "..", "a/..\\b", "C:/b", "C:b"])
def test_nothing_is_saved_in_another_folder(name):
    """Names can come from a server, and from options."""
    with pytest.raises(ValueError, match="outside"):
        safe_name(f"/{name}")


def test_usual_names_are_kept():
    """Dots are only dangerous on their own."""
    assert safe_name("/a..b/c.d/file.t00z.grib2") == "a..b/c.d/file.t00z.grib2"
