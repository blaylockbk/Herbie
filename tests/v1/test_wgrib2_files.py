"""Tests of the wgrib2 wrapper with the real wgrib2, on small GRIB files.

They are skipped if wgrib2 is not installed. ecCodes reads the results, so that
wgrib2 is not the one that checks its own work.
"""

from datetime import datetime

import eccodes
import numpy as np
import pytest

from herbie.wgrib2 import _pair, wgrib2

from .. import fake_grib

pytestmark = pytest.mark.skipif(wgrib2.wgrib2 is None, reason="wgrib2 is not installed")

RUN = datetime(2024, 1, 1, 6)
BOX = (-110, -90, 30, 45)

# A rotated file has to be told apart from one that was only marked as rotated,
# so U and V are not the same everywhere.
U = fake_grib.Field(
    "UGRD:10 m above ground",
    fake_grib.UGRD_10M.ecmwf,
    fake_grib.UGRD_10M.keys,
    lambda lat, lon: 3 + lat / 10,
)
V = fake_grib.VGRD_10M
GRID_WINDS = fake_grib.HRRR_GRID | {"uvRelativeToGrid": 1}


def read(path):
    """Return the fields of a file, by the name that ecCodes has for them."""
    fields = {}
    with open(path, "rb") as file:
        while (h := eccodes.codes_grib_new_from_file(file)) is not None:
            eccodes.codes_set(h, "missingValue", -9999)
            values = eccodes.codes_get_values(h)
            name = eccodes.codes_get(h, "shortName")
            fields[name, eccodes.codes_get(h, "level")] = {
                "lat": eccodes.codes_get_array(h, "latitudes"),
                "lon": (eccodes.codes_get_array(h, "longitudes") + 180) % 360 - 180,
                "values": np.where(values == -9999, np.nan, values),
                "packing": eccodes.codes_get(h, "packingType"),
                "bytes": eccodes.codes_get_message(h),
            }
            eccodes.codes_release(h)
    return fields


def write(path, messages):
    """Write a GRIB file."""
    path.write_bytes(b"".join(messages))
    return path


@pytest.fixture
def hrrr(tmp_path):
    """Return a file with the map projection and grid-relative winds of the HRRR."""
    fields = (fake_grib.TMP_2M, U, fake_grib.RH_2M, V, fake_grib.TMP_500)
    return write(
        tmp_path / "hrrr.grib2",
        fake_grib.grib_file(RUN, 6, grid=GRID_WINDS, fields=fields),
    )


@pytest.fixture
def globe(tmp_path):
    """Return a file with the whole world."""
    return write(
        tmp_path / "globe.grib2",
        fake_grib.grib_file(RUN, 6, grid=fake_grib.GLOBAL_GRID),
    )


def index_is_right(path):
    """Whether the index next to a file is the one that wgrib2 makes now."""
    index = path.with_name(f"{path.name}.idx")
    return index.read_text() == wgrib2.inventory(path)


def test_version():
    """It is a number, although wgrib2 exits with an error."""
    assert int(wgrib2.version.split(".")[0]) >= 2


class TestInventory:
    """Listing the fields of a file."""

    def test_match(self, hrrr):
        """It understands Python's regular expressions, as Herbie's search does."""
        found = wgrib2.inventory(hrrr, r":TMP:(?=2 m|500 mb)").splitlines()
        assert [i.split(":")[4] for i in found] == ["2 m above ground", "500 mb"]

    def test_nothing_matches(self, hrrr):
        """An empty result would become an empty file."""
        with pytest.raises(ValueError, match="No fields"):
            wgrib2.inventory(hrrr, ":SNOD:")

    def test_not_grib(self, tmp_path):
        """Wgrib2 has no error for this."""
        with pytest.raises(ValueError, match="no GRIB2 fields"):
            wgrib2.inventory(write(tmp_path / "x.grib2", [b"<html>"]))

    def test_missing_file(self, tmp_path):
        """Both for files and folders."""
        with pytest.raises(FileNotFoundError):
            wgrib2.create_inventory_file(tmp_path / "nothing")


