"""
Find out what is in a GRIB file by reading the file itself.

Normally the index of a file tells this. Scanning also works without one, and
shows whether an index is right.
"""

from __future__ import annotations

import functools
import warnings
from pathlib import Path

import polars as pl
from rich.markup import escape

from herbie.v2 import _http
from herbie.v2._console import console
from herbie.v2._errors import DataNotFoundError, SourceUnavailableError
from herbie.v2._hosts import aws, google
from herbie.v2._inventory import (
    Search,
    filter_inventory,
    read_local_headers,
    read_remote_headers,
    show_search,
    style_of,
)
from herbie.v2._search_map import Translation, suggest


def scan(
    file: str | Path,
    search: Search | None = None,
    *,
    translate: bool = True,
    verbose: bool = True,
) -> pl.DataFrame:
    """
    List the fields in any GRIB file, by reading the file itself.

    It needs no index, and the file need not belong to a model that Herbie
    knows. Of a remote file, only the beginning of each field is read. This
    usually takes some seconds, and a few minutes for thousands of fields. It
    needs GRIB2; local files can also be GRIB1.

    Parameters
    ----------
    file
        Path of a local file, or an address that begins with ``https://``,
        ``s3://`` or ``gs://``. Buckets must be public.
    search, translate
        Which fields to return, as for :meth:`HerbieModel.inventory`.
    verbose
        Show the progress and messages about the search.

    Returns
    -------
    polars.DataFrame
        One row for each field, as from :meth:`HerbieModel.scan`.

    Examples
    --------
    >>> from herbie.v2 import scan
    >>> scan("my_file.grib2")
    >>> scan("s3://noaa-hrrr-bdp-pds/hrrr.20261220/conus/hrrr.t12z.wrfsfcf06.grib2")
    """
    location = _web_address(str(file))
    if _http.is_remote(location):
        known = _http.check(location)
        if known.exists is None:
            raise SourceUnavailableError(f"Could not read {location}: {known.detail}")
        if not known.exists:
            raise DataNotFoundError(f"There is no file {location}: {known.detail}")
    else:
        location = str(Path(location).expanduser())
        known = _http.Check("found")
    df = scan_file(location, known, name=location, verbose=verbose)
    return choose_fields(
        df, search, translate=translate, name=location, verbose=verbose
    )


def _web_address(address: str) -> str:
    """Return the https address of a file in a public bucket."""
    for start, host in (("s3://", aws), ("gs://", google)):
        if address.startswith(start):
            bucket, _, path = address.removeprefix(start).partition("/")
            return f"{host(bucket)}/{path}"
    return address


def scan_file(
    location: str,
    known: _http.Check,
    *,
    name: str,
    verbose: bool,
    save_to: Path | None = None,
) -> pl.DataFrame:
    """Scan a file because the user asked for it, without using a saved result."""
    if not _http.is_remote(location):
        return read_local_headers(Path(location))
    try:
        df = scan_remote(
            location,
            known,
            text=f"Reading the headers in {name}",
            verbose=verbose,
            save_to=save_to,
            overwrite=True,
        )
    except (DataNotFoundError, ValueError) as error:
        raise DataNotFoundError(
            f"The fields in {location} could not be listed: {error}"
        ) from None
    if (
        known.size
        and not _http.is_packed(location)
        and df["end_byte"][-1] >= known.size
    ):
        warnings.warn(
            f"{name} ends before its last field is complete. It may still be "
            "on its way to the server.",
            UserWarning,
            stacklevel=3,
        )
    return df


def scan_remote(
    url: str,
    known: _http.Check,
    *,
    text: str,
    verbose: bool,
    save_to: Path | None,
    overwrite: bool,
) -> pl.DataFrame:
    """List the fields of a remote file, and show *text* with the progress."""
    if known.size is None:
        raise DataNotFoundError("The server does not tell the size of the file.")
    read = functools.partial(
        read_remote_headers,
        url,
        known.size,
        save_to=save_to,
        modified=known.modified,
        overwrite=overwrite,
    )
    if not verbose:
        return read()
    text = f"[dim]{escape(text)}"
    with console.status(text) as status:
        return read(
            progress=lambda count, part: status.update(
                f"{text}: {count} messages, {part:.0%}"
            ),
        )


def choose_fields(
    df: pl.DataFrame,
    search: Search | None,
    *,
    translate: bool,
    name: str,
    verbose: bool,
) -> pl.DataFrame:
    """Return the fields that match, and help the user if there are none."""
    found, translations = filter_inventory(df, search, translate=translate)
    report_translations(translations, name=name, verbose=verbose, stacklevel=4)
    if found.is_empty() and not df.is_empty() and verbose:
        what = escape(show_search(search))
        console.print(f"[yellow]⚠ No fields matched {what}[/yellow]")
        hints = hints_for(df, search)
        for hint in hints:
            console.print(f"  {hint}", markup=False)
        if not hints:
            from herbie.v2._search_help import print_search_help

            print_search_help(style_of(df))
    return found


def report_translations(
    translations: list[Translation], *, name: str, verbose: bool, stacklevel: int
) -> None:
    """Tell the user which other names were used for a search."""
    for item in translations:
        if verbose:
            names = ", ".join(item.names[:6]) + (" …" if item.names[6:] else "")
            console.print(f"[dim]Search translated to[/dim] {names}")
        for note in item.notes:
            # Different units can spoil results, so say so even if quiet.
            warnings.warn(f"{name}: {note}.", UserWarning, stacklevel=stacklevel)


def hints_for(df: pl.DataFrame, search: Search | None) -> list[str]:
    """Suggest other searches for one that matched nothing."""
    items = [search] if isinstance(search, str) else search
    if items is None or isinstance(items, pl.Expr):
        return []
    return [
        hint for item in items if isinstance(item, str) for hint in suggest(df, item)
    ]
