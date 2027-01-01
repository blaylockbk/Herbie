"""
HerbieModel — the class every Herbie v2 model is built on.

Design principles
-----------------
- **Lazy** — creating an object never uses the network. The first call to
  ``inventory()``, ``download()`` or ``xarray()`` looks for the data;
  ``resolve()`` does so explicitly.
- **Source abstraction** — a model only says *where* its files are, by
  returning ``dict[str, Source]`` from ``_build_sources()``. Checking,
  downloading and caching happen here.
- **Priority** — sources are tried in the order given by ``_build_sources()``
  unless the user passes ``priority``.

A model subclass must define ``MODEL_NAME``, ``MODEL_DESCRIPTION``, ``PARAMS``
and ``_build_sources()``, and should have an ``__init__`` that names its options
so that editors can suggest them. It may define ``MODEL_ORIGIN`` (who makes the
model), ``MODEL_TYPES`` (such as "Global" or "AI"), ``MODEL_WEBSITES`` (links shown in notebooks), ``ZARR_SOURCES``, ``_validate_params()``, and what is known about
its schedule: ``CYCLES``, ``MINUTES``, ``STEPS``, ``FIRST_RUN``, ``LAST_RUN``
and ``REPLACED_BY``. The schedule explains why a file was not found; it never stops
anyone from trying, so an outdated value does no harm.
"""

from __future__ import annotations

import functools
import time
import warnings
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar, Literal, Never, overload
from urllib.parse import urlparse

import polars as pl
from rich import box
from rich.table import Table

from herbie.v2 import _config, _http, _plot
from herbie.v2._console import console
from herbie.v2._errors import DataNotFoundError, SourceUnavailableError
from herbie.v2._inventory import (
    Search,
    check_directory,
    count_extra_fields,
    create_download_groups,
    filter_inventory,
    generate_local_index,
    has_wrong_ranges,
    read_directory,
    read_index,
    read_local_headers,
    search_key,
    show_search,
)
from herbie.v2._scan import (
    choose_fields,
    hints_for,
    report_translations,
    scan_file,
    scan_remote,
)
from herbie.v2._search_map import Translation
from herbie.v2._sources import (
    DirectorySource,
    GribSource,
    LocalSource,
    Source,
    ZarrCatalogEntry,
    safe_name,
)
from herbie.v2._table import (
    Fields,
    Inventory,
    as_search,
    check_table,
    refuse_others,
)
from herbie.v2._times import is_several, parse_date, parse_duration, parse_step
from herbie.v2._typing import DateLike, Option, StepLike

if TYPE_CHECKING:
    from typing import Self

    import xarray as xr
    from rich.panel import Panel

    from herbie.v2._collection import HerbieCollection
    from herbie.v2._contents import Contents
    from herbie.v2.preprocess import GribStep, Preprocess

_NOT_CHECKED = _http.Check("unknown", detail="not checked")


def clock(time: datetime, beside: datetime | None = None) -> str:
    """Write a time with only the parts that say something."""
    date = "" if beside and beside.date() == time.date() else "%Y-%m-%d "
    return f"{time:{date}%H:%M{':%S' if time.second else ''}}"


def spans(steps: Sequence[int]) -> str:
    """Write ``[0, 1, 2, 3, 6, 9]`` as ``0–3, 6–9 every 3``."""
    parts = []
    rest = list(steps)
    while rest:
        gap = rest[1] - rest[0] if len(rest) > 1 else 1
        end = 1
        while end < len(rest) and rest[end] - rest[end - 1] == gap:
            end += 1
        if end == 2 and gap > 1:
            end = 1  # Two values are clearer on their own: "24, 48".
        every = f" every {gap}" if gap > 1 else ""
        parts.append(f"{rest[0]}–{rest[end - 1]}{every}" if end > 1 else f"{rest[0]}")
        rest = rest[end:]
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------


ORIGINS = {
    "DWD": "Deutscher Wetterdienst, the weather service of Germany",
    "ECCC": "Environment and Climate Change Canada",
    "ECMWF": "European Centre for Medium-Range Weather Forecasts",
    "Météo-France": "Météo-France, the weather service of France",
    "Met Office": "Met Office, the weather service of the United Kingdom",
    "NOAA": "National Oceanic and Atmospheric Administration (United States)",
    "US Air Force": "United States Air Force, 557th Weather Wing",
    "US Navy": "United States Navy, Fleet Numerical Meteorology and Oceanography Center",
}
"""Full names of those in ``MODEL_ORIGIN``, which joins several with " + "."""

TYPES = {
    "Global": "For the whole world",
    "Regional": "For a part of the world",
    "Analysis": "What the weather is or was, not a forecast; also a reanalysis",
    "Observations": "Made from measurements, such as those of radars and gauges",
    "AI": "Made by machine learning, or with members that are",
}
"""
What the words in ``MODEL_TYPES`` mean.

A model is global or regional, or has both. Without another word, it is a
forecast of a traditional model.

The VS Code extension has a button for each, in ``vscode/media/models.js``.
"""


