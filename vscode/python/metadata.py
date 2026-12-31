"""
Write the inline metadata of a script, so that `uv run` installs what it needs.

See https://packaging.python.org/en/latest/specifications/inline-script-metadata/
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from importlib.metadata import distribution
from urllib.parse import urlsplit
from urllib.request import url2pathname

FIRST = "2026.12.0"
"""The first release of Herbie with everything that the scripts use."""

LIMITS = ("numpy<2.6",)
"""Versions to avoid. See ``LIMITS`` in ``src/uvx.ts``."""


def inline(packages: Iterable[str] = ()) -> list[str]:
    """
    Return the lines of the metadata, for Herbie and more *packages*.

    A script needs at least the release of Herbie that wrote it. If that is a copy of the
    repository, the script uses this copy too.
    """
    herbie = distribution("herbie-data")
    packages = list(packages)
    # There is no wheel of h5py for Python 3.15 yet; see NETCDF_PYTHON in src/uvx.ts.
    python = ">=3.11,<3.15" if "h5py" in packages else ">=3.11"
    release = re.fullmatch(r"\d+\.\d+\.\d+", herbie.version)
    lines = [
        "# /// script",
        f'# requires-python = "{python}"',
        "# dependencies = [",
        f'#     "herbie-data[v2]>={herbie.version if release else FIRST}",',
        *(f'#     "{name}",' for name in (*packages, *LIMITS)),
        "# ]",
    ]
    about = json.loads(herbie.read_text("direct_url.json") or "{}")
    if "dir_info" in about:
        # A backslash would be an escape in TOML.
        folder = url2pathname(urlsplit(about["url"]).path).replace("\\", "/")
        lines += [
            "#",
            "# # A copy of Herbie on this computer. Delete these lines to use the release.",
            "# [tool.uv.sources]",
            f'# herbie-data = {{ path = "{folder}", editable = true }}',
        ]
    return [*lines, "# ///"]
