"""
Find out what is in a remote GRIB file that has no index.

Every GRIB message starts with its own length and a description of the field,
long before the data. Reading only these beginnings, one after the other, gives
the same list as an index would. It takes one small request for each field, so
it is meant for files with up to a few hundred large ones.
"""

from __future__ import annotations

import logging
import re
import zlib
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from threading import Lock

from herbie.v2 import _http
from herbie.v2._errors import DataNotFoundError, SourceUnavailableError

log = logging.getLogger(__name__)

Header = tuple[int, int, bytes]
"""Offset and length of a message, and the description of one of its fields."""

MAX_REQUESTS = 600
"""
Files that need more requests than this, one after the other, are not read; it
would take minutes. Large files are read in several parts at once.
"""
_SMALL, _LARGE, _LARGE_IF_SLOW = 4_096, 524_288, 4_194_304
"""
Bytes per request. The larger ones take about as long as the request itself,
and may hold many fields. NOMADS allows only two requests per second.
"""
MAX_PARTS, _PART = 8, 16_000_000
"""Large files are read in up to 8 parts at once, each of at least 16 MB."""
_PACKED = 16_384
"""Bytes of a gzipped file to read at a time."""
GAP = 512
"""Most bytes between two messages."""

_FIRST_OF_TWO = {
    *((0, 2, number) for number in (2, 15, 17, 23, 27, 194, 208, 222)),
    *((0, 3, 16), (0, 3, 194), (10, 0, 21), (10, 1, 2), (10, 2, 4)),
}
"""
Discipline, category and number of fields that may share a message with the
next one. NCEP does this with the U and V parts of wind, shear, storm motion,
momentum flux, gusts, gravity wave drag, Stokes drift, currents and ice drift.
"""


class _RemoteFile:
    """Read parts of a file, asking the server only for what is not here yet."""

    def __init__(self, url: str, size: int) -> None:
        self.url = url
        self.size = size
        self.chunk = _SMALL
        self._start = 0
        self._data = b""

    def read(self, offset: int, length: int) -> bytes:
        """Return *length* bytes, or fewer at the end of the file."""
        if offset >= self.size:
            return b""
        end = min(offset + length, self.size)
        if offset < self._start or end > self._start + len(self._data):
            last = min(offset + max(length, self.chunk), self.size) - 1
            with _http.open_url(self.url, byte_range=(offset, last)) as response:
                _http.raise_for_status(response, self.url)
                if response.status_code != 206:
                    raise SourceUnavailableError(
                        f"{_http.host_of(self.url)} cannot send parts of a file."
                    )
                self._data = response.content
            self._start = offset
        first = offset - self._start
        return self._data[first : first + length]


class _PackedFile:
    """Read the beginning of a gzipped file, without getting the rest."""

    def __init__(self, url: str) -> None:
        self.url = url
        self._unpacker = zlib.decompressobj(31)
        self._data = b""
        self._next = 0

    def read(self, offset: int, length: int) -> bytes:
        """Return *length* bytes of the unpacked file, or fewer at its end."""
        while len(self._data) < offset + length and not self._unpacker.eof:
            last = self._next + _PACKED - 1
            with _http.open_url(self.url, byte_range=(self._next, last)) as response:
                if response.status_code == 416:
                    break
                _http.raise_for_status(response, self.url)
                if response.status_code != 206:
                    raise SourceUnavailableError(
                        f"{_http.host_of(self.url)} cannot send parts of a file."
                    )
                packed = response.content
            self._next += len(packed)
            try:
                self._data += self._unpacker.decompress(packed)
            except zlib.error as error:
                raise ValueError(f"Damaged file: {error}.") from None
        return self._data[offset : offset + length]


def _read_packed(url: str) -> list[Header]:
    """
    Return the field in a gzipped file.

    Only the first message is read, because what follows it cannot be reached
    without unpacking everything. All gzipped files known have just one.
    """
    file = _PackedFile(url)
    head = file.read(0, 16)
    if len(head) < 16 or head[:4] != b"GRIB" or head[7] != 2:
        raise DataNotFoundError("It is not a GRIB2 file.")
    length = _number(head[8:16])
    return [(0, length, field) for field in _fields(file, 0, length)]


def _number(data: bytes) -> int:
    return int.from_bytes(data, "big")


def message_length(head: bytes) -> int | None:
    """
    Return the length of a GRIB message from its first 16 bytes.

    None means that it is not a GRIB message, or a GRIB1 message of more than
    8 MB, which does not simply give its length.
    """
    if len(head) < 16 or head[:4] != b"GRIB":
        return None
    if head[7] == 2:
        return _number(head[8:16])
    length = _number(head[4:7])
    return None if length & 0x800000 else length


def _fields(
    file: _RemoteFile | _PackedFile, start: int, length: int
) -> Iterator[bytes]:
    """
    Yield each field of a message as a small message of its own.

    It has the real description, sections 1 to 4, but no data: sections 5 to 7
    say that every value is 0. That is all ecCodes needs to name the field.
    """
    damaged = ValueError(f"Damaged GRIB message at byte {start}.")
    if length < 20:  # Not even its beginning and end. With 0, one never gets past it.
        raise damaged
    head = file.read(start, 16)
    parts: dict[int, bytes] = {}
    position, end = start + 16, start + length - 4
    while position < end:
        begin = file.read(position, 5)
        size, number = _number(begin[:4]), begin[4] if len(begin) == 5 else 0
        if not 5 <= size <= end - position or not 1 <= number <= 7:
            raise damaged
        if number <= 4:
            parts[number] = file.read(position, size)
            if len(parts[number]) < size:
                raise damaged  # The file ends here.
        if number == 4:
            if size < 11 or len(parts.get(3, b"")) < 10:
                raise damaged
            yield _without_data(head, parts)
            variable = (head[6], parts[4][9], parts[4][10])
            if variable not in _FIRST_OF_TWO:
                return  # Going on would take one more request for each message.
        position += size


