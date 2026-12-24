# ✨ What's New

Herbie v2 introduces major architectural improvements, better performance, and several new features designed to make working with numerical weather prediction (NWP) data easier and more flexible.

The v2 API was introduced with Herbie 2026.6.0, and is imported as follows

```python
from herbie.v2 import Herbie
```

Herbie v2 introduces:

- faster inventory processing with **Polars**
- improved CLI and terminal output via **Rich**
- a redesigned **model template system**
- new **FastHerbie custom GRIB building**
- better **parallel downloads**
- improved **Jupyter notebook display**
- support for **Zarr model sources**
- more flexible **inventory filtering**
- templates for **61 models**, checked against the real servers every night


# Performance

## Downloads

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
| One field: 2 m temperature | 1 MB | 1.7 s | 0.95 s | 1.8× |
| 117 fields: temperature and wind on all pressure levels | 69 MB | 70 s | 12 s | 6.1× |
| A whole file: HRRR surface fields | 140 MB | 45 s | 33 s | 1.4× |
| A day: 2 m temperature of 24 runs | 30 MB | 9.1 s | 5.0 s | 1.8× |
| The index files of 24 runs, as one table | small text files | 8.1 s | 0.48 s | 16.9× |

v2 gains most when there are many pieces to fetch: it asks for several at a time over connections that stay open, while v1 fetches the parts of a file one after the other. For a whole file the internet connection sets the limit, so the gain is smaller. Your numbers will differ.

## Import time

```{image} ../_static/benchmarks/import-light.svg
:class: only-light
:alt: Bar chart of import times: v1 0.68 s, v2 0.37 s
```

```{image} ../_static/benchmarks/import-dark.svg
:class: only-dark
:alt: Bar chart of import times: v1 0.68 s, v2 0.37 s
```

`from herbie.v2 import HRRR` takes 0.37 s, about half as long as `from herbie import Herbie` in v1 (0.68 s). Most of it is Polars. pandas, xarray and cfgrib are only loaded when you use them, for example with `H.xarray()`.

The v1 API is now loaded when it is first used, so `import herbie` alone is quick too. The `ds.herbie` accessor is there as soon as xarray is imported.

## How this was measured

On 2026-12-24, with Python 3.13.18 on Windows and a home internet connection. Each measurement ran in a new Python process with an empty download folder, v1 and v2 took turns, and both had to return the same number of GRIB messages. Shown are the medians of 3 (117 fields, whole file), 9 (other downloads) and 10 (imports) repeats. To measure on your own computer, get the source code and run:

```bash
uv run python scripts/benchmark_v1_v2.py
```

# Supported Models

Herbie v2 has a class for each of these 61 models. `herbie models` lists them in a terminal, and `herbie models gefs` shows every option of one model.

*Runs* are the dates that can be downloaded. NOMADS and the MSC Datamart delete files after a few days; the cloud archives keep them.

```{include} model_table.inc
```

# Major Changes

## New Dependencies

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

`herbie show-versions` in a terminal, or `herbie.show_versions()` in Python, lists every package with its version, grouped by these extras, and the command that installs what is missing. Please include it when you report a problem.

---

## New Default Data Directory

The default download directory has changed to:

```
~/herbie-data/
```

Downloaded files now preserve the **original directory structure of the data source**, which makes it easier to mirror remote archives locally and pre-populate the cache using tools like `rclone`.

---

## New Import Structure

Herbie is now a **namespace containing model-specific classes**.

### Example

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

---

# Configuration

## Herbie Config File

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

Arguments given in code always win.

---

# Forecast Lead Time (`step`)

The `fxx` parameter has been renamed to **`step`**.

`step` represents the forecast lead time and may be specified as:

- a whole number of hours
- text, such as `"6h"` or `"1 day"`
- a `timedelta` object

### Example

```python
from herbie.v2 import Herbie
from datetime import datetime, timedelta

H = Herbie.HRRR('2025-01-01', step=12)

H = Herbie.HRRR(datetime(2025, 1, 1), step=timedelta(hours=12))
```

---

# Jupyter Notebook Display

Herbie objects now provide a **rich HTML representation** when displayed in Jupyter notebooks.

The display summarizes:

- selected model parameters
- forecast time
- available data sources
- file status

This makes interactive exploration significantly easier.

---

# Model Template System

Model templates have been redesigned.

Templates are now implemented as subclasses of a base class:

```
HerbieModel
```

This simplifies:

- adding support for new models
- maintaining model metadata
- extending model-specific behavior

---

# Inventory Improvements

Inventory tables are now powered by **Polars DataFrames**.

### Benefits

- faster performance
- expression-based filtering
- easier data manipulation

Users can now filter inventory records using **Polars expressions across any column**, rather than being limited to searching a single field.

Additionally, inventory records now include:

- **data source**
- **index source**

This enables downloading fields from multiple GRIB files and combining them into custom datasets.

---

# Download Improvements

## Parallel Subset Downloads

Subset downloads now run in **parallel threads**, with one thread per subset group.

This can significantly improve download performance when retrieving many fields.

---

## Rich Progress Bars

Downloads now include **Rich-powered progress bars**, providing clear feedback during large downloads.

---

## Source-Preserving File Paths

Downloaded files now preserve their **original remote paths** within `~/herbie-data/`.

This allows users to:

- mirror remote archives locally
- use external tools like `rclone`
- easily reuse cached datasets

---

# xarray Integration

When loading GRIB data with multiple hypercubes, Herbie now returns an **xarray DataTree**.

This provides a structured representation of complex GRIB files containing multiple variables or grids.

---

# See What Is in a File

`H.contents()` lists the variables in a file with readable names, units, levels and sizes. It only reads the small index file, so it takes a second even when the data is large.

```python
H.contents()               # everything
H.contents(":500 mb:")     # a search string
H.contents().to_polars()   # as a DataFrame
```

In a notebook, `H` by itself shows the run, where it is available, its contents once they have been read, the model's options, and code to copy for the next step. Displaying an object never uses the network. `FastHerbie` objects have the same view, with a table of the runs and lead times that were found.

---

# Source Status Checking

Herbie now includes tools for checking data availability across sources.

The notebook view of an object also has every option of the model, with its value, all the values it can have, and what they mean. In a terminal, `H.status()` and `herbie models rrfs` show the same.

Some files, such as those of NAVGEM and STOFS, are published without an index. Herbie then reads only the start of each field in the remote file, which takes a few seconds, so `H.contents()`, searches and subset downloads work for them as well.

## Display Source Status

```python
H.status()
```

This shows:

- available data sources
- which sources have been checked
- whether files exist

---

## Resolve Data Sources

You can manually check which source contains the data.

```python
# Find first available file
H.resolve()

# Check a specific source
H.resolve('google')

# Check all sources
H.resolve('all')
```

---

# FastHerbie (Major New Feature)

`FastHerbie` has been completely redesigned.

It now enables **building custom GRIB files** by combining fields from many model files.

### How it works

1. Inventory tables from multiple files are concatenated
2. Downloads occur in parallel
3. Selected fields are merged into a new GRIB file

### Example Use Cases

- Retrieve **all 6-hour TMP:2 m forecasts for a day** into one file
- Retrieve **all GRD:10 m forecasts initialized at a single time**

This provides a powerful way to generate tailored datasets without manually managing GRIB files.

---

# Zarr Support

Infrastructure has been added to support **Zarr-based model data sources**.

Example:

```python
Herbie.HRRR.from_zarr('dynamical', 'analysis')
```

This enables future support for cloud-native model datasets.

