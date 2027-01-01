## Brian Blaylock
## January 28, 2023

"""Wrapper for wgrib2.

Crop, filter, regrid and convert GRIB2 files on your computer with ``wgrib2``.

This needs the ``wgrib2`` command, which Herbie does not install. It is available
for Linux and macOS from conda-forge (``pixi global install wgrib2``), but not for
Windows.

Usage
-----

.. code:: python

    from herbie import wgrib2

    # What is in the file
    print(wgrib2.inventory("file.grib2"))

    # Keep some fields, a box of longitudes and latitudes, or both
    wgrib2.region("file.grib2", (-114, -109, 37, 42))
    wgrib2.subset("file.grib2", ":TMP:2 m", extent=(-114, -109, 37, 42))

    # Winds
    wgrib2.earth_relative("file.grib2")
    wgrib2.wind_speed_direction("file.grib2")

    # Another grid, or another format
    wgrib2.regrid("file.grib2", extent=(-114, -109, 37, 42), spacing=0.1)
    wgrib2.to_netcdf("file.grib2")

    # Values, as a DataFrame
    wgrib2.stats("file.grib2")
    wgrib2.points("file.grib2", [(-111.97, 40.77)], ":TMP:2 m")

    # Many files at once: a list, or a folder
    wgrib2.combine(["f00.grib2", "f01.grib2"], "all.grib2", ":TMP:2 m")
    wgrib2.ensemble_stats(["m01.grib2", "m02.grib2"], "stats.grib2", ":TMP:2 m")
    wgrib2.region("folder", (-114, -109, 37, 42))

    # Anything else that wgrib2 can do
    wgrib2.run("file.grib2", "-match", ":TMP:", "-stats")

Every GRIB2 file that is written gets an index file (``.idx``) next to it. The
original file is never changed, unless you ask ``region`` to do so with
``name=None``.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from shutil import which
from typing import TYPE_CHECKING

from herbie import Path

if TYPE_CHECKING:
    import pandas as pd

VECTORS = {
    "UGRD": "VGRD",
    "VUCSH": "VVCSH",
    "UFLX": "VFLX",
    "UGUST": "VGUST",
    "USTM": "VSTM",
    "VDFUA": "VDFVA",
    "MAXUW": "MAXVW",
    "UOGRD": "VOGRD",
    "UICE": "VICE",
    "U-GWD": "V-GWD",
    "USSD": "VSSD",
}
"""Variables that are the two components of a vector, as wgrib2 knows them."""

SAME_PACKING = ("-set_grib_type", "same", "-set_grib_max_bits", 24)
"""Pack values as in the original file, and with the same precision.

