"""
Cartopy Tools: Helpers to make quick Cartopy plots.

Does projection matter? YES!
(https://www.joaoleitao.com/different-world-map-projections/)

You've looked at maps with distortion that show Greenland the size of
South America. For the same reason, you should show data on appropriate
projection globes. Projection may better help you interpret results.

For global plots, consider using Mollweide projection
over Mercator or Robinson. From the website above,

    [Mollweide] sacrifices the precision of some of the angles and
    shapes, in exchange for a better representation of the planet's
    proportions when that is an important consideration.

    [Robinson] represented the continents more accurately than the
    Mercator Projection, the poles are highly distorted.

The Winkel Tripel Projection may also be more appropriate than Robinson,
but is not yet supported by Cartopy.
"""

from __future__ import annotations

import functools
import urllib.request
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Literal, TypeAlias, TypedDict

import cartopy.crs as ccrs
import cartopy.feature as feature
import cartopy.io.img_tiles as cimgt
import matplotlib.pyplot as plt
import numpy as np
import requests
import shapely
import shapely.geometry as sgeom
import xarray as xr
from cartopy.io import shapereader
from cartopy.mpl.geoaxes import GeoAxes
from cartopy.mpl.gridliner import Gridliner
from matplotlib.artist import Artist
from matplotlib.axes import Axes
from matplotlib.cbook import normalize_kwargs
from matplotlib.collections import Collection, QuadMesh
from matplotlib.colors import rgb_to_hsv, same_color, to_rgb
from matplotlib.contour import ContourSet
from matplotlib.legend import Legend
from matplotlib.patheffects import withStroke
from matplotlib.text import Text
from metpy.plots import USCOUNTIES

from herbie.toolbox import places

Scale: TypeAlias = Literal["110m", "50m", "10m"]
ExtentPadding: TypeAlias = Literal["auto"] | float | dict[str, float]
Region: TypeAlias = Literal["NW", "SW", "NE", "SE", "CONUS"]
MapExtent: TypeAlias = Region | Sequence[float] | xr.Dataset | xr.DataArray
EasyMapTheme: TypeAlias = Literal[
    "default",
    "light",
    "gray",
    "grey",
    "print",
    "natural",
    "sand",
    "ocean",
    "dark",
    "night",
    "black",
]


class ThemeStyle(TypedDict):
    """Colors of an EasyMap theme."""

    land: str
    land1: str  # Another color for land, only used by ``facecolor="land1"``.
    water: str
    lake: str
    river: str
    playa: str
    road: str
    edgecolor: str  # Coastlines.
    border: str  # Borders of countries. The same as `inner` by default.
    inner: str  # States, counties, time zones and domains.
    inner_alpha: float  # How strong the lines of states and counties are.
    text: str  # Names and points of places.
    alpha_mask: str  # Around text, and what map tiles fade to.
    facecolor: str | None  # Behind everything. None does not change it.
    figure: str  # Around the map. See ``theme_figure``.


pc = ccrs.PlateCarree()
pc._threshold = 0.01  # https://github.com/SciTools/cartopy/issues/8


def to_180(lon):
    """
    Wrap longitude from degrees [0, 360] to degrees [-180, 180].

    Parameters
    ----------
    lon : array_like
        Longitude values
    """
    lon = (lon + 180) % 360 - 180
    return lon


def to_360(lon):
    """
    Wrap longitude from degrees [-180, 180] to degrees [0, 360].

    Parameters
    ----------
    lon : array_like
        Longitude values
    """
    lon = (lon - 360) % 360
    return lon


# Map extent regions.
_extents = {
    "NW": (-180, 0, 0, 90),
    "SW": (-180, 0, -90, 0),
    "NE": (0, 180, 0, 90),
    "SE": (0, 180, -90, 0),
    "CONUS": (-130, -60, 20, 55),
}


def _lonlat(data: xr.Dataset | xr.DataArray) -> tuple[np.ndarray, np.ndarray]:
    """Return the longitudes and latitudes of a grid as 2D arrays, in degrees."""
    for x, y in (("longitude", "latitude"), ("lon", "lat")):
        if x in data.coords and y in data.coords:
            lon, lat = np.asarray(data[x]), np.asarray(data[y])
            if lon.ndim == lat.ndim == 1:
                lon, lat = np.meshgrid(lon, lat)
            return lon, lat
    raise ValueError("The data must include longitude/latitude or lon/lat coordinates.")


def _normalize_extent(extent: MapExtent) -> tuple[float, float, float, float]:
    """Return any kind of extent as (west, east, south, north) in degrees."""
    if isinstance(extent, str):
        if extent not in _extents:
            valid_extents = ", ".join(sorted(_extents))
            raise ValueError(
                f"Unknown extent {extent!r}. Choose from: {valid_extents}."
            )
        return _extents[extent]
    if isinstance(extent, (xr.Dataset, xr.DataArray)):
        lon, lat = _lonlat(extent)
        lon = to_180(lon)
        return float(lon.min()), float(lon.max()), float(lat.min()), float(lat.max())
    if len(extent) != 4:
        raise ValueError("Extent must contain (min_lon, max_lon, min_lat, max_lat).")
    return extent[0], extent[1], extent[2], extent[3]


def _set_limits(
    ax: GeoAxes, west: float, east: float, south: float, north: float
) -> None:
    """
    Show this box, in the units of the map, but nothing past the edge of the projection.

    With ``ax.set_extent()``, a box that goes over the date line becomes a strip around
    the whole Earth.
    """
    # A projection can be smaller than its limits. A Lambert map is a fan, for example.
    box = [west, south, east, north]
    if not (
        np.isfinite(box).all() and sgeom.box(*box).intersects(ax.projection.domain)
    ):
        raise ValueError("This projection does not have this area.")
    ax.set_xlim(sorted(np.clip([west, east], *ax.projection.x_limits)))
    ax.set_ylim(sorted(np.clip([south, north], *ax.projection.y_limits)))


def _apply_extent(ax: GeoAxes, extent: MapExtent | Literal["global"]) -> None:
    """Show only this part of the Earth on a map."""
    if isinstance(extent, str) and extent == "global":
        ax.set_global()
    elif isinstance(extent, (xr.Dataset, xr.DataArray)):
        # In the units of the map, as a grid can be across the date line.
        points = ax.projection.transform_points(pc, *_lonlat(extent))
        x, y = (np.where(np.isfinite(i), i, np.nan) for i in np.rollaxis(points, 2)[:2])
        _set_limits(ax, np.nanmin(x), np.nanmax(x), np.nanmin(y), np.nanmax(y))
    else:
        ax.set_extent(_normalize_extent(extent), crs=pc)


########################################################################
# Methods attached to axes created by `EasyMap`
def _adjust_extent(
    self: GeoAxes,
    pad: ExtentPadding = "auto",
    fraction: float = 0.05,
    verbose: bool = False,
) -> tuple[float, float, float, float]:
    """
    Adjust the extent of an existing cartopy axes.

    This is useful to fine-tune the extent of a map after the extent
    was automatically made by a cartopy plotting method.

    Parameters
    ----------
    pad : float or dict
        If float, pad the map the same on all sides. Default is half a degree.
        If dict, specify pad on each side.
            - 'top' - padding north of center point
            - 'bottom'- padding south of center point
            - 'left' - padding west of center point
            - 'right' - padding east of center point
            - 'default' - padding when pad is unspecified
        Example: ``pad=dict(top=.5, default=.2)`` is the same as
                 ``pad=dict(top=.5, bottom=.2, left=.2, right=.2)``
        Note: Use negative numbers to remove padding.
    fraction : float
        When pad is 'auto', adjust the sides by a set fraction.
        The default 0.05 will give 5% padding on each side.
    """
    # Can't shrink the map extent by more than half in each direction, duh.
    if fraction <= -0.5:
        raise ValueError("Fraction must be larger than -0.5.")

    crs = self.projection

    west, east, south, north = self.get_extent(crs=crs)

    if pad == "auto":
        pad = {}

    if isinstance(pad, dict):
        pad = dict(pad)
        xmin, xmax = self.get_xlim()
        default_pad = (xmax - xmin) * fraction
        pad.setdefault("default", default_pad)
        for i in ["top", "bottom", "left", "right"]:
            pad.setdefault(i, pad["default"])
    else:
        pad = dict(top=pad, bottom=pad, left=pad, right=pad)

    _set_limits(
        self,
        west - pad["left"],
        east + pad["right"],
        south - pad["bottom"],
        north + pad["top"],
    )

    if verbose:
        print(f"📐 Adjust Padding for {crs.__class__}: {pad}")

    return self.get_extent(crs=crs)


