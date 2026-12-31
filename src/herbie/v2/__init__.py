"""
Herbie v2 — lazy, source-agnostic access to gridded weather model output.

Quick start
-----------
>>> from herbie.v2 import Herbie, HRRR, GFS, IFS

>>> # Namespace style
>>> H = Herbie.HRRR("2025-01-01", step=6, product="sfc")

>>> # Direct style (equivalent)
>>> H = HRRR("2025-01-01", step=6, product="sfc")

>>> # Inspect available fields
>>> H.inventory("TMP:2 m above ground")

>>> # Download a subset
>>> H.download("TMP:2 m above ground")

>>> # Open as xarray
>>> ds = H.xarray("TMP:2 m above ground")

>>> # Check all remote sources and local files
>>> H.status()
"""

from __future__ import annotations

from importlib.util import find_spec as _find_spec
from typing import TYPE_CHECKING

_missing = [_name for _name in ("polars", "rich") if _find_spec(_name) is None]
if _missing:
    raise ImportError(
        f"herbie.v2 needs {' and '.join(_missing)}, which the core install does "
        "not include. Install the extra with: pip install 'herbie-data[v2]'"
    )

from herbie.v2 import models
from herbie.v2._base import HerbieModel
from herbie.v2._collection import HerbieCollection
from herbie.v2._errors import (
    DataNotFoundError,
    DownloadError,
    HerbieError,
    SourceUnavailableError,
)
from herbie.v2._namespace import Herbie, load_plugins, load_waiting
from herbie.v2._scan import scan
from herbie.v2.models import *

globals().update(load_plugins())


if not TYPE_CHECKING:  # Editors should still notice a wrong name.

    def __getattr__(name: str) -> type[HerbieModel]:
        """Find a model of a plugin that was still being imported before."""
        if not name.startswith("_"):
            globals().update(load_waiting())
            if name in Herbie.available_models():
                return Herbie[name]
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "DataNotFoundError",
    "DownloadError",
    "Herbie",
    "HerbieCollection",
    "HerbieError",
    "HerbieModel",
    "SourceUnavailableError",
    "scan",
]
__all__ += models.__all__
