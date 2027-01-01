# NetCDF Models

Most models in Herbie have GRIB files. These have NetCDF files:

| Class | What | Runs |
|---|---|---|
| `UKMOGlobal` | Met Office global model, 10 km | The last two years |
| `UKV` | Met Office model for the UK, 2 km | The last two years |
| `ERA5` | ECMWF reanalysis, hourly, 0.25 degrees | From 1940 until about three months ago |

They need two more packages: `pip install 'herbie-data[v2,netcdf]'`.

Everything begins as for any other model. `H.contents()` lists the variables, and a search chooses some of them:

```python
from herbie.v2 import UKMOGlobal

H = UKMOGlobal("2026-12-28", step=6)
H.contents()
H.inventory("temperature")
ds = H.xarray(":temperature_at_screen_level:")
```

Three things are different.

## Each variable has its own file

So `H.download()` returns a **list** of files, even if there is only one. They are never joined: `write_to=` and `partition_by=` are only for GRIB. To make one file, use `H.xarray(...).to_netcdf("my.nc")`.

Searches use the names in the file names. These are not the names of NOAA, and they are not translated. The names of the Met Office contain the level: `wind_speed_at_10m`, `temperature_on_pressure_levels`.

## You can choose a part of a file

`sel=` keeps some levels, an area or a point. It works for `H.xarray()` and `H.download()`:

```python
import herbie.v2 as hv

H = hv.UKMOGlobal("2026-12-28", step=6)
search = ":temperature_on_pressure_levels:"

H.xarray(search, sel={"level": 500})
H.xarray(search, sel={"level": [850, 500], "latitude": 51.5, "longitude": -0.1})
H.xarray(search, sel={"latitude": slice(40, 60), "longitude": slice(-20, 10)})
```

- `level` is in hPa, or in metres above ground for variables on height levels. It must exist.
- A number for latitude or longitude gives the nearest grid point.
- A slice gives an area. The order of its ends does not matter for latitude. Longitudes go from west to east, and can be written from -180 to 180 or from 0 to 360.
- On the grid of the UKV, an area is the smallest rectangle of the grid that contains yours.

With `sel=`, only the needed parts are read from the server. A Met Office file on pressure levels has its table of contents spread over the whole file, so there it saves memory, but not much time. If you want many parts of the same file, get it first with `H.download(search)`; Herbie then reads that copy.

## The names are the same for all models

`H.xarray()` gives the coordinates the names that they have for GRIB models: `time` is the run, `step` the lead time, and `valid_time` the time it is for. Levels are `isobaricInhPa` or `heightAboveGround`. Variables have the names of the inventory. If they are not all on the same levels, you get a DataTree.

## Met Office

`UKV` runs every hour. Some variables near the ground, such as the rain rate, are there every 15 minutes:

```python
from herbie.v2 import UKV

rain = UKV("2026-12-28", step=range(3), minute=[0, 15, 30, 45])
rain.xarray(":precipitation_rate:")
```

Its map projection works with cartopy: `ds.herbie.crs`.

The data is licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). Name the Met Office if you publish something made with it.

## ERA5

`ERA5` reads the [archive of NSF NCAR](https://registry.opendata.aws/nsf-ncar-era5/) on AWS. You do not need an account.

```python
from herbie.v2 import ERA5

ERA5("2025-01-05 04:00").xarray(":2t:")
ERA5("2025-01-05 04:00", product="pl").xarray(":[tz]:", sel={"level": 500})
```

Its files have a day or a month of one variable and are about 1 GB large. Herbie reads only the hour that you ask for, and several hours of the same file at once:

```python
import polars as pl

days = pl.datetime_range(pl.datetime(2025, 1, 1), pl.datetime(2025, 1, 31), "6h", eager=True)
denver = {"latitude": 39.7, "longitude": -105}
ds = ERA5(days.to_list()).xarray(":2t:", sel=denver)
```

`H.download()` saves one small file for each hour. To get the original files, use `H.download(":2t:", whole=True)`.

Rain, radiation and other accumulations come from short forecasts that start at 06 and 18 UTC and have the steps 1 to 12. They are for the hour before. Rain from 06 to 07 UTC is:

```python
H = ERA5("2025-01-05 06:00", step=1, product="accumu")
ds = H.xarray(":(lsp|cp):")
rain = ds["lsp"] + ds["cp"]
```

For long time series over the whole world, Google's Zarr store may be better. It needs `gcsfs` and the `[zarr]` extra:

```python
ds = ERA5.from_zarr("arco", "analysis")
```

ERA5 is made by ECMWF for the Copernicus Climate Change Service. Follow its [licence](https://apps.ecmwf.int/datasets/licences/copernicus/).