wgrib2 leaves out everything beyond 16 bits by default. These options only work for
those that follow them in the command.
"""

INTERPOLATIONS = ("bilinear", "bicubic", "neighbor", "budget")


class WGRIB2Error(subprocess.CalledProcessError):
    """The wgrib2 command failed. The message includes what wgrib2 said."""

    def __str__(self) -> str:
        """Return the message of wgrib2 with the usual one."""
        said = "\n".join(
            line.strip()
            for line in (self.stderr or "").splitlines()
            if line.strip() and "arg list to wgrib2" not in line
        )
        text = f"{super().__str__()}\n{said}".strip()
        if "shared librar" in said or "Library not loaded" in said:
            text += (
                "\nwgrib2 is installed, but a library that it needs is missing. "
                "If that is libjasper, install an older one with it: "
                "conda install -c conda-forge wgrib2 'jasper<4.3'"
            )
        return text


def run_command(cmd, stdin=None):
    """Run a command given as a list of arguments and return its stdout.

    The command is run without a shell, so file paths, region names and
    extents are passed to wgrib2 as single arguments and are never
    interpreted by a shell.
    """
    if cmd[0] is None:
        raise FileNotFoundError(
            "wgrib2 was not found on your PATH. On Linux and macOS, install it "
            "with 'pixi global install wgrib2' or 'conda install -c conda-forge "
            "wgrib2', and restart Python. It is not available for Windows."
        )
    cmd = [str(i) for i in cmd]
    p = subprocess.run(
        cmd,
        shell=False,
        capture_output=True,
        encoding="utf-8",
        input=stdin,
        check=False,
    )
    if p.returncode:
        raise WGRIB2Error(p.returncode, cmd, p.stdout, p.stderr)
    return p.stdout


def _files(path, suffix: str = ".grib2", *, made: str | None = None) -> list[Path]:
    """Return the files to work on.

    Parameters
    ----------
    path
        A file, a list of files, or a folder, which is searched with its subfolders.
    suffix
        End of the file names in a folder.
    made
        Prefix of files that Herbie makes. In a folder, those that were made from
        another file there are left out, so that they are not used again.
    """
    if isinstance(path, (list, tuple)):
        if not path:
            raise ValueError("The list of files is empty.")
        return [_file(i) for i in path]
    path = Path(path).expand()
    if not path.is_dir():
        return [_file(path)]
    files = sorted(path.rglob(f"*{suffix}"))
    if made:
        known = set(files)
        files = [
            f
            for f in files
            if not f.name.startswith(made)
            or f.with_name(f.name.removeprefix(made)) not in known
        ]
    if not files:
        raise ValueError(f"No grib2 files were found in {path}")
    return files


def _file(path) -> Path:
    path = Path(path).expand()
    if not path.is_file():
        raise FileNotFoundError(f"There is no file {path}")
    return path


def _one_or_all(path, results: list):
    """Return one result by itself, unless the files were given as a list."""
    if len(results) == 1 and not isinstance(path, (list, tuple)):
        return results[0]
    return results


def _box(extent) -> tuple[float, float, float, float]:
    """Check an extent, and make its longitudes increase from west to east."""
    if len(extent) != 4:
        raise TypeError("Region extent must be (lon_min, lon_max, lat_min, lat_max)")
    lon_min, lon_max, lat_min, lat_max = extent
    if lon_min > lon_max:  # Across the 180th or the prime meridian.
        lon_max += 360
    if lat_min > lat_max or not 0 <= lon_max - lon_min <= 360:
        raise ValueError(
            f"{tuple(extent)} is not a region. "
            "It must be (lon_min, lon_max, lat_min, lat_max)."
        )
    return lon_min, lon_max, lat_min, lat_max


def _pair(
    lines: list[str], vectors: dict[str, str] = VECTORS
) -> tuple[list[tuple[str, str]], list[str]]:
    """Find the lines of an inventory that are the components of a vector.

    Returns
    -------
    The pairs, and the components for which there is no other one.
    """
    second = {v: u for u, v in vectors.items()}
    waiting: dict[tuple, list[str]] = {}
    for line in lines:
        _, _, date, variable, *rest = line.split(":")
        if variable in second:
            waiting.setdefault((second[variable], date, *rest), []).append(line)

    pairs, alone = [], []
    for line in lines:
        _, _, date, variable, *rest = line.split(":")
        if variable in vectors:
            found = waiting.get((variable, date, *rest))
            if found:
                pairs.append((line, found.pop(0)))
            else:
                alone.append(line)
    return pairs, alone + [line for left in waiting.values() for line in left]


def _refuse_alone(alone: list[str]) -> None:
    if alone:
        raise ValueError(
            "Both components of a vector are needed, but one is missing for:\n"
            + "\n".join(alone)
        )


def _numbers(key: str, text: str) -> list[int]:
    """Return the values of ``key=`` in the output of wgrib2, one for each field."""
    return [int(n) for n in re.findall(rf":{key}=(\d+)", text)]


def _directions(text: str) -> list[str]:
    """Return what the vectors are relative to, from the output of wgrib2."""
    return re.findall(r"winds\([^)]*\)", text)


def _refuse_narrow(grids: str) -> None:
    """Refuse latitude-longitude grids that wgrib2 cannot interpolate.

    Its library takes a grid that is not wider than 1 degree for one that goes
    around the world, and gives wrong values without an error.
    """
    pattern = r"lat-lon grid:\((\d+) x .*?\blon \S+ to \S+ by ([\d.]+)"
    for nx, spacing in set(re.findall(pattern, grids, re.DOTALL)):
        if (int(nx) - 1) * float(spacing) <= 1:
            raise ValueError(
                "wgrib2 gives wrong values if it interpolates from or to a "
                "latitude-longitude grid that is not wider than 1 degree of "
                "longitude. Use a wider region. You can crop it afterwards."
            )


class _WGRIB2:
    """Wrapper for wgrib2 program."""

    # PATH to wgrib2 executable
    wgrib2 = which("wgrib2")

    @property
    def version(self) -> str:
        """Version of the wgrib2 that is installed."""
        try:
            out = self.run("-version")
        except WGRIB2Error as error:
            out = error.stdout  # It exits with code 8 although this works.
            if not out.strip():
                raise
        return out.split()[0].removeprefix("v")

    def run(self, *args, stdin=None):
        """Run wgrib2 with any arguments, and return what it prints.

        Use this for features that have no method here. ``wgrib2 -help all``
        lists them.

        Parameters
        ----------
        *args
            The arguments, each as its own value and without quotes for a shell.
        stdin : str, optional
            Text for the standard input, such as an inventory for ``-i``.

        Examples
        --------
        >>> wgrib2.run("file.grib2", "-match", ":TMP:2 m", "-stats")
        """
        return run_command([self.wgrib2, *args], stdin)

    def inventory(self, FILE, match=None):
        """Return wgrib2-style inventory of GRIB2 file.

        Parameters
        ----------
        FILE : path-like
            Path to the GRIB2 file.
        match : str, optional
            Only return the fields that match this regular expression, the same
            kind as you search with in Herbie. For example ``":TMP:2 m"``.
        """
        FILE = Path(FILE).expand()
        out = self.run("-s", FILE)
        if not out.strip():
            raise ValueError(f"There are no GRIB2 fields in {FILE}")
        if match is None:
            return out
        found = [i for i in out.splitlines(keepends=True) if re.search(match, i)]
        if not found:
            raise ValueError(f"No fields in {FILE} match {match!r}")
        return "".join(found)

    def create_inventory_file(self, path, suffix=".grib2"):
        """Create and save wgrib2 inventory files for GRIB2 file/files.

        Note that this will overwrite any existing inventory file.

        Parameters
        ----------
        path : path-like, or list of them
            If path is a file, then make inventory file for that file.
            If path is a directory, then make inventory files for all
            files with the indicated suffix.
        suffix : {".grib2", ".grib", ".grb", etc.}
            If path specified is a directory, then this is the suffix to
            look for GRIB2 files.
        """
        idx_files = []
        for f in _files(path, suffix):
            f_idx = Path(f"{f}.idx")
            f_idx.write_text(self.inventory(f), encoding="utf-8")
            idx_files.append(f_idx)
        return _one_or_all(path, idx_files)

    def region(self, path, extent, *, name="region", suffix=".grib2", create_idx=True):
        """Subset a GRIB2 file by geographical region.

        The values at the grid points stay as they are. On a map projection, the
        new file is the smallest rectangle of grid points that holds the whole
        region, so it also has some points outside of it.

        See https://www.cpc.ncep.noaa.gov/products/wesley/wgrib2/small_grib.html

        Parameters
        ----------
        path : path-like, or list of them
            Path to the grib2 file you wish to subset into a region.
            If path is a file, then make region subset for that file.
            If path is a directory, then make region subset for all
            files with the indicated suffix.
        extent : 4-item tuple or list
            Longitude and Latitude bounds representing the region of interest.
            (lon_min, lon_max, lat_min, lat_max) : float
            Longitudes can be -180 to 180 or 0 to 360. A region can cross the
            180th meridian, as in ``(170, -170, 50, 60)``.
        name : str
            Name of the region. Output grib will be saved to a new file with
            the ``name`` prepended to the filename. If None, the original
            file is replaced.
        suffix : {".grib2", ".grib", ".grb", etc.}
            If path specified is a directory, then this is the suffix to
            look for GRIB2 files.
        create_idx : bool
            If True, then make an inventory file for the GRIB2 region subest.

        See Also
        --------
        subset : The same for some of the fields.
        """
        box = _box(extent)
        prefix = None if name is None else f"{name}_"

        OUTFILES = []
        for f in _files(path, suffix, made=prefix):
            OUTFILE = f if prefix is None else f.with_name(prefix + f.name)
            lines = self.inventory(f).splitlines()
            with self._writing(OUTFILE, len(lines), create_idx=create_idx) as draft:
                self._crop(f, lines, box, draft)
            OUTFILES.append(OUTFILE)
        return _one_or_all(path, OUTFILES)

    def subset(self, path, match=None, *, extent=None, output=None):
        """Write some of the fields, a region, or both, to a new GRIB2 file.

        Parameters
        ----------
        path : path-like, or list of them
            A GRIB2 file, a list of files, or a folder with ``.grib2`` files.
        match : str, optional
            Regular expression for the fields to keep, the same kind as you
            search with in Herbie. All of them if left out.
        extent : 4-item tuple or list, optional
            Region to keep; see :meth:`region`.
        output : path-like, optional
            The file to write, which is replaced if it exists, or a folder for
            several files. By default, each new file is next to its original, with
            ``subset_`` before its name.

        Returns
        -------
        Path of the new file, or a list of them

        Examples
        --------
        >>> wgrib2.subset("file.grib2", ":[UV]GRD:10 m", extent=(-114, -109, 37, 42))
        """
        if match is None and extent is None:
            raise ValueError("Say what to keep with match, extent, or both.")
        box = None if extent is None else _box(extent)

        def make(file: Path, new: Path) -> None:
            lines = self.inventory(file, match).splitlines()
            with self._writing(new, len(lines)) as draft:
                if box is None:
                    self._with_fields(file, lines, "-grib", draft)
                else:
                    self._crop(file, lines, box, draft)

        return self._each(path, output, "subset_", make)

    def combine(self, paths, output, match=None):
        """Join the fields of several GRIB2 files in one file.

        Parameters
        ----------
        paths : list of path-like, or a folder
            The files, in the order that you want. In a folder, all ``.grib2``
            files are used, sorted by name.
        output : path-like
            The file to write, which is replaced if it exists. It cannot be one of
            the files to join, also not by being in the same folder.
        match : str, optional
            Regular expression for the fields to use. All of them if left out.

        Returns
        -------
        Path of the new file

        Examples
        --------
        >>> wgrib2.combine(["f01.grib2", "f02.grib2"], "precip.grib2", ":APCP:")
        """
        output = self._joined_output(paths, output)
        files = _files(paths)
        fields = [self.inventory(f, match).splitlines() for f in files]
        with self._writing(output, sum(map(len, fields))) as draft:
            part = draft.with_name("part")
            with open(draft, "wb") as joined:
                for file, lines in zip(files, fields):
                    self._with_fields(file, lines, "-grib", part)
                    with open(part, "rb") as new:
                        shutil.copyfileobj(new, joined)
        return output

    def vector_relative(self, path):
        """
        Check if vector quantities are "grid relative" or "earth relative".

        See "What are Earth and Grid Relative Winds" on https://www.cpc.ncep.noaa.gov/products/wesley/wgrib2/new_grid_intro.html

        Read my thought on the subject
        https://github.com/blaylockbk/pyBKB_v2/blob/master/demos/HRRR_earthRelative_vs_gridRelative_winds.ipynb

        Parameters
        ----------
        path : path-like
            Path to the grib2 file.

        Returns
        -------
        set
            ``{"winds(grid)"}`` if the vectors are relative to the grid,
            ``{"winds(N/S)"}`` if they are relative to the earth, or both. Only
            the vectors in the file count, if it has any.

        See Also
        --------
        earth_relative : Make them relative to the earth.
        """
        path = Path(path).expand()
        lines = self.inventory(path).splitlines()
        names = {*VECTORS, *VECTORS.values()}
        vectors = [i for i in lines if i.split(":")[3] in names]
        out = self._with_fields(path, vectors or lines, "-vector_dir")
        relative = set(_directions(out))

        if relative == {"winds(grid)"}:
            print("All winds are grid-relative winds.")
        elif relative == {"winds(N/S)"}:
            print("All winds are earth-relative winds.")
        else:
            print("Mixed vector relative winds; pay attention to output.")
        return relative

    def ensemble_stats(self, path, output, match=None):
        """Calculate the mean, spread and percentiles of an ensemble.

        Parameters
        ----------
        path : path-like, or list of them
            The GRIB2 files with the members: one file, a list of files, or a folder
            with ``.grib2`` files.
        output : path-like
            The file to write, which is replaced if it exists.
        match : str, optional
            Regular expression for the fields to use. All of them if left out. This
            takes memory for all members of a field at once.

        Returns
        -------
        Path of the new file
            For each field it has the minimum, maximum, mean and spread of all
            members, and the 10th, 25th, 50th, 75th and 90th percentile.

        Examples
        --------
        >>> wgrib2.ensemble_stats(files, "stats.grib2", ":TMP:2 m")
        """
        if int(self.version.split(".")[0]) < 3:
            raise RuntimeError(
                "Older versions of wgrib2 give wrong statistics of ensembles. "
                f"You have {self.version}, and need 3.0.0 or newer."
            )
        output = self._joined_output(path, output)
        with self._writing(output, None) as draft:
            everything = self.combine(path, draft.with_name("members"), match)
            members: dict[tuple, list[str]] = {}
            for line in self.inventory(everything).splitlines():
                about = line.split(":")[2:]
                field = tuple(i for i in about if not i.startswith("ENS="))
                if len(field) == len(about):
                    raise ValueError(f"This field is not of an ensemble member: {line}")
                members.setdefault(field, []).append(line)
            alone = [lines[0] for lines in members.values() if len(lines) == 1]
            if alone:
                raise ValueError("There is only one member with:\n" + "\n".join(alone))
            # The members of a field must follow each other.
            lines = [line for lines in members.values() for line in lines]
            self._with_fields(
                everything, lines, *SAME_PACKING, "-ens_processing", draft, 0
            )

            written = {tuple(i.split(":")[2:6]) for i in self._lines(draft)}
            if written != {field[:4] for field in members}:
                raise RuntimeError("wgrib2 did not make statistics of all fields.")
        return output

    def earth_relative(self, path, *, output=None):
        """Make a GRIB2 file with winds that are relative to the earth.

        On a map projection such as the one of the HRRR, U and V often point along
        the rows and columns of the grid. This rotates them, so that U is
        to the east and V to the north. The grid stays the same. All other fields,
        and vectors that are earth-relative already, are copied as they are.

        Parameters
        ----------
        path : path-like, or list of them
            A GRIB2 file, a list of files, or a folder with ``.grib2`` files.
            They must have both components of each vector.
        output : path-like, optional
            The file to write, which is replaced if it exists, or a folder for
            several files. By default, each new file is next to its original, with
            ``earth_`` before its name.

        Returns
        -------
        Path of the new file, or a list of them

        See Also
        --------
        vector_relative : See if this is needed.
        """

        def make(file: Path, new: Path) -> None:
            lines = self.inventory(file).splitlines()
            with self._writing(new, len(lines)) as draft:
                self._rotate(file, lines, draft)

        return self._each(path, output, "earth_", make)

    def wind_speed_direction(self, path, match=None, *, output=None):
        """Calculate wind speed and direction from U and V.

        Parameters
        ----------
        path : path-like, or list of them
            A GRIB2 file, a list of files, or a folder with ``.grib2`` files.
            The winds can be relative to the grid or to the earth; the direction
            is always relative to the earth.
        match : str, optional
            Regular expression to choose from the winds, such as ``":10 m"``.
            It must match both U and V.
        output : path-like, optional
            The file to write, which is replaced if it exists, or a folder for
            several files. By default, each new file is next to its original, with
            ``wind_`` before its name.

        Returns
        -------
        Path of the new file, or a list of them
            They have the speed (``WIND``, in m/s) and the direction that the wind
            comes from (``WDIR``, in degrees) for each pair of ``UGRD`` and ``VGRD``.
        """

        def make(file: Path, new: Path) -> None:
            lines = self.inventory(file, match).splitlines()
            pairs, alone = _pair(lines, {"UGRD": "VGRD"})
            _refuse_alone(alone)
            if not pairs:
                raise ValueError(f"There are no UGRD and VGRD to use in {file}")
            winds = [line for pair in pairs for line in pair]
            with self._writing(new, len(winds)) as draft:
                if "winds(grid)" in self._with_fields(file, winds, "-vector_dir"):
                    rotated = draft.with_name("rotated")
                    self._rotate(file, winds, rotated)
                    file, winds = rotated, self.inventory(rotated).splitlines()
                self._with_fields(
                    file,
                    winds,
                    *self._packing(file, winds),
                    "-wind_speed",
                    draft,
                    "-wind_dir",
                    draft,
                )

        return self._each(path, output, "wind_", make)

    def regrid(
        self,
        path,
        *,
        extent=None,
        spacing=None,
        like=None,
        grid=None,
        match=None,
        interpolation="bilinear",
        output=None,
    ):
        """Interpolate a GRIB2 file to another grid.

        Choose the new grid with ``extent`` and ``spacing``, with ``like``, or with
        ``grid``. Vectors in the new file are always relative to the earth. Points
        outside of the original grid have no value.

        wgrib2 cannot interpolate between grids that are not wider than 1 degree of
        longitude, so those give an error.

        Parameters
        ----------
        path : path-like, or list of them
            A GRIB2 file, a list of files, or a folder with ``.grib2`` files.
        extent : 4-item tuple or list, optional
            Region of a latitude-longitude grid, (lon_min, lon_max, lat_min, lat_max).
        spacing : float, optional
            Degrees between the points of that grid.
        like : path-like, optional
            A GRIB2 file with the grid that you want. Its first field is used.
        grid : 3-item tuple or list, optional
            A grid in the words of wgrib2, for example
            ``("lambert:262.5:38.5", "237.28:1799:3000", "21.138:1059:3000")``. See
            https://www.cpc.ncep.noaa.gov/products/wesley/wgrib2/new_grid.html
        match : str, optional
            Regular expression for the fields to use. All of them if left out.
        interpolation : {"bilinear", "bicubic", "neighbor", "budget"}
            Use ``"neighbor"`` for categories, such as the type of soil or
            precipitation. ``"budget"`` is an average of the area around each point,
            which is best for precipitation and for a much coarser grid.
        output : path-like, optional
            The file to write, which is replaced if it exists, or a folder for
            several files. By default, each new file is next to its original, with
            ``regrid_`` before its name.

        Returns
        -------
        Path of the new file, or a list of them

        Examples
        --------
        >>> wgrib2.regrid("hrrr.grib2", extent=(-114, -109, 37, 42), spacing=0.05)
        >>> wgrib2.regrid("gfs.grib2", like="hrrr.grib2")
        """
        given = (extent is not None, spacing is not None)
        if any(given) + (like is not None) + (grid is not None) != 1:
            raise ValueError("Use extent and spacing, or like, or grid.")
        if any(given) and not all(given):
            raise ValueError("extent and spacing must be used together.")
        if interpolation not in INTERPOLATIONS:
            raise ValueError(f"interpolation must be one of {INTERPOLATIONS}")
        if extent is not None:
            grid = self._lonlat_grid(_box(extent), spacing)
        if like is not None:
            like = _file(like)
        elif isinstance(grid, str) or len(grid) != 3:
            raise TypeError("grid must have three items, as for wgrib2 -new_grid")

        def make(file: Path, new: Path) -> None:
            lines = self.inventory(file, match).splitlines()
            pairs, alone = _pair(lines)
            _refuse_alone(alone)
            # wgrib2 leaves out a vector if V does not come directly after U.
            after = dict(pairs)
            seconds = set(after.values())
            ordered = []
            for line in lines:
                if line not in seconds:
                    ordered += [line, after[line]] if line in after else [line]

            with self._writing(new, len(lines)) as draft:
                target = grid
                if like is not None:
                    first = self.inventory(like).splitlines()[0]
                    target = self._grid_of(like, first, draft.with_name("grid"))
                self._new_grid(file, ordered, target, interpolation, draft)

        return self._each(path, output, "regrid_", make)

    def to_netcdf(self, path, match=None, *, output=None):
        """Convert a GRIB2 file to a compressed NetCDF-4 file.

        The variables have names like ``TMP_2maboveground``, and ``time`` is the
        valid time. All fields must be on the same latitude-longitude, Gaussian,
        Mercator, Lambert or polar stereographic grid.

        Two fields cannot have the same name and time, such as the precipitation of
        the last hour and of the whole run. You get an error if there are any, and
        can choose one of them with ``match``.

        Parameters
        ----------
        path : path-like, or list of them
            A GRIB2 file, a list of files, or a folder with ``.grib2`` files.
        match : str, optional
            Regular expression for the fields to convert. All of them if left out.
        output : path-like, optional
            The file to write, which is replaced if it exists, or a folder for
            several files. By default, it has the name of the original, with the
            suffix ``.nc``.

        Returns
        -------
        Path of the new file, or a list of them
        """

        def make(file: Path, new: Path) -> None:
            lines = self._netcdf_order(file, self.inventory(file, match).splitlines())
            with self._replacing(new) as draft:
                # Names with the member, probability and so on, if there are any.
                names = ("-set_ext_name", 1)
                self._with_fields(file, lines, *names, "-nc4", "-netcdf", draft)
                if not draft.is_file():
                    raise RuntimeError(
                        f"wgrib2 did not write a NetCDF file from {file}. "
                        "Maybe it was installed without support for NetCDF."
                    )

        return self._each(path, output, "", make, suffix=".nc")

    def stats(self, path, match=None) -> pd.DataFrame:
        """Calculate the minimum, mean and maximum of fields.

        Use it to check files quickly, without opening them.

        Parameters
        ----------
        path : path-like, or list of them
            A GRIB2 file, a list of files, or a folder with ``.grib2`` files.
        match : str, optional
            Regular expression for the fields to use. All of them if left out.

        Returns
        -------
        pandas.DataFrame
            One row for each field: the file, what it is, the number of points and
            how many of them have no value (``missing``), ``min``, ``mean`` and
            ``max``. The mean gives every grid point the same weight.
        """
        import pandas as pd

        nan = float("nan")
        rows = []
        for file in _files(path):
            lines = self.inventory(file, match).splitlines()
            out = self._with_fields(file, lines, "-T", "-VT", "-stats").splitlines()
            for line, text in zip(lines, out, strict=True):
                found = dict(re.findall(r":(\w+)=([^:]+)", text))
                points, missing = int(found["ndata"]), int(found["undef"])
                values = {
                    name: float(found[name]) if missing < points else nan
                    for name in ("min", "mean", "max")
                }
                rows.append(
                    {
                        **self._describe(file, line, found),
                        "points": points,
                        "missing": missing,
                        **values,
                    }
                )
        return pd.DataFrame(rows)

    def points(self, path, points, match=None) -> pd.DataFrame:
        """Get the values at the grid points nearest to some places.

        This is a quick way to make a time series from many files.

        Parameters
        ----------
        path : path-like, or list of them
            A GRIB2 file, a list of files, or a folder with ``.grib2`` files.
        points : list of (longitude, latitude), or DataFrame
            The places. A DataFrame needs the columns ``longitude`` and
            ``latitude``, as for ``ds.herbie.pick_points``.
        match : str, optional
            Regular expression for the fields to use. All of them if left out.

        Returns
        -------
        pandas.DataFrame
            One row for each field and place, with the file, what the field is,
            the place, the grid point that was used, and the value. The value is
            missing if the place is outside of the grid.

        Examples
        --------
        >>> wgrib2.points(files, [(-111.97, 40.77)], ":TMP:2 m")
        """
        import pandas as pd

        if hasattr(points, "columns"):
            points = list(zip(points["longitude"], points["latitude"]))
        points = [(float(lon), float(lat)) for lon, lat in points]
        if not points:
            raise ValueError("There are no points.")
        for lon, lat in points:
            if not (-360 <= lon <= 360 and -90 <= lat <= 90):
                raise ValueError(f"({lon}, {lat}) is not a (longitude, latitude).")
        # A command can only have some thousand arguments.
        batches = [points[i : i + 1000] for i in range(0, len(points), 1000)]

        nan = float("nan")
        rows = []
        for file in _files(path):
            lines = self.inventory(file, match).splitlines()
            abouts, nears = [], [[] for _ in lines]
            for batch in batches:
                wanted = [arg for lon, lat in batch for arg in ("-lon", lon, lat)]
                out = self._with_fields(file, lines, "-T", "-VT", *wanted).splitlines()
                abouts = [
                    self._describe(
                        file, line, dict(re.findall(r":(\w+)=([^:]+)", text))
                    )
                    for line, text in zip(lines, out, strict=True)
                ]
                for near, text in zip(nears, out, strict=True):
                    near += re.findall(r":lon=([^,]+),lat=([^,]+),val=([^:\s]+)", text)
            for about, near in zip(abouts, nears):
                for (lon, lat), found in zip(points, near, strict=True):
                    grid_lon, grid_lat, value = map(float, found)
                    if grid_lon == 999:  # Outside of the grid.
                        grid_lon = grid_lat = nan
                    rows.append(
                        {
                            **about,
                            "longitude": lon,
                            "latitude": lat,
                            "grid_longitude": (grid_lon + 180) % 360 - 180,
                            "grid_latitude": grid_lat,
                            "value": nan if value > 9.998e20 else value,
                        }
                    )
        return pd.DataFrame(rows)

    # ------------------------------------------------------------------------
    # Helpers. An inventory is used as a list of lines, which also says which
    # fields wgrib2 should read, and in which order.

    def _with_fields(self, path, lines: Sequence[str], *args) -> str:
        """Run wgrib2 on the fields in these lines of the inventory."""
        return self.run(path, "-i", *args, stdin="\n".join(lines) + "\n")

    def _each(
        self,
        path,
        output,
        prefix: str,
        make: Callable[[Path, Path], None],
        *,
        suffix: str | None = None,
    ):
        """Make a new file from each file, and return their paths."""
        files = _files(path, made=prefix)
        several = len(files) > 1 or isinstance(path, (list, tuple))
        names = [
            prefix + (f.name if suffix is None else f.with_suffix(suffix).name)
            for f in files
        ]
        if output is None:
            new = [f.with_name(name) for f, name in zip(files, names)]
        else:
            output = Path(output).expand()
            if output.is_file() and several:
                raise ValueError(f"output must be a folder for several files: {output}")
            if several or output.is_dir():
                new = [output / name for name in names]
            else:
                new = [output]
        if len(set(new)) < len(new):
            raise ValueError(
                "Some of the files have the same name, so one would replace the other."
            )
        originals = {f.resolve() for f in files}
        for file in new:
            if file.resolve() in originals:
                raise ValueError(f"output is the same as an original file: {file}")
        for file, name in zip(files, new):
            name.parent.mkdir(parents=True, exist_ok=True)
            make(file, name)
        return _one_or_all(path, new)

    @staticmethod
    def _joined_output(paths, output) -> Path:
        """Return the path of a file that is made from all files together."""
        output = Path(output).expand()
        if output.resolve() in {f.resolve() for f in _files(paths)}:
            raise ValueError(f"output is also one of the original files: {output}")
        output.parent.mkdir(parents=True, exist_ok=True)
        return output

    def _lines(self, path: Path) -> list[str]:
        """Return the inventory of a new file, which can be empty or missing."""
        if not path.is_file() or not path.stat().st_size:
            return []
        return self.inventory(path).splitlines()

    @staticmethod
    def _describe(file: Path, line: str, times: dict[str, str]) -> dict:
        """Return the columns of a table that say what a field is."""
        import pandas as pd

        _, _, _, variable, level, forecast, *more = line.split(":")
        return {
            "file": str(file),
            "variable": variable,
            "level": level,
            "forecast": ":".join([forecast, *more]).strip(":"),
            "time": pd.to_datetime(times["D"], format="%Y%m%d%H%M%S"),
            "valid_time": pd.to_datetime(times["vt"], format="%Y%m%d%H%M%S"),
        }

    @contextmanager
    def _replacing(self, output: Path) -> Generator[Path]:
        """Give a path to write to, and move that file to *output* in the end.

        If something fails, nothing is left behind, and an older file is kept.
        """
        with tempfile.TemporaryDirectory(dir=output.parent, prefix=".wgrib2-") as tmp:
            draft = Path(tmp) / "draft"
            yield draft
            os.replace(draft, output)

    @contextmanager
    def _writing(
        self, output: Path, count: int | None, *, create_idx: bool = True
    ) -> Generator[Path]:
        """Do the same for a GRIB2 file with *count* fields, and index it."""
        idx = Path(f"{output}.idx")
        with self._replacing(output) as draft:
            yield draft
            lines = self._lines(draft)
            if count is not None and len(lines) != count:
                # wgrib2 leaves out what it cannot do, without an error.
                raise RuntimeError(
                    f"wgrib2 only wrote {len(lines)} of {count} fields, so {output} "
                    "was not saved. Maybe it does not support this grid."
                )
            idx.unlink(missing_ok=True)  # It would describe the older file.
        if create_idx:
            idx.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _crop(self, path, lines: list[str], box, draft: Path) -> None:
        """Write the smallest rectangle of the grid that holds the box."""
        lon_min, lon_max, lat_min, lat_max = box
        bounds = (f"{lon_min}:{lon_max}", f"{lat_min}:{lat_max}")
        about = ("-npts", "-checksum", 3)
        before = self._with_fields(
            path, lines, *about, *SAME_PACKING, "-small_grib", *bounds, draft
        )

        # wgrib2 writes the whole grid if there is no point of it in the box.
        after = _numbers("npts", self.run(draft, "-npts"))
        whole = {
            grid: line
            for line, grid, old, new in zip(
                lines, _numbers("sec3_cksum", before), _numbers("npts", before), after
            )
            if old == new
        }
        if whole:
            inside = ("-rpn", "1", "-undefine", "out-box", *bounds, "-stats")
            stats = self._with_fields(path, list(whole.values()), *inside)
            if any(
                points == undefined
                for points, undefined in zip(
                    _numbers("ndata", stats), _numbers("undef", stats)
                )
            ):
                raise ValueError(
                    f"No grid points of {path} are in the region "
                    f"(lon_min={lon_min}, lon_max={lon_max}, "
                    f"lat_min={lat_min}, lat_max={lat_max})."
                )

    def _netcdf_order(self, path, lines: list[str]) -> list[str]:
        """Sort fields by time, and refuse those that would replace each other."""
        times = re.findall(r":vt=(\d+)", self._with_fields(path, lines, "-VT"))
        fields: dict[tuple, str] = {}
        for line, time in zip(lines, times, strict=True):
            _, _, _, variable, level, _, *more = line.split(":")
            other = fields.setdefault((time, variable, level, *more), line)
            # Some files have the same field twice, which does not matter.
            if other.split(":")[2:] != line.split(":")[2:]:
                raise ValueError(
                    "These fields would have the same name and time in the NetCDF "
                    f"file. Choose one of them with match:\n{other}\n{line}"
                )
        # wgrib2 can only add times at the end.
        return [fields[key] for key in sorted(fields, key=lambda key: key[0])]

    def _grid_of(self, path, line: str, template: Path) -> tuple:
        """Return the grid of a field, for ``-new_grid``.

        The field is copied first. If wgrib2 reads the grid from the file that it
        is working on, it loses its place there and misses a field.
        """
        path, lines = self._straight(
            path,
            [line],
            self._with_fields(path, [line], "-grid"),
            template.with_name("straight_grid"),
        )
        self._with_fields(path, lines, "-grib", template)
        return ("grib", template, 1)

    def _straight(self, path, lines, grids: str, new: Path) -> tuple[Path, list[str]]:
        """Copy the fields if every other row of their grid goes backwards.

        The files of the NBM and NDFD are like this, and ``-new_grid`` leaves out
        their fields without an error.
        """
        if "WE|EW" not in grids:
            return path, lines
        world = ("-180:180", "-90:90")
        self._with_fields(path, lines, *SAME_PACKING, "-small_grib", *world, new)
        return new, self._lines(new)

    def _packing(self, path, lines: list[str]) -> tuple:
        """Return the options to pack values that are calculated from vectors.

        wgrib2 packs them like the original, and with the same precision. A field
        with only one value has none, so then the result would be rounded to whole
        numbers.
        """
        names = {*VECTORS, *VECTORS.values()}
        vectors = [line for line in lines if line.split(":")[3] in names]
        if vectors:
            bits = re.findall(
                r"nbits=(\d+)", self._with_fields(path, vectors, "-scaling")
            )
            if "0" in bits:
                return (*SAME_PACKING, "-set_bin_prec", 16)
        return SAME_PACKING

    def _new_grid(self, path, lines, grid, interpolation, draft: Path) -> None:
        """Interpolate fields, in which V comes directly after U."""
        grids = self._with_fields(path, lines, "-grid")
        _refuse_narrow(grids)
        path, lines = self._straight(
            path, lines, grids, draft.with_name(f"straight_{draft.name}")
        )
        self._with_fields(
            path,
            lines,
            *self._packing(path, lines),
            "-new_grid_vectors",
            ":".join(f"{u}:{v}" for u, v in VECTORS.items()),
            "-new_grid_winds",
            "earth",
            "-new_grid_interpolation",
            interpolation,
            "-new_grid",
            *grid,
            draft,
        )
        if draft.is_file() and draft.stat().st_size:
            _refuse_narrow(self.run(draft, "-grid"))

    def _rotate(self, path, lines: list[str], draft: Path) -> None:
        """Write the fields in the same order, with earth-relative vectors."""
        pairs, alone = _pair(lines)
        about = self._with_fields(path, lines, "-vector_dir", "-checksum", 3)
        relative = dict(zip(lines, _directions(about), strict=True))
        _refuse_alone([line for line in alone if relative[line] == "winds(grid)"])

        # wgrib2 rotates vectors while it interpolates. With the same grid and the
        # nearest neighbor, every point keeps its own value.
        grids = dict(zip(lines, _numbers("sec3_cksum", about), strict=True))
        groups: dict[int, list[str]] = {}
        for pair in pairs:
            if relative[pair[0]] == "winds(grid)":
                groups.setdefault(grids[pair[0]], []).extend(pair)
        rotated = [line for group in groups.values() for line in group]
        done = set(rotated)
        copied = [line for line in lines if line not in done]

        parts = []
        if copied:
            parts.append(draft.with_name("copied"))
            self._with_fields(path, copied, "-grib", parts[-1])
        for number, group in enumerate(groups.values()):
            template = draft.with_name(f"grid{number}")
            grid = self._grid_of(path, group[0], template)
            parts.append(draft.with_name(f"rotated{number}"))
            self._new_grid(path, group, grid, "neighbor", parts[-1])

        joined = draft.with_name("joined")
        with open(joined, "wb") as out_file:
            for part in parts:
                with open(part, "rb") as in_file:
                    shutil.copyfileobj(in_file, out_file)
        written = self._lines(joined)
        if len(written) != len(lines):
            raise RuntimeError(
                f"wgrib2 could not rotate all vectors in {path}. "
                "Maybe it does not support this grid."
            )
        now = dict(zip([*copied, *rotated], written))
        self._with_fields(joined, [now[line] for line in lines], "-grib", draft)

    @staticmethod
    def _lonlat_grid(box, spacing: float) -> tuple[str, str, str]:
        """Return a latitude-longitude grid in the words of wgrib2."""
        if spacing <= 0:
            raise ValueError("spacing must be more than 0")
        lon_min, lon_max, lat_min, lat_max = box
        # A little more, as 0.3 / 0.1 is just less than 3.
        nx = int((lon_max - lon_min) / spacing + 1e-6) + 1
        ny = int((lat_max - lat_min) / spacing + 1e-6) + 1
        if nx > 1 and (nx - 1) * spacing > 360 - spacing / 2:
            nx -= 1  # Around the world; the last column is the first one.
        return (
            "latlon",
            f"{lon_min % 360}:{nx}:{spacing}",
            f"{lat_min}:{ny}:{spacing}",
        )


wgrib2 = _WGRIB2()
