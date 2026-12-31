# Instructions for contributors and coding agents

These are the rules for work in `vscode/`, the **Herbie Data** extension for VS Code. The
purpose of each file and the background are in [DEVELOPING.md](DEVELOPING.md); read that
first. Run all commands below in this folder.

## Build

Without Node.js, put `uvx --from nodejs-wheel` before each `npm` command.

```bash
npm install             # once
npm run check           # types only, quick
npm run package:local   # herbie-data-<version>.vsix, for this computer only
HERBIE_VERSION=2026.12.0 npm run package   # herbie-data-<version>.vsix, the one to publish
```

- **`package:local`** has the path of the Herbie repository on this computer built in. Never
  publish or share that file; its name is the same as that of the one to publish. Use it for all
  testing until a Herbie release with the `[vscode]` extra is on PyPI; the file of `package` does not
  work before that.
- **`package`** makes an extension that uses the newest Herbie of PyPI, but none older than
  `HERBIE_VERSION`. GitHub Actions does this for a release, so you rarely need it.
- Install a VSIX with **Extensions: Install from VSIX…**. After changes in `python/` or
  `media/`, build and install it again. After changes in Herbie itself, **Herbie: Restart**
  is enough for a local build.
- Do not commit `dist/`, `dist-test/`, `media/logo/` or `*.vsix`. The build makes them, and
  the logos are copied from `docs/_static/logo_v2`.
- `npm test` and the `package` commands all write to `dist/`, so run them one after the other.

## Test

All of these must pass before a commit:

```bash
uvx ruff check python test
uvx ruff format --check python test
uvx --with-editable "..[vscode]" --with pytest --with "numpy<2.6" \
  pytest -c test/pytest.ini test
npm run test:pages      # opens every app in Chrome or Edge, without the network
npm test                # opens a separate VS Code window and uses real data
```

- `--with-editable` matters: with `--from`, uvx may use an old build of the repository, and the results mean nothing.
- The Python tests and those of the pages do not use the network. Keep it that way.
- `test/pages.test.mjs` only shows that every app opens and that a map is drawn, with small made-up answers.
  A new app needs a line in `READY` there, and a method that a page asks for when it opens needs one in `ANSWERS`.
  Keep it small, and do not add recorded data to the repository.
- Look at the page too, in a light and a dark theme. Tests do not see text that overlaps, or colors that are wrong.
- Try new maps with a regional model (HRRR), a global one (GFS) and one of ECMWF (IFS). They
  differ in grids, names of variables, units, and how they count precipitation.

## Version

The version is in `package.json` and `package-lock.json`. Change both with:

```bash
npm version <new version> --no-git-tag-version
```

**The extension is published with a release of Herbie, and only if this version is new.** So
raising the version is how to say "publish it with the next release". Without that, a release
of Herbie leaves the extension alone; people get the new Herbie anyway.

**Raise it once for each release, not for each commit or pull request.** The Marketplace
and Open VSX take each version only once, so a version that has been published can never be used again.

| Change                                                                          | Example       |
| ------------------------------------------------------------------------------- | ------------- |
| Fixes, new wording, better colors, updated dependencies                         | 0.1.0 → 0.1.1 |
| New features, or anything that people must adapt to, such as a renamed setting  | 0.1.1 → 0.2.0 |
| The first stable version; after that, only changes that people must adapt to    | 0.9.0 → 1.0.0 |

- The ID of the extension is `brian-blaylock.herbie-data`. Never change `publisher` or `name`
  in `package.json`; that would make another extension.
- Only use three numbers. The Marketplace does not accept versions such as `0.2.0-beta`.
- Version 0.1.0 is not published yet. Until it is, keep that number and add to its section
  in `CHANGELOG.md`.
- Every change that users can notice gets a line in `CHANGELOG.md`, in the section of the
  next version. Write what they can do now, not how the code does it.
