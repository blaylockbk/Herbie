# Data Sources

Most models are on several servers. Herbie looks at them in a fixed order, and uses the first one that has the file. The view of an object shows the sources of a model, and [Where is my file?](example_status.ipynb) shows how to check them and how to choose.

| Name | Server | Models | Keeps files |
|---|---|---|---|
| `aws` | [Amazon Web Services](https://registry.opendata.aws/collab/noaa/) | Most NOAA models, ECMWF, ERA5, Met Office | For years; HRRRCast for two days |
| `google` | [Google Cloud](https://console.cloud.google.com/marketplace/browse?filter=partner:noaa-public) | HRRR, HRRRAK, GFS, GDAS, GEFS, CFS, CDAS, RAP, NBM, their waves, MRMS, IFS, AIFS | For years |
| `azure` | [Microsoft Azure](https://planetarycomputer.microsoft.com/) | HRRR, HRRRAK, GFS, GDAS, GEFS, CFS, CDAS, RAP, their waves, IFS, AIFS | Three months; HRRR and CDAS for years |
| `nomads` | [NOMADS](https://nomads.ncep.noaa.gov/), the server of NCEP | Nearly all models that NCEP runs | A few days |
| `ncep` | [NCEP's radar server](https://mrms.ncep.noaa.gov/) | MRMS | A day |
| `ecmwf` | [ECMWF open data](https://www.ecmwf.int/en/forecasts/datasets/open-data) | IFS, AIFS | A few days |
| `msc` | [MSC Datamart](https://eccc-msc.github.io/open-data/) of Canada | GDPS, RDPS, HRDPS | A day |
| `dwd` | [Open data server](https://opendata.dwd.de/) of the German weather service | ICON, AICON | A day |
| `meteofrance` | [Météo-France](https://www.data.gouv.fr/datasets/donnees-arome-resolution-0-025deg) | ARPEGE, AROME, AROME_OM, MFWAM | Two weeks |
| `godae` | [GODAE server](https://nrlgodae1.nrlmry.navy.mil/) of the US Navy | NAVGEM_GODAE | For years |
| `ncei` | [NCEI](https://www.ncei.noaa.gov/) | Older RAP and RUC runs, and the first 6 hours of GFS runs before 2021 at 0.5° and 1° | For years |
| `ncar_gdex` | [NCAR Geoscience Data Exchange](https://gdex.ucar.edu/) | GFS | For years |
| `pando`, `pando2` | University of Utah | Older HRRR runs | For years |

The NOAA data on AWS, Google and Azure is there thanks to [NOAA Open Data Dissemination](https://www.noaa.gov/information-technology/open-data-dissemination).

## Which one is best?

- **Older dates:** the cloud archives. They are fast, and Herbie looks there first for most models.
- **The newest run:** NOMADS usually has it a few minutes earlier. Use `priority="nomads"`.
- **Many files:** never NOMADS. It blocks computers that ask too much.

```python
from herbie.v2 import HRRR

H = HRRR.latest(priority="nomads")
```

## NOMADS and its limits

NOMADS asks users not to send too many requests. Herbie waits between requests to NOMADS, also when you ask for [many files at once](many-files.ipynb), so downloads from there are slower than from a cloud archive. This limit counts for one Python process. Do not run several at the same time.

If you see an error that NOMADS refuses requests, wait before you try again, or use another source.

## ECMWF on Azure

The ECMWF files on Azure can only be read with a temporary token. Herbie gets one from Microsoft's [Planetary Computer](https://planetarycomputer.microsoft.com/) when it is needed, and a new one when it expires. You do not need an account, and there is nothing to set up:

```python
from herbie.v2 import IFS

IFS("2026-12-20", step=24, priority="azure").xarray(":2t:")
```

The token is never part of file names, inventories or messages, so you can share those safely.

If no token can be fetched, you get a `SourceUnavailableError`. Use another source then:

```python
IFS("2026-12-20", step=24, priority=["aws", "google", "ecmwf"])
```

## Files that you already have

Before it looks online, Herbie checks if the file is in your [save folder](configuration.md). The folders in it are the same as on the server. That means that you can copy a whole day with a tool such as [rclone](https://rclone.org/) and then use Herbie to read it:

```bash
rclone copy --s3-provider AWS --s3-no-check-bucket \
    ":s3:noaa-hrrr-bdp-pds/hrrr.20261220/conus" ~/herbie-data/hrrr.20261220/conus \
    --include "hrrr.t12z.wrfsfcf*"
```

`H.local_path` tells where a file belongs.
