# 🐍 Installation

There are so many ways to install stuff. Pick the one that fits your workflow.

## Install with conda/mamba

[![Conda](https://img.shields.io/conda/v/conda-forge/herbie-data)](https://anaconda.org/conda-forge/herbie-data)

For conda/mamba users:

```bash
mamba install -c conda-forge herbie-data
```

```bash
conda install -c conda-forge herbie-data
```

From version 2026.12.0 on, the conda package includes what the [v2 API](../v2/index.rst) and the `herbie` command need.

## Install with uv

For [uv](https://docs.astral.sh/uv/) users, add herbie as a project dependency:

```bash
uv add herbie-data
```

The Herbie CLI may be installed as a tool:

```bash
uv tool install "herbie-data[v2]"
```

## Install with pip

[![PyPI - Version](https://img.shields.io/pypi/v/herbie-data)](https://pypi.org/project/herbie-data/)

For pip users:

```bash
# Install last release
pip install herbie-data
```

To install the full functionality which includes
[xarray accessors](https://github.com/blaylockbk/Herbie/blob/main/src/herbie/accessors.py) for plotting and data manipulation, please install the "extras" dependencies:

```bash
pip install 'herbie-data[extras]'
```

To try the [Herbie v2 preview](../v2/index.rst), and to get the new `herbie` command, install the "v2" extra:

```bash
pip install 'herbie-data[v2,cfgrib]'
```

The latest updates can be installed directly from GitHub:

```bash
# Install current main branch
pip install git+https://github.com/blaylockbk/Herbie.git
```

---

## Optional Software: wgrib2

With [wgrib2](https://www.cpc.ncep.noaa.gov/products/wesley/wgrib2/) you can crop, filter, regrid and convert GRIB2 files from Python; see [Work on GRIB2 files with wgrib2](tutorial/wgrib2-wrapper.ipynb). It is not available for Windows. For Linux or Mac users, the easiest way to install wgrib2 is from [conda-forge](https://anaconda.org/channels/conda-forge/packages/wgrib2/overview).

I recommend installing wgrib2 globally with [Pixi](https://pixi.sh/latest/):

```
pixi global install wgrib2
```

Alternatively, you can install in a conda environment:

```
mamba install wgrib2
```
```
conda install wgrib2
```

If wgrib2 then says that `libjasper.so.7` is missing, install an older version of that library with it: `conda install -c conda-forge wgrib2 "jasper<4.3"`.
