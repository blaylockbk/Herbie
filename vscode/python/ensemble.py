"""
The members of an ensemble, their mean and their spread.

Some models have one file for each member, others have all members in one file. This
module only knows which is which, and adds up the members; server.py reads the files.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

MEAN, SPREAD = "mean", "spread"
STATISTICS = (MEAN, SPREAD)


@dataclass(frozen=True)
class Ensemble:
    """How a model has its members."""

    members: tuple[int, ...]
    options: dict[str, Any] = field(default_factory=dict)
    """Options of Herbie that are not the usual ones."""
    products: tuple[str, ...] | None = None
    """Products with members, or None if all have them."""
    together: bool = False
    """Whether all members are in one file."""
    official: dict[str, str] = field(default_factory=dict)
    """The files with the mean and the spread, by the name of the member in Herbie."""

    @property
    def control(self) -> bool:
        """Whether the first member is the run without perturbation."""
        return self.members[0] == 0


# These need another product or grid than the usual one to have members.
_OPTIONS = {
    "IFS": {"product": "enfo", "resolution": "0p25"},  # 0.1° is four times as much.
    "AIFS": {"product": "enfo"},
    "RRFS": {"product": "2dfld"},
    "CORe": {"product": "spgb"},
}
_PRODUCTS = {
    "IFS": ("enfo", "waef"),
    "AIFS": ("enfo", "waef"),
    "GEFS": ("atmos.5", "atmos.5b", "atmos.25", "wave"),
    "CORe": ("spgb", "flx"),
}
_NOT_MEMBERS = {"HIRESW"}  # These are two different models.


def layout(name: str, params: dict[str, Any]) -> Ensemble | None:
    """Return how a model has its members, or None if it is not an ensemble."""
    options, products = _OPTIONS.get(name, {}), _PRODUCTS.get(name)
    if name in ("IFS", "AIFS"):
        # The control run of the AIFS is in a file of its own.
        first = 0 if name == "AIFS" else 1
        return Ensemble(tuple(range(first, 51)), options, products, together=True)
    valid = params.get("member", {}).get("valid", ())
    members = tuple(item for item in valid if isinstance(item, int))
    if name in _NOT_MEMBERS or len(members) < 2:
        return None
    official = {MEAN: "avg", SPREAD: "spr"}
    official = {key: value for key, value in official.items() if value in valid}
    return Ensemble(members, options, products, official=official)


def options_of(one: Ensemble, chosen: dict[str, Any], member: int) -> dict[str, Any]:
    """Return the options of Herbie for the file that has a member."""
    options = one.options | chosen
    options.pop("member", None)
    if not one.together:
        return options | {"member": member}
    return options | ({"member": "cf"} if member == 0 else {})


def label(member: int | str) -> str:
    """Return the name of a member for a title."""
    if member in STATISTICS:
        return str(member)
    return "control run" if member == 0 else f"member {member}"


_MEMBER = re.compile(
    # NCEP, such as "ENS=+5", "MM-ENS=3" or "ENS=? table4.6=192 pert=3"
    r"\b(?:\w+-)?ENS=(?:(?:low|hi)-res ctl|\? table4\.6=\d+(?: pert=\d+)?|\S+)"
    r"|\bens (?:mean|std dev|spread)\b"
    # ECMWF, such as "5 pf", and the number alone, as FNMOC has it.
    r"|^(?:\d+ )?(?:pf|cf)$|^\d+$"
)


def without_member(fields: Iterable[dict]) -> list[dict]:
    """Return fields that are the same for all members, so that they can be found."""
    return [
        item | {"extra": " ".join(_MEMBER.sub("", item["extra"]).split())}
        for item in fields
    ]


class Sums:
    """Adds up the members, so that not all have to be in memory."""

    def __init__(self) -> None:
        """Begin without members."""
        self.members = 0
        self._first: Any = None

    def add(self, one: Any) -> None:
        """Add the layer of a member."""
        values = np.ma.getdata(one.values).astype("float64")
        there = ~np.ma.getmaskarray(one.values)
        if self._first is None:
            self._first = one
            # Close to the values, so that the squares keep their digits.
            self._middle = float(one.values.mean())
            self._count = np.zeros(values.shape, "int32")
            self._sum, self._squares = np.zeros((2, *values.shape))
        elif values.shape != self._sum.shape or one.key != self._first.key:
            raise ValueError("The members of this ensemble have different grids.")
        apart = np.where(there, values - self._middle, 0)
        self._count += there
        self._sum += apart
        self._squares += apart**2
        self.members += 1

    def result(self) -> dict[str, Any]:
        """Return the mean and the spread, which is the standard deviation."""
        if self.members < 2:
            raise ValueError("Fewer than two members of the ensemble are available.")
        some = np.ma.masked_equal(self._count, 0)
        mean = self._sum / some
        spread = np.ma.sqrt(np.ma.maximum(self._squares / some - mean**2, 0))
        # Where only one member has a value, there is no spread.
        spread = np.ma.masked_where(self._count < 2, spread)
        return {
            MEAN: replace(self._first, values=(mean + self._middle).astype("float32")),
            SPREAD: replace(self._first, values=spread.astype("float32")),
        }
