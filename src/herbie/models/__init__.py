"""
Import all the model template classes.

A Herbie object specifies the
template by setting ``model='template_class_name'``. For example:

    Herbie('2022-01-01', model='hrrr')

Where "hrrr" is the name of the template class located in models/hrrr.py.
"""

import sys
import warnings
from importlib.metadata import entry_points

from herbie import _config_path
from herbie.misc import ANSI

# ======================================================================
#                     Import Herbie Model Templates
# ======================================================================
from .cfs import *
from .ecmwf import *
from .gdps import *
from .gefs import *
from .geps import *
from .gfs import *
from .hafs import *
from .hiresw import *
from .hrdps import *
from .href import *
from .hrrr import *
from .nam import *
from .nbm import *
from .nexrad import *
from .rap import *
from .rdps import *
from .reps import *
from .rrfs import *
from .refs import *
from .rtma import *
from .urma import *
from .usnavy import *


def __getattr__(name: str):
    """Say where a removed template went; only called for names that are missing."""
    if name == "navgem_godae":
        raise AttributeError(
            "The template 'navgem_godae' was removed because its files moved to "
            "another server. Use v2 instead: pip install 'herbie-data[v2]', then "
            "`from herbie.v2 import NAVGEM_GODAE`."
        )
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


# ======================================================================
#                   Import Custom Templates from Plugins
# ======================================================================


def load_plugins() -> dict[str, type]:
    """
    Return the templates that other packages provide, by the name of the model.

    A package registers its templates in its ``pyproject.toml``::

        [project.entry-points."herbie.plugins"]
        my_model = "my_package.v1:my_model"

    Templates for ``herbie.v2`` have their own group, ``herbie.v2.models``. One
    package can have both.

    A plugin that does not work gives a warning; everything else keeps working.
    """
    loaded = {}
    for ep in entry_points(group="herbie.plugins"):
        try:
            cls = ep.load()
        # A plugin can fail in any way, and must not break Herbie.
        except Exception as error:
            problem = f"{type(error).__name__}: {error}"
        else:
            if isinstance(cls, type) and callable(getattr(cls, "template", None)):
                # Herbie(model=...) can be written in any letter case.
                loaded[cls.__name__.lower()] = cls
                source = ep.dist.name if ep.dist else ep.value
                print(
                    f"""Herbie: Added model {ANSI.green}"{cls.__name__}"{ANSI.reset} """
                    f"from {ANSI.blue}{source}{ANSI.reset}."
                )
                continue
            problem = "it is not a class with a method named template"
            if any(
                base.__name__ == "HerbieModel" for base in getattr(cls, "__mro__", ())
            ):
                problem = 'it is a model for v2, which belongs in "herbie.v2.models"'
        warnings.warn(
            f"The Herbie plugin {ep.name!r} ({ep.value}) was not loaded: {problem}.",
            UserWarning,
            stacklevel=2,
        )
    return loaded


globals().update(load_plugins())


# ======================================================================
#                     Import Private Model Templates
# ======================================================================

# TODO: Remove this in future release in favor of Herbie plugins.

_custom_template_file = _config_path / "custom_template.py"

try:
    if _custom_template_file.exists():
        warnings.warn(
            "Herbie: Custom model templates in the config path is deprecated. Please use a Herbie plugin: "
            "https://github.com/blaylockbk/herbie-plugin-tutorial",
            DeprecationWarning,
            stacklevel=2,
        )
        sys.path.insert(1, str(_custom_template_file.parent))
        from custom_template import *
except Exception:
    print(
        f" ╭─{ANSI.herbie}─────────────────────────────────────────────╮\n"
        f" │ WARNING: Could not load custom template from         │\n"
        f" │ {ANSI.orange}{str(_custom_template_file):^50s}{ANSI.reset}   │\n"
        f" ╰──────────────────────────────────────────────────────╯\n"
    )
