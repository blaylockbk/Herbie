"""Print the versions of Herbie and everything it can use."""

import importlib.metadata
import platform
import re
import shutil
import subprocess
import sys

import herbie

_ABOUT_EXTRAS = {
    "v2": "the v2 API and command line",
    "cfgrib": "read GRIB with cfgrib",
    "gribberish": "read GRIB with gribberish",
    "netcdf": "read NetCDF models",
    "zarr": "read Zarr stores",
    "vscode": "the VS Code extension",
    "plot": "maps and figures",
    "metpy": "derived variables",
    "scikit-learn": "nearest points",
    "pygrib": "read GRIB with pygrib",
}
_NOTEBOOKS = ["ipykernel", "ipywidgets", "jupyterlab", "notebook"]


def _dependencies() -> dict[str, list]:
    """
    Return ``{extra: requirements}`` for this system; the core ones are under "".

    They are read from the installed package, so this list is never outdated.
    A package is listed once, under the first extra that needs it.
    """
    from packaging.requirements import Requirement

    info = importlib.metadata.metadata("herbie-data")
    extras = info.get_all("Provides-Extra") or []
    required = [Requirement(text) for text in info.get_all("Requires-Dist") or []]

    groups: dict[str, list] = {}
    seen = {"herbie-data"}  # Some extras only name other extras.
    order = [*_ABOUT_EXTRAS, *extras]
    for extra in ["", *sorted(set(extras), key=order.index)]:
        for item in sorted(required, key=lambda item: item.name.lower()):
            applies = item.marker is None or item.marker.evaluate({"extra": extra})
            if applies and item.name not in seen:
                seen.add(item.name)
                groups.setdefault(extra, []).append(item)
    return groups


def _installed(package: str) -> str | None:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def _tool(command: str) -> str:
    """Return the version and location of a program."""
    path = shutil.which(command)
    if path is None:
        return "- not installed"
    try:
        # wgrib2 exits with code 8 although this works.
        done = subprocess.run(
            [path, "--version"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
            check=False,
        )
        version = re.search(r"v?\d+(\.\d+)+\S*", done.stdout)
    except (OSError, subprocess.TimeoutExpired):
        version = None
    return f"{version.group() if version else 'unknown version'} [{path}]"


def show_versions() -> None:
    """
    Print the versions of Herbie, Python and all packages Herbie can use.

    Please include the output when you report a problem.

    ```python
    import herbie
    herbie.show_versions()
    ```

    ```bash
    herbie show-versions
    ```
    """

    def heading(title: str) -> None:
        print(f"\n---- {title} ".ljust(66, "-"))

    def line(name: str, value: str) -> None:
        print(f"{name:20} {value}")

    line("HERBIE VERSION", herbie.__version__)
    line("PYTHON VERSION", sys.version.replace("\n", " "))
    line("OPERATING SYSTEM", platform.platform())

    try:
        groups = _dependencies()
    except importlib.metadata.PackageNotFoundError:
        groups = {}
        print(
            "\nHerbie is not installed as a package, so its dependencies are unknown."
        )

    for extra, required in groups.items():
        if not extra:
            heading("CORE DEPENDENCIES")
        else:
            about = _ABOUT_EXTRAS.get(extra)
            heading(f"OPTIONAL [{extra}]" + (f": {about}" if about else ""))
        incomplete = False
        for item in required:
            version = _installed(item.name)
            if version is None:
                line(item.name, "- not installed")
                incomplete = True
            elif not item.specifier.contains(version, prereleases=True):
                line(item.name, f"{version} (needs {item.specifier})")
                incomplete = True
            else:
                line(item.name, version)
        if incomplete:
            name = f"herbie-data[{extra}]" if extra else "herbie-data"
            print(f"  To install: pip install '{name}'")

    heading("NOTEBOOKS")
    for name in _NOTEBOOKS:
        line(name, _installed(name) or "- not installed")

    heading("OTHER SOFTWARE")
    for command in ("curl", "wgrib2"):
        line(command, _tool(command))
    print()


if __name__ == "__main__":
    show_versions()
