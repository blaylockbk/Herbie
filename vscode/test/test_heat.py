"""Test the table of several models at a point, without the network."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import server

RUN = "2026-01-02 12:00"
TMP = {
    "column": "grib_message",
    "value": 1,
    "variable": "TMP",
    "level": "2 m above ground",
    "extra": "",
    "time": "6 hour fcst",
}


@pytest.fixture
def files(monkeypatch):
    """Answer for the HRRR until hour 6, and for the GFS."""
    from herbie.v2._errors import DataNotFoundError

    def inventory(p):
        if p["model"] == "HRRR" and p["step"] > 6:
            raise DataNotFoundError("404")
        return {"fields": [TMP], "specials": [], "winds": []}

    def at_points(p, field):
        if p["model"] == "GFS" and p["step"] == 6:
            raise OSError("damaged")
        return {"values": [p["step"]] * len(p["points"]), "units": "°C"}

    monkeypatch.setattr(server, "inventory", inventory)
    monkeypatch.setattr(server, "at_points", at_points)
    server._absent.clear()
    server._products.clear()


def request(cells, field=TMP):
    """Ask for boxes, given by the number of the model and the lead time."""
    return {
        "models": [
            {"model": name, "options": {}, "provider": "any"}
            for name in ("HRRR", "GFS")
        ],
        "cells": [
            {"model": model, "run": RUN, "step": step, "fields": [0]}
            for model, step in cells
        ],
        "fields": [field],
        "points": [{"lat": 40, "lon": -111}],
        "runs": "same",
        "closest": True,
    }


def test_each_box_is_told_twice(files):
    """The page shows that a box is loading, and then its value or the problem."""
    told = []
    cells = [(0, 3), (0, 9), (1, 3), (1, 6)]
    assert server.heat(request(cells), told.append, lambda: True) == {"stopped": False}
    for number in range(len(cells)):
        about = [item for item in told if item["cell"] == number]
        assert ["fields" in item for item in about] == [False, True]
    found = {item["cell"]: item["fields"][0] for item in told if "fields" in item}
    assert found[0]["values"] == [3]
    assert found[2]["file"] == {"run": RUN, "step": 3}
    # A file that is not there, or that is damaged, is worth another try.
    assert found[1]["again"]
    assert found[3]["again"]


def test_variable_that_a_model_lacks(files):
    """Asking again would not help."""
    told = []
    other = TMP | {"variable": "RH"}
    server.heat(request([(0, 3), (1, 3)], other), told.append, lambda: True)
    found = [item["fields"][0] for item in told if "fields" in item]
    assert len(found) == 2
    assert not any(item.get("again") for item in found)


def test_nothing_is_told_after_a_stop(files):
    """The page has other boxes by then."""
    told = []
    result = server.heat(request([(0, 3)]), told.append, lambda: False)
    assert (told, result) == ([], {"stopped": True})


def test_lead_times_that_the_run_has(files):
    """A range such as 0-48/3 is cut off for a short run."""
    p = {"model": "HRRR", "options": {}, "mode": "run", "run": "2026-01-02 13:00"}
    short = server.plan(p | {"steps": "0-48/3"})["steps"]
    assert short == [("2026-01-02 13:00", [0, 3, 6, 9, 12, 15, 18])]


def test_newest_whole_run(monkeypatch):
    """A run that is still on its way is not the one to begin with."""
    from herbie.v2._errors import DataNotFoundError

    seen = []

    def inventory(p):
        if not seen:
            seen.append(p["run"])
        if p["run"] == seen[0] and p["step"] > 1:
            raise DataNotFoundError("404")
        return {"fields": [TMP], "specials": [], "winds": []}

    monkeypatch.setattr(server, "inventory", inventory)
    p = {"model": "HRRR", "options": {}, "provider": "any"}
    assert server.begin(p)["run"] == seen[0]
    assert server.begin(p | {"whole": "0-48/3"})["run"] < seen[0]


def test_no_run_is_whole(monkeypatch):
    """The newest run is used then, and not all older ones are asked for."""
    from herbie.v2._errors import DataNotFoundError

    asked = []

    def inventory(p):
        asked.append(p["run"])
        if p["step"] > 1:
            raise DataNotFoundError("404")
        return {"fields": [TMP], "specials": [], "winds": []}

    monkeypatch.setattr(server, "inventory", inventory)
    p = {"model": "HRRR", "options": {}, "provider": "any", "whole": ""}
    assert server.begin(p)["run"] == asked[0]
    assert len(set(asked)) == server.MOST_PARTIAL
