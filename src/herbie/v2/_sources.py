"""
Source descriptors for Herbie v2.

Each descriptor tells the base class *how* to access data from a given
remote source: what URL to fetch, how to find the index, and how to
interpret it.  Model subclasses return a ``dict[str, Source]`` from their
``_build_sources()`` method; the base class consumes these without knowing
the specifics of each model.

Supported source types
----------------------
GribSource
    A GRIB2 file served over HTTP/HTTPS with a companion ``.idx`` or
    ``.index`` inventory file (the overwhelmingly common case for NOAA
    and ECMWF open-data).

EccodesGribSource
    A GribSource preset for ECMWF IFS/AIFS, whose index uses JSON lines
    instead of the wgrib2 format and replaces the file extension.

LocalSource
    A GRIB file on this computer or a network drive, such as the output of your
    own model.

DirectorySource
    A web directory where *each file* holds a single GRIB message.
    Inventory is built by scraping the directory listing and parsing
    filenames with a regex.  Used for Canadian MSC models (HRDPS, RDPS,
    GDPS) and the archive of the Navy's NAVGEM.

BucketSource
    Files in an Amazon S3 bucket that start with the same text, one for each
    variable. Used for models with NetCDF files; see ``_netcdf.py``.
"""

from __future__ import annotations

import re
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path, PureWindowsPath
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import xarray as xr

# ---------------------------------------------------------------------------
# GRIB2 sources
# ---------------------------------------------------------------------------


@dataclass
class GribSource:
    """A remote GRIB2 file accessible via HTTP/HTTPS."""

    url: str
    """Full URL to the GRIB2 file."""

    index_suffixes: list[str] = field(default_factory=lambda: [".idx"])
    """
    Endings of the index file name, tried in order. An empty list means that
    no index is published.
    """

    index_replaces_extension: bool = False
    """
    How an index name is made from the GRIB name.

    False: ``x.grib2`` has the index ``x.grib2.idx`` (NOAA).
    True: ``x.grib2`` has the index ``x.index`` (ECMWF).
    """

    @property
    def index_urls(self) -> list[str]:
        """Full URLs where the index may be, in the order they are tried."""
        stem = self.url
        if self.index_replaces_extension:
            folder, _, name = self.url.rpartition("/")
            stem = f"{folder}/{name.rpartition('.')[0] or name}"
        return [stem + suffix for suffix in self.index_suffixes]


@dataclass
class EccodesGribSource(GribSource):
    """A GRIB2 file published by ECMWF, with a JSON-lines ``.index``."""

    index_suffixes: list[str] = field(default_factory=lambda: [".index"])
    index_replaces_extension: bool = True


@dataclass
class LocalSource(GribSource):
    """
    A GRIB file on this computer, or on a drive that it can use.

    ``LocalSource("/data/wrf/2026122012/wrf_d02_f06.grib2")``

    The file is used where it is. Herbie never changes it or writes next to it:
    selected fields are saved in ``save_dir``. An index is used if there is one,
    and otherwise the fields are read from the file itself.
    """

    index_suffixes: list[str] = field(default_factory=lambda: [".idx", ".index"])

    def __post_init__(self) -> None:
        """Write the path in full, as the folder that Python works in can change."""
        self.url = str(Path(self.url).expanduser().absolute())

    @property
    def path(self) -> Path:
        """Where the file is."""
        return Path(self.url)

    @property
    def index_urls(self) -> list[str]:
        """Paths where the index may be, in the order they are tried."""
        path = self.path
        stem = path.with_suffix("") if self.index_replaces_extension else path
        return [f"{stem}{suffix}" for suffix in self.index_suffixes]


# ---------------------------------------------------------------------------
# Zarr catalog entry  (used by HerbieModel.from_zarr())
# ---------------------------------------------------------------------------


@dataclass
class ZarrCatalogEntry:
    """
    Descriptor for a cloud Zarr dataset accessible via ``from_zarr()``.

    It is for stores with many dates, or with one variable, where the usual
    arguments ``date`` and ``step`` do not apply.

    Parameters
    ----------
    url
        Canonical store URL shown in ``list_zarr_sources()`` output.
        For ``store_factory``-backed stores this is display-only.
    description
        One-line human description including time range and dimensions.
    consolidated
        Whether the store has a consolidated ``.zmetadata`` file.
    open_kwargs
        Passed to ``xr.open_zarr`` (e.g. ``{"chunks": "auto"}``).
    storage_options
        ``fsspec`` storage options (e.g. ``{"anon": True}`` for public S3).
    store_factory
        Function that opens the store, if ``xr.open_zarr(url)`` is not enough.
        It gets the extra keyword arguments of ``from_zarr()``, such as
        ``date=``, ``variable=`` and ``level=``, and returns a Dataset.
    """

    url: str
    description: str
    consolidated: bool = True
    open_kwargs: dict = field(default_factory=dict)
    storage_options: dict = field(default_factory=dict)
    store_factory: Callable[..., xr.Dataset] | None = None