class TestRegion:
    """Cropping to a box."""

    def test_values_and_places_are_the_same(self, hrrr):
        """Cropping never changes a value, and keeps all points in the box."""
        new = wgrib2.region(hrrr, BOX)

        assert new == hrrr.with_name("region_hrrr.grib2")
        assert index_is_right(new)
        before, after = read(hrrr), read(new)
        assert before.keys() == after.keys()
        for key, old in before.items():
            place = {
                (round(lat, 3), round(lon, 3)): value
                for lat, lon, value in zip(old["lat"], old["lon"], old["values"])
            }
            lats, lons = after[key]["lat"].round(3), after[key]["lon"].round(3)
            assert len(lats) < len(place)
            # wgrib2 calculates with 32 bits.
            expected = [place[point] for point in zip(lats, lons)]
            np.testing.assert_allclose(after[key]["values"], expected, rtol=2e-7)
            inside = {
                (lat, lon)
                for lat, lon in place
                if 30 <= lat <= 45 and -110 <= lon <= -90
            }
            assert inside
            assert inside <= set(zip(lats, lons))

    def test_same_packing(self, hrrr):
        """The option for this has no effect if it comes too late."""
        packed = hrrr.with_name("packed.grib2")
        wgrib2.run(hrrr, "-set_grib_type", "complex3", "-grib_out", packed)
        new = wgrib2.region(packed, BOX)
        assert {i["packing"] for i in read(new).values()} == {
            "grid_complex_spatial_differencing"
        }

    @pytest.mark.parametrize("box", [(10, 20, 30, 45), (-130, -128, 50, 51)])
    def test_outside_of_the_grid(self, hrrr, box):
        """Wgrib2 would write the whole grid instead, without an error."""
        with pytest.raises(ValueError, match="No grid points"):
            wgrib2.region(hrrr, box)
        assert [i.name for i in hrrr.parent.iterdir() if "hrrr" in i.name] == [
            hrrr.name
        ]

    @pytest.mark.parametrize(
        "box", [(170, -170, 0, 20), (170, 190, 0, 20), (-190, -170, 0, 20)]
    )
    def test_across_the_dateline(self, globe, box):
        """All ways to write this region mean the same."""
        lons = read(wgrib2.region(globe, box))["t", 500]["lon"]
        assert set(lons.round()) == {170, -180, -170}

    def test_whole_world(self, globe):
        """A region with everything is not one without any points."""
        new = read(wgrib2.region(globe, (-180, 180, -90, 90)))
        assert len(new["t", 500]["values"]) == 36 * 19

    @pytest.mark.parametrize("box", [(0, 10, 40, 30), (0, 400, 30, 40)])
    def test_not_a_region(self, globe, box):
        """The message says what the order is."""
        with pytest.raises(ValueError, match="lon_min, lon_max, lat_min, lat_max"):
            wgrib2.region(globe, box)

    def test_replace_the_original(self, hrrr):
        """With ``name=None``, the index also belongs to the new file."""
        size = hrrr.stat().st_size
        assert wgrib2.region(hrrr, BOX, name=None) == hrrr
        assert hrrr.stat().st_size < size
        assert index_is_right(hrrr)

    def test_without_an_index(self, hrrr):
        """An index of an older file with this name is removed."""
        old = hrrr.with_name("region_hrrr.grib2.idx")
        old.write_text("old")
        wgrib2.region(hrrr, BOX, create_idx=False)
        assert not old.exists()

    def test_folder(self, hrrr, globe):
        """Regions that were made before are not cropped again."""
        for _ in range(2):
            new = wgrib2.region(hrrr.parent, BOX)
            assert [i.name for i in new] == ["region_globe.grib2", "region_hrrr.grib2"]

    def test_hostile_name(self, hrrr, monkeypatch):
        """The name is never run by a shell (#561)."""
        monkeypatch.chdir(hrrr.parent)
        new = wgrib2.region(hrrr, BOX, name="z; touch pwned; ")
        assert new.name == "z; touch pwned; _hrrr.grib2"
        assert not (hrrr.parent / "pwned").exists()


