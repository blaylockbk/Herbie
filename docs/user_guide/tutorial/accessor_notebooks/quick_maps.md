# 🗺️ Quick Maps

`ds.herbie.plot()` does not work anymore. These two replace it:

**For a quick look,** use `H.plot()` of the [v2 preview](../../../v2/index.rst). It draws a map of each field that you search for, with fitting colors and units. See [Quick Maps in v2](../../../v2/plots.ipynb).

```python
from herbie.v2 import HRRR

HRRR("2022-12-05 06:00", step=6).plot(":TMP:2 m above")
```

**For your own figure,** also with the v1 API, use [EasyMap](../EasyMap.ipynb) for the map and [Paint](../paint.md) for the colors:

```python
from herbie import Herbie, paint
from herbie.toolbox import EasyMap, pc

ds = Herbie("2022-12-05 06:00", model="hrrr", fxx=6).xarray("TMP:2 m above")
temperature = paint.NWSTemperature("K")

ax = EasyMap("50m", crs=ds.herbie.crs, extent=ds).STATES().BORDERS().ax
art = ax.pcolormesh(
    ds.longitude, ds.latitude, ds.t2m, **temperature.kwargs2, transform=pc
)
temperature.colorbar(art, ax=ax, orientation="horizontal", pad=0.02)
```