class HerbieModel(ABC):
    """
    One model file: a run, a lead time, and the model's own options.

    Give several values for the date, the step or any of the model's own
    options, and you get a ``HerbieCollection`` with one object for every
    combination::

        HRRR("2024-06-15", step=6)                # one file
        HRRR("2024-06-15", step=range(19))        # a collection of 19 files
        GEFS("2024-06-15", step=[0, 6], member=range(5))  # 10 files

    Parameters
    ----------
    date
        Model run. A datetime, or text that starts with the year, such as
        ``"2024-06-15 18:00"``. A time zone is converted to UTC; without one
        the time is taken as UTC.
    step
        Lead time in whole hours, or text such as ``"6h"``, or a timedelta.
        Default: the first one the file is made for, which is nearly always 0.
    product
        Which of the model's files to use; see the model's own help.
    priority
        Source name, or names, to use, in order. Default: the setting in
        ``herbie.toml``, otherwise every source in the model's order.
    save_dir
        Where files are saved. Default: the setting in ``herbie.toml``,
        otherwise ``~/herbie-data``.
    overwrite
        Download again even if the file is already here.
    verbose
        Print progress and notices. Default: the setting in ``herbie.toml``,
        otherwise True.
    **kwargs
        The model's own options, listed in ``PARAMS``.
    """

    # --- Subclasses define these ---
    MODEL_NAME: ClassVar[str] = ""
    MODEL_DESCRIPTION: ClassVar[str] = ""
    MODEL_ORIGIN: ClassVar[str] = ""
    """Who makes the model, in short, such as "NOAA"; see also ``ORIGINS``."""
    MODEL_TYPES: ClassVar[tuple[str, ...]] = ()
    """What kind of model it is, such as ``("Global", "AI")``; see also ``TYPES``."""
    MODEL_WEBSITES: ClassVar[dict[str, str]] = {}
    PARAMS: ClassVar[Mapping[str, Option]] = {}
    """The model's own options, with their defaults and possible values."""

    # --- Subclasses may define these ---
    FIRST_STEP: ClassVar[int] = 0
    """First lead time the model ever has."""
    CYCLES: ClassVar[Sequence[int]] = range(24)
    """Hours of the day (UTC) at which the model runs."""
    MINUTES: ClassVar[Sequence[int]] = (0,)
    """Minutes of these hours at which it runs."""
    STEPS: ClassVar[Sequence[int] | None] = None
    """Lead times it has, if they are always the same; see also ``_steps()``."""
    FIRST_RUN: ClassVar[datetime | None] = None
    """Oldest run that any source has."""
    KEEPS: ClassVar[timedelta | None] = None
    """How long files stay, if all sources delete the older ones."""
    DELAY: ClassVar[timedelta | None] = None
    """How long after a run all its files are there, if that takes months."""
    LAST_RUN: ClassVar[datetime | None] = None
    """Last run, for a model that has ended."""
    REPLACED_BY: ClassVar[str] = ""
    """What to use instead of a model that has ended."""

    @overload
    def __new__(cls, date: DateLike, step: StepLike = ..., **options: Any) -> Self: ...
    @overload
    def __new__(
        cls,
        date: DateLike | Iterable[Any],
        step: StepLike | Iterable[Any] = ...,
        **options: Any,
    ) -> HerbieCollection: ...
    def __new__(cls, *args: Any, **kwargs: Any) -> Any:
        """Return a collection instead if there are several values for anything."""
        given = dict(zip(("date", "step"), args, strict=False))
        # Wrong arguments are left for __init__, which has the right message.
        if len(args) <= 2 and not given.keys() & kwargs.keys():
            given |= kwargs
            if any(is_several(v) for k, v in given.items() if k != "priority"):
                from herbie.v2._collection import HerbieCollection, expand

                # Python skips __init__, because this is not a HerbieModel.
                return HerbieCollection(expand(cls, given))
        return super().__new__(cls)

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: str | None = None,
        priority: str | Sequence[str] | None = None,
        save_dir: Path | str | None = None,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs["product"] = product
        kwargs = {name: value for name, value in kwargs.items() if value is not None}
        self._reject_unknown(kwargs)
        given = set(kwargs)
        general, own = self._settings(kwargs)
        settings = general | own

        self.date = parse_date(date)
        general_step = step is None and "step" in general and "step" not in own
        if step is None:
            step = settings.get("step")
        self.step = self.FIRST_STEP if step is None else parse_step(step)
        if self.step < self.FIRST_STEP:
            warnings.warn(
                f"{self.MODEL_NAME} does not include step={self.step}; "
                f"using step={self.FIRST_STEP}.",
                UserWarning,
                stacklevel=3,
            )
            self.step = self.FIRST_STEP
        self.save_dir = Path(save_dir or settings["save_dir"]).expanduser()
        self.overwrite = bool(settings["overwrite"] if overwrite is None else overwrite)
        self.verbose = bool(settings["verbose"] if verbose is None else verbose)
        self.index_fallback_method = settings["index_fallback_method"]

        self.params = self._resolve_params(kwargs)
        # Options that _build_sources() decides on, such as the resolution of IFS.
        self._automatic = self.PARAMS.keys() - self.params.keys()
        try:
            self._validate_params()
        except ValueError as error:
            for name in sorted(kwargs.keys() - given):
                place = _config.place_of(name, type(self).__name__, self.MODEL_NAME)
                error.add_note(f"{name}={kwargs[name]!r} is a setting: {place}.")
            raise
        if step is None and self.steps:
            self.step = self.steps[0]
        if general_step and self.steps == [0]:
            self.step = 0  # The setting is meant for forecasts.
        if self.step and self.steps == [0]:
            raise ValueError(
                f"{self.MODEL_NAME} is an analysis without lead times, so "
                f"step={self.step} is not possible."
            )

        sources = self._build_sources()
        self.priority = self._check_priority(
            list(sources), priority, settings["priority"]
        )
        self._use_sources(sources)

        # What has been learned so far. Only files that were found are kept, so
        # asking again later can discover data that was published meanwhile.
        self._checks: dict[str, _http.Check] = {}
        self._grib: tuple[str, str] | None = None
        self._index: tuple[str, str] | None = None

    file_time: datetime | None = None
    """The time in the file name, if it differs from ``date`` and is known."""

    def _use_sources(self, sources: Mapping[str, Source]) -> None:
        self._all_sources: dict[str, Source] = dict(sources)
        self.SOURCES: dict[str, Source] = {
            name: self._all_sources[name] for name in self.priority
        }

    @property
    def valid_date(self) -> datetime:
        """The time the forecast is for: the run plus the lead time."""
        return self.date + timedelta(hours=self.step)

    @abstractmethod
    def _build_sources(self) -> Mapping[str, Source]:
        """
        Return ``{source name: Source}``, best source first.

        Sources are copies of the same file, and share one local copy. Files
        that differ, for example in grid, belong in ``PARAMS`` instead.
        """

    # ── Schedule ───────────────────────────────────────────────────────────

    @property
    def cycles(self) -> list[int]:
        """Hours of the day (UTC) at which the model makes this product."""
        return list(self._cycles())

    @property
    def minutes(self) -> list[int]:
        """Minutes of these hours at which the model makes this product."""
        return list(self._minutes())

    @property
    def run_times(self) -> str:
        """When the model runs, in words."""
        minutes = " and ".join(f":{minute:02d}" for minute in self.minutes)
        if len(self.cycles) == 24:
            if self.minutes == [0]:
                return "every hour"
            if self.minutes == [0, 15, 30, 45]:
                return "every 15 minutes"
            return f"every hour at {minutes}"
        if self.minutes == [0]:
            return "at " + ", ".join(f"{hour:02d}" for hour in self.cycles) + " UTC"
        times = [f"{h:02d}:{m:02d}" for h in self.cycles for m in self.minutes]
        return "at " + ", ".join(times) + " UTC"

    @property
    def steps(self) -> list[int] | None:
        """Lead times this run normally has, or None if that is not known."""
        steps = self._steps()
        return None if steps is None else list(steps)

    def _cycles(self) -> Sequence[int]:
        """Override this if the run hours depend on the product."""
        return self.CYCLES

    def _minutes(self) -> Sequence[int]:
        """Override this if the run minutes depend on the product."""
        return self.MINUTES

    def _steps(self) -> Sequence[int] | None:
        """Override this if the lead times depend on the run or the product."""
        return self.STEPS

    def _reasons(self) -> list[str]:
        """Say why this file may not exist, judging by the schedule."""
        name, run, steps = self.MODEL_NAME, self.date, self.steps
        now = datetime.now(UTC).replace(tzinfo=None)
        reasons = []
        if run > now:
            reasons.append(f"The run {run:%Y-%m-%d %H:%M} UTC is in the future.")
        if run.hour not in self.cycles or run.minute not in self.minutes:
            reasons.append(f"{name} runs {self.run_times}, not at {run:%H:%M}.")
        if steps is not None and self.step not in steps:
            reasons.append(
                f"This {name} run normally has steps {spans(steps)}, not {self.step}."
            )
        if self.FIRST_RUN and run < self.FIRST_RUN:
            reasons.append(f"The {name} archive starts on {self.FIRST_RUN:%Y-%m-%d}.")
        if self.KEEPS and run < now - self.KEEPS:
            reasons.append(f"Only the last {self.KEEPS.days} days of {name} are kept.")
        hosts = {_http.host_of(source.url) for source in self.SOURCES.values()}
        only_nomads = hosts == {"nomads.ncep.noaa.gov"}
        # NOMADS has nothing left of a model that ended, not even its older runs.
        if self.LAST_RUN and (run > self.LAST_RUN or only_nomads):
            instead = f" Use {self.REPLACED_BY} instead." if self.REPLACED_BY else ""
            reasons.append(f"{name} ended on {self.LAST_RUN:%Y-%m-%d}.{instead}")
        if only_nomads and now - run > timedelta(days=2):
            reasons.append("NOMADS only keeps the last few days.")
        return reasons

    @classmethod
    def latest(
        cls,
        step: StepLike = None,
        *,
        look_back: str | timedelta = "2 days",
        **options: Any,
    ) -> Self:
        """
        Return the newest run that is available.

        Parameters
        ----------
        step
            Lead time the run must have. With ``step=48``, a run that is still
            being published and has only reached hour 20 is passed over.
        look_back
            How far back to search.
        **options
            Passed to the model, for example ``product=`` or ``priority=``.

        Examples
        --------
        >>> H = HRRR.latest()
        >>> H = GFS.latest(step=24, product="pgrb2.0p50")
        """
        several = {"step": step} | options
        if any(is_several(v) for k, v in several.items() if k != "priority"):
            name = cls.__name__
            raise TypeError(
                "latest() looks for one file. Find the run by its last file, then "
                f"ask for all of them: {name}({name}.latest(step=18).date, "
                "step=range(19))"
            )
        now = datetime.now(UTC).replace(tzinfo=None)
        hour = now.replace(minute=0, second=0, microsecond=0)
        oldest = now - parse_duration(look_back)
        hours = (now - oldest) // timedelta(hours=1) + 1
        runs = (
            hour - timedelta(hours=back) + timedelta(minutes=minute)
            for back in range(hours + 1)
            for minute in sorted(cls.MINUTES, reverse=True)
        )
        unsure: list[str] = []
        for run in runs:
            if not oldest <= run <= now:
                continue
            model = cls(run, step, **options)
            wrong_time = run.hour not in model.cycles or run.minute not in model.minutes
            wrong_step = model.steps is not None and model.step not in model.steps
            if wrong_time or wrong_step:
                continue
            if model:
                if unsure:
                    warnings.warn(
                        "A newer run may exist, but some servers could not be "
                        f"checked: {'; '.join(unsure[:3])}",
                        UserWarning,
                        stacklevel=2,
                    )
                return model
            unsure += [c.detail for c in model._checks.values() if c.exists is None]
        message = f"No {cls.MODEL_NAME} run was found in the last {look_back}."
        if unsure:
            raise SourceUnavailableError(
                f"{message} Some servers could not be checked: {'; '.join(unsure[:3])}"
            )
        if cls.LAST_RUN or cls.REPLACED_BY:
            message += " The model has ended."
        if cls.REPLACED_BY:
            message += f" Use {cls.REPLACED_BY} instead."
        raise DataNotFoundError(message)

    def wait(
        self, timeout: str | timedelta = "1 hour", *, every: str | timedelta = "1 min"
    ) -> Self:
        """
        Wait until the file is published, and return this object.

        Parameters
        ----------
        timeout
            Give up after this long and raise ``TimeoutError``.
        every
            Time between two looks. Please do not look much more often than
            once a minute.

        Examples
        --------
        >>> ds = HRRR("2026-12-24 12:00", step=6).wait().xarray(":TMP:2 m")
        """
        seconds = parse_duration(every).total_seconds()
        if seconds <= 0:
            raise ValueError(f"every={every!r} must be longer than zero.")
        end = time.monotonic() + parse_duration(timeout).total_seconds()
        while True:
            # The index appears a little after the file it describes.
            # A file on this computer is read without one.
            grib = self._find_grib()
            if grib and (
                not any(self._index_candidates())
                or not _http.is_remote(grib[1])
                or self._find_index()
            ):
                return self
            if time.monotonic() + seconds > end:
                reasons = " ".join(self._reasons())
                raise TimeoutError(
                    f"{self!r} was not published within {timeout}. {reasons}".strip()
                )
            if self.verbose:
                console.print(f"[dim]Waiting for {self!r}…[/dim]")
            time.sleep(seconds)

    # ── Options ────────────────────────────────────────────────────────────

    def _reject_unknown(self, kwargs: dict[str, Any]) -> None:
        unknown = [name for name in kwargs if name not in self.PARAMS]
        if not unknown:
            return
        common = ["step", "priority", "save_dir", "overwrite", "verbose"]
        known = [*self.PARAMS, *common]
        raise TypeError(
            f"{type(self).__name__} has no option {unknown[0]!r}."
            f"{_config.did_you_mean(unknown[0], known)} "
            f"Options: {', '.join(known)}."
        )

    def _settings(self, kwargs: dict[str, Any]) -> tuple[dict, dict]:
        """
        Return the settings for all models and those for this one.

        Settings for the model's options are added to *kwargs*.
        """
        _config.report_problems()
        names = type(self).__name__, self.MODEL_NAME
        general, own = _config.settings_for(*names)
        for name, value in (general | own).items():
            if name in kwargs or name in _config.SETTINGS:
                continue
            option = self.PARAMS.get(name)
            if option is None:
                known = [*self.PARAMS, *_config.SETTINGS]
                hint = _config.did_you_mean(name, known)
                problem = f"{self.MODEL_NAME} has no such option.{hint}"
            else:
                valid = option.get("valid")
                value = option.get("aliases", {}).get(value, value)
                if valid is None or value in valid:
                    kwargs[name] = value
                    continue
                problem = f"It must be one of {list(valid)}."
            # What is written for all models is only used where it fits.
            if name in own:
                warnings.warn(
                    f"Ignoring {name} = {own[name]!r} of "
                    f"{_config.place_of(name, *names)}: {problem}",
                    UserWarning,
                    stacklevel=3,
                )
        return general, own

    def _resolve_params(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        """Fill in defaults, replace aliases and check every value."""
        resolved: dict[str, Any] = {}
        for name, cfg in self.PARAMS.items():
            value = kwargs.get(name)
            if value is None:
                value = cfg.get("default")
            if value is None:
                continue
            aliases = cfg.get("aliases", {})
            value = aliases.get(value, value)
            valid = cfg.get("valid")
            if valid is not None and value not in valid:
                raise ValueError(
                    f"Invalid {name}={value!r} for {self.MODEL_NAME}. "
                    f"Must be one of {list(valid)}"
                    + (f" or aliases {list(aliases)}" if aliases else "")
                )
            resolved[name] = value
        return resolved

    def _validate_params(self) -> None:
        """Check combinations of options. Models override this."""

    def _check_priority(
        self,
        available: list[str],
        priority: str | Sequence[str] | None,
        setting: str | Sequence[str] | None,
    ) -> list[str]:
        """Return the names of the sources to use, in order."""
        if priority is None:
            # The setting applies to every model, and not all of them are on
            # every server, so names that do not apply are skipped.
            setting = [setting] if isinstance(setting, str) else setting or []
            return [name for name in setting if name in available] or available
        names = [priority] if isinstance(priority, str) else list(priority)
        unknown = [name for name in names if name not in available]
        if unknown or not names:
            raise ValueError(
                f"Unknown source in priority={priority!r} for {self.MODEL_NAME}. "
                f"Available: {available}"
            )
        return names

    # ── Zarr catalog interface ─────────────────────────────────────────────

    ZARR_SOURCES: ClassVar[Mapping[tuple[str, str], ZarrCatalogEntry]] = {}
    """
    Model-level Zarr catalog.  Override in subclasses as::

        ZARR_SOURCES = {
            ("dynamical", "forecast"): ZarrCatalogEntry(...),
            ("dynamical", "analysis"): ZarrCatalogEntry(...),
        }

    Keys are ``(source, product)`` tuples.  ``source`` identifies the
    provider (e.g. ``'dynamical'``); ``product`` selects a specific dataset
    from that provider (e.g. ``'analysis'``, ``'forecast'``).
    """

    @classmethod
    def from_zarr(
        cls,
        source: str,
        product: str = "forecast",
        **open_kwargs,
    ) -> xr.Dataset:
        """
        Open a cloud Zarr dataset directly, without date/step construction.

        Unlike the normal ``HRRR(date, step)`` constructor, this classmethod
        returns the full multi-date (or variable-scoped) Dataset in one call.
        Slice to a specific time/variable with ``.sel()`` afterwards.

        Parameters
        ----------
        source
            Provider name (e.g. ``'dynamical'``, ``'mesowest'``).
            See ``HRRR.list_zarr_sources()`` for all available options.
        product
            Dataset name within the provider (e.g. ``'forecast'``,
            ``'analysis'``).  Defaults to ``'forecast'`` where it exists.
        **open_kwargs
            Passed through to ``xr.open_zarr`` *or* to ``store_factory``
            for sources that need extra arguments (e.g. ``date=``,
            ``variable=``, ``level=`` for the MesoWest hrrrzarr store).

        Returns
        -------
        xr.Dataset

        Examples
        --------
        >>> ds = HRRR.from_zarr('dynamical', 'forecast')
        >>> ds['temperature_2m'].sel(
        ...     init_time='2025-01-01T00',
        ...     lead_time='6h',
        ... ).plot()

        >>> ds = HRRR.from_zarr('dynamical', 'analysis')
        >>> ds['temperature_2m'].sel(time='2025-01-01T06').plot()

        >>> ds = HRRR.from_zarr(
        ...     'mesowest', 'analysis',
        ...     date='2021-01-01 00:00', variable='TMP', level='surface',
        ... )
        """
        catalog = cls.ZARR_SOURCES
        entry = catalog.get((source, product))
        if entry is None:
            available = sorted(catalog.keys())
            raise ValueError(
                f"{cls.__name__}.from_zarr: no entry for "
                f"source={source!r}, product={product!r}.\n"
                f"Available (source, product) pairs: {available}\n"
                f"Call {cls.__name__}.list_zarr_sources() for details."
            )

        from herbie.v2._xarray import open_zarr_catalog

        console.print(f"[dim]Opening zarr → [bold]{entry.description}[/bold][/dim]")

        return open_zarr_catalog(entry, **open_kwargs)

    @classmethod
    def list_zarr_sources(cls) -> None:
        """
        Print a table of all available Zarr datasets for this model.

        The first two columns are the arguments for :meth:`from_zarr`.
        """
        catalog = cls.ZARR_SOURCES
        if not catalog:
            console.print(
                f"[yellow]{cls.__name__} has no Zarr sources defined.[/yellow]"
            )
            return

        t = Table(
            box=box.SIMPLE_HEAD,
            title=f"[bold]{cls.__name__} Zarr Sources[/bold]",
            title_justify="left",
        )
        t.add_column("source", style="bold cyan")
        t.add_column("product", style="cyan")
        t.add_column("Description", overflow="fold", max_width=60)
        t.add_column("URL", style="dim", overflow="fold", max_width=55)

        for (src, prod), entry in sorted(catalog.items()):
            t.add_row(
                src,
                prod,
                entry.description,
                f"[link={entry.url}]{entry.url}[/link]",
            )

        console.print(t)

    # ── Local files ────────────────────────────────────────────────────────

    @property
    def local_path(self) -> Path:
        """
        Where the full file is saved.

        The folders are those of the model's main source, so ``rclone sync``
        of that bucket gives the same layout. It does not depend on
        ``priority``.

        A file that the model has on this computer (``LocalSource``) is not
        copied here; see :attr:`grib` for its place. Only what is made from it is
        saved in this folder.
        """
        sources = list(self._all_sources.values())
        remote = [s for s in sources if not isinstance(s, LocalSource)]
        main = remote[0] if remote else sources[0]
        if isinstance(main, LocalSource):
            name = main.path.as_posix().replace(":", "").strip("/")
        else:
            # Windows does not allow a colon, which a few archives have in their names.
            name = safe_name(urlparse(main.url).path.replace(":", "-"))
        # Compressed files are unpacked while they are downloaded.
        path = self.save_dir / name.removesuffix(".gz")
        if isinstance(main, DirectorySource):
            # The source is a folder of one-field files, joined into one file.
            path /= (
                f"{self.MODEL_NAME}.{self.date:%Y%m%d%H}.f{self.step:03d}{main.suffix}"
            )
        return path

    def _addresses(self) -> list[str]:
        """Return where the files are, or raise an error if there are none."""
        if self._find_grib() is None:
            raise self._not_found("GRIB file", list(self._checks))
        return [str(self.grib)]

    def _saved_files(self) -> list[tuple[Path, str]]:
        """Return the files on this computer, and what each of them has."""
        full = self.local_path
        found = [(full, "whole file")] if full.is_file() else []
        if full.parent.is_dir():
            for path in sorted(full.parent.glob(f"{full.name}__*")):
                if path.suffix in (".idx", ".index", ".part"):
                    continue
                _, first, *more = path.name.removeprefix(full.name).split("__")
                subset = first.startswith("subset-")
                what = "selected fields" if subset else "whole file"
                if more or not subset:
                    what += ", preprocessed"
                found.append((path, what))
        return found

    def _subset_path(
        self, search: Search | None, steps: Sequence[GribStep] = ()
    ) -> Path:
        """
        Where a subset is saved.

        The name is that of the full file, with a code for the search and the steps of
        ``preprocess`` after it.
        """
        full = self.local_path
        code = "" if search is None else f"__subset-{search_key(search)}"
        if steps:
            from herbie.v2.preprocess import suffix

            code += suffix(steps)
        return full.with_name(full.name + code)

    def _has_subset(self, path: Path) -> bool:
        """
        Return True if a subset that was saved before can be used again.

        The output of one's own model changes if the model is run again, so a file on
        this computer must not be newer than its subset.
        """
        if not path.is_file():
            return False
        source = self._local_source()
        return source is None or source.stat().st_mtime <= path.stat().st_mtime

    # ── Looking for files ──────────────────────────────────────────────────

    def _locate(self) -> None:
        """
        Find out the name of the file, if the date is not enough to know it.

        It is called before anything is looked up, so it must do nothing once the
        name is known. See ``_listing.py`` for the models that need it.
        """

    @property
    def _is_located(self) -> bool:
        """False if the addresses are a guess until the servers are asked."""
        return True

    @property
    def _has_index(self) -> bool:
        """False if no source publishes an index, so nothing can be listed."""
        return any(
            isinstance(source, DirectorySource)
            or (isinstance(source, GribSource) and bool(source.index_urls))
            for source in self.SOURCES.values()
        )

    def _known(self, url: str) -> _http.Check:
        """Return what is known about a URL, without asking."""
        return self._checks.get(url, _NOT_CHECKED)

    def _check(self, url: str) -> bool:
        """Ask the server about a URL and remember the answer."""
        folders = {
            source.url: source
            for source in self.SOURCES.values()
            if isinstance(source, DirectorySource)
        }
        # A folder can exist before, or without, the files that belong in it.
        self._checks[url] = (
            check_directory(folders[url]) if url in folders else _http.check(url)
        )
        return self._checks[url].exists is True

    def _grib_size(self) -> int | None:
        """Return the size of the file that the inventory is about, if known."""
        location = str(self._index_df["source"][0])
        if not _http.is_remote(location):
            path = Path(location)
            return path.stat().st_size if path.is_file() else None
        if _http.is_packed(location):
            return None
        if self._known(location).size is None:
            answer = _http.check(location)
            if answer.size is None:
                return None
            self._checks[location] = answer
        return self._known(location).size

    def _find_grib(self) -> tuple[str, str] | None:
        """Return ``(source, url or path)`` of the first file that exists."""
        self._locate()
        if self._grib is None:
            if self.local_path.is_file() and not self.overwrite:
                self._grib = ("local", str(self.local_path))
            else:
                for name, source in self.SOURCES.items():
                    if self._known(source.url).exists or self._check(source.url):
                        self._grib = (name, source.url)
                        break
        return self._grib

    def _local_source(self) -> Path | None:
        """
        Return the file that the model has on this computer, if it is used.

        It is not used if a server comes before it in the order of the sources, or
        if the file was already found somewhere else.
        """
        if self._has_local_file() or (self.grib and _http.is_remote(self.grib)):
            return None
        for source in self.SOURCES.values():
            if not isinstance(source, LocalSource):
                return None
            if source.path.is_file():
                return source.path
        return None

    def _local_indexes(self) -> Iterator[Path]:
        """Yield the indexes that are next to the saved file."""
        path = self.local_path
        for candidate in (
            path.with_name(path.name + ".idx"),
            path.with_name(path.name + ".index"),
            path.with_suffix(".index"),
        ):
            if candidate.is_file():
                yield candidate

    def _local_index(self) -> Path | None:
        if not self._has_local_file():
            return None
        return next(self._local_indexes(), None)

    def _index_candidates(self) -> Iterator[tuple[str, str, str]]:
        """
        Yield ``(source, index URL, GRIB URL)``, the active source first.

        A file that the model has on this computer only has its own index. Its
        fields can be read from the file, so there is no need to ask a server.
        """
        local = self._local_source()
        active = self.grib_source
        for name in sorted(self.SOURCES, key=lambda name: name != active):
            source = self.SOURCES[name]
            if isinstance(source, GribSource) and (
                local is None or source.url == str(local)
            ):
                for url in source.index_urls:
                    yield name, url, source.url

    def _find_index(self) -> tuple[str, str] | None:
        """Return ``(source, url or path)`` of the first index that exists."""
        self._locate()
        if self._index is None:
            if local := self._local_index():
                self._index = ("local", str(local))
            else:
                for name, url, _ in self._index_candidates():
                    if self._check(url):
                        self._index = (name, url)
                        break
        return self._index

    def _forget(self) -> None:
        """Forget what was found, for example after a download."""
        self._grib = self._index = None
        self.__dict__.pop("_index_df", None)

    def _not_found(self, what: str, urls: list[str]) -> Exception:
        """Return the right error after looking everywhere without success."""
        unsure = [
            f"  {self._known(u).detail}" for u in urls if self._known(u).exists is None
        ]
        reasons = " ".join(self._reasons())
        if unsure:
            return SourceUnavailableError(
                f"No {what} found for {self!r}, but some servers could not be "
                "checked, so it may exist:\n" + "\n".join([*unsure, reasons]).rstrip()
            )
        looked = [
            f"{name} ({source.url})" if isinstance(source, LocalSource) else name
            for name, source in self.SOURCES.items()
        ]
        return DataNotFoundError(
            f"No {what} found for {self!r}. Looked at: {', '.join(looked)}. "
            + (reasons or "It may not be available yet, or no longer.")
        )

    @property
    def grib_source(self) -> str | None:
        """Name of the source where the GRIB file was found, or None."""
        return self._grib[0] if self._grib else None

    @property
    def grib(self) -> str | None:
        """URL or local path of the GRIB file, or None."""
        return self._grib[1] if self._grib else None

    @property
    def file_source(self) -> str | None:
        """
        Name of the source where the file was found, or None.

        It works for every model; ``grib_source`` is the same.
        """
        return self.grib_source

    @property
    def file(self) -> str | None:
        """
        URL or local path of the file, or None.

        It works for every model; ``grib`` is the same.
        """
        return self.grib

    @property
    def idx_source(self) -> str | None:
        """Name of the source where the index was found, or None."""
        return self._index[0] if self._index else None

    @property
    def idx(self) -> str | None:
        """URL or local path of the index, or None."""
        return self._index[1] if self._index else None

    def resolve(self, *sources: str) -> Self:
        """
        Check which sources have the file, and return this object.

        Parameters
        ----------
        *sources
            ``resolve()``
                Stop at the first source that has it, as ``inventory()`` and
                ``download()`` do by themselves.
            ``resolve('all')``
                Check every source at the same time.
            ``resolve('aws', 'google')``
                Check only these, in this order, and use the first that has
                the file from now on.

        Examples
        --------
        >>> HRRR("2025-01-01").resolve("all").status()
        >>> H.resolve("nomads")  # switch to another source
        """
        self._locate()
        if not sources:
            self._find_grib()
            self._find_index()
            return self

        names = list(self.SOURCES) if sources == ("all",) else list(sources)
        unknown = [name for name in names if name not in self.SOURCES]
        if unknown:
            raise ValueError(
                f"Unknown source(s): {unknown}. Available: {list(self.SOURCES)}"
            )

        before, inventory = self._index, self.__dict__.get("_index_df")
        self._forget()
        chosen = {name: self.SOURCES[name] for name in names}
        urls = [source.url for source in chosen.values()]
        for source in chosen.values():
            if isinstance(source, GribSource):
                urls += source.index_urls
        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(self._check, urls))

        for name, source in chosen.items():
            if self._grib is None and self._known(source.url).exists:
                self._grib = (name, source.url)
        for name, url, _ in self._index_candidates():
            if self._index is None and name in chosen and self._known(url).exists:
                self._index = (name, url)
        if inventory is not None and before is not None and self._index == before:
            self.__dict__["_index_df"] = inventory  # No need to read it again.
        return self

    def __bool__(self) -> bool:
        """Return True if the GRIB file exists, here or on a server."""
        return self._find_grib() is not None

    # ── Inventory ──────────────────────────────────────────────────────────

    @functools.cached_property
    def _index_df(self) -> pl.DataFrame:
        """The full inventory, read once."""
        self._locate()
        folders = [s for s in self.SOURCES.values() if isinstance(s, DirectorySource)]
        if folders:
            return self._read_folders(folders)

        if local := self._local_index():
            self._index = ("local", str(local))
            return read_index(local, str(self.local_path))

        df = self._read_published_index()
        if df is not None:
            return df
        if self._has_local_file():
            made = generate_local_index(self.local_path, self.index_fallback_method)
            if self.verbose:
                console.print(f"[dim]No usable index is published; made {made.name}")
            self._index = ("generated", str(made))
            return read_index(made, str(self.local_path))
        return self._read_without_index()

    def _read_published_index(self) -> pl.DataFrame | None:
        """Return the first index that a server has, or None."""
        path = self.local_path if self._has_local_file() else self._local_source()
        local_grib = str(path) if path else None
        for name, url, grib_url in self._index_candidates():
            # Asking for the index itself saves two requests per file compared
            # with first checking that the GRIB file and the index exist.
            try:
                df = read_index(url, local_grib or grib_url)
            except DataNotFoundError as error:
                self._checks[url] = _http.Check("missing", detail=str(error))
                continue
            except SourceUnavailableError as error:
                self._checks[url] = _http.Check("unknown", detail=str(error))
                continue
            except (ValueError, TypeError, pl.exceptions.PolarsError) as error:
                # An empty file, as it is still being written, or a page that says
                # something else. Another source may have a good one.
                self._checks[url] = _http.Check("missing", detail=f"No index: {error}")
                continue
            self._checks[url] = _http.Check("found")
            if has_wrong_ranges(df):
                if local_grib:
                    return None  # An index made from the file itself is better.
                warnings.warn(
                    f"The index published for {self!r} does not fit its file, "
                    "so single fields cannot be downloaded. Get the whole file "
                    "with H.download(); a new index is then made from it.",
                    UserWarning,
                    stacklevel=5,
                )
            self._index = (name, url)
            return df
        return None

    def _read_without_index(self) -> pl.DataFrame:
        """
        Find the fields in the remote file itself, or say why that is impossible.

        The index of a new file appears later than the file, and some files never
        have one.
        """
        problem = ""
        if grib := self._find_grib():
            try:
                df = self._read_headers(grib[1])
            except (OSError, RuntimeError, ValueError) as error:
                problem = f" Its fields could not be listed: {error}"
            except ImportError as error:
                problem = f" {error}"
            else:
                self._index = ("headers", grib[1])
                return df

        if grib and not _http.is_remote(grib[1]):
            raise DataNotFoundError(f"{grib[1]} could not be used.{problem}")
        if not self._has_index and grib:
            raise DataNotFoundError(
                f"No index is published for {self.MODEL_NAME} files.{problem} "
                "Download the whole file with H.download(); an index is then made "
                "from it."
            )
        if not self._has_index:
            raise self._not_found("GRIB file", [s.url for s in self.SOURCES.values()])
        error = self._not_found(
            "index", [url for _, url, _ in self._index_candidates()]
        )
        if grib:
            error.add_note(
                f"The file exists without an index.{problem} Download it with "
                "H.download(); an index is then made from the local file."
            )
        raise error

    def _read_headers(self, url: str) -> pl.DataFrame:
        """List the fields of a file without an index, and remember them."""
        if not _http.is_remote(url):
            return read_local_headers(
                Path(url), save_to=self._scan_path, overwrite=self.overwrite
            )
        return scan_remote(
            url,
            self._known(url),
            text=f"No index is published; reading the headers in {self!r}",
            verbose=self.verbose,
            save_to=self._scan_path,
            overwrite=self.overwrite,
        )

    @property
    def _scan_path(self) -> Path:
        """Where the fields of a file without an index are remembered."""
        return self.local_path.with_name(f"{self.local_path.name}.scan.index")

    def _has_local_file(self) -> bool:
        return self.local_path.is_file() and not self.overwrite

    def _read_folders(self, folders: list[DirectorySource]) -> pl.DataFrame:
        for folder in folders:
            try:
                df = read_directory(folder)
            except DataNotFoundError as error:
                self._checks[folder.url] = _http.Check("missing", detail=str(error))
            except SourceUnavailableError as error:
                self._checks[folder.url] = _http.Check("unknown", detail=str(error))
            else:
                if not df.is_empty():
                    self._checks[folder.url] = _http.Check("found")
                    return df
        raise self._not_found("files", [folder.url for folder in folders])

    def inventory(
        self,
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        translate: bool = True,
    ) -> Inventory:
        """
        Return the fields in the file as a Polars DataFrame.

        It can do everything that Polars can. Besides, the fields that are left
        in it can be used directly::

            few = H.inventory().filter(pl.col("level") == "500 mb")
            few.download()  # or few.write_grib(path), few.xarray(), few.contents()

        Parameters
        ----------
        search
            Which fields to return; all of them if left out.

            ``str``
                Regular expression matched against the description of each
                field, as in Herbie v1::

                    "TMP:2 m above ground"
                    ":500 mb:"
                    ":[UV]GRD:10 m"

            ``pl.Expr``
                Polars filter on the columns::

                    pl.col("variable") == "TMP"

            ``list``
                Several of either kind; a field must match all of them::

                    ["TMP|RH", pl.col("level").str.ends_with("mb")]

            ``pl.DataFrame``
                Rows of an inventory of this file, chosen in any way you like.
        unique_fields
            Has no effect on one file. With several products, as in
            ``HRRR(date, product=["sfc", "prs"])``, it leaves out fields that are
            the same in the file of another product.
        translate
            If a search string matches nothing, try it with the names used by
            the other centre, so ``"TMP:2 m above ground"`` also works for
            ECMWF and ``":2t:"`` for NOAA models. A notice says when this
            happens. Polars filters are never translated.
        """
        found = choose_fields(
            self._index_df,
            self._as_search(search),
            translate=translate,
            name=self.MODEL_NAME,
            verbose=self.verbose,
        )
        return Inventory(found, files=self)

    def _as_search(self, search: Fields | None) -> Search | None:
        """Return a search for the same fields if *search* is a table."""
        if not isinstance(search, pl.DataFrame):
            return search
        check_table(search)
        self._locate()
        refuse_others(search, [self])
        return as_search(search, self)

    def scan(
        self, search: Search | None = None, *, translate: bool = True
    ) -> pl.DataFrame:
        """
        List the fields by reading the GRIB file itself, even if it has an index.

        Use it to see what is really in a file, or to check its index. Only the
        beginning of each field is read, so nothing is downloaded, but it takes
        longer than :meth:`inventory`: usually some seconds, and a few minutes
        for thousands of fields. If the whole file is saved on your computer,
        that one is read.

        The file is read again each time. :meth:`inventory`, :meth:`download` and
        :meth:`xarray` still use the index if there is one.

        Parameters
        ----------
        search, translate
            Same as for :meth:`inventory`.

        Returns
        -------
        polars.DataFrame
            One row for each field. ``param`` and ``levtype`` are the names of
            ecCodes; ``variable`` and ``level`` are written as in the index files
            of NOAA.

        See Also
        --------
        herbie.v2.scan : The same for any file, by its path or address.

        Examples
        --------
        >>> H.scan()
        >>> H.resolve("nomads").scan()  # the copy on another server
        >>> # Fields that are missing in the index
        >>> H.scan().join(H.inventory(), on="start_byte", how="anti")
        """
        grib = self._find_grib()
        if grib is None:
            raise self._not_found("GRIB file", [s.url for s in self.SOURCES.values()])
        if isinstance(self.SOURCES.get(grib[0]), DirectorySource):
            raise DataNotFoundError(
                f"{self.MODEL_NAME} has a folder with a file for each field, and no "
                "single file to scan. H.inventory() lists the files."
            )
        df = scan_file(
            grib[1],
            self._known(grib[1]),
            name=repr(self),
            verbose=self.verbose,
            save_to=None if self._has_index else self._scan_path,
        )
        return choose_fields(
            df,
            search,
            translate=translate,
            name=self.MODEL_NAME,
            verbose=self.verbose,
        )

    def contents(
        self,
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        translate: bool = True,
    ) -> Contents:
        """
        List the variables in the file, with readable names, levels and sizes.

        It reads only the small index file. Once that is done, the notebook
        view of this object shows the contents as well.

        Parameters
        ----------
        search, unique_fields, translate
            Same as for :meth:`inventory`.

        Examples
        --------
        >>> H.contents()
        >>> H.contents(":500 mb:")
        >>> H.contents().to_polars()
        """
        from herbie.v2._contents import Contents

        found = self.inventory(search, translate=translate)
        location = str(self._index_df["source"][0])
        size = self._known(location).size
        if not _http.is_remote(location) and Path(location).is_file():
            size = Path(location).stat().st_size
        return Contents(found, repr(self), file_size=size)

    def _report(
        self, translations: list[Translation], *, verbose: bool | None = None
    ) -> None:
        """Tell the user which other names were used for a search."""
        report_translations(
            translations,
            name=self.MODEL_NAME,
            verbose=self.verbose if verbose is None else verbose,
            stacklevel=4,
        )

    # ── Download ───────────────────────────────────────────────────────────

    def _no_fields(self, search: Fields | None) -> DataNotFoundError:
        """Return the error for a search that matches nothing."""
        search = self._as_search(search)
        hints = hints_for(self._index_df, search)
        return DataNotFoundError(
            f"No fields matched {show_search(search)} in {self!r}. "
            + "".join(f"{hint}. " for hint in hints)
            + "Use H.inventory() to see what is available."
        )

    def download(
        self,
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        preprocess: GribStep | Sequence[GribStep] | None = None,
        source: str | None = None,
        max_workers: int = 5,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        translate: bool = True,
        **unknown: Never,
    ) -> Path:
        """
        Download the file, or only the fields that match *search*.

        It is saved in ``save_dir``, and used again the next time. To choose the
        name of the file, see :meth:`write_grib`.

        Parameters
        ----------
        search
            Same as for :meth:`inventory`.
        unique_fields
            Has no effect on one file; see :meth:`inventory`.
        preprocess
            Change the file before it is saved, for example with
            ``region((-114, -109, 37, 42))`` to keep only this box. See
            :mod:`herbie.v2.preprocess`. The name of the file says what was done, and
            what was only downloaded for this is not kept.
        source
            Download from this source, for example ``'aws'``.
        max_workers
            Maximum simultaneous requests.
        overwrite, verbose
            Override the settings of this object.
        translate
            Same as for :meth:`inventory`.

        Returns
        -------
        Path
            The local file.
        """
        from herbie.v2._collection import refuse_unknown
        from herbie.v2._contents import plural
        from herbie.v2._download import change_file, download_file, download_groups
        from herbie.v2.preprocess import run_steps, split

        refuse_unknown(unknown)
        steps, _ = split(preprocess, "download")
        change = functools.partial(run_steps, steps) if steps else None
        if overwrite is None:
            overwrite = self.overwrite
        if verbose is None:
            verbose = self.verbose
        if source is not None and source not in self.SOURCES:
            raise ValueError(
                f"Source {source!r} not found. Available: {list(self.SOURCES)}"
            )

        self._locate()
        search = self._as_search(search)
        dest = self._subset_path(search, steps)
        if self._has_subset(dest) and not overwrite:
            if verbose:
                console.print(f"[dim]Already exists → {dest}[/dim]")
            return dest
        unchanged = self._subset_path(search)
        if change and self._has_subset(unchanged) and not overwrite:
            return change_file(unchanged, dest, change, verbose=verbose)

        one_file = not any(
            isinstance(s, DirectorySource) for s in self.SOURCES.values()
        )
        if search is None and one_file:
            name, url = self._grib_to_download(source)
            if not _http.is_remote(url):
                if change:
                    return change_file(Path(url), dest, change, verbose=verbose)
                if verbose:
                    console.print(f"[dim]It is on this computer → {url}[/dim]")
                return Path(url)
            if verbose:
                console.print(
                    f"[bold]Downloading[/bold] {self.MODEL_NAME} from {name} "
                    f"→ [yellow]{dest.name}[/yellow]"
                )
            inventory = None if overwrite else self.__dict__.get("_index_df")
            download_file(
                url, dest, max_workers=max_workers, verbose=verbose, change=change
            )
            if change:
                return dest  # The whole file is still only on the server.
            for old in self._local_indexes():
                old.unlink(missing_ok=True)  # It is of the file that was here before.
            self._forget()
            if inventory is not None and not has_wrong_ranges(inventory):
                # It is the same file, so the byte ranges are still right.
                here = inventory.with_columns(pl.lit(str(dest)).alias("source"))
                self.__dict__["_index_df"] = here
            return dest

        df, translations = filter_inventory(self._index_df, search, translate=translate)
        self._report(translations, verbose=verbose)
        if df.is_empty():
            raise self._no_fields(search)
        if source is not None and one_file:
            df = df.with_columns(pl.lit(self.SOURCES[source].url).alias("source"))

        groups = create_download_groups(df)
        if verbose:
            remote = _http.is_remote(df["source"][0])
            console.print(
                f"[bold]{'Downloading' if remote else 'Copying'}[/bold] "
                f"{plural(df.height, 'field')} of "
                f"{self.MODEL_NAME} in {plural(groups.height, 'range')} "
                f"from {self._describe(df['source'][0])} "
                f"→ [yellow]{dest.name}[/yellow]"
            )
            if extra := count_extra_fields(self._index_df, df):
                console.print(
                    f"[dim]{extra} more fields come along, because they are packed "
                    "in the same GRIB messages.[/dim]"
                )
        return download_groups(
            groups, dest, max_workers=max_workers, verbose=verbose, change=change
        )

    @overload
    def write_grib(
        self,
        path: Path | str,
        search: Fields | None = ...,
        *,
        unique_fields: bool = ...,
        preprocess: GribStep | Sequence[GribStep] | None = ...,
        partition_by: None = ...,
        max_workers: int = ...,
        overwrite: bool | None = ...,
        verbose: bool | None = ...,
        translate: bool = ...,
    ) -> Path: ...
    @overload
    def write_grib(
        self,
        path: Path | str,
        search: Fields | None = ...,
        *,
        unique_fields: bool = ...,
        preprocess: GribStep | Sequence[GribStep] | None = ...,
        partition_by: str | Sequence[str],
        max_workers: int = ...,
        overwrite: bool | None = ...,
        verbose: bool | None = ...,
        translate: bool = ...,
    ) -> list[Path]: ...
    def write_grib(
        self,
        path: Path | str,
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        preprocess: GribStep | Sequence[GribStep] | None = None,
        partition_by: str | Sequence[str] | None = None,
        max_workers: int = 5,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        translate: bool = True,
    ) -> Path | list[Path]:
        """
        Write the fields that match *search* to a new GRIB file.

        You do not have to call :meth:`download` first: only the fields that are
        needed are downloaded, and those that are already here are used again.

        Parameters
        ----------
        path
            The file to write. An existing file is only replaced with
            ``overwrite=True``.
        search
            Same as for :meth:`inventory`.
        unique_fields
            Has no effect on one file; see :meth:`inventory`.
        preprocess
            Same as for :meth:`download`. The file gets the name that you gave it.
        partition_by
            Write one file for each value of these inventory columns, such as
            ``"variable"`` or ``["variable", "level"]``. The value is added to
            the name: ``"sfc.grib2"`` with ``partition_by="variable"`` makes
            ``sfc__variable-TMP.grib2``, ``sfc__variable-RH.grib2`` and so on.
        max_workers
            Maximum simultaneous requests.
        overwrite, verbose
            Override the settings of this object.
        translate
            Same as for :meth:`inventory`.

        Returns
        -------
        Path or list[Path]
            The new file, or a list of them with ``partition_by``.

        Examples
        --------
        >>> H.write_grib("wind.grib2", ":[UV]GRD:10 m")
        >>> H.write_grib("sfc.grib2", ":2 m above", partition_by="variable")
        >>> H.write_grib("utah.grib2", ":TMP:", preprocess=region((-114, -109, 37, 42)))
        """
        from herbie.v2._collection import HerbieCollection

        return HerbieCollection([self]).write_grib(
            path,
            search,
            unique_fields=unique_fields,
            preprocess=preprocess,
            partition_by=partition_by,
            errors="raise",
            translate=translate,
            max_workers=max_workers,
            overwrite=overwrite,
            verbose=verbose,
        )

    def _grib_to_download(self, source: str | None) -> tuple[str, str]:
        """Return ``(source, URL or path)`` of the file to download."""
        if source is not None:
            url = self.SOURCES[source].url
            if not _http.is_remote(url) and not self._check(url):
                raise self._not_found("GRIB file", [url])
            return source, url
        # A local copy is only still here if the caller wants to replace it.
        if self.grib_source == "local":
            self._grib = None
        for name, item in self.SOURCES.items():
            if self._grib is None and (
                self._known(item.url).exists or self._check(item.url)
            ):
                self._grib = (name, item.url)
        if self._grib is None:
            raise self._not_found("GRIB file", [s.url for s in self.SOURCES.values()])
        return self._grib

    def _describe(self, location: str) -> str:
        """Return the source name for a URL or path, or 'local'."""
        for name, source in self.SOURCES.items():
            if location.startswith(source.url):
                return name
        return _http.host_of(location) if _http.is_remote(location) else "local"

    # ── xarray ─────────────────────────────────────────────────────────────

    @overload
    def xarray(
        self,
        search: Fields | None = ...,
        *,
        unique_fields: bool = ...,
        preprocess: Preprocess | None = ...,
        write_to: Path | str | bool | None = ...,
        partition_by: None = ...,
        engine: Literal["cfgrib", "gribberish"] = ...,
        backend_kwargs: dict[str, Any] | None = ...,
        remove_file: bool = ...,
        overwrite: bool | None = ...,
        translate: bool = ...,
        **download_kwargs: Any,
    ) -> xr.Dataset | xr.DataTree: ...
    @overload
    def xarray(
        self,
        search: Fields | None = ...,
        *,
        unique_fields: bool = ...,
        preprocess: Preprocess | None = ...,
        write_to: Path | str | bool | None = ...,
        partition_by: str | Sequence[str],
        engine: Literal["cfgrib", "gribberish"] = ...,
        backend_kwargs: dict[str, Any] | None = ...,
        remove_file: bool = ...,
        overwrite: bool | None = ...,
        translate: bool = ...,
        **download_kwargs: Any,
    ) -> list[xr.Dataset | xr.DataTree]: ...
    def xarray(
        self,
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        preprocess: Preprocess | None = None,
        write_to: Path | str | bool | None = None,
        partition_by: str | Sequence[str] | None = None,
        engine: Literal["cfgrib", "gribberish"] = "cfgrib",
        backend_kwargs: dict[str, Any] | None = None,
        remove_file: bool = True,
        overwrite: bool | None = None,
        translate: bool = True,
        remove_grib: bool | None = None,
        **download_kwargs: Any,
    ) -> xr.Dataset | xr.DataTree | list[xr.Dataset | xr.DataTree]:
        """
        Open the data with xarray, downloading it first if needed.

        Parameters
        ----------
        search
            Same as for :meth:`inventory`.
        unique_fields
            Has no effect on one file; see :meth:`inventory`.
        preprocess
            Change the data before it is loaded into memory: a step for the GRIB file,
            as for :meth:`download`, a function that takes a Dataset and returns one,
            such as ``lambda ds: ds.sel(latitude=slice(50, 30))``, or a list of both.
            If the result is a DataTree, the function is called for each node. See
            :mod:`herbie.v2.preprocess`.
        write_to
            Keep the GRIB file here. An existing file is only replaced with
            ``overwrite=True``.
        partition_by
            Same as for :meth:`write_grib`. The result is a list, with one item
            for each file.
        engine
            ``'cfgrib'`` returns a Dataset, or a DataTree if the fields do not
            fit in one. ``'gribberish'`` always returns a DataTree and needs
            ``pip install 'herbie-data[gribberish]'``.
        backend_kwargs
            Passed to the engine.
        remove_file
            Delete the subset file once it is in memory. Full files, and files
            that were already here, are always kept. The old name, ``remove_grib``,
            still works.
        overwrite
            Download again even if the file is already here. Default: as for
            this object.
        translate
            Same as for :meth:`inventory`.
        **download_kwargs
            Passed to :meth:`download`.
        """
        from herbie.v2 import _xarray
        from herbie.v2.preprocess import apply, split

        _xarray.check_engine(engine)
        steps, functions = split(preprocess, "xarray")
        if remove_grib is not None:
            remove_file = remove_grib
        if overwrite is None:
            overwrite = self.overwrite
        if write_to or partition_by is not None:
            from herbie.v2._collection import HerbieCollection

            if download_kwargs.pop("source", None) is not None:
                raise ValueError(
                    "Use priority= instead of source= with write_to= or partition_by=."
                )
            return HerbieCollection([self]).xarray(
                search,
                preprocess=preprocess,
                write_to=write_to,
                partition_by=partition_by,
                engine=engine,
                backend_kwargs=backend_kwargs,
                remove_file=remove_file,
                errors="raise",
                overwrite=overwrite,
                translate=translate,
                **{"verbose": self.verbose} | download_kwargs,
            )

        self._locate()
        search = self._as_search(search)
        local = self._subset_path(search, steps)
        existed = self._has_subset(local)
        if overwrite or not existed:
            # A whole file can be somewhere else on this computer.
            local = self.download(
                search,
                preprocess=steps,
                overwrite=overwrite,
                translate=translate,
                **download_kwargs,
            )
        ds = _xarray.load_xarray(local, engine=engine, backend_kwargs=backend_kwargs)
        ds = apply(functions, ds)

        if remove_file and search is not None and not existed:
            ds = ds.load()
            ds.close()
            local.unlink()
        return ds

    # ── Plots ──────────────────────────────────────────────────────────────

    plot = _plot.plot

    # ── Display ────────────────────────────────────────────────────────────

    def status(self) -> None:
        """
        Print sources and local files.

        It shows what is known so far and never uses the network; call
        ``H.resolve('all').status()`` to check every source first.
        """
        from herbie.v2._display import print_status

        print_status(self)

    def __repr__(self) -> str:
        """Return a short description of the object."""
        params = "".join(f", {k}={v!r}" for k, v in self.params.items())
        source = f", source={self.grib_source!r}" if self.grib_source else ""
        file = ""
        if self.file_time not in (None, self.date):
            file = f", file={clock(self.file_time, self.date)}"
        return (
            f"{self.MODEL_NAME}({clock(self.date)} UTC, "
            f"F{self.step:02d}{params}{file}{source})"
        )

    def __rich__(self) -> Panel:
        """Return the short Rich view."""
        from herbie.v2._display import rich_panel

        return rich_panel(self)

    def _repr_html_(self) -> str:
        from herbie.v2._html import model_html

        return model_html(self)
