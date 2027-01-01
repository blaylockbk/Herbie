"""Settings files: what is used, and that mistakes are reported."""

from __future__ import annotations

import re
import warnings
from pathlib import Path

import pytest

from herbie.v2 import (
    GFS,
    HRRR,
    RTMA,
    GFSWave,
    Herbie,
    HerbieCollection,
    _config,
    models,
)

PAGE = Path(__file__).parents[2] / "docs" / "v2" / "configuration.md"
MODELS = {name: getattr(models, name).PARAMS for name in models.__all__}


@pytest.fixture
def write(tmp_path, monkeypatch):
    """Return a function that writes a settings file and loads it."""
    monkeypatch.setenv("HERBIE_CONFIG_PATH", str(tmp_path / "none"))
    monkeypatch.delenv("HERBIE_SAVE_DIR", raising=False)
    monkeypatch.chdir(tmp_path)

    def write(text: str, name: str = "herbie.toml") -> dict:
        Path(name).write_text(text, encoding="utf-8")
        monkeypatch.setattr(_config, "CONFIG", _config.load_config())
        return _config.CONFIG

    return write


def problems(config: dict) -> str:
    """Return what is reported when a model is used."""
    return "\n".join(_config.problems(config, MODELS))


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ('savedir = "x"', "unknown setting 'savedir' in herbie.toml. Did you mean 's"),
        ("fxx = 6", "Did you mean 'step'?"),
        ("[default]\noverwrit = true", "'overwrit' in [default] in herbie.toml"),
        ('[hrr]\nproduct = "prs"', "Ignoring [hrr] in herbie.toml, as no model has"),
        ('[hrr]\nproduct = "prs"', "Did you mean [hrrr]?"),
        ("[ecmwf]\nstep = 6", "Did you mean [ifs]?"),
        ('priority = ["amazon", "aws"]', "source 'amazon'"),
        ('priority = "amazon"', "Did you mean 'aws'?"),
        ('priority = "ncar_rda"', "Did you mean 'ncar_gdex'?"),
        ('[hrrr]\npriority = ["gogle"]', "[hrrr] in herbie.toml. Did you mean 'goo"),
    ],
)
def test_names_that_do_not_exist_are_reported(write, text, answer):
    """A typing error must not go unnoticed."""
    assert answer in problems(write(text))


def test_a_good_file_gives_no_warning(write):
    """Everything that is possible is accepted silently."""
    config = write(
        'save_dir = "x"\npriority = ["nomads", "aws"]\noverwrite = true\n'
        'verbose = false\nindex_fallback_method = "eccodes"\nproduct = "prs"\n'
        '[default]\nstep = 6\n[gfs_wave]\nstep = "6h"\n[RTMA_RU]\n[IFS]\n'
    )
    assert problems(config) == ""


def test_the_warning_appears_once_when_a_model_is_used(write):
    """It is not repeated for each of many files."""
    write('savedir = "x"')
    with pytest.warns(UserWarning, match="savedir"):
        HRRR("2026-12-20")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        HRRR("2026-12-20")


def test_an_unknown_option_of_a_model(write):
    """It is reported when that model is used."""
    write('[hrrr]\nprodct = "prs"\n')
    with pytest.warns(UserWarning, match=r"prodct = 'prs' of \[hrrr\] in herbie.toml"):
        H = HRRR("2026-12-20")
    assert H.params["product"] == "sfc"
    write('[tool.herbie.hrrr]\nproduct = "nope"\n', "pyproject.toml")
    Path("herbie.toml").unlink()
    _config.CONFIG = _config.load_config()
    with pytest.warns(UserWarning, match=r"\[tool.herbie.hrrr\] in pyproject.toml"):
        HRRR("2026-12-20")


@pytest.mark.parametrize("section", ["gfs_wave", "GFSWave", "gfswave", "GFS_WAVE"])
def test_names_of_sections_can_be_written_like_the_models(write, section):
    """The same spellings work as in ``Herbie[name]``."""
    write(f'[{section}]\nproduct = "arctic.9km"\n')
    assert Herbie[section] is GFSWave
    assert GFSWave("2026-12-20").params["product"] == "arctic.9km"


def test_a_section_spelled_differently_in_two_files(write):
    """The place that wins does not depend on the spelling."""
    write('[tool.herbie.HRRR]\nproduct = "prs"\nstep = 3\n', "pyproject.toml")
    write('[hrrr]\nproduct = "nat"\n')
    H = HRRR("2026-12-20")
    assert (H.params["product"], H.step) == ("nat", 3)


@pytest.mark.parametrize(
    ("text", "answer"),
    [
        ('save_dir = "C:\\data\\weather"', "single quotes"),
        ('save_dir = "C:\\temp\\new"', "single quotes"),  # Tab and new line.
        ('save_dir = "$HERBIE_NOT_SET/x"', "HERBIE_NOT_SET is not set"),
        ("save_dir = 5", "name of a folder"),
        ('overwrite = "false"', "without quotes"),
        ("verbose = 0", "true or false"),
        ("priority = 1", "name of a source"),
        ('index_fallback_method = "magic"', "wgrib2"),
        ("[hrrr]\nstep = [1, 2]", "one value"),
        ("[hrrr]\nstep = -1", "0 or more"),
        ("[gefs]\nmember = [1, 2]", "one value"),
        ("[tool.herbie.hrrr]\nstep = 1", "only for pyproject.toml"),
    ],
)
def test_values_that_cannot_be_right(write, text, answer):
    """They are reported, and the built-in setting is used."""
    with pytest.warns(UserWarning, match=re.escape(answer)):
        config = write(text)
    default = _config._DEFAULTS["save_dir"]
    assert config["save_dir"] == str(Path(default).expanduser())
    HRRR("2026-12-20")


