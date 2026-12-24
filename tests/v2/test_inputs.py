"""Arguments are checked when the object is created, before any download."""

from __future__ import annotations

from datetime import datetime, timedelta

import polars as pl
import pytest

from herbie.v2 import HRRR, NBM

phase1 = pytest.mark.xfail(reason="fixed in phase 1 (correct core)")


@phase1
@pytest.mark.parametrize("name", ["fxx", "prodct", "resolutoin"])
def test_unknown_arguments_are_rejected(name):
    """A misspelled argument is an error, not silently ignored."""
    with pytest.raises(TypeError, match=name):
        HRRR("2026-12-22", **{name: 6})


@phase1
def test_bad_priority_names_the_valid_sources():
    """An unknown source name lists the ones that exist."""
    with pytest.raises(ValueError, match="aws"):
        HRRR("2026-12-22", priority=["nowhere"])


@phase1
def test_priority_accepts_a_single_name():
    """``priority="aws"`` means one source, not four letters."""
    assert list(HRRR("2026-12-22", priority="aws").SOURCES) == ["aws"]


@phase1
def test_time_zones_are_converted_to_utc():
    """06:00 at UTC-6 is the 12 UTC run."""
    assert HRRR("2026-12-22T06:00-06:00").date == datetime(2026, 12, 22, 12)


@pytest.mark.parametrize(
    ("step", "hours"),
    [(6, 6), ("6", 6), ("6h", 6), ("1 day", 24), (timedelta(hours=18), 18)],
)
def test_step_formats(step, hours):
    """Lead time may be a number, text or a timedelta."""
    if step == "6":
        pytest.xfail("bare digits as text: fixed in phase 1")
    assert HRRR("2026-12-22", step=step).step == hours


@phase1
@pytest.mark.parametrize("step", ["30min", 1.5, -1, timedelta(minutes=90)])
def test_impossible_steps_are_rejected(step):
    """Fractional and negative lead times raise instead of rounding."""
    with pytest.raises(ValueError, match="step"):
        HRRR("2026-12-22", step=step)


@phase1
def test_nbm_reports_the_step_it_downloads():
    """NBM has no step 0; the object must say which file it uses."""
    with pytest.warns(UserWarning, match="step=0"):
        model = NBM("2026-12-22 12:00", step=0)
    assert model.step == 1
    assert ".f001." in model.SOURCES["aws"].url


@phase1
def test_cache_names_are_stable_for_expression_lists():
    """The same filters give the same file name every time."""

    def name():
        model = HRRR("2026-12-22")
        return model._subset_path(
            [pl.col("variable") == "TMP", pl.col("level") == "surface"]
        )

    assert name() == name()


@phase1
def test_local_path_does_not_depend_on_priority():
    """Changing the source must not hide a file downloaded earlier."""
    first = HRRR("2026-12-22", priority=["aws"])
    other = HRRR("2026-12-22", priority=["azure"])
    assert first.local_path == other.local_path


@phase1
def test_config_priority_and_overwrite_are_used(monkeypatch):
    """Settings in herbie.toml apply when the argument is not given."""
    from herbie.v2 import _config

    monkeypatch.setitem(_config.CONFIG, "priority", ["google", "aws", "elsewhere"])
    monkeypatch.setitem(_config.CONFIG, "overwrite", True)
    model = HRRR("2026-12-22")
    assert list(model.SOURCES) == ["google", "aws"]
    assert model.overwrite is True
    assert HRRR("2026-12-22", overwrite=False).overwrite is False
