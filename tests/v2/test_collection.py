"""Several dates, steps or options given to a model at once."""

from __future__ import annotations

import copy
from datetime import datetime, timedelta
from pathlib import Path
from typing import ClassVar
from unittest.mock import patch

import polars as pl
import pytest
import xarray as xr

from herbie.v2 import (
    GEFS,
    GFS,
    HRRR,
    DataNotFoundError,
    HerbieCollection,
    HerbieModel,
)
from herbie.v2._collection import _with_values
from herbie.v2._display import plain_text
from herbie.v2._sources import GribSource
from herbie.v2._xarray import join_options

RUNS = ["2026-12-22 12:00", "2026-12-22 18:00"]


@pytest.fixture
def ensemble(fake):
    """Return a model with members, of which 0, 1 and "avg" are published."""
    for member in (0, 1, "avg"):
        fake.add_ncep(f"/ens/fake.2026122212.m{member}.f06.grib2")
    url = fake.server.url

    class Ensemble(HerbieModel):
        MODEL_NAME = "ENS"
        PARAMS: ClassVar[dict] = {
            "member": {
                "default": 0,
                "valid": [0, 1, 2, "avg"],
                "aliases": {"control": 0},
            }
        }

        def _build_sources(self):
            name = f"fake.{self.date:%Y%m%d%H}.m{self.params['member']}.f06.grib2"
            return {"main": GribSource(f"{url}/ens/{name}")}

    def make(member, **kwargs):
        options = {"save_dir": fake.save_dir, "verbose": False} | kwargs
        return Ensemble("2026-12-22 12:00", 6, member=member, **options)

    return make


@pytest.fixture
def runs(fake):
    """Return a collection of two runs that both exist."""
    for run in ("2026122212", "2026122218"):
        fake.add_ncep(f"/main/fake.{run}.f06.grib2", run)
    return fake.ncep_class()(RUNS, step=6, save_dir=fake.save_dir, verbose=False)


# ── Which object is made ───────────────────────────────────────────────────


def test_single_values_still_give_one_object():
    """Nothing changes for one file, also with a list of sources."""
    assert type(HRRR("2026-12-22", step=6, priority=["aws", "google"])) is HRRR
    assert type(HRRR(datetime(2026, 12, 22))) is HRRR
    assert type(copy.copy(HRRR("2026-12-22"))) is HRRR


@pytest.mark.parametrize(
    "steps", [[0, 6], (0, 6), range(0, 12, 6), pl.Series([0, 6]), iter([0, 6])]
)
def test_several_steps(steps):
    """Anything that holds several values will do."""
    H = HRRR("2026-12-22", step=steps)
    assert isinstance(H, HerbieCollection)
    assert [m.step for m in H] == [0, 6]


def test_a_list_of_one_is_still_a_collection():
    """The type depends on what is written, not on how long the list is."""
    assert isinstance(HRRR(["2026-12-22"]), HerbieCollection)


def test_every_combination_is_made_in_order():
    """Dates change slowest, then steps, then options."""
    H = GEFS(["2026-12-22", "2026-12-23"], member=[0, 1], step=[0, 6])
    assert len(H) == 8
    assert [(m.date.day, m.step, m.params["member"]) for m in H[:5]] == [
        (22, 0, 0),
        (22, 0, 1),
        (22, 6, 0),
        (22, 6, 1),
        (23, 0, 0),
    ]


def test_the_same_file_is_not_made_twice():
    """Two spellings of a value are one file."""
    assert len(GEFS("2026-12-22", member=[0, "control", 1])) == 2


def test_mistakes_are_still_explained():
    """The messages are those for one object."""
    with pytest.raises(TypeError, match="Did you mean 'step'"):
        HRRR("2026-12-22", fxx=[0, 1])
    with pytest.raises(ValueError, match="Invalid product='nope'"):
        HRRR("2026-12-22", product=["sfc", "nope"])
    with pytest.raises(ValueError, match="at least one step"):
        HRRR("2026-12-22", step=[])
    with pytest.raises(TypeError, match="latest\\(\\) looks for one file"):
        GFS.latest(step=[0, 6])


# ── Inventory ──────────────────────────────────────────────────────────────


