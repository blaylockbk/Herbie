"""
Names of cities from GeoNames, to search for places and to write on maps.

The list has about 230,000 cities and towns with 500 people or more. It is downloaded
when somebody searches or asks for names on a map, about 14 MB, and kept as a much
smaller file.
"""

from __future__ import annotations

import functools
import io
import threading
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

import polars as pl

from herbie.v2 import _http

URL = "https://download.geonames.org/export/dump/"
#: The columns that are used, and where they are in the file of the cities.
COLUMNS = {
    "name": 1,
    "ascii": 2,
    "others": 3,
    "lat": 4,
    "lon": 5,
    "kind": 7,
    "code": 8,
    "region": 10,
    "population": 14,
}
#: Parts of cities, and places that nobody lives in any more.
NOT_ON_MAPS = ["PPLX", "PPLL"]
GONE = ["PPLH", "PPLQ", "PPLW", "PPLCH"]
#: How many places a search returns.
MOST_FOUND = 12
#: A map has this many tiles in each direction, each with its largest places.
TILES = 64
PER_TILE = 8

SHORTER = {"saint": "st", "sainte": "ste", "fort": "ft", "mount": "mt"}

_loading = threading.Lock()


def plain(text: str) -> str:
    """Return the words of a text without accents, for comparing."""
    letters = unicodedata.normalize("NFKD", text.lower())
    kept = "".join(
        c if c.isalnum() else "" if unicodedata.combining(c) or c in "'’" else " "
        for c in letters
    )
    return " ".join(SHORTER.get(word, word) for word in kept.split())


def parse(cities: bytes, regions: bytes, countries: bytes) -> pl.DataFrame:
    """Join the three files of GeoNames, and keep what is needed."""

    def read(data: bytes, columns: dict[str, int]) -> pl.DataFrame:
        table = pl.read_csv(
            io.BytesIO(data),
            separator="\t",
            has_header=False,
            quote_char=None,
            infer_schema=False,
            comment_prefix="#",
            truncate_ragged_lines=True,
        )
        return table.select(
            pl.col(table.columns[i]).fill_null("").alias(name)
            for name, i in columns.items()
        )

    found = (
        read(cities, COLUMNS)
        .filter(~pl.col("kind").is_in(GONE))
        .with_columns(key=pl.col("code") + "." + pl.col("region"))
        .join(read(regions, {"key": 0, "state": 1}), on="key", how="left")
        .join(read(countries, {"code": 0, "country": 4}), on="code", how="left")
        .with_columns(
            pl.col("lat", "lon").cast(pl.Float64),
            pl.col("population").cast(pl.Int64, strict=False).fill_null(0),
            pl.col("state", "country").fill_null(""),
            on_maps=~pl.col("kind").is_in(NOT_ON_MAPS),
        )
    )
    # In the United States, people write the letters of the state.
    is_us = pl.col("code") == "US"
    after = pl.when(is_us).then("region").otherwise("country")
    label = pl.concat_str("name", pl.lit(", "), after)
    letters = pl.when(is_us).then("region").otherwise(pl.lit(""))
    where = pl.concat_str(
        "state", letters, "country", "code", separator=" ", ignore_nulls=True
    )
    slim = functools.partial(pl.Expr.map_elements, return_dtype=pl.String)
    places = found.select(where=where).unique()
    places = places.with_columns(where_words=slim(pl.col("where"), plain))
    return (
        found.with_columns(where=where, label=label)
        .join(places, on="where", how="left")
        .with_columns(
            words=slim(pl.col("ascii"), plain),
            # Names in other languages, each between commas.
            others="," + pl.col("others").str.to_lowercase() + ",",
        )
        .select(
            *("name", "label", "state", "country", "lat", "lon", "population"),
            *("on_maps", "words", "where_words", "others"),
        )
        .sort("population", descending=True, maintain_order=True)
    )


def path() -> Path:
    """Return the place of the copy on this computer."""
    import pooch

    return Path(pooch.os_cache("herbie-data-vscode")) / "cities.parquet"


