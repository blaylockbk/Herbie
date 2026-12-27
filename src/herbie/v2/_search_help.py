"""
Search-string help for Herbie v2.

Printed when ``inventory(search=...)`` returns zero rows so users get
actionable guidance rather than a silent empty DataFrame.
"""

from __future__ import annotations

from typing import Literal

from rich.panel import Panel

from herbie.v2._console import console

_WGRIB2_HELP = """\
[bold cyan]Search tips (wgrib2 index style)[/bold cyan]

The search string is a regular expression matched against a colon-joined
concatenation of the variable, level, and forecast-time columns.

[bold]Common patterns[/bold]
  "TMP"                    → all temperature fields
  "TMP:2 m above ground"   → 2-m temperature only
  ":500 mb:"               → all fields at 500 hPa
  ":[UV]GRD:10 m"          → u and v wind at 10 m above ground
  "UGRD|VGRD"              → u and v wind at any level
  ":surface:"              → all surface-level fields
  "APCP"                   → accumulated precipitation
  "HGT:500 mb"             → 500-hPa geopotential height

[bold]Polars expression alternative[/bold]
  import polars as pl
  H.inventory(pl.col("variable") == "TMP")
  H.inventory([pl.col("level").str.contains("mb"),
               pl.col("variable").is_in(["TMP", "RH"])])
"""

_ECCODES_HELP = """\
[bold cyan]Search tips (ecCodes index style — ECMWF)[/bold cyan]

The search string is a regular expression matched against
[bold]:param:levelist:levtype:number:…:[/bold]  Surface fields have no levelist.

[bold]Common patterns[/bold]
  ":2t:"                   → 2-m temperature
  ":10\\[uv]:"               → 10-m wind
  ":t:500:pl"              → temperature at 500 hPa
  ":\\[uv]:850:"             → wind at 850 hPa
  ":sfc:"                  → all surface fields
  ":tp:"                   → total precipitation
  "TMP:2 m above ground"   → NOAA names are translated

[bold]Polars expression alternative[/bold]
  import polars as pl
  H.inventory(pl.col("param") == "t")
  H.inventory([pl.col("param").is_in(["u", "v"]),
               pl.col("levelist") == "500"])
"""

_DIRECTORY_HELP = """\
[bold cyan]Search tips (directory listing style — Canadian MSC)[/bold cyan]

Each row in the inventory is a separate GRIB2 file with one field. The
names of variables and levels are those in the file names.

[bold]Common patterns[/bold]
  "AirTemp:AGL-2m"         → 2-m temperature (GDPS and RDPS)
  "TMP:AGL-2m"             → 2-m temperature (HRDPS)
  "AGL-2m"                 → all fields at 2 m
  "(?i)ISBL"               → all fields on pressure levels

[bold]Polars expression alternative[/bold]
  import polars as pl
  H.inventory(pl.col("level") == "AGL-2m")
"""


_HELP = {
    "wgrib2": _WGRIB2_HELP,
    "eccodes": _ECCODES_HELP,
    "directory": _DIRECTORY_HELP,
}


def print_search_help(style: Literal["wgrib2", "eccodes", "directory"]) -> None:
    """Print how to search an inventory of this style."""
    console.print(Panel(_HELP[style], border_style="dim cyan"))
