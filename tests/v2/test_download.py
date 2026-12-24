"""Downloads against a local server, including servers that misbehave."""

from __future__ import annotations

import pytest

from tests.v2.conftest import fake_message

phase1 = pytest.mark.xfail(reason="fixed in phase 1 (correct core)")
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


@phase1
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


@phase1
def test_a_dropped_connection_is_retried(fake, server, ncep_file):
    """A connection that dies halfway is tried again."""
    server.faults[MAIN] = ["drop", "drop"]
    assert fake.ncep().download().read_bytes() == ncep_file


@phase1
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


@phase1
def test_an_unreachable_server_is_not_reported_as_missing(fake, server, ncep_file):
    """HTTP 503 means "could not check", which differs from "not found"."""
    server.faults[MAIN] = ["503"] * 20
    server.faults[BACKUP] = ["503"] * 20
    with pytest.raises(Exception, match="could not be checked"):
        fake.ncep().download()


@phase1
def test_a_range_that_is_not_grib_is_rejected(fake, server, ncep_file):
    """An index that disagrees with its file is caught."""
    index = server.files[MAIN + ".idx"].decode().replace("1:0:", "1:3:", 1)
    server.files[MAIN + ".idx"] = index.encode()
    with pytest.raises(Exception, match="GRIB"):
        fake.ncep().download("TMP:2 m")


@phase1
def test_index_is_built_locally_when_none_is_published(fake, server, tmp_path):
    """A downloaded file without an index can still be searched."""
    eccodes = pytest.importorskip("eccodes")
    handle = eccodes.codes_grib_new_from_samples("regular_ll_sfc_grib2")
    server.files[MAIN] = eccodes.codes_get_message(handle)
    eccodes.codes_release(handle)
    fake.ncep().download()
    assert fake.ncep().inventory().height == 1
