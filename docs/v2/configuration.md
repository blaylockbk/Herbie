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

## Where to put the file

Herbie reads all of these. If a setting is in several places, the **last** one in this list wins.

| | Place | Good for |
|---|---|---|
| 1 | `~/.config/herbie/herbie.toml` | All your work |
| 2 | `[tool.herbie]` in `pyproject.toml` | A project that you share |
| 3 | `herbie.toml` in the folder where you run Python | One project or notebook folder |
| 4 | The environment variable `HERBIE_SAVE_DIR` | A computer or job with its own disk |
| 5 | Arguments in your code | One object |

If you cannot write in `~/.config/herbie`, set the environment variable `HERBIE_CONFIG_PATH` to another folder, and put `herbie.toml` there.

In `pyproject.toml`, the names of the sections are longer:

```toml
[tool.herbie]
save_dir = "data"

[tool.herbie.gfs]
product = "pgrb2.0p50"
```

Settings are read when `herbie.v2` is imported. Restart Python after you change them.

## Settings

| Setting | Default | Meaning |
|---|---|---|
| `save_dir` | `"~/herbie-data"` | Folder for downloaded files. |
| `priority` | the order of each model | Sources to use, in this order. Names that a model does not have are skipped. |
| `overwrite` | `false` | Download again even if the file is already there. |
| `index_fallback_method` | `"auto"` | How to make an index for a local file that has none: `"wgrib2"`, `"eccodes"`, or `"auto"` for wgrib2 if it is installed and otherwise ecCodes. |

```{warning}
With `priority`, Herbie only looks at the sources that you name. With `priority = ["nomads"]` you cannot get older files, because NOMADS deletes them after a few days.
```

## Settings for one model

A section with the name of a model, in any letter case, can have all the settings above, a `step`, and every option of the model:

```toml
[hrrr]
product = "prs"

[rtma]
domain = "alaska"

[gefs]
member = "avg"
save_dir = "/big-disk/ensembles"
```

`herbie models rtma` lists the options of a model and their values. A value that is not possible is ignored with a warning.

## In code

Arguments always win:

```python
from herbie.v2 import GFS

GFS("2026-12-20", step=0, save_dir="/tmp/weather", priority="google", overwrite=True)
```

## And the settings of v1?

Herbie v1 has its own file, `config.toml` in the same folder. The two do not affect each other, so you can use both versions side by side. Only the environment variables `HERBIE_SAVE_DIR` and `HERBIE_CONFIG_PATH` work for both.
