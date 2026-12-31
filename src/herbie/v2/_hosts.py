"""
Where the data servers are.

Templates name a host here instead of spelling out its address::

    return mirrors(
        f"rap.{d:%Y%m%d}/rap.t{d:%H}z.awp130pgrbf{step:02d}.grib2",
        {"aws": aws("noaa-rap-pds"), "nomads": f"{NOMADS}/rap/prod"},
    )
"""

from __future__ import annotations

from collections.abc import Mapping

from herbie.v2._sources import GribSource, Source

NOMADS = "https://nomads.ncep.noaa.gov/pub/data/nccf/com"
FTPPRD = "https://ftpprd.ncep.noaa.gov/data/nccf/com"


def aws(bucket: str, region: str = "") -> str:
    """Return the address of a public Amazon S3 bucket."""
    return f"https://{bucket}.s3.{region + '.' if region else ''}amazonaws.com"


def google(bucket: str) -> str:
    """Return the address of a public Google Cloud Storage bucket."""
    return f"https://storage.googleapis.com/{bucket}"


def azure(account: str, container: str) -> str:
    """Return the address of a public Azure Blob Storage container."""
    return f"https://{account}.blob.core.windows.net/{container}"


def mirrors(
    path: str,
    hosts: Mapping[str, str],
    *,
    index: list[str] | None = None,
    kind: type[GribSource] = GribSource,
) -> dict[str, Source]:
    """
    Return one source for each host that has the same *path*.

    Parameters
    ----------
    path
        Path of the GRIB file below each address.
    hosts
        ``{source name: address}``, best source first.
    index
        Endings of the index file name; the default depends on *kind*. An
        empty list means that no index is published.
    kind
        ``GribSource`` for NOAA, ``EccodesGribSource`` for ECMWF.
    """
    sources: dict[str, Source] = {}
    for name, address in hosts.items():
        source = kind(f"{address}/{path}")
        if index is not None:
            source.index_suffixes = index
        sources[name] = source
    return sources
