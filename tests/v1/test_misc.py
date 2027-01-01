"""Settings, colors, help texts, and other small things."""

from __future__ import annotations

import inspect
import os
import sys
import tomllib
from importlib.metadata import EntryPoint
from types import ModuleType

import numpy as np
import pandas as pd
import pytest
import xarray as xr

import herbie
from herbie import Path, default_toml


def test_charity():
    """Charity never faileth."""
    assert "charity" == "charity"  # noqa: PLR0133


@pytest.mark.parametrize("text", ["~/test/dir", "$HOME/test/dir"])
def test_expand(monkeypatch, tmp_path, text):
    """``Path`` of Herbie also has a method that replaces variables."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert Path(text).expand() == tmp_path / "test" / "dir"


def test_the_default_settings():
    """The file that is made at the first use has the values of the documentation."""
    settings = tomllib.loads(default_toml)["default"]
    assert settings["model"] == "hrrr"
    assert settings["fxx"] == 0
    assert settings["overwrite"] is False
    assert settings["verbose"] is True


@pytest.mark.parametrize(
    ("kind", "example"), [("wgrib2", ":TMP:2 m"), ("eccodes", ":2t:")]
)
def test_help_for_searches(kind, example):
    """There is a text for each kind of index."""
    from herbie.help import _search_help

    assert example in _search_help(kind)


# ── Colors and logos ───────────────────────────────────────────────────────


@pytest.mark.filterwarnings("ignore:paint:DeprecationWarning")
def test_every_color_table():
    """Each has colors, and what a figure and its colorbar need."""
    mpl = pytest.importorskip("matplotlib")
    from herbie import paint

    tables = {
        name: table
        for name, table in vars(paint).items()
        if inspect.isclass(table) and table.__module__ == paint.__name__
    }
    assert len(tables) > 25
    for name, table in tables.items():
        if hasattr(table, "kwargs"):
            assert isinstance(table.kwargs["cmap"], mpl.colors.Colormap), name
            assert mpl.colors.to_rgba_array(table.colors).shape[1] == 4, name
        if hasattr(table, "bounds") and name != "USGS24":
            assert (np.diff(table.bounds) > 0).all(), name


@pytest.fixture
def pyplot():
    """Return pyplot, which opens no windows and closes all figures afterwards."""
    matplotlib = pytest.importorskip("matplotlib")
    matplotlib.use("agg")
    import matplotlib.pyplot as plt

    yield plt
    plt.close("all")


@pytest.mark.parametrize("white_line", [True, False])
def test_logos(pyplot, white_line):
    """They can be drawn."""
    from herbie.misc import HerbieLogo, HerbieLogo2

    assert HerbieLogo(white_line).texts[0].get_text() == "53"
    assert HerbieLogo2(white_line).texts[0].get_text() == "Herbie"
    pyplot.gcf().canvas.draw()


def test_print_rich(H, capsys, monkeypatch):
    """With the package rich, or a hint that it is missing."""
    from herbie.misc import print_rich

    pytest.importorskip("rich")
    print_rich(H)
    assert "HRRR model" in capsys.readouterr().out
    monkeypatch.setitem(sys.modules, "rich.console", None)
    print_rich(H)
    assert "not working/installed" in capsys.readouterr().out


# ── HRRR as Zarr ───────────────────────────────────────────────────────────


def test_hours_of_the_zarr_archive(monkeypatch):
    """Each hour has a store for the coordinates and one for the values."""
    # Herbie does not install s3fs, which only the function replaced below needs.
    monkeypatch.setitem(sys.modules, "s3fs", ModuleType("s3fs"))
    monkeypatch.delitem(sys.modules, "herbie.hrrr_zarr", raising=False)
    from herbie import hrrr_zarr

    opened = []

    def load(urls):
        opened.append(urls)
        return xr.Dataset({"TMP": ("time", [len(opened)])}, {"time": [len(opened)]})

    monkeypatch.setattr(hrrr_zarr, "load_dataset", load)
    start = pd.Timestamp("2021-07-03 23:00")
    ds = hrrr_zarr.load_combined_dataset(start, 2, "2m_above_ground", "TMP")
    assert ds.TMP.values.tolist() == [1, 2]
    group = "s3://hrrrzarr/sfc/20210704/20210704_00z_anl.zarr/2m_above_ground/TMP"
    assert opened[1] == [group, f"{group}/2m_above_ground"]


# ── Plugins ────────────────────────────────────────────────────────────────


def test_templates_of_users(web, monkeypatch):
    """A class with a method ``template`` in ``herbie.models`` is a model."""

    class my_model:
        def template(self):
            self.DESCRIPTION, self.DETAILS = "Mine", {}
            self.PRODUCTS = {"sfc": "surface"}
            self.SOURCES = {"web": f"https://example.com/{self.date:%Y}.{self.nest}"}
            self.LOCALFILE = f"{self.get_remoteFileName}"

    monkeypatch.setattr(herbie.models, "my_model", my_model, raising=False)
    web["https://example.com/2024.d02"] = b"GRIB and more"
    H = herbie.Herbie("2024-01-01", model="my_model", nest="d02")
    assert H.grib == "https://example.com/2024.d02"
    assert H.download().name == "2024.d02"


def test_files_of_users(monkeypatch, tmp_path):
    """Sources whose name starts with ``local`` are files on this computer."""

    class my_wrf:
        def template(self):
            self.DESCRIPTION, self.DETAILS = "Mine", {}
            self.PRODUCTS = {"sfc": "surface"}
            self.SOURCES = {
                "local_main": str(tmp_path / "main" / f"{self.date:%Y}.grib2"),
                "local_alt": str(tmp_path / "alt" / f"{self.date:%Y}.grib2"),
            }
            self.LOCALFILE = f"{self.get_remoteFileName}"

    monkeypatch.setattr(herbie.models, "my_wrf", my_wrf, raising=False)
    assert not herbie.Herbie("2024-01-01", model="my_wrf")
    (tmp_path / "alt").mkdir()
    file = tmp_path / "alt" / "2024.grib2"
    file.write_bytes(b"GRIB")
    H = herbie.Herbie("2024-01-01", model="my_wrf")
    assert H.grib_source.startswith("local")
    assert os.fspath(H.grib) == os.fspath(H.get_localFilePath()) == str(file)


def test_plugins(monkeypatch, capsys):
    """Names can have capitals, and one that is broken does not stop the others."""

    class PLUGIN_DEMO:
        def template(self):
            self.DESCRIPTION, self.DETAILS = "Mine", {}
            self.PRODUCTS = {"sfc": "surface"}
            self.SOURCES = {"local": "nowhere.grib2"}
            self.LOCALFILE = f"{self.get_remoteFileName}"

    HerbieModel = type("HerbieModel", (), {})  # v2 is not always installed.
    module = ModuleType("goodplugin")
    module.PLUGIN_DEMO, module.number = PLUGIN_DEMO, 1
    module.ForV2 = type("ForV2", (HerbieModel,), {})
    monkeypatch.setitem(sys.modules, "goodplugin", module)
    group = "herbie.plugins"
    plugins = [
        EntryPoint("missing", "no_such_package:model", group),
        EntryPoint("number", "goodplugin:number", group),
        EntryPoint("v2", "goodplugin:ForV2", group),
        EntryPoint("demo", "goodplugin:PLUGIN_DEMO", group),
    ]
    monkeypatch.setattr(herbie.models, "entry_points", lambda group: plugins)
    with pytest.warns(UserWarning, match="was not loaded") as caught:
        loaded = herbie.models.load_plugins()
    assert loaded == {"plugin_demo": PLUGIN_DEMO}
    messages = [str(w.message) for w in caught]
    assert len(messages) == 3
    assert "No module named 'no_such_package'" in messages[0]
    assert "method named template" in messages[1]
    assert '"herbie.v2.models"' in messages[2]
    assert "PLUGIN_DEMO" in capsys.readouterr().out

    monkeypatch.setattr(herbie.models, "plugin_demo", PLUGIN_DEMO, raising=False)
    H = herbie.Herbie("2024-01-01", model="PLUGIN_DEMO")
    assert H.model == "plugin_demo"
    assert not H
