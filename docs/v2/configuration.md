# Configuration

Herbie works without any settings. If you often type the same options, or want files in another folder, write them down once in a file named `herbie.toml`.

## A first example

```toml
save_dir = "~/weather"
priority = ["aws", "google"]

[gfs]
product = "pgrb2.0p50"
step = 12
```

Now every model saves its files in `~/weather` and looks on AWS first, and `GFS("2026-12-20")` means the half-degree file for hour 12.

Settings for all models come first. Everything below `[gfs]` belongs to GFS, until the next section starts.

## Where to put the file

Herbie reads all of these. If a setting is in several places, the **last** one in this list wins.

| | Place | Good for |
|---|---|---|
| 1 | `~/.config/herbie/herbie.toml` | All your work |
| 2 | `[tool.herbie]` in `pyproject.toml` | A project that you share |
| 3 | `herbie.toml` | One project or notebook folder |
| 4 | The environment variable `HERBIE_SAVE_DIR` | A computer or job with its own disk |
| 5 | Arguments in your code | One object |

Files 2 and 3 must be in the folder where you run Python. Herbie does not look in the folders above it. For a notebook, that is usually the folder of the notebook.

On Windows, `~` is your user folder, such as `C:\Users\you`. If you cannot write in `~/.config/herbie`, set the environment variable `HERBIE_CONFIG_PATH` to another folder, and put `herbie.toml` there.

Settings are read when `herbie.v2` is imported. Restart Python after you change them.

## Settings for all models

This file has every one of them, with the values that Herbie uses if you write nothing. Only `priority` has no such value, because each model has its own order.

```toml
save_dir = "~/herbie-data"
priority = ["aws", "nomads"]
overwrite = false
verbose = true
index_fallback_method = "auto"
```

| Setting | Meaning |
|---|---|
| `save_dir` | Folder for downloaded files. You can use `~` and environment variables, such as `"$SCRATCH/weather"`. A folder such as `"data"` is made in the folder where you run Python. |
| `priority` | Sources to use, in this order. Names that a model does not have are skipped. [Sources](sources.md) lists them. |
| `overwrite` | Download again even if the file is already there. |
| `verbose` | Print progress and notices. The `herbie` command has its own option, `--verbose`. |
| `index_fallback_method` | How to make an index for a local file that has none: `"wgrib2"`, `"eccodes"`, or `"auto"` for wgrib2 if it is installed and otherwise ecCodes. |

```{warning}
With `priority`, Herbie only looks at the sources that you name. With `priority = ["nomads"]` you cannot get older files, because NOMADS deletes them after a few days.
```

## Settings for one model

A section with the name of a model can have all the settings above, a `step`, and every option of the model. This works for all models, also those from plugins. Upper and lower case and `_` make no difference: `[GFSWave]`, `[gfswave]` and `[gfs_wave]` are the same.

To see the options of a model and their values, use `herbie list`:

```bash
herbie list gefs
```

What it shows as `--member` is written as `member` in the file. Here are examples for different kinds of models:

```toml
# Another product of a regional model, always from the same lead time
[hrrr]
product = "prs"
step = 6

# An ensemble: one member as a number, or a statistic as text
[gefs]
product = "atmos.25"
member = "avg"
save_dir = "$SCRATCH/ensembles"

# ECMWF: the ensemble on the 0.25 degree grid
[ifs]
product = "enfo"
resolution = "0p25"

[aifs]
product = "enfo"
member = "cf"

# Models with one file for each area
[nbm]
product = "ak"

[rtma]
domain = "alaska"

# Waves
[gfs_wave]
product = "arctic.9km"

# Observations
[mrms]
product = "BREF_1HR_MAX"
priority = "aws"
```

These are defaults, so you can still ask for anything else in your code. With this file, `GEFS("2026-12-20", member=5)` is member 5.

```{note}
A default can get in the way of another option. With `domain = "alaska"`, `RTMA("2026-12-20", product="pcp")` is an error, because that product does not exist for Alaska. The message says that the domain is a setting. Write `domain="conus"` in your code for such a file.
```

## Settings for plots

The section `[plot]` is for [`H.plot()` and `herbie plot`](plots.ipynb). It holds for all models:

```toml
[plot]
theme = "dark"
places = true
units = ["F", "mph", "in"]
extent = [-115, -105, 36, 43]
save_dir = "~/maps"
```

| Setting | If you write nothing | Meaning |
|---|---|---|
| `theme` | `"default"` | A theme of [EasyMap](../user_guide/tutorial/EasyMap.ipynb), such as `"dark"` |
| `units` | those of each field, such as °C | Units to show. Each is used for the fields that it fits. |
| `extent` | all of the model | West, east, south and north in degrees, or a name such as `"CONUS"` |
| `places` | `false` | Names of cities: `true`, or a number from 1 for few to 5 |
| `highs_lows` | `false` | H and L on the map, if the file has the sea level pressure |
| `counties` | `false` | Counties of the United States |
| `logo` | `true` | The logo of Herbie above the map |
| `dpi` | `150` | Dots per inch of saved images |
| `save_dir` | the folder `plots` in the folder of the data | Folder for saved images |

## In pyproject.toml

A Python project often has this file already. Everything works as in `herbie.toml`, but the names of the sections start with `tool.herbie`:

```toml
[project]
name = "my-forecast"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["herbie-data[v2,cfgrib]"]

[tool.herbie]
save_dir = "data"
priority = ["aws", "google"]
verbose = false

[tool.herbie.hrrr]
product = "prs"

[tool.herbie.ifs]
product = "enfo"
resolution = "0p25"
```

If the same folder also has a `herbie.toml`, its settings win. That is useful for your own changes in a shared project: add `herbie.toml` to `.gitignore`.

## In code

Arguments always win:

```python
from herbie.v2 import GFS

GFS("2026-12-20", step=0, save_dir="/tmp/weather", priority="google", overwrite=True)
```

## Check your settings

Make an object and look at it. This does not use the network:

```python
from herbie.v2 import GFS

H = GFS("2026-12-20")
print(H.params, H.step)
print(H.save_dir, H.priority)
```

Herbie warns about names that it does not know and values that are not possible, says where they are, and goes on without them:

```text
UserWarning: Ignoring prodct = 'prs' of [hrrr] in herbie.toml: HRRR has no such option. Did you mean 'product'?
```

If a setting has no effect and there is no warning, check that Python runs in the folder of the file, with `import os; os.getcwd()`.

### Common mistakes

| Instead of | Write | Why |
|---|---|---|
| `save_dir = "C:\data"` | `save_dir = 'C:\data'` | In double quotes, a backslash has a special meaning. `"C:/data"` also works. |
| `overwrite = "true"` | `overwrite = true` | True and false have no quotes. |
| `member = "5"` | `member = 5` | Numbers have no quotes either. |
| `step = [0, 6, 12]` | `step = 0` | A setting has one value. Ask for several in your code: `GFS(date, step=[0, 6, 12])`. |
| `fxx = 6` | `step = 6` | That was the name in v1. |
| `[ecmwf]` | `[ifs]` | Likewise. |
| `priority` below `[gfs]` | `priority` above all sections | Below `[gfs]` it is only for GFS. |
| `[tool.herbie.gfs]` in `herbie.toml` | `[gfs]` | The long names are only for `pyproject.toml`. |

## And the settings of v1?

Herbie v1 has its own file, `config.toml` in the same folder. The two do not affect each other, so you can use both versions side by side. Only the environment variables `HERBIE_SAVE_DIR` and `HERBIE_CONFIG_PATH` work for both.
