# ✨ What's New

Herbie v2 introduces major architectural improvements, better performance, and several new features designed to make working with numerical weather prediction (NWP) data easier and more flexible.

The v2 API was introduced with Herbie 2026.12.0, and is imported as follows

```python
from herbie.v2 import Herbie
```

New here? Begin with [Getting started](getting-started.ipynb). For complete analyses of real weather, see the case studies on [Hurricane Helene](case-studies/helene-rain.ipynb), [a cold front](case-studies/cold-front.ipynb) and [AI models](case-studies/ai-or-physics.ipynb). If you know v1, the [migration guide](migration-guide.rst) shows what to change.

Herbie v2 introduces:

- faster inventory processing with **Polars**
- improved CLI and terminal output via **Rich**
- a redesigned **model template system**
- **many files at once** from the same class, as separate files or joined into one
- better **parallel downloads**
- improved **Jupyter notebook display**
- support for **Zarr model sources**
- **NetCDF models**: ERA5 and the models of the Met Office
- **quick maps** of any field with [`H.plot()`](plots.ipynb) and `herbie plot`
- more flexible **inventory filtering**
- models of the **weather services of Germany and France**: [ICON, AICON, ARPEGE, AROME and MFWAM](models/GermanyFrance.md)
- templates for **80+ models and observation products**, from HRRR to radar mosaics (MRMS), checked against the real servers every night

## Performance

### Downloads

The same fields, from the same server (HRRR on AWS), with v1 and v2:

```{image} ../_static/benchmarks/downloads-light.svg
:class: only-light
:alt: Bar chart of the download times of v1 and v2; the numbers are in the table below
```

```{image} ../_static/benchmarks/downloads-dark.svg
:class: only-dark
:alt: Bar chart of the download times of v1 and v2; the numbers are in the table below
```

| Task | Size | v1 | v2 | Speed-up |
|---|--:|--:|--:|--:|
| One field: 2 m temperature | 1 MB | 2.4 s | 1.0 s | 2.3× |
| 117 fields: temperature and wind on all pressure levels | 69 MB | 67 s | 14 s | 4.8× |
| A whole file: HRRR surface fields | 140 MB | 72 s | 33 s | 2.2× |
| A day: 2 m temperature of 24 runs | 30 MB | 8.5 s | 5.5 s | 1.6× |
| The index files of 24 runs, as one table | small text files | 9.7 s | 0.55 s | 17.6× |

v2 gains most when there are many pieces to fetch: it asks for several at a time over connections that stay open, while v1 fetches the parts of a file one after the other. A whole file depends most on the internet connection, and its times varied a lot: from 30 to 144 s with v1, and from 26 to 62 s with v2. Your numbers will differ.

### Import time

```{image} ../_static/benchmarks/import-light.svg
:class: only-light
:alt: Bar chart of import times: v1 0.62 s, v2 0.34 s
```

```{image} ../_static/benchmarks/import-dark.svg
:class: only-dark
:alt: Bar chart of import times: v1 0.62 s, v2 0.34 s
```

`from herbie.v2 import HRRR` takes 0.34 s, about half as long as `from herbie import Herbie` in v1 (0.62 s). Most of it is Polars. pandas, xarray and cfgrib are only loaded when you use them, for example with `H.xarray()`.

The v1 API is now loaded when it is first used, so `import herbie` alone is quick too. The `ds.herbie` accessor is there as soon as xarray is imported.

### How this was measured

On 2026-12-31, with Python 3.13.18 on Windows and a home internet connection. Each measurement ran in a new Python process with an empty download folder, v1 and v2 took turns, and both had to return the same number of GRIB messages. Shown are the medians of 3 (117 fields), 9 (other downloads) and 10 (imports) repeats. To measure on your own computer, get the source code and run:

```bash
uv run python scripts/benchmark_v1_v2.py
```

## Supported Models

Herbie v2 has a class for each of these 80+ models and observation products. `herbie list` shows them in a terminal, and `herbie list gefs` shows every option of one model.

