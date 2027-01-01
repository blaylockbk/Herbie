"""
Several files of one model, treated as one.

A model that is given several values makes a :class:`HerbieCollection`, with one
object for each combination of date, lead time and other options:

1. **Inventory** — all index files are read at the same time and joined into
   one DataFrame. Each row knows its file and its byte range.
2. **Filter** — with a search string, Polars expressions, or both.
3. **Download** — many files at a time, each to its own file. Or the byte
   ranges are joined into one GRIB file: GRIB messages stand on their own, so
   the result is a normal file for wgrib2, cfgrib and others.
4. **Partition** — or into one file per variable, run, lead time, or any other
   column of the inventory.

Examples
--------
>>> from herbie.v2 import HRRR
>>> H = HRRR(["2024-06-01", "2024-06-02"], step=[0, 1, 3, 6])
>>> H.inventory("TMP:2 m above ground")
>>> H.download("TMP:2 m above ground")
>>> H.write_grib("june.grib2", "TMP:2 m above ground")
>>> H.write_grib("june.grib2", "TMP|RH", partition_by=["variable", "date"])
>>> H.xarray("TMP:2 m above ground")
"""

from __future__ import annotations

import functools
import hashlib
import itertools
import re
import warnings
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Never, TypeVar, overload

import polars as pl
from rich.progress import track

from herbie.v2 import _http, _plot
from herbie.v2._base import HerbieModel
from herbie.v2._console import console
from herbie.v2._contents import Contents, example_search, format_size, plural
from herbie.v2._errors import DataNotFoundError, HerbieError
from herbie.v2._headers import message_length
from herbie.v2._inventory import (
    Search,
    create_download_groups,
    filter_inventory,
    generate_local_index,
    search_key,
    show_search,
)
from herbie.v2._table import (
    Fields,
    Inventory,
    as_search,
    check_table,
    is_about,
    refuse_others,
)
from herbie.v2._times import is_several
from herbie.v2._unique import find_repeats

if TYPE_CHECKING:
    from typing import Self

    import xarray as xr
    from rich.panel import Panel

    from herbie.v2.preprocess import Function, GribStep, Preprocess


OnError = Literal["warn", "raise"]
Engine = Literal["cfgrib", "gribberish"]
T = TypeVar("T")


@dataclass(frozen=True)
class _Selection:
    """What the last search found, for display."""

    text: str
    example: str | None


@dataclass(frozen=True)
class _Part:
    """The fields that were selected in one file."""

    model: HerbieModel
    rows: pl.DataFrame
    search: Search | None
    """What selects exactly these fields in the file."""


