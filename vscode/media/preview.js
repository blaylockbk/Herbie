// @ts-check
/* global HerbieMap, WIDE, bytes, ask, el, labeled, vscode, keepLayers, moviePlayer, utc, state, pad, addPoint, openApp */
/* global isStorms, trackLegend, placeTrack, trackBox, stormAt, describeStorm, validTime */
/* global dataButton, saveButton */
/* global hasRivals, isStamps, rivals, alsoRivals, sameScale, leader, ontoFirst, sharedLimits, differenceButton */
/* global optionsOf, fieldKey, select, isTimes */
/* global panels, leads, follow, prepareFollowers, followersHave, followersLoad, arrange, moveOthers, pointOthers, joinOthers, syncButton, setArea, changeUnitsOfOthers */
// The preview of one field: an interactive map, and the finished figure that Python makes of it.
"use strict";

const OVERLAYS = {
  mslp: "Sea level pressure",
  z500: "500 mb height",
  centers: "Highs and lows",
  terrain: "Terrain height",
  fires: "Wildfire outlines",
};

/** The contours that a difference also has of the other run. The terrain never changes. */
const FAINT = new Set(["mslp", "z500"]);

/** What to know about a layer before it is turned on. */
const LAYER_HINTS = {
  fires:
    "In the United States, the last ones that were mapped before the time of the map. " +
    "Maps of large areas only show fires of more than 1,000 or 5,000 acres",
};

/** How much memory the maps of a movie may take in all panels: about 100 of the HRRR, or 190 of the GFS. */
const MOST_BYTES = 400e6;
/**
 * How much they may take together with those on the shelf: `herbie.movieMemory` in the settings. A whole run of
 * the GFS with wind takes about 1.1 GB, and one of the NBM 2 GB.
 */
const space = { most: 2.5e9 };

/**
 * Put the large parts of a map on the shelf: the browser keeps a Blob outside of the memory of the page, and on
 * the disk if there are many. This returns what brings the map back, in some milliseconds.
 */
function shelve(found) {
  const { values, ...data } = found.data;
  const parts = new Map(found.parts);
  const winds = [...found.blown].map(([name, { u, v, ...about }]) => {
    parts.delete(name);
    return { name, about, u: new Blob([u]), v: new Blob([v]) };
  });
  const light = { ...found, data, parts, blown: null };
  const store = new Blob([values]);
  return async () => {
    const blown = new Map();
    for (const { name, about, u, v } of winds) blown.set(name, { ...about, u: await u.text(), v: await v.text() });
    const back = new Map([...parts, ...[...blown].map(([name, wind]) => /** @type {[string, any]} */ ([name, Promise.resolve(wind)]))]);
    return { ...light, blown, parts: back, data: { ...data, values: new Uint8Array(await store.arrayBuffer()) } };
  };
}

/**
 * The maps that were loaded, by all that they show. They stay when the user chooses another file or
 * variable, so that nothing is loaded again after coming back.
 * One on the shelf has `back`, and no answer until it is needed again.
 * What is on the shelf stays there as `stored` when the map comes back, so that a movie does not copy it in each loop.
 * @type {Map<string, { answer: Promise<any> | null, back: null | (() => Promise<any>), stored: null | (() => Promise<any>), found: any, size: number, done: boolean, scope: string, time: { run: string, step: number } }>}
 */
const frames = new Map();

/** What the layers of a map are at first. */
const LAYERS = {
  /** @type {any} */ overlays: [],
  /** Whether to show the borders of US counties. */
  counties: false,
  cities: false,
  cityDensity: 3,
  cityOpacity: 90,
  /** Level of the wind barbs, or empty. */
  barbs: "",
  density: 3,
  opacity: 80,
  /** Whether to shade where it is night. */
  night: false,
  nightOpacity: 30,
};

/** What the user chose. It stays for the next field and the next file. */
const look = {
  /** What the panels show: the interactive "map", or the "figure" that Python makes of it. */
  kind: "map",
  ...LAYERS,
  overlays: new Set(),
  /** Whether to show the best track, in Hurricanes & Typhoons. */
  track: true,
  /** @type {null | { key: string, box: number[] }} */ area: null,
  ...{ cmap: "", reverse: false, vmin: "", vmax: "" },
  /** The unit for each kind of quantity, such as "°F" for "temperature". */
  units: /** @type {Record<string, string>} */ ({}),
  /** Empty for the forecast, or what to show instead of it: a key of `SHOWN`. */
  show: "",
  /** Colors belong to a variable, so another one starts with its own. */
  variable: "",
};

/** What a map can show of a variable: its name in the list, the explanation, and what the user waits for. */
/** @type {Record<string, [string, string, string]>} */ const SHOWN = {
  "": ["Forecast", "The values of the file", "Getting the values…"],
  analysis: ["Analysis", "What the model had as the state of the weather at the valid time, from the run that began then", "Looking for the analysis…"],
  change: ["Change since previous run", "How much the forecast has changed since the previous run that has one for the same time", "Comparing with the run before…"],
  error: ["Difference from analysis", "How much higher or lower the forecast was than the analysis for the same time", "Comparing with the analysis…"],
};
/** The forecast and the analysis have the same kind of values, and the others are differences. */
const isPlain = (/** @type {string | null} */ show) => show === "" || show === "analysis";

/** @type {Promise<{ kinds: Record<string, Record<string, string>>, paints: Record<string, any> }> | undefined} */
let colorMaps;

/** Write units as people do: "m s⁻¹" instead of "m s-1". */
const pretty = (units) =>
  units.replace(/-\d/g, (power) => [...power].map((sign) => ({ "-": "⁻", 1: "¹", 2: "²", 3: "³" })[sign] ?? sign).join(""));

/** Write a number without more digits than needed. */
const short = (value) => String(Number(value.toPrecision(4)));

/**
 * Tell which color a value gets, as a part of the color map between 0 and 1.
 * `normalize` in python/maps.py does the same for figures.
 */
function coloring(paint, data, vmin, vmax) {
  const bounds = paint?.bounds[data.units];
  if (bounds && !paint.smooth && vmin === null && vmax === null) {
    const last = bounds.length - 2;
    const part = (value) => {
      // The map stores 17 as 16.9999, which is not the category 16.
      if (paint.names.length) value = Math.round(value);
      let i = 0;
      while (i < last && value >= bounds[i + 1]) i++;
      return i / last;
    };
    return { part, bounds, names: paint.names };
  }
  const [low, high] = bounds && paint.smooth ? [bounds[0], bounds.at(-1)] : [data.vmin, data.vmax];
  const [first, end] = [vmin ?? low, vmax ?? high];
  if (!(first < end)) throw new Error("The lowest value must be below the highest.");
  const part = (value) => Math.min(1, Math.max(0, (value - first) / (end - first)));
  return { part, first, end };
}

/** The color maps of Python; they are only asked for once. */
const colorMapsOf = () => (colorMaps ??= ask("colorMaps", {}));

/** Return the data of a map in the unit that the user has chosen. */
function inUnits(original) {
  const [factor, offset] = original.choices[look.units[original.kind]] ?? [1, 0];
  const convert = (value) => (value === null ? null : value * factor + offset);
  const unit = factor === 1 && offset === 0 ? original.units : look.units[original.kind];
  return {
    ...original,
    units: unit,
    low: convert(original.low),
    scale: original.scale * factor,
    vmin: convert(original.vmin),
    vmax: convert(original.vmax),
    hideBelow: original.least[unit] ?? convert(original.hideBelow),
  };
}

/**
 * How an image is saved: the method that draws it, its file name with the times in it, and what to
 * draw if that is not the same as for the Python code.
 * @typedef {{ method: string, name: (times: string) => string, params?: () => any }} Drawn
 */

/**
 * How to ask for the Python code and the data of each image on the page, by its name. `frames`
 * are the files of the movie that it belongs to, and `figure` says how to save it.
 * @type {Map<string, { params: () => any, frames: () => { run: string, step: number }[], figure?: Drawn }>}
 */
const codeOf = new Map();

/**
 * Give an element the menu of an image, which VS Code shows after a right click. The menu of
 * the section "data" has no Python code for the image.
 */
function imageMenu(element, image, params, /** @type {Drawn} */ figure, frames = () => /** @type {any[]} */ ([]), webviewSection = "image") {
  codeOf.set(image, { params, frames: () => frames().filter((frame) => !isHidden(frame)), figure });
  const { app } = /** @type {HTMLElement} */ (document.getElementById("app")).dataset;
  element.dataset.vscodeContext = JSON.stringify({ webviewSection, app, image, preventDefaultContextMenuItems: true });
}

