"""Check the numbers of paper.md about a year of hourly temperature at one point.

Run with: uv run --extra v2 --extra zarr python paper/point_time_series.py
"""

import time

import polars as pl

from herbie.v2 import HRRR

# GRIB2: the size of one field, for each hour of a year
table = HRRR("2025-07-01 12:00", step=0).inventory(":TMP:2 m above ground")
size = table.select(pl.col("end_byte") - pl.col("start_byte") + 1).item()
print(f"GRIB2: {size / 1e6:.2f} MB for one hour, {8760 * size / 1e9:.1f} GB for a year")

# Icechunk: the same year, from the store of dynamical.org
start = time.perf_counter()
ds = HRRR.from_zarr("dynamical", "analysis")
year = ds["temperature_2m"].sel(time="2025").isel(x=500, y=500).compute()
print(f"Icechunk: {year.size} values in {time.perf_counter() - start:.0f} s")
