"""
Best tracks of tropical cyclones from IBTrACS.

The file of NOAA with all storms has about 145 MB. A lazy scan with Polars would
still download all of it, because CSV has no index. But the storms are in the order in
which they began, and the server can send a part of the file. So a search finds
where a year is, and only that part is downloaded: about 3 MB.
"""

from __future__ import annotations

import functools
import io
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

from herbie.v2 import _http

URL = (
    "https://www.ncei.noaa.gov/data/"
    "international-best-track-archive-for-climate-stewardship-ibtracs/v04r01/"
    "access/csv/ibtracs.since1980.list.v04r01.csv"
)
#: The oldest archives of model data begin in this year.
FIRST_YEAR = 2014
#: More than the longest line of the file, which has about 600 characters.
LINE = 4096
#: How many places are looked at in each round of the search.
PLACES = 7

BASINS = {
    "NA": "North Atlantic",
    "SA": "South Atlantic",
    "EP": "Eastern Pacific",
    "WP": "Western Pacific",
    "SP": "South Pacific",
    "NI": "North Indian",
    "SI": "South Indian",
}
#: Names and colors of the numbers in the column USA_SSHS.
CATEGORIES = {
    -5: ("Unknown strength", "#b8b8b8"),
    -4: ("Post-tropical", "#b8b8b8"),
    -3: ("Disturbance", "#b8b8b8"),
    -2: ("Subtropical", "#9fd3c7"),
    -1: ("Tropical depression", "#5ebaff"),
    0: ("Tropical storm", "#00e0da"),
    1: ("Category 1", "#ffffcc"),
    2: ("Category 2", "#ffe775"),
    3: ("Category 3", "#ffc140"),
    4: ("Category 4", "#ff8f20"),
    5: ("Category 5", "#ff6060"),
}

#: Answers with some bytes of the file, from the first to the last one.
Read = Callable[[int, int], bytes]


def read_part(first: int, last: int) -> bytes:
    """Download a part of the file, and never all of it."""
    with _http.open_url(URL, byte_range=(first, last)) as response:
        if response.status_code == 416:
            return b""  # After the end.
        if response.status_code != 206:
            raise ValueError(
                "The archive of best tracks did not send a part of its file "
                f"(HTTP {response.status_code}). Try again later."
            )
        return response.content


def file_size() -> int:
    """Return the size of the file in bytes."""
    found = _http.check(URL)
    if not found.size:
        raise ValueError(
            "The archive of best tracks did not answer. Try again later. "
            f"{found.detail}".strip()
        )
    return found.size


def year_at(read: Read, place: int) -> int:
    """Return the year of the first line that begins after a place in the file."""
    _, _, rest = read(place, place + LINE - 1).partition(b"\n")
    if not rest:
        return 9999  # That was the last line.
    return int(rest[:4]) if rest[:4].isdigit() else 0


def bounds(read: Read, size: int, year: int) -> tuple[int, int]:
    """Return a place before the lines of a year and one after them."""

    def search(wanted: int) -> tuple[int, int]:
        low, high = 0, size
        with ThreadPoolExecutor(PLACES) as pool:
            while high - low > 16 * LINE:
                step = (high - low) / (PLACES + 1)
                places = [int(low + step * (i + 1)) for i in range(PLACES)]
                for place, found in zip(
                    places, pool.map(lambda at: year_at(read, at), places), strict=True
                ):
                    if found < wanted:
                        low = place
                    else:
                        high = place
                        break
        return low, high

    with ThreadPoolExecutor(2) as pool:
        before, after = pool.map(search, (year, year + 1))
    return before[0], min(size, after[1] + LINE)


def parse(head: bytes, part: bytes, year: int) -> pl.DataFrame:
    """Read the lines of one year, and keep the columns that are needed."""
    names = head.split(b"\n", 1)[0].decode().strip().split(",")
    mark = str(year).encode()
    lines = [line for line in part.split(b"\n")[1:] if line.startswith(mark)]
    # The last line can be cut off, but then it is of another year or complete.
    if not lines:
        return _tidy(pl.DataFrame(schema=dict.fromkeys(names, pl.String)))
    return _tidy(
        pl.read_csv(
            io.BytesIO(b"\n".join(lines)),
            has_header=False,
            new_columns=names,
            infer_schema=False,
            truncate_ragged_lines=True,
        )
    )


def _tidy(raw: pl.DataFrame) -> pl.DataFrame:
    """Give the columns short names and types."""
    raw = raw.with_columns(pl.all().str.strip_chars().replace("", None))
    number = functools.partial(pl.Expr.cast, dtype=pl.Float64, strict=False)
    return raw.filter(
        # A spur is a second center that joins the storm or leaves it.
        ~pl.col("TRACK_TYPE").fill_null("").str.contains("spur")
    ).select(
        id="SID",
        name=pl.col("NAME").fill_null("UNNAMED"),
        basin=pl.col("BASIN").first().over("SID"),
        # Such as AL092017, for the models of single storms.
        atcf=pl.col("USA_ATCF_ID").drop_nulls().first().over("SID"),
        time=pl.col("ISO_TIME").str.to_datetime("%Y-%m-%d %H:%M:%S"),
        lat=number(pl.col("LAT")),
        lon=number(pl.col("LON")),
        # The agencies average the wind over different times, so only one of them.
        wind=number(pl.col("USA_WIND")),
        pressure=number(pl.col("USA_PRES")).fill_null(number(pl.col("WMO_PRES"))),
        category=pl.col("USA_SSHS").cast(pl.Int8, strict=False).fill_null(-5),
        provisional=pl.col("TRACK_TYPE").fill_null("").str.contains("PROVISIONAL"),
    )


