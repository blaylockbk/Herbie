"""Test that a download that fails partway does not leave an incomplete file.

Before this, a failed download left a partial file at the output path, and
the next call skipped it with "Already have local copy", so the missing
data went unnoticed (see issues #535 and #551).
"""

from datetime import datetime, timedelta
from unittest.mock import Mock, patch

import pytest
import requests

from herbie import Herbie

now = datetime.now()
today = datetime(now.year, now.month, now.day, now.hour) - timedelta(hours=6)


def _broken_full_response():
    """Return a response that sends one chunk and then drops the connection."""

    def chunks(chunk_size=8192):
        yield b"GRIB" + b"\x00" * 100
        raise requests.ConnectionError("connection dropped")

    response = Mock()
    response.status_code = 200
    response.headers = {"content-length": "999999"}
    response.raise_for_status = Mock()
    response.iter_content = chunks
    return response


def _good_full_response():
    """Return a response that sends a complete small file."""
    response = Mock()
    response.status_code = 200
    response.headers = {"content-length": "8"}
    response.raise_for_status = Mock()
    response.iter_content = lambda chunk_size=8192: iter([b"GRIB", b"7777"])
    return response


def _herbie(tmp_path):
    """Return a HRRR Herbie object that saves to tmp_path."""
    return Herbie(
        today,
        model="hrrr",
        product="sfc",
        save_dir=tmp_path,
        overwrite=False,
    )


def test_failed_full_download_leaves_no_file(tmp_path):
    """A full download that fails partway leaves no file behind."""
    H = _herbie(tmp_path)
    outFile = H.get_localFilePath()

    with (
        patch("herbie.core.requests.get", return_value=_broken_full_response()),
        pytest.raises(requests.ConnectionError),
    ):
        H.download()

    assert not outFile.exists()
    assert not list(tmp_path.rglob("*.part"))


def test_retry_after_failed_full_download_downloads_again(tmp_path):
    """After a failed download, the next call downloads again."""
    H = _herbie(tmp_path)
    remote = H.grib

    with (
        patch("herbie.core.requests.get", return_value=_broken_full_response()),
        pytest.raises(requests.ConnectionError),
    ):
        H.download()

    # A failed download must not point H.grib at a local file.
    assert H.grib == remote
    with patch("herbie.core.requests.get", return_value=_good_full_response()):
        outFile = H.download()

    assert outFile.read_bytes() == b"GRIB7777"
    assert not list(tmp_path.rglob("*.part"))


def test_others_can_read_a_download_like_any_new_file(tmp_path):
    """The temporary file does not make the download private to its owner."""
    H = _herbie(tmp_path)
    normal = tmp_path / "normal"
    normal.touch()

    with patch("herbie.core.requests.get", return_value=_good_full_response()):
        outFile = H.download()

    assert outFile.stat().st_mode == normal.stat().st_mode


def test_failed_subset_download_leaves_no_file(tmp_path):
    """A subset download that fails on a later group leaves no file behind."""
    H = _herbie(tmp_path)

    # Fetch the index before requests.get is patched.
    _ = H.index_as_dataframe

    # Two variables far apart in the file, so the subset needs two requests.
    search = ":TMP:2 m above|:UGRD:10 m above"
    groups = H.inventory(search).grib_message.diff().ne(1).cumsum().nunique()
    assert groups >= 2
    outFile = H.get_localFilePath(search)

    # The first group arrives complete, then the second request fails.
    inventory = H.inventory(search)
    group = inventory[inventory.grib_message.diff().ne(1).cumsum() == 1]
    start = int(group.start_byte.min())
    end = int(group.end_byte.max())

    first = Mock()
    first.status_code = 206
    first.headers = {"Content-Range": f"bytes {start}-{end}/999999999"}
    first.raise_for_status = Mock()
    first.content = b"\x00" * (end - start + 1)

    with (
        patch(
            "herbie.core.requests.get",
            side_effect=[first, requests.ConnectionError("connection dropped")],
        ),
        pytest.raises(RuntimeError, match="Processing failed"),
    ):
        H.download(search)

    assert not outFile.exists()
    assert not list(tmp_path.rglob("*.part"))


def test_short_full_download_is_not_kept(tmp_path):
    """A connection that closes early without an error is not kept as complete."""
    H = _herbie(tmp_path)
    outFile = H.get_localFilePath()

    response = Mock()
    response.status_code = 200
    response.headers = {"content-length": "999"}
    response.raise_for_status = Mock()
    response.iter_content = lambda chunk_size=8192: iter([b"GRIB"])

    with (
        patch("herbie.core.requests.get", return_value=response),
        pytest.raises(IOError, match="Incomplete download"),
    ):
        H.download()

    assert not outFile.exists()
    assert not list(tmp_path.rglob("*.part"))


def test_failed_overwrite_keeps_the_old_file(tmp_path):
    """A failed download with overwrite=True leaves the existing file as it was."""
    H = _herbie(tmp_path)
    outFile = H.get_localFilePath()
    outFile.parent.mkdir(parents=True, exist_ok=True)
    outFile.write_bytes(b"OLD FILE")

    with (
        patch("herbie.core.requests.get", return_value=_broken_full_response()),
        pytest.raises(requests.ConnectionError),
    ):
        H.download(overwrite=True)

    assert outFile.read_bytes() == b"OLD FILE"
    assert not list(tmp_path.rglob("*.part"))


def test_search_with_no_match_leaves_no_files(tmp_path):
    """A subset search that matches nothing writes nothing."""
    H = _herbie(tmp_path)
    search = "THIS:DOES:NOT:MATCH:ANYTHING"
    outFile = H.download(search)

    assert outFile is None
    assert not H.get_localFilePath(search).exists()
    assert not list(tmp_path.rglob("*.part"))


def test_short_subset_response_is_not_kept(tmp_path):
    """A 206 response shorter than its Content-Range is not saved."""
    H = _herbie(tmp_path)
    _ = H.index_as_dataframe
    search = ":TMP:2 m above"
    outFile = H.get_localFilePath(search)
    row = H.inventory(search).iloc[0]
    start, end = int(row.start_byte), int(row.end_byte)

    short = Mock()
    short.status_code = 206
    short.headers = {"Content-Range": f"bytes {start}-{end}/999999999"}
    short.raise_for_status = Mock()
    short.content = b"\x00" * 10

    with (
        patch("herbie.core.requests.get", return_value=short),
        pytest.raises(RuntimeError, match="Incomplete subset"),
    ):
        H.download(search)

    assert not outFile.exists()
    assert not list(tmp_path.rglob("*.part"))
