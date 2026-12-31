"""The notice about v2: for v1 users only, and only once."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

NOTICE = "Herbie has a new API, v2"


@pytest.fixture
def python(tmp_path):
    """Return a function that runs code in a new process with its own settings."""
    env = os.environ | {
        "HERBIE_CONFIG_PATH": str(tmp_path / "config"),
        # The message about a new config file has characters that a pipe on
        # Windows cannot take otherwise.
        "PYTHONIOENCODING": "utf-8",
    }

    def run(code):
        done = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            encoding="utf-8",
            env=env,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        assert NOTICE not in done.stdout
        return done.stderr.count(NOTICE)

    return run


@pytest.mark.parametrize(
    "code",
    [
        "from herbie import Herbie",
        "from herbie import FastHerbie, HerbieLatest, HerbieWait",
        "import herbie; herbie.Herbie; herbie.Herbie",
        "from herbie import *; Herbie; Path; config",
    ],
)
def test_v1_users_see_it(python, code):
    """Any way to get a v1 class shows it."""
    assert python(code) == 1


def test_never_a_second_time(python):
    """A file remembers it."""
    assert python("from herbie import Herbie") == 1
    assert python("from herbie import FastHerbie") == 0


def test_v2_users_do_not_see_it(python):
    """Importing v2 or the command does not use up the notice either."""
    pytest.importorskip("polars", reason="herbie.v2 needs the [v2] extra")
    assert python("from herbie.v2 import Herbie, HRRR") == 0
    assert python("from herbie import v2; v2.HRRR") == 0
    assert python("import herbie.cli") == 0
    assert python("from herbie import Herbie") == 1


def test_quiet_if_it_cannot_be_remembered(python, tmp_path):
    """A read-only home must not mean a notice in every job."""
    (tmp_path / "config").write_text("a file, so nothing can be saved in it")
    assert python("from herbie import Herbie") == 0


def test_it_says_how_to_begin(tmp_path, monkeypatch, capsys):
    """It has the install command, and its links are pages of the documentation."""
    import herbie

    monkeypatch.setitem(vars(herbie), "_config_path", tmp_path)
    monkeypatch.setattr(herbie, "__getattr__", vars(herbie).__getitem__)
    herbie._announce_v2()
    notice = capsys.readouterr().err
    assert 'pip install "herbie-data[v2]"' in notice
    pages = re.findall(r"/en/latest/v2/([\w-]+)\.html", notice)
    assert pages == ["getting-started", "migration-guide"]
    folder = Path(__file__).parents[2] / "docs" / "v2"
    assert all(list(folder.glob(f"{page}.*")) for page in pages)


def test_other_names_are_still_errors(python):
    """A wrong name behaves as in any module."""
    assert python("import herbie; assert not hasattr(herbie, 'nonsense')") == 0
