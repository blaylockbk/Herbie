# Changelog

## 0.1.1

- The list of models has filters: global or regional, analysis, observations and AI, which can be combined, such as
  regional and AI, and who makes them. It is sorted from A to Z
- Pins, places and units stay when you save several within a moment. Before, VS Code could undo one of them
- **ERA5** and the models of the Met Office, **UKV** and **UKMOGlobal**, which have NetCDF files: maps, wind barbs,
  specialized plots, time series, skew-T, cross-sections, comparisons and downloads work as for the other models.
  Only the levels and the area that are needed are downloaded where possible
- The colors of Herbie Paint change at the values of the National Weather Service in every unit, and not only in
  °F, mph and other American units. Before, the color of 160 mph was for 80 m/s, and is now for 72 m/s.
  The colors of radar reflectivity begin at 5 dBZ, and those of probabilities change at 5, 10, 20 … 100 %

## 0.1.0

First version.

- Ten apps in the side bar, each in its own tab: Explore & Map, Compare Models, Ensemble Maps,
  Ensemble Time Series, Time Series, Gridded Point Forecast, Skew-T, Cross-Section, Wildfires, Hurricanes & Typhoons and Bulk Download. They share the model, the date and the points.
- An orange banner in the side bar, which says that the extension is in preview, until you close it
- Grid of the available runs and lead times for each model, at any provider or at the one you choose
- The grid marks the analysis or the previous run that a map needs
- Products of a model with the same grid are used together, such as the pressure levels and the surface of the HRRR or RRFS, so that all variables are in one list
- Calendar to go to any date of the archive
- The files that are used in orange, and an outline around those that are valid closest to now
- One menu to search, pin and choose variables and specialized plots
- Downloads of files and single variables, also with a right click
- Bulk download of a range of dates, with the Python code or the command for it
- An interactive map, and with one click a figure of the same view for a paper or a talk, with color maps from Herbie Paint, Crameri, cmocean and cmweather
- US county lines on the maps, with coasts and borders that fit them
- Checkerboard around the interactive map where the model has no data
- Choice of units, such as °C or °F
- Wind speed and direction from U and V
- Specialized plots, such as red flag conditions, freezing temperature and flight categories
- Specialized plots for wind and solar power
- Specialized plots for fronts, upper air and storms, such as frontogenesis, temperature advection,
  vorticity, divergence, the jet stream, equivalent potential temperature and the K index
- Pins for variables and specialized plots, which are at the top of the lists in every app
- The analysis for the time of a forecast, for every variable, or how much the forecast differs from it
- Faint contours and wind barbs of the other run on the map of a difference
- Change since the previous run, for every variable
- Time series at points, of one run or as time-lagged ensembles, with a map that follows
- Saved places, such as your home or a ski resort, with a panel to add, rename and remove them in every app
  that uses places
- Skew-T diagrams with a hodograph and indices
- Cross-sections between two places, with a choice of colors, lines and levels, and a map of any
  variable that shows the line
- Forecasts at wildfires in the United States, those of now and of each year since 2014
- Outlines of wildfires at the time of a map, in the layers of all maps
- Tables of fires and storms to search and sort
- Forecasts for hurricanes and typhoons since 2014, with their best tracks from IBTrACS
- "Made by Herbie" on all figures
- Up to four maps or figures side by side, each with its own variable, layers and colors. They show
  the same time, also in a movie, and move and zoom together unless you turn off **Sync**. When you
  point at one map, the others show a crosshair and their value at the same place
- Up to six models side by side, for the same variable and valid time, with the same colors, layers and
  area, on the map projection of the first one, or as differences from it. The run and lead time of each model are found for you
- Maps of the mean, the spread and the members of ensembles, such as the GEFS, IFS, AIFS and CMCE, also
  as the difference of each member from the mean