def test_inventory_names_the_option_that_differs(ensemble):
    """Otherwise the rows of two members could not be told apart."""
    df = ensemble([0, 1]).inventory("TMP:2 m", verbose=False)
    assert df["member"].to_list() == [0, 1]
    mixed = ensemble([0, "avg"]).inventory("TMP:2 m", verbose=False)
    assert mixed["member"].to_list() == ["0", "avg"]


def test_expressions_can_use_the_option_that_differs(ensemble):
    """And leaving a file out on purpose gives no warning."""
    df = ensemble([0, 1]).inventory(["TMP", pl.col("member") == 1], verbose=False)
    assert set(df["member"]) == {1}


def test_expressions_can_use_the_run_and_the_step(runs):
    """They are columns of the result, so it must be possible to filter on them."""
    late = datetime(2026, 12, 22, 18)
    found = runs.inventory(["TMP", pl.col("model_init_time") == late], verbose=False)
    assert set(found["model_init_time"]) == {late}
    both = runs.inventory(["TMP", pl.col("step") == 6], verbose=False)
    assert both.filter(pl.col("model_init_time") == late).equals(found)
    # Search strings are matched as for a single file, so without these columns.
    assert runs.inventory(":6:$", verbose=False).is_empty()


def test_a_missing_run_is_always_reported(runs, fake):
    """Data that could not be found is never dropped silently."""
    dates = ["2026-12-22 12:00", "2026-12-23 00:00"]
    H = fake.ncep_class()(dates, step=6, save_dir=fake.save_dir, verbose=False)
    with pytest.warns(UserWarning, match="1 of 2"):
        H.inventory("TMP", verbose=False)
    with pytest.raises(Exception, match="1 of 2"):
        H.inventory("TMP", errors="raise", verbose=False)


# ── Download ───────────────────────────────────────────────────────────────


def test_download_gives_one_file_each(runs):
    """These are the same files that single objects would make."""
    paths = runs.download("TMP", verbose=False)
    assert paths == [m._subset_path("TMP") for m in runs]
    assert all(p.read_bytes().count(b"GRIB") == 2 for p in paths)


def test_download_whole_files(runs, server):
    """Without a search the files are copies of the originals."""
    paths = runs.download(verbose=False)
    assert [p.read_bytes() for p in paths] == [
        server.files[f"/main/{p.name}"] for p in paths
    ]


def test_write_grib_joins_everything(runs, tmp_path):
    """The messages of all files, in order."""
    target = tmp_path / "all.grib2"
    assert runs.write_grib(target, "TMP", verbose=False) == target
    single = [m.download("TMP").read_bytes() for m in runs]
    assert target.read_bytes() == b"".join(single)


def test_write_grib_never_returns_another_search(runs, tmp_path):
    """An existing file may hold something else entirely."""
    target = tmp_path / "all.grib2"
    runs.write_grib(target, "TMP", verbose=False)
    with pytest.raises(FileExistsError, match="overwrite=True"):
        runs.write_grib(target, "RH", verbose=False)
    runs.write_grib(target, "RH", overwrite=True, verbose=False)
    assert target.read_bytes().count(b"GRIB") == 2


def test_xarray_can_make_up_a_name(runs, fake):
    """The name depends on the search, so using the file again is safe."""

    def files() -> set[Path]:
        return set(fake.save_dir.glob("*.grib2"))

    with patch("herbie.v2._xarray.load_xarray"):
        runs.xarray("TMP", write_to=True, verbose=False)
        (tmp,) = files()
        runs.xarray("TMP", write_to=True, verbose=False)
        assert files() == {tmp}
        runs.xarray("RH", write_to=True, verbose=False)
    assert len(files()) == 2


def test_write_grib_works_for_one_object(fake, ncep_file, tmp_path):
    """The same method for one file or many."""
    target = tmp_path / "one.grib2"
    assert fake.ncep().write_grib(target, "TMP") == target
    assert target.read_bytes().count(b"GRIB") == 2