def _center_extent(
    self: GeoAxes,
    lon: float | None = None,
    lat: float | None = None,
    city: str | None = None,
    state: str | None = None,
    *,
    pad: ExtentPadding = "auto",
    verbose: bool = False,
) -> tuple[float, float, float, float]:
    """
    Change the map extent to be centered on a point and adjust padding.

    Parameters
    ----------
    lon, lat : float or None
        Latitude and Longitude of the center point **in degrees**.
        If None, must give argument for ``city`` or ``state``.
    city : str or None
        If string, center over city location, such as 'Salt Lake City',
        'Portland, ME' or 'Paris, France'. If several cities have this name,
        it is the one with the most people.
    state : str or None
        If string, center over a US state, such as 'UT'.
    pad : float or dict
        Default is 'auto', which defaults to ~5 degree padding on each side.
        If float, pad the map the same on all sides (in crs units).
        If dict, specify pad on each side (in crs units).
            - 'top' - padding north of center point
            - 'bottom'- padding south of center point
            - 'left' - padding west of center point
            - 'right' - padding east of center point
            - 'default' - padding when pad is unspecified (default is 5)
        Example: ``pad=dict(top=5, default=10)`` is the same as
                 ``pad=dict(top=5, bottom=10, left=10, right=10)``
    """
    crs = self.projection

    if city is not None:
        lon, lat = places.find(city)
    elif state is not None:
        state_center = state_polygon(state, verbose=False).centroid
        lon = state_center.x
        lat = state_center.y

    if lon is None or lat is None:
        raise ValueError("Provide both lon and lat, or specify city or state.")

    # Convert input lat/lon in degrees to the crs units
    lon, lat = crs.transform_point(lon, lat, src_crs=pc)

    if pad == "auto":
        pad = dict()

    if isinstance(pad, dict):
        # This default gives 5 degrees padding on each side
        # for a PlateCarree projection. Pad is similar for other
        # projections but not exactly 5 degrees.
        xmin, xmax = crs.x_limits
        default_pad = (xmax - xmin) / 72  # Because 360/72 = 5 degrees
        pad.setdefault("default", default_pad)
        for i in ["top", "bottom", "left", "right"]:
            pad.setdefault(i, pad["default"])
    else:
        pad = dict(top=pad, bottom=pad, left=pad, right=pad)

    _set_limits(
        self,
        lon - pad["left"],
        lon + pad["right"],
        lat - pad["bottom"],
        lat + pad["top"],
    )

    if verbose:
        print(f"📐 Padding from point for {crs.__class__}: {pad}")

    return self.get_extent(crs=crs)


def _copy_extent(self: GeoAxes, src_ax: GeoAxes) -> tuple[float, float, float, float]:
    """
    Copy the extent from an axes.

    .. note::
        Copying extent from different projections might not result in
        what you expect.

    Parameters
    ----------
    src_ax : cartopy axes
        A source cartopy axes to copy extent from onto the existing axes.

    Examples
    --------
    >>> # Copy extent of ax2 to ax1
    >>> ax1.copy_extent(ax2)

    """
    src_ax = check_cartopy_axes(src_ax)

    if src_ax.projection == self.projection:
        _set_limits(self, *src_ax.get_xlim(), *src_ax.get_ylim())
    else:
        self.set_extent(src_ax.get_extent(crs=pc), crs=pc)

    return self.get_extent(crs=pc)


def _scatterplot(
    self: GeoAxes,
    data: Any,
    x: str = "longitude",
    y: str = "latitude",
    **kwargs: Any,
) -> GeoAxes:
    """
    Add a dataframe scatter plot to a Cartopy axes.

    Parameters
    ----------
    data : dataframe
        A dataframe supported by Narwhals, containing the coordinate and
        optional semantic columns. It is converted to pandas for plotting.
    x, y : str
        Columns for longitude and latitude, respectively.
    **kwargs
        Additional keyword arguments passed to ``seaborn.scatterplot``,
        such as ``hue``, ``style``, or ``size``.

    Returns
    -------
    matplotlib.axes.Axes
        The axes with the scatter plot.
    """
    try:
        import narwhals as nw
        import seaborn as sns
    except ImportError as e:
        raise ImportError(
            "EasyMap.scatterplot requires narwhals and seaborn; "
            "install it with `pip install 'herbie-data[plot]'`."
        ) from e

    plot_data = nw.from_native(data).to_pandas()
    kwargs.setdefault("transform", pc)
    sns.scatterplot(data=plot_data, x=x, y=y, ax=self, **kwargs)
    if legend := self.get_legend():
        legend.set_zorder(_ZORDER["place"] + 1)  # Above the coastlines.
    return self


########################################################################
# Main Functions
def check_cartopy_axes(
    ax: Axes | None = None,
    crs: ccrs.CRS | None = None,
    *,
    fignum: int | None = None,
    verbose: bool | Literal["debug"] = False,
) -> GeoAxes:
    """
    Check if an axes is a cartopy axes, else create a new cartopy axes.

    Parameters
    ----------
    ax : {None, cartopy.mpl.geoaxes.GeoAxes}
        If None, use the current axes if it is a map with the projection
        ``crs``. An empty axes that is not a map is replaced with one. In all
        other cases the map gets a new figure, so that nothing is drawn over.
    crs : cartopy.crs
        The coordinate reference system (crs, aka "projection") for a new map.
        Default is ccrs.PlateCarree(), or what the current map has.
    fignum : int
        If given, create a new figure and subplot for the given crs.
        (This might be handy in a loop when you want to create maps on
        several figures instead of plotting on the same figure.)
    """
    projection = pc if crs is None else crs

    if fignum is not None:
        plt.figure(fignum)
        return plt.subplot(1, 1, 1, projection=projection)

    if ax is not None:
        if not isinstance(ax, GeoAxes):
            raise TypeError(
                "🌎 Sorry. The `ax` you gave me is not a cartopy axes. Make one with "
                "`plt.subplot(projection=...)`, or a grid of maps with "
                "`EasyMap.subplots()`."
            )
        if verbose:
            print("🌎 Thanks! It appears the axes you provided is a cartopy axes.")
        return ax

    # Without axes, `plt.gca()` would make one that is not a map.
    fig = plt.gcf()
    if not fig.axes:
        return fig.add_subplot(projection=projection)

    current = plt.gca()
    if isinstance(current, GeoAxes):
        if crs is None or current.projection == crs:
            if verbose:
                print("🌎 Using the current cartopy axes.")
            return current
    elif not current.has_data():
        if verbose:
            print("🌎 Replacing the current axes, which is empty, with a map.")
        place = current.get_subplotspec()
        position = current.get_position(original=True)
        current.remove()
        if place is None:
            return fig.add_axes(position, projection=projection)
        return fig.add_subplot(place, projection=projection)

    if verbose:
        print(f"🌎 Creating a new figure with crs={type(projection).__name__}.")
    return plt.figure().add_subplot(projection=projection)


def get_ETOPO1(
    top: Literal["bedrock", "ice"] = "ice",
    coarsen: int | None = None,
    thin: int | None = None,
):
    """
    Return the ETOPO1 elevation and bathymetry DataArray.

    The ETOPO1 dataset is huge (446 MB). This function saves coarsened
    versions of the data for faster loading.

    Download the data from http://iridl.ldeo.columbia.edu/SOURCES/.NOAA/.NGDC

    An alternative source is https://ngdc.noaa.gov/mgg/global/, but the
    Dataset may have a different structure.


    Parameters
    ----------
    top : {'bedrock', 'ice'}
        There are two types of ETOPO1 files, one that is the top of the
        ice layers, and another that is the top of the bedrock. This
        is necessary for Greenland and Antarctic ice sheets. I'm guessing
        that 99% of the time you will want the top of the ice sheets.
    thin : int
        Thin the Dataset by getting every nth element
    coarsen : int
        Coarsen the Dataset by taking the mean of the nxn box.
    """

    def _reporthook(a, b, c):
        """
        Print download progress in megabytes.

        Parameters
        ----------
        a : Chunk number
        b : Maximum chunk size
        c : Total size of the download
        """
        chunk_progress = a * b / c * 100
        total_size_MB = c / 1000000.0
        print(
            f"\r🚛💨  Download ETOPO1 {top} Progress: {chunk_progress:.2f}% of {total_size_MB:.1f} MB\r",
            end="",
        )

    if coarsen == 1:
        coarsen = None
    if thin == 1:
        thin = None
    assert not all([coarsen, thin]), "Use `coarsen` or `thin`, not both."

    # If the ETOPO1 data does not exists, then download it.
    # The coarsen method is slow, so save a copy to load.
    # The thin method is fast, so don't worry about saving a copy.
    src = f"http://iridl.ldeo.columbia.edu/SOURCES/.NOAA/.NGDC/.ETOPO1/.z_{top}/data.nc"
    dst = Path(f"~/.local/share/ETOPO1/ETOPO1_{top}.nc").expanduser()
    dst_coarsen = Path(
        f"~/.local/share/ETOPO1/ETOPO1_{top}_coarsen-{coarsen}.nc"
    ).expanduser()

    if not dst.exists():
        # Download the full ETOPO1 dataset
        if not dst.parent.exists():
            dst.parent.mkdir(parents=True)
        urllib.request.urlretrieve(src, dst, _reporthook)
        print(f"{' ':70}", end="")

    if coarsen:
        if dst_coarsen.exists():
            ds = xr.open_dataset(dst_coarsen)
        else:
            ds = xr.open_dataset(dst)
            ds = ds.coarsen({"lon": coarsen, "lat": coarsen}, boundary="pad").mean()
            ds.to_netcdf(dst_coarsen)
    else:
        ds = xr.open_dataset(dst)
        if thin:
            ds = ds.thin(thin)

    return ds[f"z_{top}"]


