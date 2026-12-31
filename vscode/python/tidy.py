"""Format the scripts for users with Ruff, so that their editor has nothing to say."""

from __future__ import annotations

import subprocess
import sys

RULES = ["E4", "E7", "E9", "F", "I", "D", "UP", "W"]
"""The defaults of Ruff, sorted imports, docstrings and modern Python."""
CHECK = [
    *("check", "--isolated", "--quiet", "--select", ",".join(RULES)),
    *("--config", "lint.pydocstyle.convention='numpy'", "--target-version", "py311"),
]
FORMAT = ["format", "--isolated", "--quiet"]


def ruff(arguments: list[str], code: str) -> subprocess.CompletedProcess[str]:
    """Run Ruff with a script as its input."""
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            *arguments,
            "--stdin-filename",
            "script.py",
            "-",
        ],
        input=code,
        capture_output=True,
        encoding="utf-8",
        timeout=20,
        check=True,
        # Else, Windows shows a console for a moment.
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def tidy(code: str) -> str:
    """Return the script with sorted imports, and formatted. Without Ruff, it stays as it is."""
    try:
        fixed = ruff([*CHECK, "--fix", "--exit-zero"], code).stdout
        return ruff(FORMAT, fixed).stdout or code
    except (OSError, subprocess.SubprocessError):
        return code
