"""Test python/storms.py without the network."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import storms

NAMES = (
    "SID,NAME,BASIN,USA_ATCF_ID,ISO_TIME,LAT,LON,USA_WIND,USA_PRES,WMO_PRES,"
    "USA_SSHS,TRACK_TYPE"
)


def lines(year, count=30, points=20):
    """Return some storms of a year, padded to the length of real lines."""
    for storm in range(count):
        for hour in range(points):
            time = f"{year}-08-{1 + hour // 8:02}  {hour % 8 * 3:02}:00:00".replace(
                "  ", " "
            )
            yield (
                f"{year}{200 + storm}N14314,STORM{storm},NA,AL{storm + 1:02}{year},{time},"
                f"{10 + hour / 10},{-50 - hour / 10},{30 + hour}, ,1000,"
                f"{0 if hour < 10 else 1},main" + " " * 200
            )


@pytest.fixture
def archive():
    """Return the content of a file with many years, and what was read of it."""
    rows = [NAMES, "Year, , , , , , , , , , ,"]
    for year in range(2005, 2027):
        rows += lines(year)
    data, asked = "\n".join(rows).encode() + b"\n", []

    def read(first, last):
        asked.append(last - first + 1)
        return data[first : last + 1]

    return data, read, asked


@pytest.mark.parametrize("year", [2014, 2017, 2026])
def test_only_one_year_is_read(archive, year):
    """The search finds every line of a year, and reads little of the others."""
    data, read, asked = archive
    low, high = storms.bounds(read, len(data), year)
    found = storms.parse(read(0, 2 * storms.LINE), read(low, high - 1), year)
    assert len(found) == 30 * 20
    assert found["time"].dt.year().unique().to_list() == [year]
    assert high - low < 600 * 280 + 40 * storms.LINE < len(data) / 10
    assert max(asked) == high - low


def test_year_without_storms(archive):
    """A year that has not had a storm is an empty table, and not an error."""
    data, read, _ = archive
    low, high = storms.bounds(read, len(data), 2027)
    found = storms.parse(read(0, 2 * storms.LINE), read(low, high - 1), 2027)
    assert storms.table(found) == []


def test_table_and_track(archive):
    """The table has the strongest values, and the track has every point."""
    data, _, _ = archive
    found = storms.parse(data[:8192], b"\n" + data, 2017)
    table = storms.table(found)
    assert len(table) == 30
    storm = next(one for one in table if one["name"] == "Storm8")
    assert storm["code"] == "09l"
    assert (storm["wind"], storm["strength"]) == (49, "Category 1")
    assert storm["pressure"] == 1000  # The other agency has it.
    assert (storm["first"], storm["last"]) == ("2017-08-01", "2017-08-03")
    points = storms.track(found, storm["id"])
    assert len(points) == 20
    assert points[0]["time"] == "2017-08-01 00:00"
    with pytest.raises(ValueError, match="not in the best tracks"):
        storms.track(found, "nothing")


def test_copy_is_used_again(archive, monkeypatch, tmp_path):
    """A year is downloaded once, and an old copy is better than an error."""
    data, read, asked = archive
    monkeypatch.setattr(storms, "folder", lambda: tmp_path)
    monkeypatch.setattr(storms, "read_part", read)
    monkeypatch.setattr(storms, "file_size", lambda: len(data))
    assert storms.years()["stored"] == []
    first = storms.of_year(2017)
    count = len(asked)
    assert storms.of_year(2017).equals(first)
    assert len(asked) == count
    assert storms.years()["stored"] == [2017]

    def fail():
        raise ValueError("offline")

    monkeypatch.setattr(storms, "_is_fresh", lambda path, year: False)
    monkeypatch.setattr(storms, "file_size", fail)
    assert storms.of_year(2017).equals(first)
    with pytest.raises(ValueError, match="offline"):
        storms.of_year(2018)


def test_whole_file_is_refused(monkeypatch):
    """A server that ignores the range would send 145 MB."""

    class Response:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

    monkeypatch.setattr(storms._http, "open_url", lambda url, byte_range: Response())
    with pytest.raises(ValueError, match="did not send a part"):
        storms.read_part(0, 10)


@pytest.mark.parametrize(
    ("atcf", "basin", "lon", "code"),
    [
        ("AL092017", "NA", -45, "09l"),
        ("EP052023", "EP", -100, "05e"),
        ("CP012015", "EP", -170, "01c"),
        ("WP102019", "WP", 150, "10w"),
        ("SH032020", "SI", 80, "03s"),
        ("SH032020", "SP", 170, "03p"),
        ("IO012020", "NI", 88, "01b"),
        ("IO022020", "NI", 65, "02a"),
        (None, "NA", -45, ""),
    ],
)
def test_code_in_file_names(atcf, basin, lon, code):
    """Hurricane models have the number of the storm in the names of their files."""
    assert storms.file_code(atcf, basin, lon) == code


def test_place_between_points():
    """A place between two points is found, also across the date line."""
    points = [
        {"time": "2023-08-12 00:00", "lat": 14.0, "lon": -179.0},
        {"time": "2023-08-12 06:00", "lat": 16.0, "lon": 179.0},
    ]
    assert storms.place_at(points, datetime(2023, 8, 12)) == points[0]
    there = storms.place_at(points, datetime(2023, 8, 12, 3))
    assert (there["lat"], there["lon"]) == (15, -180)
    assert storms.place_at(points, datetime(2023, 8, 13)) is None
