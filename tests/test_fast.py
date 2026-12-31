"""Tests FastHerbie."""

from datetime import datetime
from pathlib import Path

from herbie import FastHerbie, config
import pandas as pd
import pytest

save_dir = config["default"]["save_dir"] / "Herbie-Tests-Data/"

models = ["hrrr", "gfs", "gefs"]
# Remove all previous test data
for model in models:
    for i in (save_dir / model).rglob("*"):
        if i.is_file():
            i.unlink()


@pytest.mark.parametrize("model", models)
def test_FastHerbie(model):
    DATES = {
        "hrrr": pd.date_range("2022-01-01", "2022-01-01 02:00", freq="1h"),
        "gfs": pd.date_range("2022-01-01", "2022-01-01 02:00", freq="6h"),
        "gefs": pd.date_range("2022-01-01", "2022-01-01 02:00", freq="6h"),
    }
    DATA_VARS = {
        "hrrr": "TMP:2 m",
        "gfs": "TMP:2 m",
        "gefs": "TMP:2 m",
    }
    FXX = {
        "hrrr": range(0, 3),
        "gfs": range(0, 3),
        "gefs": range(0, 1),
    }
    KWARGS = {
        "hrrr": {},
        "gfs": {},
        "gefs": {
            "member": "avg",
            "product": "atmos.5",
        },
    }

    # Create Fast Herbie
    FH = FastHerbie(
        DATES[model], fxx=FXX[model], save_dir=save_dir, model=model, **KWARGS[model]
    )

    assert len(FH) == len(DATES[model]) * len(FXX[model])

    # Download subset of these files
    FH.download(DATA_VARS[model])

    # Load these files
    FH.xarray(DATA_VARS[model])


class FakeHerbie:
    """Stand-in for Herbie that records validated date and fxx without network."""

    def __init__(self, date, fxx=0, **kwargs):
        """Store normalized date, forecast hour, and a mock GRIB URL."""
        self.date = pd.to_datetime(date)
        self.fxx = fxx
        self.grib = f"https://example.com/{self.date:%Y%m%d%H}_f{fxx:02d}.grib2"

    def download(self, search=None, **kwargs):
        """Return a mock local file path for this forecast."""
        return Path(f"{self.date:%Y%m%d%H}_f{self.fxx:02d}.grib2")


@pytest.fixture
def fake_herbie(monkeypatch):
    """Replace Herbie in herbie.fast with FakeHerbie for offline unit tests."""
    import herbie.fast as fast_module

    monkeypatch.setattr(fast_module, "Herbie", FakeHerbie)
    return FakeHerbie


def test_fast_herbie_single_date_string(fake_herbie):
    """Accept a single date string instead of iterating over its characters."""
    FH = FastHerbie("2024-01-01 00:00", fxx=[0, 1, 2])

    assert FH.tasks == 3
    assert len(FH.objects) == 3
    assert [(H.date, H.fxx) for H in FH.objects] == [
        (pd.Timestamp("2024-01-01 00:00"), 0),
        (pd.Timestamp("2024-01-01 00:00"), 1),
        (pd.Timestamp("2024-01-01 00:00"), 2),
    ]
    assert FH.df().shape == (1, 3)


@pytest.mark.parametrize(
    "single_date",
    [datetime(2024, 1, 1, 6), pd.Timestamp("2024-01-01 06:00")],
)
def test_fast_herbie_single_datetime_and_timestamp(fake_herbie, single_date):
    """Accept a single datetime or pandas Timestamp without raising TypeError."""
    FH = FastHerbie(single_date, fxx=range(0, 2))

    assert FH.tasks == 2
    assert len(FH.objects) == 2
    assert [H.fxx for H in FH.objects] == [0, 1]
    assert all(H.date == pd.Timestamp("2024-01-01 06:00") for H in FH.objects)


def test_fast_herbie_single_int_fxx(fake_herbie):
    """Accept a single integer forecast lead time."""
    FH = FastHerbie(["2024-01-01 00:00", "2024-01-01 06:00"], fxx=6)

    assert FH.tasks == 2
    assert len(FH.objects) == 2
    assert [H.fxx for H in FH.objects] == [6, 6]
    assert [H.date for H in FH.objects] == [
        pd.Timestamp("2024-01-01 00:00"),
        pd.Timestamp("2024-01-01 06:00"),
    ]
    assert FH.df().shape == (2, 1)


