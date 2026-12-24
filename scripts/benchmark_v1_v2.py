"""
Compare the speed of the v1 and v2 API, and draw the charts of the docs.

    uv run python scripts/benchmark_v1_v2.py           # measure and draw
    uv run python scripts/benchmark_v1_v2.py --draw    # only draw again

Every measurement runs in a new Python process with an empty download folder.
v1 and v2 take turns, so a slow moment of the network affects both. Both get the
same files from the same server (AWS), and must return the same GRIB messages.

Results go to ``docs/_static/benchmarks/``: ``results.json`` and one SVG for
the light and one for the dark theme of each chart.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

OUT = Path(__file__).parents[1] / "docs" / "_static" / "benchmarks"

RUN = "2026-12-20 12:00"
DAY = [f"2026-12-20 {hour:02d}:00" for hour in range(24)]
T2M = ":TMP:2 m above ground:"
UPPER_AIR = r":(?:TMP|UGRD|VGRD):\d+ mb:"

IMPORTS = {
    "v1": "from herbie import Herbie",
    "v2": "from herbie.v2 import HRRR",
    # What v2 costs by itself: today, Python first runs herbie/__init__.py,
    # which loads all of v1.
    "v2 alone": (
        "import sys, types; p = types.ModuleType('herbie');"
        "p.__path__ = [{package!r}]; p.__version__ = '0'; sys.modules['herbie'] = p;"
        "from herbie.v2 import HRRR"
    ),
}
CASES = {
    "one field": "One field: 2 m temperature",
    "many fields": "117 fields: temperature and wind on all pressure levels",
    "whole file": "A whole file: HRRR surface fields",
    "a day": "A day: 2 m temperature of 24 runs",
    "index files": "The index files of 24 runs, as one table",
}
# Quick cases vary more from one time to the next, so they are repeated more.
REPEATS = {
    "one field": 9,
    "many fields": 3,
    "whole file": 3,
    "a day": 9,
    "index files": 9,
}


# ── What is measured ────────────────────────────────────────────────────────


def run_v1(case: str, folder: str) -> tuple[float, int, int]:
    """Do *case* with v1; return seconds, bytes and number of fields."""
    from herbie import FastHerbie, Herbie

    options = {"model": "hrrr", "priority": "aws", "save_dir": folder}
    start = time.perf_counter()
    if case == "one field":
        files = [Herbie(RUN, verbose=False, **options).download(T2M, verbose=False)]
    elif case == "many fields":
        H = Herbie(RUN, product="prs", verbose=False, **options)
        files = [H.download(UPPER_AIR, verbose=False)]
    elif case == "whole file":
        files = [Herbie(RUN, verbose=False, **options).download(verbose=False)]
    elif case == "a day":
        files = FastHerbie(DAY, fxx=[0], **options).download(T2M, verbose=False)
    else:
        table = FastHerbie(DAY, fxx=[0], **options).inventory()
        return time.perf_counter() - start, 0, len(table)
    seconds = time.perf_counter() - start
    return seconds, *measure(files)


def run_v2(case: str, folder: str) -> tuple[float, int, int]:
    """Do *case* with v2; return seconds, bytes and number of fields."""
    from herbie.v2 import HRRR, FastHerbie

    options = {"priority": "aws", "save_dir": folder, "verbose": False}
    start = time.perf_counter()
    if case == "one field":
        files = [HRRR(RUN, **options).download(T2M)]
    elif case == "many fields":
        files = [HRRR(RUN, product="prs", **options).download(UPPER_AIR)]
    elif case == "whole file":
        files = [HRRR(RUN, **options).download()]
    elif case == "a day":
        files = [FastHerbie(DAY, model=HRRR, **options).download(T2M, verbose=False)]
    else:
        table = FastHerbie(DAY, model=HRRR, **options).inventory(verbose=False)
        return time.perf_counter() - start, 0, table.height
    seconds = time.perf_counter() - start
    return seconds, *measure(files)


def measure(files: list[Path]) -> tuple[int, int]:
    """Return the total size and number of GRIB messages of *files*."""
    import eccodes

    fields = 0
    for file in files:
        with open(file, "rb") as f:
            fields += eccodes.codes_count_in_file(f)
    return sum(Path(file).stat().st_size for file in files), fields


# ── Measuring ───────────────────────────────────────────────────────────────


def python(*args: str) -> str:
    """Run a new Python process and return what it prints."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONWARNINGS": "ignore"}
    done = subprocess.run(
        [sys.executable, *args],
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        env=env,
    )
    if done.returncode:
        raise RuntimeError(done.stderr[-2000:])
    return done.stdout


def measure_imports(repeats: int) -> dict[str, list[float]]:
    """Time each import, without the start of Python itself."""
    package = str(Path(__file__).parents[1] / "src" / "herbie")
    timed = "import time; s = time.perf_counter(); {}; print(time.perf_counter() - s)"
    times: dict[str, list[float]] = {name: [] for name in IMPORTS}
    for repeat in range(repeats + 1):
        for name, code in IMPORTS.items():
            printed = python("-c", timed.format(code.format(package=package)))
            if repeat:  # The first round only fills the disk cache.
                times[name].append(float(printed.split()[-1]))
    return times


