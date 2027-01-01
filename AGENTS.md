# Working on Herbie

For people and coding agents who change this repository. Herbie finds, downloads and opens weather model data (GRIB2, and NetCDF for a few models). Most contributions add or repair a **model template**, so most of this file is about that.

## Rules

- **There are two APIs.** v1 is `src/herbie/*.py`, except `cli.py`, and `src/herbie/models/`. v2 is `src/herbie/v2/`. New work goes into v2. Do not change how v1 behaves, or its dependencies (`[project] dependencies` in `pyproject.toml`), unless that is the task.
- **v2 uses Polars.** Never import pandas in v2; a test checks this. Import slow or optional packages (xarray, cfgrib, gribberish, zarr) inside the function that needs them.
- **Never guess an address.** Look at the real server first, and check the finished template against it. A template that only looks right is worse than none.
- **Be gentle with NOMADS.** It blocks clients that send more than 120 requests a minute. Herbie keeps to this within one process, so never run two processes against NOMADS at once, and use a cloud bucket for trying things out if there is one.
- Use **uv** for packages and **ruff** for formatting. v2 is fully typed, and must work with Python 3.11.

## Set up and check

```bash
uv sync --extra extras --extra v2 --extra gribberish --extra netcdf

uv run pytest -n auto                    # all tests, offline, under a minute
uv run ruff format src/herbie/v2 src/herbie/cli.py tests
uv run ruff check src/herbie/v2 src/herbie/cli.py tests
uv run ty check src/herbie/v2 src/herbie/cli.py
```

CI runs the same checks, and the most used models on the real servers: `uv run pytest tests/live -m "live and smoke"`. [`tests/README.md`](tests/README.md) explains the tests.

## Where things are

| Path | What it is |
|---|---|
| `src/herbie/v2/models/` | The templates, one file for each family |
| `src/herbie/v2/_base.py` | `HerbieModel`: what every model can do |
| `src/herbie/v2/_collection.py` | Several dates, steps or options at once |
| `src/herbie/v2/_sources.py`, `_hosts.py` | Kinds of sources; addresses of servers |
| `src/herbie/v2/_listing.py` | `ListedModel`, for file names that cannot be predicted |
| `src/herbie/v2/_inventory.py`, `_headers.py` | Reading indexes, and files without one |
| `src/herbie/v2/_unique.py` | Finding fields that several products have in common |
| `src/herbie/v2/_table.py` | `Inventory`: the table of `H.inventory()`, and rows of it as a search |
| `src/herbie/v2/_http.py`, `_download.py` | All network access |
| `src/herbie/v2/preprocess.py` | Steps that change a file before it is saved, for `preprocess=` |
| `src/herbie/v2/_search_map.py` | Search translation |
| `src/herbie/v2/_variables.py`, `_variables.tsv` | Names of variables |
| `src/herbie/v2/_plot.py` | `H.plot()`: what goes on which map, reading it, and names of images |
| `src/herbie/v2/_draw.py` | Drawing one map |
| `src/herbie/v2/_fields.py` | Names, levels and times of fields, and what belongs together |
| `src/herbie/v2/_layers.py`, `_styles.py` | Grids and projections; units, colors and contours. The VS Code extension uses these and `_fields.py` too |
| `src/herbie/v2/logo.py`, `_logo.svg`, `_logo_dark.svg` | The logo for figures; the VS Code extension uses it too |
| `src/herbie/v2/cli.py`, `src/herbie/cli.py` | The `herbie` command, and what starts it |
| `tests/v1/`, `tests/v2/` | Tests without internet, for each API |
| `tests/live/` | Tests with the real servers |
| `tests/fake_internet.py`, `tests/fake_grib.py` | Small GRIB files at real addresses, for tests without internet |
| `tests/outages.py` | Skips live tests if a server does not answer, and reports it |
| `tests/v1/addresses.txt` | All addresses that v1 makes |
| `scripts/scan_model.py` | Shows which files a server has |

## Add or repair a model

The full guide, with all kinds of sources and options, is `docs/v2/add-a-model.md`. Read it before writing a template. These are the steps.

### 1. Scan the server

Give the script one run of the model. It replaces dates, hours, lead times and members, and counts files with the same pattern once:

```bash
uv run python scripts/scan_model.py s3://noaa-hrrr-bdp-pds/hrrr.20261220/conus/hrrr.t00z.
```

```text
files  index  steps                    pattern
   49  .idx   0-48                     hrrr.{date}/conus/hrrr.t{HH}z.wrfsfcf{step}.grib2
   19  .idx   0-18                     hrrr.{date}/conus/hrrr.t{HH}z.wrfsubhf{step}.grib2
```

