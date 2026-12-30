"""Types shared by the model templates."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date as Date
from datetime import timedelta
from pathlib import Path
from typing import Any, Protocol, TypedDict


class _NumpyScalar(Protocol):
    """A numpy value such as ``datetime64``, without importing numpy."""

    def astype(self, dtype: Any, /) -> Any: ...


DateLike = str | Date | _NumpyScalar
StepLike = int | str | timedelta | _NumpyScalar | None


class Common(TypedDict, total=False):
    """Arguments that every model takes."""

    priority: str | Sequence[str] | None
    """Source name, or names, to use, in order."""
    save_dir: Path | str | None
    """Where files are saved."""
    overwrite: bool | None
    """Download again even if the file is already here."""
    verbose: bool | None
    """Print progress and notices."""


class Option(TypedDict, total=False):
    """How a model describes one of its options in ``PARAMS``."""

    default: Any
    """Used when the option is not given. None: the model decides."""
    valid: Sequence[Any]
    """Every possible value. Leave out if anything is possible."""
    aliases: Mapping[Any, Any]
    """Other spellings, and the value each one stands for."""
    descriptions: Mapping[Any, str]
    """A short explanation of each value. Without ``valid``: the known ones."""
    help: str
    """What the option is for, and when it applies."""
