"""Download engine for Herbie v2.

There is one way to write a file: work out which byte ranges it is made of,
fetch them in parallel straight into their place in a temporary ``.part``
file, check that it is complete and all from the same version of the remote
file, and only then give it its final name. A file with the final name is
therefore always complete.
"""

from __future__ import annotations

import filecmp
import os
import tempfile
import time
import uuid
import zlib
from collections.abc import Callable, Generator, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import Event, Lock

import polars as pl
import requests
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from herbie.v2 import _http
from herbie.v2._console import console
from herbie.v2._errors import DownloadError, SourceUnavailableError
from herbie.v2._headers import GAP, message_length

CHUNK = 256 * 1024
"""Bytes read at a time."""
PIECE = 16 * 1024 * 1024
"""Longer ranges are split so that several threads can share them."""
SHORTEST = 12
"""Bytes of the beginning and the end of a GRIB1 message; no message is shorter."""
REPLACE_TRIES = 10
REPLACE_PAUSE = 0.2
"""How often, and after how many seconds, a file that is in use is replaced again."""


@dataclass(frozen=True)
class ByteRange:
    """Part of a remote or local file. ``end`` is inclusive; None means the end."""

    source: str
    start: int = 0
    end: int | None = None

    @property
    def length(self) -> int:
        """Number of bytes; only valid once ``end`` is known."""
        assert self.end is not None
        return self.end - self.start + 1


# ---------------------------------------------------------------------------
# Progress for other programs
# ---------------------------------------------------------------------------

Change = Callable[[Path, Path], None]
"""Reads the first file, and writes the second, which is saved instead of it."""

Tell = Callable[[int, int | None], None]
"""Gets the bytes that are here, and those of the whole file if that is known."""

_watcher: ContextVar[Tell | None] = ContextVar("watcher", default=None)


@contextmanager
def watching(tell: Tell) -> Generator[None]:
    """
    Call *tell* while files are downloaded, instead of showing a progress bar.

    This is for programs with a display of their own, such as the VS Code extension.
    It holds for downloads that this thread begins. *tell* is called from several
    threads, and often, so it must be quick.
    """
    token = _watcher.set(tell)
    try:
        yield
    finally:
        _watcher.reset(token)


class _Watched(Progress):
    """Tells a program how far a file is."""

    def __init__(self, tell: Tell) -> None:
        super().__init__(disable=True)
        self._tell = tell

    def advance(self, task_id: TaskID, advance: float = 1) -> None:
        super().advance(task_id, advance)
        task = self._tasks[task_id]
        self._tell(int(task.completed), None if task.total is None else int(task.total))


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------


def download_file(
    url: str,
    dest: Path,
    *,
    max_workers: int = 5,
    verbose: bool = True,
    change: Change | None = None,
) -> Path:
    """
    Download a complete remote file to *dest*, and unpack it if it is gzipped.

    With *change*, only what that makes of the file is saved.

    Raises
    ------
    DownloadError
        The file is not complete, or has changed meanwhile. Some servers, such as
        NOMADS, show a file while it is still being uploaded.
    """
    if _http.is_packed(url):
        return _stream(url, dest, verbose=verbose, change=change)
    info = _http.check(url)
    if info.size and info.ranges:
        whole = ByteRange(url, 0, info.size - 1)
        return _write(
            [whole],
            dest,
            max_workers=max_workers,
            verbose=verbose,
            is_whole=True,
            change=change,
        )
    return _stream(url, dest, verbose=verbose, change=change)


def change_file(
    path: Path, dest: Path, change: Change, *, verbose: bool = True
) -> Path:
    """Save what *change* makes of a file on this computer, which stays as it is."""
    started = time.monotonic()
    dest.parent.mkdir(parents=True, exist_ok=True)
    _finish(path, dest, change)
    return _finished(dest, started, verbose=verbose)


def join_files(paths: Sequence[Path], dest: Path, *, verbose: bool = True) -> Path:
    """Join whole GRIB files on this computer."""
    ranges = [ByteRange(str(path)) for path in paths]
    return _write(ranges, dest, max_workers=5, verbose=verbose, check_grib=True)


