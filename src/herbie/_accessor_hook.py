"""
Add the ``.herbie`` accessor to xarray, without importing xarray.

``import herbie`` promises that ``ds.herbie`` works on every xarray Dataset.
Importing xarray only for that takes a good part of a second, also for people
who never use it. So the accessor is registered when xarray is imported, by
whoever does that.
"""

from __future__ import annotations

import contextlib
import sys


def _register() -> None:
    # Whoever imports xarray must not fail because of Herbie.
    with contextlib.suppress(ImportError):
        import herbie.accessors  # noqa: F401


class _WhenXarrayIsImported:
    """
    An import finder that only notices ``import xarray``.

    It finds nothing itself: the usual finders do, and it makes the module
    that they found register the accessor when it has been loaded.
    """

    def find_spec(self, name, path=None, target=None):
        if name != "xarray":
            return None
        for finder in sys.meta_path:
            if finder is self or not hasattr(finder, "find_spec"):
                continue
            spec = finder.find_spec(name, path, target)
            if spec is not None:
                break
        else:
            return None

        load = getattr(spec.loader, "exec_module", None)
        if load is None:
            return spec

        def exec_module(module):
            load(module)
            with contextlib.suppress(ValueError):
                sys.meta_path.remove(self)
            _register()

        # Not removed before this point: find_spec() is also used by code that
        # only asks if xarray is installed.
        with contextlib.suppress(AttributeError):
            spec.loader.exec_module = exec_module
        return spec


def install() -> None:
    """Register the accessor now if xarray is loaded, or else when it is."""
    if "xarray" in sys.modules:
        _register()
    else:
        sys.meta_path.insert(0, _WhenXarrayIsImported())
