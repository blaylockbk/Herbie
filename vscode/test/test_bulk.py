"""Test the bulk download, without the network."""

import sys
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import bulk
import server

from herbie.v2._errors import DataNotFoundError

TMP = ":TMP:2 m above ground:"
CHOICE = {
    "model": "HRRR",
    "options": {"product": "sfc"},
    "provider": "any",
    "first": "2021-06-01",
    "last": "2021-06-02",
    "times": ["00:00", "01:00"],
    "steps": "",
    "searches": [TMP],
}


def test_first_lead_time_of_all_runs():
    """Without a choice, it is the analysis of every run."""
    files = server.bulk_files(CHOICE | {"times": None})["files"]
    assert len(files) == 48
    assert {step for _, step in files} == {0}


def test_only_lead_times_that_a_run_has():
    """The 00 UTC run goes further than that of 01 UTC."""
    files = server.bulk_files(CHOICE | {"steps": "18-24/6"})["files"]
    first, second = datetime(2021, 6, 1), datetime(2021, 6, 1, 1)
    assert files[:3] == [(first, 18), (first, 24), (second, 18)]
    assert len(files) == 6


def test_nothing_in_the_future_and_not_too_much():
    """Runs that are not there yet are left out."""
    late = {"first": "2100-01-01", "last": "2100-01-02"}
    assert server.bulk_plan(CHOICE | late)["files"] == 0
    with pytest.raises(ValueError, match="before the first"):
        server.bulk_files(CHOICE | {"last": "2021-05-01"})
    with pytest.raises(ValueError, match="more than"):
        server.bulk_files(
            CHOICE | {"last": "2023-05-01", "times": None, "steps": "all"}
        )


@pytest.mark.parametrize("provider", ["any", "aws"])
def test_starts_on_the_newest_day_with_files(monkeypatch, provider):
    """Only if nobody has chosen the dates, days without files are skipped."""

    class File:
        def __init__(self, run):
            self.run = run

        def inventory(self):
            if self.run > "2021-05-31 18:00":
                raise DataNotFoundError("not there yet")
            row = {"variable": "TMP", "level": "2 m", "name": "Temperature"}
            return [row | {"value": 1, "size": 5}]

    monkeypatch.setattr(server, "one_file", lambda p: File(p["run"]))
    monkeypatch.setattr(server, "field_rows", lambda df: df)
    monkeypatch.setattr(bulk, "patterns", lambda df: [TMP])
    choice = CHOICE | {"first": "2021-06-01", "last": "2021-06-01"}
    choice |= {"times": None, "provider": provider}
    found = server.bulk_fields(choice | {"newest": True})
    assert found["run"] == "2021-05-31 18:00"
    with pytest.raises(DataNotFoundError):
        server.bulk_fields(choice | {"newest": False})


def test_code_does_the_same(tmp_path, monkeypatch):
    """Run the Python code, and see which files it asks for."""
    from herbie.v2 import HerbieCollection

    asked = []
    monkeypatch.setattr(
        HerbieCollection,
        "download",
        lambda self, search: asked.append(([(m.date, m.step) for m in self], search)),
    )
    p = CHOICE | {"steps": "0-6/3", "saveDir": str(tmp_path)}
    plan = server.bulk_plan(p)
    exec(plan["python"], {})  # noqa: S102
    assert asked == [(server.bulk_files(p)["files"], TMP)]
    assert plan["python"].startswith("# /// script")
    words = " ".join(plan["words"])
    assert "-d 2021060100 2021060101 2021060200 2021060201 -f 0 3 6" in words


def test_a_long_command_is_left_out():
    """The command prompt does not take it, but the Python code is short."""
    plan = server.bulk_plan(CHOICE | {"last": "2022-06-01", "times": None})
    assert plan["words"] is None
    assert "for hour in range(24)" in plan["python"]


