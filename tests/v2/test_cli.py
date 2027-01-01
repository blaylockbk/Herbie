"""The ``herbie`` command: results on stdout, everything else on stderr."""

from __future__ import annotations

import errno
import io
import json
import os
import subprocess
import sys

import pytest

from herbie import cli as starter
from herbie.v2 import Herbie, cli
from herbie.v2._console import console

RUN = ["-m", "fake", "-d", "2026122212", "-f", "6"]


@pytest.fixture
def command(fake, monkeypatch, capsys, settings):
    """Return a function that runs ``herbie`` with a model on the fake server."""
    monkeypatch.setattr(Herbie, "FAKE", fake.ncep_class(), raising=False)
    settings["save_dir"] = str(fake.save_dir)

    def run(*args: str):
        code = cli.main(args)
        out, err = capsys.readouterr()
        return code, out, err

    return run


@pytest.fixture
def three_files(fake):
    """Publish three lead times."""
    for step in (0, 3, 6):
        fake.add_ncep(f"/main/fake.2026122212.f{step:02d}.grib2")


def test_data_and_index_print_the_address(command, fake, ncep_file):
    """The address is the only thing on stdout, so it can be piped."""
    url = f"{fake.server.url}/main/fake.2026122212.f06.grib2"
    assert command("data", *RUN) == (0, url + "\n", "")
    assert command("index", *RUN) == (0, url + ".idx\n", "")


def test_v1_flags_still_work(command, three_files):
    """``--fxx`` and several values give one line for each file."""
    code, out, _ = command(
        "data", "-m", "FAKE", "-d", "2026-12-22T12:00", "--fxx", "0", "3", "6"
    )
    assert code == 0
    assert [line[-9:-6] for line in out.splitlines()] == ["f00", "f03", "f06"]


def test_a_missing_file_fails_without_stopping_the_others(command, three_files):
    """The exit code reports a failure, and good results are still printed."""
    code, out, err = command(
        "data", "-m", "fake", "-d", "2026122212", "-f", "0", "1", "6"
    )
    assert code == 1
    assert len(out.splitlines()) == 2
    assert "F01" in err


def test_inventory_filters(command, ncep_file):
    """Text search and column filters work alone and together."""
    _, everything, _ = command("inventory", *RUN)
    assert len(everything.splitlines()) == 6
    _, out, _ = command("inventory", *RUN, "--subset", "TMP")
    assert out.count("TMP") == 2
    _, out, _ = command("inventory", *RUN, "--where", "variable=TMP,RH")
    assert (out.count("TMP"), out.count("RH")) == (2, 1)
    _, out, _ = command("inventory", *RUN, "--subset", "TMP", "--where", "level=500 mb")
    assert len(out.splitlines()) == 2


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["--where", "nonsense=1"], "nonsense"),
        (["--where", "variable"], "COLUMN=VALUE"),
        (["--prodct", "sfc"], "product"),
        (["--product", "xyz"], "prs"),
        (["--product"], ""),
        (["extra"], ""),
    ],
)
def test_mistakes_are_explained(command, ncep_file, args, message):
    """A mistake gives exit code 2 and a message, never a traceback."""
    try:
        code, out, err = command("inventory", *RUN, *args)
    except SystemExit as stop:  # argparse's own errors
        assert stop.code == 2
    else:
        assert (code, out) == (2, "")
        assert message in err


def test_unknown_model_lists_the_known_ones(command):
    """The message helps to find the right name."""
    code, _, err = command("data", "-m", "hrr", "-d", "2026122212")
    assert code == 2
    assert "HRRR" in err


def test_download_prints_the_path(command, fake, ncep_file):
    """Progress goes to stderr and the path to stdout."""
    code, out, err = command("download", *RUN, "--subset", "TMP:2 m")
    assert code == 0
    path = fake.save_dir / "main" / out.strip().replace("\\", "/").split("/")[-1]
    assert path.read_bytes() == ncep_file[:201]
    assert "Downloading" in err
    assert console.stderr is False


def test_download_folder(command, ncep_file, tmp_path):
    """``-o`` and ``--save_dir`` choose the folder."""
    code, out, _ = command("download", *RUN, "-o", str(tmp_path / "here"))
    assert code == 0
    assert out.startswith(str(tmp_path / "here"))


def test_combine_and_partition(command, three_files, tmp_path):
    """Several files become one, or one for each value of a column."""
    many = ["-m", "fake", "-d", "2026122212", "-f", "0", "3", "6", "--subset", "TMP|RH"]
    target = tmp_path / "all.grib2"
    code, out, _ = command("download", *many, "--combine", str(target))
    assert (code, out.strip()) == (0, str(target))
    assert target.read_bytes().count(b"GRIB") == 9
    # Nothing tells which search the file was made with.
    code, out, err = command("download", *many, "--combine", str(target))
    assert (code, out) == (2, "")
    assert "--overwrite" in err
    assert command("download", *many, "--combine", str(target), "--overwrite")[0] == 0
    code, out, _ = command("download", *many, "--partition-by", "variable")
    assert code == 0
    assert len(out.splitlines()) == 2
    named = [*many, "--combine", str(tmp_path / "t.grib2"), "--partition-by", "step"]
    code, out, _ = command("download", *named)
    assert code == 0
    assert [line[-15:] for line in out.splitlines()] == [
        f"t__step-{step}.grib2"[-15:] for step in (0, 3, 6)
    ]
    assert command("download", *named)[0] == 2


