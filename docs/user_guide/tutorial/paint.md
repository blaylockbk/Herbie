# 🎨 Paint

Herbie comes with its own set of paint. I'm not saying you have to use them, but I think they look nice and use them often.

Herbie's custom colormaps are registered with matplotlib when you import Herbie's paint:

```python
from herbie import paint
```

## National Weather Service Standard Colormaps

Some years ago I came across a document with the NWS standard color curves, proposed in 2018. I haven't been able to locate that document (or an updated official stance) since.

![](../../_static/paint/NWS_Continuous.png)

Segmented versions of each colormap are also given with the name `nws.{name}2`.

![](../../_static/paint/NWS_Qualitative.png)

## Radar color maps

I by no means claim to be an expert in radar data or color scales for radar data. There are probably much better colormaps to use from PyART. But these are some colormaps I've used when plotting simulated radar reflectivity from the HRRR.

![](../../_static/paint/Radar.png)

## Air Quality Index color maps

![](../../_static/paint/AirQualityIndex.png)

## Custom land color maps

![](../../_static/paint/Land_Sequential.png)

## Herbie Colormaps

Diverging colormaps using the Herbie logo color palette are given.

![](../../_static/paint/Herbie.png)

## Basic usage

The most simple way to use these custom colormaps is to refer to the colormap name registered with matplotlib (e.g., `cmap="nws.tmp"`)

```python
from herbie import Herbie, paint
from herbie.toolbox import EasyMap, pc
import numpy as np

import matplotlib.pyplot as plt

H = Herbie("2024-01-01")
ds = H.xarray("TMP:2 m")

ax = EasyMap("50m", crs=ds.herbie.crs).BORDERS().STATES().ax
art = ax.pcolormesh(ds.longitude, ds.latitude, ds.t2m, cmap="nws.tmp", transform=pc)

plt.colorbar(art, ax=ax, orientation="horizontal", pad=0.01)
```

![](../../_static/paint/herbie_paint_nwsTmp.png)

```python
t = H.terrain()
ax = EasyMap("50m", crs=ds.herbie.crs, add_coastlines=False).BORDERS().STATES().ax

art = ax.pcolormesh(t.longitude, t.latitude, t.orog, cmap="land.green", transform=pc)

plt.colorbar(art, ax=ax, orientation="horizontal", pad=0.01)
```

![](../../_static/paint/herbie_paint_landGreen.png)

## Colors for your unit

Most of these colormaps are made for one variable, and each color belongs to certain values. Call the scale of your variable with the **unit of your data**, and you get both the colors and a colorbar that fits:

```python
wind = paint.NWSWindSpeed("kt")

art = ax.pcolormesh(lon, lat, speed_in_knots, **wind.kwargs2)
wind.colorbar(art, orientation="horizontal", pad=0.01)
```

The National Weather Service chose its steps in °F, mph, inches and feet. In another unit, each step is *close* to the original one, but rounded, so that there are no long decimals on the colorbar: 5, 10 and 15 mph are 2, 4 and 7 m/s.

![](../../_static/paint/herbie_paint_units.png)

The scale does not convert your data. It only needs to know the unit, and it also understands the names in files and those of MetPy:

```python
temperature = paint.NWSTemperature(ds.t2m.units)  # "K"
```

This is a whole example:

```python
temperature = paint.NWSTemperature("C")

ax = EasyMap(crs=ds.herbie.crs).BORDERS().STATES().ax

art = ax.pcolormesh(
    ds.longitude,
    ds.latitude,
    ds.t2m - 273.15,
    **temperature.kwargs2,
    transform=pc,
)
temperature.colorbar(art, orientation="horizontal", pad=0.01, shrink=0.8)
```

![](../../_static/paint/herbie_paint_NWSTemperature.png)

Here are other examples:

![](../../_static/paint/herbie_paint_nws.png)

### What a scale has

| `wind = paint.NWSWindSpeed("kt")` | |
| --- | --- |
| `wind.kwargs2` | One color for each step, for `pcolormesh`, `scatter` and others |
| `wind.kwargs` | Smooth colors, which agree with the steps |
| `wind.colorbar(art, ...)` | Adds the colorbar. It takes all options of Matplotlib, such as `ax`, `label` or `shrink` |
| `wind.cbar_kwargs2`, `wind.cbar_kwargs` | The options for `plt.colorbar()`, if you want to call it yourself |
| `wind.bounds` | Where the colors change |
| `paint.NWSWindSpeed.steps` | The same for every unit |

For filled contours, use the steps as levels:

```python
art = ax.contourf(lon, lat, speed, levels=wind.bounds, extend="max", **wind.kwargs2)
```

### Dark maps

Add `dark=True` for a map with a dark theme:

```python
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

### Scales and units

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

### The classes without a unit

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

## MODIS Landuse Categories

```python
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt

from herbie import Herbie, paint
from herbie.toolbox import EasyMap, pc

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

plt.tight_layout()
plt.savefig("../../_static/paint/herbie_paint_modis21", bbox_inches="tight")
```

![](../../_static/paint/herbie_paint_modis21.png)

## Lightness

![](../../_static/paint/NWS_Sequential_lightness.png)
![](../../_static/paint/NWS_Qualitative_lightness.png)
![](../../_static/paint/Radar_lightness.png)
![](../../_static/paint/AirQualityIndex_lightness.png)
![](../../_static/paint/Land_Sequential_lightness.png)
![](../../_static/paint/Herbie_lightness.png)