@pytest.mark.parametrize("several", [True, False])
def test_download_says_where_joining_went(runs, tmp_path, several, server):
    """Its earlier arguments, and those that never existed, are an error."""
    H = runs if several else runs[0]
    server.requests.clear()
    for old in ({"write_to": tmp_path / "x.grib2"}, {"partition_by": "step"}):
        with pytest.raises(TypeError, match=r"Use H.write_grib\(path, search\)"):
            H.download("TMP", **old)
    with pytest.raises(TypeError, match=r"argument 'serach'\.$"):
        H.download(serach="TMP")
    assert not server.requests


@pytest.mark.parametrize("several", [True, False])
def test_the_file_comes_before_the_search(runs, tmp_path, several, server):
    """Other methods begin with the search, so this is an easy mistake."""
    H = runs if several else runs[0]
    server.requests.clear()
    with pytest.raises(ValueError, match="The file comes first"):
        H.write_grib(":TMP:2 m", str(tmp_path / "t2m.GRIB2"))
    assert not server.requests


def test_write_grib_without_a_search_joins_whole_files(runs, server, tmp_path):
    """As ``download()`` without one gets whole files."""
    path = runs.write_grib(tmp_path / "all.grib2", verbose=False)
    whole = [m.download().read_bytes() for m in runs]
    assert path.read_bytes() == b"".join(whole)


def test_partition_by_variable(runs, tmp_path):
    """One file per variable, each holding messages from every run."""
    paths = runs.write_grib(
        tmp_path / "x.grib2", "2 m", partition_by="variable", verbose=False
    )
    assert len(paths) == 2
    assert all(p.read_bytes().count(b"GRIB") == 2 for p in paths)


def test_partition_names_keep_minutes():
    """Runs 15 minutes apart must not share a file name."""
    names = {
        _with_values(Path("x"), ["date"], [datetime(2026, 12, 22, 12, minute)]).name
        for minute in (0, 15, 30, 45)
    }
    assert len(names) == 4


def test_partition_by_member(ensemble, tmp_path):
    """Any option that differs can be used to split the output."""
    paths = ensemble([0, 1]).write_grib(
        tmp_path / "x.grib2", "TMP", partition_by="member", verbose=False
    )
    assert [p.name.rpartition("__")[2] for p in paths] == [
        "member-0.grib2",
        "member-1.grib2",
    ]


def names(paths) -> list[str]:
    """Return the file names."""
    return [path.name for path in paths]


def test_partition_by_adds_the_value_to_the_name(runs, ensemble, tmp_path):
    """The folder and the ending are kept."""
    target = tmp_path / "new" / "t2m.grib2"
    paths = runs.write_grib(target, "TMP", partition_by="date", verbose=False)
    assert names(paths) == [
        "t2m__date-20261222T1200Z.grib2",
        "t2m__date-20261222T1800Z.grib2",
    ]
    assert {path.parent for path in paths} == {target.parent}
    assert not target.exists()
    paths = ensemble([0, "avg"]).write_grib(
        target, "2 m", partition_by=["member", "variable"], verbose=False
    )
    assert names(paths) == [
        "t2m__member-0__variable-TMP.grib2",
        "t2m__member-0__variable-RH.grib2",
        "t2m__member-avg__variable-TMP.grib2",
        "t2m__member-avg__variable-RH.grib2",
    ]
    assert all(path.read_bytes().count(b"GRIB") == 1 for path in paths)


def test_partition_by_an_option_with_one_value(ensemble, tmp_path):
    """The names do not depend on how many members were asked for."""
    paths = ensemble([1]).write_grib(
        tmp_path / "x.grib2", "TMP", partition_by="member", verbose=False
    )
    assert names(paths) == ["x__member-1.grib2"]


def test_only_a_grib_ending_is_an_ending():
    """Model files often have dots in their name."""
    assert _with_values(Path("a/hrrr.t00z"), ["step"], [6]) == Path(
        "a/hrrr.t00z__step-6"
    )
    assert _with_values(Path("x.GRB2"), ["step"], [6]).name == "x__step-6.GRB2"


def test_partitions_never_replace_a_file_by_accident(runs, tmp_path, server):
    """All names are checked before anything is downloaded."""
    target = tmp_path / "x.grib2"
    first, _ = runs.write_grib(target, "TMP", partition_by="date", verbose=False)
    first.unlink()
    server.requests.clear()
    with pytest.raises(FileExistsError, match="overwrite=True"):
        runs.write_grib(target, "RH", partition_by="date", verbose=False)
    assert not server.requests
    assert not first.exists()
    again = runs.write_grib(
        target, "RH", partition_by="date", overwrite=True, verbose=False
    )
    assert len(again) == 2


