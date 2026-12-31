"""Files with different data are saved under different names in v1."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from herbie import Herbie, core


@pytest.fixture(autouse=True)
def archive(monkeypatch):
    """Answer every download with the address, and return what was asked for."""
    asked = []

    def exists(self, url):
        return True

    def download(url, file, *args, **kwargs):
        assert str(url).startswith("https://"), f"Not an address: {url}"
        asked.append(url)
        file.write_text(url)

    monkeypatch.setattr(Herbie, "_check_grib", exists)
    monkeypatch.setattr(Herbie, "find_idx", lambda self: (None, None))
    monkeypatch.setattr(core, "download_with_requests", download)
    return SimpleNamespace(asked=asked)


@pytest.mark.parametrize(
    ("model", "date", "one", "other"),
    [
        ("aigefs", "2026-12-01", {"member": 1}, {"member": 2}),
        ("aigefs", "2026-12-01", {"member": "control"}, {"member": 30}),
        ("aigefs", "2026-12-01", {"member": "avg"}, {"member": "spr"}),
        (
            "rap_ncei",
            "2020-03-15",
            {"product": "rap-130-13km"},
            {"product": "rap-252-20km"},
        ),
        ("ifs", "2024-02-10", {"resolution": "0p25"}, {"resolution": "0p4-beta"}),
    ],
)
def test_a_second_download_is_not_the_first_file(tmp_path, model, date, one, other):
    """Herbie does not download a file again if there is one with its name."""
    texts = []
    for options in (one, other):
        H = Herbie(date, model=model, save_dir=tmp_path, verbose=False, **options)
        texts.append((H.grib, H.download().read_text()))
    (first, saved_first), (second, saved_second) = texts
    assert str(first).startswith("https://")
    assert str(second).startswith("https://"), "It took the first file for the second."
    assert first != second
    assert (saved_first, saved_second) == (first, second)


@pytest.mark.parametrize("member", [1, 9, 10, 30, "mem005"])
def test_the_members_of_aigefs(member):
    """Their folders have three digits."""
    H = Herbie("2026-12-01", model="aigefs", member=member, verbose=False)
    number = member if isinstance(member, int) else 5
    assert f"/mem{number:03d}/model/" in H.SOURCES["nomads"]


def test_download_again_with_the_same_object(tmp_path, archive):
    """After a download, ``H.grib`` is the path of the file on this computer."""
    H = Herbie("2024-01-01", model="hrrr", save_dir=tmp_path, verbose=False)
    file = H.download()
    file.write_text("old")
    assert H.download() == file
    assert file.read_text() == "old"
    assert H.download(overwrite=True) == file
    assert file.read_text() == H.SOURCES["aws"]
    assert archive.asked == [H.SOURCES["aws"]] * 2
