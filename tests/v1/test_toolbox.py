"""Maps, wind, pressure and units."""

from __future__ import annotations

import sys
from io import BytesIO
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
import xarray as xr

pytest.importorskip("cartopy", reason="the toolbox needs the [extras]")

from matplotlib.colors import to_hex, to_rgba

from herbie.toolbox import pressure, units, wind

# ── Wind ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("u", "v", "speed", "direction"),
    [(0, -5, 5, 0), (-5, 0, 5, 90), (0, 5, 5, 180), (5, 0, 5, 270), (3, 4, 5, 216.87)],
)
def test_components_and_direction(u, v, speed, direction):
    """There and back; the direction is where the wind comes from."""
    assert wind.uv_to_spddir(np.float64(u), np.float64(v)) == pytest.approx(
        (speed, direction)
    )
    assert wind.spddir_to_uv(speed, direction) == pytest.approx((u, v), abs=1e-2)


def test_many_winds_at_once():
    """Lists and arrays; calm air has no direction."""
    speed, direction = wind.uv_to_spddir([0, 0], [-5, 0])
    assert speed.tolist() == [5, 0]
    np.testing.assert_array_equal(direction, [0, np.nan])
    calm, nowhere = wind.uv_to_spddir(0, 0)
    assert calm == 0
    assert np.isnan(nowhere)
    u, v = wind.spddir_to_uv([5, 5], [0, 90])
    np.testing.assert_allclose((u, v), [[0, -5], [-5, 0]], atol=1e-9)


def test_mean_direction():
    """350 and 20 degrees have the mean 5, not 185."""
    directions = np.array([350, 20])
    assert wind.mean_wind_direction(np.array([5, 5]), directions) == pytest.approx(5)
    strong = np.array([1, 50])
    assert wind.mean_wind_direction(strong, directions) > 19
    mean = wind.mean_wind_direction(strong, directions, from_unit_vector=True)
    assert mean == pytest.approx(5)


def test_angles():
    """Between directions and between vectors."""
    assert wind.angle_diff(350, 10) == 20
    assert wind.angle_diff(10, 350) == -20
    assert wind.angle_diff(10, 350, signed=False) == 20
    assert wind.angle_between(0, 10, 30, 30) == 45
    assert wind.angle_between(1, 0, 0, 1) == 90
    assert wind.unit_vector(3, 4) == pytest.approx((0.6, 0.8))


@pytest.mark.parametrize(("res", "count"), [("l", 5), (45, 9), ("h", 17)])
def test_labels_of_directions(res, count):
    """For an axis from north to north."""
    degrees, labels = wind.wind_degree_labels(res)
    assert len(degrees) == len(labels) == count
    assert dict(zip(labels, degrees, strict=True))["E"] == 90


def test_wind_at_another_height():
    """The power law, with exponents for land and water."""
    assert wind.wind_profile_power_law(10, 80, 80) == 10
    land = wind.wind_profile_power_law(10, 80, alpha="land")
    assert land == wind.wind_profile_power_law(10, 80)
    assert land < wind.wind_profile_power_law(10, 80, alpha="water") < 10


# ── Pressure and units ─────────────────────────────────────────────────────


def test_pressure():
    """Compared with values from tables."""
    assert pressure.alt_to_pres(1013.25, 0) == pytest.approx(1013.25, rel=1e-4)
    # The standard atmosphere has 898.7 hPa at 1000 m.
    assert pressure.alt_to_pres(1013.25, 1000) == pytest.approx(898.7, abs=0.5)
    back = pressure.pres_to_alt(pressure.alt_to_pres(1020, 1288), 1288)
    assert back == pytest.approx(1020, abs=1)


def test_humidity(capsys):
    """Water at 20 degrees has a vapor pressure of 23.39 hPa, and ice at -10 has 2.6."""
    assert pressure.saturation_vapor_pressure(20) == pytest.approx(23.39, abs=0.05)
    assert pressure.saturation_vapor_pressure_NEW(20) == pytest.approx(23.39, abs=0.05)
    assert pressure.saturation_vapor_pressure_NEW(-10) == pytest.approx(2.6, abs=0.01)
    assert pressure.vapor_pressure_deficit(20, 100) == 0
    assert pressure.vapor_pressure_deficit(20, 50) == pytest.approx(11.7, abs=0.05)


@pytest.mark.parametrize(
    ("convert", "given", "expected"),
    [
        (units.K_to_C, 273.15, 0),
        (units.K_to_F, 373.15, 212),
        (units.C_to_K, 0, 273.15),
        (units.C_to_F, -40, -40),
        (units.F_to_C, 32, 0),
        (units.ms_to_mph, 10, 22.369),
        (units.mm_to_inches, 25.4, 1),
        (units.Pa_to_hPa, 101325, 1013.25),
    ],
)
def test_units(convert, given, expected):
    """Known pairs of values."""
    assert convert(given) == pytest.approx(expected, rel=1e-3)


# ── Maps ───────────────────────────────────────────────────────────────────


@pytest.fixture
def maps():
    """Return the toolbox, and close all figures afterwards."""
    import matplotlib as mpl

    mpl.use("agg")
    import matplotlib.pyplot as plt

    from herbie import toolbox

    yield toolbox
    plt.close("all")


def test_features_of_a_map(maps):
    """The methods can be written one after the other. Nothing is drawn here."""
    ax = maps.EasyMap("50m", theme="dark", figsize=[4, 3], dpi=50).ax
    before = len(ax.get_children())
    made = ax.EasyMap.STATES().BORDERS().COUNTIES().OCEAN().LAND().RIVERS().LAKES()
    assert made.ax is ax
    assert len(ax.get_children()) >= before + 7
    assert ax.figure.get_size_inches().tolist() == [4, 3]


@pytest.mark.parametrize("facecolor", ["land", "land1", "water", "#123456"])
def test_colors_of_a_map(maps, facecolor):
    """By their name in the theme, or any other color."""
    import matplotlib as mpl

    easy = maps.EasyMap(theme="grey", add_coastlines=False, facecolor=facecolor)
    expected = getattr(easy, facecolor, facecolor)
    assert easy.ax.get_facecolor() == mpl.colors.to_rgba(expected)


