# About Herbie Data

## Why this extension was made

This extension is a proof of concept. It shows how [Herbie](https://herbie.readthedocs.io/) can find
weather model data, download only the variables you need, and turn them into maps, time series,
soundings and cross-sections.

### Why VS Code?

I am in VS Code all day, and so are many other people who write code. It is nice to stay in the editor and
make a custom weather map right there, next to the code that will use the same data.

Custom maps are not easy to offer on a website. Every map has to be made on a server, and someone has to
pay for that server and maintain it. Here, your own computer does the work:

- **You choose what is on the map:** the model, the variable, the area, the colors and the layers.
- **There is no platform to maintain.** VS Code gives the extension a place to run and a good display.
- **The data is yours.** The files are on your computer, ready for your own scripts, and the extension can
  show you the Python code for a map.

## GRIB: what is used today

GRIB2 is the most widely used format for sharing the output of numerical weather prediction models.
NOAA and other weather centers share their forecasts with it every day, and very large archives are
stored in it.

It works very well for what it was made for. The data is packed tightly, weather centers around the world
can read it, and one file usually has the whole forecast for one time. Getting one variable for a whole map is quick.

It is cumbersome if you want to slice the data in your own way. Each variable at each level is one piece
for the whole map, and it can only be downloaded as a whole:

| What you want | What is downloaded from GRIB files |
| --- | --- |
| A map of one variable | One field: a good fit |
| A map of a small area | The field for the whole area of the model |
| A skew-T at one point | About 84 fields of the HRRR, or 60 MB, to use one number of each |
| A time series at one point | A field for the whole map, for each time |

This is why some of the apps take a while.

## Zarr: the future

Formats such as [Zarr](https://zarr.dev/) store the data in small chunks. A program only reads the chunks
it needs, straight from the cloud. If they are made with this use in mind, a time series, a sounding or a
map of a small area needs only a small part of the data. With more model data in Zarr, applications like
this one would be much faster and much more practical.

## Why Herbie still matters

So much weather model data is still shared as GRIB2, and so much of the archive is only in GRIB2. Herbie
makes that data easy to find and use, for today's forecasts and for those of years ago.
