"""Test the list of wildfires and their outlines, without the network."""

import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import maps
import server
import wildfires

from herbie.v2 import _http

DAY = 864e5
START = datetime(2024, 7, 24)
BEGAN = (START - datetime(1970, 1, 1)).total_seconds() * 1000


def answer(*rows, more=False):
    """Return an answer of the server."""
    features = [{"attributes": about, "geometry": place} for about, place in rows]
    return json.dumps({"features": features, "exceededTransferLimit": more})


def fire(**more):
    """Return a fire as the server has it."""
    return {
        "IncidentName": "GRASS CREEK ",
        "IncidentSize": 12.5,
        "POOState": "US-UT",
        "PercentContained": None,
        "FireDiscoveryDateTime": 1767225600000,
    } | more


@pytest.fixture
def web(monkeypatch):
    """Answer with a function, and keep the addresses."""
    monkeypatch.setattr(server, "_fires", server.Kept(8))
    monkeypatch.setattr(server, "_outlines", server.Kept(40))
    monkeypatch.setattr(server, "_lines", {})
    asked = []

    def use(reply):
        def get(url):
            parts = urlsplit(url)
            query = {key: value[0] for key, value in parse_qs(parts.query).items()}
            asked.append((parts.path.split("/")[-4], query))
            return reply(*asked[-1])

        monkeypatch.setattr(_http, "get_text", get)
        return asked

    return use


def test_active_fires(web):
    """Fires without a place are left out, and names are easy to read."""
    places = ({"x": -111.5, "y": 40.5}, None, {"x": "NaN", "y": "NaN"})
    asked = web(lambda layer, query: answer(*((fire(), place) for place in places)))
    (found,) = server.fires({})["fires"]
    assert found["name"] == "Grass Creek"
    assert (found["state"], found["lat"], found["lon"]) == ("UT", 40.5, -111.5)
    assert (found["began"], found["ended"]) == ("2026-01-01", "")
    assert asked[0][0] == "WFIGS_Incident_Locations_Current"
    web(lambda layer, query: '{"error": {}}')
    server._fires = server.Kept(8)
    with pytest.raises(ValueError, match="did not answer"):
        server.fires({})


def test_fires_of_a_year(web):
    """A year has several pages, and the end is the first date that is known."""
    place = {"x": -111.5, "y": 40.5}
    ended = fire(ContainmentDateTime=None, FireOutDateTime=1767225600000 + 3 * DAY)

    def reply(layer, query):
        first = query["resultOffset"] == "0"
        return answer((ended, place), more=first)

    asked = web(reply)
    known = server.fires({"year": 2020})
    assert [item["ended"] for item in known["fires"]] == ["2026-01-04"] * 2
    assert known["years"][-1] == 2014
    assert "2020-01-01" in asked[0][1]["where"]
    server.fires({"year": 2020})
    assert len(asked) == 2


def outline(number, day=None, began=0, name="Park", **more):
    """Return an outline from some days after the start."""
    at = wildfires.timedelta
    return wildfires.Outline(
        "daily",
        number,
        name,
        name,
        100.0 * number,
        None if day is None else START + at(days=day),
        None if began is None else START + at(days=began),
        **more,
    )


def chosen(outlines, day):
    """Return the numbers of the outlines for a day, and which are later ones."""
    found = wildfires.at_time(outlines, START + wildfires.timedelta(days=day))
    return {one.number: later for one, later in found}


def test_outline_of_a_time():
    """It is the last one before; a later one is only used if there is no other."""
    park = [outline(1, 1), outline(3, 3), outline(2, 2), outline(4)]
    assert chosen(park, 2.5) == {2: False}
    assert chosen(park, 0.5) == {1: True}
    assert chosen(park, -1) == {}, "before the fire began"
    assert chosen([outline(4)], 5) == {4: True}
    geomac = [outline(1, 1, began=None)]
    assert chosen(geomac, 0.5) == {}
    assert chosen(geomac, 2) == {1: False}