class HerbieCollection:
    """
    Several files of one model, made by giving a model several values.

    It has the methods of a single object, and applies them to every file::

        H = HRRR("2024-06-15", step=range(19))
        H.inventory("TMP:2 m")  # one table
        H.download("TMP:2 m")  # 19 files
        H.write_grib("t2m.grib2", "TMP:2 m")  # one file
        H.xarray("TMP:2 m")  # one Dataset

    Go through it, or use ``H[0]``, for the objects themselves. ``H[:3]`` is a
    collection of the first three files.
    """

    def __new__(cls, objects: Sequence[HerbieModel]) -> Self:
        """Return the kind of collection that fits the files of the model."""
        if cls is HerbieCollection and objects:
            from herbie.v2._netcdf import NetCDFCollection, NetCDFModel

            if isinstance(objects[0], NetCDFModel):
                return super().__new__(NetCDFCollection)  # ty: ignore[invalid-explicit-return]
        return super().__new__(cls)

    def __init__(self, objects: Sequence[HerbieModel]) -> None:
        self.objects = list(objects)
        if not self.objects:
            raise ValueError("A HerbieCollection needs at least one file.")
        self.model_cls = type(self.objects[0])
        self.index_fallback_method = self.objects[0].index_fallback_method
        self._selection: _Selection | None = None

    def __len__(self) -> int:
        """Return the number of model files."""
        return len(self.objects)

    def __iter__(self) -> Iterator[HerbieModel]:
        """Go through the model objects."""
        return iter(self.objects)

    def __repr__(self) -> str:
        """Return a short description."""
        return f"HerbieCollection({self.model_cls.MODEL_NAME}, {len(self)} files)"

    @overload
    def __getitem__(self, position: int) -> HerbieModel: ...
    @overload
    def __getitem__(self, position: slice) -> HerbieCollection: ...
    def __getitem__(self, position: int | slice) -> HerbieModel | HerbieCollection:
        """
        Return one of the files, or a smaller collection.

        ``H[0]`` is the object for the first file. ``H[:3]`` is a collection of
        the first three, also if there is only one left. What is already known
        about the files, such as their inventories, is not looked up again.
        """
        if isinstance(position, slice):
            chosen = self.objects[position]
            if not chosen:
                raise IndexError(
                    f"There are no files in this part of {self!r}, so nothing is left."
                )
            return HerbieCollection(chosen)
        return self.objects[position]

    # ── Display ────────────────────────────────────────────────────────────

    def status(self) -> None:
        """Print which files were found so far, without using the network."""
        from herbie.v2._display import collection_panel

        console.print(collection_panel(self))

    def _varying(self) -> list[str]:
        """Return the model options that are not the same for every file."""
        names = dict.fromkeys(name for m in self.objects for name in m.params)
        return [n for n in names if len({m.params.get(n) for m in self.objects}) > 1]

    def _colliding(self) -> list[str]:
        """
        Return the options that differ between files for the same run and step.

        GRIB messages do not always say which option they belong to: the mean
        and the spread of an ensemble look the same to cfgrib, which would
        keep only one of them without a word.
        """
        same: dict[tuple[datetime, int], list[HerbieModel]] = {}
        for model in self.objects:
            same.setdefault((model.date, model.step), []).append(model)
        return [
            name
            for name in self._varying()
            if any(len({m.params.get(name) for m in ms}) > 1 for ms in same.values())
        ]

    def __rich__(self) -> Panel:
        """Return the short Rich view."""
        from herbie.v2._display import collection_panel

        return collection_panel(self, grid=False)

    def _repr_html_(self) -> str:
        from herbie.v2._html import collection_html

        return collection_html(self)

    # ── Working on every file ──────────────────────────────────────────────

    def _for_each(
        self,
        work: Callable[[HerbieModel], T],
        what: str,
        *,
        max_workers: int,
        verbose: bool,
    ) -> list[T]:
        """Do *work* for several files at a time; the results are in their order."""
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            return list(
                track(
                    pool.map(work, self.objects),
                    description=f"[cyan]{self.model_cls.MODEL_NAME}: {what}",
                    total=len(self),
                    console=console,
                    transient=True,
                    disable=not verbose,
                )
            )

    def _report(
        self,
        failed: list[tuple[HerbieModel, HerbieError]],
        what: str,
        *,
        stop: bool,
        stacklevel: int = 3,
    ) -> None:
        """Warn about files that could not be had, or raise the first error."""
        text = _summary(
            f"{len(failed)} of {len(self)} files could not be {what}",
            [f"{model!r}: {str(error).splitlines()[0]}" for model, error in failed],
        )
        if stop:
            raise type(failed[0][1])(text) from failed[0][1]
        warnings.warn(text, UserWarning, stacklevel=stacklevel)

    def resolve(self, *sources: str, max_workers: int = 20) -> Self:
        """
        Check which files exist, many at the same time, and return this object.

        Afterwards :meth:`status` and the notebook view show what was found.

        Parameters
        ----------
        *sources
            Same as for :meth:`HerbieModel.resolve`.
        max_workers
            Maximum files to check at the same time.

        Examples
        --------
        >>> H = HRRR("2024-06-15", step=range(19)).resolve()
        >>> H.status()
        >>> missing = [one for one in H if not one]
        """
        self._for_each(
            lambda model: model.resolve(*sources),
            "Looking for files",
            max_workers=max_workers,
            verbose=self.objects[0].verbose,
        )
        return self

    # ── Inventory ──────────────────────────────────────────────────────────

    def inventory(
        self,
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 20,
        verbose: bool | None = None,
    ) -> Inventory:
        """
        Read all index files in parallel and return them as one DataFrame.

        Besides the columns of a single inventory it has ``model_init_time``
        and ``step``, and the options that differ, such as ``product`` or
        ``member``, so you can see which file a field is from. Rows are in the
        order of the files.

        The fields that are left after filtering the table can be used directly,
        as in ``H.inventory().filter(...).download()``.

        Parameters
        ----------
        search
            Same as for a single model object: a search string, a Polars
            expression, a list of them, or rows of an inventory. Expressions can
            also use the columns ``model_init_time``, ``step`` and those of the
            options that differ.
        unique_fields
            Leave out fields that are the same in the file of another product,
            for the same run, lead time and other options. The product that you
            named first keeps the field.

            Fields are the same if they have the same description and the same
            size in bytes. Products with other grids or other data keep all their
            fields, and so do those that never say how large a field is.
        errors
            What to do if a file cannot be read. ``"warn"`` leaves it out and
            always says so; ``"raise"`` stops.
        translate
            Same as for a single model object.
        max_workers
            Maximum simultaneous requests.
        verbose
            Show a progress bar. Default: as for the model objects.

        Examples
        --------
        >>> H = HRRR("2024-06-15", product=["sfc", "prs"])
        >>> H.inventory(":TMP:")["product", "variable", "level"]
        >>> H.inventory(":TMP:", unique_fields=True)
        """
        parts = self._select(
            search,
            unique_fields=unique_fields,
            errors=errors,
            translate=translate,
            max_workers=max_workers,
            verbose=verbose,
        )
        return Inventory(self._table(parts, search), files=self)

    def _table(self, parts: Sequence[_Part], search: Fields | None) -> pl.DataFrame:
        """Join the selected fields of every file, and remember how many there are."""
        frames = [part.rows for part in parts]
        # The lead time is a text in some indexes and a duration in others.
        types = {frame.schema.get("forecast_time") for frame in frames} - {None}
        if len(types) > 1:
            frames = [
                frame.with_columns(pl.col("forecast_time").dt.to_string("polars"))
                if frame.schema.get("forecast_time") == pl.Duration
                else frame
                for frame in frames
            ]
        df = pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()
        self._selection = self._describe(df, search)
        return df

    def _select(
        self,
        search: Fields | None,
        *,
        unique_fields: bool,
        errors: OnError,
        translate: bool,
        max_workers: int = 20,
        verbose: bool | None = None,
    ) -> list[_Part]:
        """Return the matching fields of each file that has any."""
        if verbose is None:
            verbose = self.objects[0].verbose
        notices: dict[str, None] = {}
        varying = self._varying()
        # A member can be a number in one file and "avg" in the next.
        mixed = {
            name
            for name in varying
            if len({type(m.params.get(name)) for m in self.objects}) > 1
        }

        table = search if isinstance(search, pl.DataFrame) else None
        if table is not None:
            check_table(table)
        searches: dict[int, Search | None] = {}
        # Some models have all lead times in one file.
        addresses = Counter(_address(model) for model in self.objects)

        def rows_for(model: HerbieModel, table: pl.DataFrame) -> pl.DataFrame:
            model._locate()
            rows = table.filter(is_about(model))
            if addresses[_address(model)] == 1:
                return rows
            values = {"model_init_time": model.date, "step": model.step} | {
                name: str(value) if name in mixed else value
                for name in varying
                for value in [model.params.get(name)]
            }
            return rows.filter(
                pl.col(name).eq_missing(pl.lit(value))
                for name, value in values.items()
                if name in rows.columns
            )

        def read(model: HerbieModel) -> pl.DataFrame | HerbieError:
            this: Search | None
            try:
                if isinstance(search, pl.DataFrame):
                    rows = rows_for(model, search)
                    if rows.is_empty():
                        return rows
                    this = as_search(rows, model)
                else:
                    this = search
                searches[id(model)] = this
                df = model._index_df
            except HerbieError as error:
                return error
            extra = {
                "model_init_time": pl.lit(model.date, pl.Datetime("us")),
                "step": pl.lit(model.step, pl.Int32),
            }
            for name in varying:
                value = model.params.get(name)
                if name not in df.columns:
                    extra[name] = pl.lit(str(value) if name in mixed else value)
            found, translations = filter_inventory(
                df, this, translate=translate, extra=extra
            )
            for item in translations:
                # Said once below instead of once for every file.
                notices.update(dict.fromkeys(item.notes))
            return found

        results = self._for_each(
            read, "Reading indexes", max_workers=max_workers, verbose=verbose
        )

        for note in notices:
            warnings.warn(
                f"{self.model_cls.MODEL_NAME}: {note}.", UserWarning, stacklevel=3
            )

        parts: list[_Part] = []
        failed: list[tuple[HerbieModel, HerbieError]] = []
        empty: list[HerbieModel] = []
        for model, result in zip(self.objects, results, strict=True):
            if isinstance(result, HerbieError):
                failed.append((model, result))
            elif result.is_empty():
                empty.append(model)
            else:
                parts.append(_Part(model, result, searches[id(model)]))

        if failed:
            self._report(failed, "read", stop=errors == "raise", stacklevel=4)
        elif table is not None:
            refuse_others(table, self.objects)
        # A search for some runs or steps leaves files out on purpose.
        if empty and parts and not _chooses_files(search, varying):
            warnings.warn(
                _summary(
                    f"{len(empty)} of {len(self)} files have no field that matches "
                    f"{show_search(search)}",
                    [repr(model) for model in empty],
                ),
                UserWarning,
                stacklevel=3,
            )
        if not unique_fields or "product" not in self._varying():
            return parts
        unique = self._without_repeats(parts, max_workers=max_workers)
        if verbose:
            count = sum(p.rows.height for p in parts) - sum(
                p.rows.height for p in unique
            )
            console.print(
                f"[dim]Left out {plural(count, 'field')} that "
                f"{'is' if count == 1 else 'are'} also in the file of another "
                "product.[/dim]"
            )
        return unique

    def _without_repeats(
        self, parts: Sequence[_Part], *, max_workers: int
    ) -> list[_Part]:
        """Leave out the fields that the file of an earlier product has as well."""
        same: dict[tuple, list[_Part]] = {}
        for part in parts:
            model = part.model
            options = (v for name, v in model.params.items() if name != "product")
            same.setdefault((model.date, model.step, *options), []).append(part)

        def compare(group: list[_Part]) -> list[_Part]:
            if len(group) == 1:
                return group
            repeats = find_repeats(
                [(part.model._index_df, part.rows) for part in group],
                lambda i: group[i].model._grib_size(),
            )
            kept = []
            for part, repeated in zip(group, repeats, strict=True):
                rows = part.rows.filter(~repeated)
                if rows.height == part.rows.height:
                    kept.append(part)
                elif rows.height:
                    starts = rows["start_byte"].unique().sort().to_list()
                    search = pl.col("start_byte").is_in(starts)
                    kept.append(_Part(part.model, rows, search))
            return kept

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            kept = {
                id(part.model): part
                for group in pool.map(compare, same.values())
                for part in group
            }
        return [kept[id(part.model)] for part in parts if id(part.model) in kept]

    @staticmethod
    def _describe(df: pl.DataFrame, search: Fields | None) -> _Selection | None:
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
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 20,
        verbose: bool | None = None,
    ) -> Contents:
        """
        List the variables in all files together, with levels and sizes.

        Same as :meth:`HerbieModel.contents`, with the parameters of
        :meth:`inventory`.
        """
        df = self.inventory(
            search,
            unique_fields=unique_fields,
            errors=errors,
            translate=translate,
            max_workers=max_workers,
            verbose=verbose,
        )
        return Contents(df, repr(self))

    # ── Download ───────────────────────────────────────────────────────────

    def download(
        self,
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        preprocess: GribStep | Sequence[GribStep] | None = None,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 10,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        **unknown: Never,
    ) -> list[Path]:
        """
        Download every file, or the fields in them that match *search*.

        Each file stays on its own. :meth:`write_grib` joins them.

        Parameters
        ----------
        search
            Same as for :meth:`inventory`.
        unique_fields
            Do not download a field again that is the same in the file of another
            product. See :meth:`inventory`.
        preprocess
            Change each file before it is saved, for example with
            ``region((-114, -109, 37, 42))`` to keep only this box. See
            :mod:`herbie.v2.preprocess`.
        errors
            What to do if a file cannot be had. ``"warn"`` leaves it out and
            always says so; ``"raise"`` stops.
        translate
            Same as for :meth:`inventory`.
        max_workers
            Maximum files at the same time.
        overwrite
            Download again what is already here.
        verbose
            Show progress. Default: as for the model objects.

        Returns
        -------
        list[Path]
            The local files.
        """
        from herbie.v2.preprocess import split

        refuse_unknown(unknown)
        steps, _ = split(preprocess, "download")
        if verbose is None:
            verbose = self.objects[0].verbose
        searches: dict[int, Search | None]
        if not unique_fields and not isinstance(search, pl.DataFrame):
            searches = {id(model): search for model in self.objects}
        else:
            parts = self._select(
                search,
                unique_fields=unique_fields,
                errors=errors,
                translate=translate,
                verbose=verbose,
            )
            if not parts:
                raise self._no_fields(search)
            searches = {id(part.model): part.search for part in parts}

        def get(model: HerbieModel) -> Path | HerbieError | None:
            if id(model) not in searches:
                return None
            try:
                return model.download(
                    searches[id(model)],
                    preprocess=steps,
                    # Files share the work; a large one is still split a little.
                    max_workers=3,
                    overwrite=overwrite,
                    verbose=False,
                    translate=translate,
                )
            except HerbieError as error:
                return error

        results = self._for_each(
            get, "Downloading files", max_workers=max_workers, verbose=verbose
        )
        paths = [r for r in results if isinstance(r, Path)]
        failed = [
            (m, r)
            for m, r in zip(self.objects, results, strict=True)
            if isinstance(r, HerbieError)
        ]
        if failed:
            self._report(failed, "downloaded", stop=errors == "raise" or not paths)
        if verbose:
            console.print(
                f"[bold green]✓ Done[/bold green] {plural(len(paths), 'file')} "
                f"→ [yellow]{paths[0].parent}[/yellow]"
            )
        return paths

    @overload
    def write_grib(
        self,
        path: Path | str,
        search: Fields | None = ...,
        *,
        unique_fields: bool = ...,
        preprocess: GribStep | Sequence[GribStep] | None = ...,
        partition_by: None = ...,
        errors: OnError = ...,
        translate: bool = ...,
        max_workers: int = ...,
        overwrite: bool | None = ...,
        verbose: bool | None = ...,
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
        errors: OnError = ...,
        translate: bool = ...,
        max_workers: int = ...,
        overwrite: bool | None = ...,
        verbose: bool | None = ...,
    ) -> list[Path]: ...
    def write_grib(
        self,
        path: Path | str,
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        preprocess: GribStep | Sequence[GribStep] | None = None,
        partition_by: str | Sequence[str] | None = None,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 10,
        overwrite: bool | None = None,
        verbose: bool | None = None,
    ) -> Path | list[Path]:
        """
        Join the fields that match *search* from every file into a new GRIB file.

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
            Write a field only once if it is the same in the files of several
            products. See :meth:`inventory`.
        preprocess
            Same as for :meth:`download`. The file gets the name that you gave it.
        partition_by
            Write one file for each value of these inventory columns, such as
            ``"step"``, ``"date"`` or ``["variable", "member"]``. The value is
            added to the name: ``"t2m.grib2"`` with ``partition_by="step"`` makes
            ``t2m__step-0.grib2``, ``t2m__step-6.grib2`` and so on.
        errors
            What to do if a file cannot be had. ``"warn"`` leaves it out and
            always says so; ``"raise"`` stops.
        translate
            Same as for :meth:`inventory`.
        max_workers
            Maximum byte ranges at the same time.
        overwrite
            Replace existing files, and download again what is already here.
        verbose
            Show progress. Default: as for the model objects.

        Returns
        -------
        Path or list[Path]
            The new file, or a list of them with ``partition_by``.

        Examples
        --------
        >>> H.write_grib("t2m.grib2", ":TMP:2 m")
        >>> H.write_grib("t2m.grib2", ":TMP:2 m", partition_by="step")
        >>> utah = region((-114, -109, 37, 42))
        >>> H.write_grib("utah.grib2", ":TMP:2 m", preprocess=utah)
        """
        from herbie.v2.preprocess import split

        if isinstance(search, str) and search.lower().endswith(_GRIB_ENDINGS):
            raise ValueError(
                f"{search!r} is not a search. The file comes first: "
                "H.write_grib(path, search)."
            )
        if verbose is None:
            verbose = self.objects[0].verbose
        if overwrite is None:
            overwrite = self.objects[0].overwrite
        steps, _ = split(preprocess, "write_grib")
        written = self._join(
            search,
            steps=steps,
            unique_fields=unique_fields,
            target=self._target(Path(path), partition_by, overwrite=overwrite),
            partition_by=partition_by,
            errors=errors,
            translate=translate,
            max_workers=max_workers,
            overwrite=overwrite,
            verbose=verbose,
        )
        paths = [path for path, _ in written]
        return paths[0] if partition_by is None else paths

    def _join(
        self,
        search: Fields | None,
        *,
        parts: list[_Part] | None = None,
        steps: Sequence[GribStep] = (),
        unique_fields: bool = False,
        target: Path | None = None,
        partition_by: str | Sequence[str] | None = None,
        errors: OnError,
        translate: bool,
        max_workers: int,
        overwrite: bool,
        verbose: bool,
    ) -> list[tuple[Path, bool]]:
        """
        Join matching fields from every file into one file, or a few.

        *parts* are the fields to join, if they were selected before, and *steps* change
        each new file before it is saved.

        Returns ``(path, True if this call made the file)`` for each output.
        """
        from herbie.v2._download import download_groups, join_files
        from herbie.v2.preprocess import run_steps, suffix

        if parts is None:
            parts = self._select(
                search,
                unique_fields=unique_fields,
                errors=errors,
                translate=translate,
                verbose=verbose,
            )
        df = self._table(parts, search)
        if df.is_empty():
            raise self._no_fields(search)

        folder = self.objects[0].save_dir
        stem = self._stem(df, search, parts) + suffix(steps)
        change = functools.partial(run_steps, steps) if steps else None
        if not overwrite:
            df = self._use_saved(df, parts)
        outputs: list[tuple[Path, pl.DataFrame]]
        if partition_by is None:
            outputs = [(target or folder / f"{stem}.grib2", df)]
        else:
            names = (
                [partition_by] if isinstance(partition_by, str) else list(partition_by)
            )
            # An option with the same value for every file has no column yet.
            same = self.objects[0].params
            df = df.with_columns(
                pl.lit(same[name]).alias(name)
                for name in names
                if name in same and name not in df.columns
            )
            columns = ["model_init_time" if name == "date" else name for name in names]
            missing = [c for c in columns if c not in df.columns]
            if missing:
                raise ValueError(
                    f"No column {missing} in the inventory. Available: {df.columns}"
                )
            base = target or folder / f"{stem}.grib2"
            outputs = [
                (_with_values(base, names, part.row(0)), rows)
                for rows in df.partition_by(columns, maintain_order=True)
                for part in [rows.select(columns)]
            ]
            paths = [path for path, _ in outputs]
            # Some systems take "a" and "A" for the same file.
            if len({str(path).lower() for path in paths}) < len(paths):
                raise ValueError(
                    f"Values of {names} are too similar to make file names from."
                )
            if target is not None and not overwrite:
                _refuse_existing(paths)

        written: list[tuple[Path, bool]] = []
        for path, rows in outputs:
            if path.is_file() and not overwrite:
                if verbose:
                    console.print(f"[dim]Already exists → {path}[/dim]")
                written.append((path, False))
                continue
            if steps and partition_by is None and not overwrite:
                changed = _changed_before(parts, steps)
                if changed:
                    join_files(changed, path, verbose=verbose)
                    self._add_index(path, verbose=verbose)
                    written.append((path, True))
                    continue
            groups = create_download_groups(rows)
            if verbose:
                remote = any(_http.is_remote(source) for source in groups["source"])
                console.print(
                    f"[bold]{'Downloading' if remote else 'Joining'}[/bold] "
                    f"{plural(rows.height, 'field')} from "
                    f"{plural(rows['source'].n_unique(), 'file')} "
                    f"in {plural(groups.height, 'range')} "
                    f"→ [yellow]{path.name}[/yellow]"
                )
            download_groups(
                groups, path, max_workers=max_workers, verbose=verbose, change=change
            )
            self._add_index(path, verbose=verbose)
            written.append((path, True))
        return written

    def _no_fields(self, search: Fields | None) -> DataNotFoundError:
        return DataNotFoundError(
            f"No fields matched {show_search(search)} in {len(self)} "
            f"{self.model_cls.MODEL_NAME} files. Use .inventory() without a "
            "search to see what is available."
        )

    def _use_saved(self, df: pl.DataFrame, parts: Sequence[_Part]) -> pl.DataFrame:
        """Take fields from the files that :meth:`download` made, if any."""
        saved: list[pl.DataFrame] = []
        done: set[str] = set()
        for part in parts:
            sources = set(part.rows["source"])
            path = part.model._subset_path(part.search)
            if sources & done or not part.model._has_subset(path):
                continue
            if places := _places_in_subset(
                df.filter(pl.col("source").is_in(sources)), path
            ):
                saved.append(pl.DataFrame(places, schema=_PLACES, orient="row"))
                done |= sources
        if not saved:
            return df
        here = pl.col("saved").is_not_null()
        return (
            df.join(
                pl.concat(saved),
                on=["source", "start_byte"],
                how="left",
                maintain_order="left",
            )
            .with_columns(
                pl.when(here).then("saved").otherwise("source").alias("source"),
                pl.when(here)
                .then("saved_start")
                .otherwise("start_byte")
                .alias("start_byte"),
                pl.when(here).then("saved_end").otherwise("end_byte").alias("end_byte"),
            )
            .drop("saved", "saved_start", "saved_end")
        )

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
        search: Fields | None = None,
        *,
        unique_fields: bool = False,
        preprocess: Preprocess | None = None,
        write_to: Path | str | bool | None = None,
        partition_by: str | Sequence[str] | None = None,
        engine: Engine = "cfgrib",
        backend_kwargs: dict[str, Any] | None = None,
        remove_file: bool = True,
        errors: OnError = "warn",
        translate: bool = True,
        max_workers: int = 10,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        remove_grib: bool | None = None,
    ) -> xr.Dataset | xr.DataTree | list[xr.Dataset | xr.DataTree]:
        """
        Download matching fields from every file and open them as one.

        Parameters
        ----------
        unique_fields
            Open a field only once if it is the same in the files of several
            products. See :meth:`inventory`.
        preprocess
            Change the data before it is loaded into memory: steps for the GRIB file, as
            for :meth:`download`, functions that take a Dataset and return one, or a
            list of both. A function gets the data of all files together, or those of
            one value of an option, such as one ``member``, if that is a dimension. If
            the result is a DataTree, it is called for each node. See
            :mod:`herbie.v2.preprocess`.
        write_to
            Keep the joined file here. An existing file is only replaced with
            ``overwrite=True``. ``True`` makes up a name, in ``save_dir``, that is
            unique to the search and the files. Without it a temporary file is
            used.
        engine, backend_kwargs
            Same as for a single model object.
        remove_file
            Delete files made by this call once they are in memory. Files that
            were already here are always kept. The old name, ``remove_grib``,
            still works.
        search, partition_by, errors, translate, max_workers, overwrite, verbose
            Same as for :meth:`write_grib`.

        Returns
        -------
        Dataset, DataTree, or a list of them
            A list, with one item per file, if ``partition_by`` is given.
            Several values of an option, such as ``member``, become a dimension
            with that name, or branches of a DataTree if the grids or fields
            are not the same.
        """
        from herbie.v2 import _xarray
        from herbie.v2.preprocess import split

        _xarray.check_engine(engine)
        steps, functions = split(preprocess, "xarray")
        if remove_grib is not None:
            remove_file = remove_grib
        if verbose is None:
            verbose = self.objects[0].verbose
        if overwrite is None:
            overwrite = self.objects[0].overwrite
        target = self._target(write_to, partition_by, overwrite=overwrite)
        columns = [partition_by] if isinstance(partition_by, str) else partition_by
        if mixed := [n for n in self._colliding() if n not in (columns or [])]:
            if columns is not None or write_to:
                raise ValueError(
                    f"Files with different {' and '.join(mixed)} cannot be told apart "
                    "once they are joined. Open them without write_to and "
                    f"partition_by, or use partition_by={[*(columns or []), *mixed]}."
                )
            return self._xarray_by_option(
                mixed,
                search,
                steps=steps,
                functions=functions,
                unique_fields=unique_fields,
                engine=engine,
                backend_kwargs=backend_kwargs,
                errors=errors,
                translate=translate,
                max_workers=max_workers,
                overwrite=overwrite,
                remove_file=remove_file,
                verbose=verbose,
            )

        written = self._join(
            search,
            steps=steps,
            unique_fields=unique_fields,
            target=target,
            partition_by=partition_by,
            errors=errors,
            translate=translate,
            max_workers=max_workers,
            overwrite=overwrite,
            verbose=verbose,
        )
        remove = remove_file and not write_to
        opened = [
            _open(path, engine, backend_kwargs, functions, remove=created and remove)
            for path, created in written
        ]
        return opened[0] if partition_by is None else opened

    def _xarray_by_option(
        self,
        names: list[str],
        search: Fields | None,
        *,
        steps: Sequence[GribStep],
        functions: Sequence[Function],
        unique_fields: bool,
        engine: Engine,
        backend_kwargs: dict[str, Any] | None,
        errors: OnError,
        translate: bool,
        max_workers: int,
        overwrite: bool,
        remove_file: bool,
        verbose: bool,
    ) -> xr.Dataset | xr.DataTree:
        """Open the files of each option value on their own, then join them."""
        from herbie.v2 import _xarray

        # Reads every index at once, and reports what is missing in one go.
        found = self._select(
            search,
            unique_fields=unique_fields,
            errors=errors,
            translate=translate,
            verbose=verbose,
        )
        self._table(found, search)
        parts: dict[tuple, list[_Part]] = {}
        for part in found:
            key = tuple(part.model.params.get(name) for name in names)
            parts.setdefault(key, []).append(part)
        if not parts:
            raise self._no_fields(search)

        def get(several: list[_Part]) -> tuple[Path, bool]:
            return HerbieCollection([part.model for part in several])._join(
                search,
                parts=several,
                steps=steps,
                errors=errors,
                translate=translate,
                max_workers=3,
                overwrite=overwrite,
                verbose=False,
            )[0]

        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            written = list(pool.map(get, parts.values()))
        opened = [
            _open(
                path, engine, backend_kwargs, functions, remove=created and remove_file
            )
            for path, created in written
        ]
        return _xarray.join_options(names, dict(zip(parts, opened, strict=True)))

    # ── File names ─────────────────────────────────────────────────────────

    # ── Plots ──────────────────────────────────────────────────────────────

    plot = _plot.plot

    # ── Names of files ─────────────────────────────────────────────────────

    def _stem(
        self, df: pl.DataFrame, search: Fields | None, parts: Sequence[_Part]
    ) -> str:
        """Return a file name that is unique to the search and the source files."""
        sources = "|".join(df["source"].unique().sort())
        table = isinstance(search, pl.DataFrame)
        key = "" if search is None or table else search_key(search)
        key += "|" + sources
        # A table chooses other fields in each file, and fields can be left out
        # because another file has them too.
        for part in parts:
            if part.search is None:
                key += "|" if table else ""
            elif part.search is not search:
                key += "|" + search_key(part.search)
        code = hashlib.blake2b(key.encode(), digest_size=6).hexdigest()
        return f"{self.model_cls.MODEL_NAME}__bulk_n{len(self)}__{code}"

    @staticmethod
    def _target(
        write_to: Path | str | bool | None,
        partition_by: str | Sequence[str] | None,
        *,
        overwrite: bool | None,
    ) -> Path | None:
        """Return the file that the user named, if it may be written."""
        if not write_to or write_to is True:
            return None
        path = Path(write_to).expanduser()
        if path.is_dir():
            raise IsADirectoryError(f"{str(path)!r} is a folder, not a file.")
        # The names with partition_by are only known after reading the indexes.
        if partition_by is None and not overwrite:
            _refuse_existing([path])
        return path


