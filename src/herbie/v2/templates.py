"""
Everything needed to write a model template.

    from herbie.v2.templates import GribSource, HerbieModel

These names are stable, so plugins can rely on them. The guide is at
https://herbie.readthedocs.io/en/latest/v2/add-a-model.html
"""

from herbie.v2._base import HerbieModel
from herbie.v2._hosts import NOMADS, aws, azure, google, mirrors
from herbie.v2._listing import ListedModel, list_bucket, list_page
from herbie.v2._netcdf import NetCDFModel
from herbie.v2._sources import (
    BucketSource,
    DirectorySource,
    EccodesGribSource,
    GribSource,
    LocalSource,
    Source,
    ZarrCatalogEntry,
)
from herbie.v2._typing import Common, DateLike, Option, StepLike

__all__ = [
    "NOMADS",
    "BucketSource",
    "Common",
    "DateLike",
    "DirectorySource",
    "EccodesGribSource",
    "GribSource",
    "HerbieModel",
    "ListedModel",
    "LocalSource",
    "NetCDFModel",
    "Option",
    "Source",
    "StepLike",
    "ZarrCatalogEntry",
    "aws",
    "azure",
    "google",
    "list_bucket",
    "list_page",
    "mirrors",
]