It takes `s3://`, `gs://` and `https://` addresses. `--depth 2` goes further down in web folders, and `--all` also shows files that are not GRIB.

Where to look:

- NOMADS: <https://nomads.ncep.noaa.gov/pub/data/nccf/com/>. It keeps a few days.
- NOAA's cloud archives: <https://registry.opendata.aws/collab/noaa/>
- What each file contains: <https://www.nco.ncep.noaa.gov/pmb/products/>

Find out all of this before you write code:

- **Other run hours.** Long runs often happen only at 00, 06, 12 and 18 UTC.
- **Other lead times.** Is there a file for step 0? Does the spacing change, as in `1-48, 51-192 every 3`?
- **An old date.** Names and folders change over the years. The oldest date gives `FIRST_RUN`.
- **The index.** Is it `x.grib2.idx`, `x.idx`, or missing?
- **Every server**, as mirrors can use other folders or lack some products.

Files must be GRIB, or NetCDF-4 with one variable in each file in a public S3 bucket. For the second kind use `NetCDFModel` with a `BucketSource`; `ukmo.py` is an example, and `era5.py` has files with many times. Classic NetCDF, BUFR and other formats do not fit.

### 2. Write the template

Put it in the file of its family in `src/herbie/v2/models/`. `uvi.py` is a short example, `rtma.py` has options that depend on each other, and `mrms.py` lists its files.

```python
class MyModel(HerbieModel):
    """
    One line about the model.

    Parameters
    ----------
    product : {'sfc', 'prs'}, default 'sfc'
        What each value means.
    """

    MODEL_NAME = "MyModel"  # The same as the name of the class.
    MODEL_DESCRIPTION = "One line about the model"
    MODEL_ORIGIN = "NOAA"  # Who makes it.
    MODEL_TYPES = ("Regional",)
    MODEL_WEBSITES = {"NCEP products": "https://..."}

    CYCLES = (0, 6, 12, 18)
    STEPS = range(0, 49)
    FIRST_RUN = datetime(2021, 3, 1)

    PARAMS = {
        "product": {
            "default": "sfc",
            "valid": ["sfc", "prs"],
            "descriptions": {"sfc": "Surface fields", "prs": "Pressure levels"},
        },
    }

    def __init__(
        self,
        date: DateLike,
        step: StepLike = None,
        *,
        product: Literal["sfc", "prs"] | None = None,
        **common: Unpack[Common],
    ) -> None:
        super().__init__(date, step, product=product, **common)

    def _build_sources(self) -> Mapping[str, Source]:
        d, product = self.date, self.params["product"]
        return mirrors(
            f"mymodel.{d:%Y%m%d}/mymodel.t{d:%H}z.{product}.f{self.step:03d}.grib2",
            {"aws": aws("noaa-mymodel-pds"), "nomads": f"{NOMADS}/mymodel/prod"},
        )
```

Required, and checked by `tests/v2/test_templates.py`:

| What | Rule |
|---|---|
| `MODEL_NAME` | Equal to the class name |
| `MODEL_DESCRIPTION`, docstring | Not empty; the docstring explains the options |
| `MODEL_ORIGIN` | Who makes the model, not whose server has it. Its full name is in `ORIGINS` in `_base.py`; join several with ` + ` |
| `MODEL_TYPES` | A tuple with `"Global"` or `"Regional"`, and then what else fits: `"Analysis"` (also for a reanalysis), `"Observations"` or `"AI"`. Their meaning is in `TYPES` in `_base.py` |
| `MODEL_WEBSITES` | At least one `https://` link |
| `PARAMS` | Each text in `valid` has a description. `default` and `aliases` lead to a valid value. An option without `valid` has a `help` text |
| `__init__` | Names every option in `PARAMS`. The `Literal` holds exactly the texts of `valid` and `aliases` |

Good to know:

- `_build_sources()` returns the addresses of **one** file, best server first. All sources must be copies of the same file. Files with another grid, area or content need an option.
- It must not use the network. Making an object is always instant.
- A schedule (`CYCLES`, `STEPS`, `FIRST_RUN`, `LAST_RUN`) stops nobody. It explains why a file is missing and makes `latest()` faster. Override `_cycles()` or `_steps()` if it depends on the product or date.
- Use `_validate_params()` to refuse combinations that never exist, and say which ones do.
- For files without an index, use `index=[]` in `mirrors()`, or `index_suffixes=[]` in `GribSource`.
- If a file changed its name over time, choose by `self.date`, and add a test for both sides of the change.

### 3. Register it

