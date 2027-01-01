# Plan: NetCDF models in Herbie v2

Status: phases 0 to 3 are done, for `UKMOGlobal`, `UKV` and `ERA5`. Phase 4 is open. Measurements are from 2026-12-30 and 31. The rest of this page is the plan as it was; these parts were done differently:

- **No VirtualiZarr.** `_hdf5.py` finds the chunks of a selection with h5py and gets them all at the same time with Herbie's own requests. That was as fast or faster in every case that was measured (one run each, seconds):

  | Task | h5netcdf + s3fs | VirtualiZarr | `_hdf5.py` |
  |---|---|---|---|
  | ERA5 2 m temperature, 1 hour | 7.9 | 6.8 | 3.1 |
  | The same, 48 hours | 25.2 | 8.3 | 3.7 |
  | One place, 744 hours | 19.0 | 6.6 | 4.6 |
  | GraphCast, one field | 1.3 | 9.1 | 1.3 |

  It needs only h5py and h5netcdf, works with Python 3.11, and has the retries and limits of the other downloads. So there is no `engine=` for NetCDF, and no `s3fs`.
- **Levels are in hPa** in `sel=`, and coordinates have the names of the GRIB models, such as `isobaricInhPa`.
- **Variables are named after the files**, with the level and period: `wind_gust_at_10m_max_1h`.
- **`whole=True`** of `download()` gets the original ERA5 files.
- Values of ERA5 agree with ARCO-ERA5: 2 m temperature within 0.0008 K, 500 hPa temperature within 0.0004 K, hourly rain within 0.0013 mm.