# ---------------------------------------------------------------------------
# The copy on this computer
# ---------------------------------------------------------------------------


def folder() -> Path:
    """Return the folder for the years that were downloaded."""
    import pooch

    return Path(pooch.os_cache("herbie-data-vscode")) / "best-tracks"


def _is_fresh(path: Path, year: int) -> bool:
    """Tell whether a copy is new enough. Recent storms are still corrected."""
    if not path.is_file():
        return False
    days = 1 if year >= datetime.now(UTC).year - 1 else 90
    return time.time() - path.stat().st_mtime < days * 86400


def years() -> dict[str, list[int]]:
    """Return the years to choose from, and those that are here already."""
    every = list(range(datetime.now(UTC).year, FIRST_YEAR - 1, -1))
    return {
        "years": every,
        "stored": [year for year in every if (folder() / f"{year}.parquet").is_file()],
    }


def of_year(year: int) -> pl.DataFrame:
    """Return the tracks of the storms that began in a year."""
    if not FIRST_YEAR <= year <= datetime.now(UTC).year:
        raise ValueError(f"There are no best tracks for {year} here.")
    path = folder() / f"{year}.parquet"
    if not _is_fresh(path, year):
        try:
            low, high = bounds(read_part, file_size(), year)
            found = parse(read_part(0, 2 * LINE), read_part(low, high - 1), year)
        except Exception:
            if path.is_file():
                return pl.read_parquet(path)  # Better an older one than none.
            raise
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_suffix(".part")
        found.write_parquet(part)
        part.replace(path)
    return pl.read_parquet(path)


# ---------------------------------------------------------------------------
# Answers for the page
# ---------------------------------------------------------------------------


def pretty_name(name: str) -> str:
    """Write BULBUL:MATMO as Bulbul / Matmo."""
    return " / ".join(part.strip().title() for part in name.split(":"))


def file_code(atcf: str | None, basin: str, lon: float) -> str:
    """Return the number in the files of hurricane models: AL092017 is 09l."""
    if not atcf or len(atcf) != 8 or not atcf[2:].isdigit():
        return ""
    south = "s" if basin == "SI" else "p"
    north = "a" if lon < 77 else "b"  # The Arabian Sea and the Bay of Bengal.
    letters = {"AL": "l", "EP": "e", "CP": "c", "WP": "w", "SH": south, "IO": north}
    letter = letters.get(atcf[:2])
    return atcf[2:4] + letter if letter else ""


def table(tracks: pl.DataFrame) -> list[dict[str, Any]]:
    """Return one line for each storm, the newest first."""
    storms = (
        tracks.group_by("id")
        .agg(
            pl.col("name", "basin", "atcf").last(),
            pl.col("lon").first(),
            first=pl.col("time").min().dt.to_string("%Y-%m-%d"),
            last=pl.col("time").max().dt.to_string("%Y-%m-%d"),
            began=pl.col("time").min(),
            wind=pl.col("wind").max(),
            pressure=pl.col("pressure").min(),
            category=pl.col("category").max(),
            provisional=pl.col("provisional").any(),
        )
        .sort("began", "id", descending=True)
        .drop("began")
    )
    return [
        storm
        | {
            "name": pretty_name(storm["name"]),
            "basin": BASINS.get(storm["basin"], storm["basin"]),
            "code": file_code(storm["atcf"], storm["basin"], storm["lon"]),
            "strength": CATEGORIES[storm["category"]][0],
            "color": CATEGORIES[storm["category"]][1],
        }
        for storm in storms.to_dicts()
    ]


def track(tracks: pl.DataFrame, storm: str) -> list[dict[str, Any]]:
    """Return the places of one storm in the order of time."""
    points = tracks.filter(pl.col("id") == storm).sort("time")
    if points.is_empty():
        raise ValueError("That storm is not in the best tracks any more.")
    return [
        point
        | {
            "strength": CATEGORIES[point["category"]][0],
            "color": CATEGORIES[point["category"]][1],
        }
        for point in points.select(
            pl.col("time").dt.to_string("%Y-%m-%d %H:%M"),
            *("lat", "lon", "wind", "pressure", "category", "provisional"),
        ).to_dicts()
    ]


def place_at(points: list[dict[str, Any]], when: datetime) -> dict[str, Any] | None:
    """Return where a storm was at a time, between two points of its track."""
    times = [datetime.strptime(point["time"], "%Y-%m-%d %H:%M") for point in points]
    for i, moment in enumerate(times):
        if moment == when:
            return points[i]
        if i and times[i - 1] < when < moment:
            a, b = points[i - 1], points[i]
            part = (when - times[i - 1]) / (moment - times[i - 1])
            # The short way around, also across the date line.
            east = (b["lon"] - a["lon"] + 180) % 360 - 180
            return a | {
                "lat": a["lat"] + part * (b["lat"] - a["lat"]),
                "lon": a["lon"] + part * east,
            }
    return None
