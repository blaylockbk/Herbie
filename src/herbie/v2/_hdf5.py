"""
Reading parts of a NetCDF-4 file on a server, without downloading all of it.

NetCDF-4 files are HDF5 files. They store each variable in chunks, and the file
itself says where these are. The HDF5 library asks for one chunk after the
other, which is slow over the internet. So :func:`fetch_chunks` finds out where
the chunks of a selection are and gets them all at the same time; HDF5 then
finds them in memory.

All requests go through ``_http``, with its retries, limits and errors.
"""

from __future__ import annotations

import io
import itertools
from collections.abc import Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from herbie.v2 import _http
from herbie.v2._errors import DownloadError, SourceUnavailableError

if TYPE_CHECKING:
    import h5netcdf

BLOCK = 2**20
"""Bytes to read at once around the descriptions of the variables."""
GAP = 2**18
"""Chunks that are no further apart than this are read with one request."""
PATIENCE = 4
"""After this many blocks in order, the next AHEAD are read at the same time."""
AHEAD = 32
LARGEST = 2**25
"""Longer ranges are divided into several requests."""
CLASSIC = b"CDF"
HDF5 = b"\x89HDF"

Range = tuple[int, int]
"""First byte and the byte after the last."""


def read_range(url: str, start: int, stop: int) -> bytes:
    """Return the bytes from *start* up to, not including, *stop*."""
    problem = ""
    for _ in _http.tries():
        try:
            with _http.open_url(url, byte_range=(start, stop - 1)) as response:
                _http.raise_for_status(response, url)
                if response.status_code != 206:
                    raise DownloadError(
                        f"{_http.host_of(url)}, or a proxy in between, does not send "
                        "parts of files."
                    )
                data = response.content
        except _http.RETRY_ERRORS as error:
            problem = type(error).__name__
            continue
        if len(data) == stop - start:
            return data
        problem = f"got {len(data):,} of {stop - start:,} bytes"
    raise SourceUnavailableError(f"Connection lost ({problem}) while reading {url}")