def download_groups(
    groups: pl.DataFrame,
    dest: Path,
    *,
    max_workers: int = 5,
    verbose: bool = True,
    change: Change | None = None,
) -> Path:
    """
    Download byte ranges in parallel and join them, in order, into *dest*.

    Parameters
    ----------
    groups
        DataFrame from ``create_download_groups()`` with the columns
        ``source``, ``start_byte`` and ``end_byte``.
    dest
        Output file path.
    max_workers
        Maximum simultaneous requests.
    verbose
        Show a progress bar.
    change
        Save what this makes of the file instead.
    """
    ranges = [
        ByteRange(source, start, end)
        for source, start, end in groups.select(
            "source", "start_byte", "end_byte"
        ).iter_rows()
    ]
    if not ranges:
        raise ValueError("There is nothing to download.")
    return _write(
        ranges,
        dest,
        max_workers=max_workers,
        verbose=verbose,
        check_grib=True,
        change=change,
    )


# ---------------------------------------------------------------------------
# Writing a file
# ---------------------------------------------------------------------------


def _part_path(dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    return dest.with_name(f"{dest.name}.{uuid.uuid4().hex[:8]}.part")


def _put(part: Path, dest: Path) -> None:
    """
    Give a complete file its final name.

    Windows does not replace a file that is open, such as one that another thread has
    downloaded meanwhile and reads now. If both are the same, that one is fine.
    """
    for _ in range(REPLACE_TRIES):
        try:
            os.replace(part, dest)
        except PermissionError:
            if dest.is_file() and filecmp.cmp(part, dest, shallow=False):
                return
            time.sleep(REPLACE_PAUSE)
        else:
            return
    raise DownloadError(
        f"{dest} could not be written. If another program or an open dataset uses it, "
        "close that and try again."
    )


def _finish(path: Path, dest: Path, change: Change | None) -> None:
    """Give a complete file, or what *change* makes of it, its final name."""
    if change is None:
        _put(path, dest)
        return
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".change-") as folder:
        new = Path(folder) / "new.grib2"
        change(path, new)
        _put(new, dest)


