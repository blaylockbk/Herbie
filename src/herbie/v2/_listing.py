"""
Products whose file names cannot be worked out from the date alone.

A radar scan begins at any second, and a forecast is issued when it is ready. The
exact time is part of the file name, so the server has to be asked which files it
has. This is done the first time the file is needed, never before.
"""

from __future__ import annotations

import html
import re
import warnings
from abc import abstractmethod
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import urlencode

from herbie.v2 import _http
from herbie.v2._base import HerbieModel
from herbie.v2._errors import DataNotFoundError, HerbieError, SourceUnavailableError
from herbie.v2._times import parse_duration

if TYPE_CHECKING:
    from typing import Self

    from herbie.v2._typing import StepLike

Listing = Mapping[str, int | None]
"""File names, with the size in bytes if the server tells it."""


def list_bucket(
    address: str, prefix: str, *, after: str = "", limit: int = 1000
) -> dict[str, int]:
    """
    List files in a public Amazon S3 bucket, in alphabetical order.

    Parameters
    ----------
    address
        Address of the bucket.
    prefix
        What the names, with their folders, start with.
    after
        Only return names that come after this one.
    limit
        Return at most this many, up to 1000.
    """
    query = {"list-type": 2, "prefix": prefix, "max-keys": limit}
    if after:
        query["start-after"] = after
    text = _http.get_text(f"{address}/?{urlencode(query)}")
    found = re.findall(r"<Key>(.*?)</Key>.*?<Size>(\d+)</Size>", text, re.DOTALL)
    return {html.unescape(name): int(size) for name, size in found}


def list_all(address: str, prefix: str) -> dict[str, int]:
    """List every file in a public S3 bucket whose name starts with *prefix*."""
    files: dict[str, int] = {}
    while True:
        more = list_bucket(address, prefix, after=next(reversed(files), ""))
        files |= more
        if len(more) < 1000:
            return files


def list_page(address: str) -> dict[str, None]:
    """List the files on a web page that shows a folder."""
    names = re.findall(r'href="([^"?/]+)"', _http.get_text(address))
    return dict.fromkeys(html.unescape(name) for name in names)


class ListedModel(HerbieModel):
    """
    A model whose file is found by listing the files around a time.

    A subclass defines ``_name_pattern()``, ``_list()`` and ``_choose()``, and in
    ``_build_sources()`` uses ``self.file_name`` once it is known.
    """

    TIME_FORMAT: ClassVar[str] = "%Y%m%d-%H%M%S"
    """How the time is written in the file names."""

    file_name: str | None = None
    """Name of the file on the server, once it is known."""

    @property
    def _is_located(self) -> bool:
        return self.file_name is not None

    @abstractmethod
    def _name_pattern(self) -> str:
        """Return a regular expression for the names; its group is the time."""

    @abstractmethod
    def _list(self, source: str, span: timedelta | None = None) -> Listing:
        """
        Return the names of files at a source.

        Parameters
        ----------
        source
            Name of the source.
        span
            How long before ``self.date`` to begin. None: as needed to choose the
            file for ``self.date``.
        """

    @abstractmethod
    def _choose(self, times: Mapping[str, datetime]) -> str | None:
        """Return the name of the file for ``self.date``, or None."""

    def _times(self, names: Iterable[str]) -> dict[str, datetime]:
        """Return the time of each file that belongs to this product."""
        found = {name: re.fullmatch(self._name_pattern(), name) for name in names}
        return {
            name: datetime.strptime(match[1], self.TIME_FORMAT)
            for name, match in found.items()
            if match
        }

    def _use(self, source: str | None, name: str, size: int | None = None) -> None:
        """Use this file from now on."""
        self.file_name = name
        self.file_time = self._times([name])[name]
        self._use_sources(self._build_sources())
        if source is not None:
            self._checks[self.SOURCES[source].url] = _http.Check("found", size, True)

    def _local_names(self) -> list[str]:
        """Return the names of files that were downloaded before."""
        folder = self.local_path.parent
        if self.overwrite or not folder.is_dir():
            return []
        return [path.name for path in folder.iterdir()]

    def _is_surely_right(self, time: datetime) -> bool:
        """Return True if no file on a server can be a better choice."""
        return False

    def _locate(self) -> None:
        if self._is_located:
            return
        here = self._times(self._local_names())
        saved = self._choose(here)
        if saved and self._is_surely_right(here[saved]):
            self._use(None, saved)
            return

        offline = True
        for source in self.SOURCES:
            try:
                files = self._list(source)
            except DataNotFoundError:
                offline = False
                continue
            except SourceUnavailableError:
                continue
            offline = False
            if name := self._choose(self._times(files)):
                self._use(source, name, files[name])
                return
        if saved and offline:
            warnings.warn(
                f"No server could be asked, so {saved} is used, which was downloaded "
                "before. A better one may exist.",
                UserWarning,
                stacklevel=3,
            )
            self._use(None, saved)

    @classmethod
    def latest(
        cls,
        step: StepLike = None,
        *,
        look_back: str | timedelta = "2 days",
        **options: Any,
    ) -> Self:
        """
        Return the newest file that is available.

        Parameters
        ----------
        step
            Not used; every file has one time, or all lead times.
        look_back
            How far back to search.
        **options
            Passed to the model, for example ``product=`` or ``priority=``.
        """
        span = parse_duration(look_back)
        now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
        model = cls(now, step, **options)
        problem: HerbieError | None = None
        for source in model.SOURCES:
            try:
                times: dict[str, datetime] = {}
                # A bucket lists its oldest files first, and only 1000 of them.
                for part in (timedelta(hours=1), timedelta(days=1), span):
                    if not times and (part < span or part == span):
                        files = model._list(source, part)
                        times = {
                            name: time
                            for name, time in model._times(files).items()
                            if now - span <= time <= now
                        }
            except HerbieError as error:
                problem = error
                continue
            if times:
                name = max(times, key=lambda name: times[name])
                found = cls(times[name], step, **options)
                found._use(source, name, files[name])
                found._find_grib()
                return found
        message = f"No {cls.MODEL_NAME} file was found in the last {look_back}."
        if isinstance(problem, SourceUnavailableError):
            raise SourceUnavailableError(f"{message} {problem}")
        raise DataNotFoundError(message)
