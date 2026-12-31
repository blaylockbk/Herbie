"""Test python/cities.py without the network."""

import re
import sys
from pathlib import Path

import cartopy.crs as ccrs
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import cities
import maps

PLACES = [
    # Name, plain name, other names, lat, lon, kind, country, region, people
    ("Portland", "Portland", "PDX", 45.52, -122.68, "PPLA2", "US", "OR", 652503),
    ("Portland", "Portland", "", 43.66, -70.26, "PPLA2", "US", "ME", 66881),
    ("South Portland", "South Portland", "", 43.64, -70.24, "PPL", "US", "ME", 25556),
    ("Munich", "Munich", "Muenchen,München", 48.14, 11.58, "PPLA", "DE", "02", 1505005),
    ("Münchenstein", "Munchenstein", "", 47.52, 7.62, "PPL", "CH", "BL", 11644),
    ("Saint George", "Saint George", "", 37.10, -113.58, "PPL", "US", "UT", 72897),
    ("Suva", "Suva", "", -18.14, 178.44, "PPLC", "FJ", "01", 77366),
    ("Old Town", "Old Town", "", 45.0, -122.0, "PPLQ", "US", "OR", 900),
    ("Downtown", "Downtown", "", 45.5, -122.6, "PPLX", "US", "OR", 90000),
]


@pytest.fixture(scope="module")
def places():
    """Return a small list of cities, read from files like those of GeoNames."""
    rows = []
    for i, (name, plain, other, lat, lon, kind, code, region, people) in enumerate(
        PLACES
    ):
        row = [str(i), name, plain, other, str(lat), str(lon), "P", kind, code]
        rows.append("\t".join([*row, "", region, "", "", "", str(people), *[""] * 4]))
    regions = "US.OR\tOregon\tOregon\t1\nUS.ME\tMaine\tMaine\t2\nUS.UT\tUtah\tUtah\t3\n"
    names = {
        "US": "United States",
        "DE": "Germany",
        "CH": "Switzerland",
        "FJ": "Fiji",
    }
    countries = "#ISO\tISO3\n" + "\n".join(
        f"{code}\tX\t1\tX\t{name}\t" for code, name in names.items()
    )
    return cities.parse("\n".join(rows).encode(), regions.encode(), countries.encode())


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("portland", "Portland, OR"),
        ("Portland, ME", "Portland, ME"),
        ("portland maine", "Portland, ME"),
        ("south port", "South Portland, ME"),
        ("munich", "Munich, Germany"),
        ("München", "Munich, Germany"),
        ("munchenst", "Münchenstein, Switzerland"),
        ("st. george", "Saint George, UT"),
        ("pdx", "Portland, OR"),
    ],
)
def test_search(places, text, label):
    """The first place found is the one that people mean."""
    assert cities.search(text, places)[0]["label"] == label


def test_search_finds_nothing(places):
    """Places that are gone, other words and signs find nothing."""
    for text in ("old town", "zzz", "  ", "(*", "portland texas"):
        assert cities.search(text, places) == []


def test_places_on_a_map(places):
    """Only cities in the area are there, the largest first, and no parts of cities."""
    crs = ccrs.LambertConformal(-97.5, 38.5)
    box = (-2.7e6, 2.7e6, -1.6e6, 1.6e6)
    found = cities.on_map(crs, box, places)
    names = ["Portland", "Saint George", "Portland", "South Portland"]
    assert found["name"].to_list() == names
    x, y = crs.transform_point(-122.68, 45.52, maps.PLATE)
    assert found.row(0)[1:3] == pytest.approx((x, y))


@pytest.mark.parametrize("box", [(-180, 180, -90, 90), (0, 360, -90, 90)])
def test_places_on_a_map_of_the_world(places, box):
    """Longitudes fit maps that begin at Greenwich or at the date line."""
    found = cities.on_map(maps.PLATE, box, places)
    assert len(found) == 7
    assert found["x"].is_between(box[0], box[1]).all()


def test_places_across_the_date_line(places):
    """A map around Fiji has both sides of the date line."""
    crs = ccrs.PlateCarree(central_longitude=180)
    found = cities.on_map(crs, (-10, 10, -25, -10), places)
    assert found["name"].to_list() == ["Suva"]


def test_fewer_people_close_up():
    """Smaller cities show up closer, and with more density."""
    wide = [cities.least(across, 3) for across in (20_000, 5000, 1000, 300)]
    assert wide == sorted(wide, reverse=True)
    assert wide[-1] == 0
    assert cities.least(5000, 5) < cities.least(5000, 3) < cities.least(5000, 1)


def test_page_has_the_same_limits():
    """The interactive map and the figures leave out the same cities."""
    page = (Path(__file__).parents[1] / "media" / "map.js").read_text("utf-8")
    line = re.search(r"LEAST_PEOPLE = \[(.*)\];", page)[1]
    pairs = re.findall(r"\[([\d.e]+), ([\d.e]+)\]", line)
    assert [(float(a), float(b)) for a, b in pairs] == cities.LEAST