- The version of the extension is independent of the version of Herbie. Do not make git tags
  for it: tags are versions of Herbie, and `npm version` and `vsce publish` with a number make
  some.
- If the extension needs something new in Herbie, both have to be in the same release.

### Release

1. Raise the version, and check that `CHANGELOG.md` has a section for it.
2. Run all tests, install the local VSIX and try it.
3. Merge into `main` and push, **including new pictures**. The README on the Marketplace
   loads them from there.
4. Push the tag of the Herbie release. `publish_vscode.yml` then waits for PyPI, tests the
   extension with the released Herbie, and publishes it on the VS Code Marketplace and Open VSX.

Only a maintainer makes a release, or an agent whom a maintainer has asked to. The setup and
what to do when it fails are in [DEVELOPING.md](DEVELOPING.md#publishing).

## README

`README.md` is the page on the Marketplace, so write it for users. Notes for developers
belong in `DEVELOPING.md`.

- **Pictures need the full address on GitHub**, or they do not show on the Marketplace and
  in VS Code:

  ```markdown
  ![What it shows](https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode/images/browse.png)
  ```

  Use `raw.githubusercontent.com`, not `github.com/…/blob/…`, which is a web page and not a
  picture. `npm run package` stops if a picture has a relative path.
- Links to other files need full addresses too. Links to a heading, such as
  `#requirements`, are fine.
- Do not use SVG pictures; the Marketplace refuses them. Use PNG, or JPG for maps.
- Keep the file names of pictures that are published. Older versions still load them.
- Take new screenshots when the page looks different. They must not show a user name, a home
  folder or other private things. Describe each picture in its alternative text.
- Update the README in the same change as the feature.

## Rules for the code

### Security

- The pages are webviews with a strict content security policy. Do not add inline scripts,
  inline event handlers, `eval`, or anything from a CDN. Make elements with `el()`, which
  never reads text as HTML; do not use `innerHTML`.
- A page can only ask for the methods in `METHODS` in `src/protocol.ts`. A new method needs a
  line there and in the table in `main()` of `python/server.py`.
- All apps use the same page. `src/page.ts` puts the name of the app in `data-app`, and
  `state.view` has it in the scripts. A new app needs a line in `src/apps.ts`, its command in
  `package.json`, a picture in `media/sidebar.js`, and its part in `media/main.js`. Name it in the walkthrough too.
- The walkthrough is in `package.json`. Its pictures in `media/walkthrough` are in the VSIX, so keep
  them small (WebP, at most 1200 pixels wide).
- An app must not stop the work of another one, or change its choices. They only share the
  model, the date and the points.
- The banner of every app has one button with the model, its options and the files that are used. Its panel has all choices
  about data: on the left what belongs to the model (`modelList` and `optionRow`), and on the right its files, with the legend below the grid. Do not put them elsewhere. An app that
  does not choose its file in the grid tells the banner with `useRuns`, `useOne` or `useFiles`.
- The grid is on top of the page, and opens by itself only if a file must be chosen first. It stays
  open after a click, because more clicks on a box choose more files. The field `fold` in the
  banner opens and closes it. It is the only thing there in the color of a main button.
- A model with one lead time has a row for each day (`drawTimes`), so do not find a run by its row: use `state.rows`.
- The grid is ready when each run has a first answer. Slow providers are still asked after that, and a silent one rests (`Files.silent`).
- The names of radar scans have seconds, so `scans` in `python/server.py` lists them instead of building addresses.
- In the grid, a color says what a box is used for, and the outline only means "closest to now".
- Every app chooses variables and specialized plots with `fieldMenu`, in one list. One click is enough: do not add
  a second list or a button to confirm it. What is about one item, such as its download, is in its right-click menu.
- Every map has the same controls in the same order: a `toolbar` that begins with `layerMenu` and
  `colorMenu` of `media/preview.js`, the title, the map, the movie, and the colors. Put something
  new for maps into these, not into one app. What only one app has goes last in its menu.
- The interactive map is the only source of a figure. `pictured` in `media/preview.js` tells Python its area,
  colors and layers, for **Python Figure**, **Save Figure…** and **View Python** alike. Do not give a figure
  choices of its own, except for the part that the user has cut out (`look.area`).
- Every image is registered with `imageMenu`, with what Python needs for it and the files of its movie. **Download Data…** uses the
  same (`media/data.js`), and so does **Save Figure…** (`media/save.js`), which also needs the method that draws the image, and its name. A new layer that comes from a GRIB file must also be in `map_parts` in `python/server.py`.
- The controls above the grid are those of `fillGridControls` in every app. Where the app finds its files itself, they only change what the grid shows.
- A movie tells `moviePlayer` which files are loaded (`isReady`) and which are on their way (`isLoading`). With `ahead`, it loads
  them without waiting for the button. Loaded maps are in `frames` in `media/preview.js`, for all panels and files; `scope` must have
  everything that changes what is on them, besides the time. Those that do not fit into the memory are kept as a `Blob`
  (`shelve`), up to `herbie.movieMemory`; new large data of a map must be put there too, and counted in `size`.
  Files that the user has hidden (`isHidden`) stay in `frames()` of the player, but movies, downloads and saved movies leave them out.
- Each panel is one call of `showPreview` with its own `look`. Only the first panel has the movie and
  the arrows and tells the page about its file (`leads`); the others follow it. Use `panel.look`
  in a preview, not the global `look`, which has the units and the open tab for all of them.
- In Compare Models, the panels of the other models (`panel.rival`) share the `look` of the first one and
  have no controls. They are drawn on its projection (`onto` in a request), so they wait for its map.
  Their times are those of the first model, and `panel.guide` finds their own files. What the user
  changes for the first one must also reach them, with `alsoRivals`.
- In Gridded Point Forecast, the files of the first model make the columns, and `heat` in `python/server.py` finds the others with
  `match`, as in Compare Models. Its colors are those of `maps.prepare`, so do not choose others there.
- For a difference between models, a request has the file of the first one in `minus`. `maps.difference` reads
  the other one at the cells of the first one, so do not subtract what `onto` returns.
- In the ensemble apps, a request has `member`: a number, `mean` or `spread`. Only `member_file` and
  `member_inventory` in `python/server.py` know which file and field that is, and names of fields have no member
  (`without_member`). The panels of the members also use `panel.rival`; `hasRivals` is true for both apps.
- A new ensemble needs nothing if Herbie has its option `member` with numbers. Else add it to
  `python/ensemble.py`. A spread has no offset, and there is no mean of categories.
- A variable that models name differently needs a line in `SAME` or `ONLY` in `python/compare.py`. Say in
  the note when two forecasts are not for the same hours.
- Lists of variables use `fieldMenu` or `pickList` with `fieldItems`, so that the pins of the user are at
  the top. The names of pins are saved, so do not change how `media/variables.js` makes them.
  A pin is always a `pinButton`.
  Every search for a place is a `placeChooser`, and saved places are renamed and removed only in the Places panel (`media/places.js`),
  which is in the apps of `hasPlaces`. **Pick a Point** on a map can save one too.
- A click in the grid never scrolls the page, as the next click may be on another box.
- A recipe in `python/special.py` that compares neighbors needs `spatial=True`; it gets `a["grid"]` with
  the distances on the earth, and is only offered for maps. Never use the size of a cell in the
  projection as a distance.
- What is kept between sessions is saved through the `Store` (`src/store.ts`), never directly in `globalState`:
  VS Code can undo one of two values that are saved at the same time.
- A new script needs its place in `SCRIPTS` in `src/page.ts`. They are loaded in
  order and share their names.
- Settings that choose what is run (`herbie.path`, `herbie.uvxPath`) keep the scope
  `machine`, so that a folder that someone opens cannot change them.

### Python helper

- It talks to the extension in lines of JSON. Send messages only with `send`.
- The page never says what to run in the terminal: it names a command that `commandOf` in `src/panel.ts` has made, and `shellLine` quotes
  its words for the shell of the user.
- A new dependency goes into the group `vscode` of `../pyproject.toml` and `needed` in `python/server.py`. If the extension is
  published before a Herbie release has it, put it into `PACKAGES` in `src/uvx.ts` too. Each makes the first start slower, so avoid them, and import
  large ones only where they are needed. The `herbie` command that users copy or run in the terminal only gets `[v2]`.
- NumPy stays below 2.6 for now, as Windows blocks 2.6.0 on some computers. The limit is `LIMITS` in `src/uvx.ts`
  and `python/metadata.py`, and in the test commands. Remove it when a later release works.
- Several products of one model can be used together, such as "prs+sfc" (`python/products.py`). A field of such a request has its own
  `product`. Before you open a file for a field, get the request for that file with `products.home`. Only add products to `JOINS` that have the
  same grid and the same times in real files. Never join different models.
- Use Polars, not pandas, and the v2 interface of Herbie (`herbie.v2`).
- Requests run in several threads. ecCodes, Cartopy and Matplotlib need the `_drawing` lock.
- Do not load many whole grids at once. Read points with `points.Picker`.

- `python/movie.py` draws a movie with the same functions as a figure. All images of a GIF share one palette, in which the few pixels of a
  color bar count as much as the map; without that, the bar gets wrong colors. ffmpeg comes with `uv` from `imageio-ffmpeg`, only when someone saves an MP4, so
  it is not in the group `vscode`.

### Data

- Do not trust the order of points, the units or the names in GRIB files. Use the functions
  in `maps.py` for the scan order, the units and the direction of the wind.
- A map begins with the forecast. What it can show instead, such as the analysis, is in the list `SHOWN`
  in `media/preview.js`, and Python gets it as `show`. The title must say which other run is used, and
  without one the map is empty, not the forecast.
- A new kind of contours that changes with time also belongs in `FAINT`, in `media/preview.js` and in
  `python/server.py`, so that a difference has those of the other run too.
- Changes and differences have no offset: 10 °C is a difference of 18 °F, not of 50 °F.
- Do not compare totals that count from the start of different runs.
- `least` in `cities.py` and `leastPeople` in `media/map.js` must agree too, and so must `sun.py` and
  `sunAt` with its constants in `media/map.js`.
- `coloring` in `media/preview.js` and `normalize` in `maps.py` must give the same colors,
  and `sameField` in `media/main.js` must agree with `same_field` in `server.py`. Change
  them together.
- Say in the page when a value is estimated or a threshold is only one of several. Never
  present a plot as an official warning.

### Look and words

- The extension is called **Herbie Data**. Use the logos of `docs/_static/logo_v2`, not the
  older ones.
- `script.py` writes Python code for the same image as `figure` in `maps.py`, and `script_points.py` for
  those of `points.py`. A new layer needs a place in both,
  or in `missing` there, so that the code says what it leaves out. The code must only use Herbie and public
  packages. It gets copies of the functions of `maps.py`, `points.py` and `special.py` that it needs, so these should
  not need much themselves. Run the code for a few models and compare the images after a change.
- Every Python script that the extension writes begins with `metadata.inline()`, so that `uv run` alone runs it.
  A new package must be in the list in `Script.whole`.
- Every figure has the sign "MADE BY" Herbie from `badge.py`, which uses `herbie.v2.logo`.
- Use the color variables of VS Code (`--vscode-…`) for the page, so that it fits every theme.
- Everything must work with the keyboard and have a label for screen readers.
- Write short, plain sentences, and say in an error what the user can do.

## Git

- Work on a branch, not on `main`.
- Agents commit, push, open pull requests and publish only when a person has asked for it.
- Do not commit downloaded GRIB files, personal paths, tokens or addresses.