def inset_global_map(
    ax: GeoAxes,
    x: float = 0.95,
    y: float = 0.95,
    size: float = 0.3,
    theme: EasyMapTheme | ThemeStyle | None = None,
    facecolor: str = "#f88d0083",
    kind: Literal["point", "area"] = "area",
) -> GeoAxes:
    """Add an inset map showing the location of the main map on the globe.

    This was pieced together from these resources
    - https://predictablysunny.com/posts/inset_map_cartopy/
    - https://scitools.org.uk/cartopy/docs/latest/gallery/lines_and_polygons/effects_of_the_ellipse.html#sphx-glr-gallery-lines-and-polygons-effects-of-the-ellipse-py
    - https://stackoverflow.com/a/53712048/2383070

    Parameters
    ----------
    ax : a cartopy axes
        A cartopy axes with the extent already set (not global).
    x, y : float
        Center of the inset, from 0 to 1 across the main map.
    size : float
        Width and height of the inset, as a part of the main map.
    theme : str or dict
        See `EasyMap`. Default is the theme of the main map.
    facecolor : color
        Color that marks the location.
    kind : {'point', 'area'}
        If 'area', display the area of the data on the global map.
        If 'point', display the center point of the map extent.
    """
    if kind not in {"point", "area"}:
        raise ValueError("`kind` must be either 'point' or 'area'.")

    # ======================
    # Find the extent center
    west, east, south, north = ax.get_extent(crs=ax.projection)
    center_lon, center_lat = pc.transform_point(
        (west + east) / 2, (south + north) / 2, src_crs=ax.projection
    )

    # ====================
    # Create the Inset Map

    # Location and size of inset on axis
    inset_x = x
    inset_y = y
    inset_size = size

    # Create and position inset
    ortho = ccrs.Orthographic(central_latitude=center_lat, central_longitude=center_lon)
    ax_inset = ax.inset_axes(
        [inset_x - inset_size / 2, inset_y - inset_size / 2, inset_size, inset_size],
        projection=ortho,
    )
    ax_inset.set_global()
    ax_inset.set_zorder(1000000)  # make sure the inset is on top of everything

    # ===================
    # Inset Map Cosmetics
    if theme is None and isinstance(getattr(ax, "EasyMap", None), EasyMap):
        theme = ax.EasyMap.theme_dict
    EasyMap(
        ax=ax_inset, theme=theme, theme_figure=False, add_coastlines=False
    ).LAND().OCEAN()

    ax_inset.gridlines(
        xlocs=range(-180, 180, 10),
        ylocs=range(-90, 91, 10),
        lw=0.1,
        alpha=0.2,
    )

    if kind == "point":
        ax_inset.scatter(center_lon, center_lat, facecolor=facecolor, transform=pc)
    else:
        # Add the outline of the main map. It needs points along its sides, as
        # they are curved on the globe.
        ring = sgeom.box(west, south, east, north).exterior
        ax_inset.add_geometries(
            [shapely.segmentize(ring, ring.length / 800)],
            crs=ax.projection,
            facecolor=facecolor,
        )

    return ax_inset


def state_polygon(
    state: str | None = None,
    country: str = "USA",
    county: str | None = None,
    verbose: bool = True,
):
    """
    Return a shapely polygon of US state boundaries or country borders.

    GeoJSON Data: https://raw.githubusercontent.com/johan/world.geo.json
    Helpful tip: https://medium.com/@pramukta/recipe-importing-geojson-into-shapely-da1edf79f41d

    Parameters
    ----------
    state : str
        Abbreviated state {'UT', 'CA', 'ID', etc.}
    country : str
        Abbreviated country {'USA', 'CAN', 'MEX', 'DEU', 'FRA', 'CHN', 'RUS', etc.}
    county : str
        Abbreviated county (for US states only)
    """
    if country == "USA":
        if county is None:
            URL = f"https://raw.githubusercontent.com/johan/world.geo.json/master/countries/USA/{state.upper()}.geo.json"
        else:
            URL = f"https://raw.githubusercontent.com/johan/world.geo.json/master/countries/USA/{state.upper()}/{county}.geo.json"
    else:
        URL = f"https://raw.githubusercontent.com/johan/world.geo.json/master/countries/{country.upper()}.geo.json"

    f = requests.get(URL, timeout=30)
    if f.status_code == 404:
        raise ValueError(f"There are no borders for {state=}, {country=}, {county=}.")

    features = f.json()["features"]
    poly = sgeom.GeometryCollection(
        [sgeom.shape(feature["geometry"]).buffer(0) for feature in features]
    )

    if verbose:
        print(
            "Here's the Polygon; you may need to do `_.geoms[i]` to get Polygons from the shape."
        )

    return poly


# Land and water are pale (or dark), so that the data on them has the strongest
# colors. Lakes and rivers are stronger than the ocean, as they are small. Names have a contrast of at least 7 to their outline and to the land.
EASYMAP_THEMES: dict[str, ThemeStyle] = {
    # Warm white and light blue.
    "default": {
        "land": "#f6f4ee",
        "land1": "#e9e6dc",
        "water": "#c9dfee",
        "lake": "#aecfe6",
        "river": "#7fb2d6",
        "playa": "#eadfc8",
        "road": "#d08c60",
        "edgecolor": "#223040",
        "inner": "#394959",
        "text": "#111a24",
        "alpha_mask": "#ffffff",
        "facecolor": None,
    },
    # Almost white, for data with many colors.
    "light": {
        "land": "#fafafa",
        "land1": "#f0f1f2",
        "water": "#e6ebef",
        "lake": "#d3dee7",
        "river": "#b3c5d3",
        "playa": "#f0ede6",
        "road": "#c9b8a6",
        "edgecolor": "#46525e",
        "inner": "#5a6672",
        "text": "#1f2933",
        "alpha_mask": "#ffffff",
        "facecolor": "#fafafa",
    },
    # Gray land and white water.
    "gray": {
        "land": "#d6d9dc",
        "land1": "#c6cace",
        "water": "#f4f6f7",
        "lake": "#eaf1f6",
        "river": "#f7fafc",
        "playa": "#c9c4bb",
        "road": "#a8917a",
        "edgecolor": "#4b545d",
        "inner": "#66707a",
        "text": "#20262c",
        "alpha_mask": "#ffffff",
        "facecolor": "#d6d9dc",
    },
    # Black, white and gray, for paper.
    "print": {
        "land": "#ececec",
        "land1": "#dcdcdc",
        "water": "#ffffff",
        "lake": "#ffffff",
        "river": "#8a8a8a",
        "playa": "#d8d8d8",
        "road": "#8c8c8c",
        "edgecolor": "#111111",
        "inner": "#333333",
        "text": "#000000",
        "alpha_mask": "#ffffff",
        "facecolor": "#ececec",
    },
    # Green land and blue water.
    "natural": {
        "land": "#e3ead4",
        "land1": "#d3ddbf",
        "water": "#a8d0e6",
        "lake": "#86bfdd",
        "river": "#5ba3cb",
        "playa": "#ead9b5",
        "road": "#c8825a",
        "edgecolor": "#35505c",
        "inner": "#4d6670",
        "text": "#1d3038",
        "alpha_mask": "#ffffff",
        "facecolor": "#e3ead4",
    },
    # The colors of an old atlas.
    "sand": {
        "land": "#f3e9d7",
        "land1": "#e8d9bd",
        "water": "#b5d0d3",
        "lake": "#96bcc1",
        "river": "#6c9ea6",
        "playa": "#e3c9a0",
        "road": "#b9683f",
        "edgecolor": "#5b4a3a",
        "inner": "#77634f",
        "text": "#3a2e23",
        "alpha_mask": "#fffaf1",
        "facecolor": "#f3e9d7",
    },
    # Deep blue water, for when the land matters.
    "ocean": {
        "land": "#f3f1ea",
        "land1": "#e4e0d5",
        "water": "#2b6a8f",
        "lake": "#5b9cbf",
        "river": "#4b8fb4",
        "playa": "#e5d9bf",
        "road": "#c98a5b",
        "edgecolor": "#123a52",
        "inner": "#3d6074",
        "text": "#0f2c3e",
        "alpha_mask": "#ffffff",
        "facecolor": "#f3f1ea",
    },
    # For radar, satellite images and smoke.
    "dark": {
        "land": "#22272e",
        "land1": "#2f363f",
        "water": "#12161b",
        "lake": "#1d3a4f",
        "river": "#4a7391",
        "playa": "#3b352c",
        "road": "#b0793f",
        "edgecolor": "#a9b4c0",
        "inner": "#8d99a6",
        "text": "#f2f5f8",
        "alpha_mask": "#12161b",
        "facecolor": "#22272e",
        "border": "#a9b4c0",
        "inner_alpha": 0.5,  # Faint lines are not visible on dark land.
        "figure": "#181c21",
    },
    # Dark blue.
    "night": {
        "land": "#1f3450",
        "land1": "#2b4465",
        "water": "#0c1a2e",
        "lake": "#15406b",
        "river": "#4a7fb5",
        "playa": "#4a4338",
        "road": "#cf9450",
        "edgecolor": "#b7cbe3",
        "inner": "#94abc6",
        "text": "#eef4fb",
        "alpha_mask": "#0c1a2e",
        "facecolor": "#1f3450",
        "border": "#b7cbe3",
        "inner_alpha": 0.5,
        "figure": "#152438",
    },
    # Strong contrast, for slides with a black background.
    "black": {
        "land": "#111111",
        "land1": "#222222",
        "water": "#000000",
        "lake": "#1c2f3d",
        "river": "#4f6b7f",
        "playa": "#2a2a2a",
        "road": "#9c6b3c",
        "edgecolor": "#f0f0f0",
        "inner": "#c8c8c8",
        "text": "#ffffff",
        "alpha_mask": "#000000",
        "facecolor": "#111111",
        "inner_alpha": 0.5,
        "figure": "#000000",
    },
}
for _theme in EASYMAP_THEMES.values():
    _theme.setdefault("border", _theme["inner"])
    _theme.setdefault("inner_alpha", 0.15)
    _theme.setdefault("figure", _theme["facecolor"] or "#ffffff")
