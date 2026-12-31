"""Tests HerbieLatest and HerbieWait."""

from herbie import HerbieLatest, HerbieWait
import pandas as pd
import pytest


def test_HerbieWait():
    run = pd.Timestamp("now", tz="utc").replace(tzinfo=None).floor("1h")
    with pytest.raises(TimeoutError):
        H = HerbieWait(run, model="nam", wait_for="5s", check_interval="1s", fxx=0)


class FakeHerbie:
    """Stand-in for Herbie: the GRIB appears on the 2nd check, its index on the 4th."""

    calls = 0

    def __init__(self, *args, **kwargs):
        FakeHerbie.calls += 1
        self.grib_source = "aws"
        self.grib = "s3://grib" if FakeHerbie.calls >= 2 else None
        self.idx = "s3://grib.idx" if FakeHerbie.calls >= 4 else None


@pytest.fixture
def fake_herbie(monkeypatch):
    """Replace Herbie in herbie.latest by FakeHerbie, without sleeping."""
    import herbie.latest

    FakeHerbie.calls = 0
    monkeypatch.setattr(herbie.latest, "Herbie", FakeHerbie)
    monkeypatch.setattr(herbie.latest.time, "sleep", lambda seconds: None)
    return FakeHerbie


def test_HerbieWait_returns_once_the_grib_exists(fake_herbie):
    """By default, HerbieWait returns as soon as the GRIB file exists."""
    H = HerbieWait("2026-01-01", model="gfs", wait_for="1h", check_interval="1s")
    assert H.grib is not None
    assert H.idx is None  # the default does not wait for the index


def test_HerbieWait_can_wait_for_the_index_file(fake_herbie):
    """With wait_for_index=True, HerbieWait also waits for the index (#569)."""
    H = HerbieWait(
        "2026-01-01",
        model="gfs",
        wait_for="1h",
        check_interval="1s",
        wait_for_index=True,
    )
    assert H.grib is not None
    assert H.idx is not None


def test_HerbieWait_does_not_wait_for_an_index_of_a_local_file(monkeypatch):
    """A local GRIB file is indexed on the fly, so no remote index is awaited."""
    import herbie.latest

    class LocalHerbie:
        def __init__(self, *args, **kwargs):
            self.grib_source = "local"
            self.grib = "/data/file.grib2"
            self.idx = None  # built from the file when needed

    monkeypatch.setattr(herbie.latest, "Herbie", LocalHerbie)
    monkeypatch.setattr(herbie.latest.time, "sleep", lambda seconds: None)
    H = HerbieWait("2026-01-01", model="gfs", wait_for="1h", wait_for_index=True)
    assert H.grib == "/data/file.grib2"


def test_HerbieWait_returns_the_object_it_checked(fake_herbie):
    """HerbieWait returns the object it checked, without another lookup."""
    HerbieWait(
        "2026-01-01",
        model="gfs",
        wait_for="1h",
        check_interval="1s",
        wait_for_index=True,
    )
    assert fake_herbie.calls == 4  # no extra lookup after the index was found


def test_HerbieWait_default_run_is_the_hour_of_the_call(monkeypatch):
    """Without `run`, use the current UTC hour, not the hour of the import."""
    import herbie.latest

    runs = []

    class RecordingHerbie:
        def __init__(self, run, **kwargs):
            runs.append(run)
            self.grib = "s3://grib"

    class LaterTimestamp(pd.Timestamp):
        def __new__(cls, *args, **kwargs):
            return pd.Timestamp("2030-01-02 03:45", tz=kwargs.get("tz"))

    class LaterPandas:
        Timestamp = LaterTimestamp
        Timedelta = pd.Timedelta

    monkeypatch.setattr(herbie.latest, "Herbie", RecordingHerbie)
    monkeypatch.setattr(herbie.latest, "pd", LaterPandas)
    HerbieWait(model="gfs")

    assert runs == [pd.Timestamp("2030-01-02 03:00")]


@pytest.mark.parametrize(
    "model, freq",
    [
        ("hrrr", "1h"),
        ("hrrrak", "3h"),
        ("nbm", "1h"),
        ("rtma", "1h"),
        ("rtma_ak", "1h"),
        ("rtma_ru", "15min"),
        ("gfs", "6h"),
    ],
)
@pytest.mark.parametrize("valid_date", [None, "2030-01-01"])
def test_HerbieLatest_tries_every_run_of_the_model(
    monkeypatch, capsys, model, freq, valid_date
):
    """HerbieLatest steps back one run at a time, so it cannot skip the newest one."""
    import herbie.latest

    runs = []

    class MissingHerbie:
        def __init__(self, date, **kwargs):
            runs.append(date)
            self.grib = None

    monkeypatch.setattr(herbie.latest, "Herbie", MissingHerbie)
    options = {} if valid_date is None else {"valid_date": valid_date}
    with pytest.raises(TimeoutError):
        HerbieLatest(model=model, periods=3, **options)

    assert len(runs) == 3
    assert runs[0] == runs[0].floor(freq)
    assert {a - b for a, b in zip(runs, runs[1:])} == {pd.Timedelta(freq)}
    assert capsys.readouterr().out == ""
