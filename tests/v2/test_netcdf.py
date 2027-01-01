"""Models with NetCDF files: listing, reading parts, and joining."""

from __future__ import annotations

import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import unquote

import polars as pl
import pytest

np = pytest.importorskip("numpy")
xr = pytest.importorskip("xarray")
pytest.importorskip("h5netcdf", reason="NetCDF models need the [netcdf] extra")

from herbie.v2 import (
    DataNotFoundError,
    DownloadError,
    HerbieCollection,
    SourceUnavailableError,
)
from herbie.v2 import cli as command
from herbie.v2._hdf5 import BLOCK, join_ranges
from herbie.v2._netcdf import NetCDFCollection, NetCDFModel, selection_key
from herbie.v2._sources import BucketSource

RUN = datetime(2026, 12, 22, 12)
LAT = np.arange(-90.0, 90.1, 10)
LON = np.arange(0.0, 360, 10)


def as_bytes(ds: Any, folder: Path, **encoding: Any) -> bytes:
    """Return a Dataset as a NetCDF-4 file."""
    path = folder / "made.nc"
    ds.to_netcdf(path, engine="h5netcdf", encoding=encoding)
    return path.read_bytes()


def field(name: str, values: Any, dims: tuple, coords: dict, **attrs: Any) -> Any:
    """Return a Dataset with one variable."""
    return xr.Dataset({name: (dims, values.astype("float32"), attrs)}, coords)


@pytest.fixture
def grid(server, tmp_path) -> type[NetCDFModel]:
    """Publish a model with one file for each variable and step."""

    class Grid(NetCDFModel):
        """One time in each file."""

        MODEL_NAME = "GRID"
        MODEL_DESCRIPTION = "Fake NetCDF model"

        def _build_sources(self):
            return {
                "main": BucketSource(
                    bucket=f"{server.url}/bucket",
                    prefix=f"{self.date:%Y%m%d%H}/f{self.step:03d}-",
                    file_pattern=r"f\d+-(?P<variable>[a-z0-9_]+)\.nc",
                )
            }

    for step in (0, 1, 2):
        time = {"time": RUN + timedelta(hours=step)}
        flat = LAT[:, None] + LON[None, :] / 1000 + step * 1000
        pressure = np.array([100000.0, 50000.0])
        high = flat[None] + pressure[:, None, None]
        ll = {"latitude": LAT, "longitude": LON}
        folder = f"/bucket/2026122212/f{step:03d}-"
        server.files[folder + "t2m.nc"] = as_bytes(
            field("air_temperature", flat, ("latitude", "longitude"), ll | time),
            tmp_path,
        )
        levels = {"pressure": ("pressure", pressure, {"units": "Pa"})}
        server.files[folder + "t_plev.nc"] = as_bytes(
            field(
                "air_temperature",
                high,
                ("pressure", "latitude", "longitude"),
                levels | ll | time,
            ),
            tmp_path,
            air_temperature={"chunksizes": (1, 5, 6), "zlib": True},
        )
    server.files["/bucket/2026122212/f000-readme.txt"] = b"no"
    return Grid


@pytest.fixture
def many(server, tmp_path) -> type[NetCDFModel]:
    """Publish a model with 48 hours in one file."""

    class Many(NetCDFModel):
        """Many times in each file."""

        MODEL_NAME = "MANY"
        REMOTE_READ = True
        PARAMS: ClassVar[dict] = {}

        def _time_dims(self):
            return "time", None

        def _build_sources(self):
            return {
                "main": BucketSource(
                    bucket=f"{server.url}/bucket",
                    prefix="many/",
                    file_pattern=r"(?P<variable>\w+)\.nc",
                )
            }

    times = [RUN + timedelta(hours=h) for h in range(48)]
    values = np.arange(48)[:, None, None] * 1000 + LAT[None, :, None] + LON / 1000
    ds = field(
        "VAR_2T",
        values,
        ("time", "latitude", "longitude"),
        {"time": times, "latitude": LAT, "longitude": LON},
        units="K",
    )
    server.files["/bucket/many/2t.nc"] = as_bytes(
        ds, tmp_path, VAR_2T={"chunksizes": (10, 5, 6), "zlib": True}
    )
    return Many


@pytest.fixture
def options(tmp_path) -> dict[str, Any]:
    """Return arguments for every object."""
    return {"save_dir": tmp_path / "data", "verbose": False}


