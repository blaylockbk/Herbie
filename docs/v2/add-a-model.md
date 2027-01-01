# Add a Model

A model in Herbie is a small Python class, called a *template*. It says where the files are and which options the model has. Everything else, such as searching, downloading and the notebook view, comes from the class `HerbieModel`.

You can add one for your own use, share it as a plugin, or add it to Herbie for everybody.

## A complete example

This is a template for files on your own server or on any web address:

```python
from herbie.v2.templates import GribSource, HerbieModel


class MyWRF(HerbieModel):
    """Our own WRF forecasts."""

    MODEL_NAME = "MyWRF"
    MODEL_DESCRIPTION = "WRF of our group"
    MODEL_ORIGIN = "Our group"
    MODEL_TYPES = ("Regional",)

    CYCLES = (0, 12)
    STEPS = range(0, 49)

    PARAMS = {
        "product": {
            "default": "d02",
            "valid": ["d01", "d02"],
            "aliases": {"outer": "d01", "inner": "d02"},
            "descriptions": {
                "d01": "The large area, 9 km",
                "d02": "The small area, 3 km",
            },
        },
    }

    def _build_sources(self):
        product = self.params["product"]
        path = f"{self.date:%Y%m%d%H}/wrf_{product}_f{self.step:02d}.grib2"
        return {"work": GribSource(f"https://data.example.com/wrf/{path}")}
```

That is all. It works like every other model:

```python
H = MyWRF("2026-12-20 12:00", step=6, product="inner")
H.xarray(":TMP:2 m above ground")
```

`self.date`, `self.step` and `self.params` are already checked when `_build_sources()` runs: the date is in UTC, the step is a whole number, and an alias such as `"inner"` has been replaced by `"d02"`.

## The parts

Everything that a template needs is in `herbie.v2.templates`.

### Sources

`_build_sources()` returns the addresses of **one** file, the best first. Sources are copies of the same file on different servers, so they share one local copy. Files that differ, for example in grid or area, need an option in `PARAMS` instead.

| Class | For |
|---|---|
| `GribSource(url)` | A GRIB file with an index at `url + ".idx"` |
| `GribSource(url, index_suffixes=[])` | A GRIB file without an index. Herbie reads the fields from the file itself |
| `EccodesGribSource(url)` | A GRIB file with an index in the format of ECMWF |
| `LocalSource(path)` | A GRIB file on this computer, with or without an index |
| `DirectorySource(url, file_pattern=...)` | A folder with one file for each field, as in Canada. If the folder is very large, `listing` can name a shorter list, as in `navy.py` |
| `BucketSource(bucket, prefix, file_pattern=...)` | NetCDF files in a public Amazon S3 bucket, one for each variable. Only for a `NetCDFModel`; see below |

If several servers have the same file, `mirrors()` saves typing:

```python
from herbie.v2.templates import NOMADS, aws, mirrors


def _build_sources(self):
    return mirrors(
        f"rap.{self.date:%Y%m%d}/rap.t{self.date:%H}z.awp130pgrbf{self.step:02d}.grib2",
        {"aws": aws("noaa-rap-pds"), "nomads": f"{NOMADS}/rap/prod"},
    )
```

### Files on your computer

Use `LocalSource` for files that you already have, such as the output of your own model:

```python
from herbie.v2.templates import HerbieModel, LocalSource


class MyLocalWRF(HerbieModel):
    """WRF forecasts on this computer."""

    MODEL_NAME = "MyLocalWRF"
    MODEL_DESCRIPTION = "WRF of our group, on the data drive"

    def _build_sources(self):
        folder = f"/data/wrf/{self.date:%Y%m%d%H}"
        return {"disk": LocalSource(f"{folder}/wrf_d02_f{self.step:02d}.grib2")}
```

Herbie uses the file where it is. It never copies the whole file, changes it, or writes next to it: `H.download()` returns its path, and `H.download(search)` saves the selected fields in `save_dir`. An index (`.idx` or `.index`) next to the file is used. Without one, Herbie reads the fields from the file, and remembers them in `save_dir` until the file changes.

You can list a server after it, for files that are not on the disk:

```python
def _build_sources(self):
    path = f"{self.date:%Y%m%d%H}/wrf_d02_f{self.step:02d}.grib2"
    return {
        "disk": LocalSource(f"/data/wrf/{path}"),
        "work": GribSource(f"https://data.example.com/wrf/{path}"),
    }
```

### Options

Each entry of `PARAMS` is an argument of the class.

| Key | Meaning |
|---|---|
| `default` | The value if the user gives none |
| `valid` | All possible values. Without it, everything is accepted |
| `aliases` | Other names for a value |
| `descriptions` | What each value means, for the notebook view and `herbie list` |
| `help` | What the option is for |

Override `_validate_params()` if some combinations of options are not possible.

### Schedule

These are optional. They never stop anybody from asking for a file. They make the error useful when a file is missing, and `latest()` faster.

| Attribute | Meaning |
|---|---|
| `CYCLES` | Hours at which the model runs |
| `STEPS` | Lead times that it has |
| `FIRST_STEP` | The first lead time, if that is not 0 |
| `FIRST_RUN`, `LAST_RUN` | The first and last run that can be found |
| `REPLACED_BY` | What to use after a model has ended |

