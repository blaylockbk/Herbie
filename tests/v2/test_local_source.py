"""Models whose files are on this computer, with ``LocalSource``."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import ClassVar

import numpy as np
import polars as pl
import pytest

from herbie.v2 import DataNotFoundError, HerbieCollection
from herbie.v2.templates import GribSource, HerbieModel, LocalSource

from ..fake_grib import HRRR_GRID, TMP_2M, grib_file, ncep_index, publish

RUN = datetime(2026, 12, 20, 12)
T2M = ":TMP:2 m above ground"
SERVER = "https://data.example.com/wrf"


@pytest.fixture
def folder(tmp_path) -> Path:
    """Return the folder of the model, with a space in its name."""
    return tmp_path / "my wrf"


@pytest.fixture
def model(folder, settings, tmp_path) -> type[HerbieModel]:
    """Return a model with files in *folder*, and maybe on a server."""
    settings.update(save_dir=str(tmp_path / "data"), verbose=False)

    class MyWRF(HerbieModel):
        """Our own WRF forecasts."""

        MODEL_NAME = "MyWRF"
        MODEL_DESCRIPTION = "WRF of our group"
        CYCLES = (0, 12)
        PARAMS: ClassVar[dict] = {
            "product": {"default": "d02", "valid": ["d01", "d02"]}
        }

        def _build_sources(self):
            path = f"{self.date:%Y%m%d%H}/{self.params['product']}.f{self.step:02d}.grb"
            return {
                "disk": LocalSource(folder / path),
                "web": GribSource(f"{SERVER}/{path}"),
            }

    return MyWRF


def write(H, *, index: str = "") -> Path:
    """Write the file of a model to the disk."""
    path = H.SOURCES["disk"].path
    path.parent.mkdir(parents=True, exist_ok=True)
    messages = grib_file(H.date, H.step)
    path.write_bytes(b"".join(messages))
    if index:
        path.with_name(path.name + index).write_text(
            ncep_index(messages, H.date, H.step)
        )
    return path


def names(folder: Path) -> set[str]:
    """Return the names of all files in a folder."""
    return {path.name for path in folder.rglob("*") if path.is_file()}


@pytest.mark.parametrize("index", ["", ".idx"])
def test_a_file_is_used_where_it_is(model, folder, index):
    """It is not copied, and nothing is written next to it."""
    H = model(RUN, step=6)
    path = write(H, index=index)
    before = names(folder)

    assert H
    assert (H.grib, H.grib_source) == (str(path), "disk")
    assert H.download() == path
    assert H.download(source="disk") == path
    assert H.inventory(T2M)["source"].to_list() == [str(path)]
    assert H.contents().to_polars().height

    ds = H.xarray(T2M)
    place = {"y": 1, "x": 2}
    expected = TMP_2M.at(ds.latitude[place].item(), ds.longitude[place].item())
    assert ds.t2m[place].item() == pytest.approx(expected, abs=0.02)
    assert H.xarray(T2M).equals(ds)
    H.xarray()

    subset = H.download(T2M)
    assert H.save_dir in subset.parents
    assert names(folder) == before
    assert not H.local_path.exists()


def test_a_file_without_an_index_is_read_once(model, monkeypatch):
    """The fields are remembered until the file changes."""
    from herbie.v2 import _inventory

    H = model(RUN, step=6)
    path = write(H)
    read = []
    make = _inventory._eccodes_index
    monkeypatch.setattr(
        _inventory, "_eccodes_index", lambda path: read.append(path) or make(path)
    )
    first = model(RUN, step=6, priority="disk").inventory()
    assert model(RUN, step=6, priority="disk").inventory().equals(first)
    assert read == [path]
    status = path.stat()
    os.utime(path, ns=(status.st_atime_ns, status.st_mtime_ns + 10**9))
    model(RUN, step=6, priority="disk").inventory()
    assert read == [path, path]


def test_a_new_file_replaces_saved_fields(model):
    """Someone who runs the model again does not get the old values."""
    H = model(RUN, step=6, priority="disk")
    path = write(H)
    subset = H.download(T2M)
    old = subset.read_bytes()

    path.write_bytes(b"".join(grib_file(RUN, 12)))
    newer = subset.stat().st_mtime + 10
    os.utime(path, (newer, newer))
    again = model(RUN, step=6, priority="disk")
    assert again.xarray(T2M).step.values == np.timedelta64(12, "h")
    assert again.download(T2M).read_bytes() != old


def test_overwrite_leaves_the_file_alone(model):
    """It is not a download, so there is nothing to replace."""
    H = model(RUN, step=6, overwrite=True)
    path = write(H)
    content = path.read_bytes()
    assert H.download() == path
    H.download(T2M)
    H.xarray()
    assert path.read_bytes() == content


def test_the_server_is_next(model, web):
    """If the file is not on the disk, or if the user prefers the server."""
    H = model(RUN, step=6)
    publish(web, H.SOURCES["web"].url, RUN, 6, grid=HRRR_GRID)
    assert H.resolve().grib_source == "web"
    assert H.inventory(T2M)["source"].to_list() == [H.SOURCES["web"].url]

    path = write(H)
    assert model(RUN, step=6).resolve().grib_source == "disk"
    here = model(RUN, step=6).inventory(T2M)
    assert here["source"].to_list() == [str(path)]
    assert "variable" in here.columns

    other = model(RUN, step=6, priority=["web", "disk"])
    assert other.resolve().grib_source == "web"
    saved = other.download()
    assert saved == other.local_path != path
    assert saved.read_bytes() == path.read_bytes()


def test_a_missing_file(model, folder):
    """The error shows the whole path."""
    H = model(RUN, step=6, priority="disk")
    path = folder / "2026122012" / "d02.f06.grb"
    assert not H
    for action in (H.inventory, H.download, lambda: H.download(source="disk")):
        with pytest.raises(DataNotFoundError) as caught:
            action()
        assert f"disk ({path})" in str(caught.value)


def test_a_damaged_file(model):
    """The error says that the file is there, and what is wrong."""
    H = model(RUN, step=6, priority="disk")
    path = write(H)
    path.write_bytes(b"this is not GRIB")
    with pytest.raises(DataNotFoundError) as caught:
        H.inventory()
    assert str(path) in str(caught.value)
    assert "ecCodes" in str(caught.value) or "GRIB" in str(caught.value)


def test_wait_does_not_need_an_index(model):
    """A file on the disk is read without one."""
    H = model(RUN, step=6, priority="disk")
    write(H)
    assert H.wait("1 s", every="1 s") is H


def test_the_newest_run(model):
    """The runs are looked up on the disk."""
    now = datetime.now(UTC).replace(tzinfo=None, minute=0, second=0, microsecond=0)
    run = now.replace(hour=0)
    write(model(run, step=6))
    H = model.latest(step=6, look_back="3 days", priority="disk")
    assert H.grib_source == "disk"


def test_several_files(model, tmp_path):
    """They can be joined like files from a server."""
    H = model(RUN, step=[0, 6], product=["d01", "d02"], priority="disk")
    assert isinstance(H, HerbieCollection)
    for item in H:
        write(item)
    ds = H.write_grib(tmp_path / "all.grib2", T2M)
    assert ds.is_file()
    assert H.inventory(T2M)["source"].n_unique() == 4
    table = H.inventory().filter(pl.col("param") == "2t")
    assert table.height in (0, 4)
    many = model(RUN, step=[0, 6], priority="disk").xarray(T2M)
    assert many.sizes["step"] == 2
    assert np.isfinite(many.t2m).all()


def test_the_views(model, capsys):
    """A path can have spaces, and is not a link."""
    H = model(RUN, step=6)
    path = write(H, index=".idx")
    H.inventory()
    H.status()
    assert "disk *" in capsys.readouterr().out
    page = H._repr_html_()
    assert "Available from disk" in page
    assert f'href="{path}' not in page


def test_a_path_is_written_in_full(tmp_path, monkeypatch):
    """So the source stays the same if the folder changes."""
    monkeypatch.chdir(tmp_path)
    source = LocalSource("a/b.grib2")
    assert source.path == tmp_path / "a" / "b.grib2"
    assert source.index_urls == [f"{source.url}.idx", f"{source.url}.index"]
    assert LocalSource("~/b.grib2").path == Path.home() / "b.grib2"
    ecmwf = LocalSource("a/b.grib2", [".index"], index_replaces_extension=True)
    assert ecmwf.index_urls == [str(tmp_path / "a" / "b.index")]
