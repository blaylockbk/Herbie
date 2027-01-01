"""
Names of cities and towns on maps.

The names are from GeoNames (https://www.geonames.org), which has the license CC BY 4.0,
so mention it if you publish a map with them. Herbie downloads the list when it is used
for the first time, about 14 MB, and keeps a smaller copy.

How many names are on a map depends on its size, and on how much of the Earth it shows.
This is the same method as in the VS Code extension, in ``vscode/python/cities.py`` and
``vscode/python/maps.py``.
"""

from __future__ import annotations

import functools
import io
import zipfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cartopy.crs as ccrs
import requests
from matplotlib.artist import Artist
from matplotlib.font_manager import FontProperties
from matplotlib.text import Annotation

if TYPE_CHECKING:
    import polars as pl

URL = "https://download.geonames.org/export/dump/"
# The columns that are used, and where they are in the file of the cities.
COLUMNS = {
    "name": 1,
    "ascii": 2,
    "lat": 4,
    "lon": 5,
    "kind": 7,
    "code": 8,
    "region": 10,
    "population": 14,
}
# Parts of other cities, and places that nobody lives in any more.
NOT_ON_MAPS = ["PPLX", "PPLL", "PPLH", "PPLQ", "PPLW", "PPLCH"]

# Smaller places than this are only on maps that are narrower, in kilometers.
LEAST = [(9000, 2_000_000), (4000, 300_000), (2000, 60_000), (900, 15_000), (400, 4000)]
# Points around each name, for each density.
SPACE = {1: 26, 2: 14, 3: 7, 4: 3, 5: 1}
MOST = 400


def parse(cities: bytes, countries: bytes) -> pl.DataFrame:
    """Return the places in two files of GeoNames, the largest first."""
    import polars as pl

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

    # In the United States, people write the letters of the state.
    where = pl.when(pl.col("code") == "US").then("region").otherwise("country")
    return (
        read(cities, COLUMNS)
        .filter(~pl.col("kind").is_in(NOT_ON_MAPS))
        .join(read(countries, {"code": 0, "country": 4}), on="code", how="left")
        .with_columns(
            pl.col("lat", "lon").cast(pl.Float64),
            pl.col("population").cast(pl.Int64, strict=False).fill_null(0),
            pl.col("country").fill_null(""),
        )
        .with_columns(label=pl.concat_str("name", pl.lit(", "), where))
        .select("name", "ascii", "label", "country", "code", "lon", "lat", "population")
        .sort("population", descending=True, maintain_order=True)
    )


@functools.cache
def table() -> pl.DataFrame:
    """Return all places, the largest first. They are downloaded the first time."""
    import polars as pl
    import pooch

    file = Path(pooch.os_cache("herbie-data")) / "cities.parquet"
    if not file.is_file():

        def get(name: str) -> bytes:
            answer = requests.get(URL + name, timeout=60)
            answer.raise_for_status()
            return answer.content

        packed = zipfile.ZipFile(io.BytesIO(get("cities500.zip")))
        found = parse(packed.read("cities500.txt"), get("countryInfo.txt"))
        file.parent.mkdir(parents=True, exist_ok=True)
        part = file.with_suffix(".part")
        found.write_parquet(part)
        part.replace(file)
    return pl.read_parquet(file)


def find(city: str) -> tuple[float, float]:
    """Return the longitude and latitude of the largest city with this name."""
    import polars as pl

    def plain(text: pl.Expr) -> pl.Expr:
        """Leave out accents and capitals."""
        letters = text.str.normalize("NFKD").str.replace_all(r"\p{M}", "")
        return letters.str.to_lowercase()

    names = plain(pl.col("name", "ascii", "label"))
    found = table().filter(pl.any_horizontal(names == plain(pl.lit(city.strip()))))
    if found.is_empty():
        raise ValueError(
            f"Sorry, the city {city!r} was not found. Write it as in 'Portland', "
            "'Portland, ME', or 'Paris, France'."
        )
    lon, lat = found.select("lon", "lat").row(0)
    return lon, lat


