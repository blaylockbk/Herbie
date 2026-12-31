## Brian Blaylock
## May 3, 2021

"""
============
Herbie Tools
============
"""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import Any, Union, Optional
from pathlib import Path
import traceback

import pandas as pd
import xarray as xr

from herbie.core import Herbie

log = logging.getLogger(__name__)

Datetime = Union[datetime, pd.Timestamp, str]

"""
🧵🤹🏻‍♂️ Notice! Multithreading and Multiprocessing is use

This is my first implementation of multithreading to create, download,
and read many Herbie objects. This drastically reduces the time it takes
to create a Herbie object (which is just looking for if and where a
GRIB2 file exists on the internet) and to download a file.
"""


def _validate_fxx(fxx: Union[int, Union[list[int], range]]) -> Union[list[int], range]:
    """Fast Herbie requires fxx as a list-like."""
    if isinstance(fxx, int) and not isinstance(fxx, bool):
        fxx = [fxx]

    if not isinstance(fxx, (list, range)):
        raise ValueError(f"fxx must be an int, list, or range. Gave {fxx}")

    return fxx


def _validate_DATES(DATES: Union[Datetime, list[Datetime]]) -> list[Datetime]:
    """Fast Herbie requires DATES as a list-like."""
    if isinstance(DATES, str):
        DATES = [pd.to_datetime(DATES)]
    elif not hasattr(DATES, "__len__"):
        DATES = [pd.to_datetime(DATES)]

    if not isinstance(DATES, (list, pd.DatetimeIndex)):
        raise ValueError(
            f"DATES must be a pandas-parsable datetime string or a list. Gave {DATES}"
        )

    return DATES


def Herbie_latest(n: int = 6, freq: str = "1h", **kwargs) -> Herbie:
    """Search for the most recent GRIB2 file (using multithreading).

    Parameters
    ----------
    n : int
        Number of attempts to try.
    freq : pandas-parsable timedelta string
        Time interval between each attempt.

    Examples
    --------
    When ``n=6``, and ``freq='1H'``, Herbie will look for the latest
    file within the last 6 hours (suitable for the HRRR model).

    When ``n=3``, and ``freq='6H'``, Herbie will look for the latest
    file within the last 18 hours (suitable for the GFS model).
    """
    current = pd.Timestamp.now("utc").tz_localize(None).floor(freq)
    DATES = pd.date_range(
        start=current - (pd.Timedelta(freq) * n),
        end=current,
        freq=freq,
    )
    FH = FastHerbie(DATES, **kwargs)
    return FH.file_exists[-1]