def test_folders(write, monkeypatch, tmp_path):
    """Environment variables and ``~`` are filled in, also for one model."""
    monkeypatch.setenv("SCRATCH", str(tmp_path / "scratch"))
    write('save_dir = "$SCRATCH/x"\n[gfs]\nsave_dir = "${SCRATCH}/y"\n')
    assert HRRR("2026-12-20").save_dir == tmp_path / "scratch" / "x"
    assert GFS("2026-12-20").save_dir == tmp_path / "scratch" / "y"
    write("save_dir = 'C:\\temp\\new'")
    assert str(HRRR("2026-12-20").save_dir) == "C:\\temp\\new"


def test_files_written_by_windows_programs(write):
    """Notepad and PowerShell can add a byte order mark, or use UTF-16."""
    assert write('\ufeffpriority = "aws"')["priority"] == "aws"
    Path("herbie.toml").write_text('priority = "aws"', encoding="utf-16")
    with pytest.warns(UserWarning, match="Ignoring the settings"):
        _config.load_config()


def test_verbose(write):
    """It can be set for all models or one, and the argument wins."""
    write("verbose = false\n[gfs]\nverbose = true\n")
    assert HRRR("2026-12-20").verbose is False
    assert HRRR("2026-12-20", verbose=True).verbose is True
    assert GFS("2026-12-20").verbose is True


@pytest.mark.parametrize("verbose", [True, False])
def test_a_collection_is_as_quiet_as_its_objects(
    fake, ncep_file, capsys, tmp_path, verbose
):
    """``verbose`` of the objects also counts for all of them together."""
    several = HerbieCollection([fake.ncep(verbose=verbose)])
    several.write_grib(tmp_path / "out.grib2", "TMP")
    assert bool(capsys.readouterr().out) is verbose


def test_a_general_lead_time_is_for_forecasts(write):
    """An analysis has none, and must keep working."""
    write("step = 6\n")
    assert HRRR("2026-12-20").step == 6
    assert RTMA("2026-12-20").step == 0
    write("[rtma]\nstep = 6\n")
    with pytest.raises(ValueError, match="without lead times"):
        RTMA("2026-12-20")


def test_an_impossible_combination_says_what_is_a_setting(write):
    """Otherwise people look for an option that they did not write."""
    write('[rtma]\ndomain = "alaska"\n')
    with pytest.raises(ValueError) as error:
        RTMA("2026-12-20", product="pcp")
    assert error.value.__notes__ == [
        "domain='alaska' is a setting: [rtma] in herbie.toml."
    ]


def test_the_list_of_sources_is_complete():
    """Every source of every model can be in ``priority``."""
    found = set()
    for name in models.__all__:
        model = getattr(models, name)
        values = model.PARAMS.get("product", {}).get("valid", [None])
        for date in ("2026-12-20 12:00", "2017-06-01"):
            for value in values:
                try:
                    found |= set(model(date, product=value)._all_sources)
                except (TypeError, ValueError):
                    continue  # Needs another option as well.
    assert found == _config.SOURCES


EXAMPLES = re.findall(r"```toml\n(.*?)```", PAGE.read_text(encoding="utf-8"), re.DOTALL)


@pytest.mark.parametrize("text", EXAMPLES)
@pytest.mark.filterwarnings("error")
def test_the_examples_in_the_documentation(write, text, monkeypatch):
    """Every setting exists, and changes the model as it says."""
    monkeypatch.setenv("SCRATCH", "scratch")
    name = "pyproject.toml" if "tool.herbie" in text else "herbie.toml"
    config = write(text, name)
    assert problems(config) == ""
    for section, values in config.items():
        if not isinstance(values, dict):
            continue
        if section == "plot":
            assert _config.plot_settings().items() >= values.items()
            continue
        H = Herbie[section]("2026-12-20 12:00")
        for option, value in values.items():
            if option in H.PARAMS:
                aliases = H.PARAMS[option].get("aliases", {})
                assert H.params[option] == aliases.get(value, value)
            elif option == "step":
                assert H.step == value


def test_settings_for_plots(write):
    """They are only for plots, and each is checked."""
    write("""
        save_dir = "data"
        [plot]
        theme = "dark"
        units = "F"
        places = 2
        extent = [-115, -105, 36, 43]
        save_dir = "maps"
    """)
    settings = _config.plot_settings()
    assert settings["theme"] == "dark"
    assert settings["places"] == 2
    assert list(settings["extent"]) == [-115, -105, 36, 43]
    assert settings["highs_lows"] is False
    assert Path(settings["save_dir"]).name == "maps"
    assert Path(_config.CONFIG["save_dir"]).name == "data"
    assert not problems(_config.CONFIG)


def test_a_mistake_in_the_settings_for_plots(write):
    """A wrong name is reported, with what was probably meant."""
    found = problems(write('[plot]\nthem = "dark"'))
    assert "'them'" in found
    assert "'theme'" in found