class RemoteFile(io.RawIOBase):
    """A file on a server that remembers what was read."""

    def __init__(self, url: str, size: int) -> None:
        super().__init__()
        self.url = url
        self.size = size
        self.received = 0
        """Bytes that were downloaded."""
        self._place = 0
        self._in_order = 0
        self._last = -1
        self._blocks: dict[int, bytes] = {}
        self._ranges: dict[int, bytes] = {}

    def readable(self) -> bool:
        """Return True."""
        return True

    def seekable(self) -> bool:
        """Return True."""
        return True

    def tell(self) -> int:
        """Return the position."""
        return self._place

    def seek(self, offset: int, whence: int = 0) -> int:
        """Change the position."""
        self._place = offset + {0: 0, 1: self._place, 2: self.size}[whence]
        return self._place

    def readinto(self, buffer: Any) -> int:
        """Fill *buffer* from the position on."""
        start = self._place
        stop = min(self.size, start + len(buffer))
        if stop <= start:
            return 0
        data = self._known(start, stop) or self._read(start, stop)
        buffer[: len(data)] = data
        self._place = stop
        return len(data)

    def _get(self, start: int, stop: int) -> bytes:
        data = read_range(self.url, start, stop)
        self.received += len(data)
        return data

    def _known(self, start: int, stop: int) -> bytes | None:
        """Return bytes that :meth:`fetch` got, if it got these."""
        data = self._ranges.get(start)
        if data and len(data) >= stop - start:
            return data[: stop - start]
        numbers = range(start // BLOCK, (stop - 1) // BLOCK + 1)
        if all(number in self._blocks for number in numbers):
            return self._cut(numbers, start, stop)
        return None

    def _cut(self, numbers: range, start: int, stop: int) -> bytes:
        data = b"".join(self._blocks[number] for number in numbers)
        begin = numbers[0] * BLOCK
        return data[start - begin : stop - begin]

    def _read(self, start: int, stop: int) -> bytes:
        if stop - start > 2 * BLOCK:
            return self._get(start, stop)
        numbers = range(start // BLOCK, (stop - 1) // BLOCK + 1)
        wanted = [number for number in numbers if number not in self._blocks]
        close = abs(wanted[0] - self._last) <= AHEAD
        self._in_order = self._in_order + 1 if close else 0
        if self._in_order >= PATIENCE:
            # The places of the chunks are spread over the whole file.
            last = min(wanted[0] + AHEAD, (self.size - 1) // BLOCK + 1)
            more = range(wanted[0], last)
            wanted = sorted({*wanted, *(n for n in more if n not in self._blocks)})

        def get(number: int) -> bytes:
            begin = number * BLOCK
            return self._get(begin, min(self.size, begin + BLOCK))

        self._last = wanted[-1]
        with ThreadPoolExecutor(max_workers=16) as pool:
            self._blocks.update(zip(wanted, pool.map(get, wanted), strict=True))
        return self._cut(numbers, start, stop)

    def fetch(self, wanted: Sequence[Range], *, max_workers: int = 8) -> None:
        """Get many ranges at the same time and keep them for later."""
        wanted = sorted({r for r in wanted if self._known(*r) is None})
        pieces = [piece for group in join_ranges(wanted) for piece in split(group)]
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            parts = dict(zip(pieces, pool.map(lambda p: self._get(*p), pieces)))
        for group in join_ranges(wanted):
            data = b"".join(parts[piece] for piece in split(group))
            view = memoryview(data)
            for start, stop in wanted:
                if group[0] <= start and stop <= group[1]:
                    self._ranges[start] = bytes(
                        view[start - group[0] : stop - group[0]]
                    )

    def forget(self) -> None:
        """Free the memory of what :meth:`fetch` got."""
        self._ranges.clear()


def join_ranges(ranges: Sequence[Range]) -> list[Range]:
    """Join sorted ranges that are close to each other."""
    joined: list[Range] = []
    for start, stop in ranges:
        if joined and start - joined[-1][1] <= GAP:
            joined[-1] = (joined[-1][0], max(stop, joined[-1][1]))
        else:
            joined.append((start, stop))
    return joined


def split(whole: Range) -> list[Range]:
    """Divide a long range."""
    start, stop = whole
    return [(at, min(at + LARGEST, stop)) for at in range(start, stop, LARGEST)]


def chunk_ranges(variable: Any, places: Sequence[Sequence[int]]) -> list[Range]:
    """
    Return where the chunks of a selection are in the file.

    Parameters
    ----------
    variable
        A dataset of h5py.
    places
        For each dimension, the numbers of the wanted rows, columns and so on.
    """
    if variable.chunks is None:  # One piece, without compression.
        start = variable.id.get_offset()
        return (
            [] if start is None else [(start, start + variable.id.get_storage_size())]
        )
    needed = [
        sorted({place // length * length for place in along})
        for along, length in zip(places, variable.chunks, strict=True)
    ]
    ranges = []
    for corner in itertools.product(*needed):
        chunk = variable.id.get_chunk_info_by_coord(corner)
        if chunk.byte_offset is not None:  # None: nothing but missing values.
            ranges.append((chunk.byte_offset, chunk.byte_offset + chunk.size))
    return ranges


class Hdf5:
    """An open NetCDF-4 file."""

    def __init__(self, file: h5netcdf.File, raw: Any) -> None:
        self.file = file
        self._raw = raw

    def prefetch(self, name: str, places: Sequence[Sequence[int]]) -> None:
        """Get the chunks of a selection now, if the file is on a server."""
        if isinstance(self._raw, RemoteFile):
            self._raw.fetch(chunk_ranges(self.file._h5file[name], places))

    def forget(self) -> None:
        """Free the memory of the chunks."""
        if isinstance(self._raw, RemoteFile):
            self._raw.forget()


@contextmanager
def open_hdf5(location: str, size: int | None = None) -> Generator[Hdf5]:
    """Open a NetCDF-4 file, on a server or on this computer, and close it again."""
    h5netcdf = import_h5netcdf()
    remote = _http.is_remote(location)
    if remote and size is None:
        size = _http.check(location).size
        if size is None:
            raise SourceUnavailableError(f"The server has no size for {location}")
    with RemoteFile(location, size or 0) if remote else open(location, "rb") as raw:
        refuse_other_formats(raw.read(8) or b"", location)
        raw.seek(0)
        with h5netcdf.File(raw, "r") as file:
            yield Hdf5(file, raw)


def refuse_other_formats(start: bytes, location: str) -> None:
    """Say so if this is not NetCDF-4."""
    if start.startswith(HDF5):
        return
    if start.startswith(CLASSIC):
        raise DownloadError(
            f"{location} is in the classic NetCDF format, which Herbie cannot read. "
            "Download it and open it with xarray and the engine 'scipy' or 'netcdf4'."
        )
    raise DownloadError(f"{location} is not a NetCDF file.")


def import_h5netcdf() -> Any:
    """Return h5netcdf, or say how to install it."""
    try:
        import h5netcdf
        import h5py  # noqa: F401
    except ImportError:
        raise ImportError(
            "NetCDF models need h5netcdf and h5py: pip install 'herbie-data[netcdf]'"
        ) from None
    return h5netcdf