def measure_downloads(cases: list[str]) -> dict[str, dict]:
    """
    Time each case with both versions, taking turns.

    A pair does not count if one version got fewer fields than the other,
    because a download failed. How often that happens is kept as ``incomplete``.
    """
    results: dict[str, dict] = {
        case: {"v1": [], "v2": [], "incomplete": {"v1": 0, "v2": 0}} for case in cases
    }
    for turn in range(3 * max(REPEATS.values())):
        for case in cases:
            result = results[case]
            if len(result["v1"]) >= REPEATS[case]:
                continue
            took, fields, size = {}, {}, 0
            for version in ("v1", "v2") if turn % 2 else ("v2", "v1"):
                with tempfile.TemporaryDirectory() as folder:
                    out = python(__file__, "--one", version, case, folder)
                took[version], size, fields[version] = json.loads(out.splitlines()[-1])
                print(f"{case:12} {version} {took[version]:6.2f} s", fields[version])
            if fields["v1"] != fields["v2"]:
                result["incomplete"][min(fields, key=fields.get)] += 1
                continue
            for version, time_taken in took.items():
                result[version].append(time_taken)
            result |= {"fields": fields["v1"], "bytes": size}
    return results


# ── Drawing ─────────────────────────────────────────────────────────────────

THEMES = {
    "light": {
        "text": "#191919",
        "muted": "#666666",
        "axis": "#d9d9d9",
        "v1": "#f47230",
        "v2": "#257de0",
        "v2 alone": "#257de0",
    },
    "dark": {
        "text": "#efefef",
        "muted": "#9c9c9c",
        "axis": "#444444",
        "v1": "#e76624",
        "v2": "#338ced",
        "v2 alone": "#338ced",
    },
}
WIDTH, LEFT, RIGHT, BAR, GAP = 720, 92, 90, 18, 2


def bar_chart(
    title: str, groups: list[tuple[str, list[tuple[str, str, list[float]]]]], theme: str
) -> str:
    """
    Draw groups of horizontal bars, each group with its own scale from zero.

    A bar is ``(series, label, seconds)``: its length is the median, and the
    thin line across its end runs from the fastest to the slowest measurement.
    """
    color = THEMES[theme]
    font = "font-family='system-ui, -apple-system, Segoe UI, sans-serif'"
    parts: list[str] = []
    y = 40
    for heading, bars in groups:
        if heading:
            parts.append(
                f"<text x='0' y='{y}' font-size='14' font-weight='600' "
                f"fill='{color['text']}'>{heading}</text>"
            )
            y += 10
        top = y
        longest = max(max(times) for *_, times in bars)
        scale = (WIDTH - LEFT - RIGHT) / longest
        for series, label, times in bars:
            median = statistics.median(times)
            end, middle = LEFT + median * scale, y + BAR / 2
            low, high = LEFT + min(times) * scale, LEFT + max(times) * scale
            parts += [
                (
                    f"<text x='{LEFT - 10}' y='{middle + 4.5}' font-size='13' "
                    f"text-anchor='end' fill='{color['text']}'>{label}</text>"
                ),
                (
                    f"<path d='M{LEFT} {y}H{end - 4:.1f}q4 0 4 4v{BAR - 8}q0 4 -4 4"
                    f"H{LEFT}z' fill='{color[series]}'/>"
                ),
                (
                    f"<path d='M{low:.1f} {middle}H{high:.1f}' stroke='{color['text']}'"
                    " stroke-width='1.5'/>"
                ),
                (
                    f"<text x='{max(end, high) + 8:.1f}' y='{middle + 4.5}' "
                    f"font-size='13' fill='{color['text']}'>{seconds(median)}</text>"
                ),
            ]
            y += BAR + GAP
        parts.append(
            f"<path d='M{LEFT} {top - 2}V{y}' stroke='{color['axis']}' "
            "stroke-width='1'/>"
        )
        y += 32
    height = y - 14
    note = "Median time, shorter is better. Thin line: fastest to slowest."
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {WIDTH} {height}' "
        f"width='{WIDTH}' height='{height}' role='img' {font}>"
        f"<title>{title}</title>"
        f"<text x='0' y='12' font-size='12' fill='{color['muted']}'>{note}</text>"
        + "".join(parts)
        + "</svg>\n"
    )


def seconds(value: float) -> str:
    """Write a duration with two useful digits."""
    return f"{value:.0f} s" if value >= 10 else f"{value:.{1 if value >= 1 else 2}f} s"


def draw(results: dict) -> None:
    """Write the charts for both themes."""
    names = {"v1": "v1", "v2": "v2", "v2 alone": "v2 alone"}
    imports = [(k, names[k], v) for k, v in results["import"].items()]
    downloads = [
        (CASES[case], [("v1", "v1", times["v1"]), ("v2", "v2", times["v2"])])
        for case, times in results["downloads"].items()
    ]
    for theme in THEMES:
        for name, title, groups in (
            ("import", "Import time of Herbie v1 and v2", [("", imports)]),
            ("downloads", "Download time of Herbie v1 and v2", downloads),
        ):
            svg = bar_chart(title, groups, theme)
            (OUT / f"{name}-{theme}.svg").write_text(
                svg, encoding="utf-8", newline="\n"
            )


def main() -> None:
    """Measure, save and draw."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--draw", action="store_true", help="only draw the charts")
    parser.add_argument("--cases", nargs="*", default=[*CASES], help="of downloads")
    parser.add_argument("--one", nargs=3, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.one:
        version, case, folder = args.one
        print()
        print(json.dumps((run_v1 if version == "v1" else run_v2)(case, folder)))
        return

    OUT.mkdir(parents=True, exist_ok=True)
    file = OUT / "results.json"
    results = json.loads(file.read_text("utf-8")) if file.exists() else {}
    if not args.draw:
        results["measured"] = f"{datetime.now(UTC):%Y-%m-%d}"
        results["python"] = platform.python_version()
        results["system"] = platform.system()
        results["import"] = measure_imports(10)
        results.setdefault("downloads", {})
        results["downloads"] |= measure_downloads(args.cases)
        file.write_text(
            json.dumps(results, indent=1) + "\n", encoding="utf-8", newline="\n"
        )
    draw(results)


if __name__ == "__main__":
    main()
