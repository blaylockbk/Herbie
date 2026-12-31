# Developing the extension

The rules for building, testing, versions and the README are in [AGENTS.md](AGENTS.md).

| File               | Purpose                                                                  |
| ------------------ | ------------------------------------------------------------------------ |
| `src/`             | The extension: side bar, page, downloads                                 |
| `src/apps.ts`      | The list of apps, and what they share                                    |
| `src/indexes.ts`   | Shows index files as text in the editor, and as a table                  |
| `src/places.ts`    | The places that the user has saved                                       |
| `src/store.ts`     | What is kept between sessions; everything is saved through it            |
| `src/page.ts`      | The HTML of the pages: their scripts and the content security policy     |
| `media/sidebar.js` | The list of apps                                                         |
| `media/main.js`    | The page of every app, its banner, and the grid                          |
| `media/picklist.js` | A list to search, choose and pin, and a button that opens it            |
| `media/variables.js` | Variables and specialized plots in such lists, and their pins          |
| `media/section.js` | The page of cross-sections                                               |
| `media/heat.js`    | Gridded Point Forecast: a table with a row for each model                |
| `media/models.js`  | The list and the menu of models, with a search box and pins              |
| `media/cities.js`  | The search box for places                                                |
| `media/places.js`  | The saved places: the panel on the right, and the list beside the search box |
| `media/preview.js` | The preview of a variable: controls, figure, contours                    |
| `media/save.js`    | The box that saves an image, or its movie as files, a GIF or an MP4      |
| `media/data.js`    | The box that downloads the data of an image or a movie                   |
| `media/panels.js`  | Up to four previews side by side: tabs, views that move together, time   |
| `media/compare.js` | Compare Models: the other models, which follow the first one             |
| `media/ensemble.js` | The ensemble apps: which members are shown, and their lines and range    |
| `media/map.js`     | The interactive map                                                      |
| `media/table.js`   | A table to search and sort, for fires, storms and indexes                |
| `media/index.js`   | The page with the table of an index                                      |
| `media/storms.js`  | The storms, their days and their tracks                                  |
| `python/server.py` | Answers questions about Herbie; started once with `uvx` and kept running |
| `python/script.py` | Writes the Python code that makes the same image as a map                |
| `python/movie.py`  | Writes GIF and MP4 files                                                 |
| `python/gather.py` | The code and the commands that download the data of an image             |
| `python/script_points.py` | The same for time series, ensembles and skew-T diagrams               |
| `python/metadata.py` | The first lines of these scripts, from which `uv run` installs packages  |
| `python/sun.py`    | Where it is day and night, for figures; `media/map.js` does it for maps  |
| `python/wildfires.py` | Wildfires of each year, and their outlines at a time                  |
| `python/storms.py` | Best tracks of hurricanes; downloads one year of a large CSV file        |
| `python/cities.py` | Names of cities from GeoNames, for the search box and the maps           |
| `python/maps.py`   | Projections, wind, colors, contours and figures                          |
| `python/points.py` | Values at points straight from GRIB messages, time series and skew-T       |
| `python/netcdf.py` | Makes a field of each level of a NetCDF file, for ERA5 and the Met Office |
| `python/compare.py` | The same variable and time in the file of another model                 |
| `python/ensemble.py` | Which files have the members of an ensemble; their mean and spread      |
| `python/section.py` | Cross-sections: the line, what is derived, and the figure               |
| `python/badge.py`  | The sign "Made by Herbie" on figures                                     |
| `python/special.py` | Recipes of the specialized plots: inputs, formulas, thresholds and colors |
| `test/test_*.py`   | Tests of the Python helper                                               |
| `test/pages.test.mjs` | Opens every app in a browser, with small made-up answers of Herbie     |
| `test/suite.ts`    | Tests in a real VS Code, with real data                                  |

Downloads use the `herbie` command. Everything else uses `python/server.py`, because
starting Python again for every click would be slow. All apps share it. It uses some private modules of
`herbie.v2` (`_http`, `_contents`, `_config`), so run its tests after changing those.

Without Node.js installed, put `uvx --from nodejs-wheel` before each `npm` command.

```bash
npm install
npm run package:local   # herbie-data-<version>.vsix, for this computer only
HERBIE_VERSION=2026.12.0 npm run package   # herbie-data-<version>.vsix, which uses PyPI
npm run test:pages      # opens every app in Chrome or Edge, without the network
npm test                # opens a separate VS Code window and uses real data
uvx --with-editable "..[vscode]" --with pytest --with "numpy<2.6" pytest -c test/pytest.ini test
```

**Only `package:local` works until a Herbie release with the `[vscode]` extra is on PyPI.**
It has the path of a local Herbie repository built in: the one in the variable
`HERBIE_LOCAL`, or else the one around this folder. Changes in that repository are used
after **Herbie: Restart**.

GRIB files can store their points in 16 orders. `maps.py` puts every field in one order
from the scan flags of the file, because cfgrib and ecCodes get some of them wrong.
`test/test_maps.py` checks all 16 for each kind of grid.

NetCDF files have a whole variable, and not a message for each level. `netcdf.py` hides that
from the rest: a field has `column` "filename" and a `value` such as `t.nc#500`, or `speed.nc+direction.nc#500` for the
parts of a wind that is given by its speed and direction. A new model with NetCDF files in Herbie needs `LEVELS`, its names in
`netcdf.py` and in the tables of `compare.py`, `special.py` and `section.py`, and a line in `src/uvx.ts`.