If they depend on the product or the date, override the methods `_cycles()` and `_steps()`.

### Files with an unknown time in the name

Some files have the exact time at which they were made in their name, such as `MRMS_PrecipRate_00.00_20240507-010042.grib2.gz`. Use `ListedModel` instead of `HerbieModel` for these. It lists the files on the server the first time one is needed. You write how to list them (`_list()`), how to recognize them (`_name_pattern()`) and which one to use (`_choose()`). The templates of [MRMS](https://github.com/blaylockbk/Herbie/blob/main/src/herbie/v2/models/mrms.py) and [NDFD](https://github.com/blaylockbk/Herbie/blob/main/src/herbie/v2/models/ndfd.py) are examples.

Files that end in `.gz` are unpacked while they are downloaded.

### NetCDF files

Use `NetCDFModel` for a model with NetCDF-4 files in a public Amazon S3 bucket that have one variable each. The inventory is made from the names of the files:

```python
from herbie.v2.templates import BucketSource, NetCDFModel, aws


class MyOcean(NetCDFModel):
    """Our own ocean forecasts."""

    MODEL_NAME = "MyOcean"
    MODEL_DESCRIPTION = "Ocean model of our group"

    def _build_sources(self):
        return {
            "work": BucketSource(
                bucket=aws("my-ocean-model"),
                prefix=f"{self.date:%Y%m%d%H}/f{self.step:03d}/",
                file_pattern=r"(?P<variable>\w+)\.nc",
            )
        }
```

The names of coordinates are changed to those of the other models, and a map projection is read from the file. If a file holds many times, also set `REMOTE_READ = True` and define `_time_dims()`, as in [`era5.py`](https://github.com/blaylockbk/Herbie/blob/main/src/herbie/v2/models/era5.py). See [NetCDF models](netcdf.md) for what users can do with it.

## Share it as a plugin

A package can add models to Herbie. Name them in its `pyproject.toml`:

```toml
[project.entry-points."herbie.v2.models"]
MyWRF = "my_package.models:MyWRF"
```

After installing the package, the model is there for everyone who uses Herbie, also in the `herbie` command:

```python
from herbie.v2 import Herbie

Herbie.MyWRF("2026-12-20 12:00")
```

A model needs its own name; a plugin cannot replace a model that Herbie has. To change one, make a subclass with another name, such as `class MyHRRR(HRRR)`. If a plugin cannot be loaded, Herbie gives a warning that says why, and everything else works.

Templates for v1 are registered as `herbie.plugins`. One package can have both, so its users can choose:

```toml
[project.entry-points."herbie.plugins"]
my_wrf = "my_package.v1:my_wrf"

[project.entry-points."herbie.v2.models"]
MyWRF = "my_package.v2:MyWRF"
```

Keep the two in separate modules, so that the templates for v1 also work for people without the `v2` extra.

The [Herbie Plugin Tutorial](https://github.com/blaylockbk/herbie-plugin-tutorial) is a complete package with examples of both, which you can copy.

## Add it to Herbie

New models are welcome. Every template in Herbie is made in the same steps.

**1. Look at the files.** This script lists a folder or a cloud bucket, and shows the patterns in the file names, the lead times, and whether there is an index:

```bash
uv run python scripts/scan_model.py https://nomads.ncep.noaa.gov/pub/data/nccf/com/uvi/prod/uvi.20261224/
uv run python scripts/scan_model.py s3://noaa-hrrr-bdp-pds/hrrr.20261224/conus/hrrr.t00z.
```

Look at an old date as well. Names often change over the years.

**2. Write the class** in `src/herbie/v2/models/`, together with related models. [`uvi.py`](https://github.com/blaylockbk/Herbie/blob/main/src/herbie/v2/models/uvi.py) is a short one to start from. In Herbie, a template also has:

- an `__init__` that names every option, with a `Literal` type, so that editors can suggest the values,
- a docstring that explains the options,
- `MODEL_ORIGIN`, which says who makes the model, such as `"NOAA"`. Add the full name of a new one to `ORIGINS` in `src/herbie/v2/_base.py`,
- `MODEL_TYPES`, which says what kind of model it is: `"Global"` or `"Regional"`, and then `"Analysis"` (also for a reanalysis), `"Observations"` or `"AI"` if they fit. An example is `("Global", "AI")`,
- `MODEL_WEBSITES`, with links about the model.

**3. Add it to the lists**: `src/herbie/v2/models/__init__.py`, the `Herbie` class in `src/herbie/v2/_namespace.py`, and `FAMILIES` in `scripts/update_model_table.py`. Then update the table of [supported models](supported-models.md) and the list for [AI assistants](ai-assistants.md):

```bash
uv run python scripts/update_model_table.py
```

**4. Test it.** Add the address of one real file to `tests/v2/test_model_urls.py`. The other tests find new models by themselves, and check that the options, types and lists agree:

```bash
uv run pytest tests/v2 -n auto
uv run pytest tests/live/test_v2.py -m live -k MyModel
uv run ruff format src/herbie/v2 tests/v2
uv run ruff check src/herbie/v2 tests/v2
```

The second command uses the real servers: it looks for the newest run, downloads one field and opens it. If a server does not answer, the test is skipped, and the last lines say so.

**5. Open a pull request.** Thank you!