class TestSubset:
    """Choosing fields."""

    def test_fields_are_copied(self, hrrr):
        """Without a region, not one byte changes."""
        new = wgrib2.subset(hrrr, ":TMP:")
        before, after = read(hrrr), read(new)
        assert list(after) == [("2t", 2), ("t", 500)]
        assert all(after[key]["bytes"] == before[key]["bytes"] for key in after)
        assert index_is_right(new)

    def test_fields_and_region(self, hrrr, tmp_path):
        """The folder of the output is made."""
        new = wgrib2.subset(
            hrrr, ":TMP:2 m", extent=BOX, output=tmp_path / "a" / "b.grib2"
        )
        assert new == tmp_path / "a" / "b.grib2"
        fields = read(new)
        assert list(fields) == [("2t", 2)]
        assert len(fields["2t", 2]["values"]) < len(read(hrrr)["2t", 2]["values"])

    def test_several_files(self, hrrr, globe, tmp_path):
        """A list gives a list, also if it has one file."""
        out = tmp_path / "out"
        new = wgrib2.subset([hrrr, globe], ":TMP:2 m", output=out)
        assert new == [out / "subset_hrrr.grib2", out / "subset_globe.grib2"]
        assert all(map(index_is_right, new))
        assert len(wgrib2.subset([hrrr], ":TMP:2 m")) == 1

    def test_names_that_collide(self, hrrr, tmp_path):
        """Files from two folders must not replace each other."""
        (tmp_path / "other").mkdir()
        other = write(tmp_path / "other" / hrrr.name, [hrrr.read_bytes()])
        with pytest.raises(ValueError, match="same name"):
            wgrib2.subset([hrrr, other], ":TMP:", output=tmp_path / "out")

    def test_original_is_safe(self, hrrr):
        """The output cannot be the file itself."""
        with pytest.raises(ValueError, match="original"):
            wgrib2.subset(hrrr, ":TMP:", output=hrrr)

    def test_nothing_asked(self, hrrr):
        """It would only be a copy."""
        with pytest.raises(ValueError, match="what to keep"):
            wgrib2.subset(hrrr)

    def test_failure_leaves_the_older_file(self, hrrr):
        """Nothing else is left behind either."""
        new = wgrib2.subset(hrrr, ":TMP:")
        content, names = new.read_bytes(), sorted(hrrr.parent.iterdir())
        with pytest.raises(ValueError, match="No grid points"):
            wgrib2.subset(hrrr, ":RH:", extent=(10, 20, 30, 45))
        assert new.read_bytes() == content
        assert sorted(hrrr.parent.iterdir()) == names


class TestCombine:
    """Joining files."""

    def test_order(self, hrrr, globe, tmp_path):
        """The files stay in the order of the list."""
        new = wgrib2.combine([globe, hrrr], tmp_path / "all.grib2", ":TMP:2 m")
        parts = [read(i)["2t", 2]["bytes"] for i in (globe, hrrr)]
        assert new.read_bytes() == b"".join(parts)
        assert index_is_right(new)

    def test_output_is_an_original(self, hrrr, globe):
        """Run twice in a folder, it would join its own result."""
        with pytest.raises(ValueError, match="original"):
            wgrib2.combine(hrrr.parent, globe)