def test_extent_of_a_map(maps):
    """It can be moved, made larger, and copied."""
    ax = maps.EasyMap(add_coastlines=False).ax
    assert ax.center_extent(lon=-110, lat=40, pad=5) == pytest.approx(
        (-115, -105, 35, 45)
    )
    assert ax.center_extent(lon=-110, lat=40) == pytest.approx((-115, -105, 35, 45))
    assert ax.adjust_extent(pad={"top": 2, "default": 1}) == pytest.approx(
        (-116, -104, 34, 47)
    )
    assert ax.adjust_extent(fraction=0.5) == pytest.approx((-122, -98, 28, 53))
    other = maps.EasyMap(fignum=2, add_coastlines=False).ax
    assert other.copy_extent(ax) == pytest.approx((-122, -98, 28, 53))


@pytest.mark.parametrize("method", ["fill", "cutout", "border"])
def test_the_domain_on_a_map(maps, method):
    """From a dataset, or from arrays of longitudes and latitudes."""
    lon, lat = np.meshgrid(np.arange(-110.0, -99), np.arange(35.0, 41))
    grid = xr.Dataset(
        coords={"longitude": (("y", "x"), lon), "latitude": (("y", "x"), lat)}
    )
    easy = maps.EasyMap(add_coastlines=False).DOMAIN(grid, method=method, text="x")
    assert easy.domain_polygon_latlon.bounds == (-110, 35, -100, 40)
    assert easy.DOMAIN(lon, lat, method=method).domain_polygon.area == 50
    with pytest.raises(ValueError, match="Review your input"):
        easy.DOMAIN("a text")


def test_a_small_globe_and_a_scale(maps):
    """Inside of the map."""
    from herbie.toolbox.cartopy_scalebar import scale_bar

    easy = maps.EasyMap(add_coastlines=False)
    easy.ax.set_extent([-120, -100, 30, 45])
    for kind in ("area", "point"):
        assert easy.INSET_GLOBE(kind=kind) is easy
        assert easy.inset_ax in easy.ax.child_axes
    with pytest.raises(ValueError, match="`kind`"):
        easy.INSET_GLOBE(kind="x")
    with pytest.warns(UserWarning, match="set_extent"):
        scale_bar(easy.ax, (0.1, 0.1), 500)
    assert easy.ax.texts[-1].get_text() == "500 km"
    # 500 km are 5.2 of 20 degrees on the parallel at the bottom of the map.
    x, _ = easy.ax.lines[-1].get_data()
    assert x[1] - x[0] == pytest.approx(
        500 / 111.2 / np.cos(np.deg2rad(31.5)) / 20, rel=0.05
    )


def test_only_maps_are_accepted(maps):
    """Other axes have no projection."""
    import matplotlib.pyplot as plt

    _, ax = plt.subplots()
    with pytest.raises(TypeError, match="not a cartopy axes"):
        maps.EasyMap(ax=ax)


def test_a_map_does_not_destroy_other_axes(maps):
    """It takes the place of an empty one, and stays away from one with data."""
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 2)
    place = axes[1].get_subplotspec()
    easy = maps.EasyMap(add_coastlines=False)
    assert fig.axes == [axes[0], easy.ax]
    assert easy.ax.get_subplotspec() == place

    fig, ax = plt.subplots()
    ax.plot([1, 2])
    assert maps.EasyMap(add_coastlines=False).ax.figure is not fig
    assert fig.axes == [ax]

    fig = plt.figure()
    assert fig.axes == [] and maps.EasyMap(add_coastlines=False).ax.figure is fig


def test_projection_of_a_map(maps):
    """The current map is used again, but not if it has another projection."""
    first = maps.EasyMap(add_coastlines=False)
    assert maps.EasyMap(add_coastlines=False).ax is first.ax
    assert maps.EasyMap(crs=maps.ccrs.PlateCarree()).ax is first.ax
    robinson = maps.EasyMap(crs=maps.ccrs.Robinson(), add_coastlines=False)
    assert robinson.ax.projection == maps.ccrs.Robinson()
    assert robinson.ax.figure is not first.ax.figure
    assert maps.EasyMap(add_coastlines=False).ax is robinson.ax


LINES = {
    "COASTLINES": ("edgecolor", 0.75),
    "BORDERS": ("border", 0.5),
    "STATES": ("inner", 0.75),
    "STATES2": ("inner", 0.75),
    "COUNTIES": ("inner", 0.33),
    "RIVERS": ("river", 0.3),
    "TIMEZONE": ("inner", 0.2),
    "ROADS": ("road", 0.2),
}
AREAS = {"OCEAN": "water", "LAND": "land", "LAKES": "lake", "PLAYAS": "playa"}


@pytest.fixture
def look(maps):
    """Return a function that gives the style of an element on a new map."""
    import matplotlib.pyplot as plt

    def look(name, options=None, **style):
        plt.close("all")
        easy = maps.EasyMap(add_coastlines=False, **(options or {}))
        assert getattr(easy, name)(**style) is easy
        artist = easy.ax.collections[-1]
        edge, face = artist.get_edgecolor(), artist.get_facecolor()
        return SimpleNamespace(
            edge=tuple(edge[0][:3]) if len(edge) else None,
            face=tuple(face[0][:3]) if len(face) else None,
            width=artist.get_linewidth()[0],
            zorder=artist.get_zorder(),
            alpha=artist.get_alpha(),
            theme={
                k: to_rgba(v)[:3] if isinstance(v, str) else v
                for k, v in easy.theme_dict.items()
            },
        )

    return look


