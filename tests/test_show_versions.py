"""Test show_versions function."""

import importlib.metadata
import tomllib
from email.message import Message
from pathlib import Path

import pytest

import herbie
from herbie.show_versions import _dependencies

PROJECT = Path(__file__).parents[1] / "pyproject.toml"


@pytest.fixture
def installed(monkeypatch):
    """Pretend that exactly these packages are installed."""
    versions = {}

    def version(name):
        if name not in versions:
            raise importlib.metadata.PackageNotFoundError(name)
        return versions[name]

    info = Message()
    for text in ("pandas>=2", "nowhere; python_version < '3'"):
        info["Requires-Dist"] = text
    for extra, needs in {"v2": ["polars>=2", "rich", "pandas"], "all": []}.items():
        info["Provides-Extra"] = extra
        for text in needs:
            info["Requires-Dist"] = f"{text}; extra == '{extra}'"
    info["Requires-Dist"] = "herbie-data[v2]; extra == 'all'"
    monkeypatch.setattr(importlib.metadata, "version", version)
    monkeypatch.setattr(importlib.metadata, "metadata", lambda name: info)
    return versions


def test_show_versions(capsys):
    """Test that show_versions prints expected sections."""
    herbie.show_versions()

    captured = capsys.readouterr()
    output = captured.out

    # Check that key sections are present
    assert "OPERATING SYSTEM" in output
    assert "PYTHON VERSION" in output
    assert "HERBIE VERSION" in output
    assert "CORE DEPENDENCIES" in output

    # Check a few specific packages
    assert "pandas" in output
    assert "xarray" in output
    assert "requests" in output

    # Check for executables even if not installed
    assert "curl" in output
    assert "wgrib2" in output


def test_core_and_optional_packages_are_apart(installed, capsys):
    """Each package is listed once, with what is wrong and how to repair it."""
    installed |= {"pandas": "2.2", "polars": "1.9"}
    herbie.show_versions()
    core, optional = capsys.readouterr().out.split("---- OPTIONAL [v2]")
    assert "pandas               2.2\n" in core
    assert "To install" not in core
    optional = optional.split("---- NOTEBOOKS")[0]
    assert "polars               1.9 (needs >=2)" in optional
    assert "rich                 - not installed" in optional
    assert "pip install 'herbie-data[v2]'" in optional
    assert "pandas" not in optional
    assert "[all]" not in optional
    assert "nowhere" not in core + optional


def test_every_dependency_is_listed():
    """The groups come from the package itself, so none can be forgotten."""
    project = tomllib.loads(PROJECT.read_text(encoding="utf-8"))["project"]
    listed = {item.name for group in _dependencies().values() for item in group}
    everything = list(project["dependencies"])
    for needs in project["optional-dependencies"].values():
        everything += needs
    names = {text.split("[")[0].split(">")[0] for text in everything if ";" not in text}
    assert names - {"herbie-data"} <= listed
