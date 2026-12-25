"""
FastHerbie — many runs and lead times at once, and build-your-own GRIB files.

FastHerbie makes one model object per date and lead time, then treats them as
a single collection:

1. **Inventory** — all index files are read at the same time and joined into
   one DataFrame. Each row knows its file and its byte range.
2. **Filter** — with a search string, Polars expressions, or both.
3. **Download** — the byte ranges are fetched in parallel, across all files,
   and joined into one GRIB file. GRIB messages stand on their own, so the
   result is a normal file for wgrib2, cfgrib and others.
4. **Partition** — or into one file per variable, run, lead time, or any other
   column of the inventory.

Examples
--------
>>> from datetime import datetime
>>> import polars as pl
>>> from herbie.v2 import HRRR, FastHerbie
>>> FH = FastHerbie(
...     pl.datetime_range(
...         datetime(2024, 6, 1), datetime(2024, 6, 1, 23), "1h", eager=True
...     ),
...     model=HRRR,
...     step=[0, 1, 3, 6],
...     product="sfc",
...     label="june_storm",
... )
>>> FH.inventory("TMP:2 m above ground")
>>> FH.download("TMP:2 m above ground")
>>> FH.download("TMP|RH", partition_by=["variable", "model_init_time"])
>>> FH.xarray("TMP:2 m above ground")
"""

from __future__ import annotations

import hashlib
import re
import warnings
from collections.abc import Iterable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date as Date
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import polars as pl
from rich.progress import track

from herbie.v2._base import HerbieModel
from herbie.v2._console import console
from herbie.v2._contents import Contents, example_search, format_size, plural
from herbie.v2._errors import DataNotFoundError, HerbieError
from herbie.v2._inventory import (
    Search,
    create_download_groups,
    filter_inventory,
    generate_local_index,
    search_key,
    show_search,
)
from herbie.v2._typing import DateLike, StepLike

if TYPE_CHECKING:
    import xarray as xr
    from rich.panel import Panel


OnError = Literal["warn", "raise"]


@dataclass(frozen=True)
class _Selection:
    """What the last search found, for display."""

    text: str
    example: str | None


