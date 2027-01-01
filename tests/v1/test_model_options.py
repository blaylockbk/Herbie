"""Options of the v1 models: other names, values that are filled in, and mistakes.

No test here asks a server. The addresses are tested in ``test_templates.py``.
"""

from __future__ import annotations

import re
import warnings
from datetime import datetime
from pathlib import Path

import pytest

from herbie import Herbie
from herbie.models.hafs import Storms

from ..fake_grib import GLOBAL_GRID, publish

DATE = "2024-06-05 12:00"
CANADA = {"variable": "TMP", "level": "ISBL_0850"}
DOMAINS = {"alaska": "ak", "hawaii": "hi", "puerto rico": "pr", "na": "na"}


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        *(
            ({"model": m, "product": p, "domain": given, "fxx": 1}, {"domain": short})
            for m, p in (("rrfs", "prslev"), ("refs", "mean"))
            for given, short in DOMAINS.items()
        ),
        ({"model": "rrfs", "product": "prs"}, {"product": "prslev", "domain": "conus"}),
        ({"model": "rrfs", "product": "2d"}, {"product": "2dfld"}),
        # Only for the CONUS.
        (
            {"model": "refs", "product": "ffri", "domain": "ak", "fxx": 1},
            {"domain": "conus"},
        ),
        ({"model": "gefs", "product": "wave", "member": "avg"}, {"member": "mean"}),
        ({"model": "gefs", "product": "atmos.5", "member": "mean"}, {"member": "avg"}),
        ({"model": "gefs", "product": "atmos.5", "member": 0}, {"member": "c00"}),
        ({"model": "aigefs", "member": "control"}, {"member": "mem000"}),
        # From 12 May 2026, the short runs are in the folder of the long ones.
        (
            {"model": "ifs", "product": "scda", "date": "2026-05-12 06:00"},
            {"product": "oper"},
        ),
        (
            {"model": "ifs", "product": "scwv", "date": "2026-05-12 06:00"},
            {"product": "wave"},
        ),
        ({"model": "ifs", "date": "2024-01-31"}, {"resolution": "0p4-beta"}),
        ({"model": "ifs", "date": "2024-02-01"}, {"resolution": "0p25"}),
        ({"model": "ifs", "date": "2026-10-20"}, {"resolution": "0p1"}),
        (
            {"model": "gdps", "product": "15km/grib2/lat_lon"} | CANADA,
            {"product": "15km"},
        ),
        ({"model": "rdps", "product": "10km"} | CANADA, {"product": "10km/grib2"}),
        ({"model": "geps", "product": "raw"} | CANADA, {"product": "geps-raw"}),
        ({"model": "hiresw"}, {"domain": "conus", "member": 1}),
    ],
    ids=str,
)
def test_values_that_are_translated_or_filled_in(options, expected):
    """Several names lead to the same file, and most options have a default."""
    H = Herbie(options.pop("date", DATE), **options)
    assert {name: getattr(H, name) for name in expected} == expected


@pytest.mark.parametrize(
    ("options", "field", "value"),
    [
        ({"model": "nbm"}, "fxx", 1),
        ({"model": "nbmqmd"}, "fxx", 1),
        ({"model": "refs"}, "fxx", 1),
        (
            {"model": "cfs", "product": "time_series", "variable": "tmp2m"},
            "member",
            1,
        ),
        ({"model": "cfs", "product": "6_hourly", "member": 1}, "kind", "pgbf"),
        (
            {"model": "cfs", "product": "monthly_means", "member": 1, "month": 1}
            | {"kind": "pgbf"},
            "hour",
            None,
        ),
    ],
    ids=str,
)
def test_a_warning_if_a_missing_value_matters(options, field, value):
    """Some models have no lead time 0, and the CFS needs to know what to get."""
    with pytest.warns(UserWarning):
        H = Herbie(DATE, fxx=0, **options)
    assert getattr(H, field) == value


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"model": "hafsa", "product": "storm.atm"}, "`storm` must be specified"),
        ({"model": "geps", "product": "x"} | CANADA, "not recognized"),
        ({"model": "rdps", "product": "x"} | CANADA, "not recognized"),
        ({"model": "reps", "product": "x"} | CANADA, "not recognized"),
        ({"model": "ifs", "resolution": "0p99"}, "`resolution` must be one of"),
        ({"model": "gefs", "product": "atmos.5b", "member": "avg"}, "must be one of"),
        ({"model": "gefs", "product": "x", "member": 0}, "not recognized"),
        ({"model": "hgefs", "member": 1}, "must be one of"),
        ({"model": "cfs", "product": "6_hourly", "kind": "ocnh"}, "not a valid 6 hour"),
        *(
            ({"model": "eagle_ensemble"} | member, "integer from 0 to 30")
            for member in ({}, {"member": 31}, {"member": "avg"})
        ),
        *(
            (
                {"date": date, "model": model, "member": member, **more},
                "'member' must be 0 to",
            )
            for date, model, member, more in [
                # Runs on Wednesday have more members than on other days.
                ("2000-01-04", "gefs_reforecast", 5, {"variable_level": "tmp_2m"}),
                ("2000-01-05", "gefs_reforecast", 11, {"variable_level": "tmp_2m"}),
                ("2010-01-05 03:00", "gefs_wave_reforecast", 5, {}),
            ]
        ),
    ],
    ids=str,
)
@pytest.mark.filterwarnings("ignore:.*is not defined")
def test_files_that_cannot_exist_are_refused(options, message):
    """Before a server is asked."""
    with pytest.raises(ValueError, match=message):
        Herbie(options.pop("date", DATE), **options)


