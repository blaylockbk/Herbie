"""The console that all of Herbie v2 prints to."""

from __future__ import annotations

import errno
import os
from typing import IO, Any, TextIO, cast

from rich.console import Console


class _AnyText:
    """A file that writes ``?`` for characters it does not have, and never fails."""

    def __init__(self, file: TextIO) -> None:
        self._file = file

    def write(self, text: str) -> int:
        encoding = self._file.encoding
        return self._file.write(text.encode(encoding, "replace").decode(encoding))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._file, name)


class _Console(Console):
    """
    A console whose messages cannot stop a program.

    On Windows, ``python script.py > log.txt`` writes with an old encoding that
    has no ``→`` or ``✓``. Python then raises an error, in the middle of a download.
    """

    @property
    def file(self) -> IO[str]:
        """Where the text goes now, which is not always what it was at the start."""
        file = super().file
        encoding = getattr(file, "encoding", None) or "utf-8"
        if encoding.lower().startswith("utf"):
            return file
        return cast("IO[str]", _AnyText(cast("TextIO", file)))

    @file.setter
    def file(self, new_file: IO[str]) -> None:
        self._file = new_file

    def on_broken_pipe(self) -> None:
        """Leave it to the program if nobody reads the output; Rich would exit."""
        raise BrokenPipeError(errno.EPIPE, os.strerror(errno.EPIPE))


# One object, so that the command line tool can send every message to stderr.
console = _Console()
