"""Test models with NetCDF files, without the network."""

import contextlib
import math
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import ClassVar

import numpy as np
import polars as pl
import pytest
import xarray as xr

sys.path.insert(0, str(Path(__file__).parents[1] / "python"))
import maps
import netcdf
import server

from herbie.v2 import ERA5, UKV, Herbie, UKMOGlobal, _layers

LAT = np.arange(90, -90.1, -0.5)
LON = np.arange(0, 360, 0.5)
P = "20261231T0000Z-PT0006H00M-"
ON = "_on_pressure_levels"


def row(variable, level=None, **more):
    """Return a row of the inventory."""
    return {"variable": variable, "level": level, "filename": f"{P}{variable}.nc"} | {
        "source": f"https://none.test/{P}{variable}.nc",
        "start_byte": 0,
        "end_byte": 9999,
        **more,
    }


def fake(rows, kind=UKMOGlobal, **options):
    """Return a model that has these files, and reads made-up values."""

    class Fake(kind):
        MODEL_NAME = f"Test{kind.MODEL_NAME}"
        asked: ClassVar[list] = []

        def inventory(self, search=None):
            return pl.DataFrame(rows, infer_schema_length=None)

        def xarray(self, search, *, sel=None, **_):
            name = pl.DataFrame(rows, infer_schema_length=None).filter(search)
            variable = name["variable"][0]
            self.asked.append((variable, sel))
            data = values_of(variable)
            for key, value in (sel or {}).items():
                if key == "level":
                    data = data.sel(isobaricInhPa=value)
                elif key == "latitude":
                    data = data.sel(latitude=slice(value.stop, value.start))
                else:
                    data = data.sel(longitude=between(value))
            return data.to_dataset()

    return Fake("2026-12-31", step=0 if kind is ERA5 else 6, **options)


def between(box):
    """Return the longitudes in a box."""
    return np.arange(math.ceil(box.start * 2), math.floor(box.stop * 2) + 1) / 2 % 360


def values_of(name):
    """Return a variable whose values say where they are."""
    lat = xr.DataArray(LAT, dims="latitude", coords={"latitude": LAT})
    lon = xr.DataArray(LON, dims="longitude", coords={"longitude": LON})
    grid = lat + lon / 1000
    if "speed" in name:
        grid, units = grid * 0 + 10, "m s-1"
    elif "direction" in name:
        grid, units = grid * 0 + 270, "degrees"
    elif "humidity" in name:
        grid, units = grid * 0 + 0.25, "1"
    else:
        units = "m**2 s**-2" if name == "z" else "K"
    if ON in name or name == "z":
        grid = grid + xr.DataArray([0.0, 100.0], {"isobaricInhPa": [500.0, 850.0]})
    return grid.rename(name).assign_attrs(units=units)


def reader(folder):
    """Return a reader as that of server.py."""
    return netcdf.Reader(server.Kept, lambda _: contextlib.nullcontext(), folder)


def by_name(fields, level=None):
    """Return the fields with their names."""
    return {f["variable"]: f for f in fields if level in (None, f["level"])}


def test_each_level_is_a_field():
    """The list has each level of a file, with a share of its size."""
    fields = netcdf.fields(fake([row(f"temperature{ON}", "pressure levels")]))
    assert len(fields) == len(UKMOGlobal.LEVELS["pressure levels"]) == 37
    one = by_name(fields, "500 hPa")[f"temperature{ON}"]
    assert one["value"] == f"{P}temperature{ON}.nc#500"
    assert one["name"] == "Temperature"
    assert one["time"] == "6 hour fcst"
    assert one["size"] == round(10000 / 37)


def test_wind_from_speed_and_direction():
    """Both parts have one value, and the 10 m wind is there only once."""
    names = [
        f"wind_{kind}{at}" for kind in ("speed", "direction") for at in (ON, "_at_10m")
    ]
    rows = [
        row(n, "10 m above ground" if "10m" in n else "pressure levels") for n in names
    ]
    fields = netcdf.fields(fake(rows))
    ten = by_name(fields, "10 m above ground")
    assert ten["10u"]["value"] == ten["10v"]["value"]
    assert (ten["10u"]["sub"], ten["10v"]["sub"]) == (1, 2)
    assert by_name(fields, "500 hPa")["u"]["value"].endswith("#500")
    winds = [wind["level"] for wind in server.with_derived(fields)["winds"]]
    assert winds.count("10 m above ground") == 1