EASYMAP_THEMES["grey"] = EASYMAP_THEMES["gray"]


# Where elements are drawn. Areas are below data such as `pcolormesh` and
# `contourf` (1), and lines are above it (1.5).
_ZORDER = {
    "image": 0,
    "mask": 0.1,
    "playa": 0.2,
    "lake": 0.3,
    "coastline": 100,
    "place": 101,
}


def _get_theme(theme: str | Mapping[str, Any] | None) -> tuple[str, ThemeStyle]:
    """Return the name and the colors of a theme."""
    if theme is None:
        theme = "default"
    if isinstance(theme, str):
        name = theme.lower()
        if name not in EASYMAP_THEMES:
            valid_themes = ", ".join(sorted(EASYMAP_THEMES))
            raise ValueError(f"Unknown theme {name!r}. Choose from: {valid_themes}.")
        return name, EASYMAP_THEMES[name]
    unknown = set(theme) - set(EASYMAP_THEMES["default"])
    if unknown:
        valid_colors = ", ".join(EASYMAP_THEMES["default"])
        raise ValueError(
            f"Unknown colors {sorted(unknown)} in the theme. Choose from: {valid_colors}."
        )
    for name, known in EASYMAP_THEMES.items():
        if theme == known:
            return name, known
    colors: Any = {**EASYMAP_THEMES["default"], **theme}
    colors["border"] = theme.get("border", colors["inner"])
    colors["figure"] = theme.get("figure", colors["facecolor"] or "#ffffff")
    return "custom", colors


class _FigureLabels(Artist):
    """
    Makes everything around a dark map dark, with light titles, labels and ticks.

    Regular plots and legends next to the map are dark, too.

    It draws nothing. It is the first artist of the figure, and changes the others
    just before they are drawn, as most are added after the map was made.
    """

    def __init__(self, color: str, background: str) -> None:
        super().__init__()
        self.color = color
        self.background = background
        self.set_zorder(-np.inf)
        self.set_in_layout(False)

    def _recolor(self, texts: Iterable[Text], default: str) -> None:
        """Change texts that have the default color, and none that the user chose."""
        for text in texts:
            if same_color(text.get_color(), default):
                text.set_color(self.color)

    def _darken(self, ax: Axes, color: str) -> None:
        """Change the inside of a regular plot, if it has the default background."""
        if isinstance(ax, GeoAxes) or hasattr(ax, "_colorbar"):
            return
        if not same_color(ax.get_facecolor(), plt.rcParams["axes.facecolor"]):
            return
        ax.set_facecolor(self.background)
        # Names on bright data are easier to read as they are.
        filled = any(isinstance(i, (QuadMesh, ContourSet)) for i in ax.collections)
        if not (ax.images or filled):
            self._recolor(ax.texts, color)

    def _darken_legend(self, legend: Legend, color: str) -> None:
        """Change a legend, if it has the default background."""
        frame = legend.get_frame()
        default = plt.rcParams["legend.facecolor"]
        if default == "inherit":
            default = plt.rcParams["axes.facecolor"]
        if frame.get_visible():
            if not same_color(to_rgb(frame.get_facecolor()), to_rgb(default)):
                return
            frame.set_facecolor(self.background)
            frame.set_edgecolor(".35")
        self._recolor([*legend.get_texts(), legend.get_title()], color)

    def draw(self, renderer: Any) -> None:
        """Change the colors."""
        fig = self.get_figure(root=True)
        color = plt.rcParams["text.color"]
        self._recolor(fig.texts, color)
        title_color = plt.rcParams["axes.titlecolor"]
        for legend in fig.findobj(Legend):
            self._darken_legend(legend, color)
        for ax in fig.axes:
            self._darken(ax, color)
            titles = [ax.title, ax._left_title, ax._right_title]
            self._recolor(titles, color if title_color == "auto" else title_color)
            self._recolor(
                [ax.xaxis.label, ax.yaxis.label], plt.rcParams["axes.labelcolor"]
            )
            for axis in (ax.xaxis, ax.yaxis):
                for which in ("major", "minor"):
                    chosen = axis.get_tick_params(which=which)
                    wanted = {"color": self.color, "labelcolor": self.color}
                    new = {k: v for k, v in wanted.items() if k not in chosen}
                    if new:
                        axis.set_tick_params(which=which, **new)
                self._recolor(
                    [axis.offsetText], plt.rcParams[f"{axis.axis_name}tick.color"]
                )
            for spine in ax.spines.values():
                if same_color(spine.get_edgecolor(), plt.rcParams["axes.edgecolor"]):
                    # The frame of a map should not be stronger than its lines.
                    spine.set_edgecolor(
                        ".35" if isinstance(ax, GeoAxes) else self.color
                    )
            for grid in ax.findobj(Gridliner):
                for style in (grid.xlabel_style, grid.ylabel_style):
                    if "color" not in style:
                        style["color"] = self.color


def _is_dark(color: Any) -> bool:
    return rgb_to_hsv(to_rgb(color))[2] < 0.5


def _color_figure(fig: Any, background: str) -> None:
    """Set the background of a figure, and make the rest of it fit."""
    fig.set_facecolor(background)
    for artist in [i for i in fig.artists if isinstance(i, _FigureLabels)]:
        artist.remove()
    if _is_dark(background):
        fig.add_artist(_FigureLabels("#d5d8e0", background))


def _clean_style(kwargs: Mapping[str, Any], *, area: bool = False) -> dict[str, Any]:
    """
    Use one name for each keyword, so that one style can replace another.

    Matplotlib accepts both ``lw`` and ``linewidth``, but not at the same time.
    ``color`` is the color of the line, or of the inside of an area.
    """
    style = normalize_kwargs(dict(kwargs), Collection)
    color = style.pop("color", None)
    if color is not None:
        style.setdefault("facecolor" if area else "edgecolor", color)
    return style


@functools.cache
def _natural_earth(category: str, name: str, scale: str) -> list[Any]:
    """
    Read the areas of a file of Natural Earth.

    Cartopy needs a minute to read the ocean at 10m: for each island, it looks in
    Python which ocean it is in. This gives the same shapes in half a second.
    """
    import shapefile  # Cartopy has it too.

    file = shapereader.natural_earth(scale, category, name)
    areas = []
    with shapefile.Reader(file) as reader:
        for shape in reader.iterShapes():
            ends = [*shape.parts[1:], len(shape.points)]
            rings = np.array(
                [
                    shapely.linearrings(shape.points[start:end])
                    for start, end in zip(shape.parts, ends, strict=True)
                ]
            )
            is_hole = shapely.is_ccw(rings)
            islands, parts = rings[is_hole], shapely.polygons(rings[~is_hole])
            if len(islands):
                owner: dict[int, int] = {}
                size = shapely.area(parts)
                pairs = shapely.STRtree(islands).query(parts, predicate="covers")
                for part, island in pairs.T.tolist():
                    # An island in a lake on an island is in more than one.
                    if island not in owner or size[part] < size[owner[island]]:
                        owner[island] = part
                inside: list[list[Any]] = [[] for _ in parts]
                for island, part in owner.items():
                    inside[part].append(islands[island])
                parts = [
                    shapely.polygons(part.exterior, holes or None)
                    for part, holes in zip(parts, inside, strict=True)
                ]
            areas.append(parts[0] if len(parts) == 1 else shapely.multipolygons(parts))
    return areas


def _has_edge(style: Mapping[str, Any]) -> bool:
    edge = style["edgecolor"]
    return not (isinstance(edge, str) and edge.lower() == "none")


class _NaturalEarthArea(feature.NaturalEarthFeature):
    """
    An area of Natural Earth, which is quick to read and to draw.

    The ocean is one shape. Cartopy transforms all of it, also for the map of a
    town. This gives it only the part that is on the map.
    """

    def __init__(self, area: feature.NaturalEarthFeature) -> None:
        super().__init__(area.category, area.name, area.scaler, **area.kwargs)
        # Cartopy keeps what it transformed as long as it gets the same shapes.
        self.last: tuple[Any, list[Any]] = (None, [])

    def geometries(self) -> Iterator[Any]:
        """Return the whole shapes."""
        return iter(_natural_earth(self.category, self.name, self.scale))

    def intersecting_geometries(self, extent: Any) -> Iterator[Any]:
        """Return the shapes in this extent, cut a little outside of it."""
        shapes = super().intersecting_geometries(extent)
        if extent is None or not np.all(np.isfinite(extent)):
            return shapes
        west, east, south, north = extent
        if east - west > 90:  # Maybe the edge of the Earth or a pole is on the map.
            return shapes
        if self.last[0] != tuple(extent):
            x, y = (east - west) / 10, (north - south) / 10
            box = shapely.box(west - x, south - y, east + x, north + y)
            cut = [shapely.intersection(shape, box) for shape in shapes]
            # A long straight edge would cross coasts near it after the projection,
            # and Cartopy would then mix up land and water.
            cut = [shapely.segmentize(shape, 1) for shape in cut]
            self.last = (tuple(extent), [shape for shape in cut if not shape.is_empty])
        return iter(self.last[1])


