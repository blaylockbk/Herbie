"""Tests for the wgrib2 wrapper that do not need wgrib2 or a network.

``test_wgrib2_files.py`` has the tests with the real wgrib2.
"""

import os
import stat
import sys

import pytest

from herbie.wgrib2 import WGRIB2Error, wgrib2

pytestmark = pytest.mark.skipif(
    sys.platform == "win32", reason="uses a POSIX shell script as a stand-in for wgrib2"
)


@pytest.fixture
def fake_wgrib2(tmp_path, monkeypatch):
    """Replace wgrib2 with a script that prints one argument per line."""
    exe = tmp_path / "bin" / "wgrib2"
    exe.parent.mkdir()
    exe.write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done\n')
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(wgrib2, "wgrib2", str(exe))
    return exe


def test_inventory_does_not_run_a_shell(fake_wgrib2, tmp_path):
    """A file path is one argument to wgrib2, never shell syntax (#561)."""
    marker = tmp_path / "pwned"
    FILE = tmp_path / f"x.grib2; touch {marker}"

    out = wgrib2.inventory(FILE)

    assert out.splitlines() == ["-s", str(FILE)]
    assert not marker.exists()


def test_run_does_not_run_a_shell(fake_wgrib2, tmp_path, monkeypatch):
    """All arguments reach wgrib2 as they are (#561)."""
    monkeypatch.chdir(tmp_path)
    args = ["in.grib2", "-small_grib", "0:1; touch pwned", "$(touch pwned)"]

    assert wgrib2.run(*args).splitlines() == args
    assert not (tmp_path / "pwned").exists()


def test_create_inventory_file_with_hostile_filename(
    fake_wgrib2, tmp_path, monkeypatch
):
    """A file name found in a directory is not run as a command (#561)."""
    # A file name cannot hold "/", so the planted command writes to the cwd.
    monkeypatch.chdir(tmp_path)
    marker = tmp_path / "pwned_filename"
    data = tmp_path / "data"
    data.mkdir()
    grib = data / "a;touch pwned_filename;b.grib2"
    grib.write_bytes(b"")

    idx = wgrib2.create_inventory_file(data)

    assert idx == data / f"{grib.name}.idx"
    assert idx.read_text().splitlines() == ["-s", str(grib)]
    assert not marker.exists()


def test_missing_wgrib2(monkeypatch, tmp_path):
    """Without wgrib2 on PATH the wrapper says so instead of running anything."""
    monkeypatch.setattr(wgrib2, "wgrib2", None)
    marker = tmp_path / "pwned"
    with pytest.raises(FileNotFoundError, match="wgrib2"):
        wgrib2.inventory(f"x.grib2; touch {marker}")
    assert not marker.exists()
    assert os.listdir(tmp_path) == []


def test_error_says_what_wgrib2_said(fake_wgrib2):
    """The reason for a failure is in the error, not only its exit code."""
    fake_wgrib2.write_text(
        "#!/bin/sh\necho '*** FATAL ERROR: no luck ***' >&2\nexit 8\n"
    )
    with pytest.raises(WGRIB2Error, match="no luck") as error:
        wgrib2.run("x.grib2")
    assert error.value.returncode == 8


def test_error_for_a_missing_library(fake_wgrib2):
    """The package of conda-forge was broken by a newer libjasper."""
    fake_wgrib2.write_text(
        "#!/bin/sh\n"
        "echo 'wgrib2: error while loading shared libraries: libjasper.so.7' >&2\n"
        "exit 127\n"
    )
    with pytest.raises(WGRIB2Error, match="jasper<4.3"):
        wgrib2.run("x.grib2")