def test_shapes_are_read_as_cartopy_does(maps, tmp_path, monkeypatch):
    """Also an island in a lake on an island; only much faster."""
    import shapefile
    import shapely
    from cartopy.io import shapereader

    from herbie.toolbox import cartopy_tools

    def ring(x, y, size, hole=False):
        corners = [(x, y), (x, y + size), (x + size, y + size), (x + size, y), (x, y)]
        return corners[::-1] if hole else corners

    file = tmp_path / "ocean.shp"
    with shapefile.Writer(str(file)) as out:
        out.field("name", "C")
        out.poly(
            [
                ring(0, 0, 20),
                ring(5, 5, 10, hole=True),
                ring(6, 6, 5),
                ring(7, 7, 2, hole=True),
                ring(30, 0, 5),
            ]
        )
        out.record("with islands")
        out.poly([ring(50, 0, 5)])
        out.record("without islands")
    monkeypatch.setattr(shapereader, "natural_earth", lambda *_: str(file))
    cartopy_tools._natural_earth.cache_clear()
    areas = cartopy_tools._natural_earth("physical", "ocean", "10m")
    cartopy_tools._natural_earth.cache_clear()
    expected = list(shapereader.BasicReader(str(file)).geometries())
    assert [area.area for area in areas] == [20**2 - 10**2 + 5**2 - 2**2 + 5**2, 25]
    assert all(map(shapely.equals, areas, expected))


@pytest.mark.parametrize("lon", [-125, -95, -70])
def test_ocean_does_not_cover_land(maps, monkeypatch, lon):
    """Also if an island is near the edge of the part that is on the map."""
    import shapely
    from cartopy import feature

    from herbie.toolbox import cartopy_tools

    coast = shapely.segmentize(shapely.box(-125, 22, -65, 50), 0.5)
    island = shapely.box(lon, 15.3, lon + 1, 15.6)
    ocean = shapely.box(-180, -80, 180, 85).difference(coast).difference(island)
    monkeypatch.setattr(cartopy_tools, "_natural_earth", lambda *_: [ocean])
    area = cartopy_tools._NaturalEarthArea(feature.OCEAN.with_scale("50m"))
    (part,) = area.intersecting_geometries([-138, -59, 19, 57])
    crs = maps.ccrs.LambertConformal(-95, 25, standard_parallels=(25, 25))
    water = crs.project_geometry(part, maps.pc)
    places = np.array([[-100, 40], [-130, 35]])
    land, sea = crs.transform_points(maps.pc, *places.T)
    assert not water.contains(shapely.Point(land))
    assert water.contains(shapely.Point(sea))


@pytest.mark.parametrize("theme", ["default", "dark", "black", "print"])
@pytest.mark.parametrize("name", LINES)
def test_lines_have_their_own_defaults(look, name, theme):
    """Of the color and the width; nothing is filled."""
    seen = look(name, {"theme": theme})
    color, width = LINES[name]
    assert (seen.edge, seen.face, seen.width) == (seen.theme[color], None, width)
    assert seen.zorder > 1  # Above data.


@pytest.mark.parametrize("theme", ["default", "dark", "black", "print"])
@pytest.mark.parametrize("name", AREAS)
def test_areas_have_their_own_defaults(look, name, theme):
    """Of the color; they have no edge, and are below data."""
    seen = look(name, {"theme": theme})
    assert (seen.edge, seen.face) == (None, seen.theme[AREAS[name]])
    assert seen.zorder < 1


@pytest.mark.parametrize("name", LINES)
def test_style_of_lines(look, name):
    """An element replaces the style of the map, and that replaces the defaults."""
    red, blue = (1, 0, 0), (0, 0, 1)
    shared = {"linewidth": 3, "color": "red"}
    seen = look(name, shared)
    assert (seen.edge, seen.face, seen.width) == (red, None, 3)
    for style in ({"color": "blue", "lw": 2}, {"ec": "blue", "linewidths": 2}):
        for options in (None, shared):
            seen = look(name, options, **style)
            assert (seen.edge, seen.face, seen.width) == (blue, None, 2)


@pytest.mark.parametrize("name", AREAS)
def test_style_of_areas(look, name):
    """The lines of the map do not give them an edge; their own style does."""
    seen = look(name, {"linewidth": 3, "edgecolor": "red"})
    assert (seen.edge, seen.face) == (None, seen.theme[AREAS[name]])
    seen = look(name, None, color="red", ec="blue")
    assert (seen.edge, seen.face, seen.width) == ((0, 0, 1), (1, 0, 0), 0.75)


def test_detail_of_one_element(maps, capsys):
    """It can have another scale than the map."""
    easy = maps.EasyMap("50m", add_coastlines=False, verbose="debug")
    easy.OCEAN().LAND(scale="110m")
    scales = [artist._feature.scale for artist in easy.ax.collections]
    assert scales == ["50m", "110m"]
    assert "🐛 LAND:" in capsys.readouterr().out
    with pytest.raises(ValueError, match="counties_scale"):
        easy.COUNTIES("1m")


def _contrast(first, second):
    """Return the contrast of two colors, as WCAG defines it."""

    def brightness(color):
        parts = [
            c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
            for c in to_rgba(color)[:3]
        ]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2] + 0.05

    low, high = sorted([brightness(first), brightness(second)])
    return high / low


def test_themes_can_be_read(maps):
    """Also by people who do not see colors well."""
    for name, theme in maps.EASYMAP_THEMES.items():
        assert _contrast(theme["text"], theme["alpha_mask"]) > 7, name
        assert _contrast(theme["text"], theme["land"]) > 7, name
        assert _contrast(theme["edgecolor"], theme["land"]) > 4.5, name
        assert _contrast(theme["inner"], theme["land"]) > 3, name
        assert _contrast(theme["land"], theme["water"]) > 1.1, name


