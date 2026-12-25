# Developing the extension

| File               | Purpose                                                                  |
| ------------------ | ------------------------------------------------------------------------ |
| `src/`             | The extension: side bar, page, downloads                                 |
| `media/sidebar.js` | The list of models with its search box                                    |
| `media/main.js`    | The page with the grid                                                   |
| `media/preview.js` | The preview of a variable: controls, figure, contours                    |
| `media/map.js`     | The interactive map                                                      |
| `python/server.py` | Answers questions about Herbie; started once with `uvx` and kept running |
| `python/maps.py`   | Projections, wind, colors, contours and figures                          |
| `python/points.py` | Values at points straight from GRIB messages, time series and skew-T       |
| `python/badge.py`  | The sign "Made by Herbie" on figures                                     |
| `python/special.py` | Recipes of the specialized plots: inputs, formulas, thresholds and colors |

Downloads use the `herbie` command. Everything else uses `python/server.py`, because
starting Python again for every click would be slow. It uses some private modules of
`herbie.v2` (`_http`, `_contents`, `_config`), so run its tests after changing those.

Without Node.js installed, put `uvx --from nodejs-wheel` before each `npm` command.

```bash
npm install
npm run package:local   # herbie-data-<version>-local.vsix, for this computer only
npm run package         # herbie-data-<version>.vsix, which uses herbie-data[v2] from PyPI
npm test                # opens a separate VS Code window and uses real data
uvx --from "..[v2]" --with pytest --with matplotlib \
  --with cartopy --with cmcrameri --with cmocean --with cmweather pytest -c test/pytest.ini test
```

**Only `package:local` works until a Herbie release with the `[v2]` extra is on PyPI.**
It has the path of a local Herbie repository built in: the one in the variable
`HERBIE_LOCAL`, or else the one around this folder. Changes in that repository are used
after **Herbie: Restart**.

GRIB files can store their points in 16 orders. `maps.py` puts every field in one order
from the scan flags of the file, because cfgrib and ecCodes get some of them wrong.
`test/test_maps.py` checks all 16 for each kind of grid.

The version of the extension is the one in `package.json`; it is also in the name of the
VSIX file. Add the changes to `CHANGELOG.md` when you raise it.

In VS Code, the README shows the pictures in `images/` from the `main` branch on GitHub, so
they are missing there until they are pushed. VS Code does not show those in a VSIX.

To install the result, run **Extensions: Install from VSIX…** in VS Code.

## Why points are slow: a case for Zarr

A GRIB message holds one variable at one level for the whole grid, and it can only be
downloaded and unpacked as a whole. That suits maps, but not points:

- A skew-T of the HRRR with a level every 50 hPa needs about 84 fields and 60 MB, to use one
  number of each. All levels need more than twice as much.
- A time series of three variables from 40 HRRR files took about 45 seconds on a connection
  of about 6 MB/s. Nearly all of that was the download; finding the points took almost none.

So these views show the need for datasets in Zarr or a similar format. They store the grid in
small chunks, so a sounding or a time series only has to read the chunks around its point. If
a model has such a dataset, `read_profile` and `at_points` in `python/server.py` are the
places to use it.