@pytest.mark.parametrize(
    ("numbers", "code"),
    [
        ([0], "[0]"),
        ([0, 1, 2], "range(3)"),
        ([0, 6, 12, 18], "range(0, 19, 6)"),
        ([1, 2, 4], "[1, 2, 4]"),
    ],
)
def test_spaced(numbers, code):
    """A range has to give the same numbers."""
    assert bulk.spaced(numbers) == code
    assert list(eval(code)) == numbers


def test_patterns_do_not_depend_on_the_time():
    """The search finds the variable at any lead time, and only that one."""
    df = pl.DataFrame(
        {
            "grib_message": [1, 2, 3],
            "variable": ["TMP", "TMP", "CAPE"],
            "level": ["2 m above ground", "0.1 mb", "surface"],
            "forecast_time": ["anl", "6 hour fcst", "6 hour fcst"],
        }
    )
    assert bulk.patterns(df) == [TMP, r":TMP:0\.1 mb:", ":CAPE:surface:"]


class Fake:
    """A file that may not exist."""

    def __init__(self, path, run, step):
        self.path, self.missing = path / f"{run:%d%H}-{step}", run.hour == 1

    def download(self, *_args, **_more):
        """Write a little file."""
        if self.missing:
            raise DataNotFoundError("No file.\nMore about it.")
        self.path.write_bytes(b"GRIB")
        return self.path


def test_the_file_of_a_run():
    """A bulk download has the runs as times, not as texts."""
    run, step = server.bulk_files(CHOICE)["files"][0]
    file = server.one_file(CHOICE | {"run": run, "step": step})
    assert (file.date, file.step) == (run, step)


def test_missing_files_do_not_stop_the_others(tmp_path, monkeypatch):
    """They are listed at the end."""
    monkeypatch.setattr(
        server, "one_file", lambda p: Fake(tmp_path, p["run"], p["step"])
    )
    told = []
    result = server.bulk(CHOICE, told.append, lambda: True)
    assert (result["saved"], result["failures"], result["size"]) == (2, 2, 8)
    assert min(result["failed"]) == "2021-06-01 01:00 F000: No file."
    assert told[-1].items() >= {"done": 4, "total": 4, "failed": 2}.items()
    ends = [one["file"] for one in told if one["file"]["state"] != "now"]
    assert sorted(one["state"] for one in ends) == ["failed", "failed", "here", "here"]
    assert {one.get("error") for one in ends} == {None, "No file."}
    assert all(one["path"].startswith(str(tmp_path)) for one in ends if "path" in one)
    assert not result["stopped"]


def test_stop(tmp_path, monkeypatch):
    """Nothing more is downloaded after that."""
    monkeypatch.setattr(
        server, "one_file", lambda p: Fake(tmp_path, p["run"], p["step"])
    )
    result = server.bulk(CHOICE, print, lambda: False)
    assert result["stopped"]
    assert not list(tmp_path.iterdir())


def test_newest_run_asks_the_main_provider_first(monkeypatch):
    """The others may not answer, so they are only asked if it has nothing."""
    asked = []

    def inventory(p):
        asked.append(p["provider"])
        if p["provider"] == "aws" or len(asked) < 40:
            raise DataNotFoundError("No file.")
        return {"fields": []}

    monkeypatch.setattr(server, "inventory", inventory)
    server.begin({"model": "HRRR", "options": {}, "provider": ""})
    assert asked == ["aws"] * 30 + [""] * 10


def test_run_of_a_chosen_day(monkeypatch):
    """The newest run of that day, and never one of another day."""

    def inventory(p):
        if not p["run"].endswith("05:00"):
            raise DataNotFoundError("No file.")
        return {"fields": []}

    monkeypatch.setattr(server, "inventory", inventory)
    p = {"model": "HRRR", "options": {}, "day": "2021-06-01"}
    assert server.begin(p)["run"] == "2021-06-01 05:00"
    monkeypatch.setattr(server, "inventory", lambda p: inventory({"run": ""}))
    with pytest.raises(DataNotFoundError):
        server.begin(p)