def test_partition_one_object(fake, ncep_file, tmp_path):
    """The same arguments for one file or many."""
    H = fake.ncep()
    target = tmp_path / "sfc.grib2"
    paths = H.write_grib(target, "2 m", partition_by="variable")
    assert names(paths) == ["sfc__variable-TMP.grib2", "sfc__variable-RH.grib2"]
    with patch("herbie.v2._xarray.load_xarray"):
        opened = H.xarray(
            "2 m", partition_by="variable", write_to=target, overwrite=True
        )
    assert len(opened) == 2
    assert all(path.exists() for path in paths)


def test_the_overwrite_setting_of_the_object_counts(fake, ncep_file, tmp_path):
    """It does not have to be repeated for ``write_grib()``."""
    target = tmp_path / "x.grib2"
    target.write_bytes(b"old")
    assert fake.ncep(overwrite=True).write_grib(target, "TMP") == target
    assert target.read_bytes() != b"old"


def test_a_missing_file_is_reported(ensemble):
    """The others are still downloaded, unless asked otherwise."""
    H = ensemble([0, 1, 2])
    with pytest.warns(UserWarning, match="1 of 3 files could not be downloaded"):
        assert len(H.download("TMP", verbose=False)) == 2
    with pytest.raises(Exception, match="1 of 3"):
        H.download("TMP", errors="raise", verbose=False)


# ── xarray and display ─────────────────────────────────────────────────────


def test_xarray_keeps_only_a_named_file(runs, tmp_path, fake):
    """Without write_to the joined file is temporary."""
    target = tmp_path / "all.grib2"
    with patch("herbie.v2._xarray.load_xarray"):
        runs.xarray("TMP", verbose=False)
        assert not list(fake.save_dir.rglob("*.grib2"))
        runs.xarray("TMP", write_to=target, verbose=False)
        runs[0].xarray("TMP", write_to=tmp_path / "one.grib2")
    assert target.exists()
    assert (tmp_path / "one.grib2").exists()


def test_xarray_keeps_files_that_already_existed(runs):
    """Only files created by the call itself may be deleted."""
    with patch("herbie.v2._xarray.load_xarray"):
        runs.xarray("TMP", write_to=True, verbose=False)
        (path,) = runs[0].save_dir.glob("*.grib2")
        runs.xarray("TMP", verbose=False)
    assert path.exists()


def data_requests(server) -> list:
    """Return the requests for GRIB files, and not for their indexes."""
    return [r for r in server.requests if r[1].endswith(".grib2")]


def test_downloaded_files_are_used_again(runs, server, tmp_path):
    """Joining copies the fields from the files that are already here."""
    search = "TMP|GRD"  # With a gap between the fields.
    separate = b"".join(p.read_bytes() for p in runs.download(search, verbose=False))
    server.requests.clear()
    with patch("herbie.v2._xarray.load_xarray"):
        runs.xarray(search, verbose=False)
    joined = runs.write_grib(tmp_path / "all.grib2", search, verbose=False)
    target, columns = tmp_path / "part.grib2", ["date", "variable"]
    parts = [
        path.read_bytes()
        for path in runs.write_grib(target, search, partition_by=columns, verbose=False)
    ]
    assert not data_requests(server)
    assert joined.read_bytes() == separate
    # Every field is still itself: the same as when it is downloaded.
    again = runs.write_grib(
        target, search, partition_by=columns, overwrite=True, verbose=False
    )
    assert data_requests(server)
    assert parts == [path.read_bytes() for path in again]


def test_saved_fields_are_the_right_ones(runs, server, tmp_path):
    """Each variable gets its own bytes, from here or from the server."""

    def split(name, **options):
        paths = runs.write_grib(
            tmp_path / name,
            "TMP|GRD",
            partition_by=["date", "variable"],
            verbose=False,
            **options,
        )
        return [path.read_bytes() for path in paths]

    remote = split("remote.grib2")
    runs.download("TMP|GRD", verbose=False)
    server.requests.clear()
    assert split("local.grib2") == remote
    assert not data_requests(server)