The README loads its pictures from the `main` branch on GitHub, so they are missing in VS
Code and on the Marketplace until they are pushed there.

To install the result, run **Extensions: Install from VSIX…** in VS Code.

## Publishing

GitHub Actions publishes the extension together with a release of Herbie, on the
[VS Code Marketplace](https://marketplace.visualstudio.com/vscode) and on
[Open VSX](https://open-vsx.org), which Cursor, VSCodium and other editors use:

1. A tag such as `2026.12.0` starts `release_to_pypi.yml` and `publish_vscode.yml`.
2. `publish_vscode.yml` asks both sites whether they have the version in `package.json`. If
   both do, the workflow ends there, and nothing is published.
3. It waits up to an hour until PyPI has that Herbie, and tests the extension with it in VS
   Code.
4. It makes the VSIX, keeps it with the run on GitHub, and publishes it on each site that does
   not have the version yet. These are two jobs: if one fails, the other still publishes.

The extension uses the newest Herbie of PyPI that is not older than that tag. So people get
later releases of Herbie without a new extension, and **a release of Herbie can break
extensions that people already have**. `python/server.py` uses private modules of `herbie.v2`,
so look at the result of `tests-vscode.yml` before every release. It runs for each change of
`herbie.v2` or the extension.

### Set up the VS Code Marketplace

1. **Marketplace:** sign in at <https://marketplace.visualstudio.com/manage/publishers/brian-blaylock>,
   open **Trusted Publishing** and then **Create**:

   | Field            | Value                |
   | ---------------- | -------------------- |
   | Policy name      | any, such as `Herbie` |
   | Repository owner | `blaylockbk`         |
   | Repository       | `Herbie`             |
   | Workflow         | `publish_vscode.yml` |
   | Environment      | `vscode-marketplace` |

2. **GitHub:** under Settings → Environments, make `vscode-marketplace`. Add yourself as a
   required reviewer to approve each publication, and allow only tags `20*` and the branch
   `main`.

There is no password or token to store. Personal access tokens for all organizations, which
older guides use, end on January 27, 2027.

### Set up Open VSX

1. **Account:** make one at <https://accounts.eclipse.org/user/register>, with your GitHub user
   name in it. Sign in at <https://open-vsx.org> with GitHub, open **Settings → Profile**,
   click **Log in with Eclipse**, and read and accept the Publisher Agreement.
2. **Token:** make one under **Settings → Access Tokens**. Only the first version needs it.
3. **Namespace:** it has to be the `publisher` in `package.json`. Make it with the token:

   ```bash
   npx ovsx create-namespace brian-blaylock -p <token>
   ```

4. **GitHub:** under Settings → Environments, make `open-vsx`, with the same reviewer and rules
   as `vscode-marketplace`. Add the token to it as the secret `OVSX_PAT`.
5. **Ownership:** claim the namespace with
   [an issue](https://github.com/EclipseFdn/open-vsx.org/issues/new/choose). Until then, Open
   VSX shows the extension as unverified, and Trusted Publishing is not possible.

### The first time

The documentation of the Marketplace does not say whether Trusted Publishing can make an
extension that does not exist yet. If the job **Publish on the Marketplace** fails for 0.1.0,
download the VSIX from the page of that run and upload it on the page above, with **New
extension** → **Visual Studio Code**. Later versions then go by themselves.

Open VSX accepts [Trusted Publishing](https://github.com/eclipse-openvsx/openvsx/wiki/Trusted-Publishing)
only for an extension that it already has, so the first version uses the token. When it is
published and you own the namespace:

1. On Open VSX, open **Settings → Trusted Publishers** and add GitHub Actions with the owner
   `blaylockbk`, the repository `Herbie`, the workflow `publish_vscode.yml` and the environment
   `open-vsx`.
2. Delete the secret `OVSX_PAT` on GitHub, and the token on Open VSX. The workflow uses Trusted
   Publishing when there is no secret.

### If something fails

- **Try without publishing:** Actions → Publish VS Code extension → Run workflow, with a
  Herbie version of PyPI, and leave *Publish* off. It tests and makes the VSIX.
- **Publish again** after a failure: the same, with *Publish* on. It only publishes where the
  version is missing.
- A version that is published can never be replaced. Fix it, raise the version, and run the
  workflow from `main`.
- New versions can take some minutes to show up, because the sites check them.

## Why points are slow: a case for Zarr

A GRIB message holds one variable at one level for the whole grid, and it can only be
downloaded and unpacked as a whole. That suits maps, but not points:

- A skew-T of the HRRR with a level every 50 hPa needs about 84 fields and 60 MB, to use one
  number of each. All levels need more than twice as much.
- A time series of three variables from 40 HRRR files took about 45 seconds on a connection
  of about 6 MB/s. Nearly all of that was the download; finding the points took almost none.

- A cross-section of the HRRR up to 200 hPa with a level every 50 hPa needs 57 fields and 35 MB, and
  took about 8 seconds.

So these views show the need for datasets in Zarr or a similar format. They store the grid in
small chunks, so a sounding or a time series only has to read the chunks around its point. If
a model has such a dataset, `read_profile` and `at_points` in `python/server.py` are the
places to use it.