/** Show or copy the Python code that makes an image. */
async function askPython(image, copy) {
  let params = {};
  let wrong = "";
  try {
    params = (await codeOf.get(image)?.params()) ?? {};
  } catch (error) {
    wrong = error.message;
  }
  vscode.postMessage({ type: "python", params, copy, wrong });
}

/** A button that opens the Python code of an image. A right click on the image does the same. */
function pythonButton(image) {
  const title = "Open the Python code that makes this image. A right click on the image does the same.";
  return el("button", { title, onclick: () => askPython(image, false) }, "View Python");
}

/** Drop-down menus whose content is open now. */
const openMenus = new Set();
document.addEventListener("pointerdown", (event) => {
  for (const menu of openMenus) if (!menu.box.contains(/** @type {Node} */ (event.target))) menu.close();
});

/** A button that opens a box with controls below it. */
function dropDown(text, title, ...content) {
  const label = el("span", {}, text);
  const count = el("span", { className: "count", hidden: true });
  const panel = el("div", { className: "drop-panel", role: "group", ariaLabel: text, hidden: true }, ...content);
  const button = el("button", { title, onclick: () => (panel.hidden ? open() : close()) }, label, count, " ▾");
  const box = el("div", { className: "drop" }, button, panel);
  const menu = { box, close };
  function open() {
    panel.hidden = false;
    button.setAttribute("aria-expanded", "true");
    openMenus.add(menu);
    // Near the right edge of the page, it opens to the left.
    panel.classList.remove("to-left");
    panel.classList.toggle("to-left", panel.getBoundingClientRect().right > document.documentElement.clientWidth - 8);
  }
  function close() {
    panel.hidden = true;
    button.setAttribute("aria-expanded", "false");
    openMenus.delete(menu);
  }
  close();
  box.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || panel.hidden) return;
    event.stopPropagation();
    close();
    button.focus();
  });
  box.addEventListener("focusout", (event) => {
    const next = /** @type {Node | null} */ (event.relatedTarget);
    if (next && !box.contains(next)) close();
  });
  /** Tell how many things in the box are on. */
  const tell = (number) => {
    count.textContent = String(number);
    count.hidden = !number;
    button.ariaLabel = number ? `${text}, ${number} on` : text;
  };
  return { element: box, tell };
}

/**
 * The menu with everything that can be on top of a map, which is the same in all apps.
 * `fillBarbs` takes the levels of a file, and the one of the variable on the map, if it has one.
 * @param {any} choice as LAYERS, with a set of overlays
 * @param {{ changed: (kind: string) => void, styled: () => void, released: () => void }} on
 *   something was turned on or off, a slider moves, and a slider was released
 * @param {any} track whether there is a best track of a storm to show
 */
function layerMenu(choice, { changed, styled, released }, track = false) {
  /** @type {string[][]} */ let known = [];
  const check = (text, title, checked, turn, kind) => {
    const input = el("input", {
      ...{ type: "checkbox", checked },
      onchange: () => {
        turn(input.checked);
        update();
        changed(kind);
      },
    });
    return el("label", { className: "check", title }, input, text);
  };
  const toggle = (name, text, title) => check(text, title, choice[name], (on) => (choice[name] = on), name);
  const slider = (name, text, min, max, step) => {
    const input = el("input", {
      ...{ type: "range", min, max, step, value: choice[name] },
      oninput: () => {
        choice[name] = Number(input.value);
        styled();
      },
      onchange: released,
    });
    return el("label", { className: "slide" }, el("span", {}, text), input);
  };
  const cityStyle = el("div", { className: "sliders" }, slider("cityDensity", "Density", 1, 5, 1), slider("cityOpacity", "Opacity", 10, 100, 10));
  const barbStyle = el("div", { className: "sliders" }, slider("density", "Density", 1, 5, 1), slider("opacity", "Opacity", 10, 100, 10));
  const nightStyle = el("div", { className: "sliders" }, slider("nightOpacity", "Opacity", 5, 80, 5));
  const levels = el("select", {
    onchange: () => {
      choice.barbs = levels.value;
      update();
      changed("barbs");
    },
  });
  const barbs = el("div", {}, el("label", { className: "level" }, el("span", {}, "Wind barbs"), levels), barbStyle);
  const menu = dropDown(
    "Layers",
    "Choose what is on top of the map",
    toggle("cities", "City names", "Downloaded once, about 14 MB"),
    cityStyle,
    toggle("counties", "US county lines", "Downloaded once, about 5 MB"),
    ...Object.entries(OVERLAYS).map(([kind, text]) =>
      check(text, LAYER_HINTS[kind] ?? "", choice.overlays.has(kind), (on) => (on ? choice.overlays.add(kind) : choice.overlays.delete(kind)), kind),
    ),
    toggle("night", "Night", "Shade where the sun is down at the time of the map, with a line where it rises and sets"),
    nightStyle,
    barbs,
    // The last, so that the others are at the same place in every app.
    ...(track ? [toggle("track", "Best track of the storm", "")] : []),
  );
  function update() {
    cityStyle.hidden = !choice.cities;
    nightStyle.hidden = !choice.night;
    barbStyle.hidden = !levels.value;
    const on = [track && choice.track, choice.cities, choice.counties, choice.night, levels.value].filter(Boolean).length;
    menu.tell(on + choice.overlays.size);
  }
  function fillBarbs(winds, height) {
    const same = height ? `Height of the map (${height})` : "Height of the map (it shows no wind)";
    const items = winds.length ? [["same", same], ...winds.map(({ level }) => [level, level])] : [];
    // A new list would close the one that the user has just opened.
    if (JSON.stringify(items) !== JSON.stringify(known) || !levels.length) {
      known = items;
      levels.replaceChildren(...[["", "None"], ...items].map(([value, text]) => el("option", { value }, text)));
    }
    levels.value = items.some(([value]) => value === choice.barbs) ? choice.barbs : "";
    barbs.hidden = !items.length;
    update();
  }
  fillBarbs([], "");
  return { element: menu.element, fillBarbs };
}

const numberOf = (text) => (text.trim() === "" ? null : Number(text));

/** The choices of `colorMenu` before the user changes any. */
const COLORS = { cmap: "", reverse: false, vmin: "", vmax: "" };

/**
 * The menu with the units, the color map and its range, which is the same in all apps.
 * @param {any} choice as COLORS; the units are the same for all maps and plots
 * @param {{ restyled: () => void, unitChanged: (kind: string, unit: string) => void }} on
 */
function colorMenu(choice, { restyled, unitChanged }) {
  /** @type {any} */ let shown = null;
  const colors = el("select", { onchange: () => ((choice.cmap = colors.value), restyled()) });
  const reverse = el("input", {
    type: "checkbox",
    checked: choice.reverse,
    onchange: () => ((choice.reverse = reverse.checked), restyled()),
  });
  const units = el("select", { onchange: () => changeUnits(units.value) });
  const unitsLabel = labeled("Units", units);
  unitsLabel.hidden = true;
  /** @type {Record<string, HTMLInputElement>} */ const limits = {};
  const limit = (name, text) => {
    const input = (limits[name] = el("input", {
      type: "number",
      step: "any",
      value: choice[name],
      placeholder: "auto",
      onchange: () => ((choice[name] = input.value), restyled()),
    }));
    return labeled(text, input);
  };
  // Most variables have good colors already, so these are out of the way.
  const menu = dropDown(
    "Colors & Units",
    "Choose the units, the color map and its range",
    unitsLabel,
    labeled("Color map", colors),
    el("div", { className: "range" }, limit("vmin", "Lowest value"), limit("vmax", "Highest value")),
    el("label", { className: "check" }, reverse, "Reverse the colors"),
  );

  /** Offer the units of the data that is shown. */
  function fillUnits(data) {
    shown = data;
    const names = Object.keys(shown.choices);
    units.replaceChildren(...names.map((name) => el("option", { value: name }, pretty(name))));
    units.value = shown.units;
    unitsLabel.hidden = names.length < 2;
  }

  /** Show the field in another unit, and all fields of the same kind from now on. */
  function changeUnits(unit) {
    const { kind } = shown;
    convertLimits(unit);
    look.units[kind] = unit;
    vscode.postMessage({ type: "units", units: look.units });
    unitChanged(kind, unit);
  }

  /** Write the limits of the colors in another unit. */
  function convertLimits(unit) {
    const { choices } = shown;
    const [from, to] = [choices[shown.units], choices[unit]];
    for (const [name, input] of Object.entries(limits)) {
      const value = numberOf(choice[name]);
      if (value === null) continue;
      choice[name] = input.value = short(((value - from[1]) / from[0]) * to[0] + to[1]);
    }
  }

  /** Offer the color maps that suit the data. */
  function fillColors({ kinds, paints }, automatic, suggestions) {
    colors.replaceChildren(el("option", { value: "" }, automatic.startsWith("special.") ? "Automatic" : `Automatic (${automatic.replace(/_r$/, "")})`));
    for (const [kind, names] of Object.entries(kinds)) {
      if (kind === "Specialized") continue; // These only suit their own plot.
      const group = el("optgroup", { label: kind });
      for (const name of Object.keys(names)) {
        const text = paints[name] ? `${paints[name].label} (${name})` : name;
        group.append(el("option", { value: name }, text));
      }
      colors.append(group);
    }
    const suggested = suggestions.map((name) => el("option", { value: name }, name.replace(/_r$/, ", reversed")));
    if (suggested.length) {
      colors.options[0].after(el("optgroup", { label: "Suggested for this variable" }, ...suggested));
    }
    colors.value = choice.cmap;
  }

  /** Go back to the automatic colors, for another variable. */
  function reset() {
    Object.assign(choice, COLORS);
    reverse.checked = false;
    colors.value = "";
    for (const input of Object.values(limits)) input.value = "";
  }
  return { element: menu.element, fillUnits, fillColors, reset, convertLimits };
}

