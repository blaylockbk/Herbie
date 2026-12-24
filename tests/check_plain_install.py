"""Check a plain ``pip install herbie-data`` (no extras).

Run as a script in an environment without polars and rich. The v1 API has to
work there, and ``herbie.v2`` has to say what to install.
"""

import importlib.util
import sys

for name in ("polars", "rich"):
    if importlib.util.find_spec(name):
        sys.exit(f"{name} is installed; run this in a plain environment")

import herbie.cli
from herbie import FastHerbie, Herbie, HerbieLatest, HerbieWait  # noqa: F401

try:
    import herbie.v2  # noqa: F401
except ImportError as error:
    if "herbie-data[v2]" not in str(error):
        sys.exit(f"Unhelpful error message: {error}")
else:
    sys.exit("herbie.v2 imported without polars and rich")

print("OK: v1 works and herbie.v2 explains what to install")
