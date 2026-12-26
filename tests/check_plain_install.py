"""Check a plain ``pip install herbie-data`` (no extras).

Run as a script in an environment without polars and rich. The v1 API has to
work there, and ``herbie.v2`` has to say what to install.
"""

import importlib.util
import subprocess
import sys

for name in ("polars", "rich"):
    if importlib.util.find_spec(name):
        sys.exit(f"{name} is installed; run this in a plain environment")

from herbie import FastHerbie, Herbie, HerbieLatest, HerbieWait  # noqa: F401

try:
    import herbie.v2  # noqa: F401
except ImportError as error:
    if "herbie-data[v2]" not in str(error):
        sys.exit(f"Unhelpful error message: {error}")
else:
    sys.exit("herbie.v2 imported without polars and rich")

command = subprocess.run(
    [sys.executable, "-m", "herbie.cli", "data", "--help"],
    capture_output=True,
    text=True,
    check=False,
)
if command.returncode != 1 or command.stdout or "Traceback" in command.stderr:
    sys.exit(f"The command does not stop as it should: {command.stderr}")
if "herbie-data[v2]" not in command.stderr:
    sys.exit("The command does not mention the [v2] extra")

versions = subprocess.run(
    [sys.executable, "-m", "herbie.cli", "show-versions"],
    capture_output=True,
    text=True,
    check=False,
)
if "polars               - not installed" not in versions.stdout:
    sys.exit(f"show-versions does not work: {versions.stdout}{versions.stderr}")

print("OK: v1 works, and herbie.v2 and the command explain what to install")
