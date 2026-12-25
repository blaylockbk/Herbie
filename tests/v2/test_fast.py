"""Bulk downloads over many dates and steps."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import polars as pl
import pytest

from herbie.v2 import FastHerbie


@pytest.fixture
def bulk(fake):
    """Return a FastHerbie over two runs that both exist."""
    fake.add_ncep("/main/fake.2026122212.f06.grib2", "2026122212")
    fake.add_ncep("/main/fake.2026122218.f06.grib2", "2026122218")

    def make(dates=("2026-12-22 12:00", "2026-12-22 18:00"), **kwargs):
        return FastHerbie(
            dates,
            model=fake.ncep_class(),
            step=6,
            save_dir=fake.save_dir,
            verbose=False,
            **kwargs,
        )

    return make


def test_messages_from_all_runs_go_into_one_file(bulk):
    """Two runs with two TMP messages each give four messages."""
    path = bulk().download("TMP", verbose=False)
    assert path.read_bytes().count(b"GRIB") == 4


def test_partition_by_variable(bulk):
    """One file per variable, each holding messages from every run."""
    paths = bulk().download("2 m", partition_by="variable", verbose=False)
    assert len(paths) == 2
    assert all(p.read_bytes().count(b"GRIB") == 2 for p in paths)


def test_expressions_can_use_the_run_and_the_step(bulk):
    """They are columns of the result, so it must be possible to filter on them."""
    found = bulk().inventory(
        ["TMP", pl.col("model_init_time") == datetime(2026, 12, 22, 18)], verbose=False
    )
    assert set(found["model_init_time"]) == {datetime(2026, 12, 22, 18)}
    assert found.equals(
        bulk("2026-12-22 18:00").inventory(["TMP", pl.col("step") == 6], verbose=False)
    )
    # Search strings are matched as for a single file, so without these columns.
    assert bulk().inventory(":6:$", verbose=False).is_empty()


def test_a_missing_run_is_always_reported(bulk):
    """Data that could not be found is never dropped silently."""
    dates = ["2026-12-22 12:00", "2026-12-23 00:00"]
    with pytest.warns(UserWarning, match="1 of 2"):
        bulk(dates).inventory("TMP", verbose=False)
    with pytest.raises(Exception, match="1 of 2"):
        bulk(dates).inventory("TMP", errors="raise", verbose=False)


def test_label_does_not_reuse_a_file_from_another_search(bulk):
    """Different searches under one label give different files."""
    fast = bulk(label="mine")
    tmp = fast.download("TMP", verbose=False)
    wind = fast.download("GRD", verbose=False)
    assert tmp != wind
    assert tmp.name.startswith("mine")


def test_xarray_keeps_files_that_already_existed(bulk):
    """Only files created by the call itself may be deleted."""
    fast = bulk()
    path = fast.download("TMP", verbose=False)
    with patch("herbie.v2._xarray.load_xarray"):
        fast.xarray("TMP", verbose=False)
    assert path.exists()


def test_xarray_never_deletes_a_file_the_user_named(bulk, tmp_path):
    """``dest=`` is a request to keep the file."""
    dest = tmp_path / "keep.grib2"
    with patch("herbie.v2._xarray.load_xarray"):
        bulk().xarray("TMP", dest=dest, verbose=False)
    assert dest.exists()


def test_xarray_passes_the_engine_on(bulk):
    """``engine`` works in bulk just as it does for one file."""
    with patch("herbie.v2._xarray.load_xarray") as load:
        bulk().xarray("TMP", engine="gribberish", verbose=False)
    assert load.call_args.kwargs["engine"] == "gribberish"


def test_partition_names_keep_minutes():
    """Runs 15 minutes apart must not share a file name."""
    names = {
        FastHerbie._partition_filename(
            "x", (datetime(2026, 12, 22, 12, minute),), ["model_init_time"]
        )
        for minute in (0, 15, 30, 45)
    }
    assert len(names) == 4
