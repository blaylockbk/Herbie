"""Test the members, the mean and the spread of ensembles, without the network."""

import sys
from pathlib import Path

import numpy as np
import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import ensemble
import maps
import server

from herbie.v2._errors import DataNotFoundError

GEFS = {"model": "GEFS", "options": {}, "run": "2024-01-01 00:00", "step": 6}


def layer(values, units="K"):
    """Return a layer of a small grid."""
    values = np.ma.masked_invalid(np.array(values, dtype="float32"))
    return maps.Layer(values, (0, 2, 0, 2), maps.PLATE, units)


def row(name, level, extra, number, column="search"):
    """Return a field as the page gets it."""
    return {
        "column": column,
        "value": f"{name}:{level}:{extra}",
        "variable": name,
        "name": name,
        "level": level,
        "extra": extra,
        "time": "6 hour fcst",
        "units": "K",
        "sub": number,
    }


def test_layouts():
    """Only models with members are ensembles, and two models are none."""
    from herbie.v2 import Herbie

    def of(name):
        return ensemble.layout(name, Herbie[name].PARAMS)

    assert of("GEFS").members == tuple(range(31))
    assert of("GEFS").official == {"mean": "avg", "spread": "spr"}
    assert of("IFS").members == tuple(range(1, 51))
    assert not of("IFS").control
    assert of("AIFS").control
    for name in ("HRRR", "GFS", "HIRESW", "HREF"):
        assert of(name) is None, name


@pytest.mark.parametrize(
    "extra",
    ["ENS=+5", "ENS=low-res ctl", "ENS=hi-res ctl", "P-ENS=3", "MM-ENS=3"]
    + ["ENS=? table4.6=192 pert=3", "ens mean", "ens std dev", "3 pf", "cf", "2", ""],
)
def test_names_without_member(extra):
    """A field has the same name for each member, but keeps what else it says."""
    (one,) = ensemble.without_member([{"extra": extra}])
    assert one["extra"] == ""
    if "ENS=" in extra:
        (one,) = ensemble.without_member([{"extra": f"prob >5 {extra}"}])
        assert one["extra"] == "prob >5"


def test_options_of_a_member():
    """A member is an option of its file, or a part of a file with all of them."""
    file, member = server.member_file(GEFS | {"member": 5})
    assert (file["options"], member) == ({"member": 5}, 5)
    assert "member" not in file
    assert server.member_file(GEFS | {"member": "spread"})[1] == 0
    aifs = GEFS | {"model": "AIFS"}
    options = server.member_file(aifs | {"member": 0})[0]["options"]
    assert options == {"product": "enfo", "member": "cf"}
    assert server.member_file(aifs | {"member": 7})[0]["options"] == {"product": "enfo"}
    with pytest.raises(ValueError, match="no members"):
        server.member_file(GEFS | {"model": "HRRR", "member": 1})


@pytest.mark.filterwarnings("ignore:Mean of empty slice", "ignore:Degrees of freedom")
def test_sums():
    """The mean and the spread are those of all members, also with gaps."""
    rng = np.random.default_rng(1)
    values = 280 + rng.normal(0, 3, (9, 2, 2))
    values[:, 0, 0] = np.nan  # Nobody has it.
    values[1:, 0, 1] = np.nan  # One member has it.
    values[2, 1, 0] = np.nan
    sums = ensemble.Sums()
    for one in values:
        sums.add(layer(one))
    found = sums.result()
    mean, spread = found["mean"].values, found["spread"].values
    assert mean.mask.tolist() == [[True, False], [False, False]]
    assert spread.mask.tolist() == [[True, True], [False, False]]
    np.testing.assert_allclose(mean[1], np.nanmean(values, axis=0)[1], rtol=1e-6)
    np.testing.assert_allclose(spread[1], np.nanstd(values, axis=0)[1], rtol=1e-4)
    alone = ensemble.Sums()
    alone.add(layer([[1, 2], [3, 4]]))
    with pytest.raises(ValueError, match="Fewer than two"):
        alone.result()


@pytest.fixture
def members(monkeypatch):
    """Make a GEFS whose member 3 is missing and that has no file with the mean."""
    monkeypatch.setattr(server, "_members", server.Kept(100))
    monkeypatch.setattr(server, "_statistics", server.Kept(8))
    monkeypatch.setattr(server, "_layers", server.Layers())
    asked = []

    def inventory(p):
        member = 0 if p["member"] in ensemble.STATISTICS else p["member"]
        if member == 3:
            raise DataNotFoundError("404")
        tag = "ENS=low-res ctl" if member == 0 else f"ENS=+{member}"
        fields = [row("TMP", "2 m above ground", tag, str(member))]
        return {"fields": ensemble.without_member(fields), "specials": []}

    def read(p, field):
        asked.append(p["options"]["member"])
        assert field["value"].endswith(("ctl", f"+{p['options']['member']}"))
        return layer(np.full((2, 2), 280.0 + p["options"]["member"]))

    def no_file(p):
        raise DataNotFoundError("404")

    monkeypatch.setattr(server, "member_inventory", inventory)
    monkeypatch.setattr(server, "read_layer", read)
    monkeypatch.setattr(server, "one_file", no_file)
    return asked


FIELD = row("TMP", "2 m above ground", "", "0")


