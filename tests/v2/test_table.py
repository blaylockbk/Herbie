"""Using the rows of an inventory to choose fields."""

from __future__ import annotations

from typing import ClassVar

import polars as pl
import pytest

from herbie.v2 import DataNotFoundError, HerbieModel
from herbie.v2._sources import DirectorySource, GribSource
from herbie.v2._table import Inventory

from .conftest import fake_message

TMP = pl.col("variable") == "TMP"


@pytest.fixture
def two_steps(fake):
    """Return a collection of two files with an index."""
    for step in (0, 6):
        fake.add_ncep(f"/main/fake.2026122212.f{step:02d}.grib2")
    return fake.ncep(step=[0, 6])


def test_an_inventory_is_a_polars_dataframe(fake, ncep_file):
    """Everything that Polars offers can be used."""
    df = fake.ncep().inventory()
    assert isinstance(df, pl.DataFrame)
    assert df.equals(pl.DataFrame(df))
    assert df.group_by("variable").len().height == 4
    assert df.lazy().filter(TMP).collect().height == 2
    assert pl.concat([df, df]).height == 10


@pytest.mark.parametrize(
    "choose",
    [
        lambda df: df.filter(TMP),
        lambda df: df.filter(variable="TMP"),
        lambda df: df.remove(~TMP),
        lambda df: df.sort("level").filter(TMP).reverse(),
        lambda df: df[[0, 4]],
        lambda df: df.with_columns(new=1).filter(TMP).drop("new"),
        lambda df: df.filter(TMP).select("source", "start_byte"),
        lambda df: df.filter(TMP)["source", "start_byte"],
        lambda df: df.join(pl.DataFrame({"variable": ["TMP"]}), on="variable"),
        lambda df: df.filter(TMP).head(9).tail(9).limit(9).slice(0).unique().clone(),
        lambda df: df.filter(TMP).drop_nulls("variable").sample(2),
        lambda df: df.filter(TMP).top_k(2, by="start_byte").bottom_k(2, by="level"),
        lambda df: df.pipe(lambda d: d.filter(TMP)),
    ],
)
def test_fields_are_downloaded_from_the_table(fake, ncep_file, choose):
    """The files are remembered, whichever way the rows were chosen."""
    table = choose(fake.ncep().inventory())
    assert isinstance(table, Inventory)
    path = table.download()
    assert path.read_bytes() == fake_message(1, 201) + fake_message(5, 205)


def test_only_the_chosen_bytes_are_requested(fake, ncep_file):
    """The rest of the file is never downloaded."""
    fake.ncep().inventory().filter(TMP).tail(1).download()
    ranges = [r for method, _, r in fake.server.requests if method == "GET" and r]
    assert ranges == ["bytes=810-1014"]


def test_a_plain_table_can_be_given_to_any_method(fake, ncep_file, tmp_path):
    """Some Polars methods return a DataFrame that does not know its files."""
    H = fake.ncep()
    table = H.inventory().lazy().filter(TMP).collect()
    assert not isinstance(table, Inventory)
    wanted = fake_message(1, 201) + fake_message(5, 205)
    assert H.download(table).read_bytes() == wanted
    assert H.write_grib(tmp_path / "new.grib2", table).read_bytes() == wanted
    assert H.contents(table).fields == H.inventory(table).height == 2


def test_the_table_has_the_other_methods_too(fake, ncep_file, tmp_path):
    """A chain can also end in a new file, or a summary."""
    table = fake.ncep().inventory().filter(TMP)
    assert table.contents().fields == 2
    path = table.write_grib(tmp_path / "new.grib2")
    assert path.read_bytes() == fake_message(1, 201) + fake_message(5, 205)
    with pytest.raises(FileExistsError):
        table.write_grib(path)
    several = table.write_grib(path, partition_by="level")
    assert len(several) == 2


def test_xarray_opens_only_the_fields_in_the_table(fake, ncep_file, monkeypatch):
    """The subset is made and removed as with a search."""
    opened = []

    class Opened:
        def load(self):
            return self

        def close(self):
            pass

    def load_xarray(path, **_):
        opened.append(path.read_bytes())
        return Opened()

    monkeypatch.setattr("herbie.v2._xarray.load_xarray", load_xarray)
    fake.ncep().inventory().filter(TMP).xarray()
    assert opened == [fake_message(1, 201) + fake_message(5, 205)]


def test_all_rows_are_the_whole_file(fake, ncep_file):
    """There is no need for a subset with everything in it."""
    H = fake.ncep()
    assert H.inventory().download() == H.local_path
    assert H.local_path.read_bytes() == ncep_file


def test_a_table_is_still_right_after_downloading_the_file(fake, ncep_file):
    """The inventory is then about the local file, a copy of the remote one."""
    H = fake.ncep()
    table = H.inventory().filter(TMP)
    H.download()
    fake.server.files.clear()
    assert table.download().read_bytes() == fake_message(1, 201) + fake_message(5, 205)


def test_the_source_can_be_another_one(fake, ncep_file):
    """All sources are copies of one file."""
    fake.add_ncep("/backup/fake.2026122212.f06.grib2")
    table = fake.ncep(priority="backup").inventory().filter(TMP)
    assert "/backup/" in table["source"][0]
    assert fake.ncep(priority="main").download(table).stat().st_size == 201 + 205


