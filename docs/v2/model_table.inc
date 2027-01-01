<!-- Made by scripts/update_model_table.py; do not edit. -->

**Global**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `GFS` | Global Forecast System, NCEP deterministic global NWP | 14 products | AWS, NOMADS, NCEP FTPPRD, Google, Azure, NCAR | Archive |
| `GDAS` | Global Data Assimilation System, NCEP analysis | 4 products | AWS, NOMADS, NCEP FTPPRD, Google, Azure | Archive |
| `CFS` | NOAA Climate Forecast System | 3 products, `member`, `kind`, `variable`, `month`, `hour` | AWS, NOMADS, Google, Azure | Since 2018-10 |
| `GALWEM` | US Air Force global model (557th Weather Wing) |  | NOMADS | Last few days |
| `NAVGEM` | Navy Global Environment Model, NOMADS (recent) |  | NOMADS | Last few days |
| `NAVGEM_GODAE` | Navy Global Environment Model, GODAE archive |  | GODAE | Since 2013-02 |

**Global ensembles**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `GEFS` | NOAA Global Ensemble Forecast System | 6 products, `member` | AWS, NOMADS, Google, Azure | Since 2017-01 |
| `GEFS_BC` | Bias-corrected GEFS, as used in NAEFS | 11 products, `member`, `grid` | NOMADS | Last few days |
| `GEFSReforecast` | GEFS version 12 reforecast, 2000–2019 | `variable`, `days`, `member` | AWS | 2000-01 to 2019-12 |
| `NAEFS` | North American Ensemble Forecast System | 5 products, `member`, `grid` | NOMADS | Last few days |
| `CMCE` | Canadian global ensemble, as used in NAEFS | 2 products, `member` | NOMADS | Last few days |
| `FENS` | US Navy global ensemble (FNMOC) | `member`, `grid` | NOMADS | Last few days |

**ECMWF**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `IFS` | ECMWF Open Data, Integrated Forecast System | 8 products, `resolution`, `level_type` | Google, AWS, ECMWF, Azure | Archive |
| `AIFS` | ECMWF Open Data, AI Integrated Forecast System | 6 products, `member` | Google, AWS, ECMWF, Azure | Archive |
| `ERA5` | ECMWF Reanalysis v5 | 8 products | AWS | Since 1940-01 |

**Met Office**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `UKMOGlobal` | Met Office Global Deterministic Model |  | AWS | Last 2 years |
| `UKV` | Met Office UK Deterministic Model | `minute` | AWS | Last 2 years |

**Germany and France**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `ICON` | German (DWD) global and regional model, with ensembles | 6 products, `variable`, `level`, `level_type`, `member`, `minute` | DWD | Last 24 hours |
| `AICON` | German (DWD) global machine learning model | `variable`, `level` | DWD | Last 24 hours |
| `ARPEGE` | Météo-France global model | 9 products, `resolution` | Météo-France | Last few days |
| `AROME` | Météo-France high-resolution model for France | 11 products, `resolution`, `boundary` | Météo-France | Last few days |
| `AROME_OM` | Météo-France AROME for the French overseas territories | 11 products, `domain` | Météo-France | Last few days |
| `MFWAM` | Météo-France wave model | `domain` | Météo-France | Last few days |

**AI models**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `AIGFS` | NOAA AI Global Forecast System | 2 products | AWS, NOMADS | Archive |
| `AIGEFS` | NOAA AI Global Ensemble Forecast System | 2 products, `member` | AWS, NOMADS | Since 2025-06 |
| `HGEFS` | NOAA Hybrid Global Ensemble Forecast System | 2 products, `member` | NOMADS | Last few days |
| `HRRRCast` | Experimental AI version of the HRRR, with an ensemble | `member` | AWS | Last few days |
| `GraphCastGFS` | GraphCast started from GFS analyses |  | AWS | 2024-02 to 2026-05 |
| `FourCastNetGFS` | FourCastNet started from GFS analyses |  | AWS | 2024-05 to 2026-03 |

**Regional**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `HRRR` | High-Resolution Rapid Refresh, CONUS | 4 products | AWS, Google, NOMADS, Azure, Utah | Since 2014-07 |
| `HRRRAK` | High-Resolution Rapid Refresh, Alaska | 4 products | NOMADS, AWS, Google, Azure, Utah | Archive |
| `RRFS` | Rapid Refresh Forecast System | 6 products, `domain`, `member` | AWS, NOMADS | Since 2026-08 |
| `RRFSFireWx` | Rapid Refresh Forecast System, Fire Weather | 2 products | AWS, NOMADS | Since 2026-08 |
| `REFS` | RRFS Ensemble Forecast System | 8 products, `domain` | AWS, NOMADS | Since 2026-08 |
| `RAP` | NOAA Rapid Refresh, CONUS | 12 products | AWS, NOMADS, Google, Azure | Since 2021-02 |
| `RAPHistorical` | NOAA Rapid Refresh and RUC, NCEI archive | 2 products, `grid` | NCEI | Since 2002-05 |
| `NAM` | NOAA North America Mesoscale Model | 23 products | AWS, NOMADS | 2021-09 to 2026-11 |
| `HIRESW` | NOAA High-Resolution Window Forecast System | 4 products, `domain`, `member` | NOMADS | Last few days |
| `HREF` | NOAA High-Resolution Ensemble Forecast | 7 products, `domain` | NOMADS | Ended 2026-11, no files left |

