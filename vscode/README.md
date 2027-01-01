<p align="center">
  <a href="https://herbie.readthedocs.io/"><img src="https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/logo.png" alt="Herbie" width="360"></a>
</p>

# Herbie Data

Browse recent and archived weather model data directly in your editor. This extension runs
[Herbie](https://herbie.readthedocs.io/) on your computer to find the files of numerical weather
prediction models, put any variable on a map, and download what you need.

It is the step between looking at a website with weather maps and writing your own Python: you
choose the run, the variable, the area and the colors, and get to the data behind the map.

![The side bar with the apps, and the runs and lead times of the HRRR that are available](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/browse.png)

> **This extension is in preview.** Bugs are expected.
> [Suggestions](https://github.com/blaylockbk/Herbie/issues) and
> [pull requests](https://github.com/blaylockbk/Herbie/pulls) are welcome.

> **You need [uv](https://docs.astral.sh/uv/getting-started/installation/).** Install it on
> the computer where the extension runs. You do not have to install Python or Herbie; see
> [Requirements](#requirements).

## What it does

- **Find data.** Search 80+ models and observation products, such as HRRR, GFS, IFS, AIFS, GEFS, NBM and
  RRFS, and pin your favorites. A label says who makes each one, such as NOAA or ECMWF, and you
  can search for that too. Or show only global or regional models, analyses, observations, AI models, or those
  of one maker. A grid shows which runs and lead times are available.
- **Go back in time.** Choose any date from a calendar, as far back as the archive goes.
- **See it on a map.** Zoom and pan any variable, step through lead times and runs, or play them
  as a movie.
- **See what matters.** Specialized plots show red flag conditions, freezing temperatures,
  flight categories, frontogenesis, wind thresholds and more.
- **See what changed.** Show the difference from the run before for any variable.
- **Compare models.** Put up to six models side by side, for the same variable and the same time.
- **Follow a point.** Time series of one run or of many runs, with a map that follows the
  pointer, and skew-T diagrams. Search for a city, and save the places that you look at often.
- **Compare models at a point.** A table with a row for each model and a column for each time, colored like the maps.
- **Cut through the air.** Cross-sections between two cities, with a map that shows the line.
- **Look at ensembles.** See the mean, the spread and each member on maps, or all members as lines at your points.
- **Watch wildfires.** Choose from the active fires in the United States or those of past years, see their
  outlines on the maps, and compare the
  forecasts of humidity, wind and more.
- **Look back at hurricanes and typhoons.** Choose a storm since 2014, see the forecasts from
  that time, and compare them with the best track on the map.
- **Add layers.** City names, US county lines, wind barbs of any level, contours of sea level
  pressure and 500 mb height, labels of highs and lows, and a shade where it is night.
- **Make figures.** Save a map for a paper or a presentation as PNG, PDF or SVG, or a movie as GIF or MP4.
- **Get the Python code.** Right-click a map, a time series or a skew-T to see the code that makes the same image, and go on from there.
- **Use your units.** °C or °F, m/s, knots or mph, mm or inches.
- **Get the data of a picture.** Download only the fields that a map, a movie or a plot is made of, as separate files or as one GRIB file, or copy the command for it.
- **Download.** Get one variable or the whole file, or copy the `herbie` command that does it.
- **Download in bulk.** Choose a range of dates, the times, lead times and variables, and
  download them all, or copy the Python code or the command that does it.
- **Learn more.** Look up what a model is, what its variables mean, and where its files are.

![Wind of the HRRR on the interactive map, with city names, the Layers menu and a box for each lead time](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/interactive-map.jpg)

![A figure of the temperature at 2 m with contours of sea level pressure](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/figure.jpg)

## Requirements

[**Install uv**](https://docs.astral.sh/uv/getting-started/installation/) on the computer
where the extension runs. With Remote - SSH, WSL or a dev container, that is the remote
host and not the computer in front of you.

The extension runs Herbie with `uvx`, which comes with uv. The first start downloads
Python, Herbie and what they need, and can take a few minutes.

If uv is missing, the extension shows a warning with a button that opens the installation
page. Click **Try Again** after you have installed it. If it is still not found, restart VS
Code, or set the path of `uvx` in the setting `herbie.uvxPath`.

## Getting started

1. Click the Herbie icon in the activity bar. The first time, **Explore & Map** opens with it.
2. Click a model in the list on the left, and choose its product below the list.
3. Click a blue box in the grid, and then **Done**. The map shows the temperature, or what you looked at
   last. **Choose Data** at the top opens the grid again.
4. Click the name of the variable above the map to choose another one, such as the wind, or a specialized
   plot. After that, each box you click shows the same variable.
5. Click **Choose Data**, then **Same run** above the grid and **Done**, and press **▶** to play the whole run.

**Herbie: Get Started**, also in the **…** menu of the side bar, opens a walkthrough of the extension.

### The apps

The side bar has eleven apps:

| App                   | What it is for                                                |
| --------------------- | ------------------------------------------------------------- |
| Explore & Map         | See which files are available, and put variables on a map      |
| Compare Models        | See the same forecast from up to six models side by side      |
| Ensemble Maps         | See the mean, the spread and the members of an ensemble        |
| Ensemble Time Series  | Plot all members of an ensemble at your points                |
| Time Series           | Plot forecasts at your points, from one or more runs          |
| Gridded Point Forecast | See in a table of colors how up to ten models differ at a point |
| Skew-T                | Draw a sounding at a point                                    |
| Cross-Section         | See the air between two places, from the ground up            |
| Wildfires             | Choose fires of now or of past years, and plot the forecasts  |
| Hurricanes & Typhoons | Map the forecasts for a storm, with its best track            |
| Bulk Download         | Download a range of dates, lead times and variables           |

Each app opens in its own tab, so you can put a map and a skew-T side by side. A new app
begins with the model, the date and the points that you used last.

The app you are in is highlighted in the side bar, and the others that are open have a dot. Point at
an app and click the pin to keep it at the top of the list.

### The model

The wide button at the top of every app shows the model, its options such as the product, and the files that are used. Click it, or
**Choose Data**, to change any of them in one panel: the models and the options of the chosen one are on the left, and its files on the right.
Point at a model to read what it has, and at a value such as `prs` to read what it means. To find a model, type its
acronym or words of its name, such as `hrrr`, `hurricane` or `canadian ensemble`; Enter chooses the
first one. Click the pin of a model to keep it at the top of the list. Another model in one app does
not change the apps that are already open.

**Analysis and differences:** if a map shows the analysis, or a difference from it or from the previous run, the box of that other
run has an orange edge, and the legend and the text on the button say which run it is.

**Products that belong together:** some models put their variables in several files on the same grid, such as `prs` (pressure
levels) and `sfc` (surface) of the HRRR. The extension uses both at once, so you can search all variables without knowing
which file has them; a small label says which one it is. Click a product to turn it off or on. This works for the HRRR, RRFS,
AIGFS, AIGEFS and HGEFS. For the GFS and GEFS, you can turn on the file with less common variables. Models are never mixed, and
products with another grid or other times, such as `subh`, are used alone. Bulk Download gets one product at a time.

**Models with NetCDF files:** ERA5 and the models of the Met Office, UKV and UKMOGlobal, have one NetCDF file for each
variable. They work like the other models, with some differences:

- ERA5 is a reanalysis that comes months later, so the grid begins with days that are there. Choose another day in the calendar.
- The UKV has files for every quarter of an hour. Choose the minutes after the lead time in its options.
- The Met Office has wind speed and direction. U and V are made from them.
- **Download Data…** saves separate files, because they cannot be joined into one.
- There is no Python code yet for time series and skew-T diagrams of these models. Maps have it.
- A skew-T can take half a minute, because many variables are read.
- They need a Python older than 3.15, because the package h5py is not ready for that one. uv finds or downloads one by
  itself. Only if you chose your own environment with Python 3.15 in `herbie.path`, these models do not work yet.

The data of the Met Office have the license [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/): name the Met Office if you publish them.

### Pinned variables

Click the pin of a variable or a specialized plot to keep it at the top of every list. Temperature,
humidity, wind and a few others are pinned from the beginning; click their pin to remove them.

All apps have the same pins, also after a restart. With Settings Sync in VS Code, they are synced
too. The variables that are pinned from the beginning work for every model. Others keep the name that
their model gives them, so a pin from the HRRR also shows for the GFS, but often not for the IFS.

### The grid

Each row of the grid is a model run, and each column is a lead time. Blue files are
available and gray ones are not. A dashed box means that the server could not be asked,
so the file may exist. A white dot marks files you already downloaded in full. Point at a
box to see when the run started, when the forecast is valid, and how far that is from now.
A model with a single lead time, such as RTMA or the radar of MRMS, has the hours of a day side by side instead. Scans that come every two
minutes are thinned to one of every 10 minutes when the grid shows several days. To see the last hours only, choose them under **Time shown**.
**Use the file closest to now** above the grid starts without a search.
The box you click turns orange. Boxes with an outline, white in dark themes, have the valid time that is closest to now.

The grid is the same in every app. The wide button in the banner always says which files the app uses.
Its icon shows it too: one orange box for a file, a row for a run, a column for a lead time, a diagonal for a valid time, or all boxes.
Click anywhere on it to open the panel with the grid on top of the page. It stays open
while you choose, and **Done** at the same place, Escape or a click beside it closes it. **Explore & Map**, **Compare Models** and
**Ensemble Maps** need a file first, so there it opens by itself. The files that are used are orange:

- **Explore & Map**, **Compare Models**, **Ensemble Maps** and **Hurricanes & Typhoons** use one file, or many for a movie;
  see below.
- **Skew-T** uses one file. Click another box to use that one.
- **Cross-Section** uses one file, or many for a movie; click the same box again.
- **Ensemble Time Series** uses one run with its lead times.
- **Gridded Point Forecast** uses one run with its lead times. Click the same box again for every run with
  the same valid time, or with the same lead time.
- **Time Series** and **Wildfires** use many: one run with its lead times, several runs, or
  every run with a forecast for the same time. Click a box to begin with its run, and
  again to compare every run for the same valid time, or with the same lead time.
- **Bulk Download** shows what it will download.

Orange stripes mean that a file is needed but not available. For more than seven days of runs,
the grid shows the last seven.

In **Explore & Map**, **Compare Models**, **Ensemble Maps** and **Hurricanes & Typhoons**, clicks on the same box go
through four choices. The buttons above the grid show which one it is, and choose one directly:

1. That one file.
2. All lead times of its run.
3. Every run in the grid with a forecast for the same valid time, to see how that forecast has
   changed.
4. The same lead time of every run in the grid. Begin with a box in the column of hour 0 to see all
   analyses of the days in the grid, and choose more or less time with **Time shown**.

For the last three, the maps load by themselves, and **▶** below the map plays them as a movie. You can pause it, change the speed, and
turn off **Loop**. Below it is a box for each file, with its lead time and hour. A gray box is
not loaded yet, one with a turning circle is loading now, and it turns blue when its map is ready. Loaded maps are
kept while you look at other files and variables. The bar next to **Loop** shows how much memory they take. Only a movie that needs
more than the limit has to load some again; click the bar to change the limit. In Ensemble Maps and Cross-Section, which
need many downloads for each time, the rest loads when you press **▶**. Move the pointer over the boxes or press the ← and → keys to go through them yourself. While the movie plays, click a box
to stop there. The file on the map is red in the grid. The first time
takes longer, because each file is downloaded; the movie of a long run can be more than 100 MB.
If a file is not available, or does not have the variable, the map is empty for that time and says
**No data**, so the movie leaves nothing out.

**Hide a file that you do not need:** right-click its box and choose **Hide in Movie**, or press H on it. It gets a crossed-out eye,
and the movie, its downloads and a saved GIF or MP4 leave it out. A click on the box still shows it. **Show in Movie** brings it back.
**Show All Hidden in Movie**, in the menu of every box, brings back all of them, and so does the button **1 hidden** next to **Loop**. This is only kept while the tab is open.

**Right-click a map, a time series or a cross-section** to copy the value under the mouse, or its latitude and longitude.

**Right-click a blue box** to download the whole file, or to look at its index. **View Index Table** opens a tab
with a table to search and sort, with the name, level, place and size of each field. **View Raw Index** opens the index file as text. The index is the
list of what is in the file. If a server has none, Herbie shows a list that it reads from the file itself.
**View Index Table** is also next to the name of the file.

Smoke, AQM, Dust, NDFD, ETSS, PETSS, GLWU and NWPS have all lead times of a run in one file. The grid has a box for each of them, so maps, movies and
time series work as for other models. **Download Whole File** gets all hours at once. The hours of NDFD change from run to
run, so those of a run are only certain once you have clicked it.

**+ Add Panel** shows another variable beside the first one, up to four in all. Each panel has a
tab with its own variable, layers and colors; click a tab or its map to change them, and **×** to
remove the panel. All panels show the same run and lead time, and the arrows and the movie change
all of them. The maps also move and zoom together, and when you point at one, the others show a
crosshair at the same place, with their own value. Click **Sync** on a map to move that one alone,
and click it again to bring it back to the others. **Save Figure…** saves the panel whose tab is
open.

Click the date to open a calendar, where you can jump to any month and year. **Time shown** and **Lead times (h)** say how much
the grid shows. **Time shown** has whole days, and also 1 to 48 hours. Hours too short for a run of the model are left out, so the GFS begins with 6.
**Until (UTC)** says when the hours end: now, or an hour of the chosen date. A movie of all times then has only those hours. At first, it has enough days to fill the grid: two for a model that runs every hour, and more for one that runs less often. In apps that find their files themselves, such as Time Series and Cross-Section, these do not change the files
that are used until you click a box. The grid takes each file from the first provider that has it. To see what one provider has, choose it under **Provider**; many only keep the last days.

The version of Herbie that is running is shown at the bottom of the side bar, with the version of the extension
and the download folder. Click the folder to choose another one.

### Compare models

![Temperature of the HRRR, GFS, IFS, NBM, GDPS and AIFS for the same time, side by side](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/compare.jpg)

1. Open **Compare Models**. The model in the banner is the main one, and the grid shows its files.
   Click a box, and then **Done**.
2. Choose the models to compare it with, up to five. **+ Add Model** adds one, and **×** removes it.
3. Click a variable, as in **Explore & Map**. Each model gets a map of the same variable.

All maps show the same valid time. Models start at different hours and have different lead times, so
you can choose which run the other models use:

- **Same run, or the last one before it** compares forecasts that were made at about the same time.
- **Newest run for each time** compares the latest that each model says about that time.

Some models skip hours; the IFS, for example, has a forecast every three hours. With **Closest time if a
model skips one**, its map shows the closest time, at most three hours away, and an orange line below the
map says how far off it is. Without it, that model is left out for this time. The orange line also tells
when precipitation is for other hours than that of the main model.

All models are drawn on the map projection of the main one, so a place is at the same spot on every map.
Each spot has the closest value of the model; nothing is averaged. If a model covers less than the main
one, the rest of its map is empty, so choose the model with the smaller area as the main one.

The layers, colors and units are the same for all models. The maps move and zoom together, and pointing at one shows the value of every model at that place. The movie and the
figures work as in **Explore & Map**. With **Python Figure**, each model has its own **Save Figure…** button.

**Difference from …**, above the maps, shows how much each of the other models differs from the main one,
which stays as it is:

![Temperature of the HRRR, and how much the GFS, IFS, NBM, GDPS and AIFS differ from it, in blue and red](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/compare-difference.jpg)

- For most variables, red is more than the main model and blue is less. For rain, snow and moisture, blue is more.
- All differences have the same scale, so you can compare the models with each other. Your color map and
  range only change the main model.
- They are on the grid of the main model, with the closest value of the other one. Next to mountains and
  coasts, a part of the difference comes from the size of the grid cells.
- Contours and wind barbs still show the forecast of each model.
- Totals of precipitation for different hours are not subtracted.

Variables are matched by their meaning, because models name them in different ways. If a model has the
variable in another product, that one is used. A few variables only exist in one model.

### Ensembles

An ensemble is one model that runs many times from slightly different beginnings. Where its members
agree, the forecast is more certain. Both ensemble apps only list models that have members, such as
the GEFS, AIGEFS, IFS, AIFS, CMCE and RRFS, and keep their own model.

#### Ensemble maps

![Mean, spread and members of the GEFS side by side](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/ensemble-maps.jpg)

1. Open **Ensemble Maps**, and click a box and a variable as in **Explore & Map**.
2. The first map shows the mean of all members, and the next one the spread, which is their standard
   deviation. The others show members; **Control** is the run without changes to its beginning.
3. Click numbers to add or remove members, or **All** for a small map of each one.

**Difference from Mean** shows how much each member differs from the mean. The layers, the colors, the movie
and the figures work as in **Compare Models**. The spread has its own colors.

If a model has files with the mean and the spread, they are used. Otherwise they are worked out from
all members, which takes up to half a minute for the first map of the IFS or AIFS. If members are missing, the
title says how many were used. There is no mean for categories, such as the type of precipitation.
A movie with all members downloads a file of each member for each time, so choose few members for long runs.

#### Ensemble time series

![Temperature of all GEFS members at a point, with the mean as a thick line, and a map of the mean](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/ensemble-series.jpg)

1. Open **Ensemble Time Series**, add points and choose variables.
2. Choose the lead times. `0-120/6` means every six hours for five days. The page says how large the
   downloads are, because every member has its own.
3. Click **Draw Time Series**. Thin lines are the members, and the thick red line is their mean. The dark
   band has the middle half of the members, and the light one those from 10 to 90 %.

Point at a line to see which member it is, the mean and the spread. The map shows the mean for that time.
**Members** shows only the lines or only the range. **Save Values…** saves the values of every member.

### Bulk download

![Choosing dates, times, lead times and variables for a bulk download](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/bulk-download.png)

1. Open **Bulk Download**, and choose the first and the last date.
2. Choose initialization times and lead times. At first, all times and only the analysis
   are chosen. Shift and a click choose several at once.
3. Choose variables, or **Whole files**. The page says how many files that is, and about how
   large they are.
4. Click **Download**, or **Show Code** to copy the Python code or the command. **Run in Terminal** runs the command.

The page lists the files that are being downloaded, each with its progress, and those that are
ready, with their folder. Errors are in red. Above the lists are the speed and the time that is left.

Files that you already have are not downloaded again. **Stop** ends after the files that are
being downloaded.

### Sources and info

**Sources & Info**, the ⓘ at the top right, opens a panel on the right that says what the model is, links to its
websites and to pages that explain the variables, and lists every address of the file you
clicked, with its size. Below each address is its index file, which **Open** shows in the editor. It is
crossed out if that server has none. Escape closes the panel.

### Specialized plots

These are derived from several variables, and many show where values cross thresholds that forecasters
use. They are in the same menu as the variables, with a blue tint, and **Specialized Plots** in that menu shows only them. The list
only has the plots that the file has the variables for, so it is longer for some models, such as HRRR
and GFS, than for others.

| Group            | Plots                                                                                                             |
| ---------------- | ----------------------------------------------------------------------------------------------------------------- |
| Fire weather     | Red flag conditions, Fosberg fire weather index, vapor pressure deficit                                           |
| Cold and winter  | Freezing temperature, freezing wet-bulb temperature, precipitation type, dangerous wind chill, blizzard conditions |
| Heat             | Heat index danger levels                                                                                          |
| Aviation         | Flight categories, low visibility, surface wind, surface gusts, density altitude, freezing level                  |
| Severe storms    | Severe storm ingredients, instability, significant tornado parameter, rotating storms, energy helicity index, K index, total totals, lapse rate, cloud base height, moisture convergence |
| Fronts and lift  | Frontogenesis, temperature advection, absolute vorticity and its advection, divergence                            |
| Upper air        | Equivalent potential temperature, jet stream, thickness from 1000 to 500 mb                                       |
| Moisture and sea | Moist air, integrated vapor transport (IVT) for atmospheric rivers, moisture transport, marine wind categories    |
| Wind and solar   | Wind turbine output, wind power density, wind turbine problems, solar panel output, wind and solar together       |

You can change the thresholds for red flag conditions, severe storm ingredients and turbines, next to the menu. The
criteria for a red flag warning differ between offices of the National Weather Service.

Some have a choice of pressure levels, such as frontogenesis at 925, 850 and 700 mb. Those that
compare neighboring places, such as frontogenesis and divergence, leave out details smaller than about
50 km, and they are only for maps, not for time series.

These plots are made from model output. They are not official warnings, and not a briefing
for a flight.

### Maps

The menu **Variable** has all variables of the file and the specialized plots. Search in it, and click one
to show it. Right-click one to download only that variable, or to copy the command that does so. **Layers** has
everything that can be on top of the map, and **Colors & Units** has the units, other color maps and
the range of values. Every map of the extension has these two menus at the same place above it, and
your layers are kept for the next time.

- The map zooms with the mouse wheel, moves by dragging, and shows the value under the pointer.
  The arrows in its corner go to other files of the grid: ◀ ▶ to another lead time, ▲ to
  a newer run and ▼ to an older one. ↖ and ↘ also change the run, but keep the valid time,
  to see how the forecast for that time has changed. The view and the range of the colors stay the same,
  so that you can compare the maps.
  A gray checkerboard means that the area is outside of the model.
- **Save Figure…** saves what the map shows for a paper or a presentation: a PNG, a PDF
  or an SVG. It has the same area, colors and layers. A message then offers to open it.
  If the map is part of a movie, you can also save **all images** as files in a new folder, or one **GIF** or **MP4**, and choose
  its speed. Times without data are left out. The first MP4 also downloads the program that writes it (ffmpeg, about 40 MB).
  The setting `herbie.movieFrameRate` has the speed that is chosen at first.
- To see the figure before you save it, change from **Interactive Map** to **Python Figure** in the corner
  below the map. Drag a box on the figure to show only that part, and **Whole Map** to show all of it.
  Dragging with Shift on the map makes a figure of a box too.

Both use the projection of the model. The colors come from
[Herbie Paint](https://herbie.readthedocs.io/en/stable/user_guide/tutorial/paint.html)
where it has some for the variable: temperature, dew point, wind chill, heat index, wind
speed, relative humidity, cloud cover, precipitation, snow, ice, probabilities, waves,
reflectivity, PM2.5, ozone, terrain, land use and soil type. They mean the same value on
every map. All other variables use the
[scientific color maps](https://www.fabiocrameri.ch/colourmaps/) of Fabio Crameri, which
fit the values of the whole map.

The list of color maps starts with others that suit the variable. They come
from Crameri, [cmocean](https://matplotlib.org/cmocean/) and Matplotlib, whose colors
change as evenly as the data, and for reflectivity from
[cmweather](https://cmweather.readthedocs.io/), whose *ChaseSpectral* and
*HomeyerRainbow* are also made for people who are color-blind. You can also reverse a color map and set
the range of the colors.

Simulated satellite images (brightness temperature) have the colors of
[MetPy](https://unidata.github.io/MetPy/) that forecasters know: *ir_rgbv* for infrared, with the coldest cloud
tops in yellow and red, and *WVCIMSS* for water vapor, with dry air in orange and moist air in white
and green. More are in the list. Unless you set a range, they go from −90 to 40 °C, and for water vapor from −78 to −8 °C.

Where there is no rain, snow, smoke or reflectivity to show, land is light gray and water
is white. Precipitation is shown from 0.25 mm (0.01 in), snow depth and snowfall from
0.25 cm (0.1 in), and rates from 0.1 mm/h.

Land use and soil type have a legend with the names of the categories on the map.

**Units** changes the units of temperature, wind, precipitation, snow, heights, visibility
and pressure. Your choice is kept for all variables of that kind. The colors of the
National Weather Service change at round numbers in American units, such as 0.1 in, and at
similar round numbers in metric units, such as 2.5 mm. So a place can get a slightly
different color when you change the units.

*Wind speed* and *Wind direction* are listed after each U component. The direction is
where the wind comes from, relative to true north, also for models that give the wind
relative to their grid. Downloading one of them downloads U and V.

**Wind barbs** draws the wind of any level in the file on top of any variable. Their
distance stays the same when you zoom, so you see more of them close up. *Density* and
*Opacity* change how many there are and how much they cover. A half barb is 5 knots, a
full one 10 and a flag 50, in all units.

**Highs and lows** marks the centers of high and low sea level pressure with H and L and
their pressure in hPa. A center is shown if the pressure around it is higher (or lower) on
every side by at least 1.5 hPa, or 2 hPa on a map of the world. Over high mountains and ice
sheets, sea level pressure is only an estimate, so centers there mean little. Centers
at the edge of a regional model can be missing.

**Terrain height** draws contours of the ground as the model sees it, in meters, every 500 m or
less on flat maps. Mountains in a model are smoother and lower than the real ones. A few models,
such as the NBM and the RRFS, do not have it in their files.

**Python code.** Right-click a map, a time series or a skew-T and choose **View Python Code** or **Copy Python Code**,
or click **View Python**. The code opens in a new editor tab. It makes the same image with Herbie and
Matplotlib: the same data, area, colors and layers. The code for a storm downloads its best track from NOAA with Polars. Save it, for example as `map.py`, and run `uv run map.py`: the
first lines name the packages it needs, and uv installs them. This needs Herbie 2026.12.0 or newer. Details such
as the places of labels differ a little, and labels of highs and lows and wildfire outlines are not in the code.
Cross-sections do not have this yet.

**Download Data…** gets only the fields that the picture is made of: the variable, the contours, the wind
barbs and the other run or model of a difference. Click the button, or right-click a map, a time series, a skew-T or a
cross-section. For a movie, choose all its files or only the one that is shown. **Separate files** go to your
download folder, one for each file they come from. **One GRIB file** joins everything, in the order of time.
**Run in Terminal** does the same with the `herbie` command in the terminal of VS Code, and **Copy Command** copies it. If the files need different fields, or are of one valid time, one
command cannot join them; then use **Download**, or **View Python** for a script.
City names, borders and wildfire outlines are not weather model data, so they are not in it. In **Compare Models**, the maps of the other
models have the time that is shown, not the whole movie. Models with all lead times in one file, such as Smoke, can only be downloaded as whole files.

**Night** shades where the sun is down at the valid time of the map, and moves with the movie. The
line is where the sun rises or sets, and the shade gets darker until the end of civil twilight. *Opacity*
changes how dark it is.

**City names** come from [GeoNames](https://www.geonames.org/). From far away, only large cities
are shown, and smaller ones appear as you zoom in, down to about 500 people. *Density* and *Opacity*
change how many there are and how strong they look. They are downloaded once, about 14 MB.

**Wildfire outlines** show fires in the United States at the time of the map; see
[Wildfires](#wildfires).

**US county lines** help when you zoom in on a small area. They are downloaded once, about 5 MB.
The coast and the borders of the United States then come from the same data, so that all lines fit.

The contours, highs and lows are downloaded only when you turn them on, from another file
of the same run if the chosen one does not have them. The contours of pressure and height are smoothed, by about 20 km for fine models,
so that mountains and storms do not make them unreadable. A few models, such as the NBM,
have no such fields.

A map begins with the forecast. The list next to **Colors & Units** has more to show for the same time:

- **Analysis** is what the model had as the state of the weather then, from the run that began at that
  time. It has the colors of the forecast, so you can go back and forth between them.
- **Change since previous run** shows how much the forecast has changed. The previous run is the newest
  older run with a forecast for the same time: for the HRRR, the run one hour before, or six hours
  before for long lead times.
- **Difference from analysis** shows how much higher or lower the forecast was than the analysis.

The last two also show the layers of the other run, so that you see how the weather itself is different:
its contours of pressure and height are faint and dashed, and its wind barbs are faint.

![How much a forecast of the temperature differs from the analysis, with the pressure and the wind of both](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/analysis-difference.jpg)

There is no analysis for a time that is still to come. If the model has no run at that hour, as the GFS
at 03 UTC, or no such field at the start of a run, as rain, the shortest forecast takes its place. The
title of the map always says which run it is. A total since the start of a run cannot be compared, so
choose the total of the last hours for that.

### Time series and skew-T

In **Time Series** and **Skew-T**, search for a city, such as `salt lake` or `portland me`, or type a
latitude and longitude, such as `40.76, -111.89`. Enter takes the first one. You can also press
**Pick a Point** on a map of **Explore & Map**. All apps have the same points. In
**Wildfires**, choose fires in the table instead. The value is that of the nearest grid point.

Every app that uses places has the button **Places** at the top right. It is for the places that you look at often, such as your home or a ski resort.
It opens a panel, where you can search a place to add it, click a name to change it, tick a place to use it
in the app, or remove it. In **Cross-Section**, **A** and **B** put a place at an end of the line. The list
**Saved places** beside each search box has the same places, also after a restart. On a map, **Pick a Point** and
then **Save Place…** saves a point too. If you turn on
Settings Sync in VS Code, your places are synced too.

A time series shows either some runs with all their lead times, or every run that has a
forecast for a range of valid times (a time-lagged ensemble). There is one plot for each
variable, and a tab for each point or fire. The newest run is red, and older ones are paler.
Plots of wind speed have **wind barbs** of the newest run above the lines.

Move the pointer over a plot to see the map around the point for that time, and click the plot to
hold a time. Or press **▶** below the map to play all times as a movie, or move the pointer
over the boxes below it, one for each time. The map can show another variable, such as the reflectivity. **Layers**
and **Colors & Units** are the same menus as in **Explore & Map**. The button with the round arrow brings the
first view back after you have moved the map.

**Save Figure** keeps the plots of the open tab, and **Save Values** the numbers of all points
(CSV). To save the map beside the plots, or its movie, right-click it and choose **Save Figure…**.

**Add Variables** has all variables and the specialized plots, the pinned ones first. Click as many as
you like, and click one again to remove it.

At first, the newest run that is complete is used. A run that is still being published has only its first lead times.

Each file needs its own download, so the page shows how many files and about how many MB it
will be. Fewer lead times (`0-48/3`) or more hours between the runs make it faster.

A skew-T shows temperature, dew point, wind, the path of a parcel, a hodograph and the usual
indices, computed with [MetPy](https://unidata.github.io/MetPy/). For the HRRR, that is about
60 MB with a level every 50 hPa.

### Gridded point forecast

![A table of the temperature and the wind in Monterey, California, from four models](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/point-forecast.jpg)

**Gridded Point Forecast** shows how models differ at your points. Each variable has a table with a row for each model and a
column for each time, and the default colors of the maps with their legend.

1. The model at the top is the first row, and its files make the columns. **+ Add Model** adds a row, up to ten in all. Your pinned models come first.
2. Search for a point, and choose the variables with **Add Variables**. Each point has its own tab.
3. Choose a run and its lead times. Or click **Choose Data**: more clicks on the same box choose every run with the same valid
   time, to see how the forecast has changed, or with the same lead time.
4. Click **Get Forecasts**. A gray box is not loaded yet, and one with a turning circle is loading now. A striped box has no
   forecast. If you add a model or a variable later, only what is missing is downloaded.

All boxes of a column are for the same valid time. Models that do not start at that hour use the last run before it, or the newest one if you
choose that under **Times of the other models**. Point at a box to see its run and lead time. A star marks a value for a slightly different
time, for other hours, or with another definition.

At first, the newest run that is complete is used. **Save Values** saves the tables (CSV).

### Cross-sections

![The wind between Monterey and Salt Lake City, a map with the line, and the panel with the saved places](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/cross-section.jpg)

1. Open **Cross-Section**, and search for the two cities, or type a latitude and longitude. Your saved
   places and points are in a list next to the search. **⇄** swaps the two ends.
2. Choose what the colors show, such as wind speed, humidity, potential temperature or the wind across
   the section, and which lines go on top.
3. Look at the size of the download, and click **Draw Cross-Section**.

The section follows the shortest way between the two places, with the ground in brown. Point at it to
see a value, and where that place is on the map beside it. The map can show any variable or
specialized plot, with the same **Layers** and **Colors & Units** as the other maps. **Save Figure…**
saves the section together with the map, or its movie.

For a movie, click the same box of the grid again, or use the buttons above it: the whole run, then every run with the same valid
time, then every run with the same lead time. Press play below the section; the map plays with it, and
the colors stay the same. Each file is downloaded when the movie needs it, so choose fewer under
**Choose Data** if that is slow.

A cross-section needs every variable at many levels. For the HRRR, that is about 35 MB with a level
every 50 hPa up to 200 hPa; **All levels** is about twice as much. Fewer levels, such as only up to 500
hPa, make it faster. What was read stays, so changes of the colors need no new download.

### Wildfires

![The fires of 2024 in a table, and the humidity at the Park Fire with a map of its outline](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/wildfires.jpg)

The table has the fires that burn now, or those of at least 100 acres that began in a year since
2014. Type to search it, and click the head of a column to sort by it. If you choose a fire of the
past, the runs are those of the day when it was discovered. Choose a model with an archive for
that time, such as the HRRR.

**Wildfire outlines** in the **Layers** of a map shows where the fires were at the valid time of the
map. It is on in this application, and you can turn it on in all others. Each outline is the last
one that was mapped before that time. It is dashed if only a later or the final one is known. The
text below the map says when it was mapped. Maps of large areas only show fires of more than
1,000 or 5,000 acres.

| Years         | Outlines                                                                |
| ------------- | ----------------------------------------------------------------------- |
| 2000 to 2019  | Many for each large fire (GeoMAC)                                       |
| 2020 to 2022  | Mostly only the final one                                               |
| Since 2023    | Often one for each day (WFIGS), but fewer for some fires                |

All of this comes from the
[National Interagency Fire Center](https://data-nifc.opendata.arcgis.com/) and is only for the
United States. An outline can be hours or days old, so do not use this extension for decisions
about safety.

### Hurricanes and typhoons

![The best track of Hurricane Milton on a GFS forecast of wind gusts](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/hurricane.jpg)

1. Open **Hurricanes & Typhoons**, and choose the year in which the storm began, from 2014 on.
2. Choose a storm. The page goes to the day when it was strongest, and the grid has the runs
   of that time. Click another day of the storm to go there.
3. Click **Choose Data**, and then a box and a variable, as in **Explore & Map**.
4. Click **Change Storm** next to the name of the storm to choose another one.

The map and the figure show the best track, with a color for each strength. The circle is where
the storm was at the valid time of the forecast, so you can see how far off the forecast was.
**Best track of the storm**, the last one under **Layers**, hides it.

The grid begins with the GFS, whose archive goes back to 2015. For long forecasts it has every
sixth lead time until the storm ended; type others under *Lead times*. Files from before 2021
come from NSF NCAR and have no index, so the list of variables takes about a minute. Regional
models such as the HRRR only show storms that cross their area. For the HAFS, HMON and HWRF models,
the number of the storm is filled in.

The best tracks are extra data from
[IBTrACS](https://www.ncei.noaa.gov/products/international-best-track-archive), an archive of NOAA.
They are only downloaded if you use this app: about 3 MB for each year you choose, which is then
kept on your computer. The archive is updated a few times a week, and tracks of recent storms are
provisional. This is not a source of warnings; do not use it for decisions about safety.

## About this extension

This extension is a proof of concept of what Herbie can do with GRIB2 files, the format in which most
weather model data is shared and archived today. Formats such as Zarr will make applications like this
one much faster. Read more in
[About Herbie Data](https://github.com/blaylockbk/Herbie/blob/main/vscode/ABOUT.md), also in the **…**
menu of the side bar.

## Settings

| Setting                | Meaning                                                                  |
| ---------------------- | ------------------------------------------------------------------------ |
| `herbie.saveDirectory` | Folder for downloads. Default: Herbie's own setting, `~/herbie-data`     |
| `herbie.movieFrameRate` | Images per second of a saved GIF or MP4. Default: 2 |
| `herbie.movieMemory` | Gigabytes that the loaded maps of a movie may take, in each tab with maps. Default: 2.5 |
| `herbie.path`          | Where Herbie is installed. Default: the newest release, with `uvx`       |
| `herbie.uvxPath`       | Path of `uvx`, if it is not found by itself                              |

### Use your own Herbie

By default, the extension runs the newest released version of Herbie, and you do not have to
install it. To use another one, run **Herbie: Choose Where Herbie Is Installed…**, or set
`herbie.path` to the full path of one of these folders:

- **A Python environment** (conda or venv) with everything the extension needs:
  `pip install "herbie-data[vscode]"`. It does not need uv.
- **A copy of the Herbie repository**, to try changes in Herbie. This needs uv.

**Herbie: Use the Released Version of Herbie** goes back to the default. The side bar shows which
version is running.

## Herbie in Python

This extension is built on [Herbie](https://github.com/blaylockbk/Herbie), a Python package.
To get the same data in your own scripts and notebooks, see its documentation:

- [Herbie documentation](https://herbie.readthedocs.io/en/stable/)
- [Installation](https://herbie.readthedocs.io/en/stable/user_guide/install.html)
- [User guide](https://herbie.readthedocs.io/en/stable/user_guide/index.html)
- [Gallery of models](https://herbie.readthedocs.io/en/stable/gallery/index.html)
- [API reference](https://herbie.readthedocs.io/en/stable/api_reference/index.html)

The extension is made possible by open-source packages and by the weather centers that share their
data. See the [acknowledgments](https://github.com/blaylockbk/Herbie/blob/main/vscode/ACKNOWLEDGMENTS.md),
also in the **…** menu of the side bar.

Herbie and this extension are open source. You can find them
[on GitHub](https://github.com/blaylockbk/Herbie), where you can also
[report problems](https://github.com/blaylockbk/Herbie/issues), contribute, or leave a star.
