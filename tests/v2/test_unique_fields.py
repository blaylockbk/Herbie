"""Fields that the files of several products have in common."""

from __future__ import annotations

import inspect
from typing import ClassVar

import polars as pl
import pytest

from herbie.v2 import HerbieCollection, HerbieModel
from herbie.v2._sources import EccodesGribSource, GribSource

from .conftest import fake_message

SFC = [
    ("TMP", "2 m above ground", 1, 3000),
    ("TMP", "500 mb", 2, 4000),
    ("UGRD", "250 mb", 3, 5000),  # Another value than in the pressure file.
    ("HAIL", "surface", 4, 190),  # The same everywhere.
    ("HGT", "500 mb", 5, 2500),
    ("SBT", "top of atmosphere", 6, 6000),
]
PRS = [
    ("RH", "500 mb", 7, 2000),
    ("TMP", "500 mb", 2, 4000),
    ("UGRD", "250 mb", 8, 4500),
    ("HAIL", "surface", 4, 190),
    ("HGT", "500 mb", 5, 2500),
    ("TMP", "2 m above ground", 1, 3000),
    ("SBT", "top of atmosphere", 6, 6000),
]
COARSE = [
    ("TMP", "2 m above ground", 11, 1500),
    ("TMP", "500 mb", 12, 1600),
    ("HGT", "500 mb", 5, 2500),  # One size is equal by chance.
    ("HAIL", "surface", 4, 190),
    ("SBT", "top of atmosphere", 13, 1700),
]


@pytest.fixture
def products(fake):
    """Return a model with two products on one grid and one on another."""
    server = fake.server

    def publish(name, fields, step):
        lines, body = [], b""
        for i, (variable, level, number, size) in enumerate(fields, start=1):
            lines.append(
                f"{i}:{len(body)}:d=2026122212:{variable}:{level}:{step} hour fcst:"
            )
            body += fake_message(number, size)
        server.files[f"/{name}.f{step:02d}"] = body
        server.files[f"/{name}.f{step:02d}.idx"] = "\n".join(lines).encode()

    for step in (0, 6):
        publish("sfc", SFC, step)
        publish("prs", PRS, step)
        publish("coarse", COARSE, step)

    class Products(HerbieModel):
        MODEL_NAME = "PRODUCTS"
        PARAMS: ClassVar[dict] = {
            "product": {"default": "sfc", "valid": ["sfc", "prs", "coarse"]}
        }

        def _build_sources(self):
            name = f"{self.params['product']}.f{self.step:02d}"
            return {"main": GribSource(f"{server.url}/{name}")}

    def make(product, step=6, **kwargs):
        options = {"save_dir": fake.save_dir, "verbose": False} | kwargs
        return Products("2026-12-22 12:00", step, product=product, **options)

    return make


def fields(df: pl.DataFrame, product: str) -> list[str]:
    """Return the variable and level of the fields from one product."""
    rows = df.filter(pl.col("product") == product)
    return (rows["variable"] + " " + rows["level"]).to_list()


def test_the_product_is_a_column(products):
    """All fields are shown unless you ask for something else."""
    df = products(["sfc", "prs"]).inventory()
    assert df["product"].to_list() == ["sfc"] * len(SFC) + ["prs"] * len(PRS)


def test_repeated_fields_are_left_out(products):
    """The first product keeps them; other values are another field."""
    H = products(["sfc", "prs"])
    df = H.inventory(unique_fields=True)
    assert len(fields(df, "sfc")) == len(SFC)
    assert fields(df, "prs") == ["RH 500 mb", "UGRD 250 mb"]

    df = products(["prs", "sfc"]).inventory(unique_fields=True)
    assert len(fields(df, "prs")) == len(PRS)
    assert fields(df, "sfc") == ["UGRD 250 mb"]


def test_products_on_other_grids_keep_everything(products):
    """Small or accidental equal sizes do not make two files alike."""
    df = products(["sfc", "coarse"]).inventory(unique_fields=True)
    assert df.height == len(SFC) + len(COARSE)


def test_a_field_is_only_left_out_if_the_other_one_was_selected(products):
    """A search never loses a field that is in just one selected file."""
    H = products(["sfc", "prs"])
    only = H.inventory(pl.col("product") == "prs", unique_fields=True)
    assert only.height == len(PRS)


def test_a_narrow_search_gives_the_same_answer(products):
    """The whole files are compared, however few fields are selected."""
    H = products(["sfc", "prs"])
    df = H.inventory("HAIL|UGRD", unique_fields=True)
    assert fields(df, "sfc") == ["UGRD 250 mb", "HAIL surface"]
    assert fields(df, "prs") == ["UGRD 250 mb"]


def test_other_lead_times_are_other_fields(products):
    """Only files for the same run and step are compared."""
    H = products(["sfc", "prs"], step=[0, 6])
    df = H.inventory(unique_fields=True)
    assert df.height == 2 * (len(SFC) + 2)
    assert products(["sfc"], step=[0, 6]).inventory(unique_fields=True).height == 12


def test_the_size_of_the_last_field_is_looked_up(products, server):
    """An index does not tell where the last field ends."""
    H = products(["sfc", "prs"])
    H.inventory()
    assert not server.count("HEAD")
    H.inventory(unique_fields=True)
    H.inventory(unique_fields=True)
    assert server.count("HEAD") == {"/sfc.f06": 1, "/prs.f06": 1}


