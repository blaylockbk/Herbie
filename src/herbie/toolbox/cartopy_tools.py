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

import urllib.request
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, TypedDict, cast

import cartopy.crs as ccrs
import cartopy.feature as feature
import cartopy.io.img_tiles as cimgt
import matplotlib.pyplot as plt
import numpy as np
import requests
import shapely.geometry as sgeom
import xarray as xr
from cartopy.io import shapereader
from cartopy.mpl.geoaxes import GeoAxes
from metpy.plots import USCOUNTIES

try:
    import geopandas
except Exception:
    # warnings.warn(
    #    f'{e} Without geopandas, you cannot subset some NaturalEarthFeatures shapefiles, like "Major Highways" from roads.'
    # )
    pass

ExtentPadding = Literal["auto"] | float | dict[str, float]
MapExtent = (
    Literal["NW", "SW", "NE", "SE", "CONUS"]
    | list[float]
    | tuple[float, float, float, float]
    | xr.Dataset
    | xr.DataArray
    | None
)
EasyMapTheme = Literal[
    "default",
    "dark",
    "grey",
    "gray",
    "black",
    "black_white",
    "mario",
    "star_wars",
    "mono",
    "colorblind_friendly",
    "muted",
    "print",
    "high_contrast",
    "ocean",
    "retro",
    "night",
    "candy",
]


class ThemeStyle(TypedDict):
    """Color fields used by an EasyMap theme."""

    land: str
    land1: str
    water: str
    edgecolor: str
    playa: str
    lake: str
    river: str
    alpha_mask: str
    facecolor: str | None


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


def _normalize_extent(
    extent: MapExtent,
) -> tuple[float, float, float, float] | None:
    if extent is None:
        return None
    if isinstance(extent, str):
        if extent not in _extents:
            valid_extents = ", ".join(sorted(_extents))
            raise ValueError(
                f"Unknown extent {extent!r}. Choose from: {valid_extents}."
            )
        return _extents[extent]
    if isinstance(extent, (list, tuple)):
        if len(extent) != 4:
            raise ValueError(
                "Extent must contain (min_lon, max_lon, min_lat, max_lat)."
            )
        return extent[0], extent[1], extent[2], extent[3]

    if "latitude" in extent.coords and "longitude" in extent.coords:
        extent = extent.rename({"latitude": "lat", "longitude": "lon"})
    if "lon" not in extent.coords or "lat" not in extent.coords:
        raise ValueError(
            "Extent data must include longitude/latitude or lon/lat coordinates."
        )
    lon = to_180(extent["lon"])
    return (
        float(lon.min().item()),
        float(lon.max().item()),
        float(extent["lat"].min().item()),
        float(extent["lat"].max().item()),
    )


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
            - 'left' - padding east of center point
            - 'right' - padding west of center point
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

    ymin, ymax = crs.y_limits
    north = np.minimum(ymax, north + pad["top"])
    south = np.maximum(ymin, south - pad["bottom"])
    east = east + pad["right"]
    west = west - pad["left"]

    self.set_extent([west, east, south, north], crs=crs)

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
        If None, must give argument for ``city``.
    city : str or None
        If string, center over city location.
    pad : float or dict
        Default is 'auto', which defaults to ~5 degree padding on each side.
        If float, pad the map the same on all sides (in crs units).
        If dict, specify pad on each side (in crs units).
            - 'top' - padding north of center point
            - 'bottom'- padding south of center point
            - 'left' - padding east of center point
            - 'right' - padding west of center point
            - 'default' - padding when pad is unspecified (default is 5)
        Example: ``pad=dict(top=5, default=10)`` is the same as
                 ``pad=dict(top=5, bottom=10, left=10, right=10)``
    """
    crs = self.projection

    if city is not None:
        places = shapereader.natural_earth("10m", "cultural", "populated_places")
        df = geopandas.read_file(places)
        point = df[df.NAME == city]
        if point.empty:
            raise ValueError(f"Sorry, the city {city!r} was not found.")
        lat = point.LATITUDE.item()
        lon = point.LONGITUDE.item()
    elif state is not None:
        state_center = state_polygon(state).centroid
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

    ymin, ymax = crs.y_limits
    north = np.minimum(ymax, lat + pad["top"])
    south = np.maximum(ymin, lat - pad["bottom"])
    east = lon + pad["right"]
    west = lon - pad["left"]

    self.set_extent([west, east, south, north], crs=crs)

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
    return sns.scatterplot(data=plot_data, x=x, y=y, ax=self, **kwargs)


########################################################################
# Main Functions
def check_cartopy_axes(
    ax: GeoAxes | None = None,
    crs: ccrs.CRS = pc,
    *,
    fignum: int | None = None,
    verbose: bool | Literal["debug"] = False,
) -> GeoAxes:
    """
    Check if an axes is a cartopy axes, else create a new cartopy axes.

    Parameters
    ----------
    ax : {None, cartopy.mpl.geoaxes.GeoAxesSubplot}
        If None and plt.gca() is a cartopy axes, then use current axes.
        Else, create a new cartopy axes with specified crs.
    crs : cartopy.crs
        If the axes being checked is not a cartopy axes, then create one
        with this coordinate reference system (crs, aka "projection").
        Default is ccrs.PlateCarree()
    fignum : int
        If given, create a new figure and supblot for the given crs.
        (This might be handy in a loop when you want to create maps on
        several figures instead of plotting on the same figure.)
    """
    if isinstance(fignum, int):
        plt.figure(fignum)
        ax = plt.subplot(1, 1, 1, projection=crs)
        return ax

    # A cartopy axes should be of type `cartopy.mpl.geoaxes.GeoAxesSubplot`
    # One way to check that is to see if ax has the 'coastlines' attribute.
    if ax is None:
        fig = plt.gcf()
        if fig.axes:
            current_axes = fig.gca()
            if hasattr(current_axes, "coastlines"):
                if verbose:
                    print("🌎 Using the current cartopy axes.")
                return current_axes
            if verbose:
                print(
                    f"🌎 The current axes is not a cartopy axes. Will create a new cartopy axes with crs={crs.__class__}."
                )
        # Avoid plt.gca() on an empty figure; it creates a stray regular axes.
        return fig.add_subplot(1, 1, 1, projection=crs)
    else:
        if hasattr(ax, "coastlines"):
            if verbose:
                print("🌎 Thanks! It appears the axes you provided is a cartopy axes.")
            return ax
        else:
            raise TypeError("🌎 Sorry. The `ax` you gave me is not a cartopy axes.")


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
    assert not all([coarsen, thin]), "Both `coarsen` and `thin` cannot be None."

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
    theme: EasyMapTheme | None = None,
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
    kind : {'point', 'area'}
        If 'area', display the area of the data on the global map.
        If 'point', display the center point of the map extent.
    """
    # ======================
    # Find the extent center
    extent = ax.get_extent(crs=pc)
    center_lon = (extent[0] + extent[1]) / 2
    center_lat = (extent[2] + extent[3]) / 2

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
    EasyMap(ax=ax_inset, theme=theme, linewidth=0).STATES().LAND().OCEAN()

    ax_inset.gridlines(
        xlocs=range(-180, 180, 10),
        ylocs=range(-90, 91, 10),
        lw=0.1,
        alpha=0.2,
    )

    if kind == "point":
        ax_inset.scatter(center_lon, center_lat, facecolor=facecolor, transform=pc)

    elif kind == "area":
        # =========================
        # Add Bounding Box to Inset

        # Create Boundary box: need to increase the boundary of box Polygon coords
        crs_extent = ax.get_extent(crs=ax.projection)
        ring = sgeom.box(
            crs_extent[0], crs_extent[2], crs_extent[1], crs_extent[3]
        ).exterior

        # Set the number of points along a side
        n_points = 200

        # Create a new LinearRing with additional points
        new_ring_coords = []
        for i in range(len(ring.coords) - 1):
            start = ring.coords[i]
            end = ring.coords[i + 1]
            line = sgeom.LineString([start, end])
            new_points = [
                line.interpolate(i) for i in np.linspace(1, line.length, n_points)
            ]
            new_ring_coords += [start] + new_points + [end]
        new_ring = sgeom.LinearRing(new_ring_coords)

        # Add bounding box to map
        ax_inset.add_geometries(
            [new_ring],
            crs=ax.projection,
            facecolor=facecolor,
        )
    else:
        raise ValueError("`kind` must be either 'point' or 'area'.")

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

    f = requests.get(URL)

    features = f.json()["features"]
    poly = sgeom.GeometryCollection(
        [sgeom.shape(feature["geometry"]).buffer(0) for feature in features]
    )

    if verbose:
        print(
            "Here's the Polygon; you may need to do `_.geoms[i]` to get Polygons from the shape."
        )

    return poly


