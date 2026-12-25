"""The ``Herbie`` class, which gives access to every model by name."""

from __future__ import annotations

import warnings
from importlib.metadata import entry_points

from herbie.v2 import models
from herbie.v2._base import HerbieModel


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
        AIFS,
        AIGEFS,
        AIGFS,
        AQM,
        CCPA,
        CFS,
        CIP,
        CMCE,
        DAFS,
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
        HRDPS,
        HREF,
        HRRR,
        HRRRAK,
        HWRF,
        IFS,
        LAMP,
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
        RAPHistorical,
        RRFSFireWx,
        SeaIce,
        Smoke,
        SPCPost,
        StageIV,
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
        plain = name.lower().replace("_", "")
        for known in cls.available_models():
            if known.lower().replace("_", "") == plain:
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