def test_themes(maps):
    """They all have the same colors, and can be changed."""
    from matplotlib.colors import is_color_like

    EasyMap, themes = maps.EasyMap, maps.EASYMAP_THEMES
    for theme in themes.values():
        assert list(theme) != [] and set(theme) == set(themes["default"])
        colors = [value for name, value in theme.items() if name != "inner_alpha"]
        assert all(is_color_like(color) for color in colors if color)
        assert 0 < theme["inner_alpha"] <= 1
    assert EasyMap(theme="Grey", fignum=1).theme_dict is themes["gray"]
    # A map keeps its theme until it gets another.
    assert EasyMap().theme_dict is themes["gray"]
    assert EasyMap(theme="dark").theme == "dark"
    own = EasyMap(theme={"water": "navy"}, fignum=2)
    assert (own.theme, own.water, own.land) == ("custom", "navy", "#f6f4ee")
    assert themes["default"]["water"] == "#c9dfee"
    with pytest.raises(ValueError, match="Unknown theme 'x'. Choose from: black, "):
        EasyMap(theme="x")
    with pytest.raises(ValueError, match=r"Unknown colors \['sea'\]"):
        EasyMap(theme={"sea": "navy"})


@pytest.mark.parametrize("name", ["STATES", "STATES2", "COUNTIES"])
def test_lines_on_dark_land(look, name):
    """They were too faint to see. Other themes, and your own alpha, stay."""
    assert look(name, {"theme": "dark"}).alpha == 0.5
    assert look(name, {"theme": "default"}).alpha == 0.15
    assert look(name, {"theme": "dark"}, alpha=1).alpha == 1


def test_borders_of_your_own_theme(maps):
    """They have the color of the other lines, unless you give another."""
    own = maps.EasyMap(theme={"inner": "red"}, fignum=1).theme_dict
    assert own["border"] == "red"
    own = maps.EasyMap(theme={"border": "blue", "facecolor": "navy"}, fignum=2)
    assert own.theme_dict["border"] == "blue"
    assert own.theme_dict["figure"] == "navy"


def test_dark_figure(maps):
    """All around a dark map is dark, also what comes later or is on other axes."""
    from matplotlib.colors import same_color

    theme = maps.EASYMAP_THEMES["dark"]
    light, dark = "#d5d8e0", theme["figure"]
    grid = maps.EasyMap.subplots(
        1, 3, crs=[maps.pc, None, None], theme="dark", add_coastlines=False
    )
    fig, (ax, plain, filled) = grid.fig, grid.axes.flat
    art = ax.pcolormesh([0, 20], [0, 20], [[1, 2], [3, 4]], shading="nearest")
    bar = fig.colorbar(art, label="Rain")
    lines = ax.gridlines(draw_labels=True)
    ax.set_title("left", loc="left")
    ax.set_title("red", color="red")
    fig.suptitle("All")
    plain.set_ylabel("y")
    plain.tick_params(axis="x", labelcolor="red")
    plain.plot([1, 2], label="line")
    legend = plain.legend(title="Title")
    own = ax.legend([], [], facecolor="yellow", title="Own")
    inside = plain.text(0.5, 0.5, "inside")
    filled.contourf([[1, 2], [3, 4]])
    on_data = filled.text(0.5, 0.5, "on data")
    for _ in range(2):  # Nothing changes if it is drawn again.
        fig.canvas.draw()
        for background in (fig, plain, filled):
            assert same_color(background.get_facecolor(), dark)
        assert same_color(legend.get_frame().get_facecolor()[:3], dark)
        seen = [ax._left_title, bar.ax.yaxis.label, plain.yaxis.label, *fig.texts]
        seen += [*bar.ax.get_yticklabels(), *plain.get_yticklabels()]
        seen += [inside, legend.get_title(), *legend.get_texts()]
        assert {text.get_color() for text in seen} == {light}
        assert lines.xlabel_style["color"] == light
        assert same_color(plain.spines["left"].get_edgecolor(), light)
        assert same_color(ax.spines["geo"].get_edgecolor(), theme["edgecolor"])
        # Your own colors stay, and so do names on data.
        assert ax.title.get_color() == "red"
        assert {text.get_color() for text in plain.get_xticklabels()} == {"red"}
        assert same_color(own.get_frame().get_facecolor()[:3], "yellow")
        assert {own.get_title().get_color(), on_data.get_color()} == {"black"}


def test_background_of_the_figure(maps):
    """Only dark themes change it, unless you say so or chose a color."""
    import matplotlib.pyplot as plt
    from matplotlib.colors import same_color, to_hex

    def color(**options):
        plt.close("all")
        fig = maps.EasyMap(**options).ax.figure
        return to_hex(fig.get_facecolor()), len(fig.artists)

    themes = maps.EASYMAP_THEMES
    assert color(theme="dark") == (themes["dark"]["figure"], 1)
    assert color(theme="night") == (themes["night"]["figure"], 1)
    assert color(theme="dark", theme_figure=False) == ("#ffffff", 0)
    assert color() == color(theme="gray") == ("#ffffff", 0)
    assert color(theme="gray", theme_figure=True) == (themes["gray"]["figure"], 0)

    plt.close("all")
    ax = plt.figure(facecolor="pink").add_subplot(projection=maps.pc)
    maps.EasyMap(ax=ax, theme="dark")
    assert same_color(ax.figure.get_facecolor(), "pink") and not ax.figure.artists
    maps.EasyMap(ax=ax, theme="dark", theme_figure=True)
    maps.EasyMap(ax=ax, theme="dark", theme_figure=True)
    assert len(ax.figure.artists) == 1
    # Several maps: only if all of them are dark.
    options = {"crs": [maps.pc, maps.pc, None], "add_coastlines": False}
    for themes, expected in (
        (["dark", "dark", None], "dark"),
        (["dark", "gray", None], None),
    ):
        fig = maps.EasyMap.subplots(1, 3, theme=themes, **options).fig
        wanted = maps.EASYMAP_THEMES[expected]["figure"] if expected else "#ffffff"
        assert to_hex(fig.get_facecolor()) == wanted


def test_a_white_figure_stays_white(maps):
    """Also if more is added to the map, or a dark globe to a light map."""
    from matplotlib.colors import same_color

    easy = maps.EasyMap(theme="dark", theme_figure=False, fignum=1)
    maps.EasyMap("50m", ax=easy.ax).STATES()
    light = maps.EasyMap(extent="CONUS", fignum=2).INSET_GLOBE(theme="dark")
    for fig in (easy.ax.figure, light.ax.figure):
        assert same_color(fig.get_facecolor(), "white") and not fig.artists