def on_map(places: pl.DataFrame, crs: ccrs.Projection) -> pl.DataFrame:
    """Add x and y, in the units of a map. Places that are not on it are left out."""
    import polars as pl

    try:
        import geopolars as geo
    except ImportError as error:
        raise ImportError(
            "Names of cities need GeoPolars. Install it with: "
            "pip install 'herbie-data[plot]'"
        ) from error

    point = geo.point("lon", "lat", crs="EPSG:4326")
    try:
        found = places.with_columns(point=geo.to_crs(point, crs.to_wkt()))
        found = found.with_columns(x=geo.x("point"), y=geo.y("point")).drop("point")
    except pl.exceptions.ComputeError:
        # GeoPolars cannot leave out single places, such as those on the other side
        # of the Earth in the projections Orthographic and Geostationary.
        lon, lat = places["lon"].to_numpy(), places["lat"].to_numpy()
        points = crs.transform_points(ccrs.PlateCarree(), lon, lat)
        found = places.with_columns(x=points[:, 0], y=points[:, 1])
    return found.filter(pl.col("x").is_finite(), pl.col("y").is_finite())


def least(across: float, density: int) -> float:
    """Return how many people a place needs on a map with this width, in kilometers."""
    people = next((people for wide, people in LEAST if across > wide), 0)
    return people * 4 ** (3 - density)


def choose(
    places: Iterable[tuple[str, float, float]],
    width: float,
    height: float,
    *,
    density: int,
    fontsize: float,
) -> list[int]:
    """
    Return which names have enough space. Those that come first are preferred.

    Each place is a name with x and y, in points from the lower left of the map.
    """
    space, size = SPACE[density], fontsize / 7.5
    taken: list[tuple[float, float, float, float]] = []
    chosen: list[int] = []
    for i, (name, x, y) in enumerate(places):
        right = x + 7 + 4.4 * size * len(name)
        half = 5 * size
        if x < 3 or right > width or not half < y < height - half:
            continue
        box = (x - 3, right, y - half, y + half)
        if any(
            box[0] < b + space
            and box[1] > a - space
            and box[2] < d + space
            and box[3] > c - space
            for a, b, c, d in taken
        ):
            continue
        taken.append(box)
        chosen.append(i)
        if len(chosen) == MOST:
            break
    return chosen


class Places(Artist):
    """
    Cities on a map.

    They are chosen when the map is drawn, so they always fit its extent and size.
    """

    def __init__(
        self,
        ax: Any,
        places: pl.DataFrame,
        *,
        density: int,
        min_population: int | None,
        dots: Any,
        text: Mapping[str, Any] | None,
    ) -> None:
        super().__init__()
        self.places = on_map(places, ax.projection)
        self.density = density
        self.min_population = min_population
        self.dots = dots
        self.text = text
        self.shown: list[str] = []
        """The names that were written when the map was drawn."""
        self.set_in_layout(False)

    def visible(self) -> pl.DataFrame:
        """Return the cities that are on the map now."""
        import polars as pl

        ax: Any = self.axes
        (x0, x1), (y0, y1) = sorted(ax.get_xlim()), sorted(ax.get_ylim())
        fewest = self.min_population
        if fewest is None:
            degrees = isinstance(ax.projection, (ccrs.PlateCarree, ccrs.RotatedPole))
            fewest = least((x1 - x0) * (111.2 if degrees else 0.001), self.density)
        found = self.places.filter(
            pl.col("x").is_between(x0, x1),
            pl.col("y").is_between(y0, y1),
            pl.col("population") >= fewest,
        )
        size = (self.text or {}).get("fontsize", 7.5)
        # In points, as the size of a font is.
        scale = 72 / ax.get_figure(root=True).dpi
        corner = ax.get_window_extent()
        xy = ax.transData.transform(found.select("x", "y").to_numpy().reshape(-1, 2))
        xy = (xy - [corner.x0, corner.y0]) * scale
        chosen = choose(
            zip(found["name"], *xy.T.tolist(), strict=True),
            corner.width * scale,
            corner.height * scale,
            density=self.density,
            fontsize=FontProperties(size=size).get_size_in_points(),
        )
        return found[chosen]

    def draw(self, renderer: Any) -> None:
        """Draw the cities that fit."""
        ax: Any = self.axes
        if not self.get_visible():
            return
        found = self.visible()
        self.shown = found["name"].to_list()
        if self.dots is not None:
            self.dots.set_offsets(found.select("x", "y").to_numpy().reshape(-1, 2))
        if self.text is not None:
            data = ax.transData
            for name, x, y in found.select("name", "x", "y").iter_rows():
                label = Annotation(
                    name,
                    (x, y),
                    (4, 0),
                    xycoords=data,
                    textcoords="offset points",
                    **self.text,
                )
                label.set_figure(ax.get_figure(root=False))
                label.axes = ax
                label.draw(renderer)
        self.stale = False
