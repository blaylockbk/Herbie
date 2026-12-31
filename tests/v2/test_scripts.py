"""The tools in ``scripts/``, which people use to add models and update the docs."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).parents[2] / "scripts"


def load(name: str):
    """Import a script."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def scan(monkeypatch, capsys):
    """Return a function that runs ``scan_model.py`` and returns what it prints."""
    module = load("scan_model")

    def run(*args: str) -> list[str]:
        monkeypatch.setattr(sys, "argv", ["scan_model.py", *args])
        module.main()
        return capsys.readouterr().out.splitlines()

    return run


@pytest.mark.parametrize(
    ("address", "host"),
    [
        ("s3://bucket/a", "https://bucket.s3.amazonaws.com/"),
        ("gs://bucket/a", "https://storage.googleapis.com/bucket/"),
    ],
)
def test_scan_a_bucket(web, scan, address, host):
    """All pages of the list are read, and files with one pattern are counted."""
    folder = "a/hrrr.20261220/conus"
    names = [f"{folder}/hrrr.t12z.wrfsfcf{step:02d}.grib2" for step in range(4)]
    names += [f"{name}.idx" for name in names] + [f"{folder}/readme.txt"]
    for name in names:
        web[host + name] = b""
    web.page = 5

    title, _, *lines = scan(address)
    assert title == f"# {address}: 9 files"
    pattern = "a/hrrr.{date}/conus/hrrr.t{HH}z.wrfsfcf{step}.grib2"
    assert [line.split() for line in lines] == [["4", ".idx", "0-3", pattern]]
    assert len(web.asked("GET")) == 2
    assert len(scan(address, "--all")) == 4
    assert "more were not listed" in scan(address, "--limit", "5")[0]


def test_scan_a_web_folder(web, scan):
    """With the folders in it, but not the one above it."""
    top = "https://server.example/model/"
    web[top] = b'<a href="/">Up</a><a href="?C=M">Sort</a><a href="run.2026122006/">'
    web[f"{top}run.2026122006/"] = b"".join(
        b'<a href="ge%s.t06z.f%03d.grb2">' % (member, step)
        for member in (b"p01", b"p02")
        for step in (0, 3, 6)
    )
    _, _, *lines = scan(top)
    assert len(lines) == 1
    assert lines[0].split()[0] == "6"
    assert lines[0].endswith(" run.{date}{HH}/gep{member}.t{HH}z.f{step}.grb2")
    assert scan(top, "--depth", "0")[0].endswith(": 0 files")


def test_scan_explains_mistakes(web, scan):
    """A missing folder does not stop the others."""
    web["https://server.example/b/"] = b'<a href="x.grib2">'
    lines = scan("https://server.example/a", "https://server.example/b")
    assert lines[0].startswith("# ")
    assert lines[1] == "# https://server.example/b: 1 files"
    with pytest.raises(SystemExit, match="Not an address"):
        scan("ftp://server.example/a")


@pytest.mark.parametrize("path", sorted(SCRIPTS.glob("*.py")), ids=lambda p: p.stem)
def test_every_script_can_be_compiled(path):
    """Also those that need the internet to do something."""
    compile(path.read_text(encoding="utf-8"), str(path), "exec")


def test_the_model_table_in_the_docs_is_current():
    """``scripts/update_model_table.py`` was run after the last change."""
    module = load("update_model_table")
    assert module.FILE.read_text(encoding="utf-8") == module.table()
    assert module.LLMS_FILE.read_text(encoding="utf-8") == module.llms_text()