class TestWinds:
    """Rotating vectors, and their speed and direction."""

    def rotated(self, path):
        """Rotate the winds of the HRRR without wgrib2."""
        fields = read(path)
        u, v = fields["10u", 10], fields["10v", 10]
        angle = np.deg2rad(np.sin(np.deg2rad(38.5)) * (u["lon"] + 97.5))
        return (
            np.cos(angle) * u["values"] + np.sin(angle) * v["values"],
            np.cos(angle) * v["values"] - np.sin(angle) * u["values"],
        )

    def test_vector_relative(self, hrrr, globe, capsys):
        """Both kinds are recognized."""
        assert wgrib2.vector_relative(hrrr) == {"winds(grid)"}
        assert wgrib2.vector_relative(globe) == {"winds(N/S)"}
        said = capsys.readouterr().out
        assert "All winds are grid-relative" in said
        assert "All winds are earth-relative" in said

    def test_earth_relative(self, hrrr):
        """U and V are rotated although RH is between them; the rest is copied."""
        new = wgrib2.earth_relative(hrrr)
        u, v = self.rotated(hrrr)
        before, after = read(hrrr), read(new)

        assert list(before) == list(after)
        np.testing.assert_allclose(after["10u", 10]["values"], u, atol=1e-3)
        np.testing.assert_allclose(after["10v", 10]["values"], v, atol=1e-3)
        np.testing.assert_allclose(after["10u", 10]["lon"], before["10u", 10]["lon"])
        for key in (("2t", 2), ("2r", 2), ("t", 500)):
            assert after[key]["bytes"] == before[key]["bytes"]
        assert wgrib2.vector_relative(new) == {"winds(N/S)"}
        assert index_is_right(new)

    def test_winds_are_first(self, tmp_path):
        """Wgrib2 misses the first field if it also gets the grid from the file."""
        path = write(
            tmp_path / "w.grib2",
            fake_grib.grib_file(RUN, 6, grid=GRID_WINDS, fields=(U, V)),
        )
        u, _ = self.rotated(path)
        new = read(wgrib2.earth_relative(path))
        np.testing.assert_allclose(new["10u", 10]["values"], u, atol=1e-3)

    def test_already_earth_relative(self, globe):
        """Then nothing changes."""
        assert wgrib2.earth_relative(globe).read_bytes() == globe.read_bytes()

    def test_missing_component(self, hrrr):
        """Wgrib2 would leave out U without an error."""
        alone = wgrib2.subset(hrrr, "UGRD|TMP")
        with pytest.raises(ValueError, match="one is missing"):
            wgrib2.earth_relative(alone)
        with pytest.raises(ValueError, match="one is missing"):
            wgrib2.regrid(alone, extent=BOX, spacing=1)

    def test_speed_and_direction(self, hrrr):
        """The direction is relative to the earth, also if the winds are not."""
        new = wgrib2.wind_speed_direction(hrrr)
        u, v = self.rotated(hrrr)
        fields = read(new)
        assert len(fields) == 2
        speed, direction = (i["values"] for i in fields.values())
        np.testing.assert_allclose(speed, np.hypot(u, v), atol=1e-3)
        expected = np.rad2deg(np.arctan2(-u, -v))
        # wgrib2 rounds the direction to whole degrees.
        assert np.abs((direction - expected + 180) % 360 - 180).max() < 0.51
        assert index_is_right(new)

    def test_no_winds(self, hrrr):
        """The message names the variables."""
        with pytest.raises(ValueError, match="UGRD and VGRD"):
            wgrib2.wind_speed_direction(hrrr, ":TMP:")

    def test_pairs(self):
        """Components belong together if everything else is the same."""
        lines = [
            "1:0:d=2024010106:VGRD:10 m above ground:anl:",
            "2:1:d=2024010106:UGRD:500 mb:anl:",
            "3:2:d=2024010106:UGRD:10 m above ground:anl:",
            "4:3:d=2024010106:UGRD:10 m above ground:1 hour fcst:",
        ]
        pairs, alone = _pair(lines)
        assert pairs == [(lines[2], lines[0])]
        assert alone == [lines[1], lines[3]]