def test_dark_map_for_a_slide(maps):
    """The background can be left out, and the labels stay light."""
    import matplotlib.pyplot as plt

    fig = maps.EasyMap(theme="dark", add_coastlines=False).ax.figure
    fig.suptitle("Title")
    file = BytesIO()
    fig.savefig(file, facecolor="none")
    file.seek(0)
    title = plt.imread(file)[:40]
    assert title[0, 0, 3] == 0
    drawn = title[title[..., 3] > 0.9]
    assert len(drawn) > 0 and drawn.min() > 0.5


def test_size_of_a_figure(maps):
    """One number is for a square. It is the figure of the map that changes."""
    import matplotlib.pyplot as plt

    easy = maps.EasyMap(figsize=5)
    plt.figure()
    maps.EasyMap(ax=easy.ax, figsize=np.array([6, 3]))
    assert easy.ax.figure.get_size_inches().tolist() == [6, 3]
    with pytest.raises(ValueError, match="figsize"):
        maps.EasyMap(figsize=(8,))


def test_first_extent(maps):
    """By the name of a region, by numbers, or from a grid."""
    import matplotlib.pyplot as plt

    def extent(given, crs=None):
        plt.close("all")
        return maps.EasyMap(extent=given, crs=crs, add_coastlines=False).ax.get_extent()

    assert extent("CONUS") == pytest.approx((-130, -60, 20, 55))
    assert extent([-120, -100, 30, 40]) == pytest.approx((-120, -100, 30, 40))
    assert extent("global") == pytest.approx((-180, 180, -90, 90))
    grid = xr.Dataset(coords={"longitude": [170, 200], "latitude": [50, 60]})
    # Across the date line.
    other_side = maps.ccrs.PlateCarree(central_longitude=180)
    assert extent(grid, other_side) == pytest.approx((-10, 20, 50, 60))
    with pytest.raises(ValueError, match="Unknown extent 'x'"):
        extent("x")
    with pytest.raises(ValueError, match="min_lon"):
        extent([1, 2])
    with pytest.raises(ValueError, match="coordinates"):
        extent(xr.Dataset())


def test_methods_of_the_extent(maps):
    """They can be chained too, and do not change what they are given."""
    easy = maps.EasyMap(add_coastlines=False)
    pad = {"top": 1}
    assert easy.center_extent(-110, 40, pad=5).adjust_extent(pad) is easy
    assert pad == {"top": 1}
    other = maps.EasyMap(fignum=2, add_coastlines=False)
    assert other.copy_extent(easy).ax.get_extent() == easy.ax.get_extent()
    with pytest.raises(ValueError, match="Provide both lon and lat"):
        easy.center_extent()
    with pytest.raises(ValueError, match="Fraction"):
        easy.adjust_extent(fraction=-1)


def test_extent_at_the_edge_of_a_map(maps):
    """It stops there, and does not go around the whole Earth."""
    easy = maps.EasyMap(add_coastlines=False)
    fiji = easy.center_extent(lon=178, lat=-18, pad=5).ax.get_extent()
    assert fiji == pytest.approx((173, 180, -23, -13))
    assert easy.adjust_extent(pad=5).ax.get_extent() == pytest.approx(
        (168, 180, -28, -8)
    )
    world = maps.EasyMap(extent="global", fignum=2, add_coastlines=False)
    assert world.adjust_extent().ax.get_extent() == pytest.approx((-180, 180, -90, 90))


@pytest.mark.parametrize(
    ("name", "options", "lon", "lat"),
    [
        ("LambertConformal", {}, 151.2, -33.9),  # Sydney
        ("UTM", {"zone": 12}, -74, 40.7),  # New York
        ("Orthographic", {"central_longitude": -100}, 77.2, 28.6),  # New Delhi
    ],
)
def test_center_outside_the_projection(maps, name, options, lon, lat):
    """It does not show an empty map, or another place."""
    easy = maps.EasyMap(crs=getattr(maps.ccrs, name)(**options), add_coastlines=False)
    before = easy.ax.get_xlim(), easy.ax.get_ylim()
    with pytest.raises(ValueError, match="does not have this area"):
        easy.center_extent(lon=lon, lat=lat)
    assert (easy.ax.get_xlim(), easy.ax.get_ylim()) == before


@pytest.mark.parametrize("name", ["Orthographic", "NorthPolarStereo", "Robinson"])
def test_extent_of_a_global_grid(maps, name):
    """Some of its points are on the other side of the Earth, or far away."""
    grid = xr.Dataset(
        coords={"longitude": range(0, 360, 10), "latitude": range(90, -91, -10)}
    )
    crs = getattr(maps.ccrs, name)()
    ax = maps.EasyMap(crs=crs, extent=grid, add_coastlines=False).ax
    for shown, limits in [(ax.get_xlim(), crs.x_limits), (ax.get_ylim(), crs.y_limits)]:
        assert limits[0] <= shown[0] < shown[1] <= limits[1]
        assert np.ptp(shown) > 0.9 * np.ptp(limits)


@pytest.mark.parametrize(
    ("name", "options", "extent"),
    [
        ("PlateCarree", {"central_longitude": 180}, (170, 190, 50, 60)),
        ("LambertConformal", {}, (-120, -80, 25, 50)),
    ],
)
def test_copy_the_extent_of_the_same_projection(maps, name, options, extent):
    """It is exactly the same."""
    crs = getattr(maps.ccrs, name)(**options)
    first = maps.EasyMap(crs=crs, extent=extent, fignum=1, add_coastlines=False)
    second = maps.EasyMap(crs=crs, fignum=2, add_coastlines=False).copy_extent(first)
    assert second.ax.get_xlim() == pytest.approx(first.ax.get_xlim())
    assert second.ax.get_ylim() == pytest.approx(first.ax.get_ylim())


