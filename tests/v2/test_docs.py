"""The code examples of the v2 documentation agree with the code."""

from __future__ import annotations

import ast
import importlib
import inspect
import json
import re
import textwrap
from collections.abc import Iterator
from pathlib import Path

import pytest

import herbie.v2
from herbie.v2 import models
from herbie.v2._typing import Common

DOCS = Path(__file__).parents[2] / "docs" / "v2"
PAGES = sorted(
    path.relative_to(DOCS).as_posix()
    for path in DOCS.rglob("*")
    if path.suffix in (".md", ".rst", ".ipynb") and "checkpoint" not in str(path)
)
PAGES.append("../llms.txt")


def examples(page: str) -> Iterator[str]:
    """Yield the Python code of a page."""
    text = (DOCS / page).read_text(encoding="utf-8")
    if page.endswith(".ipynb"):
        for cell in json.loads(text)["cells"]:
            source = "".join(cell["source"])
            if cell["cell_type"] == "code":
                yield source
            else:
                yield from re.findall(r"```python\n(.*?)```", source, re.DOTALL)
    elif page.endswith((".md", ".txt")):
        yield from re.findall(r"```python\n(.*?)```", text, re.DOTALL)
    else:
        pattern = r"^( *)\.\. code-block:: python\n((?:\1 +.*\n|\s*\n)+)"
        for _, code in re.findall(pattern, text, re.MULTILINE):
            yield textwrap.dedent(code)


def model_of(call: ast.Call) -> type[herbie.v2.HerbieModel] | None:
    """Return the model for ``HRRR()``, ``Herbie.HRRR()`` or ``HRRR.latest()``."""
    names = [node.id for node in ast.walk(call.func) if isinstance(node, ast.Name)]
    names += [n.attr for n in ast.walk(call.func) if isinstance(n, ast.Attribute)]
    if any(isinstance(node, ast.Call) for node in ast.walk(call.func)):
        return None  # A method of an object that was just made.
    if set(names) - {"Herbie", "latest", *models.__all__}:
        return None
    found = [name for name in names if name in models.__all__]
    return getattr(models, found[0]) if found else None


@pytest.mark.parametrize("page", PAGES)
def test_examples_use_names_and_options_that_exist(page):
    """A renamed model or option must not stay behind in the documentation."""
    common = {*Common.__annotations__, "date", "step", "look_back"}
    for code in examples(page):
        for node in ast.walk(ast.parse(code)):
            if (
                isinstance(node, ast.ImportFrom)
                and (node.module or "")[:9] == "herbie.v2"
            ):
                module = importlib.import_module(node.module)
                for name in node.names:
                    assert hasattr(module, name.name), f"{name.name} in: {code}"
            model = model_of(node) if isinstance(node, ast.Call) else None
            if model is None:
                continue
            options = {
                item.arg: item.value.value
                for item in node.keywords
                if item.arg and isinstance(item.value, ast.Constant)
            }
            known = common | set(inspect.signature(model).parameters)
            assert {item.arg for item in node.keywords if item.arg} <= known, code
            for name, value in options.items():
                valid = model.PARAMS.get(name, {}).get("valid")
                aliases = model.PARAMS.get(name, {}).get("aliases", {})
                assert valid is None or value in [*valid, *aliases], (value, code)


def test_llms_txt_follows_the_format():
    """One title, a summary, and lists of links to pages that exist."""
    docs = DOCS.parent
    text = (docs / "llms.txt").read_text(encoding="utf-8")
    prose = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    assert re.match(r"# Herbie\n\n> \S", text)
    assert len(re.findall(r"^# ", prose, re.MULTILINE)) == 1
    # Sections of level 2 are for links only: https://llmstxt.org
    for section in re.split(r"^## ", prose, flags=re.MULTILINE)[1:]:
        lines = [line for line in section.splitlines()[1:] if line]
        assert lines
        for line in lines:
            link = re.match(
                r"- \[.+\]\(https://herbie\.readthedocs\.io/en/stable/(.+)\.html\): ",
                line,
            )
            assert link, line
            assert list(docs.glob(f"{link[1]}.*")), f"No such page: {line}"


def test_llms_txt_names_every_v1_model_that_changed():
    """Whoever converts code must learn about new names and models without v2."""
    from herbie import models as v1
    from herbie.v2 import Herbie
    from herbie.v2._config import plain

    text = (DOCS.parent / "llms.txt").read_text(encoding="utf-8")
    same = {plain(name) for name in Herbie.available_models()}
    old = {
        name
        for name, item in vars(v1).items()
        if inspect.isclass(item)
        and item.__module__.startswith("herbie.models.")
        and hasattr(item, "template")
    }
    assert "hrrr" in old
    changed = {name for name in old if plain(name) not in same}
    assert not {n for n in changed if f'"{n}"' not in text and f"`{n}`" not in text}


def test_the_example_template_works(tmp_path):
    """The first one in the guide for writing a template."""
    space: dict = {}
    exec(next(examples("add-a-model.md")), space)  # noqa: S102
    model = space["MyWRF"]
    H = model("2026-12-20 12:00", step=6, product="inner", save_dir=tmp_path)
    assert H.SOURCES["work"].url == (
        "https://data.example.com/wrf/2026122012/wrf_d02_f06.grib2"
    )
    assert "The small area" in H._repr_html_()