/** The color bar and the legend below a map. */
function scaleParts() {
  const strip = el("canvas", { width: 256, height: 1 });
  const ticks = el("div", { className: "ticks" });
  const unitText = el("div", { className: "dim" });
  return {
    ...{ strip, ticks, unitText },
    scale: el("div", { className: "scale" }, strip, ticks, unitText),
    legend: el("div", { className: "categories" }),
  };
}

/**
 * Color a map, and its color bar or legend. Throws if the limits make no sense.
 * @param {any} map
 * @param {any} colorMaps
 * @param {{ cmap: string, reverse: boolean, vmin: number | null, vmax: number | null }} style
 * @param {ReturnType<typeof scaleParts>} parts
 */
function paintMap(map, { kinds, paints }, style, { strip, ticks, unitText, scale, legend }) {
  const { data } = map;
  const name = style.cmap;
  const plain = name.replace(/_r$/, "");
  const table = bytes(Object.assign({}, ...Object.values(kinds))[plain]);
  const flip = name.endsWith("_r") !== style.reverse;
  const rule = coloring(paints[plain], data, style.vmin, style.vmax);
  map.names = rule.names?.length ? rule.names : null;
  map.setColors(table, rule.part, flip, paints[plain]?.hidden ?? null);
  scale.hidden = Boolean(map.names);
  legend.hidden = !map.names;
  if (map.names) {
    legend.replaceChildren(
      ...map.categories().map((number) => {
        const part = rule.part(number);
        const at = 3 * Math.round(255 * (flip ? 1 - part : part));
        const color = el("i");
        color.style.background = `rgb(${table[at]} ${table[at + 1]} ${table[at + 2]})`;
        return el("span", {}, color, map.names[number - 1]);
      }),
    );
    if (!legend.children.length) legend.append("Nowhere on this map");
    return;
  }
  // Uneven steps get the same width, or the first ones could not be seen.
  const steps = rule.bounds ? rule.bounds.length - 1 : 0;
  const context = /** @type {any} */ (strip).getContext("2d");
  for (let i = 0; i < 256; i++) {
    const part = steps ? Math.floor((i / 256) * steps) / (steps - 1) : i / 255;
    const at = 3 * Math.round(255 * (flip ? 1 - part : part));
    context.fillStyle = `rgb(${table[at]} ${table[at + 1]} ${table[at + 2]})`;
    context.fillRect(i, 0, 1, 1);
  }
  let marks;
  if (steps) {
    const every = Math.ceil(rule.bounds.length / 10);
    marks = rule.bounds.map((value, i) => [i / steps, value]).filter((_, i) => i % every === 0);
  } else {
    marks = [0, 0.25, 0.5, 0.75, 1].map((part) => [part, rule.first + part * (rule.end - rule.first)]);
  }
  ticks.replaceChildren(
    ...marks.map(([part, value]) => {
      const mark = el("span", {}, Number(value.toPrecision(3)).toLocaleString());
      mark.style.left = `${part * 100}%`;
      return mark;
    }),
  );
  unitText.textContent = pretty(data.units);
}

/**
 * Show a field in a panel. Returns when the first picture is there. What the other panels need
 * is in `panel.view` at once.
 * @param {any} panel see media/panels.js
 * @param {any} file
 * @param {any} field
 * @param {{ level: string, u: any, v: any }[]} winds where the file has wind
 * @param {any} guide finds and loads the files for other times
 * @param {() => boolean} current false once the user has chosen something else
 */