def _progress(*, verbose: bool) -> Progress:
    if tell := _watcher.get():
        return _Watched(tell)
    return Progress(
        SpinnerColumn(),
        TextColumn("[cyan]{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=True,
        disable=not verbose,
    )


def _finished(dest: Path, started: float, *, verbose: bool) -> Path:
    if verbose:
        console.print(
            f"[bold green]✓ Done[/bold green] ({time.monotonic() - started:.1f}s) "
            f"→ [yellow]{dest}[/yellow]"
        )
    return dest


def _write(
    ranges: Sequence[ByteRange],
    dest: Path,
    *,
    max_workers: int,
    verbose: bool,
    check_grib: bool = False,
    is_whole: bool = False,
    change: Change | None = None,
) -> Path:
    """
    Fetch *ranges* in parallel into *dest*, one after the other.

    *check_grib* is for ranges that must be GRIB messages, and *is_whole* for a range
    that is a whole file of any kind.
    """
    started = time.monotonic()
    part = _part_path(dest)
    stop, versions = Event(), _Versions()
    try:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            ranges = list(pool.map(_with_end, ranges))
            if is_whole:
                versions.expect(ranges[0].source, size=ranges[0].length)

            offsets: list[int] = []
            total = 0
            for item in ranges:
                offsets.append(total)
                total += item.length
            with part.open("wb") as file:
                file.truncate(total)

            with _progress(verbose=verbose) as progress:
                task = progress.add_task(dest.name, total=total)
                futures = [
                    pool.submit(_fetch, piece, part, at, progress, task, stop, versions)
                    for item, offset in zip(ranges, offsets, strict=True)
                    for piece, at in _split(item, offset)
                ]
                try:
                    for future in futures:
                        future.result()
                except BaseException:
                    stop.set()
                    pool.shutdown(cancel_futures=True)
                    raise

        if check_grib:
            for item, offset in zip(ranges, offsets, strict=True):
                _check_messages(part, offset, item)
        if is_whole:
            _check_file(part, ranges[0].source)
        _finish(part, dest, change)
    finally:
        part.unlink(missing_ok=True)
    return _finished(dest, started, verbose=verbose)


def _stream(
    url: str, dest: Path, *, verbose: bool, change: Change | None = None
) -> Path:
    """Download a file in one piece, and unpack it if it is gzipped."""
    started = time.monotonic()
    part = _part_path(dest)
    problem = ""
    try:
        for _ in _http.tries():
            with (
                _http.open_url(url) as response,
                part.open("wb") as file,
                _progress(verbose=verbose) as progress,
            ):
                _http.raise_for_status(response, url)
                expected = int(response.headers.get("Content-Length", 0)) or None
                task = progress.add_task(dest.name, total=expected)
                unpacker = zlib.decompressobj(31) if _http.is_packed(url) else None
                received = 0
                try:
                    for chunk in response.iter_content(CHUNK):
                        received += len(chunk)
                        file.write(unpacker.decompress(chunk) if unpacker else chunk)
                        progress.advance(task, len(chunk))
                except _http.RETRY_ERRORS as error:
                    problem = type(error).__name__
                except zlib.error as error:
                    raise DownloadError(f"{url} is damaged: {error}") from None
                else:
                    whole = unpacker is None or unpacker.eof
                    if expected in (None, received) and whole:
                        break
                    size = "all" if expected is None else f"{expected:,}"
                    problem = f"got {received:,} of {size} bytes"
        else:
            raise SourceUnavailableError(
                f"Connection lost ({problem}) while reading {url}"
            )
        _check_file(part, url)
        _finish(part, dest, change)
    finally:
        part.unlink(missing_ok=True)
    return _finished(dest, started, verbose=verbose)


# ---------------------------------------------------------------------------
# Fetching one range
# ---------------------------------------------------------------------------


def _with_end(item: ByteRange) -> ByteRange:
    """Fill in the end of a range that runs to the end of its file."""
    if item.end is not None:
        return item
    if not _http.is_remote(item.source):
        size: int | None = Path(item.source).stat().st_size
    else:
        size = _http.check(item.source).size
        if size is None:
            # Some servers only say how long a file is when sending part of it.
            with _http.open_url(item.source, byte_range=(0, 0)) as response:
                _http.raise_for_status(response, item.source)
                total = response.headers.get("Content-Range", "").rpartition("/")[2]
                size = int(total) if total.isdigit() else None
    if size is None or size <= item.start:
        raise DownloadError(f"The size of {item.source} does not match its index.")
    return ByteRange(item.source, item.start, size - 1)


def _split(item: ByteRange, offset: int) -> list[tuple[ByteRange, int]]:
    """Cut a long range into pieces, each with its place in the output."""
    assert item.end is not None
    if _http.is_packed(item.source):
        return [(item, offset)]
    return [
        (
            ByteRange(item.source, start, min(start + PIECE - 1, item.end)),
            offset + start - item.start,
        )
        for start in range(item.start, item.end + 1, PIECE)
    ]


class _Versions:
    """Notices if a file on a server changes while its pieces are downloaded."""

    def __init__(self) -> None:
        self._known: dict[tuple[str, str], str] = {}
        self._lock = Lock()

    def expect(self, url: str, *, size: int) -> None:
        """Say how long the file has to be."""
        self._known[url, "size"] = str(size)

    def check(self, url: str, response: requests.Response) -> None:
        """Compare an answer with the first one. Some servers tell less than others."""
        size = response.headers.get("Content-Range", "").rpartition("/")[2]
        found = {
            "size": size if size.isdigit() else "",
            "time": response.headers.get("Last-Modified", ""),
        }
        with self._lock:
            same = all(
                self._known.setdefault((url, name), value) == value
                for name, value in found.items()
                if value
            )
        if not same:
            raise DownloadError(
                f"{url} has changed while it was downloaded, so it was not saved. It "
                "may still be uploading: try again later, or use another source."
            )


def _fetch(
    item: ByteRange,
    part: Path,
    offset: int,
    progress: Progress,
    task,
    stop: Event,
    versions: _Versions,
) -> None:
    """Copy one range into *part* at *offset*."""
    if not _http.is_remote(item.source):
        chunks = _read_local(item)
    elif _http.is_packed(item.source):
        # The range is that of the unpacked file, which must be read in full.
        chunks = iter([_http.get_unpacked(item.source)[item.start :][: item.length]])
    else:
        chunks = _read_remote(item, stop, versions)
    done = 0
    with part.open("r+b") as out:
        out.seek(offset)
        for chunk in chunks:
            if stop.is_set():
                return
            out.write(chunk)
            done += len(chunk)
            progress.advance(task, len(chunk))
    if done != item.length and not stop.is_set():
        raise DownloadError(f"{item.source} is shorter than its index says.")


def _read_local(item: ByteRange) -> Iterator[bytes]:
    with Path(item.source).open("rb") as file:
        file.seek(item.start)
        left = item.length
        while left and (chunk := file.read(min(CHUNK, left))):
            left -= len(chunk)
            yield chunk


def _read_remote(item: ByteRange, stop: Event, versions: _Versions) -> Iterator[bytes]:
    """Read a range from a server, going on where a lost connection stopped."""
    done, problem = 0, ""
    for _ in _http.tries():
        if stop.is_set():
            return
        wanted = (item.start + done, item.end)
        with _http.open_url(item.source, byte_range=wanted) as response:
            _http.raise_for_status(response, item.source)
            if response.status_code != 206:
                raise DownloadError(
                    f"Range request ignored: {_http.host_of(item.source)}, or a "
                    "proxy in between, sent the whole file instead of the part "
                    "that was asked for. Download the full file with "
                    "H.download() and subset it locally."
                )
            versions.check(item.source, response)
            try:
                for data in response.iter_content(CHUNK):
                    chunk = data[: item.length - done]
                    done += len(chunk)
                    yield chunk
            except _http.RETRY_ERRORS as error:
                problem = type(error).__name__
            else:
                problem = f"got {done:,} of {item.length:,} bytes"
        if done == item.length:
            return
    raise SourceUnavailableError(
        f"Connection lost ({problem}) while reading {item.source}"
    )


def _check_messages(part: Path, offset: int, item: ByteRange) -> None:
    """Check that a downloaded range really holds whole GRIB messages."""

    def problem(what: str) -> DownloadError:
        return DownloadError(
            f"Bytes {item.start}-{item.end} of {item.source} are not complete GRIB "
            f"messages ({what}). The index probably belongs to another version of "
            "the file; try another source."
        )

    end = offset + item.length
    position = offset
    with part.open("rb") as file:
        while position < end:
            file.seek(position)
            header = file.read(16)
            if header[:4] != b"GRIB":
                if position == offset:
                    raise problem("no GRIB marker at the start")
                return  # padding or a bulletin header between messages
            if len(header) < 16:
                raise problem("cut off")
            length = message_length(header)
            if length is None:
                return  # a very large GRIB1 message
            if length < SHORTEST or position + length > end:
                raise problem("cut off")
            file.seek(position + length - 4)
            if file.read(4) != b"7777":
                raise problem("no end marker")
            position += length


def _check_file(path: Path, url: str) -> None:
    """
    Check that a whole GRIB file does not end in the middle of a message.

    Only the two ends of each message are read. Other kinds of files are left alone,
    and so is what does not say how long it is.
    """

    def problem(what: str) -> DownloadError:
        return DownloadError(
            f"{url} is not a complete GRIB file ({what}), so it was not saved. It may "
            "still be uploading: try again later, or use another source."
        )

    size = path.stat().st_size
    position = 0
    with path.open("rb") as file:
        while True:
            # There can be a bulletin heading before a message, and padding at the end.
            file.seek(position)
            gap = file.read(GAP).find(b"GRIB")
            if gap < 0:
                return
            position += gap
            file.seek(position)
            header = file.read(16)
            if len(header) > 7 and header[7] not in (1, 2):
                return  # Only the word, in another kind of file.
            if len(header) < 16:
                raise problem("it ends in the middle of a message")
            length = message_length(header)
            if length is None:
                return  # a very large GRIB1 message
            if length < SHORTEST:
                raise problem(f"the message at byte {position:,} is damaged")
            if position + length > size:
                raise problem("it ends in the middle of a message")
            file.seek(position + length - 4)
            if file.read(4) != b"7777":
                raise problem(f"the message at byte {position:,} has no end")
            position += length