def _changed_before(
    parts: Sequence[_Part], steps: Sequence[GribStep]
) -> list[Path] | None:
    """
    Return the files that ``download()`` made with the same steps.

    It is None if one is missing, or if a file has fields of several objects.
    """
    sources = [source for part in parts for source in set(part.rows["source"])]
    if len(set(sources)) < len(sources):
        return None
    paths = [part.model._subset_path(part.search, steps) for part in parts]
    found = all(
        part.model._has_subset(path) for part, path in zip(parts, paths, strict=True)
    )
    return paths if found else None


_PLACES = {
    "source": pl.String,
    "start_byte": pl.Int64,
    "saved": pl.String,
    "saved_start": pl.Int64,
    "saved_end": pl.Int64,
}


def _places_in_subset(
    rows: pl.DataFrame, path: Path
) -> list[tuple[str, int, str, int, int]]:
    """
    Return where each message of *rows* is in *path*, a subset made from them.

    The result is empty if the file does not hold exactly these messages.
    """
    if rows.is_empty():
        return []
    messages = rows.select("source", "start_byte", "end_byte").unique()
    places = []
    position = 0
    with path.open("rb") as file:
        # A subset is written in the order of these groups.
        for _, source, first, last in create_download_groups(rows).iter_rows():
            inside = messages.filter(
                pl.col("source") == source,
                pl.col("start_byte") >= first,
                True if last is None else pl.col("start_byte") <= last,
            ).sort("start_byte")
            for _, start, end in inside.iter_rows():
                file.seek(position)
                length = message_length(file.read(16))
                # An index does not tell where the last message of a file ends.
                if length is None or (end is not None and length != end - start + 1):
                    return []
                places.append(
                    (source, start, str(path), position, position + length - 1)
                )
                position += length
    return places if path.stat().st_size == position else []