**Target:** the release *after* the one that introduces v2 (2026.12.0). One small naming change is worth making *before* that release; see [Phase 0](#phase-0-before-v2-is-released).

**Proof of concept:** ERA5, and the Met Office global 10 km and UK 2 km models. After that the National Water Model, RTOFS and the AI-model archive.

## Summary

1. Add a base class `NetCDFModel`, next to `ListedModel`, instead of teaching every method of `HerbieModel` two formats.
2. The inventory is made from a **bucket listing**. One row is one file, which for ERA5 and the Met Office is one variable. `search=` works as it does for the Canadian models.
3. A new argument `sel=` cuts *inside* a file, by coordinate: `sel={"level": 500}`.
4. Small files are downloaded whole. Large files that hold many times are read remotely, only the chunks that are needed.
5. (Changed, see above.) `h5netcdf` is the default reader. **VirtualiZarr is an optional engine**, used for many times from one file, where it was about 3 times as fast. For one field it gains little or nothing, and it needs Python 3.12.

## What it should look like

```python
from herbie.v2 import ERA5, UKV, UKMOGlobal

# Met Office: one small file for each variable and step
H = UKMOGlobal("2026-12-28", step=6)
H.inventory("temperature")
H.download("temperature_at_screen_level")            # [Path], the original file
H.xarray("temperature_on_pressure_levels", sel={"pressure": 50000})

# ERA5: the date chooses the hour inside a file that holds a day or a month
H = ERA5("2025-01-05 04:00", product="pl")
H.xarray(":t:", sel={"level": 500})                  # reads 53 MB, not 1.3 GB

# A month at one place
ERA5(hours, product="sfc").xarray(":2t:", sel={"latitude": 40.75, "longitude": 248})
```

## What the files are like

Checked on the servers. All need no login.

| | Address | One file holds | Size | Archive |
|---|---|---|---|---|
| ERA5 pressure levels | `nsf-ncar-era5/e5.oper.an.pl/{YYYYMM}/` | 1 variable, 24 hours, 37 levels | T: 1272 MB | 1940 to 2026-09 |
| ERA5 surface | `.../e5.oper.an.sfc/{YYYYMM}/` | 1 variable, 1 month | 2 m T: 1134 MB | same |
| ERA5 accumulated | `.../e5.oper.fc.sfc.accumu/{YYYYMM}/` | 1 variable, half a month, by run and forecast hour | runoff: 30 MB | to 2026-08 |
| Met Office global | `met-office-atmospheric-model-data/global-deterministic-10km/{run}/` | 1 variable, 1 step | 2 m T: 7 MB; T on 37 levels: 158 MB | 2 years, rolling |
| Met Office UKV | `.../uk-deterministic-2km/{run}/` | 1 variable, 1 step | 2 m T: 1 MB; T on 33 levels: 23 MB | 2 years, rolling |

### Things that will surprise you

- **Met Office names begin with the valid time, not the run.** The folder is the run: `20261228T0000Z/20261228T0600Z-PT0006H00M-temperature_at_screen_level.nc`. This is useful: the prefix `{run}/{valid}` lists exactly one step in one request.
- **UKV has steps of 15 minutes** for 12 variables, such as rain rate, 2 m temperature and 10 m wind. Herbie's `step` is a whole number of hours.
- **UKV run lengths differ:** 120 h at 03 and 15 UTC; 54 h at 00, 06, 09, 12, 18 and 21; 12 h at all other hours.
- **Global run lengths differ:** 168 h at 00 and 12 UTC; 69 h at 06 and 18 (the AWS registry says 67). Steps are hourly to 54, 3-hourly to 144, then 6-hourly.
- **ERA5 pressure-level chunks are `(1 hour, all 37 levels, globe)`.** One level costs the same 53 MB as all levels. `sel={"level": 500}` saves memory and disk, not download, and the documentation must say so.
- **ERA5 variable names differ between file name and contents:** `128_167_2t` holds `VAR_2T`.
- **ERA5 accumulated fields have runs and steps:** runs at 06 and 18 UTC, forecast hours 1 to 12. This fits `date` and `step` well. The half-month file names use the *valid* end, so ranges of neighbouring files touch: treat them as start ≤ run < end.
- **Everything for one time is large.** All fields of one global step are about 1.3 GB. All 16 pressure-level variables of one ERA5 day are 17 GB.
- **Licences.** Met Office data are CC BY-SA 4.0. Keep the attributes in subset files, and put the attribution in the docstrings.

## Does VirtualiZarr help with subsetting?

Yes, for many times from one file. Not much for one field.

Wall-clock seconds to open + read, one run each, from a cloud machine through a proxy, so only large differences mean something. Both gave the same means.

| Task | h5netcdf + s3fs | VirtualiZarr 2.9 + obstore |
|---|--:|--:|
| ERA5 2 m T, 1 hour | 1.6 + 6.3 = 7.9 | 5.3 + 1.5 = 6.8 |
| ERA5 2 m T, 48 hours | 1.2 + 24.0 = 25.2 | 6.1 + 2.2 = **8.3** |
| ERA5 2 m T, one point, 744 hours | 1.1 + 17.9 = 19.0 | 5.2 + 1.4 = **6.6** |
| GraphCast, 1 field from a 5.9 GB run | 0.9 + 0.4 = **1.3** | 8.9 + 0.2 = 9.1 |

Why: VirtualiZarr first reads the position of every chunk of every variable, then fetches chunks in parallel. HDF5 reads only what it needs, but one chunk after the other. The first step pays off when many chunks follow, or when its result is kept.

It also costs something:

- VirtualiZarr 2.9 needs Python ≥ 3.12 and Zarr ≥ 3.5. Herbie supports 3.11, so it must be optional, like `gribberish`.
- Finding all chunks can be expensive. For the Met Office temperature on pressure levels (11,100 chunks of about 14 kB) it read 149 of 158 MB. **Such files must be downloaded whole.**

**Decision:** `engine="h5netcdf"` by default and `engine="virtualizarr"` as an option. Choosing automatically comes later, once there are measurements from ordinary internet connections. Keeping the chunk positions on disk would remove the 5–9 s for files that do not change; that is Phase 4.

## An alternative for ERA5: ARCO-ERA5

Google's ARCO-ERA5 is a Zarr store of 273 variables, whose attributes say it is valid to 2026-09-30. From the same machine, one hour of 2 m T took 2.2 + 0.4 s, and T at 500 hPa 2.4 + 3.3 s, faster than the NetCDF files.

`from_zarr()` already exists for this, so add `ERA5.from_zarr("arco")` in the same release. It has one chunk for each hour, so for long series at one point the NCAR monthly files should suit better (not measured). The Zarr store does not replace the NetCDF work: the Met Office and all later models need it.

## Design

### Where v2 assumes GRIB today

| Place | Assumption | For NetCDF |
|---|---|---|
| `_sources.py` | `Source = GribSource \| DirectorySource` | New `BucketSource` |
| `_base.py` `local_path` | One object is one local file | One local file for each row |
| `_base.py` `_index_df` | `.idx`, `.index` or GRIB headers | Bucket listing |
| `_base.py` `download()` | Joins byte ranges into one file | Never joins; returns a list |
| `_download.py` `_check_messages()` | Ranges begin with `GRIB` | Only whole files; compare the size |
| `_base.py` `xarray()`, `_xarray.py` | Engines `cfgrib`, `gribberish`; `remove_grib` | Own `xarray()` |
| `_collection.py` `_join()`, `xarray()` | Files can be joined; cfgrib finds the dimensions | Group by file, then `xr.concat` |
| `_times.py` `parse_step()` | Whole hours | Unchanged; see `minute` below |
| `crs.py`, `_attach_crs()` | `GRIB_*` attributes | Read CF `grid_mapping` with `pyproj.CRS.from_cf` |

### `BucketSource` (`_sources.py`)

Like `DirectorySource`, but lists an S3 bucket by prefix.

```python
@dataclass
class BucketSource:
    url: str                      # https://nsf-ncar-era5.s3.amazonaws.com
    prefix: str                   # e5.oper.an.pl/202501/
    file_pattern: str             # named groups become inventory columns
    parse_metadata: Callable[[str], dict | None] | None = None  # None: skip file
```

It uses `list_bucket()` from `_listing.py`, which already returns sizes. That function returns at most 1000 names. The listings here need fewer (88 for a UKV hour, 496 for an ERA5 month), but add paging, so that a longer listing is never cut short silently.

### `NetCDFModel` (`_netcdf.py`)

A subclass of `HerbieModel`, as `ListedModel` is. Constructor, options, priority, schedule, `latest()` and display stay the same.

- `_index_df`: rows from the bucket, with `variable`, `size`, `source`, `filename` and what the name tells.
- `download(search, sel=None)`: **always returns `list[Path]`**. Without `sel` it saves the original files under the same folders as the bucket. With `sel`, or for files with many times, it writes one small `.nc` for each row, named with a code for `search`, `sel` *and* the time.
- `xarray(search, sel=None, engine="h5netcdf")`: a Dataset, or a DataTree if grids or levels differ, as with GRIB.
- `_selection()`: what `date` and `step` choose inside a file. For ERA5 `{"time": date}`; empty for the Met Office.
- `REMOTE_READ`: `True` for ERA5, `False` for the Met Office.
- `sel` uses `method="nearest"` for single numbers with a tolerance of half a grid cell, slices for ranges, and an error that lists the coordinates if a name is wrong.
- **A guard:** `download()` or `xarray()` without `search` stops above a size limit (suggested: 5 GB) and tells the size. ERA5 needs this.

Why not one class for both formats: `HerbieModel` is 1,400 lines, and nearly every method above would branch. Models with both formats get two classes, as HRRR and HRRRAK do; for example `RTOFS` stays GRIB and `RTOFSGlobal` is NetCDF.

### The three templates

| | `UKMOGlobal` | `UKV` | `ERA5` |
|---|---|---|---|
| Product | — | — | `pl`, `sfc`, `vinteg`, `accumu`, `instan`, `meanflux`, `minmax`, `invariant` |
| Runs | 00, 06, 12, 18 | every hour | every hour; 06 and 18 for forecast products |
| Steps | by run hour | by run hour | 0; 1–12 for forecast products |
| Other options | — | `minute`: 0, 15, 30, 45 | — |
| Inventory columns | `variable`, `level`, `statistic` | same | `variable` (`2t`), `param` (`128_167`), `name` |

- The Met Office archive rolls, so a fixed `FIRST_RUN` is wrong. Add a "keeps the last 2 years" setting that `_reasons()` can use.
- `ERA5.latest()` would check two days hour by hour and find nothing, as NCAR is 3–4 months behind. Override it to list the newest month.
- ERA5 names for people come from `_variables.tsv`, which already has the ECMWF short names.
- Open question for the implementer: layouts of `meanflux`, `minmax` and `invariant` were not opened. Check them before writing the template.

### Many hours of one file

`ERA5(hours)` for January makes 744 objects that share **one** file. `HerbieCollection` must list the folder once, group by remote file, open each file once and select all times together. Without this the example with one month would open the same file 744 times. This is the largest single piece of work.

Join results of different steps along `step` and different runs along `time`, with the same dimension names as GRIB results, so that user code works for both.

### Dependencies

```toml
netcdf = ["h5netcdf>=1.6", "h5py>=3.12", "fsspec", "s3fs"]
virtualizarr = ["virtualizarr>=2.9; python_version >= '3.12'", "obstore", "h5py"]
```

Core dependencies do not change. Set the minimum versions after running CI with `lowest-direct`. Import all of these inside functions, as `AGENTS.md` asks, and name the missing extra in the error.

`h5netcdf` over `netCDF4`: it reads remote files through `fsspec`. It cannot read classic NetCDF (`CDF\x01`), which some STOFS, WAM-IPE and CBOFS files are. Recognise these by their first bytes and say so clearly. Reading them is not part of this plan.

## Work, in order

### Phase 0: before v2 is released

No release has `herbie.v2` yet (it is not in 2026.11.0), so names can still change without breaking anyone.

- [ ] Add `H.file` and `H.file_source`, with the meaning of `H.grib` and `H.grib_source`. Keep the old names for GRIB models.
- [ ] Rename `remove_grib=` to `remove_file=`.

These are the only changes for the coming release. If it is too close, skip them and add aliases later.

### Phase 1: listing and whole files — `UKMOGlobal`, `UKV`

- [ ] `BucketSource`, paging in `list_bucket()`, `NetCDFModel` with `inventory()` and `download()`
- [ ] `xarray()` for local files, with `sel=`, and the CRS from `grid_mapping`
- [ ] Both templates with their schedules, registered as in `AGENTS.md`
- [ ] Command line: `inventory` and `download` with several files as result
- [ ] The size guard

*Done when* the live tests find the newest run of both models, open one field at the surface and one on pressure levels, and `ds.herbie.crs` places a known UK city correctly.

This phase is useful on its own and could be released alone.

### Phase 2: reading inside remote files — `ERA5`

- [ ] Remote read with `h5netcdf`, `_selection()`, small `.nc` files with their attributes kept
- [ ] The `ERA5` template, its `latest()`, and `ERA5.from_zarr("arco")`
- [ ] Retries and clear errors for remote reads. They do not pass through `_http.py`, so its retries and error types do not apply by themselves.

*Done when* one hour of 2 m T transfers less than 100 MB, and equals the value from ARCO-ERA5.

### Phase 3: many files, and VirtualiZarr

- [ ] Group by file in `HerbieCollection`; join along `step` and `time`
- [ ] `engine="virtualizarr"`
- [ ] `scripts/benchmark_netcdf.py`, run on a home connection as well

*Done when* a month at one point opens each remote file once, and both engines give identical arrays.

**Release here.** Mark NetCDF support as experimental.

### Phase 4: afterwards

| Next | Why | What is new |
|---|---|---|
| `NWM` | Streamflow; no other source in Herbie | Streamflow is by river reach (2.8 million), not on a grid |
| `RTOFSGlobal` | Completes `RTOFS`: global surface and ice, 3-D by region | Curvilinear grid |
| AI-model archive | GraphCast, Pangu, FourCastNet, Aurora from 2 analyses | One file for each *run*: `step` selects inside the file |
| MOGREPS-G and MOGREPS-UK | Met Office ensembles, 30 days | Members; layout not looked at yet |
| Kept chunk positions | Removes 5–9 s of each VirtualiZarr open | Where to keep them, and when they are out of date |
| Search translation | `TMP:2 m` finds Met Office names | A table of names |

Not planned: native GFS files (`atmf` is 6.8 GB for each hour), unstructured meshes (STOFS), and archives that need a login (Copernicus Marine, CAMS, MERRA-2).

## Tests

- **Offline:** write tiny `.nc` files with the same dimensions, chunks and names in `tests/v2/conftest.py`. Its fake server needs S3 listings and range requests. Cover paging, both sides of a month and half-month boundary, `minute`, wrong `sel` names, and subset files that differ only in time.
- **Addresses:** one real address for each product in `test_model_urls.py`.
- **Live:** the existing nightly tests find new models by themselves. ERA5 is months behind, so give it an entry in `ARCHIVE` or `LATE`, and keep each test to one field.
- **Python 3.11:** everything except `engine="virtualizarr"` must pass.
- **Watch for:** `h5py` crashed (segmentation fault) when Python exited in one of my test scripts, which read through its own file-like object. The results had already been printed. The cause was not found. Close files explicitly, and test a clean exit in a subprocess.

## Documentation

- `AGENTS.md` ("Only add GRIB files") and `docs/v2/add-a-model.md`: how to add a NetCDF model
- The `RTOFS` docstring ("which Herbie does not read"), once `RTOFSGlobal` exists
- A page "NetCDF models": `sel=`, what a chunk is, and why one ERA5 level is not cheaper
- `scripts/scan_model.py`: show `.nc` files without `--all`
- "GRIB2" in the package description and `README.md`

## Risks

| Risk | What to do |
|---|---|
| Users start a 17 GB download by accident | Size guard; tell the size first |
| VirtualiZarr changes quickly | Optional, and in one function |
| Remote reads are slow from home | Measure in Phase 3; suggest whole files when many hours are needed |
| Two formats make `HerbieModel` hard to follow | Separate class; no `if netcdf` in the base |
| Herbie becomes a general downloader | Only gridded or model output with a date and a step |

## Decisions for the maintainer

1. **Names before v2 is released:** do Phase 0? *Recommended: yes.*
2. **UKV quarter hours:** an option `minute=15`, or fractions in `step`? *Recommended: `minute`, as `step` is a whole number throughout v2. `valid_date` must include it.*
3. **Return type:** always a list from `download()` of a NetCDF model? *Recommended: yes, even for one file, so that it never depends on the search.*
4. **Class names:** `UKMOGlobal` and `UKV`? *These are the names in common use.*
5. **First release:** after Phase 3, or the Met Office alone after Phase 1? *Recommended: after Phase 3, but Phase 1 can go first if time is short.*

## How this was measured

- File sizes and layouts: S3 listings of the run 2026-12-28 00 UTC and of ERA5 for 2025-01, and `h5py` on remote files.
- Speed: `xarray.open_dataset(engine="h5netcdf")` on `s3fs` (1 MB blocks), against VirtualiZarr's `HDFParser` with `xarray.open_zarr`. Versions: xarray 2026.12.0, h5netcdf 1.9.0, h5py 3.16.0, VirtualiZarr 2.9.0, zarr 3.5.0, Python 3.13.
- Fields: ERA5 2 m T of 2025-01; ERA5 T of 2025-01-01; GraphCast from GFS of 2026-12-01 00 UTC.