1. `src/herbie/v2/models/__init__.py`: the import and `__all__`
2. `src/herbie/v2/_namespace.py`: the import in the class `Herbie`
3. `scripts/update_model_table.py`: a family in `FAMILIES`. Then run it: `uv run python scripts/update_model_table.py`. It also updates the models in `docs/llms.txt`
4. `docs/api_reference/v2.rst`: the list of classes
5. `SOURCES` in `src/herbie/v2/_config.py`, only if the model has a source with a new name

The `herbie` command, the notebook view and the live tests then find the model by themselves.

### 4. Check the addresses

Look at one file on every server:

```bash
uv run herbie status -m mymodel -d 2026-12-20 -f 6 --product prs
uv run herbie inventory -m mymodel -d 2026-12-20 -f 6
```

Then check all combinations of the options. Save this outside the repository and run it with `uv run python`:

```python
from itertools import product

from herbie.v2 import RTMA as Model

DATE, STEP = "2026-12-20 12:00", 0
options = {name: o["valid"] for name, o in Model.PARAMS.items() if "valid" in o}
for values in product(*options.values()):
    chosen = dict(zip(options, values))
    try:
        H = Model(DATE, STEP, **chosen, verbose=False)
        print("ok     " if H else "MISSING", chosen, H.grib or H.SOURCES)
    except ValueError as error:
        print("refused", chosen, error)
```

Explain every `MISSING`: correct the address, refuse the combination in `_validate_params()`, or describe it in the schedule. Repeat this for the first and last step, another run hour, and a date near `FIRST_RUN`. If there are hundreds of combinations and the files are only on NOMADS, check a selection.

**`if H:` tells you whether the file exists.** `H.resolve()` always returns the object, so `H.resolve() is not None` proves nothing. `H.grib` is the address that was found, or `None`.

### 5. Test it

Add the end of one real address, copied from the server, to `tests/v2/test_model_urls.py`. This keeps later changes from breaking it:

```python
def test_uvi_at_noon():
    """The file ``d1`` is for hour 48."""
    url = UVI(RUN, step=48, product="uv.noontime").SOURCES["nomads"].url
    assert url.endswith("/uvi.20261222/uv.noontime.t12z.d1.grib2")
```

Then use the real servers. This finds the newest run of each product, reads its contents, and downloads and opens one field:

```bash
uv run pytest tests/live/test_v2.py -m live -k "MyModel-"
```

A test that is *skipped* has checked nothing; read why. If the model has ended, is very late, or needs a storm or an office, add it to `ARCHIVE`, `LATE` or the special cases in `tests/live/test_v2.py`. All live tests run on GitHub every night.

## Work on the command line

The command is `src/herbie/v2/cli.py`, and needs the `[v2]` extra. `src/herbie/cli.py` starts it, or says what to install. There is no v1 command. Try a change with `uv run herbie ...`.

- **Results go to stdout, everything else to stderr**, so that output can be piped. Use `print()` for results and `_complain()` for errors.
- **Exit codes:** 0 if everything worked, 1 if a file was missing or failed, 2 if the command was written wrongly.
- One missing file must not stop the others; use `_each()`.
- To add a command, call `add(...)` in `_parser()` and write a function that takes `args` and returns the exit code. Give it `shared` for the options that choose files, and `select` for `--subset` and `--where`.
- Options of a model, such as `--member`, come from its `PARAMS`. Do not add them to the parser.
- The command must stay thin. What it does should also be possible in Python.
- Test it in `tests/v2/test_cli.py` with the fixture `command`, which returns the exit code, stdout and stderr. Describe it in `docs/user_guide/cli.md`.

## Work on the core

- All requests go through `_http.py`. It repeats failed requests, limits the rate, and keeps "the file is missing" apart from "the server did not answer". Do not report a server error as a missing file.
- Raise the errors in `_errors.py`, and say in the message what the user can do next.
- Offline tests use the fixture `fake`, which makes small models, or `web`, which puts files at real addresses for the real templates. A test without the marker `live` fails if it asks for anything on the internet.
- Real index files are in `tests/v2/fixtures/`. Add a small one if you support a new format.
- The code in `docs/v2` is checked against the models and their options. After changing a notebook, or output that one shows, run `scripts/run_notebooks.py`.

## Before a pull request

- [ ] The four commands in *Set up and check* pass.
- [ ] For a template: all combinations were checked against the server, and the live test passed and was not skipped.
- [ ] A bug fix has a test that fails without it.
- [ ] `docs/llms.txt` is still right, if you changed how v2 is used.
- [ ] The documentation describes the change, and `docs/v2/whats-new.md` mentions it if users will notice.
- [ ] The description says which servers and dates you checked, and what you could not check.
