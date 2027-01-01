---
title: "Herbie: A Python package to find, download, and read numerical weather prediction data"
tags:
  - Python
  - meteorology
  - numerical weather prediction
  - GRIB2
  - Zarr
  - xarray
authors:
  - name: Brian K. Blaylock
    orcid: 0000-0003-2133-9313
    corresponding: true
    affiliation: 1
affiliations:
  - name: Independent Researcher, United States
    index: 1
date: 1 January 2027
bibliography: paper.bib
---

# Summary

Weather forecasts begin with numerical weather prediction (NWP): computer models that simulate how the atmosphere will evolve. National weather services run these models many times a day and publish much of the output openly. It is used to study storms, wildfires, and floods, to plan wind and solar power, and to train artificial intelligence (AI) models. But the data are spread over many servers, in very large files with cryptic names, in a format that few people outside meteorology know.

Herbie [@herbie] is an open-source Python package that makes these open data easy to use. A user names a model, a date, and how far ahead the forecast looks. Herbie finds the file, shows what is in it, downloads only the parts that are needed, and opens them as labeled arrays that are ready for analysis. It supports more than 80 models and observation products from weather services in the United States, Canada, and Europe. It can be used from Python, from the command line, or through a companion extension for Visual Studio Code.

# Statement of need

Access to NWP data has changed fundamentally in the last decade. Operational servers such as NOAA's NOMADS keep files for only a few days, so researchers who needed older forecasts once had to build archives of their own [@Blaylock2017]. Today, the NOAA Open Data Dissemination program and its cloud partners host long archives that anyone can read without an account [@Willett2022; @Willett2023], and ECMWF and other weather services publish open data too. This is a great opportunity for research, but using the data still takes specialized knowledge:

- **Where is the file?** Each model has its own folders, file names, run times, and forecast lengths, which change over the years. Copies on different servers start and end on different dates.
- **What is in it?** Most output is in GRIB2, a binary format of the World Meteorological Organization [@WMO306]. A GRIB2 file is a stack of independent *messages*, each with one variable, at one level and time, on the whole model grid. One file may have hundreds.
- **How can I get only what I need?** A surface file of the 3-km High-Resolution Rapid Refresh (HRRR) model [@Dowell2022] is about 160 MB, but its 2-m temperature is only about 1 MB (\autoref{fig:access}a).

Many researchers write scripts that work for one model and break when a server changes. Herbie replaces them with one maintained and tested interface. It is for atmospheric scientists, for researchers in fields that depend on weather, such as hydrology, energy, and wildfire science, and for teachers and students who should spend their time on the weather rather than on file formats.

# State of the field

Several tools cover parts of this task. The readers cfgrib [@cfgrib] and pygrib [@pygrib] decode GRIB files that the user already has, and `wgrib2` [@wgrib2] inspects and changes them. General tools such as `rclone` copy files whose addresses are known. `ecmwf-opendata` [@ecmwfopendata] and rNOMADS [@Bowman2015] each serve one provider, the latter for R. Siphon [@siphon] reads from THREDDS data servers, earthkit-data [@earthkit] is a general interface to many kinds of geospatial data with a focus on ECMWF services, and Earth2Studio [@earth2studio] fetches initial conditions for AI weather models.

Herbie fills the gap between them: finding and subsetting the *files of many models, from many providers, over their whole archive*. This knowledge of names, schedules, and mirrors does not belong in a GRIB decoder or the client of one provider, so Herbie is its own package. It builds on existing tools for everything else: cfgrib and ecCodes decode the data, xarray [@Hoyer2017] holds them, and Polars [@polars] filters the tables of contents.

# Software design

**Templates separate knowledge from machinery.** Each model is a small class that states where its files are, what options it has, and when it runs. Everything else is shared code. The most frequent change, a new or moved dataset, is thus a short contribution, and plugins can add private or local models. The cost is that templates can silently go out of date, so a scheduled workflow tests them against the real servers every night.

**Read the index, not the file.** NOAA and ECMWF publish a small text index with each GRIB2 file. Herbie turns it into a table, lets users select fields with a search string or an expression, and requests only the matching byte ranges over HTTP. If there is no index, it reads only the start of each message. This needs nothing from the provider but an ordinary web server, and the result is still valid GRIB2.

**Several sources, one answer.** Each template lists its mirrors in order of preference, and Herbie uses the first that has the file. A missing file is kept apart from a server that does not answer, as the first is a fact about the archive and the second a reason to try again. Requests to NOMADS are limited to the rate it allows.

**A new interface beside the old one.** The first interface, a single `Herbie` class with the model as an argument, has many users. The second (v2), introduced as a preview in version 2026.12.0, has one class for each model, so that editors can suggest its options and wrong ones are an error. It treats many dates, lead times, or ensemble members like a single file, and downloads their fields in parallel. Rather than break published research code, both are in the same package and can be used together.

