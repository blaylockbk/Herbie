"""Run hours and lead times explain missing files; latest() and wait() use them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from herbie.v2 import (
    CFS,
    GFS,
    HREF,
    HRRR,
    NAM,
    RTMA,
    RTMA_RU,
    URMA,
    DataNotFoundError,
    SourceUnavailableError,
    _http,
)
from herbie.v2._base import spans


@pytest.fixture
def servers(monkeypatch):
    """Answer every check from a function set by the test."""

    class Servers:
        asked: list[str] = []  # noqa: RUF012

        @staticmethod
        def answer(url):
            return "missing"

    state = Servers()

    def check(url):
        state.asked.append(url)
        return _http.Check(state.answer(url), detail=f"{url} did not answer")

    monkeypatch.setattr(_http, "check", check)
    return state


def testspans():
    """Lead times are written in a short form."""
    assert spans(range(19)) == "0–18"
    assert spans([*range(121), *range(123, 385, 3)]) == "0–120, 123–384 every 3"
    assert spans([5]) == "5"
    assert spans([0, 3, 6, 10]) == "0–6 every 3, 10"


@pytest.mark.parametrize(
    ("model", "date", "options", "reason"),
    [
        (GFS, "2026-12-22 05:00", {}, "00, 06, 12, 18 UTC, not at 05:00"),
        (GFS, "2026-12-22", {"step": 7, "product": "0p50"}, "0–384 every 3, not 7"),
        (HRRR, "2026-12-22 01:00", {"step": 24}, "steps 0–18, not 24"),
        (HRRR, "2010-01-01", {}, "archive starts on 2014-07-30"),
        (HRRR, "2100-01-01", {}, "in the future"),
        (NAM, "2026-12-01", {}, "ended on 2026-11-03. Use RRFS"),
        (HREF, "2026-12-01", {}, "ended on 2026-11-03. Use REFS"),
        (HREF, "2026-10-01", {}, "ended on 2026-11-03. Use REFS"),
        (URMA, "2026-12-22", {"product": "minRH"}, "at 08 UTC"),
    ],
)
def test_a_missing_file_is_explained(servers, model, date, options, reason):
    """The error says why, when the schedule shows it."""
    made = model(date, verbose=False, **options)
    with pytest.raises(DataNotFoundError) as error:
        made.download()
    assert reason in str(error.value)


def test_the_reason_is_also_given_when_a_server_does_not_answer(servers):
    """A refusal from one server must not hide an obvious mistake."""
    servers.answer = lambda url: "unknown"
    with pytest.raises(SourceUnavailableError, match="not at 05:00"):
        GFS("2026-12-22 05:00", verbose=False).download()


def test_the_schedule_never_blocks_a_file_that_exists(servers):
    """An outdated schedule must not keep anyone from the data."""
    servers.answer = lambda url: "found"
    assert GFS("2026-12-22 05:00", step=999)


def test_an_analysis_has_no_lead_time():
    """RTMA files have no lead time, so asking for one is a mistake."""
    with pytest.raises(ValueError, match="analysis"):
        RTMA("2026-12-22", step=6)


@pytest.mark.parametrize(
    ("date", "month", "name"),
    [
        ("2026-12-22", 1, "202612"),
        ("2026-12-22", 2, "202701"),
        ("2024-01-31", 2, "202402"),
    ],
)
def test_cfs_months_follow_the_calendar(date, month, name):
    """Month 1 is the month of the run, also late in the month."""
    model = CFS(date, product="monthly_means", month=month)
    assert f"00.{name}.avrg.grib.grb2" in model.SOURCES["aws"].url


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def test_latest_skips_runs_that_are_not_there_yet(servers):
    """The newest run with the requested lead time is returned."""
    limit = _now() - timedelta(hours=13)

    def answer(url):
        day, hour = url.split("gfs.")[1][:11].split("/")
        run = datetime.strptime(day + hour, "%Y%m%d%H")
        return "found" if run <= limit else "missing"

    servers.answer = answer
    model = GFS.latest(step=6, priority="aws", verbose=False)
    assert model.date <= limit < model.date + timedelta(hours=6)
    assert model.step == 6
    assert model.date.hour % 6 == 0
    # Only real run hours are asked about, each of them once.
    assert len(servers.asked) == len(set(servers.asked)) <= 4


def test_latest_only_asks_runs_that_have_the_step(servers):
    """Only four HRRR runs a day reach 48 hours."""
    servers.answer = lambda url: "found"
    assert HRRR.latest(step=48).date.hour % 6 == 0


def test_models_that_run_every_quarter_of_an_hour(servers):
    """Other minutes than :00 are found, and a wrong minute is explained."""
    servers.answer = lambda url: "found"
    model = RTMA_RU.latest(verbose=False)
    assert timedelta(0) <= _now() - model.date < timedelta(minutes=16)
    assert not RTMA_RU("2026-12-22 12:45")._reasons()
    [reason] = RTMA_RU("2026-12-22 12:40")._reasons()
    assert "every 15 minutes, not at 12:40" in reason
    assert "every hour, not at 12:15" in HRRR("2026-12-22 12:15")._reasons()[0]


def test_latest_reports_servers_that_did_not_answer(servers):
    """An older run is not passed off as the newest without a warning."""
    newest = []

    def answer(url):
        newest.append(url)
        return "unknown" if len(newest) == 1 else "found"

    servers.answer = answer
    with pytest.warns(UserWarning, match="newer run may exist"):
        HRRR.latest(priority="aws")
    servers.answer = lambda url: "unknown"
    with pytest.raises(SourceUnavailableError, match="could not be checked"):
        HRRR.latest(priority="aws", look_back="3h")


def test_latest_explains_a_model_that_ended(servers):
    """There is nothing recent from NAM, and the error says what to use."""
    with pytest.raises(DataNotFoundError, match="Use RRFS"):
        NAM.latest()


def test_wait_returns_when_file_and_index_are_there(fake, monkeypatch):
    """Waiting ends when both have been published."""
    model = fake.ncep()
    naps = []

    def nap(seconds):
        naps.append(seconds)
        if len(naps) == 1:
            fake.add_ncep("/main/fake.2026122212.f06.grib2")
            fake.server.files.pop("/main/fake.2026122212.f06.grib2.idx")
        else:
            fake.add_ncep("/main/fake.2026122212.f06.grib2")

    monkeypatch.setattr("herbie.v2._base.time.sleep", nap)
    assert model.wait(every="20s") is model
    assert naps == [20, 20]
    assert model.inventory().height == 5


def test_wait_gives_up(fake):
    """A file that never comes ends in TimeoutError."""
    with pytest.raises(TimeoutError, match="1 min"):
        fake.ncep().wait("1 min", every="2 min")
    with pytest.raises(ValueError, match="longer than zero"):
        fake.ncep().wait(every="0s")