def test_wind_from_the_west_blows_to_the_east(tmp_path):
    """A direction is where the wind comes from."""
    names = ("wind_speed_at_10m", "wind_direction_at_10m")
    model = fake([row(n, "10 m above ground") for n in names])
    ten = by_name(netcdf.fields(model))
    read = reader(tmp_path)
    assert np.allclose(read.map(model, ten["10u"]).values, 10)
    assert np.allclose(read.map(model, ten["10v"]).values, 0, atol=1e-5)
    # The other part was there, so the two files are read only once.
    assert len(model.asked) == 2


def test_values_have_the_units_of_grib_files(tmp_path):
    """Colors, formulas and other models have percent and kg m-2."""
    assert netcdf.scale("relative_humidity_at_screen_level", "1") == (100, "%")
    assert netcdf.scale("precipitation_accumulation_1h", "m") == (1000, "kg m-2")
    assert netcdf.scale("precipitation_rate", "m s-1") == (1000, "kg m-2 s-1")
    assert netcdf.scale("tcc", "(0-1)") == (1, "0-1")
    model = fake([row("relative_humidity_at_screen_level", "screen level")])
    part = reader(tmp_path).map(model, netcdf.fields(model)[0])
    assert part.units == "%"
    assert np.allclose(part.values, 25)


def test_a_map_has_the_south_first(tmp_path):
    """The rows of a layer go from south to north."""
    model = fake([row("temperature_at_screen_level", "screen level")])
    part = reader(tmp_path).map(model, netcdf.fields(model)[0])
    layer = netcdf.layer(part)
    assert layer.values[0].max() < layer.values[-1].min()
    assert layer.attrs["name"] == "temperature_at_screen_level"


def test_height_of_era5(tmp_path):
    """The files have the geopotential, and most plots need the height."""
    model = fake([row("z", "pressure levels", name="Geopotential")], ERA5)
    fields = by_name(netcdf.fields(model), "850 hPa")
    read = reader(tmp_path)
    z, gh = (read.map(model, fields[name]) for name in ("z", "gh"))
    assert np.allclose(z.values / 9.80665, gh.values)
    assert gh.units == "gpm"


@pytest.mark.parametrize("between", [False, True])
def test_values_at_points(tmp_path, between):
    """One read has all levels, and places that are far apart have their own."""
    model = fake([row(f"temperature{ON}", "pressure levels")])
    values = [f"{P}temperature{ON}.nc#{level}" for level in (500, 850)]
    places = [(40.0, -105.0), (41.0, -104.0), (-30.0, 150.0)]
    found = reader(tmp_path).at(model, values, places, between)
    want = np.array([40.255, 41.256, -29.85])
    assert np.allclose(found[values[0]][0].values, want, atol=1e-3)
    assert np.allclose(found[values[1]][0].values, want + 100, atol=1e-3)
    assert found[values[0]][0].name == "t"
    assert len(model.asked) == 2
    assert all(sel["level"] == [500, 850] for _, sel in model.asked)


def test_a_place_outside_of_the_grid(tmp_path):
    """There is no value, and the others stay."""
    from herbie.v2._grid import OutsideGridError

    model = fake([row("temperature_at_screen_level", "screen level")])
    read = type(model).xarray

    def xarray(self, search, *, sel=None, **more):
        if sel["latitude"].start > 60:
            raise OutsideGridError("No latitude is inside.")
        return read(self, search, sel=sel, **more)

    type(model).xarray = xarray
    value = netcdf.fields(model)[0]["value"]
    (one,) = reader(tmp_path).at(model, [value], [(80, 0), (50, 0)])[value]
    assert math.isnan(one.values[0])
    assert one.values[1] == 50
    (none, *_) = reader(tmp_path).at(model, [value], [(80, 0)])[value]
    assert math.isnan(none.values[0])
    assert not none.places_inside


def test_time_of_a_field():
    """The words are those of an index file of NOAA, which the rest reads."""
    model = fake([])
    assert netcdf.time_of("wind_gust_at_10m_max_1h", "", model) == "5-6 hour max fcst"
    name = "precipitation_accumulation_3h"
    assert netcdf.time_of(name, "", model) == "3-6 hour acc fcst"


