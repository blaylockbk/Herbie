"""The console that all of Herbie v2 prints to."""

from typing import IO, Any

from rich.console import Console


class _Forgiving:
    """
    A stream that writes ``?`` for what its encoding does not have.

    On Windows, output that goes to a file or another program often cannot hold
    a ``✓``. That must not stop a script whose files are already downloaded.
    """

    def __init__(self, stream: IO[str]) -> None:
        self._stream = stream

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)

    def write(self, text: str) -> int:
        try:
            return self._stream.write(text)
        except UnicodeEncodeError:
            encoding = getattr(self._stream, "encoding", None) or "ascii"
            known = text.encode(encoding, errors="replace").decode(encoding)
            return self._stream.write(known)


class _Console(Console):
    """A console that can print to any stream."""

    @property
    def file(self) -> IO[str]:
        """The stream; looked up each time, because it can be redirected."""
        return _Forgiving(super().file)  # type: ignore[return-value]

    @file.setter
    def file(self, new_file: IO[str]) -> None:
        self._file = new_file


# One object, so that the command line tool can send every message to stderr.
console = _Console()