CITIES = [
    # Name, plain name, lat, lon, kind, country, region, people
    ("Portland", "Portland", 43.66, -70.26, "PPLA2", "US", "ME", 66_881),
    ("Portland", "Portland", 45.52, -122.68, "PPLA2", "US", "OR", 652_503),
    ("Vancouver", "Vancouver", 45.64, -122.66, "PPLA2", "US", "WA", 190_915),
    ("Denver", "Denver", 39.74, -104.98, "PPLA", "US", "CO", 715_522),
    ("Zürich", "Zuerich", 47.37, 8.55, "PPLA", "CH", "ZH", 341_730),
    ("Suva", "Suva", -18.14, 178.44, "PPLC", "FJ", "01", 77_366),
    ("Old Town", "Old Town", 40, -105, "PPLQ", "US", "CO", 9_000_000),
]


@pytest.fixture
def places(maps, web, monkeypatch, tmp_path):
    """Put small files at the addresses of GeoNames."""
    import io
    import zipfile

    import pooch

    from herbie.toolbox import places

    rows = []
    for i, (name, plain, lat, lon, kind, code, region, people) in enumerate(CITIES):
        row = [str(i), name, plain, "", str(lat), str(lon), "P", kind, code]
        rows.append("\t".join([*row, "", region, "", "", "", str(people), *[""] * 4]))
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as file:
        file.writestr("cities500.txt", "\n".join(rows))
    names = {"US": "United States", "CH": "Switzerland", "FJ": "Fiji"}
    web[places.URL + "cities500.zip"] = packed.getvalue()
    web[places.URL + "countryInfo.txt"] = "#ISO\tISO3\n" + "\n".join(
        f"{code}\tX\t1\tX\t{name}\t" for code, name in names.items()
    )
    monkeypatch.setattr(pooch, "os_cache", lambda _: tmp_path)
    places.table.cache_clear()
    yield places
    places.table.cache_clear()


def shown(easy):
    """Return the names on a map, after drawing it without other elements."""
    easy.ax.figure.canvas.draw()
    return easy.places.shown


def test_places(maps, places, tmp_path):
    """The largest that fit, when the map is drawn."""
    easy = maps.EasyMap(extent="CONUS", add_coastlines=False).PLACES()
    # Vancouver is too close to Portland, and the other Portland too small.
    assert shown(easy) == ["Denver", "Portland"]
    easy.ax.set_extent([-123, -122.3, 45.3, 45.8])
    assert shown(easy) == ["Portland", "Vancouver"]
    assert easy.ax.collections[0].get_offsets()[0] == pytest.approx((-122.68, 45.52))
    easy.ax.set_extent([0, 15, 40, 50])
    assert shown(easy) == ["Zürich"]
    assert (tmp_path / "cities.parquet").is_file()


def test_which_places(maps, places):
    """By country, and by the number of people."""

    def names(*args, extent="global", **options):
        easy = maps.EasyMap(extent=extent, add_coastlines=False, figsize=(20, 10))
        before = easy.ax.get_extent()
        easy.PLACES(*args, density=5, **options)
        names = shown(easy)
        # Cities do not zoom the map.
        assert easy.ax.get_extent() == before
        return names

    assert names() == ["Denver", "Portland", "Zürich"]
    found = names("US", extent="CONUS", min_population=0)
    assert found == ["Denver", "Portland", "Portland"]
    # The name of Suva would be over the edge of a map of the world.
    assert "Suva" not in names(min_population=70_000)
    for country in ("fiji", "FJ"):
        found = names(country, extent=[170, 180, -25, -10], min_population=0)
        assert found == ["Suva"]
    with pytest.raises(ValueError, match="no cities for country='Utah'"):
        names("Utah")
    with pytest.raises(ValueError, match="density must be"):
        maps.EasyMap().PLACES(density=9)


@pytest.mark.parametrize(
    "installed",
    [True, False],
    ids=["geopolars", "cartopy"],
)
@pytest.mark.parametrize(
    ("crs", "count"),
    [
        ("PlateCarree", 6),
        ("LambertConformal", 6),
        ("Robinson", 6),
        ("Orthographic", 5),  # Without Zürich.
        ("Geostationary", 4),  # Also without Suva.
    ],
)
def test_places_in_all_projections(maps, places, monkeypatch, crs, count, installed):
    """Also if a part of the Earth is not on the map, and without GeoPolars."""
    if not installed:
        monkeypatch.setitem(sys.modules, "geopolars", None)
    crs = getattr(maps.ccrs, crs)(central_longitude=-100)
    found = places.on_map(places.table(), crs)
    lon, lat = found["lon"].to_numpy(), found["lat"].to_numpy()
    expected = crs.transform_points(maps.pc, lon, lat)[:, :2]
    np.testing.assert_allclose(found.select("x", "y").to_numpy(), expected, atol=1e-6)
    assert found["name"][0] == "Denver"
    assert len(found) == count


def test_style_of_places(maps, places, monkeypatch):
    """They fit the theme, and can be changed."""
    drawn = []
    label = places.Annotation
    monkeypatch.setattr(
        places, "Annotation", lambda *a, **k: drawn.append(k) or label(*a, **k)
    )
    options = {"extent": "CONUS", "add_coastlines": False, "theme": "dark"}
    easy = maps.EasyMap(**options).PLACES()
    shown(easy)
    color = easy.theme_dict["text"]
    assert (drawn[0]["color"], drawn[0]["fontsize"]) == (color, 7.5)
    assert to_hex(easy.ax.collections[0].get_facecolor()[0]) == color
    drawn.clear()
    easy = maps.EasyMap(**options, fignum=5)
    easy.PLACES(label_kw={"size": "small", "c": "red"}, scatter_kw={"c": "red"})
    assert shown(easy) == ["Denver", "Portland"]
    assert (drawn[0]["color"], drawn[0]["fontsize"]) == ("red", "small")
    drawn.clear()
    assert shown(maps.EasyMap(**options, fignum=6).PLACES(labels=False)) != []
    assert drawn == []
    assert (
        maps.EasyMap(**options, fignum=7).PLACES(scatter=False).ax.collections[:] == []
    )