class FastHerbie:
    """
    A collection of model files, one for each date and lead time.

    Parameters
    ----------
    dates
        Model runs; ``pl.datetime_range(..., eager=True)`` works well. A single
        date is fine.
    model
        A model class such as ``HRRR`` or ``GFS`` (not an object).
    step
        One lead time or several. Every date is combined with every step.
    label
        A name to start output file names with. A short code that depends on
        the search and the source files is always added, so that different
        requests never share a file.
    index_fallback_method
        How to make an index for each file written: ``"auto"`` (wgrib2 if
        installed, otherwise ecCodes), ``"wgrib2"`` or ``"eccodes"``.
    **kwargs
        Passed to the model: ``product``, ``priority``, ``save_dir``...

    Attributes
    ----------
    objects : list[HerbieModel]
        The model objects.
    """

    def __init__(
        self,
        dates: Iterable[Any] | DateLike,
        *,
        model: type[HerbieModel],
        step: Iterable[Any] | StepLike = None,
        label: str | None = None,
        index_fallback_method: Literal["auto", "wgrib2", "eccodes"] = "auto",
        **kwargs: Any,
    ) -> None:
        if not (isinstance(model, type) and issubclass(model, HerbieModel)):
            raise TypeError(
                "model must be a model class such as HRRR, not an object: "
                f"got {model!r}."
            )
        self.model_cls = model
        self.label = label
        self.index_fallback_method = index_fallback_method

        runs = _as_list(dates)
        steps = _as_list(step)
        self.objects: list[HerbieModel] = [
            model(run, lead, **kwargs) for run in runs for lead in steps
        ]
        if not self.objects:
            raise ValueError("FastHerbie needs at least one date and one step.")
        self._selection: _Selection | None = None

    def __len__(self) -> int:
        """Return the number of model files."""
        return len(self.objects)

    def __iter__(self) -> Iterator[HerbieModel]:
        """Go through the model objects."""
        return iter(self.objects)

    def __repr__(self) -> str:
        """Return a short description."""
        label = f", label={self.label!r}" if self.label else ""
        return f"FastHerbie({self.model_cls.MODEL_NAME}, {len(self)} files{label})"

    # ── Display ────────────────────────────────────────────────────────────

    def status(self) -> None:
        """Print which files were found so far, without using the network."""
        from herbie.v2._display import collection_panel

        console.print(collection_panel(self))

    def __rich__(self) -> Panel:
        """Return the short Rich view."""
        from herbie.v2._display import collection_panel

        return collection_panel(self, grid=False)

    def _repr_html_(self) -> str:
        from herbie.v2._html import collection_html

        return collection_html(self)

    # ── Inventory ──────────────────────────────────────────────────────────

    def inventory(
        self,
        search: Search | None = None,
        *,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 20,
        verbose: bool = True,
    ) -> pl.DataFrame:
        """
        Read all index files in parallel and return them as one DataFrame.

        Besides the columns of a single inventory it has ``model_init_time``
        and ``step``. Rows are in the order of the dates and steps.

        Parameters
        ----------
        search
            Same as for a single model object: a search string, a Polars
            expression, or a list of them. Expressions can also use the columns
            ``model_init_time`` and ``step``.
        errors
            What to do if a file cannot be read. ``"warn"`` leaves it out and
            always says so; ``"raise"`` stops.
        translate
            Same as for a single model object.
        max_workers
            Maximum simultaneous requests.
        verbose
            Show a progress bar.
        """
        notices: dict[str, None] = {}

        def read(model: HerbieModel) -> pl.DataFrame | HerbieError:
            try:
                df = model._index_df
            except HerbieError as error:
                return error
            found, translations = filter_inventory(
                df,
                search,
                translate=translate,
                extra={
                    "model_init_time": pl.lit(model.date, pl.Datetime("us")),
                    "step": pl.lit(model.step, pl.Int32),
                },
            )
            for item in translations:
                # Said once below instead of once for every file.
                notices.update(dict.fromkeys(item.notes))
            return found

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            results = list(
                track(
                    pool.map(read, self.objects),
                    description=f"[cyan]Reading {self.model_cls.MODEL_NAME} indexes",
                    total=len(self),
                    console=console,
                    transient=True,
                    disable=not verbose,
                )
            )

        for note in notices:
            warnings.warn(
                f"{self.model_cls.MODEL_NAME}: {note}.", UserWarning, stacklevel=2
            )

        frames: list[pl.DataFrame] = []
        failed: list[tuple[HerbieModel, HerbieError]] = []
        empty: list[HerbieModel] = []
        for model, result in zip(self.objects, results, strict=True):
            if isinstance(result, HerbieError):
                failed.append((model, result))
            elif result.is_empty():
                empty.append(model)
            else:
                frames.append(result)

        if failed:
            text = _summary(
                f"{len(failed)} of {len(self)} files could not be read",
                [f"{model!r}: {str(e).splitlines()[0]}" for model, e in failed],
            )
            if errors == "raise":
                raise type(failed[0][1])(text) from failed[0][1]
            warnings.warn(text, UserWarning, stacklevel=2)
        # A search for some runs or steps leaves files out on purpose.
        if empty and frames and not _chooses_files(search):
            warnings.warn(
                _summary(
                    f"{len(empty)} of {len(self)} files have no field that matches "
                    f"{show_search(search)}",
                    [repr(model) for model in empty],
                ),
                UserWarning,
                stacklevel=2,
            )
        df = pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()
        self._selection = self._describe(df, search)
        return df

    @staticmethod
    def _describe(df: pl.DataFrame, search: Search | None) -> _Selection | None:
        if df.is_empty():
            return None
        sizes = df.unique(["source", "start_byte"]).select(
            pl.col("end_byte") - pl.col("start_byte") + 1
        )
        what = f"search {search!r}" if isinstance(search, str) else "selection"
        text = (
            f"Last {what if search is not None else 'inventory'}: "
            f"{plural(df.height, 'field')} in {plural(df['source'].n_unique(), 'file')}"
        )
        if size := int(sizes.to_series().sum()):
            text += f", {format_size(size)}"
        example = search if isinstance(search, str) else example_search(df)
        return _Selection(text, example)

    def contents(
        self,
        search: Search | None = None,
        *,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 20,
        verbose: bool = True,
    ) -> Contents:
        """
        List the variables in all files together, with levels and sizes.

        Same as :meth:`HerbieModel.contents`, with the parameters of
        :meth:`inventory`.
        """
        df = self.inventory(
            search,
            errors=errors,
            translate=translate,
            max_workers=max_workers,
            verbose=verbose,
        )
        return Contents(df, repr(self))

    # ── Download ───────────────────────────────────────────────────────────

    def download(
        self,
        search: Search | None = None,
        *,
        dest: Path | str | None = None,
        dest_dir: Path | str | None = None,
        partition_by: str | Sequence[str] | None = None,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 10,
        inventory_workers: int = 20,
        overwrite: bool = False,
        verbose: bool = True,
    ) -> Path | list[Path]:
        """
        Download matching fields from every file into one or more GRIB files.

        Parameters
        ----------
        search
            Same as for :meth:`inventory`. None downloads everything, which can
            be very large.
        dest
            Output file. Not possible together with ``partition_by``.
        dest_dir
            Folder for output files. Default: the ``save_dir`` of the model.
        partition_by
            Column, or columns, of the inventory. Each combination of values
            gets its own file. Useful ones are ``"variable"``, ``"level"``,
            ``"model_init_time"`` and ``"step"``.
        errors, translate
            Same as for :meth:`inventory`.
        max_workers, inventory_workers
            Maximum simultaneous requests for data and for index files.
        overwrite
            Download again files that are already here.
        verbose
            Show progress.

        Returns
        -------
        Path or list[Path]
            A list if ``partition_by`` is given.
        """
        written = self._download(
            search,
            dest=dest,
            dest_dir=dest_dir,
            partition_by=partition_by,
            errors=errors,
            translate=translate,
            max_workers=max_workers,
            inventory_workers=inventory_workers,
            overwrite=overwrite,
            verbose=verbose,
        )
        paths = [path for path, _ in written]
        return paths[0] if partition_by is None else paths

    def _download(
        self,
        search: Search | None,
        *,
        dest: Path | str | None,
        dest_dir: Path | str | None,
        partition_by: str | Sequence[str] | None,
        errors: OnError,
        translate: bool,
        max_workers: int,
        inventory_workers: int,
        overwrite: bool,
        verbose: bool,
    ) -> list[tuple[Path, bool]]:
        """Return ``(path, True if this call made the file)`` for each output."""
        from herbie.v2._download import download_groups

        if dest is not None and partition_by is not None:
            raise ValueError("Use dest_dir, not dest, together with partition_by.")

        df = self.inventory(
            search,
            errors=errors,
            translate=translate,
            max_workers=inventory_workers,
            verbose=verbose,
        )
        if df.is_empty():
            raise DataNotFoundError(
                f"No fields matched {show_search(search)} in {len(self)} "
                f"{self.model_cls.MODEL_NAME} files. Use .inventory() without a "
                "search to see what is available."
            )

        folder = Path(dest_dir or self.objects[0].save_dir).expanduser()
        stem = self._stem(df, search)
        outputs: list[tuple[Path, pl.DataFrame]]
        if partition_by is None:
            path = Path(dest).expanduser() if dest else folder / f"{stem}.grib2"
            outputs = [(path, df)]
        else:
            columns = (
                [partition_by] if isinstance(partition_by, str) else list(partition_by)
            )
            missing = [c for c in columns if c not in df.columns]
            if missing:
                raise ValueError(
                    f"No column {missing} in the inventory. Available: {df.columns}"
                )
            outputs = [
                (folder / self._partition_filename(stem, part.row(0), columns), rows)
                for rows in df.partition_by(columns, maintain_order=True)
                for part in [rows.select(columns)]
            ]
            names = [path for path, _ in outputs]
            if len(set(names)) < len(names):
                raise ValueError(
                    f"Values of {columns} are too similar to make file names from."
                )

        written: list[tuple[Path, bool]] = []
        for path, rows in outputs:
            if path.is_file() and not overwrite:
                if verbose:
                    console.print(f"[dim]Already exists → {path}[/dim]")
                written.append((path, False))
                continue
            groups = create_download_groups(rows)
            if verbose:
                console.print(
                    f"[bold]Downloading[/bold] {plural(rows.height, 'field')} from "
                    f"{plural(rows['source'].n_unique(), 'file')} "
                    f"in {plural(groups.height, 'range')} "
                    f"→ [yellow]{path.name}[/yellow]"
                )
            download_groups(groups, path, max_workers=max_workers, verbose=verbose)
            self._add_index(path, verbose=verbose)
            written.append((path, True))
        return written

    def _add_index(self, path: Path, *, verbose: bool) -> None:
        """Write an index next to a new file. The file is fine without one."""
        try:
            generate_local_index(path, self.index_fallback_method, overwrite=True)
        except (ImportError, OSError, RuntimeError) as error:
            if verbose:
                console.print(f"[dim]No index was made for {path.name}: {error}[/dim]")

    # ── xarray ─────────────────────────────────────────────────────────────

    def xarray(
        self,
        search: Search | None = None,
        *,
        engine: Literal["cfgrib", "gribberish"] = "cfgrib",
        backend_kwargs: dict[str, Any] | None = None,
        dest: Path | str | None = None,
        dest_dir: Path | str | None = None,
        partition_by: str | Sequence[str] | None = None,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 10,
        inventory_workers: int = 20,
        overwrite: bool = False,
        remove_grib: bool = True,
        verbose: bool = True,
    ) -> xr.Dataset | xr.DataTree | list[xr.Dataset | xr.DataTree]:
        """
        Download matching fields and open them with xarray.

        Parameters
        ----------
        engine, backend_kwargs
            Same as for a single model object.
        remove_grib
            Delete files made by this call once they are in memory. Files that
            were already here, and files placed with ``dest`` or ``dest_dir``,
            are always kept.
        search, dest, dest_dir, partition_by, errors, translate, max_workers, \
inventory_workers, overwrite, verbose
            Same as for :meth:`download`.

        Returns
        -------
        Dataset, DataTree, or a list of them
            A list, with one item per file, if ``partition_by`` is given.
        """
        from herbie.v2 import _xarray

        written = self._download(
            search,
            dest=dest,
            dest_dir=dest_dir,
            partition_by=partition_by,
            errors=errors,
            translate=translate,
            max_workers=max_workers,
            inventory_workers=inventory_workers,
            overwrite=overwrite,
            verbose=verbose,
        )
        keep = not remove_grib or dest is not None or dest_dir is not None

        opened = []
        for path, created in written:
            ds = _xarray.load_xarray(path, engine=engine, backend_kwargs=backend_kwargs)
            if created and not keep:
                ds = ds.load()
                ds.close()
                for file in (path, *(path.with_name(path.name + s) for s in _INDEXES)):
                    file.unlink(missing_ok=True)
            opened.append(ds)
        return opened[0] if partition_by is None else opened

    # ── File names ─────────────────────────────────────────────────────────

    def _stem(self, df: pl.DataFrame, search: Search | None) -> str:
        """Return a file name that is unique to the search and the source files."""
        sources = "|".join(df["source"].unique().sort())
        key = ("" if search is None else search_key(search)) + "|" + sources
        code = hashlib.blake2b(key.encode(), digest_size=6).hexdigest()
        start = self.label or f"{self.model_cls.MODEL_NAME}__bulk_n{len(self)}"
        return f"{start}__{code}"

    @staticmethod
    def _partition_filename(stem: str, values: Sequence, columns: Sequence[str]) -> str:
        """Return a name such as ``storm__a1b2__variable=TMP__step=6.grib2``."""
        parts = [
            f"{column}={_name_part(value)}"
            for column, value in zip(columns, values, strict=True)
        ]
        return "__".join([stem, *parts]) + ".grib2"