def test_mean_of_the_members(members):
    """Without an official mean, all members are read once for mean and spread."""
    there = [280 + i for i in range(31) if i != 3]
    mean = server._layers.get(GEFS | {"member": "mean"}, FIELD)
    spread = server._layers.get(GEFS | {"member": "spread"}, FIELD)
    assert float(mean.values[0, 0]) == pytest.approx(np.mean(there), rel=1e-6)
    assert float(spread.values[0, 0]) == pytest.approx(np.std(there), rel=1e-4)
    assert len(members) == 30
    one, _, title = server.map_of(GEFS | {"member": "mean", "field": FIELD})
    assert title.startswith("GEFS mean of 30 of 31 members  ")
    assert one.units == "°C"
    title = server.map_of(GEFS | {"member": 0, "field": FIELD})[2]
    assert title.startswith("GEFS control run  ")


def test_a_spread_has_no_offset():
    """A spread of 1 K is 1 °C and 1.8 °F, and its colors begin at zero."""
    about = {"variable": "TMP", "name": "Temperature", "units": "K"}
    one, look = maps.spread(layer([[1, 2], [0, 1]]), about)
    assert (one.units, float(one.values.max())) == ("°C", 2)
    assert look.limits[0] == 0
    one, look = maps.spread(layer([[1, 2], [0, 1]]), about, {"temperature": "°F"})
    assert (one.units, float(one.values.max())) == ("°F", pytest.approx(3.6))


def test_no_mean_of_categories_and_directions(members):
    """Where a mean says nothing, the user is told so."""
    kinds = FIELD | {"categories": True}
    with pytest.raises(ValueError, match="categories"):
        server.statistic(GEFS | {"member": "mean"}, kinds)
    direction = FIELD | {"derived": "direction", "parts": [FIELD, FIELD]}
    with pytest.raises(ValueError, match="no spread"):
        server.statistic(GEFS | {"member": "spread"}, direction)


def test_values_at_points(members, monkeypatch):
    """Each lead time comes once, with a value or None for every member."""

    def at_points(p, field):
        value = float(p["options"]["member"])
        about = {"units": "°C", "kind": "temperature", "choices": {}}
        return about | {"values": [value, value + 100], "wind": None}

    monkeypatch.setattr(server, "at_points", at_points)
    monkeypatch.setattr(server, "series_files", lambda p: [(GEFS["run"], [0, 6])])
    told = []
    p = GEFS | {"fields": [FIELD], "points": [{}, {}], "member": "mean"}
    assert server.members(p, told.append, lambda: True) == {"stopped": False}
    assert told[0]["files"] == 2
    assert sorted(item["step"] for item in told[1:]) == [0, 6]
    for item in told[1:]:
        first, second = item["fields"][0]["values"]
        assert first == [None if i == 3 else i for i in range(31)]
        assert second[4] == 104
        assert item["failed"] == 1
    monkeypatch.setattr(server, "MOST_OF_MEMBERS", 60)
    with pytest.raises(ValueError, match="fewer lead times"):
        server.members(p, told.append, lambda: True)


def test_members_in_one_file(monkeypatch):
    """The table of all members is read once, and each gets its own rows."""
    monkeypatch.setattr(server, "_members", server.Kept(100))
    monkeypatch.setattr(server, "_tables", server.Kept(4))
    table = pl.DataFrame({"number": ["1", "2"], "name": ["a", "b"]})
    read = []

    class Model:
        def inventory(self):
            read.append(1)
            return table

    monkeypatch.setattr(server, "one_file", lambda p: Model())
    monkeypatch.setattr(server, "_keep_scan", lambda p, model: None)
    monkeypatch.setattr(server, "with_derived", lambda fields, _: {"fields": fields})
    monkeypatch.setattr(
        server,
        "field_rows",
        lambda rows: [{"name": x, "extra": "pf"} for x in rows["name"]],
    )
    ifs = GEFS | {"model": "IFS"}
    for member, name in ((1, "a"), (2, "b"), ("mean", "a")):
        (field,) = server.member_inventory(ifs | {"member": member})["fields"]
        assert field == {"name": name, "extra": ""}
    assert len(read) == 1
    with pytest.raises(ValueError, match="no member 9"):
        server.member_inventory(ifs | {"member": 9})


def test_kept_answers():
    """An answer is made once, a problem is not kept, and old ones go."""
    kept, made = server.Kept(2), []
    for name in ("a", "a", "b", "c", "a"):
        kept.get(name, lambda name=name: made.append(name))
    assert made == ["a", "b", "c", "a"]

    def fail():
        raise ValueError("no")

    for _ in range(2):
        with pytest.raises(ValueError, match="no"):
            kept.get("x", fail)
    assert kept.get("x", lambda: 5) == 5


def test_figure_of_an_ensemble():
    """The figure has the range, the members and the mean."""
    import points

    times = ["2024-01-01 00:00", "2024-01-01 06:00", "2024-01-01 12:00"]
    line = {"run": times[0], "times": times}
    lines = [line | {"member": i, "values": [i, i + 1, None]} for i in (1, 2, 0)]
    lines.append(line | {"member": "mean", "values": [1, 2, 3]})
    band = {"times": times, "low": [0, 1, 2], "high": [2, 3, 4]}
    plot = {"name": "Home", "units": "°C", "lines": lines}
    p = {"title": "GEFS ensemble", "plots": [plot | {"bands": [band, band]}]}
    assert points.series_figure(p)


def test_one_download_at_a_time(tmp_path):
    """Requests for the same field wait for each other, or Windows fails."""
    from concurrent.futures import ThreadPoolExecutor
    from time import sleep

    running, most = [], []

    class Model:
        def download(self, search):
            running.append(1)
            most.append(len(running))
            sleep(0.01)
            running.pop()
            return tmp_path

    with ThreadPoolExecutor(8) as pool:
        jobs = [
            pool.submit(server.download_field, Model(), GEFS, FIELD) for _ in range(8)
        ]
        assert {job.result() for job in jobs} == {tmp_path}
    assert max(most) == 1