@pytest.mark.parametrize(
    ("city", "lon"),
    [
        ("Portland", -122.68),
        ("portland, me", -70.26),
        ("Zurich", 8.55),
        ("Zuerich", 8.55),
        ("Zürich, Switzerland", 8.55),
    ],
)
def test_center_on_a_city(maps, places, city, lon):
    """The largest, if several have the name."""
    easy = maps.EasyMap(add_coastlines=False).center_extent(city=city, pad=1)
    assert easy.ax.get_extent()[:2] == pytest.approx((lon - 1, lon + 1))


def test_unknown_city(maps, places):
    """The message shows how to write it."""
    with pytest.raises(ValueError, match="'Atlantis' was not found.*'Portland, ME'"):
        maps.EasyMap(add_coastlines=False).center_extent(city="Atlantis")


def test_types_of_roads(maps, monkeypatch):
    """Only those that are asked for."""
    from shapely.geometry import LineString

    from herbie.toolbox import cartopy_tools

    roads = [
        SimpleNamespace(
            attributes={"type": kind}, geometry=LineString([(0, 0), (i, 1)])
        )
        for i, kind in enumerate(["Road", "Major Highway"])
    ]
    reader = SimpleNamespace(
        natural_earth=lambda *_: "",
        Reader=lambda _: SimpleNamespace(records=lambda: roads),
    )
    monkeypatch.setattr(cartopy_tools, "shapereader", reader)
    easy = maps.EasyMap(add_coastlines=False).ROADS("Major Highway")
    assert list(easy.ax.collections[0]._feature.geometries()) == [roads[1].geometry]
    with pytest.raises(ValueError, match="Choose from: Major Highway, Road"):
        easy.ROADS(["Path"])


@pytest.mark.parametrize("kind", ["pcolormesh", "contourf"])
def test_relief(maps, monkeypatch, kind):
    """The land is above the sea, and both are below data."""
    from herbie.toolbox import cartopy_tools

    heights = xr.DataArray(
        np.linspace(-4000, 4000, 16).reshape(4, 4),
        coords={"lat": [30.0, 35, 40, 45], "lon": [-120.0, -110, -100, -90]},
    )
    monkeypatch.setattr(cartopy_tools, "get_ETOPO1", lambda **_: heights)
    easy = maps.EasyMap(add_coastlines=False).TERRAIN(kind=kind).BATHYMETRY(kind=kind)
    land, sea = easy.ax.collections
    assert land.get_cmap().name == "YlOrBr" and sea.get_cmap().name == "Blues_r"
    assert land.get_zorder() == sea.get_zorder() == 0
    easy.TERRAIN(kind=kind, cmap="Greys", extent=[-115, -85, 30, 45])
    assert easy.ax.collections[-1].get_cmap().name == "Greys"
    with pytest.raises(ValueError, match="kind must be one of"):
        easy.TERRAIN(kind="x")


def test_images(maps, monkeypatch):
    """They are below data, and their keywords can be changed."""
    from io import BytesIO

    import matplotlib.pyplot as plt

    from herbie.toolbox import cartopy_tools

    easy = maps.EasyMap(add_coastlines=False, theme="dark")
    easy.STOCK(alpha=0.5).OSM(zoom=2, alpha=0.3, interpolation="none")
    assert easy.ax.images[0].get_alpha() == 0.5
    assert easy.ax.img_factories[0][1:] == [
        (2,),
        {"zorder": 0, "interpolation": "none"},
    ]
    mask = easy.ax.collections[0]
    assert mask.get_alpha() == pytest.approx(0.7)
    assert to_hex(mask.get_facecolor()[0]) == easy.theme_dict["alpha_mask"]
    assert 0 < mask.get_zorder() < 1

    image = BytesIO()
    plt.imsave(image, np.zeros((4, 4)))
    asked = []

    def get(url, timeout):
        asked.append(url)
        content = image.getvalue() if "TrueColor" in url else b"<Error/>"
        return SimpleNamespace(
            content=content, text="<Error/>", raise_for_status=lambda: None
        )

    monkeypatch.setattr(cartopy_tools.requests, "get", get)
    easy.NASA(pd.Timestamp("2026-12-20"), alpha=0.2)
    assert "&TIME=2026-12-20&" in asked[0]
    assert easy.ax.images[-1].get_alpha() == 0.2
    with pytest.raises(ValueError, match="no image of layer='x'"):
        easy.NASA(pd.Timestamp("2026-12-20"), layer="x")


def test_style_of_a_domain(maps):
    """All names of a keyword work, and a grid can have 1D coordinates."""
    grid = xr.Dataset(coords={"lon": np.arange(5.0), "lat": np.arange(3.0)})
    easy = maps.EasyMap(add_coastlines=False, theme="dark")
    easy.DOMAIN(grid, method="border", text="x", text_kw={"size": 7})
    assert easy.domain_polygon_latlon.bounds == (0, 0, 4, 2)
    edge = easy.ax.collections[0].get_edgecolor()[0]
    assert to_hex(edge) == easy.theme_dict["inner"]
    assert easy.ax.texts[0].get_color() == easy.theme_dict["text"]
    assert easy.ax.texts[0].get_size() == 7
    easy.DOMAIN(grid, ec="red", lw=3, text="x", text_kwargs={"color": "red"})
    assert easy.ax.collections[1].get_edgecolor()[0].tolist() == [1, 0, 0, 1]
    assert easy.ax.texts[1].get_color() == "red"
    with pytest.raises(ValueError, match="Method"):
        easy.DOMAIN(grid, method="x")


def test_globe_has_the_theme_of_the_map(maps):
    """Unless it gets another."""
    easy = maps.EasyMap(theme="dark", extent="CONUS").INSET_GLOBE()
    assert easy.inset_ax.EasyMap.theme == "dark"
    assert easy.INSET_GLOBE(theme="sand").inset_ax.EasyMap.theme == "sand"


# ── Several maps ───────────────────────────────────────────────────────────


