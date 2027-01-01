"""
Models whose files are NetCDF: :class:`NetCDFModel` and its collection.

They differ from GRIB models in three ways:

- **A file holds one variable**, so a model object stands for several files. The
  inventory is made by listing a cloud bucket, and each row is a file.
- **Files are never joined.** ``download()`` returns a list of files.
- **Parts of a file are chosen by coordinate**, with ``sel=``, and not by field. A
  file can also hold many times, of which ``date`` and ``step`` choose one.

``xarray()`` gives all models the same names: ``time`` for the run, ``step``,
``valid_time``, ``latitude``, ``longitude``, and ``isobaricInhPa`` or
``heightAboveGround`` for levels. They are those of the GRIB models.
"""

from __future__ import annotations

import contextlib
import functools
import hashlib
import warnings
from collections.abc import Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar
from urllib.parse import unquote, urlparse
from uuid import uuid4

import polars as pl

from herbie.v2 import _http
from herbie.v2._base import HerbieModel
from herbie.v2._collection import HerbieCollection, OnError
from herbie.v2._console import console
from herbie.v2._contents import format_size, plural
from herbie.v2._errors import DataNotFoundError, HerbieError, SourceUnavailableError
from herbie.v2._inventory import show_search
from herbie.v2._listing import list_all
from herbie.v2._scan import hints_for
from herbie.v2._sources import BucketSource
from herbie.v2._table import Fields

if TYPE_CHECKING:
    import xarray as xr

Selection = Mapping[str, Any]
"""Coordinates to keep: ``{name: number, list of numbers, or slice}``."""

MOST = 5e9
"""Without a search, more bytes than this are only downloaded if asked twice."""