def test_combine_refuses_an_incomplete_result(command, three_files, tmp_path):
    """A combined file never silently lacks one of the requested files."""
    code, out, err = command(
        *["download", "-m", "fake", "-d", "2026122212", "-f", "0", "1"],
        *["--subset", "TMP", "--combine", str(tmp_path / "x.grib2")],
    )
    assert (code, out) == (1, "")
    assert err
    assert not (tmp_path / "x.grib2").exists()
    assert command("download", *RUN, "--combine", "x.grib2")[0] == 2


def test_sources_is_json(command):
    """The output is what v1 printed: names and addresses."""
    code, out, _ = command("sources", *RUN)
    assert code == 0
    assert list(json.loads(out)) == ["main", "backup"]


@pytest.mark.parametrize("args", [["list"], ["show-versions"], ["--help"]])
def test_output_that_nobody_reads(args):
    """``herbie list | head`` ends quietly when ``head`` has seen enough."""
    process = subprocess.Popen(
        [sys.executable, "-m", "herbie.cli", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert process.stdout and process.stderr
    process.stdout.close()
    errors = process.stderr.read()
    process.stderr.close()
    assert (process.wait(), errors) == (0, "")


@pytest.mark.parametrize("args", [["list"], ["list", "gfs"], ["status", *RUN]])
def test_the_closed_output_of_linux(command, ncep_file, monkeypatch, args):
    """Rich must not end the command itself, which would give exit code 1."""

    class Closed(io.StringIO):
        def write(self, text):
            raise BrokenPipeError

    monkeypatch.setattr(sys, "stdout", Closed())
    with pytest.raises(BrokenPipeError):
        command(*args)


def test_other_errors_are_not_hidden(monkeypatch):
    """Windows also reports a bad file name as "Invalid argument"."""

    def fail():
        raise OSError(errno.EINVAL, "Invalid argument", "bad?.grib2")

    monkeypatch.setattr(starter, "_run", fail)
    with pytest.raises(OSError, match="bad"):
        starter.main()


def test_status_and_list(command, ncep_file):
    """Both are meant for reading, and are on stdout."""
    code, out, _ = command("status", *RUN)
    assert code == 0
    assert "backup" in out
    assert "HRRR" in command("list")[1]
    assert "spread" in command("list", "gefs")[1]
    assert command("list", "nothing")[0] == 2


def test_model_options_and_old_names():
    """Options become the right type, and v1 names are understood."""
    gefs = Herbie["GEFS"]
    options = cli._model_options(gefs, ["--member", "5"])
    assert options == {"member": 5}
    assert cli._model_options(gefs, ["--member=avg"]) == {"member": "avg"}
    corrected = cli._model_options(Herbie["AQM"], ["--bias_corrected", "True"])
    assert corrected["bias_corrected"] is True
    archive = Herbie["RAPHistorical"]
    assert cli._model_options(archive, ["--grid", "130"]) == {"grid": "130"}
    assert cli._model_options(Herbie["HAFSA"], ["--storm", "13l"]) == {"storm": "13l"}
    assert cli._find_model("urma_ak") == (Herbie["URMA"], {"domain": "alaska"})
    assert cli._find_model("gfs_wave")[0] is Herbie["GFSWave"]


@pytest.mark.parametrize("name", ["geps", "REPS"])
def test_models_that_only_v1_has(command, name):
    """The message shows how to get them in Python."""
    code, out, err = command("data", "-m", name, "-d", "2026122200")
    assert (code, out) == (2, "")
    assert f"model='{name.lower()}'" in err


def test_entry_point_without_the_extra(monkeypatch, capsys):
    """Without polars and rich, the command says what to install."""
    monkeypatch.setattr(sys, "argv", ["herbie", "data", "-d", "2026122200"])
    monkeypatch.setattr(starter, "find_spec", lambda name: None)
    with pytest.raises(SystemExit, match=r"herbie-data\[v2\]"):
        starter.main()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "spelling", ["show-versions", "--show-versions", "--show_versions"]
)
@pytest.mark.parametrize("v2", [True, False])
def test_show_versions(monkeypatch, capsys, spelling, v2):
    """It works in every spelling, and without the [v2] extra."""
    monkeypatch.setattr(sys, "argv", ["herbie", spelling])
    if v2:
        assert cli.main() == 0
    else:
        monkeypatch.setattr(starter, "find_spec", lambda name: None)
        starter.main()
    assert "---- OPTIONAL [v2]" in capsys.readouterr().out


@pytest.mark.parametrize("model", ["hrrr", "nonsense"])
def test_notices_from_the_package_stay_out_of_the_output(tmp_path, model):
    """The boxes that v1 prints about its settings are not shown."""
    command = ["sources", "-d", "2026-12-22", "-m", model]
    result = subprocess.run(
        [sys.executable, "-m", "herbie.cli", *command],
        capture_output=True,
        encoding="utf-8",
        env=os.environ
        | {
            "HERBIE_CONFIG_PATH": str(tmp_path),
            "HERBIE_SAVE_DIR": str(tmp_path),
            "PYTHONIOENCODING": "utf-8",
        },
        check=False,
    )
    if model == "hrrr":
        assert "aws" in json.loads(result.stdout)
        assert result.stderr == ""
    else:
        assert (result.returncode, result.stdout) == (2, "")
        assert result.stderr.startswith("herbie: no model is named")
