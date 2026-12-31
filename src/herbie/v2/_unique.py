"""
Find fields that several products of a model have in common.

The surface and pressure files of the HRRR, for instance, share about 160 fields.
Their description in the index is not enough to tell: the same words stand for
different data if the products have other grids (GFS at 0.25° and 0.5°), come from
other models (HIRESW) or are other statistics (UVI with and without clouds).

The size gives them away. A field that was copied to another file has exactly the
same number of bytes, and fields with other values almost never do. Two things
could still go wrong, so sizes only count if the files as a whole agree:

- A field with one value everywhere, such as no hail, is tiny on every grid.
- A few sizes among hundreds can be equal by chance.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

import polars as pl

_NO_DESCRIPTION = {
    "grib_message",
    "submessage",
    "start_byte",
    "end_byte",
    "source",
    "filename",
    "product",
}
_TINY = 1_000
"""Fields with fewer bytes may be constant, and say nothing about the grid."""
_AGREE = 0.5
"""
The part of the shared fields that must have equal sizes.

In December 2026 it was 0.8 or more for products with common fields, and next to
0 for all others.
"""


def _with_key(df: pl.DataFrame) -> pl.DataFrame:
    """Return the description of each field as one text, its place and its size."""
    parts = [
        pl.lit(f"{name}=")
        # Polars cannot write a duration as text with a cast.
        + (pl.col(name).cast(pl.Int64) if dtype == pl.Duration else pl.col(name)).cast(
            pl.String
        )
        for name, dtype in df.schema.items()
        if name not in _NO_DESCRIPTION
    ]
    return df.select(
        pl.concat_str(parts, separator="\n", ignore_nulls=True).alias("key"),
        "start_byte",
        (pl.col("end_byte") - pl.col("start_byte") + 1).alias("size"),
    )


def _have_common_fields(one: pl.DataFrame, other: pl.DataFrame) -> bool:
    """Return True if most fields with the same description have the same size."""
    shared = one.join(other, on="key").filter(
        pl.max_horizontal("size", "size_right") >= _TINY,
        pl.col("size").is_not_null() & pl.col("size_right").is_not_null(),
    )
    if shared.is_empty():
        return False
    return (shared["size"] == shared["size_right"]).sum() >= _AGREE * shared.height


def find_repeats(
    files: Sequence[tuple[pl.DataFrame, pl.DataFrame]],
    file_size: Callable[[int], int | None],
) -> list[pl.Series]:
    """
    Tell which selected fields are also selected in an earlier file.

    Parameters
    ----------
    files
        The whole inventory of each file and the rows selected from it. The files
        must be for the same run, lead time and options, except the product.
    file_size
        Returns the size of the file at a position in *files*. An index does not
        tell where the last field ends, so it is only asked if that matters.

    Returns
    -------
    list[polars.Series]
        For each file, True for the selected rows that are repeats. All fields in
        a GRIB message have the same value, as they cannot be separated.
    """
    known = [_with_key(whole) for whole, _ in files]
    chosen = [_with_key(rows) for _, rows in files]
    for i, keys in enumerate(known):
        last = keys.filter(pl.col("size").is_null())
        others = [other for j, other in enumerate(known) if j != i]
        # Files with one field each have no sizes at all.
        if last["start_byte"].n_unique() != 1 or not any(
            last["key"].is_in(other["key"].implode()).any() for other in others
        ):
            continue
        if (total := file_size(i)) is not None:
            size = pl.coalesce("size", total - pl.col("start_byte"))
            known[i] = keys.with_columns(size.alias("size"))
            chosen[i] = chosen[i].with_columns(size.alias("size"))

    repeats: list[pl.Series] = []
    for i, rows in enumerate(chosen):
        repeated = pl.repeat(False, rows.height, eager=True)
        for j in range(i):
            if _have_common_fields(known[j], known[i]):
                earlier = pl.struct(
                    chosen[j].filter(pl.col("size").is_not_null())["key", "size"]
                )
                repeated |= rows.select(
                    pl.struct("key", "size").is_in(earlier.implode())
                ).to_series()
        repeats.append(
            rows.select(repeated.alias("repeated"), "start_byte")
            .select(pl.col("repeated").all().over("start_byte"))
            .to_series()
        )
    return repeats
