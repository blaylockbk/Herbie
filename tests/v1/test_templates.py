"""The addresses that the v1 templates make, without asking any server.

``addresses.txt`` has the addresses of every template and product. It shows if a change
gives another address somewhere. After a change that was intended, run

    uv run python -m tests.v1.test_templates

and look at the difference in git before you commit it. Which files really exist is
tested in ``tests/live/test_v1.py``.
"""

from __future__ import annotations

import inspect
import re
import warnings
from collections import defaultdict
from pathlib import Path

import pytest

import herbie.models
from herbie import Herbie
from herbie.models.hafs import Storms

ADDRESSES = Path(__file__).parent / "addresses.txt"
TEMPLATES = {
    name: template
    for name, template in vars(herbie.models).items()
    if inspect.isclass(template)
    and hasattr(template, "template")
    and template.__module__.startswith("herbie.models.")
}
ALL = object()
"""Stands for one case for every product of the template."""

DEFAULT = {"date": "2024-06-05 12:00", "product": ALL, "fxx": 6}
CASES: dict[str, list[dict]] = {
    # ── NOAA, deterministic ──
    "hrrr": [{}, {"fxx": 18, "product": "subh"}],
    "hrrrak": [{}],
    "nam": [{}],
    "rap": [{}],
    "rap_historical": [
        {"date": date, "product": product, "fxx": fxx}
        for date in ("2005-01-01", "2011-04-27 18:00", "2019-11-23")
        for product, fxx in (("analysis", 0), ("forecast", 6))
    ],
    "rap_ncei": [{"date": "2020-03-15"}],
    "gfs": [
        {},
        {"date": "2016-01-15"},
        {"date": "2020-06-01"},
    ],
    "gfs_wave": [{}],
    "gdas": [{}, {"date": "2021-02-01"}],
    "gdas_wave": [{}],
    "graphcast": [{"date": d} for d in ("2024-02-05", "2025-06-05")],
    "aigfs": [{"date": "2026-01-05"}],
    "nbm": [{}],
    "nbmqmd": [{}],
    "rtma": [{"fxx": 0}],
    "rtma_ru": [{"fxx": 0, "date": "2024-06-05 12:15"}],
    "rtma_ak": [{"fxx": 0}],
    "rtma_hi": [{"fxx": 0}],
    "rtma_pr": [{"fxx": 0}],
    "rtma_gu": [{"fxx": 0}],
    "urma": [{"fxx": 0}],
    "urma_ak": [{"fxx": 0}],
    "urma_hi": [{"fxx": 0}],
    "urma_pr": [{"fxx": 0}],
    # ── NOAA, ensembles and others ──
    "gefs": [
        {"date": "2017-06-05", "product": "atmos.5", "member": 1},
        {"date": "2019-06-05", "product": "atmos.5b", "member": 1},
        {"member": 30},
        *({"product": p, "member": "mean"} for p in ("atmos.5", "atmos.25", "wave")),
        {"date": "2023-06-08", "product": "chem.5", "member": "c00", "fxx": 3},
    ],
    "gefs_reforecast": [
        {"date": date, "fxx": fxx, "member": member, "variable_level": "tmp_2m"}
        for date, fxx, member in [
            # Runs on Wednesday have 10 members and go to day 35.
            ("2000-01-05", 240, 10),
            ("2000-01-05", 246, 0),
            ("2000-01-05", 816, 9),
            ("2019-12-25", 840, 10),
            # Runs on other days have 4 members and go to day 16.
            ("2000-01-04", 240, 4),
            ("2000-01-06", 246, 0),
            ("2019-12-31", 384, 4),
        ]
    ],
    "gefs_wave_reforecast": [{"date": "2010-01-06 03:00", "member": 10}],
    "aigefs": [{"date": "2026-01-05", "member": m} for m in (0, "mem005", "avg")],
    "hgefs": [{"date": "2026-01-05", "member": m} for m in ("avg", "spr")],
    "eagle_ensemble": [
        {"date": "2025-09-01 12:00", "member": m} for m in ("control", 3)
    ],
    "cfs": [
        {"product": "time_series", "variable": "tmp2m", "member": 1},
        {"product": "6_hourly", "kind": "pgbf", "member": 4},
        {"product": "monthly_means", "kind": "ocnh", "member": 1, "month": 1},
        {
            "product": "monthly_means",
            "kind": "flxf",
            "member": 4,
            "month": 1,
            "hour": 0,
        },
    ],
    "hafsa": [{"storm": "13l"}],
    "hafsb": [{"storm": "00l"}],
    "hiresw": [{}, {"product": "arw_2p5km", "domain": "ak", "member": 2}],
    "href": [{"domain": "conus"}, {"product": "mean", "domain": "ak"}],
    "rrfs": [
        {},
        {"product": "prslev", "domain": "alaska"},
        {"product": "2dfldnomads", "member": 1},
    ],
    "refs": [{}, {"product": "mean", "domain": "puerto rico"}],
    "nexrad": [{"date": "2021-10-13 00:07:21", "station": "KMAF"}],
    # ── Navy ──
    "navgem_nomads": [{}],
    "nogaps_ncei": [{"date": "2010-01-15"}],
    # ── ECMWF ──
    "ifs": [
        {"date": "2024-01-31", "product": "oper"},  # 0.4 degrees
        {"date": "2024-02-26"},  # 0.25 degrees
        {"date": "2024-02-26", "product": "oper", "resolution": "0p4-beta"},
        {"date": "2024-02-26 06:00", "product": "scda"},
        *(
            {"date": date, "product": "oper", "resolution": "0p1", "levtype": levtype}
            for date in ("2026-10-21 00:00", "2026-10-21 06:00")
            for levtype in ("sfc", "pl")
        ),
    ],
    "aifs": [
        {"date": date, "product": "oper"}
        for date in (
            "2025-01-01",
            "2025-02-09 06:00",
            "2025-02-09 12:00",
            "2025-02-25 00:00",
            "2025-02-25 06:00",
        )
    ]
    + [{"date": "2025-09-05"}],
    # ── Canada ──
    "hrdps": [{"variable": "TMP", "level": "AGL-2m"}],
    "rdps": [{"variable": "AirTemp", "level": "IsbL-0550"}],
    "gdps": [{"variable": "AirTemp", "level": "IsbL-0550"}],
    "reps": [{"variable": "AICEP", "level": "SFC"}],
    "geps": [{"variable": "TMP", "level": "ISBL_850"}],
}

