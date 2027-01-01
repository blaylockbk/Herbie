"""Maps of fields, from the search to the image, without the internet.

The files have real GRIB messages on the projections of the models. Only the coastlines
are left out, as Cartopy would download them.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import numpy as np
import polars as pl
import pytest

pytest.importorskip("cartopy", reason="plots need the [plot] extra")
pytest.importorskip("cmcrameri", reason="plots need the [plot] extra")

import cartopy.crs as ccrs
import matplotlib as mpl
import matplotlib.pyplot as plt
import xarray as xr
from matplotlib.colors import to_hex
from matplotlib.patches import PathPatch
from matplotlib.quiver import Barbs

from herbie.toolbox import EasyMap
from herbie.v2 import ERA5, GFS, HRRR, UKV, _config, _plot, cli
from herbie.v2._errors import DataNotFoundError
from herbie.v2._fields import fields_of, winds_in

from ..fake_grib import (
    FIELDS,
    GLOBAL_GRID,
    TMP_2M,
    TMP_500,
    UGRD_10M,
    Field,
    publish,
)

RUN = datetime(2026, 12, 22, 12)
AWS = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.20261222/conus/hrrr.t12z."
GFS_AWS = (
    "https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.20261222/12/atmos/"
    "gfs.t12z.pgrb2.0p25.f006"
)


def low(lat, lon):
    """Return a pressure with a deep low in the middle of the United States."""
    away = (lat - 40) ** 2 + ((lon % 360 - 262) * 0.77) ** 2
    return 101_000 - 3_000 * np.exp(-away / 120)


PRMSL = Field(
    "PRMSL:mean sea level",
    {"levtype": "sfc", "param": "msl"},
    {
        "discipline": 0,
        "parameterCategory": 3,
        "parameterNumber": 1,
        "typeOfLevel": "meanSea",
        "level": 0,
    },
    low,
)
ALL = (*FIELDS, PRMSL)


@pytest.fixture(autouse=True)
def drawing(monkeypatch, settings):
    """Draw in memory, without coastlines, and close all figures at the end."""
    from cartopy.mpl.feature_artist import FeatureArtist

    mpl.use("Agg")
    monkeypatch.setattr(FeatureArtist, "draw", lambda *_args, **_options: None)
    yield
    plt.close("all")


@pytest.fixture
def hrrr(web, tmp_path):
    """Return a small file of the HRRR."""
    publish(web, f"{AWS}wrfsfcf06.grib2", RUN, 6, fields=ALL)
    return HRRR(RUN, step=6, save_dir=tmp_path, verbose=False)


@pytest.fixture
def gfs(web, tmp_path):
    """Return a small file of the whole world."""
    publish(web, GFS_AWS, RUN, 6, grid=GLOBAL_GRID, fields=ALL)
    return GFS(RUN, step=6, save_dir=tmp_path, verbose=False)


def image(plot):
    """Return the values that are shown in color."""
    return plot.ax.images[0].get_array()


def texts(plot):
    """Return everything that is written on and around a map."""
    return [text.get_text() for text in plot.ax.texts if text.get_text()]


def has_barbs(plot):
    """Return whether there are wind barbs."""
    return any(isinstance(item, Barbs) for item in plot.ax.collections)


# ---------------------------------------------------------------------------
# One map
# ---------------------------------------------------------------------------


def test_a_field_in_its_units_and_on_its_own_projection(hrrr):
    """The values are those of the file, in °C and from south to north."""
    (plot,) = hrrr.plot("TMP:2 m above")
    values = image(plot)
    assert values.shape == (11, 18)
    assert values[0, 0] == pytest.approx(TMP_2M.at(21.138, -122.72) - 273.15, abs=0.01)
    assert isinstance(plot.ax.projection, ccrs.LambertConformal)
    assert plot.title == "Temperature, 2 m above ground"
    when = "HRRR   Run 2026-12-22 12:00 UTC   F06   Valid Tue 2026-12-22 18:00 UTC"
    assert when in texts(plot)
    assert plot.name == "20261222_hrrr.t12z.wrfsfcf06__TMP__2_m_above_ground.png"


def test_one_map_has_shortcuts(hrrr):
    """Without going through a list, one can add to the map."""
    plots = hrrr.plot("TMP:2 m above")
    assert plots.ax is plots[0].ax
    assert plots.fig is plots[0].fig
    assert isinstance(plots.map, EasyMap)
    several = hrrr.plot(":TMP:")
    assert len(several) == len(several[:2]) == 2
    with pytest.raises(ValueError, match=r"plots\[0\].ax"):
        _ = several.ax
    assert "2 maps" in repr(several)
    assert several[1].title in repr(several)


def test_units_by_any_usual_name(hrrr):
    """A unit is used for the fields that it fits."""
    (plot,) = hrrr.plot("TMP:2 m above", units=["mph", "F"])
    assert image(plot)[0, 0] == pytest.approx(
        (TMP_2M.at(21.138, -122.72) - 273.15) * 1.8 + 32, abs=0.02
    )
    assert _plot.units_for(["inch", "km/h"]) == {
        "water": "in",
        "rate": "in h-1",
        "snow": "in",
        "speed": "km h-1",
    }
    with pytest.raises(ValueError, match="Unknown unit 'furlong'"):
        hrrr.plot("TMP:2 m above", units="furlong")


def test_colors_of_the_user(hrrr):
    """The limits are in the units that are shown."""
    (plot,) = hrrr.plot("TMP:2 m above", cmap="viridis", vmin=-10, vmax=20)
    shown = plot.ax.images[0]
    assert (shown.cmap.name, *shown.get_clim()) == ("viridis", -10, 20)
    (plot,) = hrrr.plot("TMP:2 m above", vmin=5)
    assert plot.ax.images[0].get_clim()[0] == 5
    with pytest.raises(ValueError, match="Unknown color map 'pretty'"):
        hrrr.plot("TMP:2 m above", cmap="pretty")


def test_themes(hrrr):
    """A dark theme is also for what is around the map."""
    (plot,) = hrrr.plot("TMP:2 m above", theme="dark", title="Cold")
    assert to_hex(plot.fig.get_facecolor()) == "#181c21"
    title = next(text for text in plot.ax.texts if text.get_text() == "Cold")
    assert title.get_color() == "#f2f5f8"
    logo = [to_hex(one.get_facecolor()) for one in plot.fig.findobj(PathPatch)]
    assert "#eee8dc" in logo
    assert "#181818" not in logo
    with pytest.raises(ValueError, match="Unknown theme 'drak'"):
        hrrr.plot("TMP:2 m above", theme="drak")


def test_the_figure_has_space_for_everything(hrrr):
    """Nothing is cut off, and there are no wide margins."""
    plot = hrrr.plot(":(TMP:2 m above|PRMSL|[UV]GRD)", highs_lows=True)[0]
    plot.fig.canvas.draw()
    frame = plot.fig.bbox
    for text in plot.ax.texts:
        if text.get_text() and getattr(text, "xycoords", "") == "axes fraction":
            box = text.get_window_extent()
            assert frame.x0 <= box.x0 < box.x1 <= frame.x1
            assert frame.y0 <= box.y0 < box.y1 <= frame.y1
    map_ = plot.ax.get_window_extent()
    assert map_.x0 < 0.2 * plot.fig.dpi
    assert map_.width == pytest.approx(8.7 * plot.fig.dpi, rel=0.01)


def test_an_error_leaves_no_figure(hrrr, monkeypatch):
    """A notebook would show what is there of it."""
    with pytest.raises(ValueError, match="vmin must be less"):
        hrrr.plot("TMP:2 m above", vmin=10, vmax=5)
    assert not plt.get_fignums()


# ---------------------------------------------------------------------------
# What belongs together
# ---------------------------------------------------------------------------


def test_pressure_is_lines_on_the_other_maps(hrrr):
    """It gets no map of its own then."""
    plots = hrrr.plot(":(TMP|PRMSL):")
    assert [plot.title for plot in plots] == [
        "Temperature, 500 mb",
        "Temperature, 2 m above ground",
    ]
    for plot in plots:
        assert any("Sea level pressure every" in text for text in texts(plot))


def test_pressure_alone_is_a_map_of_lines(hrrr):
    """There are no colors, but land and water."""
    (plot,) = hrrr.plot("PRMSL")
    assert not plot.ax.images
    assert any("Sea level pressure every" in text for text in texts(plot))
    assert "__PRMSL__mean_sea_level" in plot.name


def test_wind_is_its_speed_with_barbs(hrrr):
    """3 m/s and 4 m/s are 5 m/s."""
    (plot,) = hrrr.plot(":[UV]GRD:10 m")
    assert plot.title == "Wind speed, 10 m above ground"
    np.testing.assert_allclose(image(plot), 5, atol=0.01)
    assert has_barbs(plot)
    assert "__WIND__10_m_above_ground" in plot.name
    (plot,) = hrrr.plot(":[UV]GRD:10 m", barbs=False)
    assert not has_barbs(plot)


def test_heights_are_lines_on_maps_of_their_level(hrrr):
    """They are not on a map of the ground."""
    upper, ground = hrrr.plot(":(HGT:500 mb|TMP:.*)")
    assert any("500 mb height every" in text for text in texts(upper))
    assert not any("height" in text for text in texts(ground))
    (alone,) = hrrr.plot(":HGT:500 mb")
    assert alone.ax.images
    assert any("500 mb height every" in text for text in texts(alone))


def test_every_field_on_its_own(hrrr):
    """Nothing is put together with combine=False."""
    plots = hrrr.plot(":(TMP:2 m above|PRMSL|[UV]GRD)", combine=False)
    assert len(plots) == 4
    assert not any(has_barbs(plot) for plot in plots)


def test_lines_and_barbs_that_were_not_searched_for(hrrr):
    """They come from the same file."""
    (ground,) = hrrr.plot("TMP:2 m above", contours=True, barbs=True)
    assert any("Sea level pressure" in text for text in texts(ground))
    assert has_barbs(ground)
    (upper,) = hrrr.plot("TMP:500 mb", contours=True, barbs=":[UV]GRD:10 m")
    assert any("500 mb height" in text for text in texts(upper))
    assert has_barbs(upper)
    (both,) = hrrr.plot(":(TMP:2 m above|PRMSL)", contours="RH:2 m above")
    assert any("Sea level pressure" in text for text in texts(both))
    assert any("Relative humidity" in text for text in texts(both))
    assert len(hrrr.plot(":(TMP:2 m above|PRMSL)", contours=False)) == 2
    (own,) = hrrr.plot("RH:2 m above", contours="TMP:2 m above", units="F")
    assert any("Temperature, 2 m above ground every" in t for t in texts(own))
    assert any("°F" in text for text in texts(own))


def test_highs_and_lows(hrrr):
    """The low of the file is found, at the right place."""
    (plot,) = hrrr.plot("TMP:2 m above", highs_lows=True)
    letter = next(text for text in plot.ax.texts if text.get_text() == "L")
    lon, lat = ccrs.PlateCarree().transform_point(*letter.xy, plot.ax.projection)
    assert (lat, lon) == (pytest.approx(40, abs=2), pytest.approx(-98, abs=2))


def test_what_the_file_does_not_have(web, tmp_path):
    """The error says what to do, and a default from the settings is no error."""
    publish(web, f"{AWS}wrfsfcf06.grib2", RUN, 6, fields=(TMP_2M, TMP_500, UGRD_10M))
    H = HRRR(RUN, step=6, save_dir=tmp_path, verbose=False)
    for options, words in (
        ({"highs_lows": True}, "no sea level pressure, which highs_lows needs"),
        ({"contours": True}, "no sea level pressure for contours"),
        ({"contours": "HGT"}, "No fields matched contours='HGT'"),
        ({"barbs": True}, "need both parts of the wind, and the file does not"),
    ):
        with pytest.raises(DataNotFoundError, match=words):
            H.plot("TMP:2 m above", **options)
    with pytest.raises(DataNotFoundError, match="No fields matched 'SNOD'"):
        H.plot("SNOD")
    _config.CONFIG["plot"] = {"highs_lows": True}
    assert len(H.plot("TMP:2 m above")) == 1


# ---------------------------------------------------------------------------
# The area
# ---------------------------------------------------------------------------


def test_a_part_of_the_map(hrrr):
    """The colors only depend on what is shown, and so do the grid points."""
    (plot,) = hrrr.plot("TMP:2 m above", extent=(-110, -90, 30, 45))
    assert image(plot).size < 11 * 18
    x0, x1 = plot.ax.get_xlim()
    assert x0 < 0 < x1 < 2_700_000
    with pytest.raises(ValueError, match="does not cover"):
        hrrr.plot("TMP:2 m above", extent=(10, 40, 30, 50))
    with pytest.raises(ValueError, match="west, east, south, north"):
        hrrr.plot("TMP:2 m above", extent=(-110, -90, 45, 30))


@pytest.mark.parametrize("extent", [(140, -120, 10, 60), (140, 240, 10, 60)])
def test_across_the_date_line(gfs, extent):
    """The map is in one piece, whichever way the longitudes are written."""
    (plot,) = gfs.plot("TMP:2 m above", extent=extent)
    assert np.ptp(plot.ax.get_xlim()) == pytest.approx(100)
    place = plot.ax.projection.transform_point(-170, 30, ccrs.PlateCarree())
    assert place[0] == pytest.approx(np.mean(plot.ax.get_xlim()))


def test_the_area_of_other_data(gfs):
    """It can be the grid of another model."""
    grid = xr.DataArray(
        np.zeros((3, 3)),
        {"latitude": [10, 30, 50], "longitude": [340, 0, 20]},
        ("latitude", "longitude"),
    )
    (plot,) = gfs.plot("TMP:2 m above", extent=grid)
    assert plot.ax.get_xlim() == pytest.approx((-20, 20))
    assert plot.ax.get_ylim() == pytest.approx((10, 50))


def test_another_projection(gfs):
    """The corners that the projection does not have stay empty."""
    (plot,) = gfs.plot("TMP:2 m above", crs=ccrs.Orthographic(-100, 40))
    assert isinstance(plot.ax.projection, ccrs.Orthographic)
    values = image(plot)
    assert np.ma.getmaskarray(values)[0, 0]
    assert values[values.shape[0] // 2, values.shape[1] // 2] is not np.ma.masked


def test_maps_of_the_user(hrrr):
    """They keep their size and what is on them."""
    maps = EasyMap.subplots(1, 2, crs=ccrs.LambertConformal(), theme="dark")
    plots = hrrr.plot(":TMP:", ax=maps)
    assert [plot.ax for plot in plots] == list(maps.axes.flat)
    assert all(plot.ax.images for plot in plots)
    assert plots[1].ax.get_title(loc="left").startswith("Temperature, 2 m above")
    with pytest.raises(ValueError, match="2 maps, and ax= has 1"):
        hrrr.plot(":TMP:", ax=maps.axes[0, 0])
    with pytest.raises(TypeError, match="ax must be a map"):
        hrrr.plot("TMP:2 m above", ax=plt.subplots()[1])


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------


def test_saving(hrrr, tmp_path):
    """By default there are the same folders as for the data."""
    name = "20261222_hrrr.t12z.wrfsfcf06__TMP__2_m_above_ground.png"
    (path,) = hrrr.plot("TMP:2 m above", save=True).paths
    assert path == tmp_path / "plots/hrrr.20261222/conus" / name
    assert path.read_bytes().startswith(b"\x89PNG")
    assert hrrr.plot("TMP:2 m above", save=tmp_path / "a").paths == [
        tmp_path / "a" / name
    ]
    (path,) = hrrr.plot("TMP:2 m above", save=tmp_path / "b/map.pdf").paths
    assert path.read_bytes().startswith(b"%PDF")
    plots = hrrr.plot(":TMP:")
    assert not plots.paths
    assert len({path.name for path in plots.save(tmp_path / "c")}) == 2


def test_names_that_cannot_be_right(hrrr, tmp_path):
    """The error comes before anything is drawn."""
    with pytest.raises(ValueError, match="cannot all be map.png"):
        hrrr.plot(":TMP:", save=tmp_path / "map.png")
    with pytest.raises(ValueError, match="does not end like an image"):
        hrrr.plot("TMP:2 m above", save=tmp_path / "map.grib2")
    with pytest.raises(ValueError, match="cannot all be"):
        hrrr.plot(":TMP:").save(tmp_path / "map.png")


def test_too_many_maps(hrrr, tmp_path, monkeypatch):
    """They are not opened, but they can be saved."""
    monkeypatch.setitem(mpl.rcParams, "figure.max_open_warning", 2)
    with pytest.raises(ValueError, match="would open 6 maps"):
        hrrr.plot()
    plots = hrrr.plot(save=tmp_path / "all")
    assert len(set(plots.paths)) == 6
    assert not plt.get_fignums()
    with pytest.raises(ValueError, match="closed to free memory"):
        _ = plots[0].fig


def test_the_data_is_kept(hrrr, web):
    """Another look at the same field does not ask the server again."""
    hrrr.plot("TMP:2 m above")
    before = len(web.asked("GET"))
    hrrr.plot("TMP:2 m above", theme="dark")
    assert len(web.asked("GET")) == before


def test_a_whole_file_on_this_computer(hrrr):
    """Nothing is copied out of it."""
    path = hrrr.download()
    hrrr.plot(":(TMP:2 m above|PRMSL)")
    assert [item.name for item in path.parent.iterdir()] == [path.name]


# ---------------------------------------------------------------------------
# Other ways to choose
# ---------------------------------------------------------------------------


def test_rows_of_an_inventory(hrrr):
    """It works like few.xarray()."""
    few = hrrr.inventory().filter(pl.col("level") == "500 mb")
    (plot,) = few.plot(extent=(-110, -90, 30, 45))
    assert plot.title == "Temperature, 500 mb"


def test_several_files(web, tmp_path):
    """Each has its maps, and one that is missing does not stop the others."""
    for step in (1, 2):
        publish(web, f"{AWS}wrfsfcf{step:02d}.grib2", RUN, step, fields=ALL)
    H = HRRR(RUN, step=[1, 2, 3], save_dir=tmp_path, verbose=False)
    with pytest.warns(UserWarning, match="1 of 3 files could not be read"):
        plots = H.plot(":(TMP:2 m above|PRMSL)", save=True)
    assert [path.name.split("__")[0] for path in plots.paths] == [
        "20261222_hrrr.t12z.wrfsfcf01",
        "20261222_hrrr.t12z.wrfsfcf02",
    ]
    assert any("F02" in text for text in texts(plots[1]))
    with pytest.raises(DataNotFoundError):
        H.plot("TMP:2 m above", errors="raise")


def test_settings_are_the_defaults(hrrr, tmp_path):
    """What is given in code wins."""
    _config.CONFIG["plot"] = {
        "theme": "dark",
        "units": ["F"],
        "save_dir": str(tmp_path / "maps"),
    }
    (plot,) = hrrr.plot("TMP:2 m above", save=True)
    assert plot.map.theme == "dark"
    assert image(plot).max() > 40
    assert plot.path.is_relative_to(tmp_path / "maps/hrrr.20261222")
    assert hrrr.plot("TMP:2 m above", theme="light").map.theme == "light"


def test_places(hrrr, monkeypatch):
    """The number says how many there are."""
    asked = []
    monkeypatch.setattr(EasyMap, "PLACES", lambda _, density: asked.append(density))
    hrrr.plot("TMP:2 m above", places=True)
    plots = hrrr.plot("TMP:2 m above", places=1)
    assert asked == [3, 1]
    assert "Places: GeoNames (CC BY 4.0)" in texts(plots[0])
    with pytest.raises(ValueError, match="number from 1 to 5"):
        hrrr.plot("TMP:2 m above", places=7)


def test_a_missing_package(hrrr, monkeypatch):
    """The message has the command that installs everything."""
    monkeypatch.setattr(_plot, "find_spec", lambda name: name != "cartopy" or None)
    with pytest.raises(ImportError, match=r"need cartopy.*herbie-data\[v2,plot\]"):
        hrrr.plot("TMP:2 m above")


# ---------------------------------------------------------------------------
# NetCDF files
# ---------------------------------------------------------------------------


def era5(variables, levels=None):
    """Return ERA5 with made-up files, and what was read from them."""
    product = {"product": "pl"} if levels else {}
    H = ERA5("2025-01-05 04:00", verbose=False, **product)
    rows = [
        {
            "source": f"https://none.test/{name}.nc",
            "start_byte": 0,
            "end_byte": 9999,
            "filename": f"{name}.nc",
            "variable": name,
            "level": "pressure levels" if levels else "surface",
            "name": about,
            "units": units,
        }
        for name, (about, units, _) in variables.items()
    ]
    H.__dict__["_index_df"] = pl.DataFrame(rows)
    asked = []

    def read(search, *, sel=None, **_options):
        asked.append(sel)
        name = H.inventory(search)["variable"][0]
        _, units, value = variables[name]
        coords = {
            "latitude": np.arange(90, -91, -10.0),
            "longitude": np.arange(0, 360, 10.0),
        }
        heights = (sel or {}).get("level")
        if heights:
            coords = {"isobaricInhPa": heights, **coords}
        shape = [len(values) for values in coords.values()]
        da = xr.DataArray(np.full(shape, value), coords, attrs={"units": units})
        return da.to_dataset(name=name)

    H.xarray = read
    return H, asked


def test_era5_wind_and_pressure():
    """These files have one variable each."""
    H, _ = era5(
        {
            "10u": ("10 metre U wind component", "m s**-1", 3),
            "10v": ("10 metre V wind component", "m s**-1", 4),
            "msl": ("Mean sea level pressure", "Pa", 101_300),
        }
    )
    (plot,) = H.plot(":(10u|10v|msl):")
    np.testing.assert_allclose(image(plot), 5)
    assert plot.name == "ERA5.2025010504.f000__WIND__10_m_above_ground.png"


def test_era5_levels():
    """A file with many levels is read once, and only for the wanted ones."""
    H, asked = era5({"t": ("Temperature", "K", 260)}, levels=True)
    with pytest.raises(ValueError, match="would open 37 maps"):
        H.plot(":t:")
    plots = H.plot(":t:", sel={"level": [500, 850]})
    assert sorted(plot.title for plot in plots) == [
        "Temperature, 500 hPa",
        "Temperature, 850 hPa",
    ]
    assert asked == [{"level": [500.0, 850.0]}]
    with pytest.raises(DataNotFoundError, match="have no level 501"):
        H.plot(":t:", sel={"level": 501})


def test_sel_is_only_for_netcdf(hrrr):
    """The message says what to use instead."""
    with pytest.raises(ValueError, match="Use extent="):
        hrrr.plot("TMP:2 m above", sel={"level": 500})


def test_wind_as_speed_and_direction(monkeypatch):
    """The Met Office gives the wind like this; it becomes one map with barbs."""
    H = UKV("2026-12-31", step=6, verbose=False)
    rows = [
        {"variable": name, "level": "10 m above ground", "filename": f"{name}.nc"}
        | {"source": f"https://none.test/{name}.nc", "start_byte": 0, "end_byte": 9}
        for name in ("wind_speed_at_10m", "wind_direction_at_10m")
    ]
    fields = fields_of(H, pl.DataFrame(rows))
    (wind,) = winds_in(fields)
    assert wind.polar
    assert wind.first.title == "Wind speed, 10 m above ground"

    from herbie.v2._draw import polar
    from herbie.v2._layers import PLATE, Layer

    speed = Layer(np.ma.array([[10.0]]), (0, 1, 0, 1), PLATE, "m s-1")
    u, v = polar(speed, replace(speed, values=np.ma.array([[270.0]])))
    assert (u.values.item(), v.values.item()) == pytest.approx((10, 0))


# ---------------------------------------------------------------------------
# Names and times
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("time", "lead", "period"),
    [
        ("6 hour fcst", "F06", ""),
        ("345 min fcst", "F05:45", ""),
        ("5-6 hour acc fcst", "F06", "F05–F06 accumulation"),
        ("345-360 min ave fcst", "F06", "F05:45–F06 average"),
        ("0-1 day acc fcst", "F24", "F00–F24 accumulation"),
        ("anl", "F06", ""),
    ],
)
def test_times(time, lead, period, hrrr):
    """The index tells more than the lead time of the file."""
    from herbie.v2._fields import lead_text

    row = hrrr.inventory("TMP:2 m above").to_dicts()[0] | {"forecast_time": time}
    (field,) = fields_of(hrrr, pl.DataFrame([row]))
    assert lead_text(field.lead) == lead
    assert field.period == period


# ---------------------------------------------------------------------------
# The command
# ---------------------------------------------------------------------------

SEARCH = ("-d", "2026122212", "-f", "6", "--subset", ":(TMP:2 m above|PRMSL)")


@pytest.fixture
def command(hrrr, settings, capsys, tmp_path):
    """Return a function that runs ``herbie plot`` for the small file."""
    settings["save_dir"] = str(tmp_path)

    def run(*args):
        code = cli.main(["plot", *args])
        return code, *capsys.readouterr()

    return run


def test_command(command, tmp_path):
    """The names of the images are all there is on stdout."""
    code, out, err = command(*SEARCH)
    name = "20261222_hrrr.t12z.wrfsfcf06__TMP__2_m_above_ground.png"
    path = tmp_path / "plots/hrrr.20261222/conus" / name
    assert (code, out, err) == (0, f"{path}\n", "")
    assert path.exists()
    assert not plt.get_fignums()


def test_command_options(command, tmp_path, monkeypatch):
    """They are those of H.plot()."""
    asked = {}
    draw = HRRR.plot

    def plot(self, search, **options):
        asked.update(options)
        return draw(self, search, **options)

    monkeypatch.setattr(HRRR, "plot", plot)
    image = tmp_path / "map.png"
    options = "--extent -110 -90 30 45 --units F mph --theme dark --vmin -10 --barbs"
    code, out, _ = command(*SEARCH, *options.split(), "--contours=RH", "-o", str(image))
    assert (code, out) == (0, f"{image}\n")
    assert asked["extent"] == (-110, -90, 30, 45)
    assert asked["units"] == ["F", "mph"]
    assert (asked["theme"], asked["vmin"]) == ("dark", -10)
    assert (asked["barbs"], asked["contours"]) == (True, "RH")
    # Anything left out is as in the settings.
    assert asked["highs_lows"] is asked["places"] is asked["dpi"] is None


@pytest.mark.parametrize(
    ("options", "words"),
    [
        (("--extent", "1", "2"), "--extent needs 4 numbers"),
        (("--extent", "a", "b", "c", "d"), "--extent needs 4 numbers"),
        (("--theme", "drak"), "Unknown theme 'drak'"),
        (("-f", "1", "2", "-o", "map.png"), "give a folder with -o"),
    ],
)
def test_command_mistakes(command, options, words):
    """These have the exit code for a wrong command."""
    code, out, err = command(*SEARCH, *options)
    assert (code, out) == (2, "")
    assert words in err


def test_command_with_a_missing_file(command, tmp_path):
    """The others are drawn all the same."""
    code, out, err = command(*SEARCH[:2], "-f", "5", "6", *SEARCH[4:])
    assert code == 1
    assert out.count(".png") == 1
    assert "F05" in err


def test_command_with_everything(command, hrrr, monkeypatch):
    """Nobody wants a map of every field without asking for it."""
    many = pl.concat([hrrr.inventory()] * 4)
    monkeypatch.setattr(HRRR, "inventory", lambda *_args, **_options: many)
    code, _, err = command(*SEARCH[:4])
    assert code == 2
    assert "choose some with --subset or --where" in err


def test_command_without_the_packages(command, monkeypatch):
    """The message has the command that installs them."""
    monkeypatch.setattr(_plot, "find_spec", lambda _name: None)
    code, _, err = command(*SEARCH)
    assert code == 1
    assert "herbie-data[v2,plot]" in err
