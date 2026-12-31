# New Herbie

New Dependencies

- Polars: I much prefer using this DataFrame library over Pandas.
- Rich: For printing information for the user in a fancy way.

The default save directory is now `~/herbie-data/`

```python
from herbie.v2 import Herbie
```

Herbie is now a namespace, with many model HerbieModel classes for different models.

```python
H = Herbie.HRRR('2025-01-01')
```

you may also just import the model you want to use instead

```python
from herbie.v2 import HRRR
H = HRRR('2025-01-01')
```

## Herbie config file

There is a new config file that can be used

...

## Default download directory structure

Herbie by default downloads ata to `~/herbie-data`, and the file structure matches the directory structure of the original model source.

## `fxx` is now `step`

The forecast lead time is now controlled with the step parameter, and may be a timedelta object (which is converted to integer hours). The following are equivalent:

```python
from herbie.v2 import Herbie
from datetime import datetime, timedelta

H = Herbie.HRRR('2025-01-01', step=12)

H = Herbie.HRRR(datetime(2025,1,1), step=timedelta(hours=12))
```

## Notebook HTML Representor

For convenient user exploration, when displaying a Herbie object in a Jupyter Notebook, there is a new HTML display showing the parameters selected and sources.

## Model Templates

Big change to the model templates. These are subclassed from the base class HerbieModel.

## Inventory

Use Polars as the DataFrame. I'm a big Polars fan, and find it much easier to read and write than Pandas.

Since I'm using Polars for the DataFrame, users can filter the inventory with expressions for each column rather than just the "search_this" column.

The data and index source are now included in the inventory dataframe. This will enable downloading fields from multiple files and "build your own GRIB files."

## Download

Download for subsets are now done with multiple threads, one thread for each subset group.

Use rich progress bars for downloads.

Remote file paths are preserved rather than specifying a custom data path. I wanted to make it possible to use rclone to quickly pre-fill your `herbie-data/` directory, then use Herbie to access those files locally.

## xarray

Multiple hypercubes are returned as a DataTree.

## status

Display the sources and which sources have been checked and if the files exist.

## resolve

Manually check if files exist

```python
# Find first available file
H.resolve()

# Check specific source
H.resolve('google')

# Check all
H.resolve('all')
```

## Many files at once

There is no `FastHerbie` in v2. Give a model several dates, steps or options instead: `HRRR(dates, step=range(19))`. `download()` makes one file for each, and `write_grib("my.grib2")` joins everything into one file.

To join files, inventory DataFrames are concatted together for many files, then parallel downloads happen and join the fields into a new, custom grib file. It's a "build your own GRIB" feature.

With several products, `unique_fields=True` leaves out fields that another file has as well. Descriptions alone are not enough to tell, because products can have other grids or other values under the same name, so the sizes of the fields are compared too.

`H.inventory()` returns a Polars DataFrame that remembers its files, so `H.inventory().filter(...).download()` works, and also `.write_grib()`, `.xarray()` and `.contents()`. The same methods of `H` take a table of fields in place of a search. A slice such as `H[:3]` is a collection too.

Examples:

- Get all 6-hr `TMP:2 m` forecasts for the day in one file.
- Get all `GRD:10 m` forecasts initialized at a single time.

## Zarr Support

Built infrastructure to support access to Zarr model sources

```python
Herbie.HRRR.from_zarr('dynamical', 'analysis')
```