def test_only_what_is_missing_is_downloaded(runs, server, tmp_path):
    """A file that is not here, or is damaged, comes from the server."""
    expected = b"".join(p.read_bytes() for p in runs.download("TMP", verbose=False))
    first, second = (m._subset_path("TMP") for m in runs)
    first.unlink()
    server.requests.clear()
    one = runs.write_grib(tmp_path / "1.grib2", "TMP", verbose=False)
    assert {"2026122212" in r[1] for r in data_requests(server)} == {True}
    second.write_bytes(second.read_bytes()[:-1])
    two = runs.write_grib(tmp_path / "2.grib2", "TMP", verbose=False)
    assert one.read_bytes() == two.read_bytes() == expected


def test_xarray_passes_the_engine_on(runs, monkeypatch):
    """``engine`` works for several files just as it does for one."""
    monkeypatch.setattr("herbie.v2._xarray.find_spec", lambda _: object())
    with patch("herbie.v2._xarray.load_xarray") as load:
        runs.xarray("TMP", engine="gribberish", verbose=False)
    assert load.call_args.kwargs["engine"] == "gribberish"


def test_display_counts_every_member(ensemble):
    """Two members of one run and step are two files."""
    H = ensemble([0, 1])
    text = plain_text(H)
    assert "2 files" in text
    assert "member=0, 1" in text
    H.inventory("TMP", verbose=False)
    assert "write_grib" in H._repr_html_()


# ── Options in xarray ──────────────────────────────────────────────────────


def field(value: float, *, steps=(0, 6), x=(0, 1), name="t2m") -> xr.Dataset:
    """Return a small Dataset like those of cfgrib."""
    step = pl.Series(steps).cast(pl.Duration("ns")).to_numpy()
    return xr.Dataset(
        {name: (("step", "x"), [[value] * len(x)] * len(steps))},
        coords={"step": step, "x": list(x)},
    )


def test_xarray_opens_each_member_on_its_own(ensemble):
    """In one file, cfgrib would keep only one of the mean and the spread."""
    opened = []

    def load(path, **_):
        opened.append(path.read_bytes().count(b"GRIB"))
        return field(len(opened))

    with patch("herbie.v2._xarray.load_xarray", load):
        ds = ensemble([1, "avg"]).xarray("TMP:2 m", verbose=False)
    assert opened == [1, 1]
    assert ds["member"].to_index().to_list() == ["1", "avg"]
    assert ds["t2m"].isel(step=0, x=0).values.tolist() == [1, 2]


def test_xarray_leaves_out_a_missing_member(ensemble):
    """It is reported once, and the others are opened."""
    with (
        patch("herbie.v2._xarray.load_xarray", lambda *_, **__: field(1)),
        pytest.warns(UserWarning, match="1 of 3") as caught,
    ):
        ds = ensemble([0, 1, 2]).xarray("TMP:2 m", verbose=False)
    assert ds["member"].to_index().to_list() == [0, 1]
    assert len(caught) == 1


def test_xarray_refuses_to_mix_members_in_one_file(ensemble, tmp_path):
    """Better an error than a Dataset that lacks a member."""
    H = ensemble([0, "avg"])
    with pytest.raises(ValueError, match="cannot be told apart"):
        H.xarray("TMP", write_to=tmp_path / "all.grib2", verbose=False)
    with pytest.raises(ValueError, match="cannot be told apart"):
        H.xarray("TMP", partition_by="step", verbose=False)


def test_options_on_other_grids_become_branches():
    """Joining them would fill the gaps between the grids with NaN."""
    tree = join_options(["product"], {("a",): field(1), ("b",): field(2, x=(0, 2))})
    assert isinstance(tree, xr.DataTree)
    assert list(tree.children) == ["a", "b"]


def test_a_member_that_lacks_a_step_gets_nan():
    """The other members keep all their steps."""
    ds = join_options(["member"], {(0,): field(1), (1,): field(2, steps=(0,))})
    assert dict(ds.sizes) == {"member": 2, "step": 2, "x": 2}
    assert int(ds["t2m"].isnull().sum()) == 2