**Analyses, blends and guidance**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `RTMA` | Real-Time Mesoscale Analysis | 5 products, `domain` | AWS, NOMADS | Since 2013-03 |
| `RTMA_AK` | Alaska Real-Time Mesoscale Analysis | 3 products | AWS, NOMADS | Since 2013-03 |
| `RTMA_RU` | Real-Time Mesoscale Analysis every 15 minutes | 2 products | AWS, NOMADS | Since 2017-12 |
| `URMA` | NOAA Un-Restricted Mesoscale Analysis | 9 products, `domain`, `pcp_type` | AWS, NOMADS | Since 2014-01 |
| `CDAS` | Analysis of the Climate Forecast System | 9 products, `grid` | AWS, NOMADS, Google, Azure | Since 2023-04 |
| `CORe` | Conventional Observation Reanalysis | 3 products, `member` | NOMADS | Last few days |
| `NLDAS` | North American Land Data Assimilation System | 10 products | NOMADS | Last few days |
| `NBM` | NOAA National Blend of Models | 7 products | NOMADS, AWS, Google | Since 2020-05 |
| `NBMQMD` | NOAA National Blend of Models, QMD | 6 products | NOMADS, AWS, Google | Since 2020-09 |
| `LAMP` | Localized Aviation MOS Program | 8 products, `domain`, `variable`, `minute` | NOMADS | Last few days |
| `NDFD` | National Digital Forecast Database | 72 products, `domain`, `period`, `grid` | AWS | Since 2020-04 |
| `DAFS` | Domestic Aviation Forecast System: turbulence and icing | 2 products, `domain` | NOMADS | Last few days |
| `SPCPost` | Thunder and severe weather guidance of the SPC | 14 products, `lag` | NOMADS | Last few days |
| `UVI` | Global forecast of the UV index | 4 products | NOMADS | Last few days |

**Gridded observations**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `MRMS` | Multi-Radar/Multi-Sensor observations | 145 products, `level`, `domain` | AWS, NCEP, Google | Since 2020-10 |
| `StageIV` | Stage IV precipitation analysis | 3 products, `domain` | NOMADS | Last few days |
| `CCPA` | Climatology-Calibrated Precipitation Analysis | 3 products, `grid` | NOMADS | Last few days |
| `NSST` | Sea surface temperature analysis | 3 products | NOMADS | Last few days |
| `SeaIce` | Sea ice concentration analysis | 7 products | NOMADS | Last few days |
| `CIP` | Current Icing Product |  | NOMADS | Last few days |
| `GTGN` | Graphical Turbulence Guidance Nowcast |  | NOMADS | Last few days |

**Canada**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `GDPS` | Canadian Global Deterministic Prediction System |  | MSC Datamart | Last few days |
| `RDPS` | Canadian Regional Deterministic Prediction System |  | MSC Datamart | Last few days |
| `HRDPS` | Canadian High Resolution Deterministic Prediction System |  | MSC Datamart | Last few days |

**Hurricanes**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `HAFSA` | Hurricane Analysis and Forecast System, A | 6 products, `storm` | AWS, NOMADS | Since 2023-06 |
| `HAFSB` | Hurricane Analysis and Forecast System, B | 5 products, `storm` | AWS, NOMADS | Since 2023-06 |
| `HWRF` | Hurricane Weather Research and Forecasting system | 4 products, `storm`, `domain` | NOMADS | Last few days |
| `HMON` | Hurricanes in a Multi-scale Ocean-coupled Non-hydrostatic model | `storm`, `domain` | NOMADS | Last few days |

**Air quality**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `AQM` | NOAA air quality forecast of ozone and fine particles | 7 products, `domain`, `bias_corrected` | AWS, NOMADS | Since 2020-01 |
| `Smoke` | Smoke forecast from the RAP, and before that HYSPLIT | 2 products, `domain` | AWS, NOMADS | Since 2020-01 |
| `Dust` | Forecast of wind-blown dust from HYSPLIT | 2 products, `grid` | AWS, NOMADS | Since 2020-01 |

**Waves**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `GFSWave` | GFS-coupled wave model (GFSwave) | 7 products | AWS, NOMADS, NCEP FTPPRD, Google, Azure | Since 2021-03 |
| `GDASWave` | Global wave analysis of GDAS | 7 products | AWS, NOMADS, NCEP FTPPRD, Google, Azure | Since 2021-03 |
| `GEFSWaveReforecast` | GEFS version 12 wave reforecast, 2000–2019 | `member` | AWS | 2000-01 to 2019-12 |
| `FENSWave` | Wave ensemble of the US Navy (FNMOC) | `member` | NOMADS | Last few days |
| `GLWU` | Great Lakes wave model | 6 products | NOMADS | Last few days |
| `NWPS` | Nearshore Wave Prediction System | `office`, `grid` | NOMADS | Last few days |

**Ocean and storm surge**

| Class | Model | Options | Sources | Runs |
|---|---|---|---|---|
| `RTOFS` | Real-Time Ocean Forecast System, surface by region | 2 products, `region` | NOMADS | Last few days |
| `STOFS2D` | Global storm surge and tide forecast | 4 products, `region` | AWS, NOMADS | Since 2020-12 |
| `STOFS3D` | Storm surge and tide forecast, Atlantic and Pacific | 2 products, `region` | AWS, NOMADS | Archive |
| `ETSS` | Extratropical storm surge forecast | 4 products, `grid` | NOMADS | Last few days |
| `PETSS` | Probabilistic extratropical storm surge forecast | `statistic`, `period`, `grid`, `ensemble` | NOMADS | Last few days |