def test_grid_of_maps(maps):
    """All have the same projection, and get the same elements."""
    grid = maps.EasyMap.subplots(
        2, 3, crs=maps.ccrs.Robinson(), theme="dark", add_coastlines=False, linewidth=2
    )
    assert grid.axes.shape == (2, 3) and len(grid) == 6
    assert grid.fig.axes == list(grid.axes.flat)
    assert {ax.projection for ax in grid.axes.flat} == {maps.ccrs.Robinson()}
    assert grid.BORDERS().OCEAN(color="red") is grid
    grid[1, 2].LAND()
    assert [len(easy.ax.collections) for easy in grid] == [2, 2, 2, 2, 2, 3]
    assert {easy.theme for easy in grid} == {"dark"}
    assert grid[0].ax.collections[0].get_linewidth() == [2]
    assert grid[5] is grid[1, 2] is grid[-1]
    assert "OCEAN" in dir(grid) and "subplots" not in dir(grid)
    assert repr(grid) == "<EasyMapGrid: 2 x 3>"


def test_grid_of_different_panels(maps):
    """With a list for what differs; None makes axes that are not a map."""
    north, south = maps.ccrs.NorthPolarStereo(), maps.ccrs.SouthPolarStereo()
    grid = maps.EasyMap.subplots(
        2,
        2,
        crs=[[north, south], [maps.pc, None]],
        theme=["dark", "gray", None, None],
        extent=["global", "global", (-120, -100, 30, 40), None],
        scale=["50m", "110m", None, None],
    )
    assert [getattr(ax, "projection", None) for ax in grid.axes.flat] == [
        north,
        south,
        maps.pc,
        None,
    ]
    assert [easy.theme for easy in list(grid)[:3]] == ["dark", "gray", "default"]
    assert [easy.scale for easy in list(grid)[:3]] == ["50m", "110m", "110m"]
    assert grid[2].ax.get_extent() == pytest.approx((-120, -100, 30, 40))
    assert grid[3] is grid.axes[1, 1]
    grid.STATES()
    assert len(grid[3].get_children()) < len(grid[0].ax.get_children())
    assert len(grid[3].collections) == 0


def test_extent_of_a_grid(maps):
    """Four numbers are one extent, also for four maps."""
    grid = maps.EasyMap.subplots(1, 4, extent=[-120, -100, 30, 40])
    for easy in grid:
        assert easy.ax.get_extent() == pytest.approx((-120, -100, 30, 40))
    # The figure has the shape of the maps.
    width, height = grid.fig.get_size_inches()
    assert width > 4 * height
    assert maps.EasyMap.subplots(figsize=4).fig.get_size_inches().tolist() == [4, 4]


def test_mistakes_with_a_grid(maps):
    """They say what to do."""
    import matplotlib.pyplot as plt

    plt.close("all")
    with pytest.raises(ValueError, match="crs has 1 values for 2 panels"):
        maps.EasyMap.subplots(1, 2, crs=[maps.pc])
    with pytest.raises(TypeError, match="makes a new figure; remove 'ax'"):
        maps.EasyMap.subplots(1, 2, ax=None)
    assert plt.get_fignums() == []
    grid = maps.EasyMap.subplots(1, 2)
    with pytest.raises(AttributeError, match=r"Use \.axes"):
        _ = grid.ax
    with pytest.raises(AttributeError, match="'OCEANS'"):
        grid.OCEANS()
    with pytest.raises(TypeError, match="Choose one panel"):
        grid[0, :]
    with pytest.raises(IndexError):
        grid[2]


def test_borders_of_states(maps, web, capsys):
    """They are downloaded, and are a polygon."""
    from herbie.toolbox.cartopy_tools import state_polygon

    folder = "https://raw.githubusercontent.com/johan/world.geo.json/master/countries/"
    square = [[[-114, 37], [-109, 37], [-109, 42], [-114, 42], [-114, 37]]]
    text = '{"features": [{"geometry": {"type": "Polygon", "coordinates": %s}}]}'
    for name in ("USA/UT", "USA/UT/Weber", "CAN"):
        web[f"{folder}{name}.geo.json"] = text % square
    assert state_polygon("ut").area == 25
    assert state_polygon("UT", county="Weber").area == 25
    assert state_polygon(country="can").area == 25
    with pytest.raises(ValueError, match="no borders for state='XX'"):
        state_polygon("XX")
    ax = maps.EasyMap(add_coastlines=False).ax
    capsys.readouterr()
    extent = ax.center_extent(state="UT", pad=1)
    assert capsys.readouterr().out == ""
    assert extent == pytest.approx((-112.5, -110.5, 38.5, 40.5))


@pytest.fixture
def scatterplot(maps, monkeypatch):
    """Return the method, and what it gives to seaborn, which is not needed here."""
    given = {}

    def from_native(data):
        if isinstance(data, dict):
            raise TypeError("Unsupported dataframe type")
        return SimpleNamespace(to_pandas=lambda: data)

    seaborn = SimpleNamespace(scatterplot=lambda **k: given.update(k) or k["ax"])
    narwhals = SimpleNamespace(from_native=from_native)
    monkeypatch.setitem(sys.modules, "seaborn", seaborn)
    monkeypatch.setitem(sys.modules, "narwhals", narwhals)
    ax = maps.EasyMap(add_coastlines=False).ax
    return ax.scatterplot, given


def test_scatterplot(maps, scatterplot):
    """Of any table; the coordinates have the usual names unless others are given."""
    plot, given = scatterplot
    table = pd.DataFrame({"longitude": [-110], "latitude": [40], "type": ["A"]})
    ax = plot(table, hue="type")
    assert given.pop("data") is table
    assert given == {
        "x": "longitude",
        "y": "latitude",
        "hue": "type",
        "transform": maps.pc,
        "ax": ax,
    }
    plot(table, x="lon", y="lat")
    assert (given["x"], given["y"]) == ("lon", "lat")
    # The coastlines are not drawn over the legend.
    ax.scatter([0], [0], label="A")
    ax.legend()
    plot(table)
    assert ax.get_legend().get_zorder() > 100
    with pytest.raises(TypeError, match="Unsupported dataframe type"):
        plot({"longitude": [-110]})
