"""``preprocess``: changing files before they are saved, and data before it is loaded.

The steps of Herbie need wgrib2, so those tests are skipped without it. The others use
a step that is written in Python.
"""

from __future__ import annotations

import tracemalloc
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
import xarray as xr

from herbie.v2 import GEFS, GFS, HRRR, UKV
from herbie.v2.preprocess import (
    GribStep,
    earth_relative,
    region,
    regrid,
    wind_speed_direction,
)
from herbie.wgrib2 import wgrib2

from ..fake_grib import GLOBAL_GRID, HRRR_GRID, publish

RUN = datetime(2024, 3, 1, 12)
T2M = ":TMP:2 m above ground"
WIND = ":[UV]GRD:10 m above ground"
BOX = (-110, -90, 30, 45)

needs_wgrib2 = pytest.mark.skipif(
    wgrib2.wgrib2 is None, reason="wgrib2 is not installed"
)


@pytest.fixture(autouse=True)
def save_dir(settings, tmp_path):
    """Save files in a new folder, and say nothing."""
    settings.update(save_dir=str(tmp_path / "data"), verbose=False)
    return tmp_path / "data"


@pytest.fixture
def one(web):
    """Return an object for one file of the GFS, which is on the fake internet."""
    return put(web, GFS(RUN, 6))


@pytest.fixture
def several(web):
    """Return an object for three files of the GFS."""
    H = GFS(RUN, [0, 6, 12])
    for model in H:
        put(web, model)
    return H


def put(web, H, **options):
    """Publish the file of *H* on its first server."""
    first = next(iter(H.SOURCES.values()))
    publish(web, first.url, H.date, H.step, **{"grid": GLOBAL_GRID} | options)
    return H


def names(folder: Path) -> list[str]:
    """Return the names of everything that was saved, also in hidden folders."""
    return sorted(path.name for path in folder.rglob("*") if path.is_file())


def first_message(path, output, calls=None):
    """Keep only the first message of a file."""
    data = Path(path).read_bytes()
    Path(output).write_bytes(data[: data.index(b"7777") + 4])
    if calls is not None:
        calls.append(path)


def tropics(ds):
    """Keep a region of a Dataset."""
    return ds.sel(latitude=slice(20, -20), longitude=slice(0, 90))


# ── Steps for GRIB files ───────────────────────────────────────────────────


def test_only_the_changed_file_is_saved(one, save_dir):
    """Its name says what was done, and nothing else is left behind."""
    path = one.download(":TMP:", preprocess=GribStep("first", first_message))
    assert path.name.endswith("__first")
    assert "__subset-" in path.name
    assert names(save_dir) == [path.name]
    assert path.read_bytes().count(b"7777") == 1
    # The same search without the step is another file.
    assert one.download(":TMP:").read_bytes().count(b"7777") == 2


def test_a_whole_file_can_be_changed(one, save_dir):
    """Afterwards Herbie does not take it for the whole file."""
    path = one.download(preprocess=GribStep("first", first_message))
    assert path.name == one.local_path.name + "__first"
    assert names(save_dir) == [path.name]
    assert one.inventory().height == 8


def test_what_is_here_is_not_downloaded_again(one, web):
    """Neither the changed file, nor the one that it is made from."""
    calls: list[Path] = []
    step = GribStep("first", lambda p, output: first_message(p, output, calls))
    original = one.download(":TMP:")
    asked = len(web.requests)
    path = one.download(":TMP:", preprocess=step)
    assert one.download(":TMP:", preprocess=step) == path
    assert calls == [original]
    assert original.is_file()
    assert len(web.requests) == asked


def test_the_name_depends_on_the_options(one):
    """A file that was made with other options is not used."""

    def step(number):
        return GribStep("some", lambda p, output, **_: first_message(p, output), number)

    a = one.download(":TMP:", preprocess=step({"n": 1}))
    b = one.download(":TMP:", preprocess=step({"n": 2}))
    both = one.download(":TMP:", preprocess=[step({"n": 1}), step({"n": 2})])
    assert len({a, b, both}) == 3


def test_nothing_is_saved_if_a_step_fails(one, save_dir):
    """The error says which step it was."""

    def broken(path, output):
        Path(output).write_bytes(b"half")
        raise RuntimeError("no")

    with pytest.raises(RuntimeError) as error:
        one.download(":TMP:", preprocess=GribStep("broken", broken))
    assert "'broken'" in error.value.__notes__[0]
    assert names(save_dir) == []


def test_xarray_removes_the_changed_file(one, save_dir):
    """As it does with other subsets."""
    ds = one.xarray(":TMP:2 m|:TMP:500", preprocess=GribStep("first", first_message))
    assert list(ds.data_vars) == ["t"]
    assert names(save_dir) == []