def test_the_inventory_has_a_row_for_each_file(grid, options, server):
    """Files that do not fit the pattern are left out."""
    H = grid(RUN, **options)
    df = H.inventory()
    assert df["variable"].to_list() == ["t2m", "t_plev"]
    assert df["source"][0] == f"{server.url}/bucket/2026122212/f000-t2m.nc"
    assert H.contents().to_polars()["fields"].to_list() == [1, 1]
    assert H
    assert H.file_source == "main"


def test_xarray_uses_the_names_of_the_grib_models(grid, options):
    """Variables are called as in the inventory."""
    ds = grid(RUN, step=1, **options).xarray(":t_plev:")
    assert ds["t_plev"].dims == ("isobaricInhPa", "latitude", "longitude")
    assert ds["isobaricInhPa"].values.tolist() == [1000, 500]
    assert ds["valid_time"].values == np.datetime64("2026-12-22T13", "ns")
    assert ds["time"].values == np.datetime64("2026-12-22T12", "ns")
    assert float(ds["t_plev"].sel(isobaricInhPa=500, latitude=0, longitude=0)) == 51000


def test_different_levels_give_a_tree(grid, options):
    """The same grid with other dimensions fits in one Dataset."""
    ds = grid(RUN, **options).xarray("t")
    assert set(ds.data_vars) == {"t2m", "t_plev"}


def test_download_gives_a_list_of_the_original_files(grid, options, server):
    """They are saved like in the bucket and are not downloaded twice."""
    H = grid(RUN, **options)
    paths = H.download(":t2m:")
    assert paths == [options["save_dir"] / "bucket/2026122212/f000-t2m.nc"]
    assert paths[0].read_bytes() == server.files["/bucket/2026122212/f000-t2m.nc"]
    before = len(server.requests)
    assert H.download(":t2m:") == paths
    assert len(server.requests) == before


def test_saved_files_can_be_read_without_the_server(grid, options, server):
    """It says that the list may not be complete."""
    grid(RUN, **options).download(":t2m:")
    server.faults["/bucket/"] = ["503"] * 50
    with pytest.warns(UserWarning, match="downloaded before"):
        ds = grid(RUN, **options).xarray(":t2m:")
    assert "t2m" in ds


def test_sel_reads_only_a_part(grid, options, server):
    """The whole file is not downloaded, and a second download is free."""
    H = grid(RUN, **options)
    sel = {"level": 500, "latitude": slice(0, 20), "longitude": slice(-20, 10)}
    ds = H.xarray(":t_plev:", sel=sel)
    assert ds["longitude"].values.tolist() == [-20, -10, 0, 10]
    assert ds["latitude"].values.tolist() == [0, 10, 20]
    assert np.allclose(
        ds["t_plev"].sel(latitude=10), 50010 + np.array([340, 350, 0, 10]) / 1000
    )
    assert not options["save_dir"].exists()

    (path,) = H.download(":t_plev:", sel=sel)
    assert "__subset-" in path.name
    with xr.open_dataset(path, engine="h5netcdf", decode_timedelta=True) as saved:
        assert np.array_equal(saved["t_plev"], ds["t_plev"])
    before = len(server.requests)
    H.download(":t_plev:", sel=sel)
    assert len(server.requests) == before


@pytest.mark.parametrize(
    ("sel", "message"),
    [
        ({"level": 700}, "no isobaricInhPa 700, only: 500, 1000"),
        ({"height": 10}, "no 'height'"),
        ({"member": 1}, "no 'member'"),
        ({"latitude": 99}, "outside the grid"),
        ({"latitude": slice(3, 4)}, "inside that range"),
        ({"latitude": slice(0, 40, 2)}, "step"),
    ],
)
def test_wrong_selections_say_what_is_possible(grid, options, sel, message):
    """Levels must exist, and places must be on the grid."""
    with pytest.raises(ValueError, match=message):
        grid(RUN, **options).xarray(":t_plev:", sel=sel)


@pytest.mark.parametrize("longitude", [-10, 350, 352.0])
def test_longitudes_can_be_written_both_ways(grid, options, longitude):
    """The result has the way in which it was asked."""
    ds = grid(RUN, **options).xarray(
        ":t2m:", sel={"latitude": 0, "longitude": longitude}
    )
    assert float(ds["t2m"]) == pytest.approx(0.35)
    assert float(ds["longitude"]) == (-10 if longitude < 0 else 350)