def test_fast_herbie_single_date_and_int_fxx(fake_herbie):
    """Accept both a single date string and a single integer fxx."""
    FH = FastHerbie("2024-01-01 12:00", fxx=3)

    assert FH.tasks == 1
    assert len(FH.objects) == 1
    assert FH.objects[0].date == pd.Timestamp("2024-01-01 12:00")
    assert FH.objects[0].fxx == 3
    assert len(FH.download()) == 1


def test_fast_herbie_default_fxx_not_shared(fake_herbie):
    """Keep the default fxx list independent across FastHerbie instances."""
    FH1 = FastHerbie("2024-01-01")
    FH1.fxx.append(12)

    FH2 = FastHerbie("2024-01-02")
    assert FH2.fxx == [0]


def test_fast_herbie_rejects_bool_fxx():
    """Reject boolean values for fxx even though bool subclasses int."""
    for value in (True, False):
        with pytest.raises(ValueError, match="fxx must be an int, list, or range"):
            FastHerbie("2024-01-01", fxx=value)


@pytest.mark.parametrize(
    "dates,fxx",
    [
        ([], [0]),
        (["2024-01-01"], []),
    ],
)
def test_fast_herbie_empty_inputs(fake_herbie, dates, fxx):
    """Handle empty DATES or fxx without crashing ThreadPoolExecutor."""
    FH = FastHerbie(dates, fxx=fxx)

    assert FH.tasks == 0
    assert FH.objects == []
    assert FH.file_exists == []
    assert FH.download() == []


def test_fast_herbie_download_when_no_files_exist(monkeypatch):
    """Return an empty list from download when no GRIB files were found."""
    import herbie.fast as fast_module

    class MissingHerbie:
        """Stand-in for Herbie when no remote or local GRIB file is found."""

        def __init__(self, date, fxx=0, **kwargs):
            """Store normalized date, forecast hour, and a missing GRIB path."""
            self.date = pd.to_datetime(date)
            self.fxx = fxx
            self.grib = None

    monkeypatch.setattr(fast_module, "Herbie", MissingHerbie)
    FH = FastHerbie(["2024-01-01 00:00", "2024-01-01 06:00"], fxx=0)

    assert FH.tasks == 2
    assert FH.file_exists == []
    assert len(FH.file_not_exists) == 2
    assert FH.download() == []


def test_herbie_latest_accepts_int_fxx(fake_herbie):
    """Ensure Herbie_latest forwards a scalar integer fxx without crashing."""
    from herbie.fast import Herbie_latest

    H = Herbie_latest(n=2, freq="1h", fxx=6)
    assert H.fxx == 6


@pytest.mark.parametrize(
    "dates, fxx",
    [
        (["2022-01-01", "2022-01-02"], [0, 6]),
        # FastHerbie sorts its objects, but the table keeps the order given
        (["2022-01-02", "2022-01-01"], [0, 6]),
        (["2022-01-01", "2022-01-02"], [6, 0]),
        (pd.date_range("2022-01-01", periods=3, freq="6h")[::-1], range(6, -1, -3)),
    ],
)
def test_df_labels_match_objects(fake_herbie, dates, fxx):
    """Every object is in the row of its date and the column of its lead time."""
    df = FastHerbie(dates, fxx=fxx).df()

    assert list(df.index) == list(dates)
    assert list(df.columns) == [f"F{f:02d}" for f in fxx]
    for date in dates:
        for f in fxx:
            H = df.loc[date, f"F{f:02d}"]
            assert (H.date, H.fxx) == (pd.to_datetime(date), f)


def test_df_with_failed_object(monkeypatch):
    """An object that could not be created leaves its own cell empty."""
    import herbie.fast as fast_module

    class FailsOnce(FakeHerbie):
        def __init__(self, date, fxx=0, **kwargs):
            super().__init__(date, fxx, **kwargs)
            if self.date == pd.Timestamp("2022-01-01") and fxx == 0:
                raise ValueError("no such file")

    monkeypatch.setattr(fast_module, "Herbie", FailsOnce)
    df = FastHerbie(["2022-01-01", "2022-01-02"], fxx=[0, 6]).df()

    assert df.loc["2022-01-01", "F00"] is None
    assert df.loc["2022-01-01", "F06"].fxx == 6
    assert df.loc["2022-01-02", "F00"].date == pd.Timestamp("2022-01-02")
    assert df.loc["2022-01-02", "F06"].date == pd.Timestamp("2022-01-02")
