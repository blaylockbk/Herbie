# Germany and France

The weather services of Germany (DWD) and France (Météo-France) publish their forecasts as open data. Both delete older runs: DWD after 24 hours, Météo-France after two weeks.

| Class | Model | Area and grid |
|---|---|---|
| `ICON` | DWD's weather model, with ensembles | World 13 km, Europe 6.5 km, Germany 2 km |
| `AICON` | DWD's machine learning model | World 13 km |
| `ARPEGE` | Météo-France's global model | World 0.25°, Europe 0.1° |
| `AROME` | Météo-France's high-resolution model | France 0.025° or 0.01° |
| `AROME_OM` | AROME for the overseas territories | Caribbean, French Guiana, Réunion and Mayotte, New Caledonia, French Polynesia; 0.025° |
| `MFWAM` | Météo-France's wave model | World 0.1°, seas around France 0.025° |

## ICON

Each file of ICON has one field, so you choose it when you make the object. `variable` is the name that DWD uses, and variables with levels need a `level`:

```python
from herbie.v2 import ICON

H = ICON.latest(step=12, product="d2", variable="T_2M")
H = ICON.latest(step=12, product="eu", variable="T", level=850)  # 850 hPa
H = ICON.latest(step=12, product="d2", variable="T_SO", level=0.02)  # 2 cm deep
H = ICON.latest(step=12, product="d2", variable="W", level=60)  # Model level 60
```

`ICON.PARAMS["variable"]`, `herbie list icon` in a terminal and the notebook view of an object show the most common names. All of them are in [DWD's documentation](https://www.dwd.de/DWD/forschung/nwv/fepub/icon_database_main.pdf).

With `member`, you get the ensemble. As always, several values give several files:

```python
from herbie.v2 import ICON

run = ICON.latest(step=24, product="d2", member=20).date
members = ICON(run, step=24, product="d2", variable="TOT_PREC", member=range(1, 21))
files = members.download()
```

### The grid

ICON covers the Earth with triangles, and its files keep them. A field is therefore a single long row of values, one for each triangle, without latitudes and longitudes. This also applies to the products for Europe and Germany. The coordinates are in two files of their own, in degrees:

```python
import matplotlib.pyplot as plt

from herbie.v2 import ICON


def values(H):
    """Return the only field of a file."""
    return next(iter(H.xarray().data_vars.values())).values


temperature = ICON.latest(step=12, product="d2", variable="T_2M")
run = temperature.date
lat = values(ICON(run, product="d2", variable="CLAT"))
lon = values(ICON(run, product="d2", variable="CLON"))

plt.scatter(lon, lat, c=values(temperature) - 273.15, s=0.2, cmap="turbo")
plt.colorbar(label="°C")
```

Each product has its own grid, and the ensembles of `global` and `eu` have a coarser one than the single forecast. Take `CLAT` and `CLON` with the same `product`, and for an ensemble also with the same `member`. The grid never changes, so you need them only once. `AICON` is on the grid of `ICON` with `product="global"`.

## ARPEGE and AROME

The files of Météo-France are on regular grids, and each contains many variables. A `product` is a package of variables: `SP1` to `SP3` for the surface, `HP1` to `HP3` for heights above the ground, and `IP1` to `IP5` for pressure levels. The first package of each kind has the most used variables.

Most files have several hours, such as 7 to 12. `step` finds the right file, and a filter then selects the hour:

```python
from datetime import timedelta

import polars as pl

from herbie.v2 import AROME

H = AROME.latest(step=9, product="SP1")
hour = pl.col("forecast_time") == timedelta(hours=9)
ds = H.xarray(["TMP:2 m above ground", hour])
```

The files have no index. Herbie finds the fields by reading only the beginning of each one, so the first search takes some seconds, and up to a few minutes for the largest files of pressure levels. The list of fields is then kept in your save folder, and the next search in the same file is quick.

`AROME` with `resolution="0p01"` and `AROME_OM` have one hour in each file, and need no filter.

`AROME(..., boundary="ifs")` is a second forecast, which begins with the model of ECMWF at its edges instead of ARPEGE.

## Licenses

DWD's data are under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), and those of Météo-France under the [Licence Ouverte 2.0](https://static.data.gouv.fr/resources/licence-ouverte-2-0/20260911-071954/open-licence.pdf). Name the source if you publish something made with them.
