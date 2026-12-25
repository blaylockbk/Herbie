"""
Start the ``herbie`` command.

The command uses Herbie v2 if the packages of the ``[v2]`` extra are installed,
and the older command line tool if not.

This is a package of its own because importing the v1 API may print a notice about
its settings. That must not end up in the output of the command, which people pipe
to other programs.
"""

from __future__ import annotations

import contextlib
import errno
import os
import sys
from importlib.util import find_spec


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
    """Run the newest command line tool that can work here."""
    with contextlib.redirect_stdout(sys.stderr):
        import herbie

    # Most useful when something is missing, so it must not need anything.
    if sys.argv[1:] in (["show-versions"], ["--show-versions"], ["--show_versions"]):
        herbie.show_versions()
        return

    if all(find_spec(name) for name in ("polars", "rich")):
        from herbie.v2.cli import main as run

        sys.exit(run())

    print(
        "herbie: using the older command line tool. For the new one: "
        "pip install 'herbie-data[v2]'",
        file=sys.stderr,
    )
    with contextlib.redirect_stdout(sys.stderr):
        from herbie.cli import main as run_v1

    run_v1()
