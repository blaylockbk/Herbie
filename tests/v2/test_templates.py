"""Rules that every model template must follow, so that none is forgotten."""

from __future__ import annotations

import ast
import importlib.util
import inspect
import pkgutil
import subprocess
import sys
import typing
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import EntryPoint
from pathlib import Path
from types import NoneType

import pytest
import requests

from herbie import v2
from herbie.v2 import Herbie, HerbieModel, _namespace, models
from herbie.v2._base import ORIGINS

from .conftest import STORM

ALL = [getattr(models, name) for name in models.__all__]


def test_every_template_is_listed():
    """A class in ``models/`` is in the list, the package and the namespace."""
    found = set()
    for info in pkgutil.iter_modules(models.__path__):
        module = importlib.import_module(f"herbie.v2.models.{info.name}")
        found |= {
            name
            for name, item in inspect.getmembers(module, inspect.isclass)
            if issubclass(item, HerbieModel) and item.__module__ == module.__name__
        }
    assert found == set(models.__all__) == set(Herbie.available_models())
    assert found <= set(v2.__all__)
    assert all(getattr(v2, name) is getattr(Herbie, name) for name in found)


def test_models_can_be_looked_up_in_any_letter_case():
    """``Herbie["hrrr"]`` works, and a wrong name lists the right ones."""
    assert Herbie["hrrr"] is Herbie.HRRR
    assert Herbie["gfs_wave"] is Herbie.GFSWave
    with pytest.raises(KeyError, match="HRRR"):
        Herbie["hrr"]


@pytest.mark.parametrize("model", ALL)
def test_constructor_matches_params(model):
    """Editors suggest exactly the values that ``PARAMS`` accepts."""
    hints = typing.get_type_hints(model.__init__)
    named = set(inspect.signature(model.__init__).parameters)
    assert named - {"self", "date", "step", "common"} == set(model.PARAMS)

    for name, option in model.PARAMS.items():
        literals, others = set(), set()
        for part in typing.get_args(hints[name]):
            if typing.get_origin(part) is typing.Literal:
                literals |= set(typing.get_args(part))
            elif part is not NoneType:
                others.add(part)
        if "valid" not in option:
            assert others and not literals
            continue
        values = {*option["valid"], *option.get("aliases", {})}
        assert literals == {value for value in values if isinstance(value, str)}
        assert others == {type(value) for value in values if not isinstance(value, str)}


@pytest.mark.parametrize("model", ALL)
def test_template_is_complete(model):
    """Names, texts and the schedule make sense."""
    assert model.MODEL_NAME == model.__name__
    assert model.MODEL_DESCRIPTION
    assert set(model.MODEL_ORIGIN.split(" + ")) <= ORIGINS.keys()
    assert model.MODEL_WEBSITES
    assert all(u.startswith("https://") for u in model.MODEL_WEBSITES.values())
    assert inspect.getdoc(model) != inspect.getdoc(HerbieModel)
    for option in model.PARAMS.values():
        valid, texts = option.get("valid"), option.get("descriptions", {})
        if valid is not None:
            assert option["default"] is None or option["default"] in valid
            assert set(option.get("aliases", {}).values()) <= set(valid)
            assert set(texts) <= set(valid)
            # Everything shown in a notebook is explained.
            assert {v for v in valid if isinstance(v, str)} <= set(texts)
        if valid is None or option["default"] is None or set(valid) - set(texts):
            assert option["help"]

    made = model("2026-12-22 12:00", **STORM.get(model.__name__, {}))
    assert made.SOURCES
    assert set(made.cycles) <= set(range(24))
    if made.steps is not None:
        assert made.steps == sorted(set(made.steps))
        assert made.steps[0] == made.step >= model.FIRST_STEP


def test_no_pandas_in_v2():
    """The v2 code never imports pandas itself."""
    for file in Path(v2.__file__).parent.rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = [a.name for a in getattr(node, "names", []) if node_is_import(node)]
            names.append(getattr(node, "module", None) or "")
            assert not any(n.split(".")[0] == "pandas" for n in names), file


def node_is_import(node: ast.AST) -> bool:
    """Return True for ``import x`` and ``from x import y``."""
    return isinstance(node, (ast.Import, ast.ImportFrom))


def test_typing_is_understood_by_editors():
    """``from herbie.v2 import *`` brings the models but no helpers."""
    code = "from herbie.v2 import *; print(HRRR.__name__, 'load_plugins' in dir())"
    out = subprocess.run(
        [sys.executable, "-W", "ignore", "-c", code],
        capture_output=True,
        text=True,
        check=True,
    )
    assert out.stdout.split() == ["HRRR", "False"]


def test_a_broken_plugin_only_warns(monkeypatch):
    """One bad plugin is reported, and the others are still loaded."""

    class MyModel(HerbieModel):
        """A plugin."""

        def _build_sources(self):
            return {}

    monkeypatch.setitem(sys.modules, "goodplugin", type(sys)("goodplugin"))
    sys.modules["goodplugin"].MyModel = MyModel
    sys.modules["goodplugin"].number = 1
    group = "herbie.v2.models"
    plugins = [
        EntryPoint("Missing", "no_such_package:Model", group),
        EntryPoint("Number", "goodplugin:number", group),
        EntryPoint("MyModel", "goodplugin:MyModel", group),
    ]
    monkeypatch.setattr(_namespace, "entry_points", lambda group: plugins)
    monkeypatch.setattr(Herbie, "MyModel", None, raising=False)
    with pytest.warns(UserWarning) as caught:
        assert _namespace.load_plugins() == {"MyModel": MyModel}
    assert [str(w.message).split("'")[1] for w in caught] == ["Missing", "Number"]
    assert Herbie["mymodel"] is MyModel


@pytest.mark.live
def test_reference_links_still_exist():
    """No link shown to the user leads to a missing page."""
    links = {url for model in ALL for url in model.MODEL_WEBSITES.values()}

    def status(url: str) -> int:
        # Some sites refuse scripts (403) although the page exists.
        return requests.get(url, timeout=30, stream=True).status_code

    with ThreadPoolExecutor(10) as pool:
        codes = dict(zip(links, pool.map(status, links), strict=True))
    assert not [url for url, code in codes.items() if code in (404, 410)]


def test_the_model_table_in_the_docs_is_current():
    """``scripts/update_model_table.py`` was run after the last change."""
    script = Path(__file__).parents[2] / "scripts" / "update_model_table.py"
    spec = importlib.util.spec_from_file_location("update_model_table", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.FILE.read_text(encoding="utf-8") == module.table()
    assert module.LLMS_FILE.read_text(encoding="utf-8") == module.llms_text()
