"""Formatting of the API reference."""

from inspect import getdoc

import pytest

from herbie import Herbie
from herbie.accessors import HerbieAccessor


@pytest.mark.parametrize(
    "obj, minimum_lists",
    [(Herbie, 2), (HerbieAccessor.pick_points, 3)],
)
def test_docstring_lists(obj, minimum_lists):
    """Sphinx treats bullets that follow prose without a blank line as text."""
    blocks = getdoc(obj).split("\n\n")
    assert sum(block.lstrip().startswith("- ") for block in blocks) >= minimum_lists


def test_pick_points_examples():
    """Keep each example separate from its caption so its code can be copied."""
    examples = getdoc(HerbieAccessor.pick_points).split("Examples\n--------")[1]
    for block in examples.split("\n\n"):
        if ">>> " in block:
            assert block.lstrip().startswith(">>> ")