class EasyMap:
    """
    Build a Cartopy axes with commonly used map elements.

    Most of the time when using Cartopy, you simply need a standard map
    to quickly plot data onto. This class provides a fast, chainable API
    that covers 98% of typical Cartopy map generation needs.

    - Methods in CAPITALS add an element to the map, such as ``OCEAN()``.
    - Methods in lowercase change the extent or plot your data, such as
      ``center_extent()``.
    - All of them return the `EasyMap`, so they can be chained.
    - ``.ax`` is the Cartopy `GeoAxes`, for everything else.

    Each element has good defaults from the theme. Change them with keyword
    arguments of Matplotlib, such as ``STATES(color="red", lw=2)``. The style of
    an element is, from weak to strong:

    1. the theme and the defaults of the element
    2. the style you give to ``EasyMap(...)``, for all lines
    3. the style you give to the element

    Examples
    --------
    >>> ax = EasyMap("50m", theme="dark").OCEAN().LAND().STATES().ax

    Change one element, and give all others a thicker line

    >>> EasyMap(linewidth=1).BORDERS().STATES(color="red", alpha=1)

    Several maps in one figure

    >>> maps = EasyMap.subplots(1, 2, extent="CONUS").OCEAN().STATES()
    """

    def __init__(
        self,
        scale: Scale = "110m",
        ax: GeoAxes | None = None,
        crs: ccrs.CRS | None = None,
        *,
        extent: MapExtent | Literal["global"] | None = None,
        figsize: float | Sequence[float] | None = None,
        fignum: int | None = None,
        dpi: float | None = None,
        theme: EasyMapTheme | Mapping[str, Any] | None = None,
        theme_figure: bool | None = None,
        add_coastlines: bool = True,
        facecolor: str | None = None,
        coastlines_kw: Mapping[str, Any] | None = None,
        verbose: bool | Literal["debug"] = False,
        **kwargs: Any,
    ) -> None:
        """
        Initialize a Cartopy axes.

        Coastlines are added automatically. Use other methods to add
        other common features to the Cartopy axes.

        Parameters
        ----------
        scale : {'110m', '50m', '10m'}
            The level of detail of all elements. Each element also has its own
            ``scale``.
            .. note::  Maps of large areas take longer to draw with ``'10m'``.
        ax : cartopy axes
            The axes to add the elements to.
            If None, use the current axes if it is a map with the projection
            ``crs``, or else create a new map.
        crs : cartopy.crs
            Coordinate reference system (aka "projection") of a new map.
            Default is ccrs.PlateCarree.
        extent : str, tuple, or xarray object
            The part of the Earth to show:

            - ``"CONUS"``, or a quarter of the Earth ``"NW"``, ``"NE"``,
              ``"SW"``, ``"SE"``
            - ``"global"``
            - ``(west, east, south, north)`` in degrees
            - a Dataset or DataArray, to show the area of its grid
        figsize : tuple or float
            Set the figure size.
            If single number given, then will make a square figure.
        fignum : int
            If given, create a new figure and subplot for the given crs.
            (This might be handy in a loop when you want to create maps on
            several figures instead of plotting on the same figure.)
        dpi : float
            Set the figure dpi
        theme : str or dict
            A name from ``EASYMAP_THEMES``, or a dict with your own colors. Those
            that it does not have are from the default theme. To change another
            theme, use ``EASYMAP_THEMES["dark"] | {"water": "navy"}``.
            If None, a map that already has a theme keeps it.
        theme_figure : bool
            Whether the theme is also for the figure around the map. A dark theme
            does this by default, so that the background, other plots and legends
            are dark, and titles, labels and colorbars are light. Use False for a
            white figure. Colors that you choose stay. A figure with several maps is
            dark if all of them are.

            For a slide that has its own background, save only the map and the
            labels with ``fig.savefig("map.png", facecolor="none")``.
        add_coastlines : bool
            For convenience, the coastlines are added to the axes by default.
            This can be turned off and instead controlled with the COASTLINES
            method.
        facecolor : str
            Color of the background: any color, or one from the theme, such as
            ``"land"`` or ``"water"``.
        coastlines_kw : dict
            kwargs for the default COASTLINES method.
        verbose : bool or {'debug'}
            Print setup messages, or print feature details with ``"debug"``.
        **kwargs
            Style for all lines, such as ``linewidth``, ``edgecolor`` or
            ``linestyle``. Others, such as ``alpha`` and ``zorder``, are also
            for areas.

        Examples
        --------
        >>> feat = EasyMap()
        >>> feat.OCEAN().STATES()
        >>> ax = feat.ax

        Alternatively,

        >>> ax = EasyMap().ax
        >>> feat = ax.EasyMap
        >>> feat.OCEAN().STATES()

        Add a scatter plot from a dataframe supported by Narwhals, such as a
        pandas or Polars DataFrame (requires ``pip install 'herbie-data[plot]'``):

        >>> EasyMap().scatterplot(df, hue="station_type")
        """
        if figsize is not None:
            if np.ndim(figsize) == 0:
                figsize = (figsize, figsize)
            if len(figsize) != 2:
                raise ValueError("figsize must be a number or two numbers.")
        # Check these before there is a figure.
        if theme is not None:
            _get_theme(theme)

        self.scale = scale
        self.figsize = figsize
        self.fignum = fignum
        self.dpi = dpi
        self.verbose = verbose
        self.kwargs: dict[str, Any] = _clean_style(kwargs)
        self.ax: GeoAxes = check_cartopy_axes(
            ax=ax, crs=crs, fignum=fignum, verbose=verbose
        )
        self.crs = self.ax.projection

        before = getattr(self.ax, "EasyMap", None)
        if theme is None and before is not None:
            theme = before.theme_dict
        if theme_figure is None and before is not None:
            theme_figure = before.theme_figure
        self.theme_figure = theme_figure
        self.theme, self.theme_dict = _get_theme(theme)
        self.land = self.theme_dict["land"]
        self.land1 = self.theme_dict["land1"]
        self.water = self.theme_dict["water"]

        # In a round-about way, you can get this EasyMap object from the axes
        # >>> ax = EasyMap().ax
        # >>> ax.EasyMap.STATES()
        self.ax.EasyMap = self

        # Instead of applying both LAND and OCEAN, it may be faster to just set
        # the facecolor to land and then only apply the OCEAN method.
        if facecolor is not None:
            if isinstance(facecolor, str):
                facecolor = self.theme_dict.get(facecolor.lower()) or facecolor
            self.ax.set_facecolor(facecolor)
        elif before is None and self.theme_dict["facecolor"] is not None:
            self.ax.set_facecolor(self.theme_dict["facecolor"])
        if before is None or before.theme_dict is not self.theme_dict:
            self.ax.spines["geo"].set_edgecolor(self.theme_dict["edgecolor"])

        fig = self.ax.get_figure(root=True)
        if theme_figure is None:
            # Not if the figure already has another color.
            white = same_color(fig.get_facecolor(), plt.rcParams["figure.facecolor"])
            theme_figure = white and _is_dark(self.theme_dict["figure"])
        if theme_figure:
            _color_figure(fig, self.theme_dict["figure"])
        if figsize is not None:
            fig.set_size_inches(*figsize)
        if dpi is not None:
            fig.set_dpi(dpi)

        # Attach my custom methods
        GeoAxes.adjust_extent = _adjust_extent
        GeoAxes.center_extent = _center_extent
        GeoAxes.copy_extent = _copy_extent
        GeoAxes.scatterplot = _scatterplot

        if extent is not None:
            _apply_extent(self.ax, extent)
        if add_coastlines:
            # Default map will automatically add COASTLINES
            self.COASTLINES(**(coastlines_kw or {}))

    @classmethod
    def subplots(
        cls,
        nrows: int = 1,
        ncols: int = 1,
        *,
        crs: ccrs.CRS | Sequence[Any] | None = None,
        extent: Any = None,
        theme: Any = None,
        scale: Scale | Sequence[Any] = "110m",
        figsize: float | Sequence[float] | None = None,
        dpi: float | None = None,
        layout: str | None = "compressed",
        gridspec_kw: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> EasyMapGrid:
        """
        Create a figure with a grid of maps.

        This is ``plt.subplots`` for maps. Add elements to all maps at once, or
        to one of them.

        Parameters
        ----------
        nrows, ncols : int
            Number of rows and columns.
        crs : cartopy.crs or list
            Projection of all maps, or a list with one for each panel. In a list,
            None makes a regular Matplotlib axes. Default is ccrs.PlateCarree.
        extent, theme, scale
            See `EasyMap`. For all maps, or a list with one for each panel.
        figsize : tuple or float
            Size of the figure. By default it fits the shape of the maps.
        dpi : float
            The figure dpi.
        layout : str
            How Matplotlib arranges the panels. The default keeps maps close to
            each other, and leaves room for titles and colorbars. Use None if you
            want to use ``plt.tight_layout`` or ``plt.subplots_adjust``.
        gridspec_kw : dict
            Passed to ``Figure.add_gridspec``, such as ``width_ratios``.
        **kwargs
            All other options of `EasyMap`.

        Returns
        -------
        EasyMapGrid

        Examples
        --------
        >>> maps = EasyMap.subplots(1, 3, extent="CONUS").OCEAN().STATES()
        >>> for ax, field in zip(maps.axes.flat, fields):
        ...     p = ax.pcolormesh(field.longitude, field.latitude, field, transform=pc)
        >>> maps.fig.colorbar(p, ax=maps.axes)

        Change one map

        >>> maps[0].COUNTIES()

        Two projections, and a regular axes for a line plot

        >>> maps = EasyMap.subplots(
        ...     1, 3, crs=[ccrs.NorthPolarStereo(), ccrs.SouthPolarStereo(), None]
        ... )
        >>> maps[2].plot([1, 2, 3])
        """
        for name in {"ax", "fignum"} & set(kwargs):
            raise TypeError(f"EasyMap.subplots() makes a new figure; remove {name!r}.")
        panels = nrows * ncols
        projections = _for_each_panel("crs", pc if crs is None else crs, panels)
        options = {
            "scale": _for_each_panel("scale", scale, panels),
            "theme": _for_each_panel("theme", theme, panels),
            "extent": _for_each_panel("extent", extent, panels),
        }
        if kwargs.get("theme_figure") is None:
            # One dark map among light ones does not make the figure dark.
            maps = zip(options["theme"], projections, strict=True)
            themes = [_get_theme(t)[1] for t, crs in maps if crs is not None]
            if not all(_is_dark(theme["figure"]) for theme in themes):
                kwargs["theme_figure"] = False

        fig = plt.figure(dpi=dpi, layout=layout)
        grid = fig.add_gridspec(nrows, ncols, **(gridspec_kw or {}))
        axes = np.empty(panels, dtype=object)
        for i, projection in enumerate(projections):
            axes[i] = fig.add_subplot(grid[i], projection=projection)
            if projection is not None:
                chosen = {name: values[i] for name, values in options.items()}
                chosen["scale"] = chosen["scale"] or "110m"
                cls(ax=axes[i], **chosen, **kwargs)

        if figsize is None:
            # Each row is as high as the highest map in it.
            shapes = [
                np.ptp(ax.get_ylim()) / np.ptp(ax.get_xlim())
                if isinstance(ax, GeoAxes)
                else 0.6
                for ax in axes
            ]
            rows = np.clip(shapes, 0.4, 1.3).reshape(nrows, ncols).max(axis=1)
            width = min(6.0, max(3.0, 14 / ncols))
            heights = width * rows + 0.3  # For a title.
            if "height_ratios" not in (gridspec_kw or {}):
                grid.set_height_ratios(heights)
            figsize = (width * ncols, heights.sum())
        elif np.ndim(figsize) == 0:
            figsize = (figsize, figsize)
        fig.set_size_inches(*figsize)
        return EasyMapGrid(fig, axes.reshape(nrows, ncols))

    # ================
    # Extents and data
    def adjust_extent(
        self,
        pad: ExtentPadding = "auto",
        fraction: float = 0.05,
        verbose: bool = False,
    ) -> EasyMap:
        """Make the extent larger or smaller. ``ax.adjust_extent`` explains it."""
        _adjust_extent(self.ax, pad=pad, fraction=fraction, verbose=verbose)
        return self

    def center_extent(
        self,
        lon: float | None = None,
        lat: float | None = None,
        city: str | None = None,
        state: str | None = None,
        *,
        pad: ExtentPadding = "auto",
        verbose: bool = False,
    ) -> EasyMap:
        """
        Center the map on coordinates, a city, or a US state.

        The map stops at the edge of its projection. Near the date line, use
        ``EasyMap(crs=ccrs.PlateCarree(central_longitude=180))`` to show both sides.
        """
        _center_extent(self.ax, lon, lat, city, state, pad=pad, verbose=verbose)
        return self

    def copy_extent(self, src_ax: GeoAxes | EasyMap) -> EasyMap:
        """Copy the extent of another map."""
        _copy_extent(self.ax, src_ax.ax if isinstance(src_ax, EasyMap) else src_ax)
        return self

    def scatterplot(
        self, data: Any, x: str = "longitude", y: str = "latitude", **kwargs: Any
    ) -> EasyMap:
        """Plot the points of a dataframe with ``seaborn.scatterplot``."""
        _scatterplot(self.ax, data, x=x, y=y, **kwargs)
        return self

    # ===================
    # How things are added
    def _debug(self, name: str, style: Any) -> None:
        if self.verbose == "debug":
            print(f"🐛 {name}:", style)

    def _halo(self) -> withStroke:
        """Make text readable over data and lines."""
        return withStroke(linewidth=2.2, foreground=self.theme_dict["alpha_mask"])

    def _add_lines(
        self,
        name: str,
        what: feature.Feature,
        given: Mapping[str, Any],
        **defaults: Any,
    ) -> EasyMap:
        """Add an element that is drawn as lines."""
        style = {
            "linewidth": 0.75,
            "edgecolor": self.theme_dict["inner"],
            "facecolor": "none",
            **defaults,
            **self.kwargs,
            **_clean_style(given),
        }
        self.ax.add_feature(what, **style)
        self._debug(name, style)
        return self

    def _add_area(
        self,
        name: str,
        what: feature.Feature,
        given: Mapping[str, Any],
        **defaults: Any,
    ) -> EasyMap:
        """Add an element that is filled with a color. It has no edge by default."""
        # The style of the whole map is for its lines.
        lines = {"edgecolor", "linewidth", "linestyle", "facecolor"}
        shared = {key: v for key, v in self.kwargs.items() if key not in lines}
        style = {
            "linewidth": 0.75,
            "edgecolor": "none",
            **defaults,
            **shared,
            **_clean_style(given, area=True),
        }
        if isinstance(what, feature.NaturalEarthFeature) and not _has_edge(style):
            what = _NaturalEarthArea(what)
        self.ax.add_feature(what, **style)
        self._debug(name, style)
        return self

    # ========================
    # Commonly needed features
    def COASTLINES(self, *, scale: Scale | None = None, **kwargs: Any) -> EasyMap:
        """Add coastlines to map."""
        return self._add_lines(
            "COASTLINES",
            feature.COASTLINE.with_scale(scale or self.scale),
            kwargs,
            edgecolor=self.theme_dict["edgecolor"],
            zorder=_ZORDER["coastline"],
        )

    def BORDERS(self, *, scale: Scale | None = None, **kwargs: Any) -> EasyMap:
        """Add country borders to map (excludes coastlines)."""
        what = feature.BORDERS.with_scale(scale or self.scale)
        color = self.theme_dict["border"]
        return self._add_lines("BORDERS", what, kwargs, edgecolor=color, linewidth=0.5)

    def STATES(self, *, scale: Scale | None = None, **kwargs: Any) -> EasyMap:
        """State and Province borders.

        Note: If scale="110m", only the US States are drawn.
              If scale="50m", then more country states/provinces are drawn.
              If scale="10m", then even *more* countries drawn.
        """
        what = feature.STATES.with_scale(scale or self.scale)
        alpha = self.theme_dict["inner_alpha"]
        return self._add_lines("STATES", what, kwargs, alpha=alpha)

    def STATES2(self, **kwargs: Any) -> EasyMap:
        """States and Provinces (US, Canada, Australia, Brazil, China, India, etc.).

        Alternative source for data than provided by STATES.
        """
        what = feature.NaturalEarthFeature(
            "cultural", "admin_1_states_provinces_lines", "50m"
        )
        alpha = self.theme_dict["inner_alpha"]
        return self._add_lines("STATES2", what, kwargs, alpha=alpha)

    def COUNTIES(
        self, counties_scale: Literal["20m", "5m", "500k"] = "20m", **kwargs: Any
    ) -> EasyMap:
        """Add US counties to map."""
        valid = ("20m", "5m", "500k")
        if counties_scale not in valid:
            raise ValueError(f"counties_scale must be one of {valid}.")
        what = USCOUNTIES.with_scale(counties_scale)
        alpha = self.theme_dict["inner_alpha"]
        return self._add_lines("COUNTIES", what, kwargs, linewidth=0.33, alpha=alpha)

    def OCEAN(self, *, scale: Scale | None = None, **kwargs: Any) -> EasyMap:
        """Add color-filled ocean area to map."""
        what = feature.OCEAN.with_scale(scale or self.scale)
        return self._add_area("OCEAN", what, kwargs, facecolor=self.water)

    def LAND(self, *, scale: Scale | None = None, **kwargs: Any) -> EasyMap:
        """Add color-filled land area to map."""
        what = feature.LAND.with_scale(scale or self.scale)
        return self._add_area("LAND", what, kwargs, facecolor=self.land)

    def RIVERS(self, *, scale: Scale | None = None, **kwargs: Any) -> EasyMap:
        """Add rivers to map."""
        what = feature.RIVERS.with_scale(scale or self.scale)
        color = self.theme_dict["river"]
        return self._add_lines("RIVERS", what, kwargs, edgecolor=color, linewidth=0.3)

    def LAKES(self, *, scale: Scale | None = None, **kwargs: Any) -> EasyMap:
        """Add color-filled lake area to map. Data is drawn over it."""
        return self._add_area(
            "LAKES",
            feature.LAKES.with_scale(scale or self.scale),
            kwargs,
            facecolor=self.theme_dict["lake"],
            zorder=_ZORDER["lake"],
        )

    # =============================
    # Less commonly needed features
    def TERRAIN(
        self,
        coarsen: int = 30,
        *,
        top: Literal["ice", "bedrock"] = "ice",
        kind: Literal["pcolormesh", "contourf"] = "pcolormesh",
        extent: MapExtent | None = None,
        **kwargs: Any,
    ) -> EasyMap:
        """
        Add terrain data from ETOPO1 dataset to map.

        Parameters
        ----------
        coarsen : int
            ETOPO1 data is a 1-minute arc dataset. This is huge.
            For global plots, you don't need this resolution, and can
            be happy with a 30-minute arc resolution (default).
        top : {"ice", "bedrock"}
            Top of the elevation model. "ice" is top of ice sheets in
            Greenland and Antarctica and "bedrock" is elevation of
            ground under the ice.
        kind : {"contourf", "pcolormesh"}
            Plot data as a contour plot or pcolormesh
        extent :
            Trim the huge dataset to a specific region. (Variable cases).

            - by hemisphere {"NE", "SE", "NW", "SW"}
            - by region {"CONUS"}
            - by extent (len==4 tuple/list), e.g. `[-130, -100, 20, 50]`
            - by xarray.Dataset (must have coordinates 'lat' and 'lon')
              TODO: Currently does not allow domains that cross -180 lon.
        **kwargs
            Passed to ``ax.pcolormesh`` or ``ax.contourf``.
        """
        # Crude estimation of what is land.
        da = self._elevation(top, coarsen, extent)
        defaults = {"cmap": "YlOrBr", "vmin": 0, "vmax": 8000}
        levels = range(0, 8000, 500)
        return self._add_relief(
            "TERRAIN", da.where(da >= 0), kind, levels, defaults | kwargs
        )

    def BATHYMETRY(
        self,
        coarsen: int = 30,
        *,
        top: Literal["ice", "bedrock"] = "ice",
        kind: Literal["pcolormesh", "contourf"] = "pcolormesh",
        extent: MapExtent | None = None,
        **kwargs: Any,
    ) -> EasyMap:
        """
        Add bathymetry data from ETOPO1 dataset to map.

        The parameters are the same as for `TERRAIN`.
        """
        # Crude estimation of what is water.
        da = self._elevation(top, coarsen, extent)
        defaults = {"cmap": "Blues_r", "vmin": -10000, "vmax": 0}
        levels = range(-10000, 1, 500)
        return self._add_relief(
            "BATHYMETRY", da.where(da <= 0), kind, levels, defaults | kwargs
        )

    @staticmethod
    def _elevation(top: Any, coarsen: int, extent: MapExtent | None) -> xr.DataArray:
        """Return the heights above the sea, and below it."""
        da = get_ETOPO1(top=top, coarsen=coarsen)
        if extent is None:
            return da
        west, east, south, north = _normalize_extent(extent)
        inside = (da.lon >= west) & (da.lon <= east)
        return da.where(inside & (da.lat >= south) & (da.lat <= north))

    def _add_relief(
        self,
        name: str,
        da: xr.DataArray,
        kind: str,
        levels: range,
        style: dict[str, Any],
    ) -> EasyMap:
        """Draw heights as colors."""
        style = {"zorder": _ZORDER["image"], "transform": pc, "levels": levels} | style
        # Each kind has its own way to choose the colors.
        unused = {"contourf": ("vmin", "vmax"), "pcolormesh": ("levels",)}
        if kind not in unused:
            raise ValueError(f"kind must be one of {tuple(unused)}.")
        for key in unused[kind]:
            style.pop(key)
        getattr(self.ax, kind)(da.lon, da.lat, da, **style)
        self._debug(name, style)
        return self

    def PLAYAS(self, **kwargs: Any) -> EasyMap:
        """Add color-filled playa area to map. Data is drawn over it."""
        return self._add_area(
            "PLAYAS",
            feature.NaturalEarthFeature("physical", "playas", "10m"),
            kwargs,
            facecolor=self.theme_dict["playa"],
            zorder=_ZORDER["playa"],
        )

    def TIMEZONE(self, **kwargs: Any) -> EasyMap:
        """Add timezone boundaries to map."""
        what = feature.NaturalEarthFeature("cultural", "time_zones", "10m")
        return self._add_lines("TIMEZONE", what, kwargs, linewidth=0.2, linestyle=":")

    def ROADS(
        self, road_types: str | Sequence[str] | None = None, **kwargs: Any
    ) -> EasyMap:
        """
        Add major roads to map.

        Parameters
        ----------
        road_types : None, str, list
            Filter the types of roads you want. The road type may be a single
            string or a list of road types.
            e.g. ['Major Highway', 'Secondary Highway']

        Notes
        -----
        The shapefile has many other road classifiers for each
        road, like "level" (Federal, State, Interstate), road "name",
        "length_km", etc. Filters for each of these could be added if I
        need them later.
        """
        if road_types is None:
            what = feature.NaturalEarthFeature("cultural", "roads", "10m")
        else:
            wanted = {road_types} if isinstance(road_types, str) else set(road_types)
            path = shapereader.natural_earth("10m", "cultural", "roads")
            roads = list(shapereader.Reader(path).records())
            valid = {road.attributes["type"] for road in roads}
            if not wanted <= valid:
                raise ValueError(
                    f"Unknown road types {sorted(wanted - valid)}. "
                    f"Choose from: {', '.join(sorted(valid))}."
                )
            what = feature.ShapelyFeature(
                [r.geometry for r in roads if r.attributes["type"] in wanted], pc
            )
        color = self.theme_dict["road"]
        return self._add_lines("ROADS", what, kwargs, edgecolor=color, linewidth=0.2)

    def PLACES(
        self,
        country: str | None = None,
        *,
        density: Literal[1, 2, 3, 4, 5] = 3,
        min_population: int | None = None,
        scatter: bool = True,
        labels: bool = True,
        label_kw: Mapping[str, Any] | None = None,
        scatter_kw: Mapping[str, Any] | None = None,
    ) -> EasyMap:
        """
        Add points and names of cities to map.

        The largest cities that have enough space are shown, and smaller ones if
        the map shows a smaller area. They are chosen when the map is drawn, so
        you can change the extent before or after this.

        The cities are from GeoNames (CC BY 4.0). The list is downloaded the first
        time, about 14 MB.

        Parameters
        ----------
        country : str
            Only cities of this country, such as 'United States' or 'US'.
        density : {1, 2, 3, 4, 5}
            From 1, for few cities, to 5.
        min_population : int
            Only cities with this many people. By default, it depends on the
            width of the map and the density.
        scatter : bool
            Add points
        labels : bool
            Add city names
        label_kw : dict
            Style of the names, such as ``fontsize`` or ``color``.
        scatter_kw : dict
            Style of the points, passed to ``ax.scatter``.
        """
        if density not in places.SPACE:
            raise ValueError("density must be a whole number from 1 to 5.")
        table = places.table()
        if country is not None:
            wanted = country.lower()
            names = [table[name].str.to_lowercase() for name in ("country", "code")]
            table = table.filter((names[0] == wanted) | (names[1] == wanted))
            if table.is_empty():
                raise ValueError(f"There are no cities for {country=}.")

        text = {
            "fontsize": 7.5,
            "color": self.theme_dict["text"],
            "verticalalignment": "center_baseline",
            "path_effects": [self._halo()],
            **normalize_kwargs(dict(label_kw or {}), Text),
        }
        points = {
            "s": 7,
            "edgecolors": self.theme_dict["alpha_mask"],
            "linewidths": 0.6,
            **(scatter_kw or {}),
        }
        if not {"c", "color", "facecolor", "facecolors"} & set(points):
            points["facecolors"] = self.theme_dict["text"]
        zorder = points.setdefault("zorder", _ZORDER["place"])

        artist = places.Places(
            self.ax,
            table,
            density=density,
            min_population=min_population,
            # They get their places when the map is drawn, just before they are.
            dots=self.ax.scatter([], [], **points) if scatter else None,
            text=text if labels else None,
        )
        artist.set_zorder(zorder - 0.001)
        self.ax.add_artist(artist)
        self.places = artist
        self._debug("PLACES", f"{points=}, {text=}")
        return self

    # ============
    # Tiled images
    def _add_tiles(
        self, name: str, tiles: Any, zoom: int, alpha: float, kwargs: dict[str, Any]
    ) -> EasyMap:
        """Add a tiled image, which is asked for when the map is drawn."""
        self.ax.add_image(tiles, zoom, **{"zorder": _ZORDER["image"]} | kwargs)
        if alpha < 1:
            # Need to manually put a layer over the tiles
            self.ax.add_feature(
                feature.ShapelyFeature([self.ax.projection.domain], self.ax.projection),
                facecolor=self.theme_dict["alpha_mask"],
                edgecolor="none",
                alpha=1 - alpha,
                zorder=_ZORDER["mask"],
            )
        self._debug(name, f"{zoom=}, {alpha=}")
        return self

    def STAMEN(
        self,
        style: Literal[
            "terrain-background", "terrain", "toner-background", "toner", "watercolor"
        ] = "terrain-background",
        zoom: int = 3,
        alpha: float = 1,
        **kwargs: Any,
    ) -> EasyMap:
        """
        Add Stamen map tiles to background.

        .. warning::
            Stamen stopped serving these tiles in 2023, and Cartopy warns about it.
            Stadia Maps has them now, but needs a key. With one, use
            ``ax.add_image(cartopy.io.img_tiles.StadiaMapsTiles(key, style), zoom)``.

        Set the extent of the map before you use a high zoom level.

        Parameters
        ----------
        style : {'terrain-background', 'terrain', 'toner-background', 'toner', 'watercolor'}
            Type of image tile
        zoom : int
            Zoom level between 0 and 11.
        alpha : float
            Alpha value (transparency); a value between 0 and 1.
        **kwargs
            Passed to ``ax.imshow``.
        """
        zoom = max(0, min(11, zoom))
        return self._add_tiles("STAMEN", cimgt.Stamen(style), zoom, alpha, kwargs)

    def OSM(self, zoom: int = 1, alpha: float = 1, **kwargs: Any) -> EasyMap:
        """
        Add Open Street Map tiles as background image.

        Set the extent of the map before you use a high zoom level.

        Parameters
        ----------
        zoom : int
            Zoom level between 0 and 19.
        alpha : float
            Alpha value (transparency); a value between 0 and 1.
        **kwargs
            Passed to ``ax.imshow``.
        """
        return self._add_tiles("OSM", cimgt.OSM(), zoom, alpha, kwargs)

    def STOCK(self, **kwargs: Any) -> EasyMap:
        """Show stock image background (suitable for full-globe images)."""
        self.ax.stock_img(**kwargs)
        return self

    def NASA(
        self,
        DATE: date | datetime,
        layer: str = "VIIRS_NOAA20_CorrectedReflectance_TrueColor",
        pixels: int = 1000,
        **kwargs: Any,
    ) -> EasyMap:
        """Add NASA image from Global Imagery Browse Service (GIBS).

        Parameters
        ----------
        DATE : date or datetime
            The a date for the image.
        layer : str
            The layer to add. Default is NOAA20 TrueColor. Others may
            be found at https://nasa-gibs.github.io/gibs-api-docs/available-visualizations/,
            or look at the URL for any map on NASA's Worldview tool
            https://worldview.earthdata.nasa.gov/

            - VIIRS_SNPP_L2_Sea_Surface_Temp_Day
            - MODIS_Terra_SurfaceReflectance_Bands143
            - MODIS_Combined_L3_White_Sky_Albedo_Daily
            - OrbitTracks_NOAA-20_Ascending

        pixels : int
            I don't actually think this number is pixels, but it is the number
            used at the HEIGHT and WIDTH argument in the URL. Larger number is
            higher resolution image.
        **kwargs
            Passed to ``ax.imshow``.
        """
        url = (
            "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?version=1.3.0"
            "&service=WMS"
            "&request=GetMap"
            "&format=image/png"
            "&STYLE=default"
            "&bbox=-90,-180,90,180"
            "&CRS=EPSG:4326"
            f"&HEIGHT={pixels}"
            f"&WIDTH={pixels}"
            f"&TIME={DATE:%Y-%m-%d}"
            f"&layers={layer}"
        )
        answer = requests.get(url, timeout=60)
        answer.raise_for_status()
        # An error of the service is a text, but with the status of a success.
        if not answer.content.startswith(b"\x89PNG"):
            raise ValueError(f"NASA has no image of {layer=}: {answer.text[:300]}")

        style = {"transform": pc, "origin": "upper", "zorder": _ZORDER["image"]}
        image = plt.imread(BytesIO(answer.content))
        self.ax.imshow(image, extent=(-180, 180, -90, 90), **style | kwargs)
        self._debug("NASA", url)
        return self

    # ==================
    # Other map elements
    def DOMAIN(
        self,
        x: xr.Dataset | xr.DataArray | np.ndarray,
        y: np.ndarray | None = None,
        *,
        text: str | None = None,
        method: Literal["fill", "cutout", "border"] = "cutout",
        facealpha: float = 0.25,
        text_kw: Mapping[str, Any] | None = None,
        text_kwargs: Mapping[str, Any] | None = None,
        **kwargs: Any,
    ) -> EasyMap:
        """
        Add a polygon of the domain boundary to a map.

        The border is drawn from the outside values of the latitude and
        longitude xarray coordinates or numpy array.
        Lat/lon values should be given as degrees. The polygons are kept as
        ``.domain_polygon`` and ``.domain_polygon_latlon``.

        Parameters
        ----------
        x : xarray.Dataset or numpy.ndarray
            If xarray, then should contain 'latitude' and 'longitude' coordinate.
            If numpy, then 2D numpy array for longitude and `y` arg is required.
        y : numpy.ndarray
            Only required if x is a numpy array.
            A numpy array of latitude values.
        text : str
            If not None, puts the string in the bottom left.
        method : {'fill', 'cutout', 'border'}
            Plot the domain as a filled area Polygon, a Cutout from the
            map, or as a simple border.
        facealpha : float between 0 and 1
            How dark the area is, if you do not give a ``facecolor``.
        text_kw : dict
            Passed to ``ax.text``. ``text_kwargs`` is its old name.
        """
        if method not in {"fill", "cutout", "border"}:
            raise ValueError("Method must be one of 'fill', 'cutout' or 'border'.")

        if isinstance(x, (xr.Dataset, xr.DataArray)):
            LON, LAT = _lonlat(x)
        elif isinstance(x, np.ndarray):
            if y is None:
                raise ValueError("Please supply a value for x and y")
            LON, LAT = x, y
        else:
            raise ValueError("Review your input")

        # Path of array outside border starting from the lower left corner
        # and going around the array counter-clockwise.
        outside = np.concatenate(
            [
                np.stack([LON[side], LAT[side]], axis=-1)
                for side in (np.s_[0, :], np.s_[:, -1], np.s_[-1, ::-1], np.s_[::-1, 0])
            ]
        )
        domain_polygon_latlon = sgeom.Polygon(outside)

        # Polygon in projection coordinates, without any points that run off
        # the projection map (i.e., point's value is `inf`).
        points = self.ax.projection.transform_points(pc, outside[:, 0], outside[:, 1])
        domain_polygon = sgeom.Polygon(points[~np.isinf(points).any(axis=1)][:, :2])

        style: dict[str, Any] = {
            "edgecolor": self.theme_dict["inner"],
            "linewidth": 1,
            "facecolor": (0, 0, 0, facealpha),
        }
        shape: Any = domain_polygon
        if method == "cutout":
            shape = self.ax.projection.domain.difference(domain_polygon)
        elif method == "border":
            shape = domain_polygon.exterior
            style["facecolor"] = "none"
        style |= _clean_style(kwargs, area=method != "border")
        self.ax.add_feature(
            feature.ShapelyFeature([shape], self.ax.projection), **style
        )
        self._debug("DOMAIN", style)

        if text:
            words = normalize_kwargs({**(text_kwargs or {}), **(text_kw or {})}, Text)
            defaults = {
                "verticalalignment": "bottom",
                "fontsize": 15,
                "color": self.theme_dict["text"],
                "path_effects": [self._halo()],
            }
            xx, yy = outside[0]
            self.ax.text(
                xx + 0.2, yy + 0.2, text, **{"transform": pc} | defaults | words
            )

        self.domain_polygon = domain_polygon
        self.domain_polygon_latlon = domain_polygon_latlon
        return self

    def INSET_GLOBE(
        self,
        x: float = 0.95,
        y: float = 0.95,
        size: float = 0.3,
        theme: EasyMapTheme | ThemeStyle | None = None,
        facecolor: str = "#f88d0083",
        kind: Literal["point", "area"] = "area",
    ) -> EasyMap:
        """
        Add a small globe that shows the location of this map.

        Set the extent first. The axes of the globe is ``.inset_ax``; to get it
        directly, use `inset_global_map`, which also explains the parameters.
        """
        self.inset_ax = inset_global_map(
            self.ax, x=x, y=y, size=size, theme=theme, facecolor=facecolor, kind=kind
        )
        return self


def _for_each_panel(name: str, value: Any, panels: int) -> list[Any]:
    """Return a value for each panel, from a list with them or one for all."""

    def is_list(value: Any) -> bool:
        if isinstance(value, np.ndarray):
            value = value.tolist()
        # Numbers are one extent.
        return isinstance(value, (list, tuple)) and not (
            value and all(np.isscalar(i) and not isinstance(i, str) for i in value)
        )

    if not is_list(value):
        return [value] * panels
    values = [i for row in value for i in (row if is_list(row) else [row])]
    if len(values) != panels:
        raise ValueError(f"{name} has {len(values)} values for {panels} panels.")
    return values


class EasyMapGrid:
    """
    Several maps in one figure, made by `EasyMap.subplots`.

    It has the same methods as `EasyMap`, such as ``OCEAN()``, which change all
    maps. ``maps[i]`` or ``maps[row, column]`` is one of them.

    Attributes
    ----------
    fig : matplotlib.figure.Figure
        The figure.
    axes : numpy.ndarray
        The axes, always with the shape (rows, columns).
    """

    def __init__(self, fig: Any, axes: np.ndarray) -> None:
        self.fig = fig
        self.axes = axes

    def __repr__(self) -> str:
        """Tell how many panels there are."""
        rows, columns = self.axes.shape
        return f"<EasyMapGrid: {rows} x {columns}>"

    def __len__(self) -> int:
        """Return the number of panels."""
        return self.axes.size

    def __iter__(self) -> Iterator[Any]:
        """Go through the panels, row by row."""
        return (getattr(ax, "EasyMap", ax) for ax in self.axes.flat)

    def __getitem__(self, place: int | tuple[int, int]) -> Any:
        """Return the `EasyMap` of a panel, or the axes if it is not a map."""
        ax = self.axes[place] if isinstance(place, tuple) else self.axes.flat[place]
        if not isinstance(ax, Axes):
            raise TypeError("Choose one panel, as in maps[2] or maps[0, 1].")
        return getattr(ax, "EasyMap", ax)

    def __dir__(self) -> list[str]:
        """Include the methods for all maps, for completion in notebooks."""
        shared = [i for i in vars(EasyMap) if i[0] != "_" and i != "subplots"]
        return sorted({*super().__dir__(), *shared})

    def __getattr__(self, name: str) -> Callable[..., EasyMapGrid]:
        """Return a method of `EasyMap` that changes all maps."""
        method = None if name.startswith("_") else vars(EasyMap).get(name)
        if not callable(method):
            hint = " Use .axes for all axes." if name == "ax" else ""
            raise AttributeError(f"EasyMapGrid has no attribute {name!r}.{hint}")

        @functools.wraps(method)
        def for_all(*args: Any, **kwargs: Any) -> EasyMapGrid:
            for panel in self:
                if isinstance(panel, EasyMap):
                    getattr(panel, name)(*args, **kwargs)
            return self

        return for_all