def test_a_box_can_cross_the_end_of_the_grid(grid, options):
    """From 340 east to 20 east is 40 degrees, not 320."""
    ds = grid(RUN, **options).xarray(":t2m:", sel={"longitude": slice(340, 20)})
    assert ds["longitude"].values.tolist() == [340, 350, 360, 370, 380]


def test_several_steps_become_a_dimension(grid, options):
    """In order, even if they were not asked so."""
    H = grid(RUN, step=[2, 0, 1], **options)
    assert isinstance(H, NetCDFCollection)
    ds = H.xarray(":t2m:")
    assert ds["t2m"].dims == ("step", "latitude", "longitude")
    assert ds["t2m"].sel(latitude=0, longitude=0).values.tolist() == [0, 1000, 2000]
    assert len(H.download(":t2m:")) == 3


def test_missing_files_are_reported(grid, options):
    """One of three steps does not exist."""
    H = grid(RUN, step=[0, 1, 9], **options)
    with pytest.warns(UserWarning, match="F09"):
        assert H.xarray(":t2m:").sizes["step"] == 2
    with pytest.raises(DataNotFoundError):
        H.xarray(":t2m:", errors="raise")


def test_a_file_that_appears_later_is_found(grid, options, server):
    """An empty listing is not remembered."""
    file = server.files.pop("/bucket/2026122212/f001-t2m.nc")
    other = server.files.pop("/bucket/2026122212/f001-t_plev.nc")
    H = grid(RUN, step=1, **options)
    assert not H
    with pytest.raises(DataNotFoundError):
        H.inventory()
    server.files["/bucket/2026122212/f001-t2m.nc"] = file
    assert H
    assert H.inventory().height == 1
    assert other


def test_many_hours_are_read_from_one_file(many, options, server):
    """The file is opened once, and only the needed chunks are read."""
    hours = [RUN + timedelta(hours=h) for h in (3, 20, 21)]
    ds = many(hours, **options).xarray(":2t:", sel={"latitude": 10, "longitude": 20})
    assert ds["2t"].values.tolist() == pytest.approx([3010.02, 20010.02, 21010.02])
    assert ds["time"].values.tolist() == [
        int((h - datetime(1970, 1, 1)).total_seconds() * 1e9) for h in hours
    ]
    assert sum("list-type" in path for _, path, _ in server.requests) == 1


@pytest.mark.parametrize("up", ["../../..", "%2e%2e/%2e%2e/%2e%2e"])
def test_a_list_cannot_lead_to_another_folder(grid, options, server, tmp_path, up):
    """Only the last part of a name in a bucket is compared with the pattern."""
    good = "/bucket/2026122212/f001-"
    name = f"{good}/{up}/../../evil/f001-t.nc"
    for path in [path for path in server.files if path.startswith(good)]:
        del server.files[path]
    server.files[name] = server.files[unquote(name)] = b"evil"
    with pytest.raises(ValueError, match="outside"):
        grid(RUN, step=1, **options).download()
    assert not list(tmp_path.rglob("f001-t.nc"))


def test_an_hour_is_saved_and_not_the_whole_file(many, options):
    """The original can be downloaded if somebody wants it."""
    H = many(RUN, **options)
    (path,) = H.download(":2t:")
    assert path.name == "2t__20261222T1200.f000.nc"
    with xr.open_dataset(path, engine="h5netcdf", decode_timedelta=True) as ds:
        assert ds["2t"].dims == ("latitude", "longitude")
    (whole,) = H.download(":2t:", whole=True)
    assert whole.name == "2t.nc"


def test_a_time_that_is_not_in_the_file(many, options):
    """The name of a file can promise more than it has."""
    with pytest.raises(DataNotFoundError, match="does not have"):
        many(RUN + timedelta(days=9), **options).xarray(":2t:")


def test_broken_connections_are_tried_again(many, options, server):
    """Also in the middle of an answer."""
    server.faults["/bucket/many/2t.nc"] = ["drop", "503", "drop"]
    ds = many(RUN, **options).xarray(":2t:")
    assert float(ds["2t"].sel(latitude=0, longitude=0)) == 0