def refuse_unknown(arguments: Mapping[str, Any]) -> None:
    """Raise an error for arguments that ``download()`` does not have."""
    if not arguments:
        return
    name = next(iter(arguments))
    hint = ""
    if name in ("write_to", "partition_by"):
        hint = ". Use H.write_grib(path, search) to write a new GRIB file"
    raise TypeError(f"download() got an unexpected keyword argument {name!r}{hint}.")


def _refuse_existing(paths: Sequence[Path]) -> None:
    """
    Raise an error if a file that the user named is already there.

    Nothing tells which search it was made with, so it cannot be returned as if
    it were the answer.
    """
    if existing := [path for path in paths if path.exists()]:
        more = f" and {len(existing) - 1} more" if len(existing) > 1 else ""
        verb, them = ("exist", "them") if more else ("exists", "it")
        raise FileExistsError(
            f"{existing[0]}{more} already {verb}. Use overwrite=True to replace {them}."
        )


_GRIB_ENDINGS = (".grib2", ".grib", ".grb2", ".grb", ".gb2")


def _with_values(path: Path, names: Sequence[str], values: Sequence[Any]) -> Path:
    """Add values to a file name, as in ``t2m__step-6.grib2``."""
    # The dots in a name such as "hrrr.t00z" are not the start of an ending.
    ending = path.suffix if path.suffix.lower() in _GRIB_ENDINGS else ""
    parts = [
        f"{name}-{_name_part(value)}" for name, value in zip(names, values, strict=True)
    ]
    return path.with_name("__".join([path.name.removesuffix(ending), *parts]) + ending)