BROKEN = {("ifs", "mmsf")}
"""Products that cannot be used. See ``test_known_mistakes``."""

SAVED_AS_ONE = {
    "aigefs": "the name does not have the member",
    "rap_ncei": "both products are called rap_130",
    "ifs": "the name does not have the resolution",
}
"""Mistakes in templates, which make one file overwrite or replace another."""


@pytest.fixture(autouse=True)
def storms(monkeypatch):
    """Give the HAFS a list of storms, which it otherwise downloads."""
    known = Storms()
    vars(known)["id_to_name"] = {"13l": "lee", "96c": "invest"}
    vars(known)["name_to_id"] = {"lee": "13l", "invest": "96c"}
    monkeypatch.setattr("herbie.models.hafs.S", known)


def make(model: str, date: str = "2024-06-05 12:00", **options) -> Herbie:
    """Return the object, without a search for its file."""
    with warnings.catch_warnings(), pytest.MonkeyPatch.context() as patch:
        warnings.simplefilter("ignore")
        for name in ("find_grib", "find_idx"):
            patch.setattr(Herbie, name, lambda self: (None, None))
        return Herbie(date, model=model, verbose=False, **options)


def every_case(model: str):
    """Yield the options of each case, and its object."""
    for case in CASES[model]:
        options = DEFAULT | case
        product = options.pop("product")
        products = [product]
        if product is ALL:
            products = list(make(model, product=None, **options).PRODUCTS)
        for name in products:
            if (model, name) not in BROKEN:
                chosen = options | {"product": name}
                yield chosen, make(model, **chosen)


def describe(model: str) -> str:
    """Return the part of ``addresses.txt`` about one template."""
    lines = [f"## {model}\n"]
    for options, H in every_case(model):
        date = options.pop("date")
        call = "".join(f" {name}={value}" for name, value in options.items())
        lines.append(f"{date}{call}\n")
        lines += [f"    {source}: {url}\n" for source, url in H.SOURCES.items()]
        lines.append(f"    saved as: {H.get_localFileName}\n")
    return "".join(lines)


@pytest.mark.parametrize("model", CASES)
def test_the_addresses_did_not_change(model):
    """If this was intended, see how to update the file at the top of this module."""
    parts = re.split(r"^(?=## )", ADDRESSES.read_text(encoding="utf-8"), flags=re.M)
    expected = next((p for p in parts if p.startswith(f"## {model}\n")), "")
    assert describe(model) == expected.rstrip("\n") + "\n"


def test_no_template_and_no_product_was_forgotten():
    """A new one needs a line in ``CASES``."""
    assert set(CASES) == set(TEMPLATES)
    for model in CASES:
        used = {options["product"] for options, _ in every_case(model)}
        _, H = next(every_case(model))
        broken = {name for template, name in BROKEN if template == model}
        assert used | broken >= set(H.PRODUCTS), model


@pytest.mark.parametrize("model", CASES)
def test_two_files_are_never_saved_as_one(model, request):
    """Otherwise the second one is not downloaded, and has the data of the first."""
    if model in SAVED_AS_ONE:
        mark = pytest.mark.xfail(strict=True, reason=SAVED_AS_ONE[model])
        request.applymarker(mark)
    saved = defaultdict(set)
    for _, H in every_case(model):
        address = next(iter(H.SOURCES.values()))
        saved[H.get_localFilePath()].add(address)
    assert not [group for group in saved.values() if len(group) > 1]


@pytest.mark.xfail(raises=ValueError, strict=True, reason="mistake in the template")
@pytest.mark.parametrize(
    "options",
    [
        # The list of valid products has "mmsa" instead.
        {"model": "ifs", "product": "mmsf"},
        # Makes "mem05", but the list of valid members has "mem005".
        {"model": "aigefs", "date": "2026-01-05", "member": 5},
    ],
    ids=["ifs-mmsf", "aigefs-members"],
)
def test_known_mistakes(options):
    """These should work. Remove them from here when they do."""
    make(**options)


def _write() -> None:
    with pytest.MonkeyPatch.context() as patch:
        storms.__wrapped__(patch)
        text = "\n".join(describe(model) for model in CASES)
    ADDRESSES.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    _write()
