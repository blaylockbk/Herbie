"""Test python/products.py and its use, without the network."""

import sys
from pathlib import Path

import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import products
import server

from herbie.v2 import Herbie
from herbie.v2._errors import DataNotFoundError

BOTH = {
    "model": "RRFS",
    "options": {"product": "prslev+2dfld"},
    "provider": "any",
    "run": "2026-12-20 00:00",
    "step": 6,
}


def rows(*fields):
    """Return an inventory with these variables and levels."""
    return pl.DataFrame(
        {
            "grib_message": range(1, len(fields) + 1),
            "variable": [variable for variable, _ in fields],
            "level": [level for _, level in fields],
            "forecast_time": ["6 hour fcst"] * len(fields),
        }
    )


FILES = {
    "prslev": rows(("TMP", "500 mb"), ("UGRD", "500 mb"), ("VGRD", "500 mb")),
    "2dfld": rows(("REFC", "entire atmosphere"), ("TMP", "500 mb")),
}


@pytest.fixture
def files(monkeypatch):
    """Answer with the inventory of each product."""
    there = dict(FILES)

    def read(p):
        if (product := p["options"]["product"]) not in there:
            raise DataNotFoundError("404")
        return there[product]

    monkeypatch.setattr(server, "rows_of", read)
    return there


def test_only_products_of_one_model_are_joined():
    """Each name is a product of that model, and only of one group."""
    for model, joins in products.JOINS.items():
        valid = Herbie[model].PARAMS["product"]["valid"]
        names = [name for join in joins for name in join]
        assert set(names) <= set(valid)
        assert len(names) == len(set(names))


def test_what_the_pages_learn_about_products():
    """Some models start with two products, and GFS with one."""
    models = {m["name"]: m for m in server.list_models({})["models"]}

    def product(name):
        options = models[name]["options"]
        return next(option for option in options if option["name"] == "product")

    assert product("HRRR")["default"] == "prs+sfc"
    assert product("HRRR")["single"] == "sfc"
    assert product("GFS")["default"] == "pgrb2.0p25"
    assert ["pgrb2.0p25", "pgrb2b.0p25"] in product("GFS")["joins"]
    assert "joins" not in product("NBM")


def test_a_field_is_there_once_and_knows_its_product(files):
    """The first product wins, and the others add what it does not have."""
    known = server.inventory(BOTH)
    found = {(f["variable"], f["level"]): f for f in known["fields"]}
    assert len(found) == len(known["fields"])
    assert found["TMP", "500 mb"]["product"] == "prslev"
    assert found["REFC", "entire atmosphere"]["product"] == "2dfld"
    assert found["Wind speed", "500 mb"]["product"] == "prslev"
    # Both have the message number 1, but these are two fields.
    keys = {server._layer_key(BOTH, f) for f in known["fields"]}
    assert len(keys) == len(known["fields"])


def test_one_product_can_be_missing(files):
    """The variables of the other one are still there."""
    del files["2dfld"]
    assert {f["product"] for f in server.inventory(BOTH)["fields"]} == {"prslev"}
    files.clear()
    with pytest.raises(DataNotFoundError):
        server.inventory(BOTH)


def test_a_field_is_read_from_its_own_file(files):
    """Downloads and code name the product, not both."""
    fields = server.inventory(BOTH)["fields"]
    refc = next(f for f in fields if f["variable"] == "REFC")
    [(file, _)] = server.parts_of(BOTH, refc)
    assert file["options"]["product"] == "2dfld"
    assert products.home(BOTH)["options"]["product"] == "prslev"
    assert BOTH["options"]["product"] == "prslev+2dfld"
    mixed = {"variable": "Test", "parts": [refc, fields[0]]}
    with pytest.raises(ValueError, match="several products"):
        products.one_home(BOTH, mixed)


def test_the_sources_of_all_products():
    """The page shows where each file is."""
    sources = server.describe(BOTH)["sources"]
    assert {source["product"] for source in sources} == {"prslev", "2dfld"}
    assert all(source["product"] in source["url"] for source in sources)
