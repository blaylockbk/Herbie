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

import importlib
import inspect
import pkgutil
from importlib.util import find_spec as _find_spec

_missing = [_name for _name in ("polars", "rich") if _find_spec(_name) is None]
if _missing:
    raise ImportError(
        f"herbie.v2 needs {' and '.join(_missing)}, which the core install does "
        "not include. Install the extra with: pip install 'herbie-data[v2]'"
    )

import herbie.v2.models as _models_pkg
from herbie.v2._base import HerbieModel
from herbie.v2._errors import (
    DataNotFoundError,
    DownloadError,
    HerbieError,
    SourceUnavailableError,
)
from herbie.v2._namespace import Herbie
from herbie.v2.fast import FastHerbie

# ---------------------------------------------------------------------------
# Explicit imports — required for IDE intellisense (Pylance / pyright / mypy)
# ---------------------------------------------------------------------------
# IDEs cannot resolve names added via globals()[name] = cls at runtime.
# These imports are redundant at runtime but make every model class directly
# visible to static analysers, enabling hover docs and parameter hints for:
#
#   from herbie.v2 import HRRR
#   from herbie.v2 import IFS
#   etc.

# NOAA convection-allowing / mesoscale
from herbie.v2.models.hrrr import HRRR, HRRRAK

# NOAA global
from herbie.v2.models.gfs import GFS, GDAS, GFSWave

# NOAA regional / analysis
from herbie.v2.models.noaa_models import GEFS, NAM, NBM
from herbie.v2.models.rrfs import RRFS, RRFSFireWx, REFS
from herbie.v2.models.rap import RAP, RAPHistorical
from herbie.v2.models.rtma import RTMA, RTMA_AK, URMA

# NOAA ensemble / specialty
from herbie.v2.models.more_models import AIGEFS, AIGFS, CFS, HGEFS, HREF, NBMQMD

# Hurricane
from herbie.v2.models.hurricane import (
    HAFSA,
    HAFSB,
    HIRESW,
)

# Navy
from herbie.v2.models.navy import (
    NAVGEM_GODAE,
    NAVGEM,
)

# ECMWF
from herbie.v2.models.ecmwf import AIFS, IFS

# Canadian MSC
from herbie.v2.models.canada import GDPS, HRDPS, RDPS

# ---------------------------------------------------------------------------
# Auto-discover and register all HerbieModel subclasses
# ---------------------------------------------------------------------------
# This loop still runs so that:
#   1. Third-party models added via entry points are registered.
#   2. Herbie.HRRR / Herbie["HRRR"] namespace access works.
#   3. Any models added to herbie/v2/models/ without an explicit import
#      above are still available at runtime.

_registered: dict[str, type[HerbieModel]] = {}

for _finder, _module_name, _is_pkg in pkgutil.iter_modules(_models_pkg.__path__):
    if _module_name.startswith("_"):
        continue

    _mod = importlib.import_module(f"herbie.v2.models.{_module_name}")

    for _cls_name, _cls in inspect.getmembers(_mod, inspect.isclass):
        if (
            issubclass(_cls, HerbieModel)
            and _cls is not HerbieModel
            and _cls.__module__ == _mod.__name__
        ):
            # Attach to the Herbie namespace class
            setattr(Herbie, _cls_name, _cls)

            # Export at module level (no-op if already imported explicitly above)
            globals().setdefault(_cls_name, _cls)

            _registered[_cls_name] = _cls

# ---------------------------------------------------------------------------
# Plugin support via entry points
# ---------------------------------------------------------------------------
# Third-party packages can register custom model classes by declaring an
# entry point in their pyproject.toml:
#
#   [project.entry-points."herbie.v2.models"]
#   MyModel = "mypkg.models:MyModel"
#
# The class must subclass HerbieModel.

try:
    from importlib.metadata import entry_points as _entry_points

    for _ep in _entry_points(group="herbie.v2.models"):
        _cls = _ep.load()
        if isinstance(_cls, type) and issubclass(_cls, HerbieModel):
            setattr(Herbie, _cls.__name__, _cls)
            globals()[_cls.__name__] = _cls
            _registered[_cls.__name__] = _cls
except Exception:
    pass

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

__all__ = [
    "DataNotFoundError",
    "DownloadError",
    "FastHerbie",
    "Herbie",
    "HerbieError",
    "HerbieModel",
    "SourceUnavailableError",
    *_registered,
]