def test_the_projection_of_the_uk():
    """The grid of the UKV has its middle at 54.9 N, 2.5 W."""
    crs = _layers.netcdf_projection(
        {
            "grid_mapping_name": "lambert_azimuthal_equal_area",
            "semi_major_axis": 6378137.0,
            "semi_minor_axis": 6356752.314140356,
            "longitude_of_projection_origin": -2.5,
            "latitude_of_projection_origin": 54.9,
        }
    )
    assert np.allclose(crs.transform_point(-2.5, 54.9, maps.PLATE), 0, atol=1e-6)
    with pytest.raises(ValueError, match="not possible yet"):
        _layers.netcdf_projection({"grid_mapping_name": "geostationary"})


def test_the_code_reads_the_same_field():
    """The code has the level and the units of the map."""
    names = [f"wind_{kind}{ON}" for kind in ("speed", "direction")]
    model = fake([row(name, "pressure levels") for name in names])
    u = by_name(netcdf.fields(model), "500 hPa")["u"]
    code = netcdf.search_of(model, u).code("read", "H")
    assert code.startswith(f'-read(H, r":{names[0]}:", "{names[0]}", 500) * np.sin(')
    assert netcdf.searches_of(model, [u]) == ([f":{n}:" for n in names], [500])


def test_the_command_has_what_it_needs():
    """The list of these models in the extension is complete."""
    text = (Path(__file__).parents[1] / "src" / "uvx.ts").read_text("utf-8")
    listed = re.search(r"NETCDF_MODELS = \[(.*?)\]", text)[1]
    models = [m for m in Herbie.available_models() if netcdf.is_netcdf(Herbie[m])]
    models = {name for name in models if not name.startswith("Test")}
    assert set(re.findall(r'"(\w+)"', listed)) == models


def test_python_that_h5py_does_not_have_yet(monkeypatch):
    """The extension starts there without h5py, and only these models do not work."""
    import tomllib

    import metadata

    root = Path(__file__).parents[2]
    project = tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]
    extra = project["optional-dependencies"]["vscode"]
    limited = [one for one in extra if one.startswith(("h5py", "h5netcdf"))]
    assert len(limited) == 2
    assert all("python_version < '3.15'" in one for one in limited)
    assert any("<3.15" in line for line in metadata.inline(netcdf.PACKAGES))
    assert not any("<3.15" in line for line in metadata.inline())
    netcdf.require_h5py()
    monkeypatch.setattr(sys, "version_info", (3, 15, 3))
    monkeypatch.setattr(netcdf, "find_spec", lambda _: None)
    with pytest.raises(ValueError, match="Python 3.15"):
        netcdf.require_h5py()


def test_minutes_after_the_lead_time():
    """A quarter hour of the UKV is in the time of the title; others have none."""
    late = server.minutes_late({"model": "UKV", "options": {"minute": 15}})
    assert late == timedelta(minutes=15)
    assert server.minutes_late({"model": "UKV", "options": {}}) == timedelta(0)
    assert server.minutes_late({"model": "HRRR", "options": {}}) == timedelta(0)
    about = {"model": "UKV", "options": {"minute": 15}, "run": "2026-12-31 00:00"}
    assert UKV("2026-12-31", step=6, minute=15).valid_date == datetime(
        2026, 12, 31, 6, 15
    )
    assert server.minutes_late(about | {"step": 6}) == late


def test_lead_times_with_files(monkeypatch):
    """One request is enough for all lead times of a run."""
    from herbie.v2 import _http

    folder = "global-deterministic-10km/20261231T0000Z/"
    one, two = (
        f"<CommonPrefixes><Prefix>{folder}{name}-</Prefix></CommonPrefixes>"
        for name in ("20261231T0600Z-PT0006H00M", "20261231T0700Z-PT0007H00M")
    )
    more = "<NextContinuationToken>a+b</NextContinuationToken>"
    pages = [one + more, two]
    asked = []

    def get_text(url, **_):
        asked.append(url)
        return pages[len(asked) - 1]

    monkeypatch.setattr(_http, "get_text", get_text)
    models = {step: UKMOGlobal("2026-12-31", step=step) for step in (6, 7, 8)}
    found = netcdf.Listings(server.Kept).exist(models, "aws")
    assert found == {6: True, 7: True, 8: False}
    assert "delimiter=M-" in asked[0]
    assert "a%2Bb" in asked[1]