class TestRegrid:
    """Interpolating to another grid."""

    def test_extent_and_spacing(self, hrrr):
        """The values are those of the functions that made the file."""
        new = wgrib2.regrid(hrrr, extent=BOX, spacing=2.5)
        fields = read(new)
        t = fields["2t", 2]
        assert sorted(set(t["lon"].round(4))) == [-110 + 2.5 * i for i in range(9)]
        assert sorted(set(t["lat"].round(4))) == [30 + 2.5 * i for i in range(7)]
        expected = fake_grib.TMP_2M.values(t["lat"], t["lon"])
        np.testing.assert_allclose(t["values"], expected, atol=0.1)
        assert wgrib2.vector_relative(new) == {"winds(N/S)"}
        assert index_is_right(new)

    def test_like(self, hrrr, globe):
        """The grid of another file."""
        new = read(wgrib2.regrid(globe, like=hrrr, match=":TMP:2 m"))["2t", 2]
        old = read(hrrr)["2t", 2]
        np.testing.assert_allclose(new["lon"], old["lon"], atol=1e-4)
        np.testing.assert_allclose(new["lat"], old["lat"], atol=1e-4)
        np.testing.assert_allclose(new["values"], old["values"], atol=0.1)

    def test_grid_in_the_words_of_wgrib2(self, globe):
        """And a method of interpolation that keeps the original values."""
        new = wgrib2.regrid(
            globe,
            grid=("latlon", "250:5:10", "30:3:10"),
            interpolation="neighbor",
            match=":TMP:2 m",
        )
        assert len(read(new)["2t", 2]["values"]) == 15

    def test_whole_world(self, globe):
        """The last column would be the first one again."""
        new = read(wgrib2.regrid(globe, extent=(0, 360, -90, 90), spacing=5))
        assert len(new["t", 500]["values"]) == 72 * 37

    def test_rows_that_go_backwards(self, hrrr, globe):
        """The files of the NBM are like this. Wgrib2 would leave out all fields."""
        h = eccodes.codes_new_from_message(
            fake_grib.message(fake_grib.TMP_2M, GRID_WINDS, RUN, 6)
        )
        values = eccodes.codes_get_values(h).reshape(11, 18)
        values[1::2] = values[1::2, ::-1]
        eccodes.codes_set(h, "alternativeRowScanning", 1)
        eccodes.codes_set_values(h, values.ravel())
        path = write(hrrr.parent / "nbm.grib2", [eccodes.codes_get_message(h)])
        eccodes.codes_release(h)

        options = {"extent": BOX, "spacing": 2.5, "match": ":TMP:2 m"}
        expected, found = (
            read(wgrib2.regrid(i, **options))["2t", 2]["values"] for i in (hrrr, path)
        )
        np.testing.assert_allclose(found, expected, atol=1e-3)
        # It can also be the file with the grid.
        like = wgrib2.regrid(globe, like=path, match=":TMP:2 m")
        assert len(read(like)["2t", 2]["values"]) == 18 * 11

    def test_narrow_grids(self, hrrr, tmp_path):
        """Wgrib2 gives wrong values for these, without an error."""
        with pytest.raises(ValueError, match="1 degree"):
            wgrib2.regrid(hrrr, extent=(-100, -99, 35, 40), spacing=0.25)
        fine = fake_grib.GLOBAL_GRID | {
            "latitudeOfFirstGridPointInDegrees": 41,
            "latitudeOfLastGridPointInDegrees": 40.1,
            "longitudeOfFirstGridPointInDegrees": 250,
            "longitudeOfLastGridPointInDegrees": 250.9,
            "Ni": 10,
            "Nj": 10,
            "iDirectionIncrementInDegrees": 0.1,
            "jDirectionIncrementInDegrees": 0.1,
        }
        narrow = write(
            tmp_path / "narrow.grib2",
            fake_grib.grib_file(RUN, 6, grid=fine, fields=[fake_grib.TMP_2M]),
        )
        with pytest.raises(ValueError, match="1 degree"):
            wgrib2.regrid(narrow, extent=(-120, -100, 30, 50), spacing=1)

    @pytest.mark.parametrize(
        "options",
        [
            {},
            {"extent": BOX},
            {"spacing": 1},
            {"extent": BOX, "spacing": 1, "like": "x.grib2"},
            {"extent": BOX, "spacing": 0},
            {"extent": BOX, "spacing": 1, "interpolation": "magic"},
        ],
    )
    def test_wrong_options(self, hrrr, options):
        """Exactly one way to choose the grid."""
        with pytest.raises(ValueError):
            wgrib2.regrid(hrrr, **options)


class TestNetCDF:
    """Converting to NetCDF."""

    def test_values(self, globe):
        """Xarray can open it."""
        xr = pytest.importorskip("xarray")
        pytest.importorskip("h5netcdf")
        new = wgrib2.to_netcdf(globe)
        assert new == globe.with_suffix(".nc")
        with xr.open_dataset(new) as ds:
            t = ds.TMP_2maboveground.squeeze()
            assert float(t.sel(latitude=40, longitude=250)) == pytest.approx(280)
            assert ds.time.values[0] == np.datetime64("2024-01-01T12")

    def test_times_in_any_order(self, tmp_path):
        """Wgrib2 alone cannot add a time before another one."""
        xr = pytest.importorskip("xarray")
        pytest.importorskip("h5netcdf")
        fields = [fake_grib.TMP_2M]
        grid = fake_grib.GLOBAL_GRID
        path = write(
            tmp_path / "times.grib2",
            [
                fake_grib.grib_file(RUN, step, grid=grid, fields=fields)[0]
                for step in (6, 0, 3)
            ],
        )
        with xr.open_dataset(wgrib2.to_netcdf(path)) as ds:
            assert ds.sizes["time"] == 3
            assert ds.indexes["time"].is_monotonic_increasing

    def test_fields_that_replace_each_other(self, tmp_path):
        """Wgrib2 keeps the last one of these, without an error."""
        path = tmp_path / "x.grib2"
        grid = fake_grib.GLOBAL_GRID
        early = datetime(2024, 1, 1, 0)
        fields = [fake_grib.TMP_2M]
        write(
            path,
            fake_grib.grib_file(RUN, 0, grid=grid, fields=fields)
            + fake_grib.grib_file(early, 6, grid=grid, fields=fields),
        )
        with pytest.raises(ValueError, match="same name and time"):
            wgrib2.to_netcdf(path)
        assert not path.with_suffix(".nc").exists()
        assert wgrib2.to_netcdf(path, ":anl:").exists()


