# Supported Models

Herbie v2 has a class for each of these models. Import it from `herbie.v2`, or use the `Herbie` namespace:

```python
from herbie.v2 import GFS, Herbie

H = GFS("2026-12-20", step=24)
H = Herbie.GFS("2026-12-20", step=24)  # the same
```

*Options* are arguments of the class. Your editor suggests their values, `help(GFS)` explains them, and the notebook view of an object lists them. In a terminal, `herbie list` lists all models and `herbie list gfs` the options of one.

*Runs* are the dates that can be downloaded. NOMADS and the weather services of Canada, Germany and France delete files after some days; the cloud archives keep them. [Data sources](sources.md) describes each server.

`UKMOGlobal`, `UKV` and `ERA5` have NetCDF files, which work a little differently: see [NetCDF models](netcdf.md).

A test on the real servers checks every model each night.

```{include} model_table.inc
```

## Not included

- **In a format that Herbie cannot read yet:** the National Water Model, WAM-IPE, WSA-Enlil, HYCOM and NCOM.
- **Only in the v1 API:** GEPS and REPS of Canada, NEXRAD radar data, and NOGAPS of the US Navy.

Is a model missing? You can [add it yourself](add-a-model.md), for your own use or for everybody.