def dynamical_zarr_source(dataset_id: str, description: str) -> ZarrCatalogEntry:
    """Open a dynamical.org dataset by its catalog ID."""

    def open_store(**kwargs: Any) -> xr.Dataset:
        try:
            catalog = import_module("dynamical_catalog")
        except ModuleNotFoundError as error:
            if error.name != "dynamical_catalog":
                raise
            raise ImportError(
                "dynamical.org Zarr stores need Python 3.12 or newer and "
                '`pip install "herbie-data[v2,zarr]"`.'
            ) from error
        with warnings.catch_warnings():
            if "chunks" not in kwargs:
                warnings.filterwarnings("ignore", "The specified chunks separate")
                kwargs["chunks"] = "auto"
            return catalog.open(dataset_id, **kwargs)

    return ZarrCatalogEntry(
        url=f"https://dynamical.org/catalog/{dataset_id}/",
        description=description,
        store_factory=open_store,
    )


# ---------------------------------------------------------------------------
# Directory source  (one GRIB message per file — Canadian/Navy models)
# ---------------------------------------------------------------------------


@dataclass
class DirectorySource:
    """
    A web directory where each file contains one GRIB message.

    Inventory is built by scraping the HTML directory listing and parsing
    each filename with ``file_pattern``.  ``parse_metadata`` receives the
    matched filename and returns a dict of metadata that becomes one row
    in the inventory DataFrame.
    """

    url: str
    """URL of the directory listing (ends with ``/``)."""

    file_pattern: str
    """
    Regex applied to each filename in the directory listing.
    Named groups are captured as metadata columns.  Unmatched filenames
    are silently ignored.

    Example for HRDPS::

        r"(?P<date>\\d{8}T\\d{2}Z)_MSC_HRDPS_(?P<variable>\\w+)_"
        r"(?P<level>[\\w.-]+)_RLatLon(?P<res>[\\d.]+)_PT(?P<step>\\d+)H\\.grib2$"
    """

    parse_metadata: Callable[[str], dict] | None = None
    """
    Optional callable ``(filename: str) -> dict`` for richer parsing
    beyond what named regex groups provide (e.g. unit conversions,
    level standardisation).  If *None* the regex named groups alone are
    used.
    """

    suffix: str = ".grib2"
    """Ending of the local file into which the fields are joined."""

    listing: str = ""
    """
    Where the names of the files are, if not in the listing itself: a file in the
    folder, or a query such as ``?P=*_006_*``, with which Apache lists fewer files.
    """


# ---------------------------------------------------------------------------
# Bucket source  (NetCDF models)
# ---------------------------------------------------------------------------


@dataclass
class BucketSource:
    """
    Files in a public Amazon S3 bucket whose names start with *prefix*.

    The inventory has one row for each file. It is made from the names.
    """

    bucket: str
    """Address of the bucket."""

    prefix: str
    """What the names start with, including their folders."""

    file_pattern: str
    """
    Regex for the name without its folders. Named groups become columns, and
    ``variable`` is required. Files that do not match are left out.
    """

    parse_metadata: Callable[[dict[str, str]], dict[str, Any] | None] | None = None
    """
    Turns the named groups into the columns. None as its answer leaves the file
    out, for example because it is for another time.
    """

    @property
    def url(self) -> str:
        """Address that the files start with."""
        return f"{self.bucket}/{self.prefix}"

    def read_name(self, name: str) -> dict[str, Any] | None:
        """Return the columns for a file, or None if it is another kind of file."""
        match = re.fullmatch(self.file_pattern, name.rpartition("/")[2])
        if match is None:
            return None
        groups = match.groupdict()
        return self.parse_metadata(groups) if self.parse_metadata else groups


# ---------------------------------------------------------------------------
# Names of local files
# ---------------------------------------------------------------------------


def safe_name(path: str) -> str:
    """
    Return the path of an address as one below the folder for downloads.

    Parts of it come from options and from lists of files on a server, so it must not
    lead to another folder, on any system.
    """
    name = path.strip("/")
    if ".." in re.split(r"[/\\]", name) or PureWindowsPath(name).anchor:
        raise ValueError(f"{path!r} would be saved outside the folder for downloads.")
    return name


# ---------------------------------------------------------------------------
# Type alias
# ---------------------------------------------------------------------------

Source = GribSource | DirectorySource | BucketSource