class TestTables:
    """Values as a DataFrame."""

    def test_stats(self, hrrr):
        """One row for each field."""
        df = wgrib2.stats(hrrr)
        assert df.variable.tolist() == ["TMP", "UGRD", "RH", "VGRD", "TMP"]
        expected = read(hrrr)["2t", 2]["values"]
        row = df.iloc[0]
        assert row["points"] == 18 * 11
        assert row["missing"] == 0
        assert row["min"] == pytest.approx(expected.min(), abs=1e-2)
        assert row["mean"] == pytest.approx(expected.mean(), abs=1e-2)
        assert row["max"] == pytest.approx(expected.max(), abs=1e-2)
        assert row["time"] == RUN
        assert row["valid_time"] == datetime(2024, 1, 1, 12)

    def test_points(self, hrrr, globe):
        """A place outside of the grid has no value."""
        df = wgrib2.points([hrrr, globe], [(-100, 40), (20, 40)], ":TMP:2 m")
        assert df.file.tolist() == [str(hrrr)] * 2 + [str(globe)] * 2
        assert df.longitude.tolist() == [-100, 20, -100, 20]
        assert df.value.isna().tolist() == [False, True, False, False]
        near = df[df.value.notna()]
        np.testing.assert_allclose(near.value, 300 - near.grid_latitude / 2, atol=1e-2)
        assert df.grid_longitude.iloc[2] == -100

    def test_many_points(self, globe):
        """More than wgrib2 takes at once, from a DataFrame."""
        pd = pytest.importorskip("pandas")
        places = pd.DataFrame(
            {"latitude": np.linspace(-80, 80, 2500), "longitude": 250.0}
        )
        df = wgrib2.points(globe, places, ":TMP:2 m")
        assert df.latitude.tolist() == places.latitude.tolist()
        assert (df.grid_latitude - df.latitude).abs().max() <= 5.001


class TestEnsemble:
    """Statistics of ensemble members."""

    @pytest.fixture
    def members(self, tmp_path):
        """Return five files with a member each, whose values are 1 K apart."""
        files = []
        for member in range(1, 6):
            message = fake_grib.grib_file(
                RUN, 6, grid=fake_grib.GLOBAL_GRID, fields=[fake_grib.TMP_2M]
            )[0]
            h = eccodes.codes_new_from_message(message)
            eccodes.codes_set(h, "productDefinitionTemplateNumber", 1)
            eccodes.codes_set(h, "typeOfEnsembleForecast", 3)
            eccodes.codes_set(h, "perturbationNumber", member)
            eccodes.codes_set(h, "numberOfForecastsInEnsemble", 5)
            values = eccodes.codes_get_values(h)
            eccodes.codes_set_values(h, values + member)
            files.append(
                write(tmp_path / f"m{member}.grib2", [eccodes.codes_get_message(h)])
            )
            eccodes.codes_release(h)
        return files

    def test_stats(self, members, tmp_path):
        """The members are 1 to 5 above the same field."""
        if int(wgrib2.version.split(".")[0]) < 3:
            pytest.skip("needs wgrib2 3")
        new = wgrib2.ensemble_stats(members, tmp_path / "stats.grib2")
        df = wgrib2.stats(new).set_index("forecast")["mean"]
        first = wgrib2.stats(members[0])["mean"][0]
        found = {name.split(":", 1)[1]: value - first for name, value in df.items()}
        assert found["min all members"] == pytest.approx(0, abs=0.01)
        assert found["max all members"] == pytest.approx(4, abs=0.01)
        assert found["ens mean"] == pytest.approx(2, abs=0.01)
        spread = df[df.index.str.contains("ens spread")].iloc[0]
        assert spread == pytest.approx(np.std([1, 2, 3, 4, 5]), abs=0.01)
        assert index_is_right(new)

    def test_one_member(self, members, tmp_path):
        """That is not an ensemble."""
        with pytest.raises(ValueError, match="only one member"):
            wgrib2.ensemble_stats(members[:1], tmp_path / "stats.grib2")

    def test_no_ensemble(self, hrrr, tmp_path):
        """The same for a model with one forecast."""
        with pytest.raises(ValueError, match="not of an ensemble"):
            wgrib2.ensemble_stats(hrrr, tmp_path / "stats.grib2")
