"""The ``Herbie`` class, which gives access to every model by name."""

from __future__ import annotations

import sys
import warnings
from collections.abc import Iterable
from importlib.metadata import EntryPoint, entry_points
from typing import TYPE_CHECKING, Any, NoReturn

from herbie.v2 import models
from herbie.v2._base import HerbieModel
from herbie.v2._config import plain

# v1 names that are written differently in v2, or are an option there.
OLD_NAMES: dict[str, tuple[str, dict[str, str]]] = {
    "ecmwf": ("IFS", {}),
    "graphcast": ("GraphCastGFS", {}),
    "navgemnomads": ("NAVGEM", {}),
    "rapncei": ("RAPHistorical", {}),
    "rtmagu": ("RTMA", {"domain": "guam"}),
    "rtmahi": ("RTMA", {"domain": "hawaii"}),
    "rtmapr": ("RTMA", {"domain": "puertorico"}),
    "urmaak": ("URMA", {"domain": "alaska"}),
    "urmahi": ("URMA", {"domain": "hawaii"}),
    "urmapr": ("URMA", {"domain": "puertorico"}),
}


class _Models(type):
    """Finds models of plugins that could not be loaded together with Herbie."""

    if not TYPE_CHECKING:  # Editors should still notice a wrong name.

        def __getattr__(cls, name: str) -> Any:
            if not name.startswith("_") and name in load_waiting():
                return vars(cls)[name]
            raise AttributeError(f"type object 'Herbie' has no attribute {name!r}")


class Herbie(metaclass=_Models):
    """
    All models in one place.

    These are the same class::

        from herbie.v2 import Herbie, HRRR

        Herbie.HRRR("2026-12-24", step=6)
        HRRR("2026-12-24", step=6)
        Herbie["hrrr"]("2026-12-24", step=6)  # any letter case

    ``Herbie.available_models()`` lists the names. Each class has its own help,
    for example ``help(Herbie.HRRR)``.
    """

    # Imported here so that editors know every model and its options.
    from herbie.v2.models import (
        AICON,
        AIFS,
        AIGEFS,
        AIGFS,
        AQM,
        AROME,
        AROME_OM,
        ARPEGE,
        CCPA,
        CDAS,
        CFS,
        CIP,
        CMCE,
        DAFS,
        ERA5,
        ETSS,
        FENS,
        GALWEM,
        GDAS,
        GDPS,
        GEFS,
        GEFS_BC,
        GFS,
        GLWU,
        GTGN,
        HAFSA,
        HAFSB,
        HGEFS,
        HIRESW,
        HMON,
        HRDPS,
        HREF,
        HRRR,
        HRRRAK,
        HWRF,
        ICON,
        IFS,
        LAMP,
        MFWAM,
        MRMS,
        NAEFS,
        NAM,
        NAVGEM,
        NAVGEM_GODAE,
        NBM,
        NBMQMD,
        NDFD,
        NLDAS,
        NSST,
        NWPS,
        PETSS,
        RAP,
        RDPS,
        REFS,
        RRFS,
        RTMA,
        RTMA_AK,
        RTMA_RU,
        RTOFS,
        STOFS2D,
        STOFS3D,
        UKV,
        URMA,
        UVI,
        CORe,
        Dust,
        FENSWave,
        FourCastNetGFS,
        GDASWave,
        GEFSReforecast,
        GEFSWaveReforecast,
        GFSWave,
        GraphCastGFS,
        HRRRCast,
        RAPHistorical,
        RRFSFireWx,
        SeaIce,
        Smoke,
        SPCPost,
        StageIV,
        UKMOGlobal,
    )

    def __new__(cls, *args: Any, **kwargs: Any) -> NoReturn:
        """Explain how to write a v1 call, such as ``Herbie(date, model="hrrr")``."""
        dates = [repr(arg) for arg in args[:1]]
        name = str(kwargs.pop("model", "hrrr")).lower()
        name, implied = OLD_NAMES.get(name.replace("_", ""), (name, {}))
        if "fxx" in kwargs:
            kwargs.setdefault("step", kwargs.pop("fxx"))
        try:
            model = cls[name].__name__
        except KeyError:
            hint = (
                f"No v2 model is named {name!r}. "
                f"Available: {', '.join(cls.available_models())}."
            )
        else:
            options = [f"{key}={value!r}" for key, value in (implied | kwargs).items()]
            hint = f"Write: Herbie.{model}({', '.join(dates + options) or '...'})"
        raise TypeError(
            "In Herbie v2 each model has its own class, so Herbie(...) cannot be "
            f"called. {hint} (For the v1 API, use 'from herbie import Herbie'.)"
        )

    @classmethod
    def available_models(cls) -> list[str]:
        """Return the names of all models, including those from plugins."""
        load_waiting()
        return sorted(
            name
            for name, item in vars(cls).items()
            if isinstance(item, type) and issubclass(item, HerbieModel)
        )

    def __class_getitem__(cls, name: str) -> type[HerbieModel]:
        """Return a model by name, in any letter case and with or without ``_``."""
        for known in cls.available_models():
            if plain(known) == plain(name):
                return getattr(cls, known)
        raise KeyError(
            f"No model is named {name!r}. Available: {', '.join(cls.available_models())}"
        )


_waiting: list[EntryPoint] = []
"""Plugins that Python was still importing when Herbie wanted to load them."""


def load_waiting() -> dict[str, type[HerbieModel]]:
    """Load the plugins that had to wait, and return their models."""
    ready = [entry for entry in _waiting if not _is_being_imported(entry)]
    for entry in ready:
        _waiting.remove(entry)
    return _load(ready) if ready else {}


def _is_being_imported(entry: EntryPoint) -> bool:
    """
    Return True if Python has begun, but not finished, to import a plugin.

    This happens if someone imports the package of the plugin first. It imports
    Herbie, which finds the plugin before its models are defined.
    """
    spec = getattr(sys.modules.get(entry.module), "__spec__", None)
    return getattr(spec, "_initializing", False)


def load_plugins() -> dict[str, type[HerbieModel]]:
    """
    Add the models that other packages provide.

    A package registers its models in its ``pyproject.toml``::

        [project.entry-points."herbie.v2.models"]
        MyModel = "mypackage.models:MyModel"

    Templates for v1 have their own group, ``herbie.plugins``. One package can
    have both.

    A plugin that does not work gives a warning; everything else keeps working.
    """
    entries = list(entry_points(group="herbie.v2.models"))
    _waiting[:] = [entry for entry in entries if _is_being_imported(entry)]
    return _load(entry for entry in entries if entry not in _waiting)


def _load(entries: Iterable[EntryPoint]) -> dict[str, type[HerbieModel]]:
    loaded: dict[str, type[HerbieModel]] = {}
    for entry in entries:
        try:
            model = entry.load()
        # A plugin can fail in any way, and must not break Herbie.
        except Exception as error:  # noqa: BLE001
            problem = f"{type(error).__name__}: {error}"
        else:
            if not (isinstance(model, type) and issubclass(model, HerbieModel)):
                problem = "it is not a subclass of HerbieModel"
                if callable(getattr(model, "template", None)):
                    problem = (
                        'it is a template for v1, which belongs in "herbie.plugins"'
                    )
            elif model.__name__ in models.__all__:
                problem = "Herbie already has a model with that name"
            else:
                setattr(Herbie, model.__name__, model)
                loaded[model.__name__] = model
                continue
        warnings.warn(
            f"The Herbie plugin {entry.name!r} ({entry.value}) was not loaded: "
            f"{problem}.",
            UserWarning,
            stacklevel=3,
        )
    return loaded