**Beyond Python code.** The Herbie Data extension for Visual Studio Code uses v2 to browse archives, draw interactive maps, time series, soundings, and cross-sections, and compare models, all without writing code (\autoref{fig:vscode}). It shows the Python code for its maps, so that exploration can become a reproducible script. It is available from the [Visual Studio Marketplace](https://marketplace.visualstudio.com/items?itemName=brian-blaylock.herbie-data) and the [Open VSX Registry](https://open-vsx.org/extension/brian-blaylock/herbie-data).

![A wind forecast of the HRRR in the Herbie Data extension. Each numbered box below the map is a lead time.\label{fig:vscode}](vscode-extension.jpg){width="72%"}

# Research impact statement

Herbie grew out of an archive of HRRR output at the University of Utah [@Blaylock2017] and its use in wildfire research [@Blaylock2018]. It has been developed in public since June 2020, with code from about 50 people and issues and pull requests from more than 140.

Researchers have used it in peer-reviewed studies of wind power [@Millstein2023], solar power [@Bai2025; @Hobbs2026], heavy precipitation [@Richardson2024; @Schumacher2026], cold fronts [@Schumacher2025], and road temperatures [@Baldwin2023], and for a benchmark dataset of extreme weather for AI models [@Ran2025]. Other work studies the environments of tornadoes [@Coffer2025]. The COMET Program, which trains weather forecasters, has [reported](https://github.com/blaylockbk/Herbie/discussions/130) using it to prepare lessons.

## The value of open data

None of this would exist if the data were not open. Because anyone can read them, without a contract or a fee, a package maintained in spare time can serve national laboratories, companies, and students alike, and the studies above could begin with a question instead of an archive. Each is a return on data that were published once, for everyone. Much of that return appears far from the provider, in tools and discoveries that nobody could have planned.

Other fields show the same: after Landsat images became free in 2008, the number of publications per year that mention them grew more than fourfold [@Zhu2019]. The World Meteorological Organization now asks its members to share core data freely and without restrictions [@WMO2021], and ECMWF opened its entire real-time catalogue in 2025 [@ECMWF2025]. Herbie is an example of what people build when such data are available, and a reason to sustain and extend these programs: both the newest forecasts and the long archives.

# Limitations and outlook

GRIB2 was designed to send whole grids, and byte ranges cannot go below one message. Specialized plots of a small region, or long time series at one location, still need the full grid for every time (\autoref{fig:access}b). One year of hourly 2-m temperature at a single point of the HRRR takes about 10 GB of downloads to obtain 8,760 numbers.

![Parts of the data that are read (blue). (a) Herbie selects single messages of a GRIB2 file; sizes are for one HRRR surface file. (b) A time series at one point (orange) needs the whole grid of every message. (c) In a chunked Zarr store, it needs only the chunks with that point.\label{fig:access}](access-patterns.png)

Zarr [@zarr] removes this limit by dividing arrays into chunks that can be read independently (\autoref{fig:access}c). @Gowan2022 found time series from a Zarr copy of the HRRR archive to be about 40 times faster to access than from GRIB2. Icechunk [@icechunk] adds transactions and versions to Zarr, so that an archive can grow while others read it. It can also refer to chunks inside existing GRIB2 files, as do Kerchunk [@kerchunk] and VirtualiZarr [@virtualizarr]. This makes an archive look like one dataset without copying it, although each chunk is then still a whole message.

Analysis of long periods and specific places will likely move to such stores, while GRIB2 remains the format in which weather services deliver new forecasts. Herbie is designed for both. Version 2 already opens Zarr and Icechunk stores of the HRRR and GFS, made by the University of Utah and [dynamical.org](https://dynamical.org); reading the year of temperatures above from one of them took less than half a minute (`paper/point_time_series.py`). Extending this to more models is the main direction of future work.

# AI usage disclosure

<!-- AUTHOR: JOSS requires the names AND versions of all tools, and that you can truthfully make the last statement of this section. Complete and check it before you submit. -->

Generative AI was used for the software, its documentation, and this paper. From 2025, GitHub Copilot and ChatGPT (OpenAI) helped with a prototype of the command line interface, and Claude (Anthropic) with tests and early experiments. In late 2026, Claude was used extensively, through Claude Code, to generate and refactor code, tests, and documentation of v2 and the Visual Studio Code extension; the messages of these commits name the model and version. Claude also drafted the text and \autoref{fig:access} of this paper from an earlier draft and outline by the author, searched for related work, and checked the references. AI-assisted code is checked by the automated tests, by static type checks, and by the nightly tests against real servers. The author made the core design decisions, reviewed, edited, and validated all AI-assisted output, and is responsible for it.

# Acknowledgements

<!-- AUTHOR: JOSS requires all financial support to be named, and whether the sponsor was involved. Confirm that there was none, or name it here. -->

Herbie is maintained in the author's free time and received no dedicated funding. I thank everyone who has contributed code, reported problems, or answered questions, and the NOAA Open Data Dissemination program, its cloud partners, ECMWF, and all weather services that make their data open.

# References
