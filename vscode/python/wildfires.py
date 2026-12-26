"""
Wildfires in the United States: a list for each year, and their outlines over time.

All of it comes from the National Interagency Fire Center (NIFC). Until 2019, GeoMAC has
the outlines of a fire for many times. Since 2020 they are from WFIGS, which has daily
outlines since 2023, and mostly only the final ones before that.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import numpy as np

SERVER = "https://services3.arcgis.com/T4QMspbfLg3qTGWY/arcgis/rest/services"
FIRST = 2014
"""The first year with a complete list."""
LEAST = 100
"""Acres of the smallest fire in the list of a year."""
STATES = (-180.0, 17.0, -64.0, 72.0)
"""West, south, east and north of the United States."""

Get = Callable[[str], str]
Region = tuple[float, float, float, float]


def query(get: Get, layer: str, **more: Any) -> list[dict]:
    """Return what a layer of the server has, page by page."""
    found: list[dict] = []
    while True:
        asked = {"f": "json", "outSR": "4326", "resultOffset": len(found)} | more
        url = f"{SERVER}/{layer}/FeatureServer/0/query?{urlencode(asked)}"
        answer = json.loads(get(url))
        if "features" not in answer:
            raise ValueError("The archive of fires did not answer. Try again later.")
        found += answer["features"]
        if not answer.get("exceededTransferLimit") or not answer["features"]:
            return found


def name_of(text: str | None) -> str:
    """Write "GRASS CREEK" as "Grass Creek", but keep names such as "MP18"."""
    return " ".join(
        word if re.search(r"\d", word) else word.capitalize()
        for word in (text or "Unnamed").split()
    )


def _day(milliseconds: float | None) -> str:
    if not milliseconds:
        return ""
    return f"{_time(milliseconds):%Y-%m-%d}"


def _time(milliseconds: float) -> datetime:
    return datetime(1970, 1, 1) + timedelta(milliseconds=milliseconds)


def fires(get: Get, year: int | None) -> list[dict]:
    """List the fires that are not out, or those of a year, the largest first."""
    layer, where = "WFIGS_Incident_Locations_Current", "FireOutDateTime IS NULL"
    if year:
        layer = "WFIGS_Incident_Locations"
        where = f"IncidentSize >= {LEAST} AND {_within('FireDiscoveryDateTime', year)}"
    rows = query(
        get,
        layer,
        where=f"IncidentTypeCategory='WF' AND {where}",
        outFields="IncidentName,IncidentSize,PercentContained,POOState,"
        "FireDiscoveryDateTime,ContainmentDateTime,FireOutDateTime",
        # With a second one, no fire is on two pages.
        orderByFields="IncidentSize DESC,OBJECTID",
    )
    found = []
    for item in rows:
        about, place = item["attributes"], item.get("geometry") or {}
        if not isinstance(place.get("x"), (int, float)):
            continue
        ends = [about.get("ContainmentDateTime"), about.get("FireOutDateTime")]
        found.append(
            {
                "name": name_of(about["IncidentName"]),
                "state": (about["POOState"] or "").removeprefix("US-"),
                "acres": about["IncidentSize"],
                "contained": about["PercentContained"],
                "began": _day(about["FireDiscoveryDateTime"]),
                "ended": _day(min((end for end in ends if end), default=None)),
                "lat": round(place["y"], 4),
                "lon": round(place["x"], 4),
            }
        )
    return found


def _within(column: str, year: int) -> str:
    return f"{column} >= DATE '{year}-01-01' AND {column} < DATE '{year + 1}-01-01'"


# ---------------------------------------------------------------------------
# Outlines
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Outline:
    """One outline of a fire; its line is asked for later."""

    layer: str
    number: int
    fire: str
    name: str
    acres: float | None
    time: datetime | None
    """When it was mapped, or None if nobody knows or if it is the final one."""
    began: datetime | None
    ended: datetime | None = None
    """When it was contained or out."""


def least_acres(region: Region) -> int:
    """Return the size of the smallest fires that a map of this area shows."""
    wide = region[2] - region[0]
    return 0 if wide < 8 else 1000 if wide < 20 else 5000


def known(get: Get, year: int, region: Region) -> list[Outline]:
    """List the outlines in an area of the fires of a year, without their lines."""
    least = least_acres(region)
    area = {
        "geometry": ",".join(f"{edge:g}" for edge in region),
        "geometryType": "esriGeometryEnvelope",
        "inSR": "4326",
        "spatialRel": "esriSpatialRelIntersects",
        "returnGeometry": "false",
    }
    if year < 2020:
        name = "GeoMAC" if year == 2019 else "Geomac"  # They really differ.
        layer = f"Historic_{name}_Perimeters_{year}"
        rows = query(get, layer, where=f"gisacres >= {least}", outFields="*", **area)
        return [geomac(layer, item["attributes"]) for item in rows]
    where = (
        "poly_FeatureCategory LIKE 'Wildfire%' AND "
        + _within("attr_FireDiscoveryDateTime", year)
        # Of the whole fire, so that a large one is also there on its first day.
        + (f" AND attr_IncidentSize >= {least}" if least else "")
    )
    names = (
        "OBJECTID,poly_IncidentName,poly_FeatureCategory,poly_CreateDate,"
        "poly_DateCurrent,poly_GISAcres,poly_IRWINID,attr_FireDiscoveryDateTime,"
        "attr_ContainmentDateTime,attr_FireOutDateTime"
    )
    # Some large fires, such as the Dixie Fire of 2021, are only in the second one.
    layers = ("WFIGS_Daily_Perimeters_Public", "WFIGS_Interagency_Perimeters")
    with ThreadPoolExecutor(2) as pool:
        got = pool.map(
            lambda name: query(get, name, where=where, outFields=names, **area), layers
        )
        return [
            wfigs(layer, item["attributes"])
            for layer, rows in zip(layers, got, strict=True)
            for item in rows
        ]


def geomac(layer: str, about: dict) -> Outline:
    """Read an outline of the years until 2019."""
    about = {key.lower(): value for key, value in about.items()}
    name = name_of(about["incidentname"])
    time = about["perimeterdatetime"]
    return Outline(
        layer,
        about["objectid"],
        about.get("uniquefireidentifier") or f"{name} {about['state']}",
        name,
        about["gisacres"],
        _time(time) if time else None,
        None,
    )


def wfigs(layer: str, about: dict) -> Outline:
    """Read an outline of the years since 2020."""
    made, current = about["poly_CreateDate"], about["poly_DateCurrent"]
    # Each version is saved when it is current. If that is long after it was drawn,
    # somebody has only moved the archive.
    if made and current and current - made > 30 * 864e5:
        current = made
    began = about["attr_FireDiscoveryDateTime"]
    stale = current and began and current - began > 400 * 864e5
    # The dates of final outlines are often from when the fire was still growing.
    ends = [about.get(f"attr_{name}DateTime") for name in ("Containment", "FireOut")]
    ended = min((end for end in ends if end), default=None)
    final = "Final" in (about["poly_FeatureCategory"] or "")
    return Outline(
        layer,
        about["OBJECTID"],
        about["poly_IRWINID"] or name_of(about["poly_IncidentName"]),
        name_of(about["poly_IncidentName"]),
        about["poly_GISAcres"],
        None if final or stale or not current else _time(current),
        _time(began) if began else None,
        _time(ended) if ended else None,
    )


def is_over(mine: list[Outline], valid: datetime) -> bool:
    """Return True if a fire had ended some time before."""
    if ends := [one.ended for one in mine if one.ended]:
        return min(ends) < valid - timedelta(days=14)
    # Many small ones are never reported as out, and GeoMAC does not say it.
    last = [one.time or one.began for one in mine if one.time or one.began]
    return bool(last) and max(last) < valid - timedelta(days=45)


def at_time(outlines: Iterable[Outline], valid: datetime) -> list[tuple[Outline, bool]]:
    """
    Choose the outline of each fire for a time, and tell whether it is a later one.

    It is the last one before that time. If there is none but the fire had begun, it is
    the first one after it, or the final one. Fires that had long ended are left out.
    """
    each: dict[str, list[Outline]] = {}
    for one in outlines:
        if one.began is None or one.began <= valid:
            each.setdefault(one.fire, []).append(one)
    found = []
    for mine in each.values():
        if is_over(mine, valid):
            continue
        dated = [one for one in mine if one.time]
        if before := [one for one in dated if one.time <= valid]:
            found.append((max(before, key=lambda one: (one.time, one.number)), False))
            continue
        # GeoMAC does not say when a fire began.
        mine = [one for one in mine if one.began]
        if after := [one for one in dated if one.began]:
            found.append((min(after, key=lambda one: one.time), True))
        elif mine:
            found.append((max(mine, key=lambda one: one.acres or 0), True))
    return sorted(found, key=lambda item: -(item[0].acres or 0))


def precision(region: Region) -> float:
    """Return how far a line may be off, in degrees, so that nobody sees it."""
    return float(np.clip((region[2] - region[0]) / 8000, 0.0002, 0.003).round(4))


def lines(
    get: Get, layer: str, numbers: list[int], off: float
) -> dict[int, list[np.ndarray]]:
    """Return the rings of outlines, as longitudes and latitudes."""
    rows = query(
        get,
        layer,
        objectIds=",".join(map(str, numbers)),
        outFields="*" if "GeoMAC" in layer else "OBJECTID",
        maxAllowableOffset=off,
        geometryPrecision=4,
    )
    found = {}
    for item in rows:
        about = {key.lower(): value for key, value in item["attributes"].items()}
        rings = (item.get("geometry") or {}).get("rings", [])
        found[about["objectid"]] = [np.array(ring, dtype=float) for ring in rings]
    return found


def describe(chosen: list[tuple[Outline, bool]], near: int | None = None) -> str:
    """Say from when the outlines are, above all the one with the number *near*."""
    if not chosen:
        return "No outline of a wildfire is known here for this time."

    def size(one: Outline) -> str:
        return f"{one.acres:,.0f} acres" if one.acres else "unknown size"

    def about(one: Outline, later: bool) -> str:
        when = "final outline (dashed)."
        if one.time:
            when = f"mapped {one.time:%Y-%m-%d %H:%M} UTC"
            when += ", after this time (dashed)." if later else "."
        return f"{one.name} Fire: {size(one)}, {when}"

    if near is not None:
        more = len(chosen) - 1
        others = f" {more} more wildfire{'s' * (more > 1)} on this map." if more else ""
        return about(*chosen[near]) + others
    if len(chosen) <= 3:
        return " ".join(about(*item) for item in chosen)
    late = sum(later for _, later in chosen)
    note = f"Outlines of {len(chosen)} wildfires, the last ones before this time."
    if late:
        note += (
            f" {late} of them are dashed, because only a later or final one is known."
        )
    return note


def today() -> datetime:
    """Return the time now in UTC, without a time zone as all others here."""
    return datetime.now(UTC).replace(tzinfo=None)