def test_old_fires_are_left_out():
    """A fire that ended long ago is not on the map."""
    ended = START + wildfires.timedelta(days=10)
    one = [outline(1, 1, ended=ended)]
    assert chosen(one, 20) == {1: False}
    assert chosen(one, 30) == {}
    assert chosen([outline(1, 1)], 40) == {1: False}
    assert chosen([outline(1, 1)], 50) == {}


def about(**more):
    """Return the numbers of an outline of the years since 2020."""
    return {
        "OBJECTID": 1,
        "poly_IncidentName": "PARK",
        "poly_FeatureCategory": "Wildfire Daily Fire Perimeter",
        "poly_CreateDate": BEGAN + DAY,
        "poly_DateCurrent": BEGAN + 2 * DAY,
        "poly_GISAcres": 1000.0,
        "poly_IRWINID": "{1}",
        "attr_FireDiscoveryDateTime": BEGAN,
    } | more


def test_dates_of_outlines():
    """Dates from moving the archive, and those of final outlines, are not used."""

    def day(**more):
        time = wildfires.wfigs("daily", about(**more)).time
        return time and (time - START).days

    assert day() == 2
    assert day(poly_DateCurrent=BEGAN + 300 * DAY) == 1
    assert day(poly_CreateDate=None, poly_DateCurrent=BEGAN + 900 * DAY) is None
    assert day(poly_FeatureCategory="Wildfire Final Fire Perimeter") is None
    assert day(poly_DateCurrent=None) is None


SQUARE = [[-112, 40], [-111.9, 40], [-111.9, 40.1], [-112, 40.1], [-112, 40]]


def test_outlines_on_a_map(web):
    """The line is asked for once, and the note says from when it is."""

    def reply(layer, query):
        if "objectIds" in query:
            return answer(({"OBJECTID": 1}, {"rings": [SQUARE]}))
        return answer((about(), None)) if "Daily" in layer else answer()

    asked = web(reply)
    p = {"run": "2024-07-26 00:00", "step": 12}
    p["around"] = {"lat": 40.05, "lon": -111.95}
    box = (246.0, 250.0, 39.0, 42.0)  # Longitudes from 0 to 360.
    for _ in range(2):
        (one,), note = server.fire_outlines(p, maps.PLATE, box)
    assert (one["name"], one["later"]) == ("Park", False)
    assert one["lines"][0][0].tolist() == [248, 40]
    assert note == "Park Fire: 1,000 acres, mapped 2024-07-26 00:00 UTC."
    assert len(asked) == 3
    found = maps.outline_lines([one], maps.PLATE)
    assert found["lines"][0]["points"][:2] == [248, 40]
    none, note = server.fire_outlines(p, maps.PLATE, (0.0, 20.0, 40.0, 50.0))
    assert none == []
    assert "United States" in note
    assert len(asked) == 3


def test_outlines_of_geomac(web):
    """The years until 2019 come from other layers, whose names differ."""
    row = {"objectid": 7, "incidentname": "CAMP", "state": "CA", "gisacres": 5.0}
    row |= {"perimeterdatetime": BEGAN}
    asked = web(lambda layer, query: answer((row, None)))
    region = (-122.0, 39.0, -121.0, 40.0)
    for year, name in ((2018, "Geomac"), (2019, "GeoMAC")):
        (one,) = wildfires.known(_http.get_text, year, region)
        assert (one.number, one.name, one.time) == (7, "Camp", START)
        assert asked[-1][0] == f"Historic_{name}_Perimeters_{year}"


def test_figure_with_outlines():
    """The figure says where the outlines are from, also if some are later ones."""
    values = np.ma.masked_invalid(np.random.default_rng(1).random((20, 20)))
    box = (-114.0, -110.0, 38.0, 42.0)
    one = maps.Layer(values.astype("float32"), box, maps.PLATE, "K")
    one, look = maps.prepare(one, {"variable": "TMP", "name": "Temperature"})
    fires = [{"name": "A", "later": True, "lines": [np.array(SQUARE, float)]}]
    assert maps.figure(one, look, "T", fires=fires, dpi=40)["image"]
    ax = maps.Figure().add_subplot()
    assert "dashed" in maps._draw_fires(ax, fires, box)
    assert maps._draw_fires(ax, fires, (0, 1, 0, 1)) == ""