def test_several_files(several, save_dir, tmp_path):
    """Each file is changed for download(), and the joined one for write_grib()."""
    step = GribStep("first", first_message)
    joined = several.write_grib(tmp_path / "mine.grib2", ":TMP:", preprocess=step)
    assert joined == tmp_path / "mine.grib2"
    assert joined.read_bytes().count(b"7777") == 1

    paths = several.download(":TMP:", preprocess=step)
    assert [path.name.endswith("__first") for path in paths] == [True] * 3
    assert len(names(save_dir)) == 3


def test_changed_files_are_used_again(several, web, save_dir):
    """xarray() joins what download() saved with the same steps."""
    step = GribStep("first", first_message)
    several.download(":TMP:", preprocess=step)
    asked = len(web.requests)
    ds = several.xarray(":TMP:", preprocess=step, write_to=True)
    assert ds.sizes["step"] == 3
    assert len(web.requests) == asked
    assert [name for name in names(save_dir) if "bulk" in name and "__first" in name]


def test_status_names_changed_files(one):
    """They are in the list of files on this computer."""
    step = GribStep("first", first_message)
    one.download(":TMP:", preprocess=step)
    one.download(preprocess=step)
    one.download(":TMP:")
    assert sorted(what for _, what in one._saved_files()) == [
        "selected fields",
        "selected fields, preprocessed",
        "whole file, preprocessed",
    ]


# ── Functions for Datasets ─────────────────────────────────────────────────


@pytest.mark.parametrize("engine", ["cfgrib", "gribberish"])
def test_a_function_changes_a_dataset(one, engine):
    """It is called for each node if the result is a DataTree."""
    pytest.importorskip(engine)
    tree = one.xarray(":TMP:", engine=engine, preprocess=lambda ds: ds * 0)
    nodes = tree.subtree if isinstance(tree, xr.DataTree) else [tree]
    fields = [var for node in nodes for var in node.data_vars.values()]
    assert len(fields) == 2
    assert all((var == 0).all() for var in fields)


def test_a_function_for_several_files(several):
    """The region is the same as after loading everything."""
    everything = several.xarray(":TMP:2 m")
    ds = several.xarray(":TMP:2 m", preprocess=tropics)
    assert dict(ds.sizes) == {"step": 3, "latitude": 5, "longitude": 10}
    xr.testing.assert_equal(ds, tropics(everything))


def test_a_function_for_several_members(web):
    """It is called for each member, before they are joined."""
    H = GEFS(RUN, 6, member=[1, 2])
    for model in H:
        put(web, model)
    ds = H.xarray(":TMP:2 m", preprocess=tropics)
    assert dict(ds.sizes) == {"member": 2, "latitude": 5, "longitude": 10}


def test_steps_and_functions_together(one):
    """Steps for the GRIB file come first."""
    step = GribStep("first", first_message)
    ds = one.xarray(":TMP:", preprocess=[step, tropics])
    assert ds.sizes == {"latitude": 5, "longitude": 10}
    with pytest.raises(ValueError, match="must come before"):
        one.xarray(":TMP:", preprocess=[tropics, step])


def test_a_region_does_not_need_memory_for_everything(web):
    """Cfgrib would make room for the whole grid of all fields, and keep it."""
    grid = GLOBAL_GRID | {
        "Ni": 360,
        "Nj": 181,
        "iDirectionIncrementInDegrees": 1,
        "jDirectionIncrementInDegrees": 1,
        "longitudeOfLastGridPointInDegrees": 359,
    }
    H = GFS(RUN, range(20))
    for model in H:
        put(web, model, grid=grid)
    everything = H.xarray(":TMP:2 m").t2m

    opened = H.xarray(":TMP:2 m", remove_file=False, write_to=True)
    tracemalloc.start()
    part = tropics(opened).load()
    kept, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert part.t2m.equals(tropics(everything))
    assert kept < part.t2m.nbytes + everything.nbytes / 10
    assert peak < everything.nbytes / 2


def test_parts_of_a_field_are_right(several):
    """Every way to choose a part gives the same as choosing from everything."""
    lazy = several.xarray(":TMP:2 m", remove_file=False, write_to=True).t2m
    whole = lazy.copy(deep=True).load()
    lazy = several.xarray(":TMP:2 m", remove_file=False, overwrite=True).t2m
    for step in (1, slice(None, None, -1), [2, 0], slice(1, None)):
        for lat in (3, slice(2, 9, 3), slice(None, None, -1), [5, 1]):
            for lon in (7, slice(4, 9), slice(None)):
                where = {"step": step, "latitude": lat, "longitude": lon}
                assert lazy.isel(where).equals(whole.isel(where)), where


# ── Mistakes ───────────────────────────────────────────────────────────────