def test_each_file_can_have_other_fields(two_steps, tmp_path):
    """One search string cannot do that."""
    table = two_steps.inventory().filter(
        (TMP & (pl.col("step") == 0))
        | ((pl.col("variable") == "RH") & (pl.col("step") == 6))
    )
    first, second = table.download()
    assert first.read_bytes() == fake_message(1, 201) + fake_message(5, 205)
    assert second.read_bytes() == fake_message(2, 202)
    joined = table.write_grib(tmp_path / "all.grib2")
    assert joined.read_bytes() == first.read_bytes() + second.read_bytes()


def test_files_without_rows_are_not_touched(two_steps, recwarn):
    """They were left out on purpose, so there is no warning."""
    table = two_steps.inventory().filter(step=6)
    assert [p.name for p in table.download()] == [two_steps[1].local_path.name]
    assert not two_steps[0].local_path.exists()
    assert not recwarn


def test_names_made_up_for_joined_files_differ(two_steps):
    """The same rows of other files, or other rows, never share a file."""
    df = two_steps.inventory()
    whole, one = pl.lit(True), pl.col("grib_message") == 1
    first = pl.col("step") == 0
    names = set()
    for rows in (
        pl.when(first).then(whole).otherwise(one),
        pl.when(first).then(one).otherwise(whole),
        whole,
        one,
    ):
        parts = two_steps._select(
            df.filter(rows), unique_fields=False, errors="raise", translate=True
        )
        table = two_steps._table(parts, df)
        names.add(two_steps._stem(table, df, parts))
    assert len(names) == 4


def test_a_folder_of_single_fields(fake):
    """All its fields start at byte 0, so the name of the file tells them apart."""
    server = fake.server
    for i, name in enumerate(("TMP_2m", "RH_2m", "TMP_500"), start=1):
        server.files[f"/dir/{name}.grib2"] = fake_message(i)

    class Folder(HerbieModel):
        MODEL_NAME = "FOLDER"

        def _build_sources(self):
            pattern = r"(?P<variable>[A-Z]+)_(?P<level>\w+)\.grib2"
            return {"main": DirectorySource(server.url + "/dir/", pattern)}

    H = Folder("2026-12-22", save_dir=fake.save_dir, verbose=False)
    df = H.inventory()
    assert df.height == 3
    table = df.filter(TMP)
    assert H.inventory(table).height == 2
    assert table.download().stat().st_size == 400


def packed_model(fake, options=None):
    """Return a model with two fields in one message, and one on its own."""
    fake.server.files["/packed"] = fake_message(1, 300) + fake_message(2, 200)
    fake.server.files["/packed.idx"] = (
        b"1.1:0:d=2026122212:UGRD:10 m above ground:6 hour fcst:\n"
        b"1.2:0:d=2026122212:VGRD:10 m above ground:6 hour fcst:\n"
        b"2:300:d=2026122212:TMP:surface:6 hour fcst:"
    )

    class Packed(HerbieModel):
        MODEL_NAME = "PACKED"
        PARAMS: ClassVar[dict] = options or {}

        def _build_sources(self):
            return {"main": GribSource(fake.server.url + "/packed")}

    return Packed


def test_fields_packed_in_one_message(fake):
    """The table has just the chosen field; the message is downloaded whole."""
    H = packed_model(fake)("2026-12-22 12:00", save_dir=fake.save_dir, verbose=False)
    df = H.inventory()
    for name, size in {"VGRD": 300, "TMP": 200}.items():
        table = df.filter(variable=name)
        assert H.inventory(table)["variable"].to_list() == [name]
        assert table.download().stat().st_size == size
    both = df.filter(pl.col("variable") != "UGRD")
    assert H.inventory(both)["variable"].to_list() == ["VGRD", "TMP"]


def test_several_steps_in_one_file(fake):
    """Rows are about the step that they were listed for."""
    H = packed_model(fake)(
        "2026-12-22 12:00", [0, 6], save_dir=fake.save_dir, verbose=False
    )
    table = H.inventory().filter(step=6)
    assert H.inventory(table)["step"].to_list() == [6, 6, 6]


def test_unique_fields_are_kept_in_the_table(two_steps):
    """A table of unique fields is downloaded as it is shown."""
    table = two_steps.inventory(unique_fields=True).filter(TMP)
    assert len(table.download()) == 2


def test_wrong_tables_are_refused(fake, ncep_file, two_steps):
    """The message says what to do instead."""
    H = fake.ncep()
    df = H.inventory()
    with pytest.raises(ValueError, match="no column 'start_byte'"):
        df.select("source", "variable").download()
    with pytest.raises(DataNotFoundError, match="no rows"):
        df.filter(variable="nothing").download()
    with pytest.raises(DataNotFoundError, match="no rows"):
        two_steps.download(two_steps.inventory().clear())
    with pytest.raises(ValueError, match="other files"):
        H.download(two_steps.inventory())
    with pytest.raises(ValueError, match="other files"):
        two_steps[:1][0].inventory(df)
    with pytest.raises(ValueError, match="not in the inventory"):
        H.download(df.with_columns(pl.col("start_byte") + 1))
    with pytest.raises(TypeError, match="table.filter"):
        H.download([df, "TMP"])
    with pytest.raises(TypeError, match="collect"):
        H.download(df.lazy())
    with pytest.raises(ValueError, match=r"H\.download\(table\)"):
        df.clear().download()
