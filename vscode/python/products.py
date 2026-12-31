"""
Products of a model that are used together, as if they were one file.

Some models put the pressure levels in one file and the surface in another one, on the
same grid. A request can then have the product "prs+sfc". Each field of such a request
has the name of its own product, and `home` returns the request for that file.
"""

from __future__ import annotations

from typing import Any

JOINS = {
    "HRRR": [("prs", "sfc")],
    "HRRRAK": [("prs", "sfc")],
    "RRFS": [("prslev", "2dfld")],
    "RRFSFireWx": [("prslev", "2dfld")],
    "AIGFS": [("pres", "sfc")],
    "AIGEFS": [("pres", "sfc")],
    "HGEFS": [("pres", "sfc")],
    "GFS": [
        ("pgrb2.0p25", "pgrb2b.0p25"),
        ("pgrb2.0p50", "pgrb2b.0p50"),
        ("pgrb2.1p00", "pgrb2b.1p00"),
    ],
    "GEFS": [("atmos.5", "atmos.5b")],
    "ERA5": [("pl", "sfc")],
}
"""
Products with the same grid and the same times. If a field is in several, the first one
is used, so the one with the most fields is first. Look at real files before you add one.
"""

APART = {"GFS", "GEFS"}
"""Models that start with one product. The other one has fields that few people need."""


def option_of(model: str, option: dict) -> dict:
    """Add to the option "product" of a model what can be used together."""
    if option["name"] != "product" or model not in JOINS:
        return option
    more = {"joins": [list(join) for join in JOINS[model]], "single": option["default"]}
    if model not in APART:
        more["default"] = "+".join(JOINS[model][0])
    return option | more


def joined(p: dict) -> list[str]:
    """Return the products of a request if there are several."""
    product = (p.get("options") or {}).get("product")
    return product.split("+") if isinstance(product, str) and "+" in product else []


def each(p: dict) -> list[dict]:
    """Return a request for each product."""
    return [p | {"options": p["options"] | {"product": one}} for one in joined(p)] or [
        p
    ]


def home(p: dict, field: dict | None = None) -> dict:
    """Return the request for the file that has a field, or for the first file."""
    if not (products := joined(p)):
        return p
    product = (field or {}).get("product") or products[0]
    return p | {"options": p["options"] | {"product": product}}


def one_home(p: dict, field: dict) -> dict:
    """Return the request for the only file of a field that can be made from others."""
    homes = {part.get("product") for part in field.get("parts", [field])}
    if joined(p) and len(homes) > 1:
        raise ValueError(
            f"There is no code yet for {field['variable']}, because it needs fields of "
            f"several products: {', '.join(sorted(map(str, homes)))}."
        )
    return home(p, field.get("parts", [field])[0])


def merge(lists: list[tuple[str, list[dict]]]) -> list[dict]:
    """Return the fields of several products. One that is in several is there once."""
    found: dict[tuple, dict] = {}
    for product, fields in lists:
        # A file can have a field twice, and then keeps both.
        own: list[tuple[tuple, dict]] = []
        for field in fields:
            key = tuple(field[name] for name in ("variable", "level", "time", "extra"))
            if key not in found:
                own.append((key, field | {"product": product}))
        for i, (key, field) in enumerate(own):
            found[key if key not in found else (*key, product, i)] = field
    return list(found.values())


def name_homes(specials: list[dict]) -> list[dict]:
    """Say which product a specialized plot is from, if it is only one."""
    result: list[dict[str, Any]] = []
    for item in specials:
        homes = {part.get("product") for part in item["parts"]}
        only = homes.pop() if len(homes) == 1 else None
        result.append(item | {"product": only} if only else item)
    return result