EASYMAP_THEMES: dict[str, ThemeStyle] = {
    "default": {
        "land": "#efefdb",
        "land1": "#dbdbdb",
        "water": "#97b6e1",
        "edgecolor": ".15",
        "playa": "#FDA65473",
        "lake": feature.COLORS.get("water", "#97b6e1"),
        "river": "#97b6e1",
        "alpha_mask": "w",
        "facecolor": None,
    },
    "dark": {
        "land": "#060613",
        "land1": "#3f3f3f",
        "water": "#0f2b38",
        "edgecolor": ".5",
        "playa": "#4D311A73",
        "lake": "#0f2b38",
        "river": "#0f2b38",
        "alpha_mask": "k",
        "facecolor": "#060613",
    },
    "gray": {
        "land": "#bdbdbd",
        "land1": "#bdbdbd",
        "water": "#ffffff",
        "edgecolor": ".5",
        "playa": "#42424273",
        "lake": "#ffffff",
        "river": "#ffffff",
        "alpha_mask": "w",
        "facecolor": "#bdbdbd",
    },
    "black": {
        "land": ".02",
        "land1": ".02",
        "water": "#000000",
        "edgecolor": "#ffffff",
        "playa": "#333333",
        "lake": "#000000",
        "river": "#ffffff",
        "alpha_mask": "k",
        "facecolor": "#000000",
    },
    "black_white": {
        "land": "#000000",
        "land1": "#000000",
        "water": "#ffffff",
        "edgecolor": "#000000",
        "playa": "#bdbdbd",
        "lake": "#ffffff",
        "river": "#000000",
        "alpha_mask": "w",
        "facecolor": "#ffffff",
    },
    "mario": {
        "land": "#f8e0b0",
        "land1": "#4aa932",
        "water": "#5c94fc",
        "edgecolor": "#000000",
        "playa": "#c84c0c",
        "lake": "#00A800",
        "river": "#00A800",
        "alpha_mask": "w",
        "facecolor": "#f8e0b0",
    },
    "star_wars": {
        "land": "#333333",
        "land1": "#111111",
        "water": "#000000",
        "edgecolor": "#2b67ff",
        "playa": "#c2b280",
        "lake": "#000000",
        "river": "#000000",
        "alpha_mask": "k",
        "facecolor": "#333333",
    },
    "mono": {
        "land": "#e0e0e0",
        "land1": "#f0f0f0",
        "water": "#ffffff",
        "edgecolor": "#000000",
        "playa": "#cccccc",
        "lake": "#ffffff",
        "river": "#ffffff",
        "alpha_mask": "w",
        "facecolor": "#e0e0e0",
    },
    "colorblind_friendly": {
        "land": "#f0e442",
        "land1": "#e69f00",
        "water": "#56b4e9",
        "edgecolor": "#000000",
        "playa": "#d55e00",
        "lake": "#56b4e9",
        "river": "#56b4e9",
        "alpha_mask": "w",
        "facecolor": "#f0e442",
    },
    "muted": {
        "land": "#f1f0e8",
        "land1": "#e3e1d5",
        "water": "#e4ecf1",
        "edgecolor": "#636e72",
        "playa": "#e2e6e9",
        "lake": "#e4ecf1",
        "river": "#e4ecf1",
        "alpha_mask": "w",
        "facecolor": "#f1f0e8",
    },
    "print": {
        "land": "#e8e8e8",
        "land1": "#c8c8c8",
        "water": "#ffffff",
        "edgecolor": "#333333",
        "playa": "#a6a6a6",
        "lake": "#ffffff",
        "river": "#ffffff",
        "alpha_mask": "w",
        "facecolor": "#e8e8e8",
    },
    "high_contrast": {
        "land": "#f0e442",
        "land1": "#e69f00",
        "water": "#0072b2",
        "edgecolor": "#111111",
        "playa": "#d55e00",
        "lake": "#56b4e9",
        "river": "#56b4e9",
        "alpha_mask": "w",
        "facecolor": "#f0e442",
    },
    "ocean": {
        "land": "#f5e6cc",
        "land1": "#c9b79c",
        "water": "#003b5c",
        "edgecolor": "#194b5a",
        "playa": "#c17c4a",
        "lake": "#2a9d8f",
        "river": "#003b5c",
        "alpha_mask": "w",
        "facecolor": "#f5e6cc",
    },
    "retro": {
        "land": "#e8c999",
        "land1": "#d9b77e",
        "water": "#4f8a8b",
        "edgecolor": "#3e3a34",
        "playa": "#bd6e4b",
        "lake": "#4f8a8b",
        "river": "#4f8a8b",
        "alpha_mask": "w",
        "facecolor": "#e8c999",
    },
    "night": {
        "land": "#263849",
        "land1": "#374b5c",
        "water": "#0b1f33",
        "edgecolor": "#d9e2ec",
        "playa": "#9c6644",
        "lake": "#1f6f8b",
        "river": "#0b1f33",
        "alpha_mask": "k",
        "facecolor": "#263849",
    },
    "candy": {
        "land": "#f4a7c3",
        "land1": "#cdb4db",
        "water": "#7bdff2",
        "edgecolor": "#563d7c",
        "playa": "#f7c59f",
        "lake": "#7bdff2",
        "river": "#7bdff2",
        "alpha_mask": "w",
        "facecolor": "#f4a7c3",
    },
}
EASYMAP_THEMES["grey"] = EASYMAP_THEMES["gray"]