@pytest.mark.parametrize("model", ["hrdps", "rdps", "gdps", "reps", "geps", "href"])
def test_what_is_missing_is_explained(model, capsys):
    """These models need more than a date; the text has ideas and a link."""
    with pytest.raises(AttributeError):
        Herbie(DATE, model=model)
    printed = capsys.readouterr().out
    assert "requires an argument for" in printed
    assert model == "href" or "https://dd.weather.gc.ca/" in printed


def test_both_parts_of_a_reforecast_are_kept():
    """They have the same file name on the server."""
    first, same, later = (
        Herbie(
            "2000-01-05",
            model="gefs_reforecast",
            fxx=fxx,
            member=0,
            variable_level="tmp_2m",
        ).get_localFilePath()
        for fxx in (12, 240, 246)
    )
    assert first == same != later


# ── HAFS: the names of storms ──────────────────────────────────────────────

HAFS = "https://nomads.ncep.noaa.gov/pub/data/nccf/com/hafs/prod/"


@pytest.fixture
def storms(web, monkeypatch):
    """Publish the messages that name the storms of today."""
    web[HAFS + "inphfsa/"] = "<a href='message1'>x</a> <a href='message2'>x</a>"
    web[HAFS + "inphfsa/message1"] = "JTWC 29W CHAMPI 250930 0000\n"
    web[HAFS + "inphfsa/message2"] = ""
    web[HAFS + "inphfsb/"] = "<a href='message1'>x</a>"
    web[HAFS + "inphfsb/message1"] = "NHC 96C INVEST 250930 0000\n"
    monkeypatch.setattr("herbie.models.hafs.S", Storms())


@pytest.mark.parametrize("model", ["hafsa", "hafsb"])
@pytest.mark.parametrize(
    ("storm", "number", "name", "label"),
    [
        ("Champi", "29w", "champi", "29W-Champi"),
        ("96C", "96c", "invest", "96C-Invest"),
        # Not in a list, as for storms of the past.
        ("93W", "93w", None, "93W"),
    ],
)
def test_storms(storms, model, storm, number, name, label):
    """By name or by number."""
    H = Herbie("2025-09-30", model=model, product="storm.atm", storm=storm)
    assert (H.storm, H.storm_name) == (number, name)
    assert H.PRODUCTS["storm.atm"] == label
    assert (
        f"/{number}.2025093000.{model.replace('hafs', 'hfs')}." in H.SOURCES["nomads"]
    )


def test_a_name_that_no_storm_has(storms):
    """The error lists the names of today."""
    with pytest.raises(ValueError, match="champi"):
        Herbie("2025-09-30", model="hafsa", product="storm.atm", storm="nobody")


# ── The archive of GFS files at NCAR ───────────────────────────────────────

NCAR = "https://data.gdex.ucar.edu/d084001/2016/20160115/gfs.0p25.2016011500.f000.grib2"


@pytest.fixture
def ncar(web):
    """Publish a file there, which has no index."""
    publish(web, NCAR, datetime(2016, 1, 15), 0, grid=GLOBAL_GRID)
    del web[NCAR + ".idx"]


def test_the_old_name_of_ncar(ncar):
    """It still works, and the warning points to the code of the user."""
    with pytest.warns(FutureWarning, match="'ncar_gdex'") as record:
        H = Herbie("2016-01-15", model="gfs", priority=["ncar_rda"])
    assert (H.grib, H.grib_source) == (NCAR, "ncar_gdex")
    renamed = [w for w in record if "ncar_gdex" in str(w.message)]
    assert Path(renamed[0].filename).name == Path(__file__).name
    with pytest.warns(FutureWarning, match="'ncar_gdex'"):
        assert H.download(source="ncar_rda").exists()


def test_the_new_name_of_ncar(ncar):
    """It is the last server that is asked, as it has another grid and no index."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        assert Herbie("2016-01-15", model="gfs", priority="ncar_gdex")
    assert list(Herbie("2016-01-15", model="gfs").SOURCES)[-1] == "ncar_gdex"


# ── Models that are not there ──────────────────────────────────────────────


@pytest.mark.parametrize(
    ("model", "message"),
    [
        ("navgem_godae", "herbie.v2 import NAVGEM_GODAE"),
        ("no_such_model", "has no attribute 'no_such_model'"),
    ],
)
def test_models_that_are_not_there(model, message):
    """The message about a removed one says where it is now."""
    with pytest.raises(AttributeError, match=re.escape(message)):
        Herbie(DATE, model=model, variable="TMP:2 m")
