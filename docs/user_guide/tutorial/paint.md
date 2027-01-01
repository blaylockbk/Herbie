# 🎨 Paint

**Herbie Paint has colors for weather maps.** You say what you plot and in which unit, and get colors that change at useful values, and a colorbar that fits.

The same color then always means the same thing. Yellow on a radar map, for example, always begins at 35 dBZ, on every map that you make. I'm not saying you have to use them, but I think they look nice and use them often.

- [Your first map](#your-first-map)
- [Which scale do I need?](#which-scale-do-i-need)
- [Practical examples](#practical-examples): a cold wave, rain, wind, snow, smoke, and more
- [How a scale works](#how-a-scale-works), and [dark maps](#dark-maps)
- [Common problems](#common-problems)
- [All scales and units](#scales-and-units), and [all colormaps](#all-colormaps)

Just want to look at a field? [`H.plot()`](../../v2/plots.ipynb) of the v2 preview uses these colors by itself. This page is for maps that you make yourself.

## Your first map

Paint comes with Herbie. With [EasyMap](EasyMap.ipynb), it needs the extra `plot`: `pip install 'herbie-data[plot]'`. All examples on this page begin with these lines:

```python
import matplotlib.pyplot as plt
import numpy as np

from herbie import Herbie, paint
from herbie.toolbox import EasyMap, pc
```

There are three steps:

1. **Make a scale** for your variable, with the unit of your data
2. **Plot** with `**scale.kwargs2`, which has the colors and the values where they change
3. **Add the colorbar** with `scale.colorbar()`

```python
ds = Herbie("2022-12-23 12:00", model="hrrr").xarray("TMP:2 m above")

# 1. Make a scale for the unit of your data
temperature = paint.NWSTemperature("C")

# 2. Plot with its colors
ax = EasyMap("50m", crs=ds.herbie.crs, extent=ds).STATES().BORDERS().ax
art = ax.pcolormesh(
    ds.longitude, ds.latitude, ds.t2m - 273.15, **temperature.kwargs2, transform=pc
)

# 3. Add the colorbar
temperature.colorbar(art, ax=ax, orientation="horizontal", pad=0.02, shrink=0.8)
```

![](../../_static/paint/example_first.png)

**A scale does not convert your data.** It only needs to know the unit. Temperatures in GRIB files are in K, so this example subtracts 273.15. You can also leave them in K, and use `paint.NWSTemperature("K")`.

## Which scale do I need?

These are common fields of HRRR and GFS. Convert the data *before* you plot it.

| You plot | Scale | From the unit in the file |
| --- | --- | --- |
| Temperature, `TMP:2 m` | `paint.NWSTemperature("C")` | K: `- 273.15` |
| | `paint.NWSTemperature("F")` | K: `* 9 / 5 - 459.67` |
| Dew point, `DPT:2 m` | `paint.NWSDewPointTemperature("C")` | K: `- 273.15` |
| Humidity, `RH:2 m` | `paint.NWSRelativeHumidity("%")` | |
| Wind and gusts, `WIND`, `GUST` | `paint.NWSWindSpeed("m/s")` | |
| | `paint.NWSWindSpeed("kt")` | m/s: `* 1.944` |
| | `paint.NWSWindSpeed("mph")` | m/s: `* 2.237` |
| Rain, `APCP` | `paint.NWSPrecipitation("mm")` | kg/m² is the same as mm |
| | `paint.NWSPrecipitation("in")` | kg/m²: `/ 25.4` |
| New snow, `ASNOW` | `paint.NWSPrecipitationSnow("cm")` | m: `* 100` |
| Ice, `FRZR` | `paint.NWSPrecipitationIce("mm")` | kg/m² is the same as mm |
| Cloud cover, `TCDC` | `paint.NWSCloudCover("%")` | |
| Reflectivity, `REFC`, `REFD` | `paint.RadarReflectivity("dBZ")` | |
| Smoke, `MASSDEN` | `paint.AQIPm25("ug/m3")` | kg/m³: `* 1e9` |
| Height of waves, `HTSGW` | `paint.NWSWaveHeight("m")` | |
| Heights of the land | `cmap="land.green"` | |
| A difference, warmer or colder | `cmap="herbie.white"` | |

The table of [scales and units](#scales-and-units) has all of them.

## Practical examples

### Where will it freeze?

The colors of `NWSTemperature` change every 5 °F, and 32 is not one of these steps. If one value matters most, draw a line for it on top of the colors. Here is how far south it froze in the cold air of December 2022:

```python
ds = Herbie("2022-12-23 12:00", model="hrrr").xarray("TMP:2 m above")
fahrenheit = ds.t2m * 9 / 5 - 459.67

temperature = paint.NWSTemperature("F")

ax = EasyMap("50m", crs=ds.herbie.crs, extent=(-107, -80, 25, 38)).STATES().PLACES().ax
art = ax.pcolormesh(
    ds.longitude, ds.latitude, fahrenheit, **temperature.kwargs2, transform=pc
)
ax.contour(
    ds.longitude, ds.latitude, fahrenheit, levels=[32], colors="k", transform=pc
)
temperature.colorbar(art, ax=ax, orientation="horizontal", pad=0.02)
ax.set_title("Temperature, and the 32 °F line", loc="left")
```

![](../../_static/paint/example_freeze.png)

### How much rain, and when?

To compare maps, they need the same colors. A scale always has the same ones, so **one colorbar is enough for all maps**. You do not need to look for a `vmin` and `vmax` that fit all of them. This is the rain of Hurricane Helene, in inches:

```python
rain = paint.NWSPrecipitation("in", dark=True)
hours = [6, 12, 24]

crs = Herbie("2024-09-26 12:00", model="hrrr").xarray("TMP:2 m above").herbie.crs
maps = EasyMap.subplots(
    1, 3, scale="50m", crs=crs, extent=(-90, -76, 25, 38), theme="dark", figsize=(11, 5.5)
)
maps.OCEAN().LAND().STATES()

for ax, hour in zip(maps.axes.flat, hours):
    H = Herbie("2024-09-26 12:00", model="hrrr", fxx=hour)
    ds = H.xarray("APCP:surface:0-")  # From the start of the run
    art = ax.pcolormesh(
        ds.longitude, ds.latitude, ds.tp / 25.4, **rain.kwargs2, transform=pc
    )
    ax.set_title(f"First {hour} hours")

rain.colorbar(art, ax=maps.axes, orientation="horizontal", shrink=0.7)
```

![](../../_static/paint/example_rain.png)

`dark=True` leaves the map visible where it does not rain. More about it in [dark maps](#dark-maps).

### Filled contours of the wind

`contourf` needs the values where the colors change. They are in `scale.bounds`:

```python
ds = Herbie("2024-09-26 18:00", model="hrrr", fxx=9).xarray("GUST:surface")

wind = paint.NWSWindSpeed("kt")

ax = EasyMap("50m", crs=ds.herbie.crs, extent=(-90, -77, 24, 35)).STATES().PLACES().ax
art = ax.contourf(
    ds.longitude,
    ds.latitude,
    ds.gust * 1.944,
    levels=wind.bounds,
    extend="max",  # Also draw gusts above the last step
    **wind.kwargs2,
    transform=pc,
    transform_first=True,  # Much faster for a fine grid
)
wind.colorbar(art, ax=ax, label="Gusts (kt)", shrink=0.8)
ax.set_title("Hurricane Helene", loc="left")
```

![](../../_static/paint/example_wind.png)

`wind.colorbar()` takes all options of Matplotlib, such as another `label`. `transform_first=True` is an option of Cartopy: without it, this map takes about a minute, and with it a few seconds.

### New snow

Use `NWSPrecipitationSnow` for the **depth** of snow, such as `ASNOW`. Fields such as `WEASD` are the water in the snow, and snow is often about 10 times as deep.

```python
ds = Herbie("2022-12-23 12:00", model="hrrr", fxx=36).xarray("ASNOW:surface:0-")
centimeters = ds.unknown * 100  # cfgrib does not know the name of ASNOW, which is in m

snow = paint.NWSPrecipitationSnow("cm")

ax = (
    EasyMap("50m", crs=ds.herbie.crs, extent=(-90, -72, 38, 47))
    .STATES()
    .BORDERS()
    .PLACES()
    .ax
)
art = ax.pcolormesh(
    ds.longitude, ds.latitude, centimeters, **snow.kwargs2, transform=pc
)
snow.colorbar(art, ax=ax, orientation="horizontal", pad=0.02, shrink=0.8)
ax.set_title("New snow in 36 hours", loc="left")
```

![](../../_static/paint/example_snow.png)

### Is the smoke unhealthy?

The steps of `AQIPm25` are the categories of the Air Quality Index, from good (green) to hazardous. This is the smoke that HRRR forecast near the ground when the fires in Canada turned the sky of New York orange:

```python
ds = Herbie("2023-06-07 12:00", model="hrrr", fxx=6).xarray("MASSDEN:8 m above")
smoke = ds.unknown * 1e9  # From kg/m³ to µg/m³

pm25 = paint.AQIPm25("ug/m3")

ax = (
    EasyMap("50m", crs=ds.herbie.crs, extent=(-84, -69, 37, 46))
    .STATES()
    .BORDERS()
    .PLACES()
    .ax
)
art = ax.pcolormesh(ds.longitude, ds.latitude, smoke, **pm25.kwargs2, transform=pc)
pm25.colorbar(
    art, ax=ax, orientation="horizontal", pad=0.02, shrink=0.6, label="Smoke (µg/m³)"
)
ax.set_title("Smoke near the ground", loc="left")
```

![](../../_static/paint/example_smoke.png)

The real index is for the mean of 24 hours and all particles, and not only for the smoke of one hour. The steps are also those from before May 2024, when the EPA changed some of them: "good" now ends at 9 µg/m³, and not at 12.

### Warmer or colder than yesterday?

A difference has no scale, as its size depends on what you compare. Use a colormap by its name that has white in its middle, and **the same number for `vmin` and `vmax`**, so that white is zero:

```python
today = Herbie("2022-12-22 12:00", model="hrrr").xarray("TMP:2 m above")
yesterday = Herbie("2022-12-21 12:00", model="hrrr").xarray("TMP:2 m above")
change = today.t2m.values - yesterday.t2m.values  # K and °C are the same here

ax = EasyMap("50m", crs=today.herbie.crs, extent=today).STATES().BORDERS().ax
art = ax.pcolormesh(
    today.longitude,
    today.latitude,
    change,
    cmap="herbie.white",
    vmin=-30,
    vmax=30,
    transform=pc,
)
plt.colorbar(
    art,
    ax=ax,
    orientation="horizontal",
    pad=0.02,
    shrink=0.8,
    extend="both",
    label="Change in 24 hours (°C)",
)
```

![](../../_static/paint/example_change.png)

### The color of one number

Scales are not only for maps. `scale.cmap2(scale.norm2(value))` is the color of a value, for bars, points, or a table:

```python
import pandas as pd

cities = pd.DataFrame(
    {
        "city": ["Miami", "Houston", "Atlanta", "Denver", "Chicago"],
        "latitude": [25.76, 29.76, 33.75, 39.74, 41.88],
        "longitude": [-80.19, -95.37, -84.39, -104.99, -87.63],
    }
)
ds = Herbie("2022-12-23 12:00", model="hrrr").xarray("TMP:2 m above")
celsius = ds.herbie.pick_points(cities, return_as="xarray").t2m.values - 273.15

temperature = paint.NWSTemperature("C")

fig, ax = plt.subplots(figsize=(7, 3))
bars = ax.barh(
    cities["city"],
    celsius,
    color=temperature.cmap2(temperature.norm2(celsius)),
    edgecolor="k",
)
ax.bar_label(bars, fmt="%.0f °C", padding=4)
ax.axvline(0, color="k", lw=1)
ax.margins(x=0.15)
ax.set_xlabel("Temperature (°C)")
```

![](../../_static/paint/example_cities.png)

For points on a map, `scatter` takes the same options as `pcolormesh`: `ax.scatter(lon, lat, c=celsius, **temperature.kwargs2, transform=pc)`.

### Heights of the land

Terrain has no steps, so use one of these colormaps by its name: `"land.green"`, `"land.tan"` or `"land.brown"`, and `"water"` for the sea.

```python
t = Herbie("2024-01-01", model="hrrr").terrain()

ax = EasyMap("50m", crs=t.herbie.crs, add_coastlines=False).BORDERS().STATES().ax
art = ax.pcolormesh(t.longitude, t.latitude, t.orog, cmap="land.green", transform=pc)
plt.colorbar(art, ax=ax, orientation="horizontal", pad=0.01, label="Height (m)")
```

![](../../_static/paint/herbie_paint_landGreen.png)

### Categories of land use

`MODIS21`, `USGS24` and `SOIL16` have a color and a name for each category of land or soil. They have `.kwargs`, and a legend suits them better than a colorbar:

```python
import matplotlib.patches as mpatches

H = Herbie("2026-03-01", model="hrrr")
ds = H.xarray("VGTYP")

ax = EasyMap("50m", figsize=(10, 8), crs=ds.herbie.crs).BORDERS().STATES().ax
art = ax.pcolormesh(
    ds.longitude, ds.latitude, ds.vgtyp, transform=pc, **paint.MODIS21.kwargs
)

# Create legend with patches instead of colorbar
present = np.unique(ds.vgtyp).astype(int)
n_cats = len(paint.MODIS21.labels)
colors = ["#ffffff"] + [str(i) for i in paint.MODIS21.colors]
labels = [""] + [str(i) for i in paint.MODIS21.labels]
patches = [
    mpatches.Patch(
        color=colors[i],
        label=labels[i],
    )
    for i in present
    if 1 <= i <= n_cats
]

ax.legend(handles=patches, bbox_to_anchor=(1.01, 1), loc="upper left", fontsize=7)
ax.set_title("HRRR Landuse (MODIS)", loc="left", fontweight="bold")
ax.set_title(f"{H.date:%Hz %d %b %Y}", loc="right")
```

![](../../_static/paint/herbie_paint_modis21.png)

## How a scale works

| `wind = paint.NWSWindSpeed("kt")` | |
| --- | --- |
| `wind.kwargs2` | One color for each step, for `pcolormesh`, `scatter` and others |
| `wind.kwargs` | Smooth colors, which agree with the steps |
| `wind.colorbar(art, ...)` | Adds the colorbar. It takes all options of Matplotlib, such as `ax`, `label` or `shrink` |
| `wind.cbar_kwargs2`, `wind.cbar_kwargs` | The options for a colorbar, if something else makes it |
| `wind.bounds` | Where the colors change |
| `paint.NWSWindSpeed.steps` | The same for every unit |

**Steps or smooth?** With steps (`kwargs2`), you can read a value from the colorbar, and edges on the map mean something. Smooth colors (`kwargs`) show more detail.

**With the plot method of xarray**, which makes the colorbar itself:

```python
ds = Herbie("2024-09-26 18:00", model="hrrr", fxx=9).xarray("GUST:surface")

wind = paint.NWSWindSpeed("m/s")
ds.gust.plot(**wind.kwargs2, cbar_kwargs=wind.cbar_kwargs2)
```

### Steps in your unit

The National Weather Service chose its steps in °F, mph, inches and feet. In another unit, each step is *close* to the original one, but rounded, so that there are no long decimals on the colorbar: 5, 10 and 15 mph are 2, 4 and 7 m/s.

![](../../_static/paint/herbie_paint_units.png)

Scales also understand the names of units in files and those of MetPy, so you can use the unit of the data itself:

```python
ds = Herbie("2022-12-23 12:00", model="hrrr").xarray("TMP:2 m above")
temperature = paint.NWSTemperature(ds.t2m.units)  # "K"
```

If a scale does not have your unit, the error says which ones it has.

## Dark maps

Add `dark=True` for a map with a dark theme:

```python
ds = Herbie("2024-06-01 06:00", model="rtma", product="pcp").xarray()

rain = paint.NWSPrecipitation("mm", dark=True)

ax = (
    EasyMap("50m", crs=ds.herbie.crs, theme="dark")
    .OCEAN()
    .STATES()
    .ax
)
art = ax.pcolormesh(ds.longitude, ds.latitude, ds.tp, **rain.kwargs2, transform=pc)
rain.colorbar(art, orientation="horizontal", pad=0.01)
```

![](../../_static/paint/herbie_paint_dark.png)

- The first step of rain, snow and the probabilities is transparent. It is white or almost white, for little or nothing, and would be the brightest color of a dark map.
- Reflectivity of 75 dBZ and more is white. It is black on other maps.

All other scales stay the same.

A dark theme also makes the figure around the map dark, with light titles, labels and colorbars. Use `EasyMap(theme="dark", theme_figure=False)` for a white figure.

For a dark slide that has its own background, save the figure without one. The labels stay light:

```python
ax.figure.savefig("map.png", facecolor="none", bbox_inches="tight")
```

## Common problems

| What you see | What to do |
| --- | --- |
| The whole map has one color | The data is not in the unit of the scale. Often it is in K, and the scale in °C. Convert the data, or use `paint.NWSTemperature(ds.t2m.units)` |
| `ValueError: ... has no steps for the unit` | Convert your data to one of the units in the message |
| White areas hide the map where it does not rain | Use `dark=True` on a dark map. On others, remove these values: `ds.tp.where(ds.tp > 0)` |
| The colorbar has other steps than the map | Use `kwargs2` with `cbar_kwargs2`, or `kwargs` with `cbar_kwargs`. `scale.colorbar()` does this itself |
| `contourf` has other colors than `pcolormesh` | Add `levels=scale.bounds` |
| `DeprecationWarning: paint.NWSWindSpeed.kwargs2 still works, but ...` | Give the scale a unit. See [the classes without a unit](#the-classes-without-a-unit) |
| A new map is drawn on the last one, with two colorbars | In a script, call `plt.figure()` before each map. In a notebook, use a cell for each |
| `'nws.tmp' is not a known value for cmap` | The names exist after `from herbie import paint` |

## Scales and units

The first unit is the original one. The unit in bold is used if you give none.

| Class | Colormap | Units |
| --- | --- | --- |
| `NWSTemperature` | `nws.tmp` | `F`, **`C`**, `K` |
| `NWSWindChill` | `nws.wind_chill` | `F`, **`C`**, `K` |
| `NWSHeatIndex` | `nws.heat_index` | `F`, **`C`**, `K` |
| `NWSDewPointTemperature` | `nws.dpt` | `F`, **`C`**, `K` |
| `NWSRelativeHumidity` | `nws.rh` | **`%`** |
| `NWSWindSpeed` | `nws.wind` | `mph`, **`m/s`**, `kt`, `km/h` |
| `NWSCloudCover` | `nws.cloud` | **`%`** |
| `NWSProbabilityOfPrecipitation` | `nws.pop` | **`%`** |
| `NWSProbabilityOfPrecipitationSnow` | `nws.pop_snow` | **`%`** |
| `NWSProbabilityOfPrecipitationIce` | `nws.pop_ice` | **`%`** |
| `NWSPrecipitation` | `nws.pcp` | `in`, **`mm`**, `cm`, `m` |
| `NWSPrecipitationSnow` | `nws.pcp_snow` | `in`, **`mm`**, `cm`, `m` |
| `NWSPrecipitationIce` | `nws.pcp_ice` | `in`, **`mm`**, `cm`, `m` |
| `NWSWaveHeight` | `nws.wave` | `ft`, **`m`** |
| `NCARProbability` | `ncar.probability` | **`%`** |
| `AQIPm25` | `aqi.pm25` | **`ug/m3`** |
| `AQIOzone` | `aqi.ozone` | **`ppb`** |
| `RadarReflectivity` | `radar.reflectivity` | **`dBZ`** |
| `RadarRadialVelocity` | `radar.velocity` | `kt`, **`m/s`** |

`LandTan`, `LandBrown`, `LandGreen` and `Water` are colormaps without steps, for terrain in m. Use them by name, such as `land.green`.

Values past an end with an arrow on the colorbar have the last color. Ice and reflectivity below the first step are transparent.

For the unit `kg m-2` of rain in model files, use the same text or `"mm"`. `NWSPrecipitationSnow` is for the depth of snow, and not for the water in it.

Six of them on one forecast:

![](../../_static/paint/herbie_paint_nws.png)

## All colormaps

`from herbie import paint` also registers every colormap with Matplotlib, so you can use it by name wherever there is a `cmap`: `cmap="nws.tmp"`. Add a `2` for one with steps, such as `"nws.tmp2"`, and `_r` to reverse it.

**A name is only colors.** It does not know which value belongs to which color, so Matplotlib spreads the colors over the range of your data, and two maps do not agree. Use a scale if there is one for your variable.

### National Weather Service Standard Colormaps

Some years ago I came across a document with the NWS standard color curves, proposed in 2018. I haven't been able to locate that document (or an updated official stance) since.

![](../../_static/paint/NWS_Continuous.png)

Segmented versions of each colormap are also given with the name `nws.{name}2`.

![](../../_static/paint/NWS_Qualitative.png)

### Radar color maps

I by no means claim to be an expert in radar data or color scales for radar data. There are probably much better colormaps to use from PyART. But these are some colormaps I've used when plotting simulated radar reflectivity from the HRRR.

![](../../_static/paint/Radar.png)

### Air Quality Index color maps

![](../../_static/paint/AirQualityIndex.png)

### Custom land color maps

![](../../_static/paint/Land_Sequential.png)

### Herbie Colormaps

Diverging colormaps using the Herbie logo color palette are given.

![](../../_static/paint/Herbie.png)

## The classes without a unit

Before the scales had units, you used the class itself: `paint.NWSWindSpeed.kwargs2`, with `paint.NWSWindSpeed.cbar_kwargs2` for the colorbar. This still works, and draws the same figure as before. But some of these steps are far from the original ones, and then you see a `DeprecationWarning`:

| Class | Steps without a unit | Steps with a unit |
| --- | --- | --- |
| `NWSTemperature`, `NWSWindChill`, `NWSHeatIndex` | -65 to 125 °F is -47.5 to 47.5 °C | -54 to 52 °C |
| `NWSDewPointTemperature` | -10 to 85 °F is -20 to 27.5 °C | -23 to 29 °C |
| `NWSWindSpeed` | 160 mph is 80 m/s | 72 m/s |
| `RadarReflectivity` | 0 to 80 dBZ, every 5.33 | 5 to 80 dBZ, every 5 |
| `RadarRadialVelocity` | 0 to 80 m/s, without wind toward the radar | -40 to 35 m/s |
| `NCARProbability` | 0 to 100 %, every 9.09 | 0, 5, 10, and then every 10 |

To change, add the unit to both names. `paint.NWSWindSpeed.kwargs2` becomes `paint.NWSWindSpeed("m/s").kwargs2`. The colors of some places will then be different, as they belong to other values.

A colormap by its name, such as `cmap="nws.wind"`, has not changed, and has no steps.

## Lightness

![](../../_static/paint/NWS_Sequential_lightness.png)
![](../../_static/paint/NWS_Qualitative_lightness.png)
![](../../_static/paint/Radar_lightness.png)
![](../../_static/paint/AirQualityIndex_lightness.png)
![](../../_static/paint/Land_Sequential_lightness.png)
![](../../_static/paint/Herbie_lightness.png)
