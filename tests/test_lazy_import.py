"""``import herbie`` is quick, and still offers everything it did."""

import subprocess
import sys

import pytest

SLOW = ("pandas", "xarray", "cfgrib", "numpy", "pyproj")


def python(code):
    """Run code in a new process, with every warning about accessors an error."""
    done = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code],
        capture_output=True,
        encoding="utf-8",
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "AccessorRegistrationWarning" not in done.stderr
    return done.stdout


@pytest.mark.parametrize("code", ["import herbie", "from herbie.v2 import HRRR"])
def test_the_slow_packages_are_not_loaded(code):
    """They take most of the import time, and v2 seldom needs them."""
    if "v2" in code:
        pytest.importorskip("polars", reason="herbie.v2 needs the [v2] extra")
    python(
        f"{code}; import sys; "
        f"loaded = [n for n in {SLOW} if n in sys.modules]; assert not loaded, loaded"
    )


@pytest.mark.parametrize(
    "code",
    [
        "import herbie; import xarray",
        "import xarray; import herbie",
        "import herbie; import pandas; import xarray",
        "import herbie; from xarray import Dataset; import xarray",
        # Asking if xarray is installed must not use up the registration.
        "import herbie, importlib.util as u; u.find_spec('xarray'); import xarray",
        "from herbie import Herbie; import xarray",
        "from herbie import HerbieAccessor; import xarray",
        "import herbie; import cfgrib; import xarray; herbie.HerbieAccessor",
    ],
)
def test_the_accessor_is_there_in_any_order(code):
    """``ds.herbie`` works whenever both packages are imported."""
    python(
        f"{code}\nds = xarray.Dataset(); import herbie.accessors; "
        "assert type(ds.herbie) is herbie.accessors.HerbieAccessor"
    )


def test_the_accessor_is_there_with_v2():
    """Datasets of v2 have it as well."""
    pytest.importorskip("polars", reason="herbie.v2 needs the [v2] extra")
    python("import herbie.v2, xarray; assert xarray.Dataset().herbie")


def test_xarray_can_be_imported_without_the_accessor():
    """A broken Herbie installation must not break xarray."""
    python(
        "import herbie, sys; sys.modules['herbie.accessors'] = None; import xarray; "
        "assert not hasattr(xarray.Dataset(), 'herbie')"
    )


def test_every_public_name_is_still_there():
    """The names and modules that ``import herbie`` always gave."""
    python(
        "import herbie, types\n"
        "for name in ('Herbie FastHerbie HerbieLatest HerbieWait HerbieAccessor '\n"
        "             'show_versions wgrib2 config Path default_toml').split():\n"
        "    assert name in dir(herbie), name\n"
        "    assert not isinstance(getattr(herbie, name), types.ModuleType), name\n"
        "for name in ('accessors core crs fast help latest misc models '\n"
        "             'pick_points').split():\n"
        "    assert isinstance(getattr(herbie, name), types.ModuleType), name\n"
        "assert herbie.Herbie is herbie.core.Herbie\n"
    )
    python("from herbie import *; Herbie, FastHerbie, HerbieLatest, config, wgrib2")
