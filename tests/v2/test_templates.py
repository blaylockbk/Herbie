"""Rules that every model template must follow, so that none is forgotten."""

from __future__ import annotations

import ast
import importlib
import inspect
import os
import pkgutil
import subprocess
import sys
import typing
from importlib.metadata import EntryPoint
from pathlib import Path
from types import NoneType

import pytest

from herbie import v2
from herbie.v2 import Herbie, HerbieModel, _namespace, models
from herbie.v2._base import ORIGINS, TYPES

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
    assert isinstance(model.MODEL_TYPES, tuple)
    assert set(model.MODEL_TYPES) <= TYPES.keys()
    assert {"Global", "Regional"} & set(model.MODEL_TYPES)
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


def test_a_template_for_v1_is_explained(monkeypatch):
    """Registering it in the group of v2 is an easy mistake."""

    class old:
        def template(self): ...

    monkeypatch.setitem(sys.modules, "oldplugin", type(sys)("oldplugin"))
    sys.modules["oldplugin"].old = old
    entry = EntryPoint("old", "oldplugin:old", "herbie.v2.models")
    monkeypatch.setattr(_namespace, "entry_points", lambda group: [entry])
    with pytest.warns(UserWarning, match='belongs in "herbie.plugins"'):
        assert _namespace.load_plugins() == {}


@pytest.mark.parametrize(
    "code",
    [
        # Python begins with the plugin, which imports Herbie, which looks for plugins.
        "from early_plugin import EARLY; from herbie.v2 import Herbie, EARLY as same",
        "from early_plugin import EARLY; from herbie.v2 import Herbie; same = Herbie.EARLY",
        "from early_plugin import EARLY; from herbie.v2 import Herbie; same = Herbie['early']",
        "from herbie.v2 import Herbie, EARLY; same = Herbie.EARLY",
    ],
)
def test_a_plugin_can_be_imported_first(tmp_path, code):
    """The order of the imports makes no difference."""
    (tmp_path / "early_plugin.py").write_text(
        "from herbie.v2.templates import HerbieModel\n"
        "class EARLY(HerbieModel):\n"
        "    MODEL_NAME = 'EARLY'\n"
        "    def _build_sources(self): return {}\n"
    )
    info = tmp_path / "early_plugin-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: early-plugin\nVersion: 1.0\n"
    )
    (info / "entry_points.txt").write_text(
        "[herbie.v2.models]\nEARLY = early_plugin:EARLY\n"
    )
    check = "; assert same is EARLY; assert 'EARLY' in Herbie.available_models()"
    out = subprocess.run(
        [sys.executable, "-W", "error::UserWarning", "-c", code + check],
        capture_output=True,
        text=True,
        env=os.environ | {"PYTHONPATH": str(tmp_path)},
        check=False,
    )
    assert out.returncode == 0, out.stderr


def test_wrong_names_are_still_errors():
    """Looking for models of plugins does not hide them."""
    with pytest.raises(AttributeError, match="no attribute 'HRRX'"):
        _ = Herbie.HRRX
    with pytest.raises(ImportError):
        from herbie.v2 import HRRX  # noqa: F401  # ty: ignore[unresolved-import]
