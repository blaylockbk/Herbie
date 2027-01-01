"""Arguments are checked when the object is created, before any download."""

from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import polars as pl
import pytest

from herbie.v2 import GFS, HRRR, NBM, Herbie
from herbie.v2._config import load_config


@pytest.mark.parametrize("name", ["fxx", "prodct", "resolutoin"])
def test_unknown_arguments_are_rejected(name):
    """A misspelled argument is an error, not silently ignored."""
    with pytest.raises(TypeError, match=name):
        HRRR("2026-12-22", **{name: 6})


def test_bad_priority_names_the_valid_sources():
    """An unknown source name lists the ones that exist."""
    with pytest.raises(ValueError, match="aws"):
        HRRR("2026-12-22", priority=["nowhere"])


def test_priority_accepts_a_single_name():
    """``priority="aws"`` means one source, not four letters."""
    assert list(HRRR("2026-12-22", priority="aws").SOURCES) == ["aws"]


def test_time_zones_are_converted_to_utc():
    """06:00 at UTC-6 is the 12 UTC run."""
    assert HRRR("2026-12-22T06:00-06:00").date == datetime(2026, 12, 22, 12)


@pytest.mark.parametrize(
    ("step", "hours"),
    [(6, 6), ("6", 6), ("6h", 6), ("1 day", 24), (timedelta(hours=18), 18)],
)
def test_step_formats(step, hours):
    """Lead time may be a number, text or a timedelta."""
    assert HRRR("2026-12-22", step=step).step == hours


@pytest.mark.parametrize(
    "step", ["30min", 1.5, -1, timedelta(minutes=90), np.nan, pd.NaT]
)
def test_impossible_steps_are_rejected(step):
    """Fractional and negative lead times raise instead of rounding."""
    with pytest.raises(ValueError, match="step"):
        HRRR("2026-12-22", step=step)


def test_nbm_reports_the_step_it_downloads():
    """NBM has no step 0; the object must say which file it uses."""
    with pytest.warns(UserWarning, match="step=0"):
        model = NBM("2026-12-22 12:00", step=0)
    assert model.step == 1
    assert ".f001." in model.SOURCES["aws"].url


def test_cache_names_are_stable_for_expression_lists():
    """The same filters give the same file name every time."""

    def name():
        model = HRRR("2026-12-22")
        return model._subset_path(
            [pl.col("variable") == "TMP", pl.col("level") == "surface"]
        )

    assert name() == name()


def test_local_path_does_not_depend_on_priority():
    """Changing the source must not hide a file downloaded earlier."""
    first = HRRR("2026-12-22", priority=["aws"])
    other = HRRR("2026-12-22", priority=["azure"])
    assert first.local_path == other.local_path


@pytest.mark.filterwarnings("ignore:No model has the source")
def test_general_settings_are_used(settings):
    """Settings apply when the argument is not given."""
    settings |= {"priority": ["google", "aws", "elsewhere"], "overwrite": True}
    model = HRRR("2026-12-22")
    assert list(model.SOURCES) == ["google", "aws"]
    assert model.overwrite is True
    assert HRRR("2026-12-22", overwrite=False).overwrite is False


def test_a_model_can_have_its_own_settings(settings):
    """A [gfs] section changes GFS only, and arguments still win."""
    settings["GFS"] = {"product": "pgrb2.0p50", "step": 12, "save_dir": "elsewhere"}
    settings["default"] = {"product": "prs"}
    model = GFS("2026-12-22")
    assert (model.params["product"], model.step) == ("pgrb2.0p50", 12)
    assert model.save_dir.name == "elsewhere"
    assert GFS("2026-12-22", step=0, product="pgrb2.1p00").step == 0
    assert HRRR("2026-12-22").params["product"] == "prs"
    assert HRRR("2026-12-22").step == 0


def test_an_impossible_setting_is_reported_and_ignored(settings):
    """A mistake in the file must not go unnoticed or block the model."""
    settings["gfs"] = {"product": "nonsense"}
    with pytest.warns(UserWarning, match="nonsense"):
        model = GFS("2026-12-22")
    assert model.params["product"] == GFS.PARAMS["product"]["default"]


def test_settings_files_and_environment(tmp_path, monkeypatch):
    """Later places win, and the environment variable wins over all."""
    home = tmp_path / "home"
    home.mkdir()
    (home / "herbie.toml").write_text('save_dir = "a"\noverwrite = true\n')
    (tmp_path / "pyproject.toml").write_text('[tool.herbie]\nsave_dir = "b"\n')
    monkeypatch.setenv("HERBIE_CONFIG_PATH", str(home))
    monkeypatch.delenv("HERBIE_SAVE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)
    assert load_config()["save_dir"] == "b"
    (tmp_path / "herbie.toml").write_text('save_dir = "c"\n[gfs]\nsave_dir = "d"\n')
    config = load_config()
    assert (config["save_dir"], config["overwrite"]) == ("c", True)
    monkeypatch.setenv("HERBIE_SAVE_DIR", "e")
    assert load_config()["save_dir"] == "e"
    assert load_config()["gfs"] == {}
    (tmp_path / "herbie.toml").write_text("not toml [")
    with pytest.warns(UserWarning, match="Ignoring the settings"):
        load_config()


@pytest.mark.parametrize(
    "date",
    [
        "2026-12-22 12:00",
        "2026-12-22T12",
        "2026122212",
        "20261222T1200",
        "2026/12/22 12:00",
        "2026-12-22T06:00-06:00",
        datetime(2026, 12, 22, 12),
        pd.Timestamp("2026-12-22 12:00"),
        np.datetime64("2026-12-22T12"),
    ],
)
def test_date_formats(date):
    """Dates may come from text, datetime, pandas or numpy."""
    model = HRRR(date, step=np.int64(6))
    assert model.date == datetime(2026, 12, 22, 12)
    assert type(model.date) is datetime
    assert model.valid_date == datetime(2026, 12, 22, 18)


@pytest.mark.parametrize("date", [pd.NaT, "", "tomorrowish", "12/22/2026", 5])
def test_things_that_are_not_dates(date):
    """A missing or unreadable date is an error."""
    with pytest.raises(ValueError):
        HRRR(date)


@pytest.mark.parametrize(
    ("options", "answer"),
    [
        ({"model": "hrrr", "fxx": 6}, "Write: Herbie.HRRR('2026-12-20', step=6)"),
        ({}, "Write: Herbie.HRRR('2026-12-20')"),
        ({"model": "ecmwf"}, "Write: Herbie.IFS('2026-12-20')"),
        ({"model": "urma_ak"}, "Write: Herbie.URMA('2026-12-20', domain='alaska')"),
        ({"model": "nonsense"}, "No v2 model is named 'nonsense'. Available: AICON"),
    ],
)
def test_a_v1_call_explains_how_to_write_it_in_v2(options, answer):
    """People and coding assistants who know v1 will try this first."""
    with pytest.raises(TypeError) as error:
        Herbie("2026-12-20", **options)
    assert answer in str(error.value)