def test_resolve_checks_every_file(runs, fake, server):
    """Afterwards the view shows which files there are, without more requests."""
    del server.files["/main/fake.2026122212.f06.grib2"]
    runs = HerbieCollection(list(runs))
    assert runs.resolve() is runs
    found = [one.grib is not None for one in runs]
    assert True in found
    assert found.count(False) == 1
    server.requests.clear()
    assert "1 found, 1 not found" in plain_text(runs)
    assert not server.requests


def test_resolve_can_switch_to_another_source(runs):
    """The names of sources are passed on, and mistakes in them explained."""
    with pytest.raises(ValueError, match="Unknown source"):
        runs.resolve("aws")
    assert {one.grib_source for one in runs.resolve("main")} == {"main"}


def test_a_collection_is_never_empty():
    """It would not know which model it is for."""
    with pytest.raises(ValueError, match="at least one file"):
        HerbieCollection([])


def test_xarray_follows_the_overwrite_setting(fake, ncep_file, server):
    """As ``download()`` does; an old file must not be opened instead."""
    H = HerbieCollection([fake.ncep(overwrite=True)])
    with patch("herbie.v2._xarray.load_xarray"):
        H.xarray("TMP", remove_file=False)
        server.requests.clear()
        H.xarray("TMP", remove_file=False)
    assert server.count("GET")["/main/fake.2026122212.f06.grib2"]


@pytest.mark.parametrize("engine", ["cfgrb", "gribberish"])
def test_the_engine_is_checked_before_downloading(runs, server, engine, monkeypatch):
    """A mistake must not cost a long download."""
    monkeypatch.setattr("herbie.v2._xarray.find_spec", lambda _: None)
    server.requests.clear()
    with pytest.raises((ValueError, ImportError), match="engine"):
        runs.xarray("TMP", engine=engine)
    with pytest.raises((ValueError, ImportError), match="engine"):
        runs[0].xarray("TMP", engine=engine)
    assert not server.requests


def test_partitions_need_a_column_and_a_plain_file_name(runs, tmp_path):
    """Both mistakes are found before anything is downloaded."""
    with pytest.raises(ValueError, match="Available"):
        runs.write_grib(tmp_path / "x.grib2", "TMP", partition_by="levle")
    with pytest.raises(IsADirectoryError, match="is a folder"):
        runs.write_grib(tmp_path, "TMP")


def test_long_lists_of_problems_are_cut(fake):
    """Fifty missing files give a short message, not fifty lines."""
    H = fake.ncep_class()(
        "2026-12-22", step=range(8), save_dir=fake.save_dir, verbose=False
    )
    with pytest.raises(DataNotFoundError) as caught:
        H.download("TMP")
    lines = str(caught.value).splitlines()
    assert lines[0].startswith("8 of 8 files could not be downloaded")
    assert lines[-1].strip() == "… and 3 more"
    assert len(lines) == 7


def test_values_in_file_names():
    """Every column of an inventory can be used, also where it has no value."""
    names = ["a", "b", "c"]
    values = [None, timedelta(hours=6), "> 0.254 mm/h"]
    path = _with_values(Path("x.grib2"), names, values)
    assert path.name == "x__a-none__b-6h__c-gt_0.254_mm_h.grib2"


def test_a_slice_is_a_smaller_collection(fake):
    """It has the same methods, and knows what was already read."""
    for step in (0, 6, 12):
        fake.add_ncep(f"/main/fake.2026122212.f{step:02d}.grib2")
    H = fake.ncep(step=[0, 6, 12])
    H.inventory()
    fake.server.requests.clear()
    few = H[:2]
    assert isinstance(few, HerbieCollection)
    assert few.inventory("RH")["step"].to_list() == [0, 6]
    assert not fake.server.requests
    assert len(few.download("RH")) == 2
    assert [one.step for one in H[::-1]] == [12, 6, 0]
    assert isinstance(H[-1:], HerbieCollection)
    assert H[-1] is H[-1:][0]
    # A table of a part of the files works for all of them.
    assert len(H.download(few.inventory("TMP"))) == 2
    with pytest.raises(IndexError, match="no files"):
        H[5:]
