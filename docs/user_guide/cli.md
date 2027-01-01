# ⌨️ Herbie CLI

The `herbie` command finds, inspects, downloads and plots weather model data from the terminal.

## Installation

```bash
pip install 'herbie-data[v2]'
```

With uv, install it as a tool or run it without installing:

```bash
uv tool install 'herbie-data[v2]'
uvx --from 'herbie-data[v2]' herbie --help
```

The command uses the Herbie v2 API. Without the `[v2]` extra, it only tells you what to install.

## Commands

| Command     | What it does                                            |
| ----------- | ------------------------------------------------------- |
| `data`      | Print the address of the GRIB file                      |
| `index`     | Print the address of the index file                     |
| `inventory` | Print the fields in the file                            |
| `download`  | Download a file or part of it                           |
| `sources`   | Print every possible address as JSON                    |
| `status`    | Check every source and show which has the file          |
| `list`      | List the models, or the options of one model            |
| `plot`      | Draw maps of fields and save them as images             |

`herbie --help` and `herbie COMMAND --help` show all options.

## Examples

```bash
# Address of a HRRR surface file, and of the newest one
herbie data -m hrrr --product sfc -d "2023-03-15 12:00" -f 0
herbie data -m hrrr --latest

# Part of a GFS file: temperature at 850 mb, 24 hours ahead
herbie download -m gfs --product 0p25 -d 2023-03-15T00:00 -f 24 --subset ":TMP:850 mb:"

# All fields of a RAP run
herbie inventory -m rap -d 2023031512 -f 0

# Several runs and lead times
herbie download -m hrrr -d 2023-03-15T00:00 2023-03-15T06:00 -f 1 3 6 --subset ":UGRD:10 m"

# A map of the temperature, with contours of the sea level pressure
herbie plot -m hrrr --latest -f 6 --subset ":(TMP:2 m above|MSLMA)"

# Look on Google only
herbie data -m hrrr -d 2023-03-15 -f 0 -p google
```

## Choosing files

| Option                       | Meaning                                                      | Default             |
| ---------------------------- | ------------------------------------------------------------ | ------------------- |
| `-d`, `--date`               | Model run, or several                                        | this or `--latest`  |
| `--latest`                   | The newest run that is available                             |                     |
| `-m`, `--model`              | Model name, in any letter case                               | `hrrr`              |
| `--product`                  | Which file of the model                                      | the model's default |
| `-f`, `--step` (or `--fxx`)  | Lead time in hours, or several                               | the first one       |
| `-p`, `--priority`           | Sources to use, in this order                                | the model's order   |
| `--verbose`                  | Say more about what happens                                  |                     |

Dates start with the year: `2023031512`, `2023-03-15`, `2023-03-15T12:00` or `"2023-03-15 12:00"`. Times are UTC.

`herbie list` shows all models. `herbie list gefs` shows the options of one model, which you can use like any other option:

```bash
herbie download -m gefs -d 2023-03-15 -f 12 --member 5 --subset ":TMP:2 m"
herbie inventory -m rrfs --latest --product 2dfld --domain ak
```

GEPS and REPS of Canada are not in Herbie v2 yet, so the command does not have them. Use the v1 Python API for these.

### Ranges of lead times and dates

`-f` and `-d` take lists. For a range, let your shell write the list:

`````{tab-set}

````{tab-item} Bash
```bash
# Every hour from 0 to 6, and every third hour from 0 to 18
herbie data -m hrrr -d 2026-12-20 -f {0..6}
herbie data -m hrrr -d 2026-12-20 -f {0..18..3}

# Four days, and four runs of one day
herbie data -m hrrr -d 2026-12-{20..23} -f 1
herbie data -m hrrr -d 2026-12-20T{00..18..6}:00 -f 1

# Days in two months
herbie data -m hrrr -d 2026-11-{29..30} 2026-12-{01..02} -f 1
```

These also work in Zsh. The Bash that comes with macOS is too old for steps such as `{0..18..3}`; use `$(seq 0 3 18)` there.
````

````{tab-item} PowerShell
```powershell
# Every hour from 0 to 6, and every third hour from 0 to 18
herbie data -m hrrr -d 2026-12-20 -f (0..6)
herbie data -m hrrr -d 2026-12-20 -f (0..6 | % { $_ * 3 })

# Four days, and four runs of one day
herbie data -m hrrr -d (20..23 | % { "2026-12-$_" }) -f 1
herbie data -m hrrr -d (0..3 | % { "2026-12-20T{0:00}:00" -f ($_ * 6) }) -f 1

# Days in two months
$days = 0..3 | % { (Get-Date 2026-11-29).AddDays($_).ToString("yyyy-MM-dd") }
herbie data -m hrrr -d $days -f 1
```
````

`````