async function showPreview(panel, file, field, winds, guide, current) {
  const { look } = panel;
  const variable = `${field.variable} ${field.units}`;
  if (!panel.rival && look.variable !== variable) {
    Object.assign(look, { variable, show: "", ...COLORS });
  }
  // Where each file is an analysis, there is nothing to compare it with.
  const isAnalysis = isTimes();
  if (!panel.rival && isAnalysis && ["analysis", "error"].includes(look.show)) look.show = "";
  let request = { ...file, field };
  const problem = el("p", { className: "error" });
  const status = el("p", { className: "status" });
  const stage = el("div", { className: "stage" });
  /** @type {any} */ let map = null;
  /** @type {any} */ let shown = null;
  let drawing = 0;

  const busy = (text) => {
    status.className = text ? "status busy" : "status";
    status.textContent = text;
  };
  /** What is shown of the variable: a key of `SHOWN`, the "spread" of an ensemble, or "minus" for the difference from the first model. */
  const mode = () => (panel.member === "spread" ? "spread" : panel.rival && state.compare.difference && !field.categories ? "minus" : look.show);
  /** The time of the first model for which `request` is. */
  let asked = panel.rival ? panel.at : { run: file.run, step: file.step };
  /** What to ask for besides the file and the field, for a time of the first model. */
  async function content(time) {
    if (mode() === "spread") return {};
    return mode() === "minus" ? { minus: await leader().view.source(time) } : { show: look.show };
  }
  /** Whether the layers of the other run are shown too, but faint. */
  const isDifference = () => ["change", "error"].includes(mode());
  /**
   * What to ask for a layer: an analysis has those of its own file, and `behind` a difference
   * are those of the other run.
   */
  const layered = (from, behind = false) => ({
    ...from,
    ...(mode() === "analysis" ? { show: "analysis" } : {}),
    ...(behind ? { show: look.show, behind } : {}),
  });
  // The user chooses the colors of the first model, which mean nothing for a difference.
  const isApart = () => ["minus", "spread"].includes(mode());
  const colorsOf = () => (isApart() ? { ...look, cmap: "", reverse: false, vmin: "", vmax: "" } : look);
  const chosen = () => ({
    ...request,
    panel: panel.id,
    overlays: [...look.overlays],
    counties: look.counties,
    cities: look.cities ? { density: look.cityDensity, opacity: look.cityOpacity / 100 } : null,
    night: look.night ? { opacity: look.nightOpacity / 100 } : null,
    track: isStorms && look.track ? storm() : null,
    cmap: colorsOf().cmap || colorsOf().reverse ? colorName() : null,
    vmin: numberOf(colorsOf().vmin),
    vmax: numberOf(colorsOf().vmax),
    units: look.units,
    barbs: wind() && { ...wind(), density: look.density, opacity: look.opacity / 100 },
  });
  const storm = () => ({ year: state.storm.year, id: state.storm.id, name: state.storm.name });
  /** The level of the wind barbs at the height of the variable, or empty. */
  let height = "";
  const plain = (level) => level.replace("hPa", "mb"); // The same for all models.
  const wind = () => {
    const level = look.barbs === "same" ? height : look.barbs;
    return winds.find((item) => item.level === level) ?? winds.find((item) => plain(item.level) === plain(level)) ?? null;
  };

  // --- Controls ---

  const shows = Object.keys(SHOWN).filter((show) => !isAnalysis || !["analysis", "error"].includes(show));
  const showList = select(shows.map((show) => [SHOWN[show][0], show, SHOWN[show][1]]), look.show, (at) => {
    useShow(shows[at]);
    player.pause();
    restart();
    alsoRivals(panel, (view) => view.restart());
  });
  showList.setAttribute("aria-label", "Forecast, analysis or difference");
  function useShow(show) {
    // Other colors suit a difference, and other limits.
    if (isPlain(show) !== isPlain(look.show) || !isPlain(show)) palette.reset();
    look.show = show;
    showList.value = SHOWN[show][0];
    showList.title = SHOWN[show][1];
  }
  showList.title = SHOWN[look.show][1];
  /** Show what is chosen now. */
  function restart() {
    first = "";
    empty.clear();
    failed.clear();
    // There may be something for this time now, such as the forecast where there was no analysis.
    if (map && blank) visit(blank);
    else go();
  }
  /** Show the other models as differences from this one, or as they are. */
  function differ() {
    // Another run or the analysis stays out of it, or nobody could tell what is subtracted.
    if (look.show) {
      useShow("");
      restart();
    }
    showContents();
    player.pause();
    alsoRivals(panel, (view) => view.restart());
  }
  const difference = hasRivals && !panel.rival ? differenceButton(differ) : null;
  const showContents = () => {
    showList.hidden = Boolean(field.categories) || Boolean(difference && state.compare.difference);
    if (difference) difference.hidden = Boolean(field.categories);
  };
  const palette = colorMenu(look, {
    restyled: () => {
      restyle();
      alsoRivals(panel, (view) => view.restyle());
    },
    unitChanged: (kind, unit) => {
      showNewUnits();
      changeUnitsOfOthers(panel, kind, unit);
    },
  });
  const showNewUnits = () => {
    if (map) {
      showUnits();
      shown = map.data;
      palette.fillUnits(shown);
    }
    restyle();
  };
  const figured = () => look.kind === "figure";
  const layers = layerMenu(look, {
    changed: (kind) => {
      keepLayers(look);
      relayer(kind);
      alsoRivals(panel, (view) => view.relayer(kind));
    },
    // The interactive map follows at once; a figure takes too long for that.
    styled: () => {
      styleLayers();
      alsoRivals(panel, (view) => view.styleLayers());
    },
    released: () => {
      keepLayers(look);
      draw();
      alsoRivals(panel, (view) => view.draw());
    },
  }, isStorms);
  /** A layer was turned on or off. */
  function relayer(kind) {
    if (!map) return; // It is there once the map is.
    if (kind === "counties") showCounties();
    else if (kind === "cities") showCities();
    else if (kind === "night") styleLayers();
    else if (kind === "track") showTrack();
    else if (kind === "barbs") showBarbs();
    else overlay(kind);
    draw();
    tellPlayer(); // The other files of the movie need the new layer too.
  }
  const styleLayers = () => {
    map?.setBarbStyle(look.density, look.opacity / 100);
    map?.setCityStyle(look.cityDensity, look.cityOpacity / 100);
    map?.setNight(look.night, look.nightOpacity / 100);
  };
  const fillBarbs = () => layers.fillBarbs(winds, height);
  fillBarbs();
  const pointed = el("span", { className: "pointed" });
  const point = el(
    "button",
    {
      title: "Click this, then the map, for a time series or a skew-T of that place",
      onclick: () => {
        const on = !map?.onPoint;
        if (map) map.setPicking(on ? picked : null);
        point.setAttribute("aria-pressed", String(on && Boolean(map)));
      },
    },
    "Pick a Point",
  );
  function picked(lat, lon) {
    map.setPicking(null);
    point.setAttribute("aria-pressed", "false");
    const place = {
      name: `Point ${state.points.length + 1}`,
      lat: Number(lat.toFixed(3)),
      lon: Number(lon.toFixed(3)),
    };
    addPoint(place);
    const at = { run: goal.run, step: goal.step };
    pointed.replaceChildren(
      `Added ${lat.toFixed(2)}, ${lon.toFixed(2)}. `,
      el("button", { onclick: () => openApp(isStamps ? "plume" : "series", { at }) }, "Time Series"),
      " ",
      isStamps ? "" : el("button", { onclick: () => openApp("sounding", { at, point: place }) }, "Skew-T"),
    );
  }
  const whole = el("button", { hidden: true, onclick: () => showWhole(panel) }, "Whole Map");
  const save = saveButton(`panel ${panel.id}`, panel.rival || !hasRivals ? undefined : "Save the first map, or all images of its movie as files, a GIF or an MP4.");
  /** The name of a file with the figure. */
  const named = (times) =>
    [file.model, ...(file.member === undefined ? [] : [file.member]), ...(look.show ? [look.show] : []), times, field.variable.replace(/\W+/g, "-")].join("_");
  /** What Python needs to make the same picture as the map: its part of the earth, and its colors. */
  async function pictured() {
    if (!map) throw new Error("The map is not there yet. Wait a moment, and try again.");
    if (blank || map.change === null) throw new Error("There is no data for this time, so there is no figure.");
    const { key, vmin, vmax, cmap } = map.data;
    return {
      ...{ ...chosen(), ...(await content(asked)) },
      ...{ cmap: colorsOf().cmap || colorsOf().reverse ? colorName() : cmap, limits: [vmin, vmax] },
      area: figured() && look.area?.key === key ? look.area : { key, box: map.view() },
    };
  }
  // The files of another model are at other times, so it has no movie of its own here.
  const others = () => (panel.rival ? [] : guide.frames().filter((frame) => !guide.isMissing(frame)));
  imageMenu(stage, `panel ${panel.id}`, pictured, { method: "figure", name: named }, others);
  const python = pythonButton(`panel ${panel.id}`);
  showContents();
  panel.toolbar.replaceChildren(layers.element, palette.element, showList, difference ?? "", point, pointed, el("div", { className: "finish" }, whole, save, python, dataButton(`panel ${panel.id}`)));
  /** What differs from the first model, such as another time. */
  const remark = el("p", { className: "remark" }, panel.note);
  // The controls above are those of the first model, so the figures of the others have their own button.
  const saveThis = panel.rival ? el("button", { className: "save-this", onclick: () => save.click() }, "Save Figure…") : "";
  panel.cell.replaceChildren(status, problem, stage, remark, saveThis);

  /** Give the interactive map its values in the chosen unit. */
  function showUnits() {
    map.own = inUnits(map.original); // With its own colors.
    map.data = mode() === "minus" ? sharedLimits(map.own) : sameScale(panel, map.own);
  }

  /** Name of the color map in Python, where "_r" means reversed. */
  function colorName() {
    const { cmap, reverse } = colorsOf();
    const name = cmap || shown?.cmap || "";
    if (!name) return null;
    return reverse ? (name.endsWith("_r") ? name.slice(0, -2) : `${name}_r`) : name;
  }

  // --- Pictures ---

  /** Do some work, and show what goes wrong. */
  async function work(text, action) {
    const mine = ++drawing;
    const wanted = () => current() && mine === drawing;
    busy(text);
    problem.textContent = "";
    try {
      await action(wanted);
    } catch (error) {
      if (wanted()) problem.textContent = error.message;
    }
    if (wanted()) busy("");
  }

  /** Show the map, and the figure of it if that is wanted. */
  async function go() {
    showKind();
    player.pause();
    const done = drawMap();
    draw();
    await done;
  }

  /** Show the controls and the picture for the map or for the figure. */
  function showKind() {
    point.hidden = pointed.hidden = figured();
    if (figured()) {
      map?.setPicking(null);
      point.setAttribute("aria-pressed", "false");
    } else {
      whole.hidden = true;
      stage.classList.remove("figured");
      figure.replaceChildren();
    }
    if (saveThis) saveThis.hidden = !figured();
  }

  /** The user has changed between the map and the figure, which show the same part of the earth. */
  function kindChanged() {
    showKind();
    player.pause();
    if (!figured() && map && look.area?.key === map.data.key) map.show(look.area.box);
    player.update();
    draw();
  }

  function restyle() {
    if (!map) return;
    if (panel.rival) showUnits(); // The first model may have other colors now.
    paint();
    draw();
  }

  function useArea(box) {
    setArea(panel, { key: map.data.key, box });
  }

  /** Its place on the page. The map stays behind it, and is what the figure is made of. */
  const figure = el("div", { className: "figure-view" });
  let sketches = 0;
  /** Draw the figure of what the map shows now, if it is wanted. */
  async function draw() {
    const mine = ++sketches;
    const wanted = () => mine === sketches && current() && figured();
    if (!figured()) return tellDrawing(panel, false);
    tellDrawing(panel, true);
    figure.classList.add("old");
    try {
      // Often, several things change at once.
      await new Promise((resolve) => setTimeout(resolve, 80));
      await mapping;
      if (!wanted()) return;
      if (!map || blank) {
        // The map says why there is nothing.
        stage.classList.remove("figured");
        return;
      }
      const result = await ask("figure", await pictured());
      if (!wanted()) return;
      const image = /** @type {HTMLImageElement} */ (el("img", {
        src: `data:image/png;base64,${result.image}`,
        alt: result.title.replace("\n", ", "),
        draggable: false,
      }));
      await image.decode(); // It has its height then.
      if (!wanted()) return;
      whole.hidden = result.whole;
      const frame = el("div", { className: "figure" }, image);
      frame.append(...boxOnImage(result, map.data.key));
      keepSwitch(() => {
        figure.replaceChildren(frame, el("div", { className: "under" }, el("p", { className: "dim" }, "Drag a box on the figure to show only that part.")));
        stage.classList.add("figured");
        arrange();
      });
    } catch (error) {
      if (!wanted()) return;
      problem.textContent = error.message;
      stage.classList.remove("figured"); // The map is still right.
      arrange();
    } finally {
      if (mine === sketches) {
        figure.classList.remove("old");
        tellDrawing(panel, false);
      }
    }
  }

  /** Let the user draw a box on the figure. */
  function boxOnImage({ frame: [left, right, top, bottom], box }, key) {
    const area = el("div", { className: "area" });
    Object.assign(area.style, {
      left: `${left * 100}%`,
      top: `${top * 100}%`,
      width: `${(right - left) * 100}%`,
      height: `${(bottom - top) * 100}%`,
    });
    const band = el("div", { className: "band", hidden: true });
    area.append(band);
    let start = null;
    const at = (event) => {
      const edge = area.getBoundingClientRect();
      const part = (value) => Math.min(1, Math.max(0, value));
      return [part((event.clientX - edge.left) / edge.width), part((event.clientY - edge.top) / edge.height)];
    };
    area.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      event.preventDefault();
      area.setPointerCapture(event.pointerId);
      start = at(event);
    });
    area.addEventListener("pointermove", (event) => {
      if (!start) return;
      const end = at(event);
      band.hidden = false;
      Object.assign(band.style, {
        left: `${Math.min(start[0], end[0]) * 100}%`,
        top: `${Math.min(start[1], end[1]) * 100}%`,
        width: `${Math.abs(end[0] - start[0]) * 100}%`,
        height: `${Math.abs(end[1] - start[1]) * 100}%`,
      });
    });
    area.addEventListener("pointerup", (event) => {
      if (!start) return;
      const [a, b] = [start, at(event)];
      start = null;
      band.hidden = true;
      const [x0, x1] = [Math.min(a[0], b[0]), Math.max(a[0], b[0])];
      const [y0, y1] = [Math.min(a[1], b[1]), Math.max(a[1], b[1])];
      if (x1 - x0 < 0.015 || y1 - y0 < 0.015) return;
      const [width, height] = [box[1] - box[0], box[3] - box[2]];
      setArea(panel, {
        key,
        box: [box[0] + x0 * width, box[0] + x1 * width, box[3] - y1 * height, box[3] - y0 * height],
      });
    });
    area.addEventListener("pointercancel", () => {
      start = null;
      band.hidden = true;
    });
    return [area];
  }

  /** The other models wait for the first map, also if it has not begun yet. */
  /** @type {(map: any) => void} */ let mapBegins = () => {};
  /** @type {Promise<any>} */ let mapping = new Promise((resolve) => (mapBegins = resolve));
  function drawMap() {
    mapping = showMap();
    mapBegins(mapping);
    return mapping;
  }

  function showMap() {
    if (map && map.change !== mode()) return drawOther();
    if (map) {
      player.update();
      showUnits();
      shown = map.data;
      palette.fillUnits(shown);
      busy("");
      problem.textContent = "";
      paint();
      return Promise.all([...Object.keys(OVERLAYS).map((kind) => overlay(kind)), showBarbs(), showCounties(), showCities(), showTrack()]);
    }
    return work("Getting the values…", async (wanted) => {
      request = { ...request, ...(await ontoFirst(panel)) };
      if (!wanted()) return;
      const [kinds, data] = await Promise.all([
        colorMapsOf(),
        ask("values", { ...request, ...(await content(asked)) }),
      ]);
      if (!wanted()) return;
      map = new HerbieMap(data, useArea);
      map.original = data;
      map.valid = validTime(file.run, field.lead ?? file.step);
      map.change = mode();
      if (panel.member !== null) map.readout.textContent = ""; // The mean has the same hint.
      showUnits();
      shown = map.data;
      palette.fillColors(kinds, data.cmap, shown.suggested);
      palette.fillUnits(shown);
      map.onMove = () => {
        moveOthers(panel);
        for (const { look: choice } of together(panel)) choice.area = null; // The figure follows the map again.
      };
      map.onHover = (place) => pointOthers(panel, place);
      const buttons = zoomButtons(map);
      buttons.append(syncButton(panel));
      map.element.append(buttons, compass());
      fitShape();
      caption.textContent = data.title;
      mapView = el("div", {}, caption, map.element, storms, fireNote, faintNote, el("div", { className: "under" }, el("div", { className: "colors" }, parts.scale, parts.legend)));
      mapView.className = "map-view";
      stage.replaceChildren(mapView, figure);
      arrange(); // This puts the movie below the map, or below all of them.
      joined = joinOthers(panel);
      await paint();
      alsoRivals(panel, (view) => view.restyle()); // They can have its colors now.
      shareLimits();
      showLines();
      for (const kind of Object.keys(OVERLAYS)) overlay(kind);
      showBarbs();
      player.update();
    });
  }

  /** Show something else of the same file on the same map, such as the change instead of the forecast. */
  function drawOther() {
    const change = mode();
    const text = change === "minus" ? `Comparing with ${isStamps ? "the mean" : state.model}…` : SHOWN[change === "spread" ? "" : change][2];
    return work(text, async (wanted) => {
      let colorMaps, data;
      try {
        [colorMaps, data] = await Promise.all([colorMapsOf(), ask("values", { ...request, ...(await content(asked)) })]);
      } catch (error) {
        if (!wanted()) return;
        // The forecast must not stay there as if it were the analysis.
        map.change = null;
        tellOther();
        if (!blank) {
          map.setBlank(error.message);
          const valid = utc(validTime(file.run, field.lead ?? file.step));
          caption.textContent = `${file.model}  ${showList.value}\nRun ${file.run} UTC   F${pad(file.step)}   Valid ${valid} UTC   No data`;
        }
        return;
      }
      if (!wanted()) return;
      if (isPlain(change) && isPlain(map.change) && data.units === map.original.units) {
        // With the same colors, the forecast and the analysis can be compared.
        const { cmap, vmin, vmax, hideBelow, suggested } = map.original;
        Object.assign(data, { cmap, vmin, vmax, hideBelow, suggested });
      }
      map.original = data;
      map.change = change;
      loaded = new Map(); // The layers can be from another file now.
      const reason = map.blank;
      map.setData(data);
      if (blank) map.setBlank(reason);
      else caption.textContent = data.title;
      palette.fillColors(colorMaps, data.cmap, data.suggested);
      await drawMap();
      shareLimits();
    });
  }

  /** The other differences may need a wider range now, so that all have the same colors. */
  function shareLimits() {
    if (mode() !== "minus") return;
    for (const { view } of rivals()) if (view && view !== panel.view) view.restyle();
  }

  function fitShape() {
    const [x0, x1, y0, y1] = ((panel.rival && leader().view?.map()) || map).data.box;
    map.canvas.style.aspectRatio = String(Math.min(2.4, Math.max(0.9, (x1 - x0) / (y1 - y0))));
  }

  function showLines() {
    const { key, showsLand } = map.data;
    const wrong = (error) => (problem.textContent = error.message);
    linesOnce(key, request).then((lines) => key === map.data.key && map.setLines(lines), wrong);
    if (showsLand) ask("land", request).then((land) => key === map.data.key && map.setLand(land), wrong);
    showCounties();
    showCities();
    showTrack();
  }

  /** Whether the map began with the view of another panel. */
  let joined = false;
  const storms = trackLegend();
  /** From when the outlines of wildfires are. */
  const fireNote = el("p", { className: "dim" });
  /** From which run the faint layers are. */
  const faintNote = el("p", { className: "dim" });
  /** The places of the best track, for the map with this key. */
  let placed = { key: "", points: /** @type {any[]} */ ([]) };

  const placeNow = () => stormAt(validTime(file.run, file.step).getTime(), placed.points);

  /** Show the best track, and where the storm was at the time of the forecast. */
  async function showTrack() {
    if (!isStorms) return;
    storms.hidden = !look.track;
    if (!look.track) {
      map.setTrack(null);
      return;
    }
    const { key } = map.data;
    try {
      if (placed.key !== key) {
        const { places } = await ask("track", { ...request, track: storm() });
        if (key !== map.data.key) return;
        placed = { key, points: placeTrack(map, places) };
        const box = trackBox(map, placed.points, placeNow());
        storms.hidden = !box;
        if (!box) status.textContent = `${state.storm.name} did not cross this map.`;
        // The first map of a storm shows its surroundings.
        else if (!look.area) {
          map.startAt(box, joined);
          if (!joined) moveOthers(panel);
          draw();
        }
      }
      if (!look.track) return;
      const now = placeNow();
      const seen = now && now.x !== null && !now.broken ? now : null;
      map.setTrack({ points: placed.points, now: seen, label: seen ? describeStorm(seen) : "" });
    } catch (error) {
      if (key === map.data.key && current()) problem.textContent = error.message;
    }
  }

  /** Show or hide county lines; they are only downloaded when somebody asks for them. */
  async function showCounties() {
    if (!look.counties) {
      map.setCounties(null);
      return;
    }
    if (map.counties) return; // They are the same for every file.
    const { key } = map.data;
    busy("Getting the county lines…");
    try {
      const lines = await ask("counties", request);
      if (key !== map.data.key) return;
      if (look.counties) map.setCounties(lines);
      if (!current()) return;
      busy("");
      if (!look.counties) return;
      if (!lines.counties.length) status.textContent = "There are no US counties on this map.";
      else if (map.across() > WIDE) status.textContent = "Zoom in to see the county lines.";
    } catch (error) {
      if (key !== map.data.key || !current()) return;
      busy("");
      problem.textContent = error.message;
    }
  }

  /** Show or hide the names of cities, which are also downloaded only when they are needed. */
  async function showCities() {
    styleLayers();
    if (!look.cities) {
      map.setCities(null);
      return;
    }
    if (map.cities) return;
    const { key } = map.data;
    busy("Getting the names of cities…");
    try {
      const found = await ask("cities", request);
      if (key === map.data.key && look.cities) map.setCities(found);
    } catch (error) {
      if (key === map.data.key && current()) problem.textContent = error.message;
    }
    if (key === map.data.key && current()) busy("");
  }

  // --- Other times ---

  /** The field that was chosen, which decides what is the same one in other files. */
  const wanted = field;
  /** Where the user wants to go; the map follows when it has the data. */
  const begun = panel.rival ? panel.at : { run: file.run, step: file.step };
  let goal = begun;
  let travels = 0;
  const now = el("span", { className: "now" });
  /** @type {{ button: any, right: number, down: number, words: string }[]} */ let arrows = [];
  /** @type {any} */ let arrowPad = null;

  /** Buttons to go to other lead times and runs, in the directions of the grid. */
  function compass() {
    const arrow = (name, sign, right, down, words) => {
      const button = el("button", { className: name, onclick: () => travel(right, down) }, sign);
      arrows.push({ button, right, down, words });
      return button;
    };
    const box = (arrowPad = el(
      "div",
      {
        className: "pad",
        onpointerenter: showGoal, // More of the grid may be known by now.
        onkeydown: (event) => {
          const key = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down" }[event.key];
          if (!key) return;
          event.preventDefault();
          const button = box.querySelector(`.${key}`);
          button.focus();
          button.click();
        },
      },
      arrow("newer", "↖", -1, -1, "Same valid time, newer run"),
      arrow("up", "▲", 0, -1, "Newer run"),
      arrow("left", "◀", -1, 0, "Earlier"),
      now,
      arrow("right", "▶", 1, 0, "Later"),
      arrow("down", "▼", 0, 1, "Older run"),
      arrow("older", "↘", 1, 1, "Same valid time, older run"),
    ));
    box.hidden = !leads(panel); // The others follow the first one.
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", "Lead time and run");
    showGoal();
    return box;
  }

  function showGoal() {
    now.textContent = `${goal.run.slice(11, 13)}Z\nF${pad(goal.step)}`;
    now.title = `Run ${goal.run} UTC, F${pad(goal.step)}`;
    for (const { button, right, down, words } of arrows) {
      let next = guide.neighbor(goal, right, down);
      if (guide.stage() === "run" && !down) {
        const list = guide.frames();
        const at = list.findIndex(({ run, step }) => run === goal.run && step === goal.step);
        next = list[(at + right + list.length) % list.length];
      }
      // Not "disabled", which would take the focus away at the end of the grid.
      button.setAttribute("aria-disabled", String(!next));
      button.title = next
        ? `${words}: ${[down && `${next.run} UTC`, right && `F${pad(next.step)}`].filter(Boolean).join(", ")}`
        : `${words}: no other file in the grid`;
      button.setAttribute("aria-label", button.title);
    }
  }

  /** What is the same for all files of the movie of this panel. The provider is not, as all have the same files. */
  const scope = JSON.stringify([
    ...[file.model, file.options, file.member, panel.rival],
    // The totals of 1 hour and since the start are different fields; see sameField.
    ...fieldKey(panel.rival ? leader().field : wanted),
    // The forecasts of another model depend on the first one, and on the runs that were there.
    ...(panel.rival ? [state.model, optionsOf(state.model), state.compare.runs, state.compare.closest, state.token] : []),
  ]);
  const frameKey = ({ run, step }) => JSON.stringify([scope, run, step, mode(), look.barbs, [...look.overlays].sort()]);

  /** The layers with which the map before the movie was kept. */
  let first = "";
  /** Load all that the map shows now for another file. */
  function frame({ run, step }) {
    const barbs = wind();
    const key = frameKey({ run, step });
    const load = async () => {
      const next = await guide.load({ run, step });
      const found = next.field ?? guide.sameField([...next.list, ...next.specials], wanted);
      if (!found) return null;
      const same = wanted.special && !next.field ? { ...found, limits: wanted.limits } : found;
      const request = { ...next.file, field: same, ...(await ontoFirst(panel)) };
      const parts = new Map();
      for (const kind of look.overlays) {
        parts.set(kind, ask("contours", { ...layered(request), kind }));
        if (isDifference() && FAINT.has(kind)) parts.set(`${kind} behind`, ask("contours", { ...layered(request, true), kind }));
      }
      const u = barbs && guide.sameField(next.winds.map((item) => item.u), barbs.u);
      const level = next.winds.find((item) => item.u === u)?.level ?? "";
      if (level) {
        const chosen = next.winds.find((item) => item.level === level);
        parts.set(`wind ${level}`, ask("barbs", { ...layered(request), barbs: chosen }));
        if (isDifference()) parts.set(`wind ${level} behind`, ask("barbs", { ...layered(request, true), barbs: chosen }));
      }
      // What goes wrong with these is shown after the map is there.
      const [data, others] = await Promise.all([ask("values", { ...request, ...(await content({ run, step })) }), Promise.allSettled(parts.values())]);
      // A movie has many of these, so they are kept as bytes, and what is the same only once.
      data.values = bytes(data.values);
      const sameArea = data.key === map?.data.key && String(data.box) === String(map.original.box);
      if (sameArea) data.sphere = map.original.sphere;
      const names = [...parts.keys()];
      /** The winds that came, which are as large as the map. */
      const blown = new Map(others.flatMap(({ value }, i) => (value?.u ? [[names[i], value]] : [])));
      const size = [...blown.values()].reduce((sum, { u, v }) => sum + u.length + v.length, data.values.byteLength);
      return { ...next, field: same, found, request, parts, blown, level, data, size, asked: { run, step } };
    };
    const kind = frameKey({ run: "", step: 0 });
    if (first !== kind && map && !blank) {
      // The map that is there already belongs to the movie as well. Its file has been read.
      first = kind;
      frame(asked).catch(() => undefined);
    }
    let entry = frames.get(key);
    if (!entry?.answer) {
      // If the browser has lost it, it is loaded again.
      const answer = entry?.back ? entry.back().catch(load) : load();
      const made = (entry = { answer, back: null, stored: entry?.back ?? null, found: null, size: entry?.size ?? 0, done: Boolean(entry), scope, time: { run, step } });
      frames.set(key, made);
      tellPlayer(); // Its box shows that it is on its way.
      answer.then(
        (found) => {
          Object.assign(made, { found, size: found?.size ?? 0, done: true });
          if (!found) empty.add(fileKey({ run, step }));
          forgetOld();
          tellPlayer();
        },
        () => {
          frames.delete(key);
          tellPlayer();
        },
      );
    }
    // The last one that was used is at the end.
    frames.delete(key);
    frames.set(key, entry);
    return /** @type {Promise<any>} */ (entry.answer);
  }

  /** Whether the map of a file can be shown at once, or there is none. */
  const has = (time) => {
    const key = fileKey(time);
    return guide.isMissing(time) || empty.has(key) || failed.has(key) || Boolean(frames.get(frameKey(time))?.done);
  };
  const isLoading = (time) => frames.get(frameKey(time))?.done === false;
  /** The boxes of the movie show what all panels have loaded. */
  const tellPlayer = () => leader().view?.player.update();

  /**
   * Keep as many maps as there is space for, and put those on the shelf that do not fit into the memory.
   * The first to go are those of other movies, and then those that this movie shows last. One that is on
   * its way always stays.
   */
  function forgetOld() {
    let total = 0;
    let inMemory = 0;
    for (const { size, back } of frames.values()) {
      total += size;
      if (!back) inMemory += size;
    }
    const inPage = Math.min(MOST_BYTES, space.most);
    if (inMemory <= inPage && total <= space.most) return;
    const { list, at } = moviePlace();
    const scopes = panels.map(({ view }) => view?.scope);
    const wait = ({ scope: other, time }) => {
      const place = scopes.includes(other) ? list.findIndex(({ run, step }) => run === time.run && step === time.step) : -1;
      return place < 0 ? Infinity : (place - at + list.length) % list.length;
    };
    const old = [...frames].filter(([, { done }]) => done).map(([key, entry]) => ({ key, entry, wait: wait(entry) }));
    // Of equal ones, the one that was not used for the longest time is first.
    old.sort((a, b) => (a.wait === b.wait ? 0 : b.wait - a.wait));
    for (const { key, entry, wait: turns } of old) {
      if (turns < 2) return;
      if (total > space.most) {
        frames.delete(key);
        total -= entry.size;
        if (!entry.back) inMemory -= entry.size;
      } else if (inMemory > inPage && entry.found) {
        entry.stored ??= shelve(entry.found);
        Object.assign(entry, { back: entry.stored, found: null, answer: null });
        inMemory -= entry.size;
      }
    }
  }
  /** The files of the movie, and where it is now. */
  function moviePlace() {
    const list = (leader().view?.files() ?? []).filter((frame) => !isHidden(frame));
    const goal = leader().view?.goal();
    return { list, at: Math.max(0, list.findIndex(({ run, step }) => run === goal?.run && step === goal?.step)) };
  }
  /** The sizes of the maps of this movie that are known. */
  function sizesOf() {
    const scopes = panels.map(({ view }) => view?.scope);
    return [...frames.values()].filter((entry) => entry.size && scopes.includes(entry.scope)).map(({ size }) => size);
  }
  /** How many files of the movie have space, with the maps of all panels. */
  function room() {
    const sizes = sizesOf();
    const mean = sizes.reduce((sum, size) => sum + size, 0) / sizes.length || 4e6;
    return Math.max(4, Math.floor((0.9 * space.most) / (mean * panels.length)));
  }

  /** Go to the next file in a direction, and pass over those without the field. */
  async function travel(right, down) {
    // In the files of one run, the arrows go where the movie goes, also to those without data.
    if (guide.stage() === "run" && !down && player.step(right)) return;
    player.pause();
    const start = blank ?? { run: file.run, step: file.step };
    let next = guide.neighbor(goal, right, down);
    if (!next) return;
    const mine = ++travels;
    const wanted = () => mine === travels && current();
    goal = next;
    showGoal();
    now.classList.add("busy");
    problem.textContent = "";
    try {
      // Somebody who clicks quickly does not need the files in between.
      if (!frames.has(frameKey(next))) await new Promise((resolve) => setTimeout(resolve, 100));
      if (!wanted()) return;
      let found = await frame(next);
      for (let tries = 0; !found && wanted() && tries < 8; tries++) {
        next = guide.neighbor(next, right, down);
        if (!next) break;
        found = await frame(next);
      }
      if (!wanted()) return;
      if (!found) throw new Error(`${field.variable} ${field.level} is not in the next files.`);
      goal = next;
      await prepareFollowers(next);
      if (!wanted()) return;
      arrive(found);
      follow(next);
      const after = guide.neighbor(goal, right, down);
      if (after) prepare(after); // The next click is then faster.
    } catch (error) {
      if (!wanted()) return;
      goal = start;
      problem.textContent = error.message;
    }
    if (wanted()) {
      now.classList.remove("busy");
      showGoal();
    }
  }

  /** Why a file of the movie could not be shown, until it was shown that way. */
  /** @type {Map<string, string>} */ const failed = new Map();
  const fileKey = ({ run, step }) => `${run}|${step}`;
  /** Files that turned out to have no data when they were shown. */
  const empty = new Set();
  /** The time that is shown without data, if there is one. */
  /** @type {null | { run: string, step: number }} */ let blank = null;
  /** A map that is shown while the list of variables is still that of another file. */
  /** @type {any} */ let unsettled = null;
  /** @type {any} */ let settling;

  /** Load a map for the movie. What goes wrong is told when its turn comes. */
  async function prepare(next) {
    if (guide.isMissing(next)) return;
    const others = leads(panel) ? prepareFollowers(next) : null;
    try {
      await frame(next);
    } catch (error) {
      failed.set(fileKey(next), error.message);
      tellPlayer();
    }
    await others;
  }

  /** Go to a file of the movie. Without data, the map says so, and nothing is left out. */
  async function visit(next) {
    if (!next) return;
    goal = next;
    if (!map) return; // It goes there once it is made.
    const mine = ++travels;
    const wanted = () => mine === travels && current();
    showGoal();
    now.classList.add("busy");
    problem.textContent = "";
    let reason = guide.isMissing(next)
      ? "This file is not available. It may come later, or the provider does not have it."
      : (failed.get(fileKey(next)) ?? "");
    failed.delete(fileKey(next)); // The next time, it is tried again.
    let found = null;
    if (!reason) {
      try {
        found = await frame(next);
        if (!found) reason = `${field.variable} ${field.level} is not in this file.`;
      } catch (error) {
        reason = error.message;
      }
    }
    if (wanted() && leads(panel)) await prepareFollowers(next);
    if (!wanted()) return;
    if (found) arrive(found, true);
    else showBlank(next, reason);
    if (leads(panel)) follow(next);
    now.classList.remove("busy");
    showGoal();
  }

  function showBlank(next, reason) {
    blank = { run: next.run, step: next.step };
    empty.add(fileKey(next));
    map.setBlank(reason);
    const valid = utc(validTime(next.run, next.step));
    // The run is that of the first model.
    const which = panel.rival ? "" : `Run ${next.run} UTC   F${pad(next.step)}   `;
    caption.textContent = `${caption.textContent?.split("\n")[0]}\n${which}Valid ${valid} UTC   No data`;
    remark.textContent = "";
    if (leads(panel)) guide.showBlank(blank);
    player.update();
    draw();
  }

  /** Make the list of variables fit the map, once the movie or the slider rests. */
  function settle() {
    clearTimeout(settling);
    settling = setTimeout(() => {
      if (!unsettled || blank || !current() || !leads(panel) || player.playing()) return;
      const next = unsettled;
      unsettled = null;
      guide.show({ ...next, field: next.found });
    }, 400);
  }

  const player = moviePlayer({
    // The files that are chosen in the grid.
    frames: () => (map && !figured() && leads(panel) ? guide.frames() : []),
    now: () => blank ?? { run: file.run, step: file.step },
    load: prepare,
    show: visit,
    isMissing: (item) => guide.isMissing(item) || empty.has(fileKey(item)) || failed.has(fileKey(item)),
    isReady: (item) => has(item) && followersHave(item),
    isLoading: (item) => isLoading(item) || followersLoad(item),
    // For one valid time or lead time, it is the run that changes.
    byRun: () => ["valid", "lead"].includes(guide.stage()),
    paused: settle,
    space: () => ({
      used: [...frames.values()].reduce((sum, { size }) => sum + size, 0),
      most: space.most,
      room: sizesOf().length ? room() : Infinity,
    }),
    // A map of an ensemble can need the files of all members, so these wait for the button.
    ahead: isStamps ? undefined : { room, keyOf: frameKey, lanes: () => Math.max(1, Math.floor(4 / panels.length)) },
  });

  /** The user has chosen other files in the grid. */
  const movie = {
    choose(anchor) {
      player.pause();
      failed.clear();
      if (anchor.run !== goal.run || anchor.step !== goal.step) visit(anchor);
      player.update();
    },
    update: () => player.update(),
  };
  let loading = true;
  panel.view = {
    ...{ kindChanged, draw, visit, prepare, has, isLoading, player, movie, restart, restyle, relayer, styleLayers: () => styleLayers() },
    mapped: () => mapping,
    map: () => map,
    /** Where the switch between the map and the figure goes: below the one that is shown. */
    under: () => stage.querySelector(stage.classList.contains("figured") ? ".figure-view .under" : ".map-view .under"),
    goal: () => goal,
    scope,
    files: () => guide.frames(),
    /** The file and the field for a time, to subtract them from those of another model. */
    source: async (time) => {
      if (!blank && time.run === file.run && time.step === file.step) return request;
      const found = await frame(time);
      if (!found) throw new Error(`${file.model} does not have this variable for this time.`);
      return found.request;
    },
    /** Whether it can go to another file, now or once its first map is there. */
    isReady: () => Boolean(map) || loading,
    /** Have the arrows and the movie, or leave them to another panel. */
    lead: (on) => {
      if (arrowPad) arrowPad.hidden = !on;
      if (!on) player.update();
      else if (arrowPad) showGoal();
    },
    /** Another panel has changed the unit of its quantity. */
    useUnit: (kind, unit) => {
      if (shown?.kind !== kind) return;
      if (!panel.rival) palette.convertLimits(unit); // The others have the limits of the first model.
      showNewUnits();
    },
  };

  /**
   * Show another file on the same map.
   * @param {any} next
   * @param {boolean} quick whether to leave the list of variables as it is for now
   */
  function arrive(next, quick = false) {
    ({ file, field, winds, request, asked } = next);
    blank = null;
    empty.delete(fileKey(file));
    // A file without this level must not turn the barbs off for all that come after it.
    if (look.barbs !== "same" && !panel.rival && next.level) look.barbs = next.level;
    remark.textContent = next.note ?? "";
    loaded = new Map(next.parts);
    const { original } = map;
    const { cmap, vmin, vmax, hideBelow, suggested } = original;
    // With the same colors, the maps can be compared. The map before may have shown something else.
    const isSame = map.change === mode() && !original.flat;
    const data = isSame ? { ...next.data, cmap, vmin, vmax, hideBelow, suggested } : next.data;
    if (!isSame) colorMapsOf().then((kinds) => palette.fillColors(kinds, data.cmap, data.suggested));
    map.change = mode();
    map.original = data;
    map.valid = validTime(file.run, field.lead ?? file.step);
    const moved = map.setData(data);
    if (leads(panel)) guide.show({ ...next, field: next.found }, quick);
    unsettled = quick ? next : null;
    if (quick) settle();
    player.update();
    fillBarbs();
    caption.textContent = data.title;
    showUnits();
    shown = map.data;
    if (moved) {
      fitShape();
      showLines();
    } else {
      showTrack(); // The storm is at another place by then.
    }
    paint();
    for (const kind of Object.keys(OVERLAYS)) overlay(kind);
    showBarbs();
    draw();
  }

  const caption = el("p", { className: "title" });
  /** @type {any} */ let mapView;
  const parts = scaleParts();

  /** The grid marks the file of the analysis too, or that of the run before. */
  function tellOther() {
    if (!leads(panel)) return;
    const { other } = map.original;
    const names = { analysis: "Analysis", error: "Analysis", change: "Previous run" };
    const name = names[mode()];
    guide.useOther(name && !blank && map.change !== null ? (other ?? null) : null, name ?? "");
  }

  /** Color the interactive map. */
  async function paint() {
    tellOther();
    const colorMaps = await colorMapsOf();
    const { cmap, reverse, vmin, vmax } = colorsOf();
    const style = { reverse, vmin: numberOf(vmin), vmax: numberOf(vmax) };
    try {
      paintMap(map, colorMaps, { cmap: cmap || map.data.cmap, ...style }, parts);
      problem.textContent = "";
    } catch (error) {
      problem.textContent = error.message;
    }
  }

  let loaded = new Map();
  /** How many layers of a file are on their way. */
  /** @type {WeakMap<object, number>} */ const waits = new WeakMap();
  function wait(mine, text) {
    waits.set(mine, (waits.get(mine) ?? 0) + 1);
    busy(text);
  }
  function arrived(mine) {
    const left = (waits.get(mine) ?? 1) - 1;
    waits.set(mine, left);
    if (!left && mine === loaded && current()) busy("");
  }

  /** Say what the faint layers are, if there are some. */
  function tellFaint() {
    const contours = [...FAINT].map((kind) => map.contours.get(`${kind} behind`)).filter(Boolean);
    const words = [contours.length && "dashed contours", map.faintWind && "wind barbs"].filter(Boolean).join(" and ");
    faintNote.textContent = words && `The faint ${words} are those of the run ${(contours[0] ?? map.faintWind).of}.`;
  }

  /** Show or hide contours, and those `behind` a difference; they are only made when somebody asks for them. */
  async function overlay(kind, behind = false) {
    if (!behind && FAINT.has(kind)) overlay(kind, true);
    if (kind === "fires") fireNote.textContent = "";
    const name = behind ? `${kind} behind` : kind;
    const put = (contours) => {
      map.setContours(name, contours && { ...contours, faint: behind });
      tellFaint();
    };
    if (!look.overlays.has(kind) || (behind && !isDifference())) {
      put(null);
      return;
    }
    const mine = loaded; // Another file has others.
    if (!mine.has(name)) mine.set(name, ask("contours", { ...layered(request, behind), kind }));
    wait(mine, `Getting ${OVERLAYS[kind].toLowerCase()}…`);
    try {
      const contours = await mine.get(name);
      if (mine !== loaded) return;
      if (look.overlays.has(kind)) {
        put(contours);
        if (kind === "fires") fireNote.textContent = contours.note;
      }
    } catch (error) {
      mine.delete(name);
      if (mine !== loaded) return;
      put(null);
      if (current()) problem.textContent = error.message;
    } finally {
      arrived(mine);
    }
  }

  /** Show or hide wind barbs on the interactive map, and those `behind` a difference. */
  async function showBarbs(behind = false) {
    if (!behind) showBarbs(true);
    const chosen = wind();
    styleLayers();
    const put = (data) => {
      map.setBarbs(data, behind);
      tellFaint();
    };
    if (!chosen || (behind && !isDifference())) {
      put(null);
      return;
    }
    const key = `wind ${chosen.level}${behind ? " behind" : ""}`;
    const mine = loaded;
    if (!mine.has(key)) mine.set(key, ask("barbs", { ...layered(request, behind), barbs: chosen }));
    wait(mine, "Getting the wind…");
    try {
      const data = await mine.get(key);
      if (mine !== loaded) return;
      if (wind() === chosen) put(data);
    } catch (error) {
      mine.delete(key);
      if (mine !== loaded) return;
      put(null);
      if (current()) problem.textContent = error.message;
    } finally {
      arrived(mine);
    }
  }

  if (winds.length) {
    height = await ask("windLevel", request).then(({ level }) => level, () => "");
    if (!current()) return;
    fillBarbs();
  }
  await go();
  loading = false;
  // The first panel may have gone on in the meantime.
  if (current() && !leads(panel) && (goal.run !== begun.run || goal.step !== begun.step)) visit(goal);
}

/** The coasts and borders of the last maps, because many panels need the same. */
/** @type {Map<string, Promise<any>>} */ const knownLines = new Map();
function linesOnce(key, request) {
  let answer = knownLines.get(key);
  if (!answer) {
    answer = ask("base", request);
    knownLines.set(key, answer);
    answer.catch(() => knownLines.delete(key));
    if (knownLines.size > 6) knownLines.delete([...knownLines.keys()][0]);
  }
  return answer;
}

/** Buttons in the corner of a map. */
function zoomButtons(map) {
  const button = (text, title, onclick) => {
    const made = el("button", { title, onclick }, text);
    made.setAttribute("aria-label", title);
    return made;
  };
  return el(
    "div",
    { className: "zoom" },
    button("+", "Zoom in", () => map.zoomAt(1.6)),
    button("−", "Zoom out", () => map.zoomAt(1 / 1.6)),
    button("⟲", "Reset the view", () => map.home()),
  );
}
