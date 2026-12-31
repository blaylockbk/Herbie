"""``import herbie`` is quick, and still offers everything it did."""

import os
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


@pytest.mark.parametrize(
    "again",
    [
        "importlib.reload(herbie)",
        "importlib.reload(herbie._accessor_hook).install()",
        (
            "[sys.modules.pop(n) for n in [*sys.modules] if n.startswith('herbie')]\n"
            "import herbie"
        ),
    ],
)
def test_herbie_can_be_loaded_again(again):
    """Autoreload and some test tools do so before xarray is imported."""
    python(
        f"import herbie, importlib, sys\n{again}\n"
        "assert sum(hasattr(f, 'notices_xarray') for f in sys.meta_path) == 1\n"
        "import xarray; assert xarray.Dataset().herbie\n"
        "assert not any(hasattr(f, 'notices_xarray') for f in sys.meta_path)"
    )


def test_two_hooks_do_not_ask_each_other():
    """An older hook that is still there must not make the import fail."""
    python(
        "import herbie, sys; from herbie._accessor_hook import _WhenXarrayIsImported\n"
        "sys.meta_path.insert(0, _WhenXarrayIsImported())\n"
        "import xarray; assert xarray.Dataset().herbie"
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


def _run(code, folder, **env):
    """Run code with its settings in ``folder``, and return what it prints."""
    done = subprocess.run(
        [sys.executable, "-X", "utf8", "-c", code],
        capture_output=True,
        encoding="utf-8",
        env=os.environ | {"HERBIE_CONFIG_PATH": str(folder)} | env,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_v2_does_not_touch_the_v1_settings(tmp_path):
    """It has its own file, so it creates none for v1 and prints nothing."""
    pytest.importorskip("polars", reason="herbie.v2 needs the [v2] extra")
    code = "from herbie.v2 import HRRR; import xarray; xarray.Dataset().herbie"
    assert _run(code, tmp_path / "new", HERBIE_SAVE_DIR=str(tmp_path)) == ""
    assert not (tmp_path / "new").exists()


@pytest.mark.parametrize(
    "code",
    [
        "from herbie import Herbie",
        "from herbie import config",
        "import herbie; herbie.config",
        "import herbie.core",
        "from herbie import *; config",
    ],
)
def test_v1_creates_its_settings_as_before(tmp_path, code):
    """The first use of v1 creates the files and says so."""
    assert "Created a default config file" in _run(code, tmp_path / "new")
    assert {"config.toml", "__init__.py", "custom_template.py"} <= {
        file.name for file in (tmp_path / "new").iterdir()
    }


def test_v1_finds_its_settings_again(tmp_path):
    """The second use is silent, unless a variable replaces a setting."""
    code, folder = "from herbie import config", tmp_path / "new"
    _run(code, folder)
    assert "Created a default config file" not in _run(code, folder)
    assert "Overriding the configured save_dir" in _run(
        f"{code}; import herbie; assert str(herbie.config['default']['save_dir']) == "
        f"{str(tmp_path)!r}",
        folder,
        HERBIE_SAVE_DIR=str(tmp_path),
    )