With several dates and lead times, you get every combination.

## Choosing fields

`inventory`, `download` and `plot` accept two kinds of filters. A field must match all of them.

- `--subset SEARCH` is a regular expression, such as `":TMP:2 m"`, `":[UV]GRD:10 m"` or `":500 mb:"`. NOAA names also work for ECMWF files and the other way around; a notice shows the translation.
- `--where COLUMN=VALUE` compares a column of the inventory, such as `variable=TMP,RH` or `level="2 m above ground"`.

```bash
herbie inventory -m ifs -d 2026-12-20 --subset ":TMP:2 m above ground"
herbie inventory -m hrrr -d 2023-03-15 --where variable=TMP,RH level="2 m above ground"
```

## Downloading

Files are saved in `~/herbie-data`, in the same folders that the Herbie v2 Python API uses. Choose another folder with `-o FOLDER` (or `--save_dir FOLDER`), or for good in `herbie.toml`. `--overwrite` downloads again what is already there.

```{note}
The command of Herbie 2026.11.0 and earlier was a preview, and this one replaces it. Files that it downloaded stay where they are, but are not found by the new command.
```

Join several files into one GRIB file, or make one file for each value of a column:

```bash
herbie download -m hrrr -d 2023-03-15 -f 0 1 2 3 --subset ":TMP:2 m" --combine temperature.grib2
herbie download -m hrrr -d 2023-03-15 -f 0 1 2 3 --subset ":(TMP|RH):2 m" --partition-by variable
```

Use both to choose the names. This makes `temperature__step-0.grib2`, `temperature__step-1.grib2` and so on:

```bash
herbie download -m hrrr -d 2023-03-15 -f 0 1 2 3 --subset ":TMP:2 m" --combine temperature.grib2 --partition-by step
```

Both stop with an error if one of the requested files is missing, so a combined file is always complete. `--combine` does not replace a file that already exists, unless you add `--overwrite`.

For [models with NetCDF files](../v2/netcdf.md), `--sel` gets only a part of each file:

```bash
herbie download -m era5 -d "2025-01-05 04:00" --product pl --subset ":t:" --sel level=500
herbie download -m ukv -d 2026-12-28 -f 6 --subset wind_speed_at_10m --sel latitude=50:52 longitude=-2:1
```

## Plotting

`plot` draws a map for each field, like [`H.plot()` in Python](../v2/plots.ipynb), and prints the path of each image. It needs some more packages: `pip install 'herbie-data[v2,plot]'`.

```bash
# With the names of cities, in °F, for a part of the map: west, east, south, north
herbie plot -m hrrr --latest -f 6 --subset ":(TMP:2 m above|MSLMA)" --places --units F --extent -115 -105 36 43

# Add heights and wind barbs from the same file, and choose the name of the image
herbie plot -m gfs --latest -f 24 --subset ":TMP:500 mb" --contours --barbs -o map.png

# One image for each hour
herbie plot -m hrrr -d 2026-12-20T12:00 -f {0..18} --subset ":REFC:" --theme dark -o radar
```

| Option | Meaning |
| --- | --- |
| `-o`, `--output` | Folder for the images, or the file for one map, such as `map.png` or `map.pdf`. Default: the folder `plots` next to the data |
| `--show` | Also open a window with the maps |
| `--extent` | West, east, south and north in degrees, or a name such as `CONUS` |
| `--contours`, `--barbs` | Add contours or wind barbs that suit the field, or those of a search, such as `--contours ":HGT:500 mb"` |
| `--highs-lows`, `--places`, `--counties` | Add the highs and lows, cities (`--places 1` for few, up to 5), or counties of the United States |
| `--units` | Units to show, such as `F mph in` |
| `--theme`, `--cmap`, `--vmin`, `--vmax`, `--title`, `--dpi` | Other colors, words and size |
| `--separate` | A map of every field. Otherwise, sea level pressure, heights and wind barbs are added to the maps that they belong to |

What you leave out is as in the [section `[plot]` of `herbie.toml`](../v2/configuration.md#settings-for-plots).

## Use in scripts

Results go to stdout; progress, notices and errors go to stderr. `download` and `plot` print the path of each file they saved.

```bash
FILE=$(herbie download -m hrrr --latest --subset ":TMP:2 m")
herbie sources -m gfs -d 2023-03-15 | jq -r .aws
```

| Exit code | Meaning                                                    |
| --------- | ---------------------------------------------------------- |
| 0         | Everything worked                                          |
| 1         | At least one file was not found or could not be downloaded |
| 2         | The command has a mistake, such as an unknown option       |