*Runs* are the dates that can be downloaded. NOMADS and the weather services of Canada, Germany and France delete files after some days; the cloud archives keep them.

```{include} model_table.inc
```

## Major Changes

### New Dependencies

Herbie v2 needs two more packages:

- **Polars** — used instead of Pandas for inventory tables and data manipulation.
  Polars provides better performance and a cleaner expression-based API.

- **Rich** — used to provide improved terminal output, including formatted tables and progress bars.

They are not part of a plain `pip install herbie-data`, which keeps the v1 API and its dependencies as they were. Choose what you need:

| Install | Adds |
|---|---|
| `pip install "herbie-data[v2]"` | the v2 API and the new command line |
| `pip install "herbie-data[v2,cfgrib]"` | xarray with cfgrib |
| `pip install "herbie-data[v2,gribberish]"` | xarray with gribberish (Python 3.12+) |
| `pip install "herbie-data[v2,zarr]"` | Zarr stores |
| `pip install "herbie-data[v2,plot]"` | maps with `H.plot()` and EasyMap |
| `pip install "herbie-data[vscode]"` | what the VS Code extension needs in your own environment (it includes `v2`) |

`herbie show-versions` in a terminal, or `herbie.show_versions()` in Python, lists every package with its version, grouped by these extras, and the command that installs what is missing. Please include it when you report a problem.

### New Default Data Directory

The default download directory has changed to:

```
~/herbie-data/
```

Downloaded files now preserve the **original directory structure of the data source**, which makes it easier to mirror remote archives locally and pre-populate the cache using tools like `rclone`.

### New Import Structure

Herbie is now a **namespace containing model-specific classes**. Calling
`Herbie(...)` as in v1 gives an error that shows the v2 way to write it.

The first time you use the v1 API (`from herbie import Herbie`), a short message
says that v2 is available. It is shown only once.

**Example**

```python
from herbie.v2 import Herbie

H = Herbie.HRRR('2025-01-01')
```

You may also import a specific model directly:

```python
from herbie.v2 import HRRR

H = HRRR('2025-01-01')
```

This architecture simplifies the addition of new model templates, and enables model-specific docstrings in your IDE.

## Configuration

### Herbie Config File

Herbie now supports a **configuration file** for controlling settings such as:

- data directory
- preferred data sources
- other runtime options

Write them in `herbie.toml` in the folder you work in, in `~/.config/herbie/herbie.toml` for all your work, or under `[tool.herbie]` in `pyproject.toml`. A section named after a model holds defaults for that model:

```toml
save_dir = "~/weather"
priority = ["aws", "google"]

[gfs]
product = "pgrb2.0p50"
step = 12
```

Arguments given in code always win. Herbie warns about settings that it does not know, and suggests the right name. See [Configuration](configuration.md) for all settings, and examples for each kind of model.

## Forecast Lead Time (`step`)

The `fxx` parameter has been renamed to **`step`**.

`step` represents the forecast lead time and may be specified as:

- a whole number of hours
- text, such as `"6h"` or `"1 day"`
- a `timedelta` object

**Example**

```python
from herbie.v2 import Herbie
from datetime import datetime, timedelta

H = Herbie.HRRR('2025-01-01', step=12)

H = Herbie.HRRR(datetime(2025, 1, 1), step=timedelta(hours=12))
```

## Jupyter Notebook Display

In a notebook, a Herbie object shows what you would want to know about it:

- the run, the lead time and the valid time
- whether the file is available, and from which source
- the contents of the file, once they have been read
- all options of the model, with their values and meaning
- code to copy for the next step
- links to pages about the model, behind the ⓘ in the corner

A label tells what kind of object it is: `HerbieModel` for one file, and `HerbieCollection` for several. A collection also has the sources, links and local files of each of its files. Open "Sources and files", and go from one file to the next with the arrows.

## Model Template System

Model templates have been redesigned.