class FastHerbie:
    """Create many Herbie objects quickly."""

    def __init__(
        self,
        DATES: Union[Datetime, list[Datetime]],
        fxx: Union[int, list[int], range] = 0,
        *,
        max_threads: int = 50,
        **kwargs,
    ):
        """Create many Herbie objects with methods to download or read with xarray.

        Uses multithreading.

        .. note::
            Currently, Herbie objects looped by run datetime (date)
            and forecast lead time (fxx).

        Parameters
        ----------
        DATES : pandas-parsable datetime string or list of datetimes
        fxx : int or list of forecast lead times
        max_threads : int
            Maximum number of threads to use.
        kwargs :
            Remaining keywords for Herbie object
            (e.g., model, product, priority, verbose, etc.)

        Benchmark
        ---------
        Creating 48 Herbie objects
            - 1 thread took 16 s
            - 2 threads took 8 s
            - 5 threads took 3.3 s
            - 10 threads took 1.7 s
            - 50 threads took 0.5 s
        """
        self.DATES = _validate_DATES(DATES)
        self.fxx = _validate_fxx(fxx)

        kwargs.setdefault("verbose", False)

        ################
        # Multithreading
        self.tasks = len(self.DATES) * len(self.fxx)
        threads = min(self.tasks, max_threads)
        log.info(f"🧵 Working on {self.tasks} tasks with {threads} threads.")

        self.objects = []
        if self.tasks > 0:
            with ThreadPoolExecutor(threads) as exe:
                futures = [
                    exe.submit(Herbie, date=DATE, fxx=f, **kwargs)
                    for DATE in self.DATES
                    for f in self.fxx
                ]

                # Return list of Herbie objects in order completed
                for future in as_completed(futures):
                    if future.exception() is None:
                        self.objects.append(future.result())
                    else:
                        log.error(f"Exception has occured : {future.exception()}")
                        try:
                            future.result()
                        except Exception as e:
                            log.error(f"Exception details : {e}")
                            log.error(traceback.format_exc())

        log.info(f"Number of Herbie objects: {len(self.objects)}")

        # Sort the list of Herbie objects by lead time then by date
        self.objects.sort(key=lambda H: H.fxx)
        self.objects.sort(key=lambda H: H.date)

        self.objects = self.objects

        # Which files exist?
        self.file_exists = [H for H in self.objects if H.grib is not None]
        self.file_not_exists = [H for H in self.objects if H.grib is None]

        if len(self.file_not_exists) > 0:
            log.warning(
                f"Could not find {len(self.file_not_exists)}/{len(self.file_not_exists) + len(self.file_exists)} GRIB files."
            )

    def __len__(self) -> int:
        """Return the number of Herbie objects."""
        return len(self.objects)

    def df(self) -> pd.DataFrame:
        """Organize Herbie objects into a DataFrame.

        #? Why is this inefficient? Takes several seconds to display because the __str__ does a lot.
        """
        # Look each object up by date and lead time. The objects are sorted, which
        # may not be the order of DATES and fxx, and some may be missing.
        objects = {(H.date, H.fxx): H for H in self.objects}
        rows = [
            [objects.get((pd.to_datetime(DATE), f)) for f in self.fxx]
            for DATE in self.DATES
        ]
        return pd.DataFrame(
            rows, index=self.DATES, columns=[f"F{i:02d}" for i in self.fxx]
        )

    def inventory(self, search: Optional[str] = None):
        """Get combined inventory DataFrame.

        Useful for data discovery and checking your search before
        doing a download.
        """
        # NOTE: In my quick test, you don't gain much speed using multithreading here.
        dfs = []
        for i in self.file_exists:
            df = i.inventory(search)
            df = df.assign(FILE=i.grib)
            dfs.append(df)
        return pd.concat(dfs, ignore_index=True)

    def download(
        self, search: Optional[str] = None, *, max_threads: int = 20, **download_kwargs
    ) -> list[Path]:
        r"""Download many Herbie objects.

        Uses multithreading.

        Parameters
        ----------
        search : string
            Regular expression string to specify which GRIB messages to
            download.
        **download_kwargs :
            Any kwarg for Herbie's download method.

        Benchmark
        ---------
        Downloading 48 files with 1 variable (TMP:2 m)
            - 1 thread took 1 min 17 s
            - 2 threads took 36 s
            - 5 threads took 28 s
            - 10 threads took 25 s
            - 50 threads took 23 s
        """
        ###########################
        # Multithread the downloads
        if not self.file_exists:
            return []

        threads = min(len(self.file_exists), max_threads)
        log.info(f"🧵 Working on {len(self.file_exists)} tasks with {threads} threads.")

        outFiles = []
        with ThreadPoolExecutor(threads) as exe:
            futures = [
                exe.submit(H.download, search, **download_kwargs)
                for H in self.file_exists
            ]

            # Return list of Herbie objects in order completed
            for future in as_completed(futures):
                if future.exception() is None:
                    outFiles.append(future.result())
                else:
                    log.error(f"Exception has occured : {future.exception()}")

        return outFiles

    @staticmethod
    def _concat_steps(steps: dict, **kwargs) -> xr.Dataset:
        """Concatenate Datasets, grouped by lead time, along time and step."""
        # The defaults of xarray when this was written. It will change them.
        kwargs = {
            "compat": "no_conflicts",
            "data_vars": "all",
            "coords": "different",
            "join": "outer",
            **kwargs,
        }
        return xr.combine_nested(
            [
                xr.combine_nested(steps[step], concat_dim="time", **kwargs)
                for step in sorted(steps)
            ],
            concat_dim="step",
            **kwargs,
        )

    def xarray(
        self,
        search: Optional[str],
        *,
        max_threads: Optional[int] = None,
        **xarray_kwargs,
    ) -> Union[xr.Dataset, list[xr.Dataset]]:
        """Read many Herbie objects into an xarray Dataset.

        # TODO: Sometimes the Jupyter Cell always crashes when I run this.
        # TODO: "fatal flex scanner internal error--end of buffer missed"

        Uses multithreading (or multiprocessing).
        This would likely benefit from multiprocessing instead.

        Parameters
        ----------
        max_threads : int
            Control the maximum number of threads to use.
            If you use too many threads, you may run into memory limits.

        Benchmark
        ---------
        Opening 48 files with 1 variable (TMP:2 m)
            - 1 thread took 1 min 45 s
            - 2 threads took 55 s
            - 5 threads took 39 s
            - 10 threads took 39 s
            - 50 threads took 37 s
        """
        xarray_kwargs = dict(search=search, **xarray_kwargs)

        # NOTE: Multiprocessing does not seem to work because it looks
        # NOTE: like xarray objects are not pickleable.
        # NOTE: ``Reason: 'TypeError("cannot pickle '_thread.lock' object"``
        if max_threads:
            ###########################
            # Multithread the downloads
            # ! Only works sometimes
            # ! I get this error: "'EntryPoint' object has no attribute '_key'""
            threads = min(self.tasks, max_threads)
            log.info(f"🧵 Working on {self.tasks} tasks with {threads} threads.")
            with ThreadPoolExecutor(max_threads) as exe:
                futures = [
                    exe.submit(H.xarray, **xarray_kwargs) for H in self.file_exists
                ]
                # Return list of Herbie objects in order completed
                ds_list = [future.result() for future in as_completed(futures)]
        else:
            ds_list = [H.xarray(**xarray_kwargs) for H in self.file_exists]
        # If ds_list elements are lists, then we have multiple hypercubes per timestep
        # We need to arrange them by type of level and then sort/concat.
        hypercubes = {}
        for ds in ds_list:
            if isinstance(ds, list):
                log.debug("Multiple hypercubes found")
                for ds_hypercube in ds:
                    # any data var in the list can be used to determine the type of level
                    # b/c xarray returns individual hypercubes as datasets with data_vars attached
                    # to one and only one type of level.
                    data_var = list(ds_hypercube.data_vars)[0]
                    hypercube = ds_hypercube[data_var].attrs.get("GRIB_typeOfLevel")
                    hypercube_level_value = ds_hypercube[hypercube].values.tolist()
                    if hypercube + "_" + str(hypercube_level_value) not in hypercubes:
                        hypercubes[hypercube + "_" + str(hypercube_level_value)] = []
                    hypercubes[hypercube + "_" + str(hypercube_level_value)].append(
                        ds_hypercube
                    )
            elif isinstance(ds, xr.Dataset):
                log.debug("Single hypercube found")
                data_var = list(ds.data_vars)[0]
                hypercube = ds[data_var].attrs.get("GRIB_typeOfLevel")
                hypercube_level_value = ds[hypercube].values.tolist()
                if hypercube + "_" + str(hypercube_level_value) not in hypercubes:
                    hypercubes[hypercube + "_" + str(hypercube_level_value)] = []
                hypercubes[hypercube + "_" + str(hypercube_level_value)].append(ds)
            else:
                raise NotImplementedError(
                    f"Unknown object type encountered while reading GRIB files with xarray: {ds}"
                )
        for type_of_level, hypercube_ds_list in hypercubes.items():
            # Sort the DataSets, first by lead time (step), then by run time (time)
            hypercube_ds_list.sort(
                key=lambda x: x.step.data.max() if hasattr(x.step, "data") else 0
            )
            hypercube_ds_list.sort(
                key=lambda x: x.time.data.max() if hasattr(x.time, "data") else 0
            )
            # Group the DataSets by lead time. Files may be missing, so the
            # groups can have different lengths.
            steps = {}
            for ds in hypercube_ds_list:
                steps.setdefault(ds.step.data.max(), []).append(ds)
            # Concat DataSets, first by run time, then by lead time. A missing
            # file is filled with NaN.
            try:
                ds = self._concat_steps(steps, combine_attrs="drop_conflicts")
            except Exception:
                # TODO: I'm not sure why some cases doesn't like the combine_attrs argument
                ds = self._concat_steps(steps)
            if "valid_time" in ds.coords and any(
                len(group) < ds.sizes["time"] for group in steps.values()
            ):
                # The missing files have no valid_time, so compute it.
                attrs = ds.valid_time.attrs
                ds = ds.assign_coords(valid_time=ds.step + ds.time)
                ds.valid_time.attrs = attrs
            ds = ds.squeeze()
            hypercubes[type_of_level] = ds
        return (
            list(hypercubes.values())
            if len(hypercubes) > 1
            else list(hypercubes.values())[0]
        )