@functools.cache
def _table() -> pl.DataFrame:
    file = path()
    if not file.is_file():
        packed = zipfile.ZipFile(io.BytesIO(_http.get_bytes(f"{URL}cities500.zip")))
        found = parse(
            packed.read("cities500.txt"),
            _http.get_bytes(f"{URL}admin1CodesASCII.txt"),
            _http.get_bytes(f"{URL}countryInfo.txt"),
        )
        file.parent.mkdir(parents=True, exist_ok=True)
        part = file.with_suffix(".part")
        found.write_parquet(part)
        part.replace(file)
    return pl.read_parquet(file)


def table() -> pl.DataFrame:
    """Return all places, the largest first. They are downloaded the first time."""
    # Not twice, if a map and a search ask at the same time.
    with _loading:
        return _table()


def search(text: str, places: pl.DataFrame | None = None) -> list[dict[str, Any]]:
    """Find places by name, such as "portland" or "portland, me"."""
    wanted = plain(text)
    if not wanted:
        return []
    places = table() if places is None else places
    # Every word must begin a word of the name or of where the place is, and the first
    # one belongs to the name.
    first, *rest = wanted.split()
    name = " " + pl.col("words")
    both = name + " " + pl.col("where_words")
    fits = name.str.contains(f" {first}", literal=True)
    for word in rest:
        fits &= both.str.contains(f" {word}", literal=True)
    found = places.filter(fits)
    # The name first as it was written, then the state that was written in full, such as
    # ME, then the largest place.
    full = pl.lit(True)
    for word in rest:
        full &= (both + " ").str.contains(f" {word} ", literal=True)
    named = pl.lit(wanted + " ").str.starts_with(pl.col("words") + " ")
    starts = pl.col("words").str.starts_with(first)
    found = found.sort(
        *(named & full, starts & full, starts, "on_maps", "population"),
        descending=True,
        maintain_order=True,
    ).head(MOST_FOUND)
    # Such as München, Москва or NYC. A larger place comes first.
    other = f",{text.strip().lower()},"
    more = places.filter(pl.col("others").str.contains(other, literal=True)).head(3)
    largest = found["population"][0] if len(found) else -1
    first_of_all = more.filter(pl.col("population") > largest)
    found = pl.concat([first_of_all, found, more])
    found = found.unique(maintain_order=True).head(MOST_FOUND)
    return found.select(
        *("name", "label", "state", "country", "lat", "lon", "population")
    ).to_dicts()


def on_map(crs: Any, box: Any, places: pl.DataFrame | None = None) -> pl.DataFrame:
    """Return the largest places in every part of a map, with x and y on it."""
    import maps

    places = table() if places is None else places
    west, east, south, north = maps.around(crs, box)
    near = pl.col("on_maps") & pl.col("lat").is_between(south, north)
    if west <= east:
        lon = pl.col("lon")
        # The area can go across the date line.
        near &= lon.is_between(west, east) | (lon + 360).is_between(west, east)
        near |= pl.col("on_maps") & (lon - 360).is_between(west, east)
    found = places.filter(near)
    x, y = maps.track_on(crs, box, found["lon"].to_numpy(), found["lat"].to_numpy())
    x0, x1, y0, y1 = box
    tile = [
        ((pl.col(name) - low) / (high - low) * TILES).floor().cast(pl.Int32)
        for name, low, high in (("x", x0, x1), ("y", y0, y1))
    ]
    return (
        found.with_columns(x=x, y=y)
        .filter(pl.col("x").is_between(x0, x1), pl.col("y").is_between(y0, y1))
        .with_columns(rank=pl.col("population").cum_count().over(*tile))
        .filter(pl.col("rank") <= PER_TILE)
        .select("name", "x", "y", "population")
    )


#: Fewer people than this are only shown if the map is narrower, in kilometers.
LEAST = [(9000, 2_000_000), (4000, 300_000), (2000, 60_000), (900, 15_000), (400, 4000)]


def least(across: float, density: int) -> float:
    """
    Return how many people a place must have to be written on a map.

    `leastPeople` in media/map.js does the same for the interactive map.
    """
    people = next((people for wide, people in LEAST if across > wide), 0)
    return people * 4 ** (3 - density)