def test_wrong_things_are_refused(one, web):
    """Before anything is downloaded."""
    with pytest.raises(TypeError, match="only work with xarray"):
        one.download(T2M, preprocess=tropics)
    with pytest.raises(TypeError, match="only work with xarray"):
        one.write_grib("x.grib2", T2M, preprocess=tropics)
    with pytest.raises(TypeError, match="not possible"):
        one.xarray(T2M, preprocess=BOX)
    with pytest.raises(TypeError, match=r"Call region\(\.\.\.\)"):
        one.xarray(T2M, preprocess=region)
    assert not web.requests
    with pytest.raises(TypeError, match="must return a Dataset, not DataArray"):
        one.xarray(T2M, preprocess=lambda ds: ds.t2m)


def test_netcdf_models_have_sel_instead():
    """They read only a part of the file on the server."""
    with pytest.raises(ValueError, match="sel="):
        UKV(RUN).xarray(preprocess=tropics)


def test_missing_wgrib2(one, web, monkeypatch):
    """The error comes before the download, and names the other way."""
    monkeypatch.setattr(wgrib2, "wgrib2", None)
    with pytest.raises(FileNotFoundError, match=r"ds\.sel"):
        one.download(T2M, preprocess=region(BOX))
    assert not web.requests


@pytest.mark.parametrize(
    "extent", [(1, 2, 3), (-114, -109, 42, 37), (37, 42, -114, -109), (5, 5, 1, 2)]
)
def test_a_wrong_box(extent):
    """It is noticed when the step is made."""
    with pytest.raises(ValueError, match="lon_min, lon_max, lat_min, lat_max"):
        region(extent)


def test_a_wrong_grid(tmp_path):
    """Exactly one way to choose the grid is needed."""
    with pytest.raises(ValueError, match="or like, or grid"):
        regrid()
    with pytest.raises(ValueError, match="together"):
        regrid(extent=BOX)
    with pytest.raises(FileNotFoundError):
        regrid(like=tmp_path / "missing.grib2")


def test_labels():
    """A region can be read from the name of a file."""
    assert region((-114, -109.5, 37, 42)).label == "region-114W-109.5W-37N-42N"
    assert region((170, -170, -10, 0)).label == "region-170E-170W-10S-0N"
    assert earth_relative().label == "earth_relative"
    assert (
        regrid(extent=BOX, spacing=1).label
        != regrid(extent=BOX, spacing=1, interpolation="neighbor").label
    )
    with pytest.raises(ValueError, match="file name"):
        GribStep("a/b", first_message)


# ── With the real wgrib2 ───────────────────────────────────────────────────


@needs_wgrib2
def test_region(web):
    """The box is smaller, and its values are those of the whole grid."""
    H = put(web, HRRR(RUN, 6), grid=HRRR_GRID)
    path = H.download(T2M, preprocess=region(BOX))
    assert path.name.endswith("__region-110W-90W-30N-45N")
    ds = H.xarray(T2M, preprocess=region(BOX))
    whole = H.xarray(T2M)
    assert ds.t2m.size < whole.t2m.size
    for point in (ds.isel(y=0, x=0), ds.isel(y=-1, x=-1)):
        away = abs(whole.latitude - point.latitude)
        away = away + abs(whole.longitude - point.longitude)
        same = whole.isel(away.argmin(...))
        assert float(same.t2m) == pytest.approx(float(point.t2m), abs=1e-3)


@needs_wgrib2
def test_region_of_several_files(several, tmp_path):
    """The joined file is an ordinary GRIB file, with an index."""
    box = region((0, 90, -20, 20))
    path = several.write_grib(tmp_path / "tropics.grib2", ":TMP:2 m", preprocess=box)
    assert len((tmp_path / "tropics.grib2.idx").read_text().splitlines()) == 3
    assert path.read_bytes().count(b"7777") == 3
    ds = several.xarray(":TMP:2 m", preprocess=box)
    whole = several.xarray(":TMP:2 m")
    # wgrib2 writes the rows from south to north.
    assert ds.latitude.values.tolist() == [-20, -10, 0, 10, 20]
    expected = tropics(whole).t2m.isel(latitude=slice(None, None, -1))
    np.testing.assert_allclose(ds.t2m, expected, atol=1e-3)


@needs_wgrib2
def test_winds(web):
    """Steps are done in their order."""
    H = put(web, HRRR(RUN, 6), grid=HRRR_GRID | {"uvRelativeToGrid": 1})
    steps = [region(BOX), earth_relative()]
    ds = H.xarray(WIND, preprocess=steps)
    assert ds.u10.attrs["GRIB_uvRelativeToGrid"] == 0
    ds = H.xarray(WIND, preprocess=[*steps, wind_speed_direction()])
    np.testing.assert_allclose(ds.si10, 5, atol=0.05)


@needs_wgrib2
def test_regrid(one):
    """A latitude-longitude grid with another spacing."""
    ds = one.xarray(T2M, preprocess=regrid(extent=BOX, spacing=5))
    assert ds.latitude.values.tolist() == [30, 35, 40, 45]
    np.testing.assert_allclose(ds.t2m.isel(longitude=0), 300 - ds.latitude / 2, 1e-4)