def _open(
    path: Path,
    engine: Engine,
    backend_kwargs: dict[str, Any] | None,
    functions: Sequence[Function] = (),
    *,
    remove: bool,
) -> xr.Dataset | xr.DataTree:
    """Open a file, and delete it once it is in memory if *remove* is set."""
    from herbie.v2 import _xarray
    from herbie.v2.preprocess import apply

    ds = _xarray.load_xarray(path, engine=engine, backend_kwargs=backend_kwargs)
    ds = apply(functions, ds)
    if remove:
        ds = ds.load()
        ds.close()
        for file in (path, *(path.with_name(path.name + s) for s in _INDEXES)):
            file.unlink(missing_ok=True)
    return ds


_INDEXES = (".idx", ".index")


def _address(model: HerbieModel) -> str:
    """Return the first address of the file, which no other file has."""
    return next(iter(model._all_sources.values())).url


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


def expand(model: type[HerbieModel], options: Mapping[str, Any]) -> list[HerbieModel]:
    """
    Make one object for every combination of the values in *options*.

    ``priority`` is a list by nature, and is passed on as it is.
    """
    # Dates change slowest, then steps, whatever order they were given in.
    names = sorted(options, key=lambda n: {"date": 0, "step": 1}.get(n, 2))
    values = [
        list(options[name])
        if name != "priority" and is_several(options[name])
        else [options[name]]
        for name in names
    ]
    for name, several in zip(names, values, strict=True):
        if not several:
            raise ValueError(f"{model.__name__} needs at least one {name}.")
    objects: dict[tuple, HerbieModel] = {}
    for combination in itertools.product(*values):
        item = model(**dict(zip(names, combination, strict=True)))
        # Two spellings of the same value, such as 0 and "control", are one file.
        objects.setdefault((item.date, item.step, *item.params.items()), item)
    return list(objects.values())


def _chooses_files(search: Fields | None, options: Sequence[str]) -> bool:
    """Return True if an expression in *search* is about the run, step or options."""
    if isinstance(search, pl.DataFrame):
        return True
    items = [search] if isinstance(search, (str, pl.Expr)) else search or []
    return any(
        not {"model_init_time", "step", *options}.isdisjoint(item.meta.root_names())
        for item in items
        if isinstance(item, pl.Expr)
    )


def _summary(title: str, lines: list[str], limit: int = 5) -> str:
    """Return a title followed by the first few lines."""
    shown = [f"  {line}" for line in lines[:limit]]
    if len(lines) > limit:
        shown.append(f"  … and {len(lines) - limit} more")
    return "\n".join([f"{title}:", *shown])
