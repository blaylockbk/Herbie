# Acknowledgments

Herbie Data is made possible by people who share their data and their software. Thank you!

## Data

These centers make their model data public:

- [NOAA](https://www.noaa.gov/), with the National Weather Service, the
  [National Centers for Environmental Prediction](https://www.weather.gov/ncep/), the
  [National Centers for Environmental Information](https://www.ncei.noaa.gov/), and the research
  laboratories that develop models such as the HRRR
- [ECMWF](https://www.ecmwf.int/en/forecasts/datasets/open-data), the European Centre for
  Medium-Range Weather Forecasts. Its open data has the license
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- [Environment and Climate Change Canada](https://eccc-msc.github.io/open-data/), with the
  Meteorological Service of Canada
- The [U.S. Navy](https://nrlgodae1.nrlmry.navy.mil/), with the Fleet Numerical Meteorology and Oceanography
  Center, and the U.S. Air Force

These programs and hosts make the data easy to get:

- [NOAA Open Data Dissemination](https://www.noaa.gov/information-technology/open-data-dissemination)
  (NODD), which began as the NOAA Big Data Program, with
  [Amazon Web Services](https://registry.opendata.aws/), Google Cloud and Microsoft Azure
- [NSF NCAR](https://gdex.ucar.edu/), with its Geoscience Data Exchange
- The [University of Utah](https://www.chpc.utah.edu/), with the first HRRR archive

The page of each model has its own sources, under **Sources & Info**.

The maps and the lists of wildfires and storms use:

- [Natural Earth](https://www.naturalearthdata.com/), for coastlines, borders, land and lakes
- The [U.S. Census Bureau](https://www.census.gov/), for county lines, which come with MetPy
- [GeoNames](https://www.geonames.org/), for the names of cities and towns. Its data has the license
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- The [National Interagency Fire Center](https://data-nifc.opendata.arcgis.com/), for active
  wildfires
- [IBTrACS](https://www.ncei.noaa.gov/products/international-best-track-archive) of NOAA, version 4r01,
  for the best tracks of tropical cyclones ([data](https://doi.org/10.25921/82ty-9e16);
  [Knapp et al., 2010](https://doi.org/10.1175/2009BAMS2755.1))

## Software

- [Herbie](https://herbie.readthedocs.io/), which finds, downloads and reads the data
- [ecCodes](https://github.com/ecmwf/eccodes) and [cfgrib](https://github.com/ecmwf/cfgrib) of
  ECMWF, which decode GRIB files
- [xarray](https://xarray.dev/), [NumPy](https://numpy.org/), [Polars](https://pola.rs/) and
  [Apache Arrow](https://arrow.apache.org/), for the data
- [MetPy](https://unidata.github.io/MetPy/) of NSF Unidata, for soundings, skew-T diagrams and
  county lines
- [Matplotlib](https://matplotlib.org/), [Cartopy](https://cartopy.readthedocs.io/),
  [Shapely](https://shapely.readthedocs.io/) and [pyproj](https://pyproj4.github.io/pyproj/), for
  the figures and the maps
- [cmcrameri](https://github.com/callumrollo/cmcrameri), with the
  [scientific color maps](https://www.fabiocrameri.ch/colourmaps/) of Fabio Crameri,
  [cmocean](https://matplotlib.org/cmocean/) and
  [cmweather](https://cmweather.readthedocs.io/), for the colors
- [uv](https://docs.astral.sh/uv/), which installs and runs all of these

None of these organizations endorses this extension.
