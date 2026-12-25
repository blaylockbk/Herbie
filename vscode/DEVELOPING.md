# Developing the extension

The rules for building, testing, versions and the README are in [AGENTS.md](AGENTS.md).

| File               | Purpose                                                                  |
| ------------------ | ------------------------------------------------------------------------ |
| `src/`             | The extension: side bar, page, downloads                                 |
| `src/apps.ts`      | The list of apps, and what they share                                    |
| `src/places.ts`    | The places that the user has saved                                       |
| `media/sidebar.js` | The lists of apps and models with their search box                       |
| `media/main.js`    | The page of every app, and the grid                                      |
| `media/preview.js` | The preview of a variable: controls, figure, contours                    |
| `media/map.js`     | The interactive map                                                      |
| `media/storms.js`  | The storms, their days and their tracks                                  |
| `python/server.py` | Answers questions about Herbie; started once with `uvx` and kept running |
| `python/storms.py` | Best tracks of hurricanes; downloads one year of a large CSV file        |
| `python/maps.py`   | Projections, wind, colors, contours and figures                          |
| `python/points.py` | Values at points straight from GRIB messages, time series and skew-T       |
| `python/badge.py`  | The sign "Made by Herbie" on figures                                     |
| `python/special.py` | Recipes of the specialized plots: inputs, formulas, thresholds and colors |

Downloads use the `herbie` command. Everything else uses `python/server.py`, because
starting Python again for every click would be slow. All apps share it. It uses some private modules of
`herbie.v2` (`_http`, `_contents`, `_config`), so run its tests after changing those.

Without Node.js installed, put `uvx --from nodejs-wheel` before each `npm` command.

```bash
npm install
npm run package:local   # herbie-data-<version>-local.vsix, for this computer only
HERBIE_VERSION=2026.12.0 npm run package   # herbie-data-<version>.vsix, which uses PyPI
npm test                # opens a separate VS Code window and uses real data
uvx --from "..[v2]" --refresh-package herbie-data --with pytest --with matplotlib \
  --with cartopy --with cmcrameri --with cmocean --with cmweather --with metpy pytest -c test/pytest.ini test
```

**Only `package:local` works until a Herbie release with the `[v2]` extra is on PyPI.**
It has the path of a local Herbie repository built in: the one in the variable
`HERBIE_LOCAL`, or else the one around this folder. Changes in that repository are used
after **Herbie: Restart**.

GRIB files can store their points in 16 orders. `maps.py` puts every field in one order
from the scan flags of the file, because cfgrib and ecCodes get some of them wrong.
`test/test_maps.py` checks all 16 for each kind of grid.

The README loads its pictures from the `main` branch on GitHub, so they are missing in VS
Code and on the Marketplace until they are pushed there.

To install the result, run **Extensions: Install from VSIX…** in VS Code.

## Publishing

The extension is published by GitHub Actions together with a release of Herbie:

1. A tag such as `2026.12.0` starts `release_to_pypi.yml` and `publish_vscode.yml`.
2. `publish_vscode.yml` asks the Marketplace for its versions. If it has the one in
   `package.json`, the workflow ends there, and nothing is published.
3. It waits up to an hour until PyPI has that Herbie, and tests the extension with it in VS
   Code.
4. It makes the VSIX, keeps it with the run on GitHub, and publishes it.

The extension uses the newest Herbie of PyPI that is not older than that tag. So people get
later releases of Herbie without a new extension, and **a release of Herbie can break
extensions that people already have**. `python/server.py` uses private modules of `herbie.v2`,
so look at the result of `tests-vscode.yml` before every release. It runs for each change of
`herbie.v2` or the extension.

### Set it up once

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

### The first time

The documentation of the Marketplace does not say whether Trusted Publishing can make an
extension that does not exist yet. If the job **Publish on the Marketplace** fails for 0.1.0,
download the VSIX from the page of that run and upload it on the page above, with **New
extension** → **Visual Studio Code**. Later versions then go by themselves.

### If something fails

- **Try without publishing:** Actions → Publish VS Code extension → Run workflow, with a
  Herbie version of PyPI, and leave *Publish* off. It tests and makes the VSIX.
- **Publish again** after a failure: the same, with *Publish* on.
- A version that is published can never be replaced. Fix it, raise the version, and run the
  workflow from `main`.
- New versions can take some minutes to show up, because the Marketplace checks them.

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