_INDEXES = (".idx", ".index")


def _name_part(value: object) -> str:
    """Return a value as text that is safe in a file name on every system."""
    if value is None:
        return "none"
    if isinstance(value, datetime):
        return f"{value:%Y%m%dT%H%MZ}"
    if isinstance(value, timedelta):
        return f"{value / timedelta(hours=1):g}h"
    text = str(value).replace(">", "gt").replace("<", "lt")
    return re.sub(r"[^\w.+=-]+", "_", text).strip("_")


def _as_list(value: Any) -> list[Any]:
    """Return several values as a list, and a single one as a list of one."""
    if isinstance(value, (str, Date)) or not isinstance(value, Iterable):
        return [value]
    return list(value)


def _chooses_files(search: Search | None) -> bool:
    """Return True if an expression in *search* is about the run or the step."""
    items = [search] if isinstance(search, (str, pl.Expr)) else search or []
    return any(
        not {"model_init_time", "step"}.isdisjoint(item.meta.root_names())
        for item in items
        if isinstance(item, pl.Expr)
    )


def _summary(title: str, lines: list[str], limit: int = 5) -> str:
    """Return a title followed by the first few lines."""
    shown = [f"  {line}" for line in lines[:limit]]
    if len(lines) > limit:
        shown.append(f"  … and {len(lines) - limit} more")
    return "\n".join([f"{title}:", *shown])