Each model is now a class of its own, a subclass of `HerbieModel`. Your editor therefore suggests the products and options of that model, and unknown options are an error that names the right ones.

`MODEL_ORIGIN` says who makes a model: `HRRR.MODEL_ORIGIN` is `"NOAA"`, and `IFS.MODEL_ORIGIN` is `"ECMWF"`. `MODEL_TYPES` says what kind of model it is: `"Global"` or `"Regional"`, and also `"Analysis"`, `"Observations"` or `"AI"` if they fit. So `AIFS.MODEL_TYPES` is `("Global", "AI")`, and `RTMA.MODEL_TYPES` is `("Regional", "Analysis")`.

[Adding a model](add-a-model.md) takes one short class. It can be for files on a server, or for those on your own computer, such as the output of your own WRF runs (`LocalSource`).

A [plugin](add-a-model.md#share-it-as-a-plugin) can add models to Herbie from another package. The same package can have models for v1 and v2. The [Herbie Plugin Tutorial](https://github.com/blaylockbk/herbie-plugin-tutorial) is a working example with both.

## Inventory Improvements

Inventory tables are now powered by **Polars DataFrames**.

**Benefits**

- faster performance
- expression-based filtering
- easier data manipulation

A search can be a search string, as in v1, a **Polars expression** on any column, or a list of both:

```python
import polars as pl

H.inventory(":TMP:2 m")
H.inventory(pl.col("variable") == "TMP")
H.inventory(["TMP|RH", pl.col("level").str.ends_with("mb")])
```

NOAA and ECMWF have different names for the same field. If a search string finds nothing, Herbie **translates** it and says so: `:TMP:2 m above ground` finds `2t` in IFS files. See [Finding fields](search.ipynb).

An inventory is also a place to start from. **Filter the table and download what is left**, or open it, without repeating the search:

```python
few = H.inventory().filter(pl.col("level") == "500 mb").head(3)

few.download()
few.write_grib("few.grib2")
ds = few.xarray()
```

It is a real Polars DataFrame, so you can choose rows in any way. `H.download(table)` does the same for a table that you made with other tools.

Additionally, inventory records now include:

- **data source**
- **index source**

This enables downloading fields from multiple GRIB files and combining them into custom datasets.

## Download Improvements

### Parallel Subset Downloads

Subset downloads now run in **parallel threads**. Fields that are next to each other in the file are fetched together.

### Safer Downloads

A file gets its final name only when it is complete, so an interrupted download is never taken for a finished one. Short network problems are tried again, and a server that does not answer is no longer reported as a missing file.

Since Herbie 2027.1.0, a file on the server is checked too. Some servers show a file while it is still uploading: if a GRIB file ends in the middle of a message, or changes during the download, you get a `DownloadError` and nothing is saved. An index that is empty or cannot be read counts as missing, so the next source is used. And downloading a whole file again also removes the index next to the old one, which no longer fits.

### Rich Progress Bars

Downloads now include **Rich-powered progress bars**, providing clear feedback during large downloads.

### Source-Preserving File Paths

Downloaded files now preserve their **original remote paths** within `~/herbie-data/`.

This allows users to:

- mirror remote archives locally
- use external tools like `rclone`
- easily reuse cached datasets

## xarray Integration

When loading GRIB data with multiple hypercubes, Herbie now returns an **xarray DataTree**.

Each group of the tree has the fields that fit together. See [Opening data with xarray](example_datatree.ipynb).

Since Herbie 2027.1.0, variables with several levels of the same kind are in one group, even if they are at different levels. All pressure levels are in `isobaricInhPa`, where there were `isobaricInhPa_2`, `isobaricInhPa_3` and so on before. So are the levels above 1 hPa, which were in `isobaricInPa`. A variable is NaN at the levels that it does not have. A number in the name of a group is now always the level. Before, a group could replace another one with the same name, and its fields were lost: the whole surface file of the HRRR had no 2 m temperature.

cfgrib skips fields that it cannot tell apart, and calls variables `unknown` that ecCodes has no name for. Herbie keeps these fields and gives them names:

- percentiles become a dimension: `t2m_percentile`
- probabilities have their threshold in the name: `t2m_prob_gt_300`
- the mean and the spread of an ensemble are two variables: `t2m` and `t2m_spread`
- other fields have the abbreviation of NCEP, such as `COLMD`

If fields still cannot be told apart, a warning says how many are missing.

You can choose the reader with `H.xarray(..., engine="gribberish")`. The map projection is attached to the data as `ds.herbie.crs`, now for Mercator and rotated grids too.

## See What Is in a File

`H.contents()` lists the variables in a file with readable names, units, levels and sizes. It only reads the small index file, so it takes a second even when the data is large.

```python
H.contents()               # everything
H.contents(":500 mb:")     # a search string
H.contents().to_polars()   # as a DataFrame
```

`H.scan()` lists the fields by reading the GRIB file itself, even if it has an index. Use it to see what is really in a file, or to check its index. It reads only the beginning of each field, which usually takes some seconds, and a few minutes for files with thousands of fields.

```python
H.scan()                   # a DataFrame, like H.inventory()

# Fields that are missing in the index
H.scan().join(H.inventory(), on="start_byte", how="anti")
```

The function `scan` does the same for any file, also if Herbie has no template for its model:

```python
from herbie.v2 import scan

scan("my_file.grib2")
scan("s3://noaa-hrrr-bdp-pds/hrrr.20261220/conus/hrrr.t12z.wrfsfcf06.grib2")
```

In a notebook, `H` by itself shows the run, where it is available, its contents once they have been read, the model's options, and code to copy for the next step. Displaying an object never uses the network. An object for [many files](many-files.ipynb) has the same view, with a table of the runs and lead times that were found.

## Quick Maps with `H.plot()`

Since Herbie 2027.1.0, `H.plot()` draws a map of each field that you search for, with the colors, units and layers of the VS Code extension:

```python
H.plot(":(TMP:2 m above|MSLMA)", places=True, highs_lows=True)
H.inventory().filter(pl.col("level") == "500 mb").plot(save=True)
```

Sea level pressure and heights become contours, and the two parts of the wind a map of its speed with barbs. It works in notebooks, in scripts, and as `herbie plot` in a terminal. See [Quick maps](plots.ipynb).

The table of `H.inventory()` also has `.plot()`. It replaces the chart method that Polars tables have, which is still there with `pl.DataFrame(table).plot`.

## The Herbie Logo on Your Figures

The new logo comes with Herbie. `add_logo` puts it above the upper right corner of a Matplotlib plot:

```python
from herbie.v2.logo import add_logo

add_logo(ax)
add_logo(ax, dark=True)  # the logo for dark figures
```

It is drawn as shapes, so it stays sharp at any size and in PDF files. You can change the place, the height and the words before it.

## Maps with EasyMap

`EasyMap` in `herbie.toolbox`, which works with both APIs, was reviewed for Herbie 2027.1.0. Every element has its own good defaults, and takes the same keywords of Matplotlib to change them, such as `STATES(color="red", lw=2)`.

- **Several maps** in one figure: `EasyMap.subplots(1, 3, crs=ds.herbie.crs).OCEAN().STATES()`. Panels can have different projections, and can also be a regular plot.
- **New colors**: land, water, lines and names are quieter, so that your data stands out. There are ten themes, such as `EasyMap(theme="dark")`, and you can use your own colors.
- `theme="dark"` has state lines and borders that you can see. The figure around a dark map is dark, too, with light titles, labels and colorbars. Use `theme_figure=False` to keep it white.
- `extent=` for a part of the Earth, such as `"CONUS"`, or `ds` for the area of a model.
- `"10m"` maps are **much faster**. `OCEAN()` took a minute, and now a second or two for a state.
- `PLACES()` chooses the cities that fit the map, from 200,000 cities and towns of GeoNames.

Some things changed for code that already uses it:

- Lakes are now below your data. Use `LAKES(zorder=1.5)` to have them above it.
- `EasyMap(crs=...)` makes a new figure if the current map has another projection. Before, it ignored `crs`.
- `EasyMap(linewidth=...)` and `edgecolor=` are for all lines. Before, some elements ignored them.
- `center_extent()` and `adjust_extent()` stop at the edge of the map. Before, a map of a place near the date line, such as Fiji, was a strip around the whole Earth. Use `EasyMap(crs=ccrs.PlateCarree(central_longitude=180))` to show both sides of this line. `copy_extent()` gives exactly the same extent if both maps have the same projection.
- `INSET_GLOBE()` returns the `EasyMap`, as all other methods do. The axes of the globe is `.inset_ax`.
- `PLACES()` has `density=` and `min_population=` instead of `rank=`, and shows all countries by default.

See the [EasyMap tutorial](../user_guide/tutorial/EasyMap.ipynb).

## Where Is My File?

Herbie looks for a file when you ask for data, not when you make the object. You can also ask where it is. See [Where is my file?](example_status.ipynb)

Some files, such as those of NAVGEM, STOFS and Météo-France, are published without an index. Herbie then reads only the start of each field in the remote file, which takes some seconds, or a few minutes for files of some GB, so `H.contents()`, searches and subset downloads work for them as well. It keeps the result in your save folder, so each file is read this way only once.

ECMWF data on Azure needs a temporary token. Herbie gets it for you. See [Data sources](sources.md).

### Display Source Status

```python
H.status()
```

This shows:

- available data sources
- which sources have been checked
- whether files exist

### Resolve Data Sources

You can manually check which source contains the data.

```python
# Find first available file
H.resolve()

# Check a specific source
H.resolve('google')

# Check all sources
H.resolve('all')
```

With several dates or lead times, `H.resolve()` checks all files at the same time. `H.status()` then shows which of them exist.

## Many Files at Once (Major New Feature)

`FastHerbie` is gone. Give the model class several dates, lead times, members or other options instead, and use the result like any other Herbie object.

`write_grib()` **builds your own GRIB file** from the fields of many model files.

```python
from herbie.v2 import HRRR

H = HRRR(["2025-01-01", "2025-01-02"], step=[0, 6, 12])

H.download(":TMP:2 m")                              # 6 files
H.write_grib("t2m.grib2", ":TMP:2 m")               # everything in one new file
H.write_grib("t2m.grib2", ":TMP:2 m", partition_by="step")
# one file for each lead time: t2m__step-0.grib2, t2m__step-6.grib2, ...
H.xarray(":TMP:2 m")                                # one dataset

H[:3].download(":TMP:2 m")                          # only the first 3 files
```

**How it works**

1. The inventories of all files become one table
2. The fields you choose are downloaded in parallel
3. `download()` keeps a file for each original, and `write_grib()` writes one new GRIB file. You need not call `download()` first

**Several products, each field once.** The files of a model often have fields in common: the surface and pressure files of the HRRR share about 160. The inventory has a `product` column that shows where a field is from, and `unique_fields=True` leaves the repeats out. The product that you name first keeps the field. Only true copies are left out: products on other grids, or with other values under the same name, keep all their fields.

```python
H = HRRR("2025-01-01", product=["sfc", "prs"])

H.inventory(unique_fields=True)                     # also for contents(), download() and xarray()
H.write_grib("both.grib2", ":500 mb:", unique_fields=True)
```

See [Many files at once](many-files.ipynb).

## Crop and Change Data While Downloading

`preprocess` keeps only what you need of each file, such as a region, and takes much less place on your disk and in memory.

```python
from herbie.v2 import GFS, HRRR
from herbie.v2.preprocess import region

utah = region((-114, -109, 37, 42))

H = HRRR("2026-12-20", step=range(19))
H.download(":TMP:2 m", preprocess=utah)                # 19 small GRIB files
H.write_grib("utah.grib2", ":TMP:2 m", preprocess=utah)
H.xarray(":TMP:2 m", preprocess=utah)

# Or any function for a Dataset
GFS("2026-12-20").xarray(":TMP:2 m", preprocess=lambda ds: ds.sel(latitude=slice(60, 40)))
```

Names of files in `save_dir` say what was done, as in `…__region-114W-109W-37N-42N`. Steps for GRIB files, such as `region()`, need `wgrib2`. Functions for Datasets need nothing else, and only what they keep is loaded: a region of many fields no longer takes the memory of the whole grid.

The idea is from [@karlwx](https://github.com/karlwx) ([#457](https://github.com/blaylockbk/Herbie/pull/457)). See [Crop and change data while downloading](preprocess.ipynb).

## Zarr Support

Some models are also available as Zarr stores, which hold many runs in one dataset:

```python
ds = HRRR.from_zarr("dynamical", "analysis")
```

The dynamical.org GFS and HRRR stores use Icechunk. Install `herbie-data[v2,zarr]`
on Python 3.12 or newer to open them.

See [Zarr stores](example_zarr.ipynb).

## NetCDF Models

ERA5 and the global and UK models of the Met Office are published as NetCDF. Herbie finds and opens them in the same way, and reads only the part that you need:

```python
from herbie.v2 import ERA5, UKV

ERA5("2025-01-05 04:00").xarray(":2t:")
UKV("2026-12-28", step=6).xarray(":temperature_at_screen_level:")
```

They need the `[netcdf]` extra: `pip install 'herbie-data[v2,netcdf]'`. See [NetCDF models](netcdf.md).

The names `H.file` and `H.file_source` work for all models, and are the same as `H.grib` and `H.grib_source`. The option `remove_grib=` of `H.xarray()` is now called `remove_file=`; the old name still works.

## The Newest Run

`HRRR.latest()` finds the newest run that is available, and `H.wait()` waits until a file is published.

## Command Line

The `herbie` command now uses v2 and needs the `[v2]` extra: `pip install 'herbie-data[v2]'`. It replaces the earlier command, which was a preview. The options have the same names, but files are saved in `~/herbie-data`, dates start with the year, the columns of the inventory are those of v2, and the exit code is 1 if a file is missing. GEPS and REPS are only in the v1 Python API. New are `herbie status`, `herbie list` and `herbie show-versions`, filters on columns, and joining many files into one. See [the page about the command](../user_guide/cli.md).

## For AI Assistants

Language models know Herbie v1 best. [`llms.txt`](ai-assistants.md) tells them when to use v1 or v2, how to write v2 code, and how to convert v1 code. It lists every model with the values of its options.

## Behavior That Changed

- Unknown arguments are an error, with a suggestion.
- Dates as text start with the year, and times with a time zone are converted to UTC.
- Without `step`, you get the first lead time of the product, which is not 0 for every model.
- Files are saved in `~/herbie-data`, so v2 does not see files that v1 downloaded.
- `ds.herbie.pick_points(points)` gives a `FutureWarning` since Herbie 2027.1.0, **also for v1**. It still returns an xarray Dataset, but in a future release it will return a DataFrame by default. Use `return_as="dataframe"` to get that now: a pandas DataFrame if `points` is one, and a Polars DataFrame if it is one of Polars. Use `return_as="xarray"` to keep the Dataset. See [Pick points](../user_guide/tutorial/accessor_notebooks/pick_points.ipynb).
- The color scales of `herbie.paint` can be made for the unit of your data, such as `paint.NWSWindSpeed("kt")`. The classes without a unit, such as `paint.NWSWindSpeed.kwargs2`, work as before, but some give a `DeprecationWarning` because their steps are far from those of the National Weather Service. `dark=True` is for dark maps: places without rain are transparent, and not white. See [Paint](../user_guide/tutorial/paint.md).
- The NAVGEM archive on GODAE is only in v2, as `NAVGEM_GODAE`. The v1 template `navgem_godae` was removed because its files moved to another server and it no longer worked.

The [migration guide](migration-guide.rst) has the details.
