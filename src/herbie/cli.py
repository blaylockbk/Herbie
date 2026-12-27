"""
Start the ``herbie`` command.

The command itself is in ``herbie.v2.cli`` and needs the packages of the ``[v2]``
extra. This file works without them, so that it can say what to install.
"""

from __future__ import annotations

import errno
import os
import sys
from importlib.util import find_spec

import herbie


def main() -> None:
    """Run the command, and stop quietly if nobody reads its output any more."""
    try:
        try:
            _run()
        finally:
            sys.stdout.flush()  # Here, because later an error cannot be caught.
    except OSError as error:
        if not _reader_left(error):
            raise
        # The reader, such as "head", has seen enough. Python writes what is left
        # when it ends, which must not fail again.
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        sys.exit(0)


def _reader_left(error: OSError) -> bool:
    """Return True if the error means that the output was closed."""
    if isinstance(error, BrokenPipeError):
        return True
    if sys.platform != "win32" or error.errno != errno.EINVAL:
        return False
    # Windows uses this error for other problems too, such as a bad file name.
    # Only if the output is closed does writing the rest of it fail again.
    try:
        sys.stdout.flush()
    except OSError:
        return True
    return False


def _run() -> None:
    """Run the command, or say what it needs."""
    # Most useful when something is missing, so it must not need anything.
    if sys.argv[1:] in (["show-versions"], ["--show-versions"], ["--show_versions"]):
        herbie.show_versions()
        return

    if not all(find_spec(name) for name in ("polars", "rich")):
        sys.exit(
            "herbie: the command needs the [v2] extra. "
            "Install it with: pip install 'herbie-data[v2]'"
        )

    from herbie.v2.cli import main as run

    sys.exit(run())


if __name__ == "__main__":
    main()
