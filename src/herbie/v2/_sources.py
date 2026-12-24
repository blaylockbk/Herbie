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

ZarrSource
    A Zarr store accessible via a URL (``s3://``, ``gs://``, ``https://``).
    No index file; the inventory is inferred from the Zarr metadata.

DirectorySource
    A web directory where *each file* holds a single GRIB message.
    Inventory is built by scraping the directory listing and parsing
    filenames with a regex.  Used for Canadian MSC models (HRDPS, RDPS,
    GDPS) and some Navy products.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

# ---------------------------------------------------------------------------
# GRIB2 sources
# ---------------------------------------------------------------------------

IndexStyle = Literal["wgrib2", "eccodes"]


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

    index_style: IndexStyle = "wgrib2"
    """Format of the index: ``wgrib2 -s`` output or ECMWF's JSON lines."""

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
    index_style: IndexStyle = "eccodes"
    index_replaces_extension: bool = True


# ---------------------------------------------------------------------------
# Zarr catalog entry  (used by HerbieModel.from_zarr())
# ---------------------------------------------------------------------------


@dataclass
class ZarrCatalogEntry:
    """
    Descriptor for a cloud Zarr dataset accessible via ``from_zarr()``.

    Unlike ``ZarrSource`` (which plugs into the GRIB source-priority chain),
    this is for multi-date or variable-specific Zarr stores where the
    normal ``date`` / ``step`` constructor arguments do not apply.

    Parameters
    ----------
    url
        Canonical store URL shown in ``list_zarr_sources()`` output.
        For ``store_factory``-backed stores this is display-only.
    description
        One-line human description including time range and dimensions.
    time_dim
        Name of the initialisation-time dimension (``'time'`` for analysis
        stores, ``'init_time'`` for forecast stores).
    lead_time_dim
        Name of the lead-time / forecast-step dimension, or ``None`` for
        analysis stores with no lead-time.
    consolidated
        Whether the store has a consolidated ``.zmetadata`` file.
    open_kwargs
        Passed to ``xr.open_zarr`` (e.g. ``{"chunks": "auto"}``).
    storage_options
        ``fsspec`` storage options (e.g. ``{"anon": True}`` for public S3).
    store_factory
        Optional ``(**kwargs) -> store | xr.Dataset`` callable.  When set,
        it is called with any extra keyword arguments passed to
        ``from_zarr()`` (e.g. ``date=``, ``variable=``, ``level=``).

        * If it returns an ``xr.Dataset``, that dataset is returned
          directly (useful for complex multi-group stores like Utah
          hrrrzarr that require ``open_mfdataset``).
        * If it returns anything else it is treated as a zarr store and
          passed to ``xr.open_zarr``.
    """

    url: str
    description: str
    time_dim: str = "time"
    lead_time_dim: str | None = None
    consolidated: bool = True
    open_kwargs: dict = field(default_factory=dict)
    storage_options: dict = field(default_factory=dict)
    store_factory: Callable | None = None


# ---------------------------------------------------------------------------
# Zarr source
# ---------------------------------------------------------------------------


@dataclass
class ZarrSource:
    """A cloud-native Zarr store."""

    url: str
    """Store URL, e.g. ``s3://noaa-hrrr-bdp-pds/hrrr.zarr`` or a GCS path."""

    consolidated: bool = True
    """Whether the Zarr store has a consolidated ``.zmetadata`` file."""

    open_kwargs: dict = field(default_factory=dict)
    """Extra keyword arguments forwarded to ``xarray.open_zarr``."""

    storage_options: dict = field(default_factory=dict)
    """``fsspec`` storage options (credentials, endpoint URL, etc.)."""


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

    index_style: Literal["directory"] = "directory"


# ---------------------------------------------------------------------------
# Type alias
# ---------------------------------------------------------------------------

Source = GribSource | ZarrSource | DirectorySource
ZarrCatalog = dict[tuple[str, str], ZarrCatalogEntry]