- Time series of all members of an ensemble, with their mean and range, and a map of the mean
- Contours of sea level pressure and 500 mb height
- Contours of the terrain of the model
- The Python code that makes the same map, time series or skew-T, from the menu of a right click or the button **View Python**
- A shade where it is night at the time of the map, with the line of sunrise and sunset
- Labels of highs and lows
- Gray land below precipitation, reflectivity and other fields with empty areas
- A map right after the first click in the grid
- Movies of a whole run, of every run with the same valid time, or of the same lead time of every run,
  such as all analyses of some days: click a box of the grid again. Times without a file say so on
  the map
- Menu of a right click on a box of the grid, to download the whole file, and to view its index as text or as a table to search and sort
- Index files in **Sources & Info**, crossed out where a server has none
- The hours of a day side by side for models with a single lead time, such as RTMA and the radar of MRMS
- Only the last 1 to 48 hours in the grid, or some hours until a time in the past
- A box for each hour of Smoke, AQM, Dust, NDFD, ETSS, PETSS, GLWU and NWPS, which have all lead times in one file
- Bulk downloads list the files that are downloading, downloaded or failed, with their progress and the time that is left
- A button to change the storm
- Menu of a right click on a map, a time series or a cross-section, to copy the value or the latitude and longitude under the mouse
- **Gridded Point Forecast**: a table of colors with up to 10 models as rows and times as columns, for a run, one valid time or one lead
  time. A box has a turning circle while it is loading, and says which run it is from
- Integrated vapor transport (IVT), which shows atmospheric rivers
- More clicks on a box of the grid compare the runs in Time Series and Wildfires, for one valid time or one lead time
- Movies of cross-sections: a whole run, one valid time or one lead time
- Satellite colors of MetPy for simulated infrared and water vapor images
- The Python code is formatted and checked with Ruff
- **Save Figure…** for one image as PNG, PDF or SVG, or for a whole movie as separate images, a GIF or an MP4. The setting
  `herbie.movieFrameRate` has the usual speed
- **Download Data…** for a map, a movie, a time series, a skew-T or a cross-section: only its fields, as separate files or
  joined into one GRIB file, with the command and the Python code for it
- **Run in Terminal** runs the `herbie` command of a download in the terminal of VS Code
- A box for each file of a movie, to go through them with the pointer or the arrow keys. The maps load by
  themselves and are kept. A box is gray until its map is loaded, with a turning circle while it is loading
- Names of cities on the maps, with more of them as you zoom in, and a choice of density and opacity
- Search for a city by name to add it as a point or save it
- One **Layers** menu for everything on top of a map, and one for **Colors & Units**, the same in
  every app
- Buttons on the map to step through lead times and runs, also with the same valid time
- Wind barbs with adjustable density and opacity
- A tab for each point or fire in time series, and wind barbs above the lines of wind speed
- Pressure, heights, county lines and wind barbs also on the maps beside time series
- Movie of the map beside time series, with a choice of speed and a loop
- Button on maps to bring the first view back
- Panel with a description of the model, links, and the addresses of a file
- Links to Herbie on GitHub, in the side bar and its menu
- The download folder and the versions of Herbie and the extension, at the bottom of the side bar
- Side bar with the apps, which can be pinned. The one you are in is highlighted, and those that are
  open have a dot
- Walkthrough for new users, and **Explore & Map** opens the first time
- **About This Extension** in the **…** menu of the side bar: why it was made, and about GRIB and Zarr
- Buttons above the grid for a single file, the same run, the same valid time or the same lead time, and a line
  that says what is selected
- One button at the top of every app says which model, product and files it uses. Its panel has the models with a search box and
  pins, the options of the chosen one with the meaning of each value, and the grid. Its icon shows whether they are one file, a run, a lead time or a valid time
- Label on each model that says who makes it, such as NOAA, ECMWF or ECCC, which the search finds too
- Movies of long runs, such as all of the GFS, stay loaded: maps that do not fit into the memory of the page are kept outside of it.
  A bar next to the movie shows how much space they take, and a click on it opens the setting for the limit
- Files of a movie can be hidden with a right click on their box, and the movie passes over them
- Warning with a link to the installation page if uv is missing
