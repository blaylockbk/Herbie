"""Exceptions raised by Herbie v2.

They tell apart the two situations a user reacts to differently: the data is
not there (wait, or change the request) and the server could not be asked
(try again, or use another source).
"""

from __future__ import annotations


class HerbieError(Exception):
    """Base class for every error raised by Herbie v2."""


class DataNotFoundError(HerbieError, ValueError):
    """Every source was checked and none has the requested data."""


class SourceUnavailableError(HerbieError, RuntimeError):
    """A server did not give a usable answer, so the data may still exist."""


class DownloadError(HerbieError, RuntimeError):
    """Data was found but could not be downloaded correctly."""