class EasyMap:
    """
    Build a Cartopy axes with commonly used map elements.

    Most of the time when using Cartopy, you simply need a standard map
    to quickly plot data onto. This class provides a fast, chainable API
    that covers 98% of typical Cartopy map generation needs.

    All feature methods (e.g., `OCEAN()`, `LAND()`, `PLACES()`) return
    the `EasyMap` instance itself, allowing you to chain them together.
    The fully constructed Cartopy `GeoAxes` is accessible via the `.ax`
    attribute. Extent and scatter helpers are also available directly on
    the `EasyMap` instance for editor completion and type checking.

    Examples
    --------
    >>> map_ = EasyMap().OCEAN().LAND().STATES()
    >>> ax = map_.ax
    >>> map_.adjust_extent(pad=0.5)
    """

    def __init__(
        self,
        scale: Literal["110m", "50m", "10m"] = "110m",
        ax: GeoAxes | None = None,
        crs: ccrs.CRS = pc,
        *,
        figsize: float | Sequence[float] | None = None,
        fignum: int | None = None,
        dpi: int | None = None,
        theme: EasyMapTheme | None = None,
        add_coastlines: bool = True,
        facecolor: str | None = None,
        coastlines_kw: dict[str, Any] | None = None,
        verbose: bool | Literal["debug"] = False,
        **kwargs: Any,
    ) -> None:
        """
        Initialize a Cartopy axes.

        Coastlines are added automatically. Use other methods to add
        other common features to the Cartopy axes.

        Extra Methods
        -------------
        .adjust_extent
        .center_extent
        .copy_extent
        .scatterplot

        Parameters
        ----------
        scale : {'10m', '50m', '110m'}
            The cartopy feature's level of detail.
            .. note::  The ``'10m'`` scale for OCEAN and LAND takes a *long* time.
        ax : plot axes
            The axis to add the feature to.
            If None, it will create a new cartopy axes with ``crs``.
        crs : cartopy.crs
            Coordinate reference system (aka "projection") to create new map
            if no cartopy axes is given. Default is ccrs.PlateCarree.
        theme : {None, 'default', 'dark', 'grey', 'gray', 'mario', 'star_wars', 'mono', 'colorblind_friendly', 'muted', 'print', 'high_contrast', 'ocean', 'retro', 'night', 'candy'}
            Use alternative color themes for land and water.

            .. figure:: _static/BB_maps/common_features-1.png
            .. figure:: _static/BB_maps/common_features-2.png

        add_coastlines : bool
            For convince, the coastlines are added to the axes by default.
            This can be turned off and instead controlled with the COASTLINES
            method.
        coastlines_kw : dict or None
            kwargs for the default COASTLINES method.

        figsize : sequence of two floats, float, or None
            Set the figure size. A single number makes a square figure.
            If single number given, then will make a square figure.
        fignum : int
            If given, create a new figure and supblot for the given crs.
            (This might be handy in a loop when you want to create maps on
            several figures instead of plotting on the same figure.)
        dpi : int
            Set the figure dpi
        verbose : bool or {'debug'}
            Print setup messages, or print feature details with ``"debug"``.

        Examples
        --------
        https://github.com/blaylockbk/Carpenter_Workshop/blob/main/notebooks/demo_cartopy_tools.ipynb

        >>> feat = EasyMap()
        >>> feat.OCEAN().STATES()
        >>> ax = feat.ax

        Alternatively,

        >>> ax = EasyMap().ax
        >>> feat = ax.EasyMap
        >>> feat.OCEAN().STATES()

        Add a scatter plot from a dataframe supported by Narwhals, such as a
        pandas or Polars DataFrame (requires ``pip install 'herbie-data[plot]'``):

        >>> map_ = EasyMap()
        >>> map_.scatterplot(df, hue="station_type")
        >>> ax = map_.ax

        The equivalent ``ax.scatterplot(...)`` method remains available for
        compatibility with existing code.
        """
        self.scale = scale
        self.crs = crs
        self.figsize = figsize
        self.fignum = fignum
        self.dpi = dpi
        normalized_theme = "default" if theme is None else theme.lower()
        if normalized_theme not in EASYMAP_THEMES:
            valid_themes = ", ".join(sorted(EASYMAP_THEMES))
            raise ValueError(
                f"Unknown theme {normalized_theme!r}. Choose from: {valid_themes}."
            )
        self.theme: EasyMapTheme = cast(EasyMapTheme, normalized_theme)
        self.verbose = verbose
        self.kwargs: dict[str, Any] = kwargs

        if figsize is not None and not isinstance(figsize, (int, float)):
            if len(figsize) != 2:
                raise ValueError(
                    "figsize must be a number or a sequence of two values."
                )
            figsize = (figsize[0], figsize[1])
            self.figsize = figsize

        self.ax: GeoAxes = check_cartopy_axes(
            ax=ax, crs=self.crs, fignum=self.fignum, verbose=self.verbose
        )

        # In a round-about way, you can get this EasyMap object from the axes
        # >>> ax = EasyMap().ax
        # >>> ax.EasyMap.STATES()
        self.ax.EasyMap = self

        self.kwargs.setdefault("linewidth", 0.75)

        self.theme_dict: ThemeStyle = EASYMAP_THEMES[self.theme]

        self.land = self.theme_dict["land"]
        self.land1 = self.theme_dict["land1"]
        self.water = self.theme_dict["water"]

        if self.theme_dict.get("facecolor") is not None:
            self.ax.set_facecolor(self.theme_dict["facecolor"])

        self.kwargs = {"edgecolor": self.theme_dict["edgecolor"]} | self.kwargs

        if facecolor:
            # Instead of applying both LAND and OCEAN,
            # it may be faster to just set the facecolor of land
            # and then only apply the OCEAN method.
            if facecolor.lower() == "land":
                self.ax.set_facecolor(self.land)
            elif facecolor.lower() == "land1":
                self.ax.set_facecolor(self.land1)
            elif facecolor.lower() == "water":
                self.ax.set_facecolor(self.water)
            else:
                self.ax.set_facecolor(facecolor)

        if add_coastlines:
            # Default map will automatically add COASTLINES
            self.COASTLINES(**(coastlines_kw or {}))

        if figsize is not None:
            if isinstance(figsize, Sequence):
                self.ax.figure.set_size_inches(figsize[0], figsize[1])
            else:
                self.ax.figure.set_size_inches(figsize, figsize)
        if dpi is not None:
            self.ax.figure.set_dpi(self.dpi)

        # Attach my custom methods
        self.ax.__class__.adjust_extent = _adjust_extent
        self.ax.__class__.center_extent = _center_extent
        self.ax.__class__.copy_extent = _copy_extent
        self.ax.__class__.scatterplot = _scatterplot

    def adjust_extent(
        self,
        pad: ExtentPadding = "auto",
        fraction: float = 0.05,
        verbose: bool = False,
    ) -> tuple[float, float, float, float]:
        """Adjust the visible map extent and return its bounds."""
        return _adjust_extent(self.ax, pad=pad, fraction=fraction, verbose=verbose)

    def center_extent(
        self,
        lon: float | None = None,
        lat: float | None = None,
        city: str | None = None,
        state: str | None = None,
        *,
        pad: ExtentPadding = "auto",
        verbose: bool = False,
    ) -> tuple[float, float, float, float]:
        """Center the map on coordinates, a city, or a state and return bounds."""
        return _center_extent(
            self.ax,
            lon=lon,
            lat=lat,
            city=city,
            state=state,
            pad=pad,
            verbose=verbose,
        )

    def copy_extent(self, src_ax: GeoAxes) -> tuple[float, float, float, float]:
        """Copy the visible extent from another Cartopy axes and return bounds."""
        return _copy_extent(self.ax, src_ax)

    def scatterplot(
        self,
        data: Any,
        x: str = "longitude",
        y: str = "latitude",
        **kwargs: Any,
    ) -> GeoAxes:
        """Plot a Narwhals-supported dataframe on this map."""
        return _scatterplot(self.ax, data, x=x, y=y, **kwargs)

    # ========================
    # Commonly needed features
    def COASTLINES(self, **kwargs: Any) -> "EasyMap":
        """Add coastlines to map."""
        kwargs = {"zorder": 100, "facecolor": "none"} | self.kwargs | kwargs
        self.ax.add_feature(feature.COASTLINE.with_scale(self.scale), **kwargs)
        if self.verbose == "debug":
            print("🐛 COASTLINES:", kwargs)
        return self

    def BORDERS(self, **kwargs: Any) -> "EasyMap":
        """Add country borders to map (ecludes coastlines)."""
        kwargs = {"linewidth": 0.5} | self.kwargs | kwargs
        self.ax.add_feature(feature.BORDERS.with_scale(self.scale), **kwargs)
        if self.verbose == "debug":
            print("🐛 BORDERS:", kwargs)
        return self

    def STATES(self, **kwargs: Any) -> "EasyMap":
        """State and Province borders.

        Note: If scale="110m", only the US States are drawn.
              If scale="50m", then more country states/provinces are drawn.
              If scale="10m", then even *more* countries drawn.
        """
        kwargs = {"alpha": 0.15} | self.kwargs | kwargs
        self.ax.add_feature(feature.STATES.with_scale(self.scale), **kwargs)
        if self.verbose == "debug":
            print("🐛 STATES:", kwargs)
        return self

    def STATES2(self, **kwargs: Any) -> "EasyMap":
        """States and Provinces (US, Canada, Australia, Brazil, China, Inda, etc.).

        Alternative source for data than provided by STATES.
        """
        kwargs = {"alpha": 0.15} | self.kwargs | kwargs
        states_provinces = feature.NaturalEarthFeature(
            category="cultural",
            name="admin_1_states_provinces_lines",
            scale="50m",
            facecolor="none",
        )
        self.ax.add_feature(states_provinces, **kwargs)

        if self.verbose == "debug":
            print("🐛 STATES2:", kwargs)
        return self

    def COUNTIES(
        self, counties_scale: Literal["20m", "5m", "500k"] = "20m", **kwargs: Any
    ) -> "EasyMap":
        """Add US counties to map."""
        _counties_scale = {"20m", "5m", "500k"}
        assert counties_scale in _counties_scale, (
            f"counties_scale must be {_counties_scale}"
        )
        kwargs = {"linewidth": 0.33, "alpha": 0.15} | self.kwargs | kwargs
        self.ax.add_feature(USCOUNTIES.with_scale(counties_scale), **kwargs)
        if self.verbose == "debug":
            print("🐛 COUNTIES:", kwargs)
        return self

    def OCEAN(self, **kwargs: Any) -> "EasyMap":
        """Add color-filled ocean area to map."""
        kwargs = {"edgecolor": "none", "facecolor": self.water} | self.kwargs | kwargs

        self.ax.add_feature(feature.OCEAN.with_scale(self.scale), **kwargs)
        if self.verbose == "debug":
            print("🐛 OCEAN:", kwargs)
        return self

    def LAND(self, **kwargs: Any) -> "EasyMap":
        """Add color-filled land area to map."""
        kwargs = (
            {"edgecolor": "none", "linewidth": 0, "facecolor": self.land}
            | self.kwargs
            | kwargs
        )

        self.ax.add_feature(feature.LAND.with_scale(self.scale), **kwargs)
        if self.verbose == "debug":
            print("🐛 LAND:", kwargs)
        return self

    def RIVERS(self, **kwargs: Any) -> "EasyMap":
        """Add rivers to map."""
        kwargs = {"linewidth": 0.3} | self.kwargs | kwargs
        color = kwargs.pop("color", None)
        if color is not None:
            kwargs["edgecolor"] = color
        elif kwargs.get("edgecolor") == self.theme_dict["edgecolor"]:
            kwargs["edgecolor"] = self.theme_dict["river"]

        self.ax.add_feature(feature.RIVERS.with_scale(self.scale), **kwargs)
        if self.verbose == "debug":
            print("🐛 RIVERS:", kwargs)
        return self

    def LAKES(self, **kwargs: Any) -> "EasyMap":
        """Add color-filled lake area to map."""
        kwargs = (
            {
                "linewidth": 0,
                "facecolor": self.theme_dict["lake"],
                "edgecolor": self.theme_dict["lake"],
            }
            | self.kwargs
            | kwargs
        )

        self.ax.add_feature(feature.LAKES.with_scale(self.scale), **kwargs)
        if self.verbose == "debug":
            print("🐛 LAKES:", kwargs)
        return self

    # =============================
    # Less commonly needed features
    def TERRAIN(
        self,
        coarsen: int = 30,
        *,
        top: Literal["ice", "bedrock"] = "ice",
        kind: Literal["pcolormesh", "contourf"] = "pcolormesh",
        extent: MapExtent = None,
        **kwargs: Any,
    ) -> "EasyMap":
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
            of ground under the ice.
        kind : {"contourf", "pcolormesh"}
            Plot data as a contour plot or pcolormesh
        extent :
            Trim the huge dataset to a specific region. (Variable cases).
            - by hemisphere {"NE", "SE", "NW", "SW"}
            - by region {"CONUS"}
            - by extent (len==4 tuple/list), e.g. `[-130, -100, 20, 50]`
            - by xarray.Dataset (must have coordinates 'lat' and 'lon')
              TODO: Currently does not allow domains that cross -180 lon.
        """
        da = get_ETOPO1(top=top, coarsen=coarsen)

        extent_bounds = _normalize_extent(extent)
        if extent_bounds is not None:
            da = da.where(
                (da.lon >= extent_bounds[0])
                & (da.lon <= extent_bounds[1])
                & (da.lat >= extent_bounds[2])
                & (da.lat <= extent_bounds[3])
            )

        # Get "land" points (elevation is 0 and above, crude estimation)
        da = da.where(da >= 0)

        kwargs.setdefault("zorder", 0)
        kwargs.setdefault("cmap", "YlOrBr")
        kwargs.setdefault("levels", range(0, 8000, 500))
        kwargs.setdefault("vmin", 0)
        kwargs.setdefault("vmax", 8000)

        if kind == "contourf":
            _ = kwargs.pop("vmax")
            _ = kwargs.pop("vmin")
            self.ax.contourf(da.lon, da.lat, da, transform=pc, **kwargs)
        elif kind == "pcolormesh":
            _ = kwargs.pop("levels")
            self.ax.pcolormesh(da.lon, da.lat, da, transform=pc, **kwargs)

        return self

    def BATHYMETRY(
        self,
        coarsen: int = 30,
        *,
        top: Literal["ice", "bedrock"] = "ice",
        kind: Literal["pcolormesh", "contourf"] = "pcolormesh",
        extent: MapExtent = None,
        **kwargs: Any,
    ) -> "EasyMap":
        """
        Add bathymetry data from ETOPO1 dataset to map.

        Parameters
        ----------
        coarsen : int
            ETOPO1 data is a 1-minute arc dataset. This is huge.
            For global plots, you don't need this resolution, and can
            be happy with a 30-minute arc resolution (default).
        top : {"ice", "bedrock"}
            Top of the elevation model. "ice" is top of ice sheets in
            Greenland and Antarctica and "bedrock" is elevation of
            of ground under the ice.
        kind : {"contourf", "pcolormesh"}
            Plot data as a contour plot or pcolormesh
        extent :
            Trim the huge dataset to a specific region. (Variable cases).
            - by hemisphere {"NE", "SE", "NW", "SW"}
            - by region {"CONUS"}
            - by extent (len==4 tuple/list), e.g. `[-130, -100, 20, 50]`
            - by xarray.Dataset (must have coordinates 'lat' and 'lon')
              TODO: Currently does not allow domains that cross -180 lon.
        """
        da = get_ETOPO1(top=top, coarsen=coarsen)

        extent_bounds = _normalize_extent(extent)
        if extent_bounds is not None:
            da = da.where(
                (da.lon >= extent_bounds[0])
                & (da.lon <= extent_bounds[1])
                & (da.lat >= extent_bounds[2])
                & (da.lat <= extent_bounds[3])
            )

        # Get "water" points (elevation is 0 and above, crude estimation)
        da = da.where(da <= 0)

        kwargs.setdefault("zorder", 0)
        kwargs.setdefault("cmap", "Blues_r")
        kwargs.setdefault("levels", range(-10000, 1, 500))
        kwargs.setdefault("vmax", 0)
        kwargs.setdefault("vmin", -10000)

        if kind == "contourf":
            _ = kwargs.pop("vmax")
            _ = kwargs.pop("vmin")
            self.ax.contourf(da.lon, da.lat, da, transform=pc, **kwargs)
        elif kind == "pcolormesh":
            _ = kwargs.pop("levels")
            self.ax.pcolormesh(da.lon, da.lat, da, transform=pc, **kwargs)

        return self

    def PLAYAS(self, **kwargs: Any) -> "EasyMap":
        """Add color-filled playa area to map."""
        kwargs = (
            {"linewidth": 0, "facecolor": self.theme_dict["playa"], "edgecolor": "none"}
            | self.kwargs
            | kwargs
        )

        playa = feature.NaturalEarthFeature("physical", "playas", "10m")
        self.ax.add_feature(playa, **kwargs)
        if self.verbose == "debug":
            print("🐛 PLAYAS:", kwargs)
        return self

    def TIMEZONE(self, **kwargs: Any) -> "EasyMap":
        """Add timezone boundaries to map."""
        kwargs = (
            {"linewidth": 0.2, "facecolor": "none", "linestyle": ":"}
            | self.kwargs
            | kwargs
        )
        tz = feature.NaturalEarthFeature("cultural", "time_zones", "10m")
        self.ax.add_feature(tz, **kwargs)
        if self.verbose == "debug":
            print("🐛 TIMEZONE:", kwargs)
        return self

    def ROADS(
        self, road_types: str | Sequence[str] | None = None, **kwargs: Any
    ) -> "EasyMap":
        """
        Add major roads to map.

        Parameters
        ----------
        road_types : None, str, list
            Filter the types of roads you want. The road type may be a single
            string or a list of road types.
            e.g. ['Major Highway', 'Secondary Highway']

        Of course, the shapefile has many other road classifiers for each
        road, like "level" (Federal, State, Interstate), road "name",
        "length_km", etc. Filters for each of these could be added if I
        need them later.
        """
        kwargs = (
            {"edgecolor": "#b30000", "facecolor": "none", "linewidth": 0.2}
            | self.kwargs
            | kwargs
        )

        if road_types is None:
            # Plot all roadways
            roads = feature.NaturalEarthFeature("cultural", "roads", "10m", **kwargs)
            self.ax.add_feature(roads)
        else:
            # Specify the type of road to include in plot
            if isinstance(road_types, str):
                road_types = [road_types]
            shpfilename = shapereader.natural_earth("10m", "cultural", "roads")
            df = geopandas.read_file(shpfilename)
            _types = df["type"].unique()
            assert np.all([i in _types for i in road_types]), (
                f"`ROADS_kwargs['type']` must be a list of these: {_types}"
            )
            road_geom = df.loc[
                df["type"].apply(lambda x: x in road_types)
            ].geometry.values
            self.ax.add_geometries(road_geom, crs=pc, **kwargs)

        if self.verbose == "debug":
            print("🐛 ROADS:", kwargs)
        return self

    def PLACES(
        self,
        country: str = "United States",
        rank: int = 2,
        scatter: bool = True,
        labels: bool = True,
        label_kw: dict[str, Any] | None = None,
        scatter_kw: dict[str, Any] | None = None,
    ) -> "EasyMap":
        """
        Add points and labels for major cities to map.

        Parameters
        ----------
        country : str
            Country to filter
        rank : int
            City rank threshold. Large cities have small rank. Small
            cities have large rank.
        scatter : bool
            Add scatter points
        labels : bool
            Add city name labels
        """
        scatter_kw = {"marker": "."} | (scatter_kw or {})
        label_kw = {"fontweight": "bold", "alpha": 0.5} | (label_kw or {})

        places = shapereader.natural_earth("10m", "cultural", "populated_places")
        df = geopandas.read_file(places)

        df = df[df.SOV0NAME == country]
        df = df[df.SCALERANK <= rank]

        xs = df.geometry.values.x
        ys = df.geometry.values.y
        names = df.NAME

        if scatter:
            self.ax.scatter(xs, ys, transform=pc, **scatter_kw)

        if labels:
            for x, y, name in zip(xs, ys, names):
                self.ax.text(x, y, name, clip_on=True, **label_kw)
        return self

    # ============
    # Tiled images
    def STAMEN(
        self,
        style: Literal[
            "terrain-background", "terrain", "toner-background", "toner", "watercolor"
        ] = "terrain-background",
        zoom: int = 3,
        alpha: float = 1,
    ) -> "EasyMap":
        """
        Add Stamen map tiles to background.

        When adding a tile product to a map, it might be better to add
        it to the map first, then set the map extent, then make a separate
        call to ``EasyMap()`` to add other features like roads and
        counties. The reason is because, if you add a tile map to

        Parameters
        ----------
        style : {'terrain-background', 'terrain', 'toner-background', 'toner', 'watercolor'}
            Type of image tile
        zoom : int
            Zoom level between 0 and 10.
        alpha : float
            Alpha value (transparency); a value between 0 and 1.
        """
        # Zoom can't be bigger than 11
        zoom = min(11, zoom)

        # Zoom can't be smaller than 0
        zoom = max(0, zoom)

        if self.verbose:
            print(
                "😎 Please use `ax.set_extent` before increasing Zoom level for faster plotting."
            )
        stamen_terrain = cimgt.Stamen(style)
        self.ax.add_image(stamen_terrain, zoom)

        if alpha < 1:
            # Need to manually put a mask layer over the STAMEN terrain
            alpha_color = self.theme_dict["alpha_mask"]
            poly = self.ax.projection.domain
            self.ax.add_feature(
                feature.ShapelyFeature([poly], self.ax.projection),
                color=alpha_color,
                alpha=1 - alpha,
                zorder=1,
            )
        if self.verbose == "debug":
            print("🐛 STAMEN:", f"{style=}, {zoom=}, {alpha=}")

        return self

    def OSM(self, zoom: int = 1, alpha: float = 1) -> "EasyMap":
        """
        Add Open Street Map tiles as background image.

        When adding a tile product to a map, it might be better to add
        it to the map first, then set the map extent, then make a separate
        call to ``EasyMap()`` to add other features like roads and
        counties. The reason is because, if you add a tile map to

        Parameters
        ----------
        zoom : int
            Zoom level between 0 and ?.
        alpha : float
            Alpha value (transparency); a value between 0 and 1.
        """
        image = cimgt.OSM()
        self.ax.add_image(image, zoom)
        if alpha < 1:
            # Need to manually put a mask layer over the OSM terrain
            alpha_color = self.theme_dict["alpha_mask"]
            poly = self.ax.projection.domain
            self.ax.add_feature(
                feature.ShapelyFeature([poly], self.ax.projection),
                color=alpha_color,
                alpha=1 - alpha,
                zorder=1,
            )
        if self.verbose == "debug":
            print("🐛 OSM:", f"{zoom=}, {alpha=}")

        return self

    def STOCK(self, **kwargs: Any) -> "EasyMap":
        """Show stock image background (suitable for full-globe images)."""
        self.ax.stock_img()
        return self

    def NASA(
        self,
        DATE: date | datetime,
        layer: str = "VIIRS_NOAA20_CorrectedReflectance_TrueColor",
        pixels: int = 1000,
    ) -> "EasyMap":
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
        """
        try:
            from skimage import io
        except ImportError:
            raise ImportError(
                "Requires skimage; try `conda install -c conda-forge scikit-image`."
            )

        # Get Image
        proj4326 = (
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

        # Display image on map.
        self.ax.imshow(
            io.imread(proj4326),
            transform=pc,
            extent=(-180, 180, -90, 90),
            origin="upper",
        )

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
        text_kwargs: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> "EasyMap":
        """
        Add a polygon of the domain boundary to a map.

        The border is drawn from the outside values of the latitude and
        longitude xarray coordinates or numpy array.
        Lat/lon values should be given as degrees.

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
            Since there isn't a "facealpha" attribute for plotting,
            this will be it.
        polygon_only : bool
            - True: Only return the polygons and don't plot on axes.
        """
        _method = {"fill", "cutout", "border"}
        assert method in _method, f"Method must be one of {_method}."

        ####################################################################
        # Determine how to handle output...xarray or numpy
        if isinstance(x, (xr.Dataset, xr.DataArray)):
            if self.verbose:
                print("process input as xarray")

            if "latitude" in x.coords:
                x = x.rename({"latitude": "lat", "longitude": "lon"})
            LON = x.lon.data
            LAT = x.lat.data

        elif isinstance(x, np.ndarray):
            assert y is not None, "Please supply a value for x and y"
            if self.verbose:
                print("process input as numpy array")
            LON = x
            LAT = y
        else:
            raise ValueError("Review your input")
        ####################################################################

        # Path of array outside border starting from the lower left corner
        # and going around the array counter-clockwise.
        outside = (
            list(zip(LON[0, :], LAT[0, :]))
            + list(zip(LON[:, -1], LAT[:, -1]))
            + list(zip(LON[-1, ::-1], LAT[-1, ::-1]))
            + list(zip(LON[::-1, 0], LAT[::-1, 0]))
        )
        outside = np.array(outside)

        ## Polygon in latlon coordinates
        ## -----------------------------
        x = outside[:, 0]
        y = outside[:, 1]
        domain_polygon_latlon = sgeom.Polygon(zip(x, y))

        ## Polygon in projection coordinates
        ## ----------------------------------
        transform = self.ax.projection.transform_points(pc, x, y)

        # Remove any points that run off the projection map (i.e., point's value is `inf`).
        transform = transform[~np.isinf(transform).any(axis=1)]

        # These are the x and y points we need to create the Polygon for
        x = transform[:, 0]
        y = transform[:, 1]

        domain_polygon = sgeom.Polygon(
            zip(x, y)
        )  # This is the boundary of the LAT/LON array supplied.
        global_polygon = (
            self.ax.projection.domain
        )  # This is the projection globe polygon
        cutout = global_polygon.difference(
            domain_polygon
        )  # This is the difference between the domain and glob polygon

        # Plot
        kwargs.setdefault("edgecolors", "k")
        kwargs.setdefault("linewidths", 1)
        if method == "fill":
            kwargs.setdefault("facecolor", (0, 0, 0, facealpha))
            self.ax.add_feature(
                feature.ShapelyFeature([domain_polygon], self.ax.projection),
                **kwargs,
            )
        elif method == "cutout":
            kwargs.setdefault("facecolor", (0, 0, 0, facealpha))
            self.ax.add_feature(
                feature.ShapelyFeature([cutout], self.ax.projection), **kwargs
            )
        elif method == "border":
            kwargs.setdefault("facecolor", "none")
            self.ax.add_feature(
                feature.ShapelyFeature([domain_polygon.exterior], self.ax.projection),
                **kwargs,
            )

        if text:
            text_kwargs = {"verticalalignment": "bottom", "fontsize": 15} | (
                text_kwargs or {}
            )
            xx, yy = outside[0]
            self.ax.text(xx + 0.2, yy + 0.2, text, transform=pc, **text_kwargs)

        self.domain_polygon = domain_polygon
        self.domain_polygon_latlon = domain_polygon_latlon
        return self

    def INSET_GLOBE(
        self,
        x: float = 0.95,
        y: float = 0.95,
        size: float = 0.3,
        theme: EasyMapTheme | None = None,
        facecolor: str = "#f88d0083",
        kind: Literal["point", "area"] = "area",
    ) -> GeoAxes:
        """Add a global inset map highlighting this map's location."""
        return inset_global_map(
            self.ax,
            x=x,
            y=y,
            size=size,
            theme=theme,
            facecolor=facecolor,
            kind=kind,
        )