def test_a_field_of_unknown_size_is_kept(products, server):
    """Without an answer, showing a field twice is better than losing it."""
    server.faults = {f"/{name}.f06": ["503"] * 9 for name in ("sfc", "prs")}
    df = products(["sfc", "prs"]).inventory(unique_fields=True)
    assert "SBT top of atmosphere" in fields(df, "prs")
    assert "TMP 500 mb" not in fields(df, "prs")


def test_each_field_is_written_once(products, tmp_path):
    """The new file has the bytes of every different field."""
    H = products(["sfc", "prs"])
    path = H.write_grib(tmp_path / "all.grib2", unique_fields=True)
    messages = SFC + [PRS[0], PRS[2]]
    assert path.read_bytes() == b"".join(fake_message(*m[2:]) for m in messages)


def test_each_field_is_downloaded_once(products, server, tmp_path):
    """Whole files stay whole, and what was downloaded is used again."""
    H = products(["sfc", "prs"])
    whole, part = H.download(unique_fields=True)
    assert whole.name == "sfc.f06"
    assert whole.read_bytes() == server.files["/sfc.f06"]
    assert part.read_bytes() == fake_message(7, 2000) + fake_message(8, 4500)

    server.requests.clear()
    path = H.write_grib(tmp_path / "all.grib2", unique_fields=True)
    assert path.read_bytes() == whole.read_bytes() + part.read_bytes()
    assert not server.count("GET")


def test_a_file_with_nothing_new_is_not_downloaded(products, server):
    """Only the product with the field is asked for it."""
    paths = products(["sfc", "prs"]).download("TMP:500 mb", unique_fields=True)
    assert len(paths) == 1
    assert not server.count("GET")["/prs.f06"]


def test_fields_in_one_message_stay_together(fake):
    """U and V in one message cannot be separated, so both are kept or neither."""
    server = fake.server
    both = [("UGRD", 0), ("VGRD", 0), ("TMP", 3000)]

    def index(rows):
        return "\n".join(
            f"{n}:{start}:d=2026122212:{name}:10 m above ground:6 hour fcst:"
            for n, (name, start) in rows
        ).encode()

    body = fake_message(1, 3000) + fake_message(2, 2000)
    for name in ("a", "b"):
        server.files[f"/{name}"] = body
        server.files[f"/{name}.idx"] = index(
            zip(("1.1", "1.2", "2"), both, strict=True)
        )
    # The second file calls one of the two fields something else.
    server.files["/b.idx"] = server.files["/b.idx"].replace(b"VGRD", b"GUST")

    class Packed(HerbieModel):
        MODEL_NAME = "PACKED"
        PARAMS: ClassVar[dict] = {"product": {"default": "a", "valid": ["a", "b"]}}

        def _build_sources(self):
            return {"main": GribSource(f"{server.url}/{self.params['product']}")}

    H = Packed(
        "2026-12-22 12:00", 6, product=["a", "b"], save_dir=fake.save_dir, verbose=False
    )
    df = H.inventory(unique_fields=True)
    assert df.filter(product="b")["variable"].to_list() == ["UGRD", "GUST"]
    assert H.inventory("UGRD", unique_fields=True).height == 1


def test_indexes_with_other_kinds_of_lead_times(fake):
    """One product with an index of NOAA and one of ecCodes fit in one table."""
    fake.add_ncep("/mixed/noaa")
    fake.add_ecmwf("/mixed/ec.grib2")
    url = fake.server.url

    class Mixed(HerbieModel):
        MODEL_NAME = "MIXED"
        PARAMS: ClassVar[dict] = {
            "product": {"default": "noaa", "valid": ["noaa", "ec"]}
        }

        def _build_sources(self):
            if self.params["product"] == "noaa":
                return {"main": GribSource(f"{url}/mixed/noaa")}
            return {"main": EccodesGribSource(f"{url}/mixed/ec.grib2")}

    H = Mixed(
        "2026-12-22 12:00",
        6,
        product=["noaa", "ec"],
        save_dir=fake.save_dir,
        verbose=False,
    )
    for unique in (False, True):
        df = H.inventory(unique_fields=unique)
        assert df["forecast_time"].to_list() == ["6 hour fcst"] * 5 + ["6h"] * 3


def test_the_number_of_fields_left_out_is_told(products, capfd):
    """With verbose, you see that something is missing."""
    products(["sfc", "prs"], verbose=True).inventory(unique_fields=True)
    out, err = capfd.readouterr()
    assert "Left out 5 fields" in " ".join((out + err).split())


def test_one_product_can_be_given_too(products, tmp_path):
    """The same code works with one product and with several."""
    for H in (products("sfc"), products(["sfc"])):
        assert H.inventory(unique_fields=True).height == len(SFC)
        assert len(H.contents(unique_fields=True)) == 5
        H.download("TMP", unique_fields=True)
        path = tmp_path / f"{type(H).__name__}.grib2"
        assert H.write_grib(path, "TMP", unique_fields=True) == path


@pytest.mark.parametrize(
    "name", ["inventory", "contents", "download", "write_grib", "xarray"]
)
def test_every_method_has_the_argument(name):
    """Editors take several files for a single object, and look there."""
    for owner in (HerbieModel, HerbieCollection):
        assert "unique_fields" in inspect.signature(getattr(owner, name)).parameters
