"""
The table that ``H.inventory()`` returns, and using a table to choose fields.

It is a Polars DataFrame that remembers which files it is about, so the fields
that are left after filtering it can be downloaded or opened::

    H.inventory().filter(pl.col("level") == "500 mb").download()

Polars makes a plain DataFrame in most of its methods. Those that people use to
choose rows are repeated here, to keep the files. For any other way to make a
table there is ``H.download(table)``.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import polars as pl

from herbie.v2._errors import DataNotFoundError
from herbie.v2._inventory import Search
from herbie.v2._sources import BucketSource, DirectorySource

if TYPE_CHECKING:
    import xarray as xr

    from herbie.v2._base import HerbieModel
    from herbie.v2._collection import HerbieCollection
    from herbie.v2._contents import Contents
    from herbie.v2._plot import Plots

Fields = Search | pl.DataFrame
"""What can choose fields: a search, or rows of an inventory."""


class Inventory(pl.DataFrame):
    """
    The fields of one or more files, as a Polars DataFrame.

    Everything that Polars can do with a DataFrame works. Besides, the fields
    in the table can be used directly, for example after filtering it::

        few = H.inventory().filter(pl.col("variable") == "TMP").head(3)
        few.contents()
        few.download()
        few.write_grib("few.grib2")
        ds = few.xarray()
        few.plot()

    Only the rows matter. Their order does not: fields are always in the order
    of the files. Methods that make another kind of table, such as
    ``group_by().agg()`` or ``pl.concat()``, return a plain DataFrame. If it
    still has the columns ``source`` and ``start_byte``, use
    ``H.download(table)``.
    """

    _files: HerbieModel | HerbieCollection | None = None

    def __init__(
        self,
        data: Any = None,
        *args: Any,
        files: HerbieModel | HerbieCollection | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(data, *args, **kwargs)
        self._files = files

    def _keep(self, df: pl.DataFrame) -> Inventory:
        """Return *df* as a table about the same files."""
        return Inventory(df, files=self._files)

    # ── Using the fields ───────────────────────────────────────────────────

    def _owner(self, method: str) -> HerbieModel | HerbieCollection:
        if self._files is None:
            raise ValueError(
                "This table no longer knows which files it is about. Give it to "
                f"the object it came from, as in H.{method}(table)."
            )
        return self._files

    def contents(self, **options: Any) -> Contents:
        """List the variables in this table, with levels and sizes."""
        return self._owner("contents").contents(self, **options)

    def download(self, **options: Any) -> Path | list[Path]:
        """
        Download the fields in this table.

        The same as ``H.download(table)``, and with the same options. If no
        field was left out, the whole file is downloaded.

        Returns
        -------
        Path or list[Path]
            The local file, or a list of them if ``H`` is about several files.
        """
        return self._owner("download").download(self, **options)

    def write_grib(self, path: Path | str, **options: Any) -> Path | list[Path]:
        """
        Write the fields in this table to a new GRIB file.

        The same as ``H.write_grib(path, table)``, and with the same options,
        such as ``partition_by`` and ``overwrite``.
        """
        return self._owner("write_grib").write_grib(path, self, **options)

    def xarray(
        self, **options: Any
    ) -> xr.Dataset | xr.DataTree | list[xr.Dataset | xr.DataTree]:
        """
        Open the fields in this table with xarray, downloading them if needed.

        The same as ``H.xarray(table)``, and with the same options.
        """
        return self._owner("xarray").xarray(self, **options)

    def plot(self, **options: Any) -> Plots:  # ty: ignore[incompatible-property-override]
        """
        Draw a map for each field in this table, downloading them if needed.

        The same as ``H.plot(table)``, and with the same options::

            H.inventory("TMP").filter(pl.col("level") == "500 mb").plot(places=True)

        This takes the place of ``DataFrame.plot`` of Polars. For a chart of the table
        itself, use ``pl.DataFrame(table).plot``.
        """
        return self._owner("plot").plot(self, **options)

    # ── Polars methods that keep the files ─────────────────────────────────
    # They have no docstring here, so that editors show the one of Polars.

    def __getitem__(self, key: Any) -> Any:
        found = super().__getitem__(key)
        return self._keep(found) if isinstance(found, pl.DataFrame) else found

    def bottom_k(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().bottom_k(*args, **kwargs))

    def clone(self) -> Inventory:
        return self._keep(super().clone())

    def drop(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().drop(*args, **kwargs))

    def drop_nulls(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().drop_nulls(*args, **kwargs))

    def filter(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().filter(*args, **kwargs))

    def head(self, n: int = 5) -> Inventory:
        return self._keep(super().head(n))

    def join(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().join(*args, **kwargs))

    def limit(self, n: int = 5) -> Inventory:
        return self._keep(super().limit(n))

    def remove(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().remove(*args, **kwargs))

    def reverse(self) -> Inventory:
        return self._keep(super().reverse())

    def sample(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().sample(*args, **kwargs))

    def select(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().select(*args, **kwargs))

    def slice(self, offset: int, length: int | None = None) -> Inventory:
        return self._keep(super().slice(offset, length))

    def sort(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().sort(*args, **kwargs))

    def tail(self, n: int = 5) -> Inventory:
        return self._keep(super().tail(n))

    def top_k(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().top_k(*args, **kwargs))

    def unique(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().unique(*args, **kwargs))

    def with_columns(self, *args: Any, **kwargs: Any) -> Inventory:
        return self._keep(super().with_columns(*args, **kwargs))


# ---------------------------------------------------------------------------
# Rows as a search
# ---------------------------------------------------------------------------


def check_table(table: pl.DataFrame) -> None:
    """Refuse a table that does not say which fields it is about."""
    missing = [c for c in ("source", "start_byte") if c not in table.columns]
    if missing:
        raise ValueError(
            f"The table has no column {' and '.join(map(repr, missing))}, so it does "
            "not say where its fields are. Keep the columns 'source' and "
            "'start_byte' of H.inventory()."
        )
    if table.is_empty():
        raise DataNotFoundError(
            "The table has no rows, so there are no fields to use. Look at "
            "H.inventory() to see what is available."
        )


def is_about(model: HerbieModel) -> pl.Expr:
    """
    Return which rows of a table are about the file of *model*.

    All its sources are copies of one file, so it does not matter which of them
    was used for the table, or if the file has been downloaded since.
    """
    files = [str(model.local_path)]
    rows = pl.lit(False)
    for source in model._all_sources.values():
        if isinstance(source, DirectorySource):
            # Each field is a file in this folder.
            rows |= pl.col("source").str.starts_with(source.url.rstrip("/") + "/")
        elif isinstance(source, BucketSource):
            rows |= pl.col("source").str.starts_with(source.url)
        else:
            files.append(source.url)
    return rows | pl.col("source").is_in(files)


def as_search(rows: pl.DataFrame, model: HerbieModel) -> pl.Expr | None:
    """
    Return a search that finds *rows* in the file of *model*.

    It is None if they are all the fields in the file.
    """
    index = model._index_df
    # The folder can be another one if the table was made with another source.
    name = pl.col("source").str.split("/").list.last()
    keys: list[pl.Expr] = [pl.col("start_byte")]
    if "filename" in index.columns:
        keys = [name.alias("name")]
    elif "submessage" in index.columns and "submessage" in rows.columns:
        # Several fields can be packed in one message.
        keys.append(pl.col("submessage"))

    wanted = rows.select(keys).unique().sort(pl.all())
    known = index.select(keys).unique()
    unknown = wanted.join(known, on=wanted.columns, how="anti", nulls_equal=True)
    if unknown.height:
        raise ValueError(
            f"{unknown.height} of {wanted.height} fields in the table are not in the "
            f"inventory of {model!r}. Make the table again with H.inventory()."
        )
    if wanted.height == known.height:
        return None
    if "name" in wanted.columns:
        return name.is_in(wanted["name"].to_list())
    if "submessage" not in wanted.columns:
        return pl.col("start_byte").is_in(wanted["start_byte"].to_list())
    return pl.any_horizontal(
        pl.col("start_byte").is_in(part["start_byte"].to_list())
        & pl.col("submessage").eq_missing(pl.lit(part["submessage"][0], pl.Int64))
        for part in wanted.partition_by("submessage", maintain_order=True)
    )


def refuse_others(table: pl.DataFrame, models: Sequence[HerbieModel]) -> None:
    """Refuse a table with rows that are not about the files of *models*."""
    others = table.select("source").unique()
    for model in models:
        others = others.filter(~is_about(model))
    if others.height:
        raise ValueError(
            f"The table has fields of other files, such as {others['source'][0]}. "
            "Use the object that made the table, or one for the same model, run, "
            "step and options."
        )