def _without_data(head: bytes, parts: dict[int, bytes]) -> bytes:
    points = parts[3][6:10]
    body = b"".join(parts[n] for n in (1, 2, 3, 4) if n in parts)
    # Simple packing (template 0) with 0 bits for each value.
    body += b"\0\0\0\x15\x05" + points + bytes(12)
    body += b"\0\0\0\x06\x06\xff" + b"\0\0\0\x05\x07" + b"7777"
    return head[:8] + (16 + len(body)).to_bytes(8, "big") + body


class _Progress:
    """Add up what several threads have read."""

    def __init__(
        self,
        url: str,
        size: int,
        parts: int,
        tell: Callable[[int, float], None] | None,
    ) -> None:
        self.large = _LARGE_IF_SLOW if _http.is_slow(url) else _LARGE
        self._size = size
        self._most = MAX_REQUESTS * parts
        self._tell = tell
        self._lock = Lock()
        self._messages = self._bytes = 0

    def add(self, length: int) -> int:
        """Count one message, and return how many bytes to ask for at a time."""
        with self._lock:
            self._messages += 1
            self._bytes += length
            mean = self._bytes / self._messages
            many_at_once = mean < self.large / 2
            requests = self._size / (self.large if many_at_once else mean)
            if self._messages >= 10 and requests > self._most:
                raise DataNotFoundError(
                    f"It has about {self._size / mean:,.0f} large messages."
                )
            if self._tell:
                self._tell(self._messages, self._bytes / self._size)
        return self.large if many_at_once else _SMALL


def _find_message(file: _RemoteFile, offset: int, stop: int) -> int | None:
    """Return where the first message after *offset* starts, if before *stop*."""
    while offset < stop:
        data = file.read(offset, _LARGE)
        for match in re.finditer(rb"GRIB..[\x00-\x0a\xd1\xff]\x02", data, re.DOTALL):
            length = _number(data[match.start() + 8 : match.start() + 16])
            if 100 < length <= file.size - offset - match.start():
                return offset + match.start()
        offset += len(data) - 16  # A start could be cut in two.
        if len(data) < _LARGE:
            break
    return None


def _walk(
    url: str, size: int, start: int, stop: int, progress: _Progress
) -> tuple[list[Header], int]:
    """
    Read the messages that begin from *start* up to *stop*.

    Also return where the last one ends. If *start* is not 0, it need not be the
    beginning of a message.
    """
    file = _RemoteFile(url, size)
    found: list[Header] = []
    messages = 0
    if start:
        first = _find_message(file, start, stop)
        if first is None:
            return [], start
        start = first
    offset = start
    while offset < stop:
        # Some files have a short bulletin heading before each message, and some
        # are filled up with zeros at the end.
        gap = file.read(offset, GAP).find(b"GRIB")
        if gap < 0 and messages:
            break
        if gap < 0:
            raise DataNotFoundError("It does not start with a GRIB message.")
        offset += gap
        head = file.read(offset, 16)
        if len(head) < 16 or head[7] != 2:
            raise DataNotFoundError("It is not a complete GRIB2 file.")
        length = _number(head[8:16])
        found += [(offset, length, field) for field in _fields(file, offset, length)]
        offset += length
        messages += 1
        file.chunk = progress.add(length)
    return found, offset


def read_headers(
    url: str, size: int, *, progress: Callable[[int, float], None] | None = None
) -> list[Header]:
    """
    Return ``(offset, length, header)`` for every field of a remote file.

    Parameters
    ----------
    url, size
        Address and size of the GRIB2 file.
    progress
        Called with the number of messages read and the part of the file done.

    Raises
    ------
    DataNotFoundError
        The file cannot be read this way: too many messages, or not GRIB2.
    """
    if _http.is_packed(url):
        return _read_packed(url)
    parts = 1 if _http.is_slow(url) else min(MAX_PARTS, size // _PART + 1)
    total = _Progress(url, size, parts, progress)
    edges = [size * i // parts for i in range(parts + 1)]
    with ThreadPoolExecutor(parts) as pool:
        pieces = list(
            pool.map(
                lambda edge: _walk(url, size, *edge, total),
                pairwise(edges),
            )
        )

    found, end = pieces[0]
    for (more, more_end), stop in zip(pieces[1:], edges[2:], strict=True):
        if not more:
            continue  # One message fills this whole part.
        if not 0 <= more[0][0] - end <= GAP:
            # What looked like the start of a message was not one.
            more, more_end = _walk_on(url, size, end, stop, total)
        found += more
        end = more_end
    log.debug("Read the headers of %d fields in %s", len(found), url)
    return found


def _walk_on(
    url: str, size: int, start: int, stop: int, progress: _Progress
) -> tuple[list[Header], int]:
    """Read on from a place that is known to be the end of a message."""
    found, end = _walk(url, size, start, stop, progress)
    if found and found[0][0] - start > GAP:
        raise ValueError(f"The file has something else at byte {start}.")
    return found, end
