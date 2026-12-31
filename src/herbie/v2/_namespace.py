"""The ``Herbie`` class, which gives access to every model by name."""

from __future__ import annotations

import warnings
from importlib.metadata import entry_points
from typing import Any, NoReturn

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


class Herbie:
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


def load_plugins() -> dict[str, type[HerbieModel]]:
    """
    Add the models that other packages provide.

    A package registers its models in its ``pyproject.toml``::

        [project.entry-points."herbie.v2.models"]
        MyModel = "mypackage.models:MyModel"

    A plugin that does not work gives a warning; everything else keeps working.
    """
    loaded: dict[str, type[HerbieModel]] = {}
    for entry in entry_points(group="herbie.v2.models"):
        try:
            model = entry.load()
        # A plugin can fail in any way, and must not break Herbie.
        except Exception as error:  # noqa: BLE001
            problem = f"{type(error).__name__}: {error}"
        else:
            if not (isinstance(model, type) and issubclass(model, HerbieModel)):
                problem = "it is not a subclass of HerbieModel"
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
            stacklevel=2,
        )
    return loaded
