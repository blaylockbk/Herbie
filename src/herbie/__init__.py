"""
Herbie is your model output download assistant with a mind of his own.

██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██
  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██
██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██
  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██

                █ ██
                █ ██ ┏━┓ ┏━┓            ┏━┓   ┏━┓
                █ ██ ┃ ┃ ┃ ┃┏━━━━┓┏━┓┏━┓┃ ┃   ┏━┓┏━━━━┓
                █ ██ ┃ ┗━┛ ┃┃ ━━ ┃┃ ┏━━┛┃ ┗━━┓┃ ┃┃ ━━ ┃
                █ ██ ┃ ┏━┓ ┃┃ ━━━┓┃ ┃   ┃ ━━ ┃┃ ┃┃ ━━━┓
                █ ██ ┗━┛ ┗━┛┗━━━━┛┗━┛   ┗━━━━┛┗━┛┗━━━━┛
                █ ██
                       🏁 Retrieve NWP Model Data 🏁

██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██
  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██
██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██
  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██  ██

Herbie might look small on the outside, but he has a big heart on the
inside and will get you to the finish line. Happy racing! 🏁
"""

import os
import sys
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING

from herbie.misc import ANSI

__author__ = "Brian K. Blaylock"
__meet_Herbie__ = "https://en.wikipedia.org/wiki/Herbie"
__movie_clips__ = "https://youtube.com/playlist?list=PLrSOkJxBTv53gvwbw9pVlMm-1C2PUHJx7"
__Herbie_wins__ = "https://www.youtube.com/watch?v=4XWufUZ1mxQ&t=189s"
__documentation__ = "https://herbie.readthedocs.io/"


try:
    ## TODO: Will the `_version.py` file *always* be present?
    ## TODO: What if the person doesn't do "pip install"
    from ._version import __version__, __version_tuple__
except Exception:
    __version__ = "unknown"
    __version_tuple__ = (999, 999, 999)


########################################################################
# Overload Path object with my custom `expand` method so the user can
# set environment variables in the config file (e.g., ${HOME}).
def _expand(self, resolve: bool = False, absolute: bool = False) -> Path:
    """
    Fully expand the Path with the given environment variables.

    Optionally, resolve the path.

    Example
    -------
    >>> Path('$HOME').expand()
    Results in PosixPath('/p/home/blaylock')
    """
    p = Path(os.path.expandvars(self)).expanduser()

    if resolve:
        # TODO Why does this get stuck sometimes??
        p = p.resolve()

    if absolute:
        p = p.absolute()

    return p


Path.expand = _expand

from herbie import _accessor_hook

# These two are quick to import. They must be imported here because each is also
# the name of its module, which would take its place if it were loaded later.
from herbie.show_versions import show_versions
from herbie.wgrib2 import wgrib2

if TYPE_CHECKING:  # So that editors know them.
    from herbie._v1_config import (
        _config_file,
        _config_path,
        config,
        default_custom_template,
        default_toml,
    )
    from herbie.accessors import HerbieAccessor
    from herbie.core import Herbie
    from herbie.fast import FastHerbie
    from herbie.latest import HerbieLatest, HerbieWait

########################################################################
# Load the rest of the v1 API when it is first used.
#
# It needs pandas, xarray and cfgrib, which take most of the import time.
# ``import herbie.v2`` runs this file too, and does not need them.
_LAZY = {  # name: the module it is in
    "Herbie": "core",
    "FastHerbie": "fast",
    "HerbieLatest": "latest",
    "HerbieWait": "latest",
    "HerbieAccessor": "accessors",
    # Reading the v1 settings creates the file if there is none, and tells the
    # user. People who only use v2 should not see that; it has its own settings.
    "config": "_v1_config",
    "default_toml": "_v1_config",
    "default_custom_template": "_v1_config",
    "_config_path": "_v1_config",
    "_config_file": "_v1_config",
    "_save_dir": "_v1_config",
}
_LAZY_MODULES = {
    "accessors",
    "core",
    "crs",
    "fast",
    "help",
    "latest",
    "models",
    "pick_points",
}


_V2_DOCS = "https://herbie.readthedocs.io/en/latest/v2"

########################################################################
# Tell v1 users, once, that the v2 API exists.
#
# ``import herbie.v2`` runs this file too, so a notice printed right here would
# also reach people who already use v2. It is printed when someone asks for one
# of the v1 classes instead.


def _announce_v2() -> None:
    """Print a notice about v2, the first time only."""
    try:
        # Creating the file fails if it exists, so parallel jobs print this once.
        # If it cannot be written, stay quiet instead of repeating the notice.
        (__getattr__("_config_path") / ".v2-notice-shown").open("x").close()
    except OSError:
        return
    if sys.stderr is None:  # For example with pythonw on Windows.
        return
    print(
        "Herbie has a new API, v2, which you can try as a preview. Your current "
        "code keeps working.\n"
        '  Install:   pip install "herbie-data[v2]"\n'
        "  Use:       from herbie.v2 import HRRR; H = HRRR('2026-01-01', step=6)\n"
        f"  Examples:  {_V2_DOCS}/getting-started.html\n"
        f"  Changes:   {_V2_DOCS}/migration-guide.html\n"
        "This message is shown only once.",
        file=sys.stderr,
    )


def __getattr__(name: str):
    """Import a part of the v1 API; only called for names that are missing."""
    if name in _LAZY_MODULES:
        return import_module(f"herbie.{name}")
    if name not in _LAZY:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f"herbie.{_LAZY[name]}"), name)
    globals()[name] = value  # From now on, this function is not needed for it.
    if name[0].isupper() and name != "HerbieAccessor":
        _announce_v2()
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_LAZY, *_LAZY_MODULES})


# What ``from herbie import *`` gives, the same as before parts became lazy.
__all__ = [
    _name
    for _name in __dir__()
    if not _name.startswith("_")
    and _name not in ("TYPE_CHECKING", "import_module", "sys")
]

_accessor_hook.install()