def test_a_server_without_ranges(many, options, server):
    """Reading would take the whole file each time."""
    server.faults["/bucket/many/2t.nc"] = ["ignore-range"] * 9
    with pytest.raises(DownloadError, match="parts of files"):
        many(RUN, **options).xarray(":2t:")


@pytest.mark.parametrize(
    ("start", "message"), [(b"CDF\x01", "classic NetCDF"), (b"<html>", "not a NetCDF")]
)
def test_other_formats_are_refused(many, options, server, start, message):
    """The message says what to do."""
    server.files["/bucket/many/2t.nc"] = start + bytes(200)
    with pytest.raises(DownloadError, match=message):
        many(RUN, **options).xarray(":2t:")


def test_a_server_that_is_down(grid, options, server):
    """It is not the same as a missing file."""
    server.faults["/bucket/"] = ["503"] * 50
    with pytest.raises(SourceUnavailableError):
        grid(RUN, **options).inventory()


@pytest.mark.parametrize("name", ["write_to", "partition_by", "engine"])
def test_options_for_grib_are_refused(grid, options, name):
    """And say what to do instead."""
    with pytest.raises(ValueError, match="GRIB"):
        grid(RUN, **options).download(":t2m:", **{name: "x"})
    with pytest.raises(ValueError, match="GRIB"):
        grid(RUN, **options).xarray(":t2m:", **{name: "x"})


def test_too_much_needs_a_search(grid, options, monkeypatch):
    """Nobody wants 20 GB by accident."""
    monkeypatch.setattr("herbie.v2._netcdf.MOST", 10)
    with pytest.raises(ValueError, match="which variables"):
        grid(RUN, **options).xarray()
    assert grid(RUN, **options).xarray(".")


def test_a_projected_grid_gets_latitude_and_longitude(server, tmp_path, options):
    """A place, or a box, can be chosen by them."""
    pytest.importorskip("pyproj")

    class Projected(NetCDFModel):
        """On the grid of the UKV."""

        MODEL_NAME = "PROJECTED"

        def _build_sources(self):
            return {
                "main": BucketSource(
                    f"{server.url}/bucket", "p/", r"(?P<variable>\w+)\.nc"
                )
            }

    axis = np.arange(-500e3, 501e3, 50e3)
    ds = xr.Dataset(
        {
            "wind": (
                ("projection_y_coordinate", "projection_x_coordinate"),
                np.arange(441.0).reshape(21, 21),
                {"grid_mapping": "laea"},
            ),
            "laea": (
                (),
                0,
                {
                    "grid_mapping_name": "lambert_azimuthal_equal_area",
                    "latitude_of_projection_origin": 54.9,
                    "longitude_of_projection_origin": -2.5,
                    "semi_major_axis": 6378137.0,
                    "semi_minor_axis": 6356752.314140356,
                    "false_easting": 0.0,
                    "false_northing": 0.0,
                },
            ),
        },
        {"projection_y_coordinate": axis, "projection_x_coordinate": axis},
    )
    server.files["/bucket/p/wind.nc"] = as_bytes(ds, tmp_path)
    H = Projected(RUN, **options)
    ds = H.xarray(":wind:")
    middle = ds.sel(x=0, y=0)
    assert float(middle["latitude"]) == pytest.approx(54.9)
    assert float(middle["longitude"]) == pytest.approx(-2.5)
    point = H.xarray(":wind:", sel={"latitude": 54.9, "longitude": -2.5})
    assert float(point["wind"]) == 220
    box = H.xarray(
        ":wind:", sel={"latitude": slice(54, 56), "longitude": slice(-4, -1)}
    )
    assert 1 < box.sizes["x"] < 10
    with pytest.raises(ValueError, match="outside"):
        H.xarray(":wind:", sel={"latitude": 0, "longitude": 0})
    with pytest.raises(ValueError, match="together"):
        H.xarray(":wind:", sel={"latitude": 55})
    pytest.importorskip("metpy")
    pytest.importorskip("cartopy")
    import herbie  # noqa: F401

    crs = ds.herbie.crs
    x, y = crs.transform_point(-2.5, 54.9, crs.as_geodetic())
    assert (x, y) == pytest.approx((0, 0), abs=1e-3)