class NetCDFModel(HerbieModel):
    """
    A model with NetCDF files in a cloud bucket, one for each variable.

    A subclass returns :class:`BucketSource` objects from ``_build_sources()``.
    If its files hold many times, it also sets ``REMOTE_READ`` and defines
    ``_time_dims()``.
    """

    REMOTE_READ: ClassVar[bool] = False
    """
    True if a file holds many times. Then only the part for ``date`` and ``step``
    is read, and files are not downloaded as a whole.
    """
    LEVELS: ClassVar[Mapping[str, Sequence[float]]] = {}
    """
    The levels of a file, in hPa or m, by ``variable`` or else ``level`` of the inventory.

    They are for programs that offer a choice; only the file itself is always right.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._listings: dict[str, dict[str, int] | HerbieError] = {}

    # ── What subclasses say about their files ──────────────────────────────

    @property
    def _lead(self) -> timedelta:
        """The lead time, which can have minutes."""
        return self.valid_date - self.date

    def _time_dims(self) -> tuple[str | None, str | None]:
        """Return the dimensions of the file for the run and for the lead time."""
        return None, None

    def _part(self) -> float:
        """Return about how much of a file is read for one time."""
        return 1.0

    # ── Looking for files ──────────────────────────────────────────────────

    @property
    def _buckets(self) -> dict[str, BucketSource]:
        return {
            name: source
            for name, source in self.SOURCES.items()
            if isinstance(source, BucketSource)
        }

    @property
    def _has_index(self) -> bool:
        return True  # The names of the files tell everything.

    def _forget(self) -> None:
        super()._forget()
        self._listings.clear()

    def _names(self, source: BucketSource) -> dict[str, int]:
        """Return the files at a source with their sizes. It is only asked once."""
        known = self._listings.get(source.url)
        if known is None:
            known = list_or_error(source)
            self._listings[source.url] = known
        if isinstance(known, HerbieError):
            raise known
        return known

    def _check(self, url: str) -> bool:
        source = next(s for s in self._buckets.values() if s.url == url)
        try:
            found = self._rows(source, self._names(source))
        except DataNotFoundError as error:
            self._checks[url] = _http.Check("missing", detail=str(error))
        except SourceUnavailableError as error:
            self._checks[url] = _http.Check("unknown", detail=str(error))
            self._listings.pop(url, None)
        else:
            state = "missing" if found.is_empty() else "found"
            if found.is_empty():
                self._listings.pop(url, None)  # It may be there the next time.
            self._checks[url] = _http.Check(state, detail=f"No such files at {url}")
        return self._checks[url].exists is True

    def _rows(self, source: BucketSource, names: Mapping[str, int]) -> pl.DataFrame:
        """Turn the names of files into an inventory."""
        rows = []
        for name, size in names.items():
            meta = source.read_name(name)
            if meta is not None:
                rows.append(
                    {
                        "start_byte": 0,
                        "end_byte": size - 1,
                        "source": f"{source.bucket}/{name}",
                        **meta,
                        "filename": name.rpartition("/")[2],
                    }
                )
        if not rows:
            return pl.DataFrame()
        df = pl.DataFrame(rows, infer_schema_length=None)
        return df.select(c for c in df.columns if df[c].null_count() < df.height)

    @functools.cached_property
    def _index_df(self) -> pl.DataFrame:
        """All files for this run and step."""
        for source in self._buckets.values():
            if self._check(source.url):
                return self._rows(source, self._names(source))
        if any(self._known(s.url).exists is None for s in self._buckets.values()):
            # Without the internet, what was downloaded before can still be used.
            source = next(iter(self._all_sources.values()))
            assert isinstance(source, BucketSource)
            saved = self._rows(source, self._saved_names(source))
            if not saved.is_empty():
                warnings.warn(
                    "No server could be asked, so only files that were downloaded "
                    f"before are listed for {self!r}.",
                    UserWarning,
                    stacklevel=3,
                )
                return saved
        raise self._not_found("files", [s.url for s in self._buckets.values()])

    def _saved_names(self, source: BucketSource) -> dict[str, int]:
        """Return the original files on this computer, named as in the bucket."""
        root = self._whole_path(source.bucket)
        folder = root / source.prefix.rpartition("/")[0]
        if not folder.is_dir():
            return {}
        return {
            path.relative_to(root).as_posix(): path.stat().st_size
            for path in sorted(folder.glob("*.nc"))
        }

    def _addresses(self) -> list[str]:
        return self._index_df["source"].to_list()

    @property
    def local_path(self) -> Path:
        """
        Where the files begin; the end of the name is that of each file.

        The folders are those of the bucket.
        """
        source = next(iter(self._all_sources.values()))
        assert isinstance(source, BucketSource)
        folder, _, start = source.prefix.rpartition("/")
        return self._whole_path(source.bucket) / folder / (start or "*")

    def _saved_files(self) -> list[tuple[Path, str]]:
        source = next(iter(self._all_sources.values()))
        assert isinstance(source, BucketSource)
        rows = self._rows(source, self._saved_names(source))
        names = [] if rows.is_empty() else rows["source"].to_list()
        found = [(self._whole_path(name), "whole file") for name in names]
        folder = self.local_path.parent
        parts = sorted(folder.glob(f"*{self._time_code()}*.nc"))
        return found + [(path, "part of a file") for path in parts]

    # ── Names of local files ───────────────────────────────────────────────

    def _whole_path(self, location: str) -> Path:
        """Return where an original file is saved."""
        return self.save_dir / unquote(urlparse(location).path).strip("/")

    def _time_code(self) -> str:
        """Return the run and step, for the name of a part of a file."""
        minutes = int(self._lead.total_seconds() // 60)
        lead = f"f{minutes // 60:03d}" + (f"m{minutes % 60}" if minutes % 60 else "")
        return f"__{self.date:%Y%m%dT%H%M}.{lead}"

    def _part_path(self, location: str, sel: Selection | None) -> Path:
        """Return where a part of a file is saved."""
        whole = self._whole_path(location)
        code = f"__subset-{selection_key(sel)}" if sel else ""
        return whole.with_name(f"{whole.stem}{self._time_code()}{code}.nc")

    # ── Results ────────────────────────────────────────────────────────────

    def scan(self, *_args: Any, **_options: Any) -> pl.DataFrame:
        """Not for NetCDF models, which have no GRIB files to scan."""
        raise ValueError(
            f"{self.MODEL_NAME} has NetCDF files, and only GRIB files can be scanned. "
            "H.inventory() lists the variables."
        )

    def download(  # ty: ignore[incompatible-method-override]
        self,
        search: Fields | None = None,
        *,
        sel: Selection | None = None,
        whole: bool = False,
        max_workers: int = 5,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        unique_fields: bool = False,
        translate: bool = True,
        **unknown: Any,
    ) -> list[Path]:
        """
        Download the files that match *search*, or a part of each.

        Parameters
        ----------
        search
            Same as for :meth:`inventory`.
        sel
            Coordinates to keep, for example ``{"level": 500}`` or
            ``{"latitude": slice(40, 50), "longitude": slice(-120, -100)}``. Only
            the parts of a file that are needed are downloaded. A number means the
            nearest grid point; levels must exist. Pressure is in hPa and height
            in metres.
        whole
            Get the original files even if they hold many times. They can be
            larger than 1 GB. Herbie then reads them instead of the server.
        max_workers
            Maximum simultaneous requests.
        overwrite, verbose
            Override the settings of this object.
        unique_fields, translate
            Have no effect on NetCDF models.

        Returns
        -------
        list[Path]
            One file for each row of the inventory. Without ``sel`` they are the
            original ones, except for models with many times in a file.
        """
        return NetCDFCollection([self]).download(
            search,
            sel=sel,
            whole=whole,
            errors="raise",
            max_workers=max_workers,
            overwrite=overwrite,
            verbose=verbose,
            **unknown,
        )

    def xarray(  # ty: ignore[incompatible-method-override]
        self,
        search: Fields | None = None,
        *,
        sel: Selection | None = None,
        max_workers: int = 5,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        unique_fields: bool = False,
        translate: bool = True,
        **unknown: Any,
    ) -> xr.Dataset | xr.DataTree:
        """
        Read the data into memory with xarray.

        Whole files are downloaded first and kept. With ``sel``, or if a file holds
        many times, only the needed parts are read from the server, and they are
        not saved.

        Parameters
        ----------
        search, sel, max_workers, overwrite, verbose, translate
            Same as for :meth:`download`.

        Returns
        -------
        Dataset or DataTree
            Each variable has the name that it has in the inventory. The result is
            a DataTree if the variables are not on the same grid and levels.
        """
        return NetCDFCollection([self]).xarray(
            search,
            sel=sel,
            errors="raise",
            max_workers=max_workers,
            overwrite=overwrite,
            verbose=verbose,
            **unknown,
        )


# ---------------------------------------------------------------------------
# Many objects
# ---------------------------------------------------------------------------


class NetCDFCollection(HerbieCollection):
    """
    Several objects of a NetCDF model.

    A file that holds the times of several objects is opened only once.
    """

    objects: list[NetCDFModel]

    def _share_listings(self, max_workers: int) -> None:
        """List each folder once, for all objects that need it."""
        users: dict[str, tuple[BucketSource, list[NetCDFModel]]] = {}
        for model in self.objects:
            if "_index_df" in model.__dict__:
                continue
            # The others are only asked if this one has nothing.
            source = next(iter(model._buckets.values()))
            if source.url not in model._listings:
                users.setdefault(source.url, (source, []))[1].append(model)
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            answers = pool.map(lambda item: list_or_error(item[0]), users.values())
            for (source, models), answer in zip(users.values(), answers, strict=True):
                for model in models:
                    model._listings[source.url] = answer

    def resolve(self, *sources: str, max_workers: int = 20) -> NetCDFCollection:
        """Check which files exist; same as :meth:`HerbieCollection.resolve`."""
        self._share_listings(max_workers)
        super().resolve(*sources, max_workers=max_workers)
        return self

    def inventory(self, *args: Any, **kwargs: Any) -> Any:
        """List the files; same as :meth:`HerbieCollection.inventory`."""
        self._share_listings(kwargs.get("max_workers", 20))
        return super().inventory(*args, **kwargs)

    # ── Choosing files ─────────────────────────────────────────────────────

    def _wanted(
        self, search: Fields | None, errors: OnError, max_workers: int
    ) -> list[tuple[dict[str, Any], list[NetCDFModel]]]:
        """Return each remote file once, with the objects whose times it holds."""
        if len(self) == 1:
            # The errors of one object say more.
            model = self.objects[0]
            rows = model.inventory(search, translate=False)
            if rows.is_empty():
                chosen = model._as_search(search)
                hints = hints_for(model._index_df, chosen)
                raise DataNotFoundError(
                    f"No fields matched {show_search(search)} in {model!r}. "
                    + "".join(f"{h}. " for h in hints)
                    + "Use H.inventory() to see what is available."
                )
            found = [(model, rows)]
        else:
            self._share_listings(max_workers)
            parts = self._select(
                search,
                unique_fields=False,
                errors=errors,
                translate=False,
                max_workers=max_workers,
                verbose=False,
            )
            if not parts:
                raise self._no_fields(search)
            found = [(part.model, part.rows) for part in parts]
        files: dict[str, tuple[dict[str, Any], list[NetCDFModel]]] = {}
        for model, rows in found:
            assert isinstance(model, NetCDFModel)
            for row in rows.iter_rows(named=True):
                files.setdefault(row["source"], (row, []))[1].append(model)
        return list(files.values())

    def _join(self, *_args: Any, **_options: Any) -> Any:
        raise ValueError(
            f"{self.model_cls.MODEL_NAME} has NetCDF files, which are not written as "
            "GRIB. Use H.xarray(...).to_netcdf(path) to write one file."
        )

    def _refuse_too_much(
        self,
        files: Sequence[tuple[dict[str, Any], list[NetCDFModel]]],
        search: Fields | None,
        *,
        whole: bool,
    ) -> None:
        if search is not None:
            return
        size = sum(
            (row["end_byte"] + 1) * (1 if whole else min(1, len(m) * m[0]._part()))
            for row, m in files
        )
        if size > MOST:
            raise ValueError(
                f"These are about {format_size(size)} in {plural(len(files), 'file')}. "
                "Say which variables you need, as in H.inventory(), or use "
                "search='.' if you want all of them."
            )

    # ── Download ───────────────────────────────────────────────────────────

    def download(
        self,
        search: Fields | None = None,
        *,
        sel: Selection | None = None,
        whole: bool = False,
        errors: OnError = "warn",
        max_workers: int = 10,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        unique_fields: bool = False,
        translate: bool = True,
        **unknown: Any,
    ) -> list[Path]:
        """
        Download the files, or parts of files, of every object.

        Parameters
        ----------
        search, sel, whole, max_workers, overwrite, verbose, translate
            Same as for :meth:`NetCDFModel.download`.
        errors
            What to do if a file cannot be had. ``"warn"`` leaves it out and
            always says so; ``"raise"`` stops.

        Returns
        -------
        list[Path]
            One path for each variable of each object.
        """
        refuse_unknown(unknown)
        first = self.objects[0]
        verbose = first.verbose if verbose is None else verbose
        overwrite = first.overwrite if overwrite is None else overwrite
        if whole and sel:
            raise ValueError("Use either whole=True or sel=, not both.")
        files = self._wanted(search, errors, max_workers)
        whole = whole or not (sel or first.REMOTE_READ)
        self._refuse_too_much(files, search, whole=whole)
        if whole:
            return self._get_whole(
                [row for row, _ in files], errors, max_workers, overwrite, verbose
            )

        paths: list[Path] = []
        problems: list[str] = []
        with self._status(verbose, "Downloading parts of files") as tell:
            for number, (row, models) in enumerate(files, 1):
                tell(f"{number} of {len(files)}: {row['filename']}")
                places = {m: m._part_path(row["source"], sel) for m in models}
                missing = [
                    m for m, path in places.items() if overwrite or not path.is_file()
                ]
                try:
                    if missing:
                        ds = read(row, missing, sel, max_workers=max_workers)
                        for model in missing:
                            one = ds.sel(time=[model.date], step=[model._lead])
                            write(finish(one), places[model])
                except HerbieError as error:
                    if errors == "raise":
                        raise
                    problems.append(f"{row['filename']}: {error}")
                    continue
                paths += places.values()
        self._say_missing(problems, paths)
        if verbose:
            console.print(
                f"[bold green]✓ Done[/bold green] {plural(len(paths), 'file')} "
                f"→ [yellow]{paths[0].parent}[/yellow]"
            )
        return paths

    def _get_whole(
        self,
        rows: Sequence[dict[str, Any]],
        errors: OnError,
        max_workers: int,
        overwrite: bool,
        verbose: bool,
    ) -> list[Path]:
        """Download original files, several at the same time."""
        from herbie.v2._download import download_file

        first = self.objects[0]

        def get(row: dict[str, Any]) -> Path | HerbieError:
            path = first._whole_path(row["source"])
            size = row["end_byte"] + 1
            if path.is_file() and path.stat().st_size == size and not overwrite:
                return path
            try:
                return download_file(
                    row["source"],
                    path,
                    max_workers=max_workers if len(rows) == 1 else 2,
                    verbose=verbose and len(rows) == 1,
                )
            except HerbieError as error:
                return error

        with (
            self._status(verbose and len(rows) > 1, f"Downloading {len(rows)} files"),
            ThreadPoolExecutor(max_workers=max_workers) as pool,
        ):
            results = list(pool.map(get, rows))
        paths = [result for result in results if isinstance(result, Path)]
        failed = [result for result in results if isinstance(result, HerbieError)]
        if failed and (errors == "raise" or not paths):
            raise failed[0]
        self._say_missing([str(error) for error in failed], paths)
        return paths

    @contextlib.contextmanager
    def _status(self, verbose: bool, text: str):
        """Show what is being done, if wanted."""
        if not verbose:
            yield lambda _: None
            return
        text = f"[cyan]{self.model_cls.MODEL_NAME}: {text}"
        with console.status(text) as status:
            yield lambda more: status.update(f"{text}, {more}")

    def _say_missing(self, problems: Sequence[str], paths: Sequence[Any]) -> None:
        if problems and not paths:
            raise SourceUnavailableError("\n".join(problems[:5]))
        if problems:
            more = f"\n  … and {len(problems) - 5} more" if len(problems) > 5 else ""
            warnings.warn(
                f"{plural(len(problems), 'file')} could not be read:\n  "
                + "\n  ".join(problems[:5])
                + more,
                UserWarning,
                stacklevel=4,
            )

    # ── xarray ─────────────────────────────────────────────────────────────

    def xarray(
        self,
        search: Fields | None = None,
        *,
        sel: Selection | None = None,
        errors: OnError = "warn",
        max_workers: int = 10,
        overwrite: bool | None = None,
        verbose: bool | None = None,
        unique_fields: bool = False,
        translate: bool = True,
        **unknown: Any,
    ) -> xr.Dataset | xr.DataTree:
        """
        Read the data of every object into memory, as one Dataset.

        Several runs become the dimension ``time``, and several lead times the
        dimension ``step``. The parameters are those of :meth:`download`.
        """
        refuse_unknown(unknown)
        first = self.objects[0]
        verbose = first.verbose if verbose is None else verbose
        overwrite = first.overwrite if overwrite is None else overwrite
        files = self._wanted(search, errors, max_workers)
        self._refuse_too_much(files, search, whole=False)
        if not (sel or first.REMOTE_READ):
            saved = self._get_whole(
                [row for row, _ in files], errors, max_workers, overwrite, verbose
            )
            here = set(saved)
            files = [
                item for item in files if first._whole_path(item[0]["source"]) in here
            ]

        pieces: dict[tuple, list[xr.Dataset]] = {}
        problems: list[str] = []

        def get(item: tuple[dict[str, Any], list[NetCDFModel]]) -> Any:
            try:
                return read(*item, sel, max_workers=max_workers)
            except HerbieError as error:
                if errors == "raise":
                    raise
                return error

        # Large files already have many requests each, so only a few at once.
        with (
            self._status(verbose, f"Reading {plural(len(files), 'file')}"),
            ThreadPoolExecutor(max_workers=3 if first.REMOTE_READ else 8) as pool,
        ):
            for (row, _), result in zip(files, pool.map(get, files), strict=True):
                if isinstance(result, HerbieError):
                    problems.append(f"{row['filename']}: {result}")
                else:
                    # The same name can be on other levels in another product.
                    key = (row["variable"], row.get("level"))
                    pieces.setdefault(key, []).append(result)
        self._say_missing(problems, list(pieces))
        return merge([join_times(parts) for parts in pieces.values()])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def refuse_unknown(options: Mapping[str, Any]) -> None:
    """Explain why an option of the GRIB models does not work here."""
    if not options:
        return
    name = next(iter(options))
    if name in ("write_to", "partition_by"):
        raise ValueError(
            f"{name}= is for GRIB files, which can be joined. NetCDF files cannot; "
            "use H.xarray(...).to_netcdf(path) to write one file."
        )
    if name == "preprocess":
        raise ValueError(
            "preprocess= is only for models with GRIB files. Here sel= chooses a region, "
            "as in sel={'latitude': slice(42, 37)}, and only that part is read."
        )
    if name in ("engine", "backend_kwargs", "remove_file", "remove_grib"):
        raise ValueError(f"{name}= is only for models with GRIB files.")
    raise TypeError(f"Unknown option {name!r}.")


def list_or_error(source: BucketSource) -> dict[str, int] | HerbieError:
    """List the files at a source."""
    try:
        return list_all(source.bucket, source.prefix)
    except HerbieError as error:
        return error


def selection_key(sel: Selection) -> str:
    """Return a short text that is always the same for the same selection."""

    def plain(value: Any) -> Any:
        if isinstance(value, slice):
            return ["slice", plain(value.start), plain(value.stop), plain(value.step)]
        if isinstance(value, Iterable):
            return [plain(item) for item in value]
        return None if value is None else float(value)

    text = repr(sorted((name, plain(value)) for name, value in sel.items()))
    return hashlib.blake2b(text.encode(), digest_size=4).hexdigest()


def read(
    row: Mapping[str, Any],
    models: Sequence[NetCDFModel],
    sel: Selection | None,
    *,
    max_workers: int = 8,
) -> xr.Dataset:
    """
    Read the times of *models* from one file, into memory.

    The result has the dimensions ``time`` and ``step``, even if they have only
    one value.
    """
    import numpy as np
    import xarray as xr

    from herbie.v2 import _grid
    from herbie.v2._hdf5 import open_hdf5

    first = models[0]
    whole = first._whole_path(row["source"])
    size = row["end_byte"] + 1
    is_here = whole.is_file() and whole.stat().st_size == size
    location = str(whole) if is_here else row["source"]
    dates = sorted({model.date for model in models})
    leads = sorted({model._lead for model in models})

    with open_hdf5(location, size) as opened, warnings.catch_warnings():
        # Times far in the past or future are of no concern here.
        warnings.simplefilter("ignore", xr.SerializationWarning)
        raw = xr.open_dataset(
            xr.backends.H5NetCDFStore(opened.file), decode_timedelta=True
        )
        native = _grid.main_variable(raw)
        places: dict[str, Any] = {}

        run_dim, lead_dim = first._time_dims()
        if run_dim is not None:
            places[run_dim] = find_times(raw[run_dim].values, dates, row, first)
        if lead_dim is not None:
            hours = [lead / timedelta(hours=1) for lead in leads]
            places[lead_dim] = _grid.exactly(raw[lead_dim].values, hours, "step")
        if run_dim is None and lead_dim is None:
            check_time(raw, first)

        ds, renamed = _grid.arrange(raw, native, str(row["variable"]))
        chosen, longitudes = _grid.find_places(ds, sel or {})
        back = {new: old for old, new in renamed.items()}
        places |= {back.get(name, name): found for name, found in chosen.items()}

        dims = raw[native].dims
        numbers = [
            np.atleast_1d(places.get(dim, np.arange(raw.sizes[dim]))) for dim in dims
        ]
        opened.prefetch(native, [list(along) for along in numbers])
        ds = ds.isel(
            {renamed.get(k, k): _grid.as_index(v) for k, v in places.items()}
        ).load()
        opened.forget()

    if longitudes is not None:
        ds = ds.assign_coords(
            longitude=ds["longitude"].copy(data=longitudes.astype("float64"))
        )
    ds = ds.drop_vars(
        [n for n in ("time", "step", run_dim, lead_dim) if n in ds.coords and n],
    )
    ds = ds.rename(
        {
            old: new
            for old, new in ((run_dim, "time"), (lead_dim, "step"))
            if old in ds.dims
        }
    )
    ds = ds.expand_dims([name for name in ("time", "step") if name not in ds.dims])
    ds = ds.assign_coords(
        time=np.array(dates, "datetime64[ns]"), step=np.array(leads, "timedelta64[ns]")
    )
    variable = ds[str(row["variable"])]
    others = [d for d in variable.dims if d not in ("time", "step")]
    ds = ds.transpose("time", "step", *others, ...)
    if row.get("statistic"):
        ds[str(row["variable"])].attrs["statistic"] = row["statistic"]
    ds.attrs["herbie_source"] = row["source"]
    return ds


def find_times(
    known: Any, dates: Sequence[datetime], row: Mapping[str, Any], model: NetCDFModel
) -> Any:
    """Return where the dates are in the file."""
    import numpy as np

    wanted = np.array(dates, "datetime64[ns]")
    known = known.astype("datetime64[ns]")
    if len(known) == 1 and row.get("level") == "constant":
        return np.zeros(len(wanted), int)
    places = np.searchsorted(known, wanted).clip(0, len(known) - 1)
    if (wrong := known[places] != wanted).any():
        raise DataNotFoundError(
            f"{row['filename']} does not have {wanted[wrong][0]} for {model!r}."
        )
    return places


def check_time(ds: xr.Dataset, model: NetCDFModel) -> None:
    """Refuse a file that is for another time than its name says."""
    import numpy as np

    if "time" in ds.variables and ds["time"].ndim == 0:
        time = ds["time"].values.astype("datetime64[s]")
        if time != np.datetime64(model.valid_date, "s"):
            raise DataNotFoundError(
                f"The file is for {time}, not for {model.valid_date} as in {model!r}."
            )


def join_times(parts: Sequence[xr.Dataset]) -> xr.Dataset:
    """Join one variable at different times."""
    import xarray as xr

    def concat(items: list[xr.Dataset], dim: str) -> xr.Dataset:
        if len(items) == 1:
            return items[0]
        items = sorted(items, key=lambda ds: ds[dim].values[0])
        return xr.concat(
            items,
            dim=dim,
            data_vars="minimal",
            coords="minimal",
            compat="override",
            join="outer",
            combine_attrs="override",
        )

    same_steps: dict[tuple, list[xr.Dataset]] = {}
    for ds in parts:
        same_steps.setdefault(tuple(ds["step"].values.tolist()), []).append(ds)
    return concat([concat(items, "time") for items in same_steps.values()], "step")


def merge(parts: Sequence[xr.Dataset]) -> xr.Dataset | xr.DataTree:
    """Put different variables together, as far as they have the same grid."""
    import xarray as xr

    groups: list[xr.Dataset] = []
    for ds in parts:
        for number, group in enumerate(groups):
            shared = [name for name in ds.dims if name in group.dims]
            same_grid = all(ds[name].equals(group[name]) for name in shared)
            if same_grid and not set(ds.data_vars) & set(group.data_vars):
                groups[number] = xr.merge(
                    [group, ds], compat="override", combine_attrs="drop_conflicts"
                )
                break
        else:
            groups.append(ds)
    done = [finish(group) for group in groups]
    if len(done) == 1:
        return done[0]
    names = ["__".join(str(n) for n in list(ds.data_vars)[:3]) for ds in done]
    return xr.DataTree.from_dict(
        {
            name if names.count(name) == 1 else f"{name}_{number}": ds
            for number, (name, ds) in enumerate(zip(names, done, strict=True), 1)
        }
    )


def finish(ds: xr.Dataset) -> xr.Dataset:
    """Add the valid time, and drop dimensions with only one time."""
    from herbie.v2 import _grid

    ds = ds.squeeze([name for name in ("time", "step") if ds.sizes.get(name) == 1])
    ds = ds.assign_coords(valid_time=ds["time"] + ds["step"])
    ds["time"].attrs = {
        "standard_name": "forecast_reference_time",
        "long_name": "initial time of forecast",
    }
    ds["step"].attrs = {
        "standard_name": "forecast_period",
        "long_name": "time since forecast_reference_time",
    }
    ds["valid_time"].attrs = {"standard_name": "time", "long_name": "time"}
    return _grid.add_positions(ds)


def write(ds: xr.Dataset, path: Path) -> None:
    """Save a part of a file, compressed. It only appears once it is complete."""
    path.parent.mkdir(parents=True, exist_ok=True)
    ds = ds.drop_encoding()
    encoding = {
        name: {"zlib": True, "complevel": 4, "shuffle": True}
        for name in ds.data_vars
        if ds[name].ndim
    }
    # Another program can save the same part at this moment.
    part = path.with_name(f"{path.name}.{uuid4().hex[:8]}.part")
    try:
        ds.to_netcdf(part, engine="h5netcdf", encoding=encoding)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
