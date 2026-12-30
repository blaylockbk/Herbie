"""Test the download of the data of an image, without the network."""

import ast
import inspect
import sys
from pathlib import Path

import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import gather
import server

RUN, BEFORE = "2026-12-20 06:00", "2026-12-20 00:00"
TMP = ":TMP:2 m above ground:"


def need(run=RUN, step=6, fields=("TMP",), searches=(TMP,), **options):
    """Return what is needed of one file."""
    return gather.Need("GFS", run, step, options, fields, list(searches))


def test_one_run_is_one_command():
    """A movie of a run needs one command, also for a single file."""
    found = gather.groups([need(step=6), need(step=0)])
    assert gather.commands(found, {}, "all.grib2") == [
        [
            *("download", "-m", "GFS", "-d", "2026122006", "-f", "0", "6"),
            *("--subset", TMP, "--combine", "all.grib2"),
        ]
    ]
    code = gather.python_code(found, {}, "all.grib2")
    ast.parse(code)
    assert 'H.write_grib("all.grib2", "|".join(variables), errors=' in code
    assert "HerbieCollection" not in code


@pytest.mark.parametrize("combine", ["", "all.grib2"])
@pytest.mark.parametrize("other", [need(step=0), need(step=0, fields=("HGT",))])
def test_the_code_fits_the_methods_of_herbie(combine, other):
    """A script with an argument that Herbie no longer has only fails for the user."""
    from herbie.v2._collection import HerbieCollection

    code = gather.python_code(gather.groups([need(), other]), {}, combine)
    calls = [
        node
        for node in ast.walk(ast.parse(code))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and getattr(node.func.value, "id", "") == "H"
    ]
    assert calls
    for call in calls:
        kinds = inspect.signature(getattr(HerbieCollection, call.func.attr)).parameters
        known = [name for name, one in kinds.items() if one.kind != one.VAR_KEYWORD]
        assert {word.arg for word in call.keywords} <= set(known)


def test_one_valid_time_is_a_command_for_each_run():
    """The command has every lead time of every run, and these are not wanted."""
    found = gather.groups([need(step=0), need(BEFORE, 6)])
    assert len(found) == 1
    assert len(gather.commands(found, {})) == 2
    assert gather.commands(found, {}, "all.grib2") is None
    code = gather.python_code(found, {}, "all.grib2")
    ast.parse(code)
    assert f'("{BEFORE}", 6), ("{RUN}", 0)' in code


def test_different_fields_are_joined_by_the_code():
    """The terrain is only in the first file, so the others must not be asked for it."""
    first = need(step=0, fields=("HGT", "TMP"), searches=(":HGT:surface:", TMP))
    found = gather.groups([first, need(step=6)])
    assert [len(one.searches) for one in found] == [2, 1]
    assert gather.commands(found, {}, "all.grib2") is None
    code = gather.python_code(found, {}, "all.grib2")
    ast.parse(code)
    assert "read_bytes" in code


def test_members_are_together():
    """The code asks for all members at once."""
    found = gather.groups([need(member=number) for number in (1, 2)])
    assert len(found) == 1
    assert "member=[1, 2]" in gather.python_code(found, {})
    assert len(gather.commands(found, {})) == 2


class File:
    """A file with two fields, of which one is there for two spans of hours."""

    def __init__(self, request):
        """Keep the folder."""
        self.request = request

    def inventory(self):
        """Return the index."""
        rows = [
            (1, "TMP", "2 m above ground", "6 hour fcst"),
            (2, "APCP", "surface", "0-6 hour acc fcst"),
            (3, "APCP", "surface", "3-6 hour acc fcst"),
        ]
        names = ["grib_message", "variable", "level", "forecast_time"]
        df = pl.DataFrame(rows, schema=names, orient="row")
        text = pl.concat_str(":" + pl.col(n) + ":" for n in names[1:]).str.replace_all(
            "::", ":"
        )
        return df.with_columns(search_this=text)

    def download(self, search, **_):
        """Write a file."""
        path = Path(self.request["saveDir"], f"{self.request['step']}.grib2")
        path.write_bytes(f"GRIB{self.request['step']}".encode())
        return path


def part(value, variable, level):
    """Return a field as the page has it."""
    return {
        "column": "grib_message",
        "value": value,
        "variable": variable,
        "level": level,
        "size": 10,
    }


@pytest.fixture
def files(monkeypatch, tmp_path):
    """Use made-up files with a temperature on the map."""
    monkeypatch.setattr(server, "one_file", File)
    tmp = part(1, "TMP", "2 m above ground")
    monkeypatch.setattr(
        server, "inventory", lambda p: {"fields": [tmp], "specials": [], "winds": []}
    )
    monkeypatch.setattr(server, "same_field", lambda fields, field: fields[0])
    monkeypatch.setattr(server, "_wanted", server.Kept(8))
    return {
        "model": "GFS",
        "options": {},
        "provider": "any",
        "run": RUN,
        "step": 0,
        "field": tmp,
        "saveDir": str(tmp_path),
        "frames": [[RUN, 0], [RUN, 6]],
    }


def test_searches_find_only_the_field(files):
    """The hours are only in the search if the field is there for others too."""
    rain = part(2, "APCP", "surface")
    temperature, total = server.searches_in(files, [files["field"], rain])
    assert temperature == TMP
    assert "0-6 hour" in total


def test_download_into_one_file(files, tmp_path):
    """All files of a movie are joined, in the order of time."""
    plan = server.data_plan(files)
    assert (plan["files"], plan["size"], plan["left"]) == (2, 20, 0)
    assert plan["name"] == "GFS_2026122006_F000-F006_map.grib2"
    target = tmp_path / "all.grib2"
    told = []
    result = server.fetch(files | {"target": str(target)}, told.append, lambda: True)
    assert result["saved"] == 2
    assert target.read_bytes() == b"GRIB0GRIB6"
    assert told[-1] == {"done": 2, "total": 2}


def test_nothing_is_joined_after_a_stop(files, tmp_path):
    """A file that lacks some of the times must not look complete."""
    target = tmp_path / "all.grib2"
    result = server.fetch(files | {"target": str(target)}, print, lambda: False)
    assert result["path"] == ""
    assert list(tmp_path.iterdir()) == []