def test_the_same_name_on_other_levels_is_kept_apart(server, tmp_path, options):
    """As the geopotential of ERA5, which two products have."""

    class Products(NetCDFModel):
        """Two products with the same variable."""

        MODEL_NAME = "PRODUCTS"
        PARAMS: ClassVar[dict] = {"product": {"default": "a", "valid": ["a", "b"]}}

        def _build_sources(self):
            product = self.params["product"]
            return {
                "main": BucketSource(
                    f"{server.url}/bucket",
                    f"{product}/",
                    r"(?P<variable>\w+)\.nc",
                    lambda groups: groups | {"level": product},
                )
            }

    for number, product in enumerate("ab"):
        ds = field("z", np.full((2, 2), number), ("latitude", "longitude"), {})
        ds = ds.assign_coords(latitude=[0, 1], longitude=[0, 1])
        server.files[f"/bucket/{product}/z.nc"] = as_bytes(ds, tmp_path)
    tree = Products(RUN, product=["a", "b"], **options).xarray(":z:")
    assert [float(node["z"].max()) for node in tree.leaves] == [0, 1]


def test_rows_of_the_inventory_choose_files(grid, options):
    """As for the other models."""
    H = grid(RUN, step=[0, 1], **options)
    few = H.inventory().filter(pl.col("variable") == "t2m")
    assert few.height == 2
    assert len(few.download()) == 2
    assert set(few.xarray().data_vars) == {"t2m"}
    assert set(H[0].inventory(":t2m:").xarray().data_vars) == {"t2m"}


def test_grib_only_methods_say_so(grid, options, tmp_path):
    """There is nothing to scan and nothing to join."""
    H = grid(RUN, **options)
    with pytest.raises(ValueError, match="NetCDF"):
        H.scan()
    with pytest.raises(ValueError, match="to_netcdf"):
        H.write_grib(tmp_path / "x.grib2", ":t2m:")


def test_a_collection_of_objects_is_the_right_kind(grid, options):
    """Also if it is made by hand."""
    objects = [grid(RUN, step=step, **options) for step in (0, 1)]
    assert isinstance(HerbieCollection(objects), NetCDFCollection)


def test_the_views_do_not_ask_the_server(grid, options, server):
    """They are shown at every step in a notebook."""
    H = grid(RUN, **options)
    before = len(server.requests)
    assert "GRID" in repr(H) + H._repr_html_()
    assert len(server.requests) == before
    H.download(":t2m:")
    assert "f000-t2m.nc" in H._repr_html_()


def test_the_command_prints_every_file(grid, options, monkeypatch, capsys, tmp_path):
    """``--sel`` gets a part of them."""
    monkeypatch.setattr(command, "_find_model", lambda name: (grid, {}))
    common = ["-m", "grid", "-d", "2026-12-22 12:00"]
    assert command.main(["data", *common]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 2
    save = ["download", *common, "--subset", ":t_plev:", "-o", str(tmp_path / "cli")]
    assert command.main([*save, "--sel", "level=500", "latitude=0:20"]) == 0
    (path,) = capsys.readouterr().out.splitlines()
    assert Path(path).is_file()
    assert command.main([*save, "--sel", "level=high"]) == 2


def test_selections_have_a_code_that_is_always_the_same():
    """The order and the type of the numbers do not matter."""
    one = selection_key({"level": 500, "latitude": slice(1, 2)})
    assert one == selection_key({"latitude": slice(1.0, 2.0), "level": np.int64(500)})
    assert one != selection_key({"level": 500, "latitude": slice(1, 3)})


def test_close_ranges_are_read_together():
    """One request is faster than two small ones."""
    assert join_ranges([(0, 10), (20, 30), (BLOCK * 2, BLOCK * 3)]) == [
        (0, 30),
        (BLOCK * 2, BLOCK * 3),
    ]


def test_python_ends_normally_after_reading(many, options, tmp_path, server):
    """HDF5 can crash at the end if a file was left open."""
    code = f"""
from herbie.v2._hdf5 import open_hdf5
with open_hdf5({server.url + "/bucket/many/2t.nc"!r}) as f:
    f.prefetch("VAR_2T", [[0], [0], [0]])
    print(float(f.file._h5file["VAR_2T"][0, 0, 0]))
"""
    done = subprocess.run(
        [sys.executable, "-c", code],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert (done.returncode, done.stdout.strip()) == (0, "-90.0"), done.stderr
