// @ts-check
/* global LAYERS, look, datePicker, moveDay, showBulk, bulkTold, count, fieldName, usual, COMMON, pointsChanged, samePlace, usePlaces */
/* global space, panels, active:writable, chooser:writable, openPanels, panelTabs, startPanel, continuePanel, fieldIn, loseFields */
/* global canPick, nextPick, pickedFiles, pickKind, pickKinds, askSave, saveChoice */
/* global modelList, fieldMenu, fieldItems, usePins, icon, LINKED */
/* global useModels, fillCompareBar, compareBar, rivalMenus, startRivals */
/* global ensemblesOf, useMembers, fillMemberBar, memberBar */
/* global hasPlaces, placesButton, fillPlaces, refreshPlaces */
/* global showStorms, stormPlace, fillStrip, whyNoFiles, stormOption, stormAt, describeStorm */
// The page of one application, whose name is in the element #app. It asks extension.ts, which asks python/server.py.
"use strict";

/** @type {any} */
const vscode = /** @type {any} */ (globalThis).acquireVsCodeApi();
const app = /** @type {HTMLElement} */ (document.getElementById("app"));

// --- Questions to Herbie ---------------------------------------------------

let lastId = 0;
const waiting = new Map();

function ask(method, params, onEvent) {
  return new Promise((resolve, reject) => {
    const id = ++lastId;
    waiting.set(id, { resolve, reject, onEvent });
    vscode.postMessage({ type: "ask", id, method, params });
  });
}

// --- State -----------------------------------------------------------------

const state = {
  /** @type {"explore" | "compare" | "ensemble" | "plume" | "series" | "sounding" | "section" | "heat" | "fires" | "storms" | "bulk"} */
  view: /** @type {any} */ (app.dataset.app),
  /** @type {{ id: string, title: string }[]} */ apps: [],
  /** @type {any[]} */ models: [],
  /** @type {string[]} */ pinned: [],
  /** Pinned variables and specialized plots; null for the first ones. */
  /** @type {null | string[]} */ pinnedFields: null,
  /** The places that the user has saved. */
  /** @type {{ name: string, lat: number, lon: number }[]} */ places: [],
  /** The storm of Hurricanes & Typhoons. */
  /** @type {any} */ storm: null,
  stormYear: 0,
  /** For Wildfires, the year in which the fires of its list began, or 0 for those that burn now. */
  fireYear: 0,
  /** Whether the user has agreed to download best tracks. */
  stormsOk: false,
  /** Whether the storm was chosen just now. */
  newStorm: false,
  /** Which files of the grid are chosen: one, those of its run, or those with its valid or lead time. */
  /** @type {"one" | "run" | "valid" | "lead"} */ stage: "one",
  /** The box that was clicked. */
  /** @type {null | { run: string, step: number }} */ anchor: null,
  /** The layers of the maps, if the user has changed them. */
  /** @type {any} */ layers: null,
  /** Whether the grid leaves out lead times between every sixth hour. */
  thinned: false,
  model: "HRRR",
  /** Options by model, so that they are still there after switching back. */
  /** @type {Record<string, any>} */ options: {},
  /** "any" takes each file from the first provider that has it. */ provider: "any",
  /** @type {string[]} The providers of the model, once the grid has told them. */ providers: [],
  date: "",
  /** Whether the user chose the date. If not, it is the newest one of the model. */
  picked: false,
  /** How many days the grid shows, or 0 for as many as suit the model. */
  daysShown: 0,
  /** How many hours the grid shows instead of days, or 0; and the hour of the day when they end, or null for the newest. */
  ...{ hoursShown: 0, /** @type {number | null} */ hourEnd: null },
  /** The day and the number of days in the grid of an application that finds its files itself, if the user has chosen them. */
  ...{ gridDate: "", gridDays: 0 },
  steps: "",
  /** Whether the grid of files is unfolded. */
  gridOpen: true,
  token: 0,
  /** @type {Map<string, any>} */ rows: new Map(),
  /** @type {any} */ chosen: null,
  /** The field last chosen, to choose the same one in the next file. */
  /** @type {any} */ field: null,
  /** The specialized plot last chosen, and the thresholds that the user has changed. */
  /** @type {Record<string, any>} */ limits: {},
  /** For Wildfires, these are its fires; the other applications share theirs. */
  /** @type {{ name: string, lat: number, lon: number }[]} */ points: [],
  series: { mode: "run", runs: 1, every: 1, steps: "", start: "", end: "", reach: 200, lineBarbs: true,
    speed: 1, loop: true, layers: LAYERS },
  /** The other models of Compare Models, which of their runs to use, and whether another time will do. */
  /** For Ensemble Maps, it has the members, and whether to show the spread. */
  /** @type {{ models: null | string[], runs: string, closest: boolean, difference: boolean, members: null | number[], spread: boolean, skip?: number }} */
  compare: { models: null, runs: "same", closest: true, difference: false, members: null, spread: true },
  sounding: { point: 0, every: 50, now: false },
  /** @type {any} */ section: { from: null, to: null, shade: "speed", lines: "theta", barbs: true, freezing: true, top: 200, every: 50, skip: 1 },
};

const isFires = state.view === "fires";
const isStorms = state.view === "storms";
const isCompare = state.view === "compare";
/** Whether the application shows the grid of runs, and maps below it. */
/** Ensemble Maps, and Ensemble Time Series. */
const isStamps = state.view === "ensemble";
/** Gridded Point Forecast. */
const isHeat = state.view === "heat";
const isPlume = state.view === "plume";
const isEnsemble = isStamps || isPlume;
/** Whether the other panels show the variable of the first one, of another model or member. */
const hasRivals = isCompare || isStamps;
const hasGrid = ["explore", "compare", "ensemble"].includes(state.view) || isStorms;
/** The grid is on top of the page. It opens by itself only where a file must be chosen first. */
state.gridOpen = false;
if (isStorms) {
  state.model = "GFS"; // A global model.
}

if (isFires) state.series.layers = { ...LAYERS, overlays: ["fires"] };
if (isEnsemble) state.model = "GEFS";
// All lead times of all members would be thousands of files.
if (isPlume) state.series.steps = "0-120/6";
if (isHeat) state.series.steps = "0-48/3";

/** What the applications have in common. */
const shared = () => ({
  model: state.model,
  // The products with members mean nothing for the other applications.
  ...(isEnsemble ? { ensembleOptions: state.options } : { options: state.options }),
  day: state.picked || (isStorms && state.storm) ? state.date : "",
  ...(isFires ? {} : { points: state.points }),
});

/** Keep the choices, for the next time and for the other applications. */
const remember = () => {
  refreshPlaces();
  vscode.postMessage({
    type: "remember",
    // Most other models have no members, so the next application keeps its own.
    shared: isEnsemble ? { ...shared(), model: undefined } : shared(),
    own: {
      ...{ daysShown: state.daysShown, hoursShown: state.hoursShown, gridDays: state.gridDays, field: state.field, limits: state.limits, layers: state.layers },
      // The valid times are for today, so they start anew.
      series: { ...state.series, start: "", end: "" },
      ...(isFires ? { points: state.points, fireYear: state.fireYear } : {}),
      ...(state.view === "section" ? { section: state.section } : {}),
      ...(hasRivals || isHeat ? { compare: state.compare } : {}),
      ...(isEnsemble ? { model: state.model } : {}),
      ...(isStorms
        ? {
            ...{ model: state.model, storm: state.storm, stormYear: state.stormYear, stormsOk: state.stormsOk },
            stormDay: state.date,
          }
        : {}),
    },
  });
};

/** Keep the layers of a map for the next time. */
function keepLayers(from) {
  const names = [...Object.keys(LAYERS), "track"];
  state.layers = { ...Object.fromEntries(names.map((name) => [name, from[name]])), overlays: [...from.overlays] };
  remember();
}

/** Take what another application gives, or the last one that was used. */
function takeOver({ shared: given, at, point }) {
  if (isStorms) {
    // It keeps its own date, and its own model unless the user comes from a file.
    given = { ...given, day: undefined, model: at && given.model };
  }
  if (isEnsemble) given = { ...given, model: at && given.model };
  if (given.model && state.models.some((item) => item.name === given.model)) {
    if (given.model !== state.model) {
      Object.assign(state, { provider: "any", providers: [], steps: "", gridDate: "" });
      loseFields();
    }
    state.model = given.model;
  }
  Object.assign(state.options, isEnsemble ? given.ensembleOptions : given.options);
  if (given.day !== undefined) setDate(given.day);
  if (!isFires) {
    for (const item of [...(given.points ?? []), ...(point ? [point] : [])]) {
      if (!state.points.some((other) => samePlace(other, item))) state.points.push(item);
    }
  }
  if (at) Object.assign(series, { wanted: at.run, step: at.step });
  if (at && hasGrid && !isStorms) setDate(at.run.slice(0, 10));
  if (point) {
    const index = state.points.findIndex((other) => samePlace(other, point));
    Object.assign(state.sounding, { point: index, now: true });
  }
}
const model = () => state.models.find((item) => item.name === state.model);
const today = () => new Date().toISOString().slice(0, 10);
/** The archives begin at different times; this is for models that do not say when. */
const firstDay = () => {
  const first = model().firstRun ?? "1979-01-01";
  // Forecasts from before a storm began are interesting too.
  return isStorms && state.storm ? [first, moveDay(state.storm.first, -7)].sort()[1] : first;
};
/** The day to begin with, which is long ago for an archive that is always months behind. */
const newestDay = () => [model().newestRun ?? lastDay(), lastDay()].sort()[0];
const lastDay = () =>
  [model().lastRun ?? today(), today(), ...(isStorms && state.storm ? [state.storm.last] : [])].sort()[0];

/** Look at a day, or without one at the newest of the model. */
function setDate(day = "") {
  state.picked = day !== "" && day >= firstDay() && day < lastDay();
  state.date = state.picked ? day : newestDay();
}

const pad = (number) => String(number).padStart(3, "0");

function optionsOf(name) {
  const usual = isEnsemble ? state.models.find((item) => item.name === name)?.ensemble.options : {};
  const chosen = { ...usual, ...state.options[name] };
  const product = state.models.find((item) => item.name === name)?.options.find((option) => option.joins);
  if (product) chosen.product = productOf(product, chosen.product);
  return Object.fromEntries(
    Object.entries(chosen).filter(([, value]) => value !== "" && value !== null),
  );
}

/**
 * The product that is used, such as "prs+sfc" for two that are used together. A bulk
 * download has the files of one product.
 */
function productOf(option, chosen) {
  const value = chosen || option.default;
  if (state.view !== "bulk" || !String(value).includes("+")) return value;
  return chosen ? value.split("+")[0] : option.single;
}

/** The products after a click on one of them. Only those that fit together can be used at once. */
function toggleProduct(joins, now, value) {
  const used = now.split("+");
  if (used.includes(value)) return used.length > 1 ? used.filter((one) => one !== value).join("+") : now;
  const join = joins.find((group) => [value, ...used].every((one) => group.includes(one)));
  return join ? join.filter((one) => one === value || used.includes(one)).join("+") : value;
}

const options = () => optionsOf(state.model);

function fileOf(run, step) {
  // With "any provider", use the one that was found to have the file.
  const found = state.rows.get(run)?.where?.[step];
  return {
    model: state.model,
    options: options(),
    provider: found ?? state.provider,
    run,
    step,
    ...(isStamps ? { member: "mean" } : {}),
    ...(model().packed ? { packed: true } : {}),
  };
}

// --- Page ------------------------------------------------------------------

/** The banner has the model and the files that are used, in one button. Its panel is the same in every application. */
const banner = /** @type {HTMLElement} */ (document.querySelector("header"));
/** What the chosen model has to choose from, such as its products. */
const form = el("div", { className: "options" });
const about = el("p", { className: "about" });
const status = el("p", { className: "status", role: "status" });
const scroller = el("div", { className: "scroller" });
const detail = el("section", { className: "detail" });

const modelBox = modelList({
  models: () => state.models,
  pinned: () => state.pinned,
  current: () => state.model,
  choose: (name) => choose(name),
  pin: (name, pinned) => vscode.postMessage({ type: "pin", name, pinned }),
});

/**
 * Which model and files make the pictures. Like the field of a date picker, all of it is one
 * button that opens the panel to choose them, and closes it again at the same place.
 */
const modelText = el("span", { className: "model-text" });
const usedText = el("span", { className: "used-text" });
const foldAction = el("span", { className: "fold-action" });
const gridIcon = el("span", { className: "grid-icon" }, ...Array.from({ length: 9 }, () => el("i")));
gridIcon.setAttribute("aria-hidden", "true");
/**
 * Make the icon look like the files in the grid: a box, a row, a column, a diagonal or all.
 * @param {"none" | "one" | "run" | "lead" | "valid" | "all"} shape
 */
const setIcon = (shape) => (gridIcon.dataset.shape = shape);
const fold = el(
  "button",
  // There is nothing to choose before the models are known.
  { className: "fold", hidden: true, onclick: () => (state.gridOpen ? closeFiles() : openFiles()) },
  ...[gridIcon, el("span", { className: "fold-text" }, modelText, usedText), foldAction],
);
fold.setAttribute("aria-controls", "files");
fold.setAttribute("aria-haspopup", "dialog");
const gridControls = el("div", { className: "controls" });
const files = el("section", { id: "files", className: "files", ariaLabel: "Model and files", role: "dialog", tabIndex: -1 });
/** Dims the application while files are chosen. A click there is like "Done". */
const shade = el("div", { className: "files-shade", onclick: () => closeFiles() });
shade.addEventListener("wheel", (event) => event.preventDefault(), { passive: false });
/** The name of the application, below the logo. */
const heading = el("h1");
banner.prepend(el("div", { className: "brand" }, ...banner.querySelectorAll(".logo"), heading));
/** The buttons for what is on the right: the saved places, and sources and info. */
const tools = el("div", { className: "tools" });
banner.append(el("div", { className: "bar" }, fold), tools);
// What stays in view while scrolling must fit below the banner.
new ResizeObserver(() =>
  document.documentElement.style.setProperty("--banner", `${banner.offsetHeight}px`),
).observe(banner);

function showFiles() {
  const nothing = isStorms && !state.storm;
  const open = state.gridOpen && !nothing;
  fold.setAttribute("aria-expanded", String(open));
  // A bulk download chooses its files on the page, and the grid only shows them.
  const what = state.view === "bulk" ? "Choose Model" : "Choose Data";
  foldAction.textContent = open ? "Done ▴" : `${what} ▾`;
  fold.title = open ? "Close this (Escape)" : "Choose the model, its product, and the files";
  fold.hidden = nothing;
  files.hidden = shade.hidden = !open;
  // The keyboard cannot go to what is behind it.
  for (const part of app.children) /** @type {HTMLElement} */ (part).inert = open && ![files, shade, drawer].includes(/** @type {any} */ (part));
}

function openFiles() {
  state.gridOpen = true;
  showFiles();
  modelBox.show();
  gridNeeded();
  markNow();
  const cell = /** @type {HTMLElement | null} */ (scroller.querySelector('td[tabindex="0"]'));
  (cell ?? files).focus();
}

function closeFiles() {
  state.gridOpen = false;
  showFiles();
  fold.focus({ preventScroll: true });
}

function build() {
  setDrawer(false);
  heading.textContent = state.apps.find((item) => item.id === state.view)?.title ?? "";
  tools.replaceChildren(...(hasPlaces() ? [placesButton()] : []), infoButton());
  const told = el("div", { className: "files-told" }, status, stageBar, clickHint);
  const right = el("div", { className: "of-files" }, el("div", { className: "files-top" }, gridControls, told), scroller, legend());
  files.replaceChildren(el("div", { className: "of-model" }, modelBox.element, form), right);
  app.replaceChildren(
    ...[about, shade, files],
    ...(isStorms ? [stormPlace] : isCompare || isHeat ? [compareBar] : isStamps ? [memberBar] : []),
    ...[hasGrid ? detail : pointView, drawer],
  );
  buildForm();
  if (state.view === "bulk") showBulk(pointView);
  else if (!hasGrid) showPoints(pointView);
  else if (isStorms) showStorms();
  else if (gridKey !== gridNow()) loadGrid();
  else fillLegend();
  if (hasGrid) tellUsed();
}

// --- Files that are used -----------------------------------------------------

/**
 * The files that the application uses, if it does not choose them in the grid.
 * @type {null | { has: (run: string, step: number) => boolean, date: string, days: number, one?: { run: string, step: number } }}
 */
let used = null;

/** Most days that the grid shows for the files of a time series or a bulk download. */
const MOST_DAYS = 7;

/** Tell which files are used, in the banner and in the grid. */
function useFiles(text, next, shape = /** @type {Parameters<typeof setIcon>[0]} */ ("none")) {
  // The days that the user looks at stay, unless the files are at another time.
  if (next && (next.date > state.gridDate || next.date <= moveDay(state.gridDate || next.date, -gridSpan().days))) state.gridDate = "";
  used = next;
  setIcon(shape);
  usedText.textContent = text;
  gridNeeded();
}

/** Whether a click chose runs that are in the grid. It must not move away from the mouse then. */
const inGrid = (names) => Boolean(state.anchor) && names.every((name) => state.rows.has(name));

/** The files of a list of runs, each with its lead times. */
function useRuns(runs) {
  const steps = new Map(runs.map(([run, hours]) => [run, new Set(hours)]));
  const names = [...steps.keys()].sort();
  if (!names.length) {
    useFiles("No files fit these times.", null);
    return;
  }
  const [first, last] = [names[0], names[names.length - 1]];
  const hours = [...new Set(runs.flatMap(([, list]) => list))].sort((a, b) => a - b);
  const total = runs.reduce((sum, [, list]) => sum + list.length, 0);
  const which = names.length === 1 ? `Run ${last} UTC` : `${count(names.length, "run")}, ${first} to ${last} UTC`;
  const times = hours.length === 1 ? `F${pad(hours[0])}` : `F${pad(hours[0])} to F${pad(hours[hours.length - 1])}`;
  const span = Math.round((Date.parse(last.slice(0, 10)) - Date.parse(first.slice(0, 10))) / 864e5) + 1;
  const hidden = span > MOST_DAYS ? `; the grid shows the last ${MOST_DAYS} days` : "";
  const valids = new Set(runs.flatMap(([run, list]) => list.map((step) => validTime(run, step).getTime())));
  const shape = total === 1 ? "one" : names.length === 1 ? "run" : hours.length === 1 ? "lead" : valids.size === 1 ? "valid" : "all";
  const text = `${which} · ${times} · ${count(total, "file")}${hidden}`;
  const next = {
    has: (run, step) => Boolean(steps.get(run)?.has(step)),
    // More clicks on a box compare it with other runs, so some of those before are there too.
    ...(used && (series.picked || inGrid(names))
      ? { date: gridSpan().date, days: used.days }
      : { date: last.slice(0, 10), days: Math.min(MOST_DAYS, canPick() ? Math.max(3, usualDays(), span) : span) }),
  };
  useFiles(text, next, shape);
}

const oneFile = ({ run, step }) => {
  const valid = validTime(run, step);
  return `Run ${run} UTC · F${pad(step)} · valid ${utc(valid)} UTC (${fromNow(valid)})`;
};

/** Tell about the one file of a map or a skew-T. */
function useOne(one) {
  const has = (run, step) => run === one.run && step === one.step;
  const days = used && inGrid([one.run]) ? { date: gridSpan().date, days: used.days } : { date: one.run.slice(0, 10), days: Math.max(3, usualDays()) };
  useFiles(oneFile(one), { has, one, ...days }, "one");
}

/**
 * The files that are chosen in the grid, in the order of a movie. Those that are not
 * available are there too, so that nobody wonders where their time is.
 */
function framesOf(stage = state.stage) {
  if (!state.anchor) return [];
  const { run, step } = state.anchor;
  if (stage === "one") return [{ run, step }];
  if (stage === "run") {
    const cells = state.rows.get(run)?.cells ?? {};
    const steps = Object.keys(cells).map(Number);
    return steps.sort((a, b) => a - b).map((hours) => ({ run, step: hours }));
  }
  const valid = validTime(run, step).getTime();
  const stepOf = (name) => (stage === "lead" ? step : (valid - validTime(name, 0).getTime()) / 36e5);
  return [...state.rows]
    .map(([name, { cells }]) => ({ run: name, step: stepOf(name), cells }))
    .filter((item) => item.cells?.[item.step])
    .map(({ run: name, step: hours }) => ({ run: name, step: hours }))
    .sort((a, b) => (a.run < b.run ? -1 : 1));
}

const sameFile = (a, b) => a.run === b.run && a.step === b.step;

const isMissing = ({ run, step }) => state.rows.get(run)?.cells?.[step] === "missing";

/** The time on the map now, which can be one without a file. */
const shownNow = () => state.chosen?.at ?? state.chosen?.file;

/** The same for the files that were clicked in the grid. */
function tellUsed() {
  tellFiles();
  const { other } = state;
  if (other && state.chosen) usedText.textContent += ` · ${other.name.toLowerCase()}: ${other.run} F${pad(other.step)}`;
  usedText.title = usedText.textContent ?? ""; // It can be too long for the button.
}

function tellFiles() {
  tellClicks();
  const file = shownNow();
  const list = framesOf();
  const isOne = state.stage === "one" || !list.length;
  setIcon(!file ? "none" : isOne ? "one" : state.stage);
  if (!file || isOne) {
    usedText.textContent = file ? oneFile(file) : "No file is chosen yet.";
    return;
  }
  const [first, last] = [list[0], list[list.length - 1]];
  const valid = validTime(file.run, file.step);
  const gone = list.filter(isMissing).length;
  const without = gone ? `, ${gone.toLocaleString()} not available` : "";
  if (state.stage === "run") {
    usedText.textContent = `Run ${file.run} UTC · F${pad(first.step)} to F${pad(last.step)} · ${count(list.length, "file")}${without} · the map shows F${pad(file.step)}`;
    return;
  }
  const same = state.stage === "lead" ? `F${pad(file.step)} of every run` : `Valid ${utc(valid)} UTC (${fromNow(valid)})`;
  usedText.textContent = `${same} · ${count(list.length, "run")} from ${first.run} to ${last.run}${without} · the map shows ${file.run}`;
}

/** Load the grid if it is open and shows something else, or mark the used files in it. */
function gridNeeded() {
  if (hasGrid || !state.gridOpen) return;
  // The application may have chosen another day.
  if (controlled !== JSON.stringify(gridSpan())) fillGridControls();
  if (used && gridKey !== gridNow()) loadGrid();
  else {
    markUsed();
    seeUsed();
  }
}

/** Scroll the grid to the newest run that is used, if none of its boxes is in view. */
function seeUsed() {
  const row = scroller.querySelector("td.chosen")?.closest("tr");
  const head = scroller.querySelector("thead");
  if (hasGrid || !row || !head) return;
  const inside = scroller.getBoundingClientRect();
  const { top, bottom } = row.getBoundingClientRect();
  const first = inside.top + head.offsetHeight;
  if (top < first || bottom > inside.bottom) scroller.scrollTop += top - first - 2 * row.offsetHeight;
}

function markUsed() {
  if (hasGrid) return;
  const one = used?.one;
  const cell = one && state.rows.get(one.run)?.elements.get(one.step);
  if (cell) {
    mark(cell);
    return;
  }
  for (const [run, { elements }] of state.rows) {
    for (const [step, box] of elements) {
      box.classList.toggle("chosen", Boolean(used?.has(run, step)));
    }
  }
  fillLegend();
}

/** What a box and more clicks on it choose, in this order. Each one is also a button above the grid. */
const STAGES = /** @type {const} */ ({
  one: ["Single file", "Only the file of the box"],
  run: ["Same run", "Every lead time of the run"],
  valid: ["Same valid time", "Every run with a forecast for the same time"],
  lead: ["Same lead time", "The same lead time of every run"],
});
/** @typedef {keyof typeof STAGES} Stage */

/** Says what is selected now, and how to change it. */
const clickHint = el("p", { className: "hint", role: "status" });
const stageButtons = Object.entries(STAGES).map(([stage, [name, title]]) => {
  const input = el("input", { type: "radio", name: "stage", onchange: () => (hasGrid ? setStage : pickKind)(/** @type {Stage} */ (stage)) });
  const text = el("span", {}, name);
  return { stage: /** @type {Stage} */ (stage), input, text, label: el("label", { title }, input, text) };
});
const stageBar = el("div", { className: "kinds stages", role: "radiogroup", ariaLabel: "Files to use" }, ...stageButtons.map(({ label }) => label));

/** Models with one lead time have the hours of the day side by side; the same lead time is then all there is. */
const isTimes = () => Boolean(scroller.querySelector("table.large"));
const stageName = (stage) => (stage === "lead" && isTimes() ? "All times" : STAGES[stage][0]);

/** What the next click on the same box chooses, without what has no other files. */
function nextStage() {
  const stages = /** @type {Stage[]} */ (Object.keys(STAGES));
  let next = stages.indexOf(state.stage);
  do next = (next + 1) % stages.length;
  while (next && framesOf(stages[next]).length < 2);
  return stages[next];
}

/** Choose the files that go with the box, by a click on it or with a button. */
function setStage(stage) {
  if (!state.anchor || !state.chosen) return;
  state.stage = stage;
  const now = state.rows.get(shownNow().run)?.elements.get(shownNow().step) ?? state.rows.get(state.anchor.run)?.elements.get(state.anchor.step);
  if (now) mark(now);
  tellUsed();
  guide.movie?.choose(state.anchor);
}

/** The files of a stage in words, such as "every lead time of run 2026-12-28 12:00 UTC". */
function wordsOfStage(stage) {
  const { run, step } = state.anchor;
  if (stage === "one") return `one file, F${pad(step)} of run ${run} UTC`;
  if (stage === "run") return `every lead time of run ${run} UTC`;
  if (stage === "valid") return `every run with a forecast for ${utc(validTime(run, step))} UTC`;
  return isTimes() ? "every time in the grid" : `F${pad(step)} of every run`;
}

/** Show above the grid what is selected, which other files there are, and what a click does. */
function tellClicks() {
  const kinds = /** @type {Stage[]} */ (hasGrid ? Object.keys(STAGES) : canPick() ? pickKinds() : []);
  const many = (stage) => (hasGrid ? framesOf(stage) : pickedFiles(stage)).length;
  const isChosen = Boolean(state.anchor && (hasGrid ? state.chosen : used));
  // A range of valid times is chosen on the page.
  const isRange = !hasGrid && state.view !== "section" && state.series.mode !== "run";
  const now = hasGrid ? (isChosen ? state.stage : null) : isRange || !used ? null : (series.picked?.kind ?? kinds[0]);
  stageBar.hidden = !kinds.length;
  for (const { stage, input, text, label } of stageButtons) {
    label.hidden = !kinds.includes(stage);
    text.textContent = stageName(stage);
    input.checked = stage === now;
    input.disabled = stage !== now && (!isChosen || isRange || (stage !== kinds[0] && many(stage) < 2));
  }
  if (state.view === "bulk") {
    clickHint.textContent = "";
    return;
  }
  const some = /\/(\d+)/.exec(state.series.steps)?.[1];
  const plume =
    isPlume && some ? ` Orange boxes are used: every ${some} hours, because each one is downloaded for all members. Change that under Lead times on the page.` : "";
  if (!isChosen || isRange || !now) {
    const one = hasGrid || ["sounding", "section"].includes(state.view);
    clickHint.replaceChildren(`Click a blue box to use ${one ? "that file" : "its run"}.${kinds.length ? " Then choose more files with the buttons." : ""}${plume} `);
    const near = hasGrid && nearestFile();
    if (near) clickHint.append(link("Use the file closest to now", () => pick(near)));
    return;
  }
  // A time series can use fewer lead times than the run has.
  const files = now === "one" || (!hasGrid && now === "run") ? "" : ` (${count(many(now), model().packed ? "forecast" : "file")})`;
  const next = hasGrid ? nextStage() : nextPick();
  clickHint.replaceChildren(
    ...["Selected: ", el("strong", {}, wordsOfStage(now) + files), ". "],
    next === now ? "Click another box to use that one." : `Click the same box again for “${stageName(next)}”.`,
  );
}

const pointView = el("section", { className: "points" });
/** What the grid was made for. */
let gridKey = "";
/** Days with about 12 rows, so that a model that runs every six hours fills the grid too. */
const usualDays = () => (isStorms ? 3 : ([2, 3, 5].find((days) => days * model().rowsPerDay >= 12) ?? MOST_DAYS));
/** The numbers of hours that the grid can show, without those too short for a run of the model. */
const hoursOffered = () => [1, 3, 6, 12, 24, 36, 48].filter((hours) => hours * model().runsPerDay >= 24);
/** Some hours until a time, if the user chose them for a model that has them. */
function hoursOf(date) {
  if (state.view === "bulk" || !hoursOffered().includes(state.hoursShown)) return {};
  const end = state.hourEnd === null ? "" : `${date} ${String(state.hourEnd).padStart(2, "0")}:00`;
  return { days: Math.ceil(state.hoursShown / 24), hours: state.hoursShown, end: end && Date.parse(`${end.replace(" ", "T")}Z`) <= Date.now() ? end : "" };
}
/** The time frame and lead times in the grid: those the user chose, or those around the used files. */
function gridSpan() {
  const date = hasGrid ? state.date : state.gridDate || (used?.date ?? state.date);
  const days = hasGrid ? state.daysShown || usualDays() : state.gridDays || (used?.days ?? 1);
  return { date, days, steps: state.view === "bulk" ? "" : state.steps, ...hoursOf(date) };
}
const gridNow = () => JSON.stringify([state.model, options(), state.provider, gridSpan()]);

/**
 * Open another application, with the same model, date and points.
 * @param {string} id
 * @param {{ at?: { run: string, step: number }, point?: { name: string, lat: number, lon: number } }} more
 *   the file that the user looked at, and a point to show at once
 */
function openApp(id, { at = undefined, point = undefined } = {}) {
  vscode.postMessage({ type: "openApp", app: id, shared: { ...shared(), points: state.points }, at, point });
}

/** @type {any} */ let key = null;

/** Show only what the grid has in its legend. */
function fillLegend() {
  tellClicks();
  for (const name of ["unknown", "chosen", "now", "valid-now"]) {
    key.querySelector(`.${name}`).parentElement.hidden = !scroller.querySelector(`td.${name}`);
  }
  key.querySelector(".gone").parentElement.hidden = !scroller.querySelector("td.missing.chosen");
}

function legend() {
  const item = (name, text, hidden = false) =>
    el("span", { hidden }, el("i", { className: `cell ${name}` }), text);
  // The last ones only show when the grid has such boxes.
  return (key = el(
    "p",
    { className: "legend" },
    item("available", "Available"),
    item("available local", "Downloaded"),
    item("missing", "Not available"),
    item("unknown", "Could not check", true),
    item("available chosen", "Used here", true),
    item("available chosen now", "On the map now", true),
    item("available other", "", true),
    item("missing chosen gone", "Used here, but not available", true),
    item("valid-now", "Closest to now", true),
  ));
}

function labeled(text, control, title = "") {
  return el("label", { title }, el("span", {}, text), control);
}

/** A box with a title around controls that belong together. */
function group(title, ...controls) {
  for (const control of controls) {
    // Without a label of its own, the title is also its name for screen readers.
    if (control.matches("select, input") && !control.ariaLabel) control.ariaLabel = title;
  }
  return el("fieldset", { className: "group" }, el("legend", {}, title), ...controls);
}

function select(choices, value, onchange) {
  const list = el("select", { onchange: () => onchange(list.selectedIndex) });
  choices.forEach(([text, item, title]) => {
    list.append(el("option", { textContent: text, title: title ?? "", selected: item === value }));
  });
  return list;
}

/** A list that only shows the name of what is chosen, one of `names`, and the descriptions once it is open. */
function shortSelect(list, names) {
  const name = el("span");
  const tell = () => (name.textContent = names[list.selectedIndex] ?? "");
  tell();
  list.addEventListener("change", tell);
  const shown = el("div", {}, name, el("span", { className: "arrow" }, "▾"));
  shown.setAttribute("aria-hidden", "true"); // Screen readers read the list itself.
  // The list is on top, but cannot be seen. Its menu can.
  return el("div", { className: "short-select" }, shown, list);
}

/** The controls for the options of a model, such as its product. */
function optionControls({ name: model, options }, change) {
  const chosen = state.options[model] ?? {};
  const controls = [];
  for (const option of options) {
    const title = option.help;
    // Such as "level_type" in Python.
    const words = option.name.replaceAll("_", " ");
    const text = words[0].toUpperCase() + words.slice(1);
    const value = chosen[option.name] ?? option.default;
    if (option.values) {
      const choices = option.values.map((item) => {
        const about = option.descriptions[String(item)];
        return [about ? `${item} — ${about}` : String(item), item, about];
      });
      if (option.default === null) choices.unshift(["(automatic)", null, ""]);
      for (const join of [...(option.joins ?? [])].reverse()) choices.unshift([`${join.join(" + ")} — Together`, join.join("+"), ""]);
      const list = select(choices, value, (i) => change(option.name, choices[i][1]));
      const names = choices.map(([, item]) => (item === null ? "automatic" : String(item)));
      controls.push(labeled(text, shortSelect(list, names), title));
    } else {
      const input = el("input", {
        value: value ?? "",
        placeholder: option.name === "storm" ? "13l" : "",
        onchange: () => change(option.name, input.value.trim()),
      });
      controls.push(labeled(text, input, title));
    }
  }
  return controls;
}

/** Most values of an option that all are in view. */
const MOST_CHIPS = 9;

/** One option of the chosen model, with its values side by side and the words about one of them. */
function optionRow(option, chosen, change) {
  const words = option.name.replaceAll("_", " ");
  const name = el("span", { className: "option-name", title: option.help }, words[0].toUpperCase() + words.slice(1));
  const values = option.default === null && option.values ? [null, ...option.values] : option.values;
  if (!values || values.length > MOST_CHIPS) {
    const [control] = optionControls({ name: state.model, options: [option] }, (key, value) => {
      change(key, value);
      about.textContent = option.descriptions?.[String(value)] ?? "";
    });
    const about = el("span", { className: "dim" }, option.values ? (option.descriptions[String(chosen[option.name] ?? option.default)] ?? "") : option.help);
    control.firstElementChild?.replaceWith(name);
    control.append(el("div", {}, ...[...control.children].slice(1), about));
    control.classList.add("option");
    return control;
  }
  const wordsOf = (value) => (value === null ? "Herbie chooses it" : (option.descriptions[String(value)] ?? ""));
  const now = () => (option.joins ? productOf(option, chosen[option.name]) : (chosen[option.name] ?? option.default));
  // Several products can be used at once, except for a bulk download.
  if (option.joins && state.view !== "bulk") return productRow(option, name, values, now, change);
  const about = el("span", { className: "dim" }, wordsOf(now()));
  const chips = values.map((value) => {
    const input = el("input", { type: "radio", name: `option-${option.name}`, checked: value === now(), onchange: () => (change(option.name, value), (about.textContent = wordsOf(value))) });
    const text = value === null ? "automatic" : String(value);
    // Point at one to read about it, before choosing it.
    return el("label", { title: wordsOf(value), onpointerenter: () => (about.textContent = wordsOf(value)), onpointerleave: () => (about.textContent = wordsOf(now())) }, input, text);
  });
  return el("div", { className: "option" }, name, el("div", {}, el("div", { className: "kinds", role: "radiogroup", ariaLabel: words }, ...chips), about));
}

/** The products of a model, of which some can be used together. */
function productRow(option, name, values, now, change) {
  const wordsOf = (value) => value.split("+").map((one) => `${one}: ${option.descriptions[one] ?? ""}`).join(" · ");
  const about = el("span", { className: "dim" });
  const chips = values.map((value) => {
    const input = el("input", { type: "checkbox", onchange: () => (change(option.name, toggleProduct(option.joins, now(), value)), tell()) });
    const chip = el("label", { onpointerenter: () => (about.textContent = wordsOf(value)), onpointerleave: () => tell() }, input, value);
    return { value, input, chip };
  });
  const tell = () => {
    const used = now().split("+");
    about.textContent = wordsOf(now());
    for (const { value, input, chip } of chips) {
      input.checked = used.includes(value);
      const fits = !input.checked && toggleProduct(option.joins, now(), value).includes("+");
      chip.title = fits ? `${wordsOf(value)}. Click to use it too` : wordsOf(value);
    }
  };
  tell();
  const pairs = option.joins.map((join) => join.join(" and ")).join(", or ");
  const hint = el("span", { className: "dim" }, `You can use ${pairs} together. Their variables are then in one list.`);
  return el("div", { className: "option" }, name, el("div", {}, el("div", { className: "kinds", role: "group", ariaLabel: "product" }, ...chips.map(({ chip }) => chip)), about, hint));
}

/** Write the model and what is chosen of it on the button in the banner. */
function tellModel() {
  const { name, description, options } = model();
  const chosen = state.options[name] ?? {};
  const badges = options.flatMap((option) => {
    const value = option.joins ? productOf(option, chosen[option.name]) : (chosen[option.name] ?? option.default);
    if ([null, undefined, ""].includes(value)) return [];
    // Products that are used together share one badge, with a link between them.
    const parts = option.joins ? value.split("+") : [String(value)];
    const title = parts.length > 1 ? `${parts.join(" and ")} are used together` : "";
    return [el("span", { className: "chosen-option", title }, ...parts.flatMap((part, i) => (i ? [icon(LINKED), part] : [part])))];
  });
  modelText.replaceChildren(el("strong", {}, name), ...badges, el("span", { className: "dim" }, description));
}

function buildForm() {
  const current = model();
  modelBox.fill();

  if (isCompare || isHeat) {
    useModels();
    fillCompareBar();
  }
  if (isStamps) {
    useMembers();
    fillMemberBar();
  }
  const chosen = (state.options[state.model] ??= {});
  if (isStorms) {
    key.hidden = !state.storm;
    if (current.options.some((option) => option.name === "storm")) chosen.storm = stormOption();
    if (state.storm) fillStrip();
  }
  const change = (name, value) => {
    chosen[name] = value;
    tellModel();
    refresh();
  };
  form.replaceChildren(
    el("h2", {}, current.name, current.origin ? el("span", { className: "badge", title: `Made by: ${current.originName}` }, current.origin) : "", el("span", { className: "dim" }, current.description)),
    ...current.options.map((option) => optionRow(option, chosen, change)),
  );
  tellModel();
  fillGridControls();
  showFiles();

  about.replaceChildren();
  if (current.lastRun || current.replacedBy) {
    about.append(
      el("strong", {}, current.lastRun ? `This model ended on ${current.lastRun}. ` : "This model has ended. "),
      current.replacedBy ? `Use ${current.replacedBy} instead. ` : "",
    );
  }
}

/** What the controls above the grid were made for. */
let controlled = "";
/** The controls above the grid, the same in every application. A bulk download has its own on the page. */
function fillGridControls() {
  if (state.view === "bulk") {
    gridControls.replaceChildren();
    return;
  }
  const now = gridSpan();
  controlled = JSON.stringify(now);
  /** Change what the grid shows. The files that are used stay, if a click in the grid does not choose them. */
  const change = (more) => {
    Object.assign(state, { hoursShown: more.hoursShown ?? state.hoursShown });
    if (more.hourEnd !== undefined) state.hourEnd = more.hourEnd;
    if (hasGrid) {
      if (more.date) setDate(more.date);
      if (more.date && isStorms) fillStrip();
      Object.assign(state, { daysShown: more.days ?? state.daysShown, steps: more.steps ?? state.steps });
      now.date = state.date;
      tellUntil();
      controlled = JSON.stringify(gridSpan());
      refresh();
      return;
    }
    Object.assign(state, { gridDate: more.date ?? now.date, gridDays: more.days ?? state.gridDays, steps: more.steps ?? state.steps });
    now.date = state.gridDate;
    remember();
    tellUntil();
    controlled = JSON.stringify(gridSpan()); // The controls have it already, and keep the keyboard.
    loadGrid();
  };
  const date = datePicker({
    ...{ text: "Date (UTC)", value: now.date, min: firstDay(), max: lastDay() },
    onchange: (day) => change({ date: day }),
  });
  const hours = hoursOffered();
  const days = [...new Set([1, 2, 3, 5, 7, now.days])].sort((a, b) => a - b);
  const spans = el("select", {
    onchange: () => {
      const [unit, n] = spans.value.split(" ");
      change(unit === "hours" ? { hoursShown: Number(n) } : { days: Number(n), hoursShown: 0, hourEnd: null });
    },
  });
  spans.append(
    el("optgroup", { label: "Hours" }, ...hours.map((n) => el("option", { value: `hours ${n}` }, count(n, "hour")))),
    el("optgroup", { label: "Whole days (UTC)" }, ...days.map((n) => el("option", { value: `days ${n}` }, count(n, "day")))),
  );
  spans.value = now.hours ? `hours ${now.hours}` : `days ${now.days}`;
  const ends = el("select", { onchange: () => change({ hourEnd: ends.value === "" ? null : Number(ends.value) }) });
  const until = labeled("Until (UTC)", ends, "When the hours end, on the chosen date");
  /** Offer the hours of the chosen date that have begun, if the grid shows hours. */
  const tellUntil = () => {
    const { date: day, hours: some, end } = gridSpan();
    until.hidden = !some;
    const isToday = day === today();
    const begun = isToday ? new Date().getUTCHours() : 23;
    const names = Array.from({ length: begun }, (_, i) => String(begun - i));
    ends.replaceChildren(
      el("option", { value: "" }, isToday ? "Now" : "End of day"),
      ...names.map((hour) => el("option", { value: hour }, `${hour.padStart(2, "0")}:00`)),
    );
    ends.value = end ? String(Number(end.slice(11, 13))) : "";
  };
  tellUntil();
  const steps = el("input", {
    ...{ value: now.steps, placeholder: "all", size: 10 },
    onchange: () => change({ steps: steps.value.trim() }),
  });
  gridControls.replaceChildren(group(
    "Files to show",
    date,
    labeled(
      "Time shown",
      spans,
      "How much to show: some hours until now or another time, or the chosen date and the days before it",
    ),
    until,
    labeled("Lead times (h)", steps, "Hours, for example 0-48/3 or 0, 6, 12"),
    labeled("Provider", el("select", { id: "provider" })),
  ));
  if (state.providers.length) fillProviders(state.providers);
}

function link(text, onclick, title = "") {
  return el("button", { className: "link", onclick, title }, text);
}

function fillProviders(names) {
  state.providers = names;
  const list = document.getElementById("provider");
  const choices = [["any provider", "any"], ...names.map((name) => [name, name])];
  const fresh = select(choices, state.provider, (i) => {
    state.provider = choices[i][1];
    refresh();
  });
  fresh.id = "provider";
  list?.replaceWith(fresh);
}

function choose(name) {
  // If it was one of the others, the two change places.
  if (isCompare || isHeat) state.compare.models = (state.compare.models ?? []).map((other) => (other === name ? state.model : other));
  state.model = name;
  loseFields();
  state.provider = "any";
  state.providers = [];
  Object.assign(state, { steps: "", gridDate: "" });
  // A day in the past stays, to compare models, if this one has it.
  setDate(state.picked || isStorms ? state.date : "");
  buildForm();
  refresh();
}

// --- Grid ------------------------------------------------------------------

/** Show the application again, for another model, option or day. */
async function refresh() {
  remember();
  if (hasGrid) {
    await loadGrid();
    return;
  }
  used = null;
  setIcon("none");
  usedText.textContent = "Looking for the files…";
  state.rows = new Map();
  scroller.replaceChildren();
  gridKey = "";
  if (state.view === "bulk") {
    showBulk(pointView);
    return;
  }
  series.start = null;
  showPoints(pointView);
}

/** Look which files exist, and show them in the grid; `again` also asks servers that did not answer. */
async function loadGrid(again = false) {
  gridKey = gridNow();
  const token = ++state.token;
  state.rows = new Map();
  if (hasGrid) {
    Object.assign(state, { chosen: null, anchor: null, stage: "one" });
    guide.movie = null;
    const missing = !isStorms || Boolean(state.storm && !whyNoFiles());
    detail.replaceChildren(...(missing ? [el("p", { className: "dim" }, isStorms ? "Choose a day of the storm above, and then a file to see its map. " : "Choose a file to begin. "), el("button", { className: "primary", onclick: openFiles }, "Choose Data")] : []));
    // Without a file, there is nothing else to do here, but a storm has its days to choose from.
    if (!isStorms) state.gridOpen = true;
    showFiles();
    tellUsed();
  }
  scroller.replaceChildren();
  const nothing = isStorms ? (state.storm ? whyNoFiles() : " ") : "";
  key.hidden = Boolean(nothing);
  if (nothing) {
    status.className = "status";
    status.textContent = nothing.trim() && `${nothing} Choose another model, such as GFS.`;
    return;
  }
  if (drawer.isConnected && !drawer.hidden) fillDrawer();
  status.className = "status busy";
  status.textContent = "Looking for files…";
  let done = 0;
  let total = 0;
  const params = {
    model: state.model,
    options: options(),
    provider: state.provider,
    ...{ ...gridSpan(), again },
    until: isStorms ? state.storm.last : null,
  };
  try {
    await ask("grid", params, (event) => {
      if (token !== state.token) return;
      if (event.runs) {
        if (hasGrid) {
          state.provider = event.provider;
          gridKey = gridNow();
        }
        if (state.view !== "bulk") fillProviders(event.providers);
        total = event.runs.length;
        state.thinned = event.thinned;
        drawGrid(event);
      } else {
        fillRow(event);
        if (!event.more) done += 1; // Otherwise, other providers are still asked.
        // Nobody has to wait for them, as some take long to say that they have nothing.
        const isReady = [...state.rows.values()].every((row) => row.cells);
        if (!isReady) status.textContent = `Looking for files… ${done} of ${total} runs`;
        else if (done < total) {
          finish();
          status.append(` Still asking other providers about ${count(total - done, "run")}…`);
        }
      }
    });
    if (token === state.token) finish();
  } catch (error) {
    if (token !== state.token) return;
    status.className = "status error";
    status.textContent = error.message;
    status.append(" ", link("Try again", () => loadGrid(true)));
  }
}

function finish() {
  markNow();
  seeUsed();
  const cells = [...state.rows.values()].flatMap((row) => Object.values(row.cells ?? {}));
  const found = cells.filter((cell) => cell === "available").length;
  const unsure = cells.filter((cell) => cell === "unknown").length;
  const from = state.provider === "any" ? "" : ` at ${state.provider}`;
  status.className = "status";
  const rows = [...state.rows.values()].filter((row) => Object.values(row.cells ?? {}).includes("available"));
  status.textContent =
    (model().packed
      ? `${count(rows.length, "file")} available${from}. Each has all lead times of its run, with a box for each.`
      : `${found.toLocaleString()} of ${cells.length.toLocaleString()} files are available${from}.`) +
    (cells.length || !gridSpan().hours ? "" : " There is none in these hours; choose more under Time shown.") +
    (unsure ? ` ${unsure.toLocaleString()} could not be checked.` : "") +
    (state.unknownSteps
      ? " The lead times of this file are not known in advance; enter some under Lead times to see more."
      : "");
  if (state.thinned === "scans") {
    status.append(" One of every 10 minutes; choose 1 day or less under Time shown to see all.");
  } else if (state.thinned) {
    status.append(" Every 6 hours until the storm ended; enter others under Lead times.");
  }
  status.append(" ", link("Refresh", () => loadGrid(true), "Look for new files"));
  // Many providers only keep the last days, and others have the archive.
  if (cells.length && !found && state.provider !== "any") {
    const everywhere = () => {
      state.provider = "any";
      refresh();
    };
    status.append(link("Look at every provider", everywhere));
  } else if (hasGrid && !isStorms && cells.length && !found && state.picked) {
    // The day can come from another model or application, such as one of a storm.
    const today = () => {
      setDate("");
      fillGridControls();
      refresh();
    };
    status.append(" ", link("Go to the newest files", today));
  } else if (isStorms && cells.length && !found && !unsure) {
    status.append(" No provider keeps these files any more. Choose another model, such as GFS.");
  }
}

/** The first row of the grid. Of many columns, only some have a name. */
function columns(corner, names, every = names.length > 30 ? 6 : names.length > 12 ? 3 : 1) {
  const head = el("tr", {}, el("th", { className: "corner" }, corner));
  names.forEach((name, i) => {
    if (i % every === 0) head.append(el("th", { scope: "col", colSpan: Math.min(every, names.length - i) }, name));
  });
  return el("thead", {}, head);
}

/**
 * Draw the runs of a model with a single lead time. One below the other they would be a
 * long column with nothing beside it, so the hours of the day are side by side. Radar
 * scans also have a row for every few minutes.
 */
function drawTimes(table, runs, box) {
  /** The row of a run, if each one has so many minutes. */
  const rowOf = (run, size) => {
    const minute = Number(run.slice(14));
    return size === 60 ? run.slice(0, 10) : `${run.slice(0, 10)} :${String(minute - (minute % size)).padStart(2, "0")}`;
  };
  const size = [60, 30, 15, 10, 5, 2].find((minutes) => new Set(runs.map((run) => rowOf(run, minutes) + run.slice(11, 13))).size === runs.length) ?? 1;
  const hours = [...new Set(runs.map((run) => run.slice(11, 13)))].sort();
  const rows = new Map();
  for (const run of runs) {
    const cell = box(run);
    cell.classList.add("waiting");
    const name = rowOf(run, size);
    if (!rows.has(name)) rows.set(name, new Map());
    rows.get(name).set(run.slice(11, 13), cell);
    state.rows.set(run, { row: cell, elements: new Map([[Number(cell.dataset.step), cell]]) });
  }
  // The newest day is first, and the minutes of a day go down.
  const names = [...rows.keys()].sort((a, b) => b.slice(0, 10).localeCompare(a.slice(0, 10)) || a.localeCompare(b));
  const body = el("tbody");
  for (const name of names) {
    body.append(el("tr", {}, el("th", { scope: "row" }, name), ...hours.map((hour) => rows.get(name).get(hour) ?? el("td"))));
  }
  table.setAttribute("aria-label", "Days and hours");
  table.classList.add("large");
  table.append(columns("Day \\ Hour (UTC)", hours, 1), body);
}

function drawGrid({ runs, steps, stepsUnknown }) {
  state.unknownSteps = stepsUnknown;
  const table = el("table", { role: "grid" });
  const box = (run, step) => {
    const cell = el("td", { role: "gridcell" });
    cell.dataset.run = run;
    cell.dataset.step = String(step);
    return cell;
  };
  if (steps.length === 1 && runs.length > 4) drawTimes(table, runs, (run) => box(run, steps[0]));
  else {
    table.setAttribute("aria-label", "Runs and lead times");
    const body = el("tbody");
    for (const run of runs) {
      const cells = new Map(steps.map((step) => [step, box(run, step)]));
      const row = el("tr", { className: "waiting" }, el("th", { scope: "row" }, run), ...cells.values());
      state.rows.set(run, { row, elements: cells });
      body.append(row);
    }
    table.append(columns("Run (UTC) \\ Lead time (h)", steps.map(String)), body);
  }
  table.addEventListener("click", (event) => pick(event.target.closest("td")));
  table.addEventListener("keydown", moveInGrid);
  for (const type of ["pointerover", "focusin"]) {
    table.addEventListener(type, (event) => describeCell(event.target.closest("td")));
  }
  // A few runs leave space for higher boxes, which are easier to click.
  table.classList.toggle("roomy", table.querySelectorAll("tbody tr").length <= 14);
  scroller.replaceChildren(table);
  markUsed();
}

function fillRow({ run, cells, where, local }) {
  const row = state.rows.get(run);
  if (!row) return;
  Object.assign(row, { cells, where });
  row.row.classList.remove("waiting");
  for (const [step, name] of Object.entries(cells)) {
    const cell = row.elements.get(Number(step));
    if (!cell) continue;
    const isLocal = local.includes(Number(step));
    // A box can be selected while the others are still being checked.
    const marks = ["chosen", "now", "valid-now"].filter((mark) => cell.classList.contains(mark));
    cell.className = ["cell", name, ...(isLocal ? ["local"] : []), ...marks].join(" ");
    const words = { available: "available", missing: "not available", unknown: "could not check" };
    const text = `${words[name]}${where[step] ? ` at ${where[step]}` : ""}`;
    cell.dataset.about = text[0].toUpperCase() + text.slice(1) + (isLocal ? ", downloaded" : "");
    describeCell(cell);
    if (!scroller.querySelector('td[tabindex="0"]')) cell.tabIndex = 0;
  }
  if (hasGrid && state.stage !== "one" && state.chosen) {
    // This run can have more files of those that are chosen.
    const { run: now, step } = shownNow();
    const cell = state.rows.get(now)?.elements.get(step);
    if (cell) markCells(cell);
    tellUsed();
    guide.movie?.update();
  }
}

/** Show the lead times that are really in a file with all of them, once it has been read. */
function correctRow(run, steps) {
  const row = state.rows.get(run);
  if (!hasGrid || !row?.cells) return;
  const known = Object.keys(row.cells).map(Number);
  if (known.length === steps.length && steps.every((step) => step in row.cells)) return;
  const at = Object.values(row.where)[0];
  const isLocal = [...row.elements.values()].some((cell) => cell.classList.contains("local"));
  const cells = {};
  for (const step of known) cells[step] = "missing";
  for (const step of steps) cells[step] = "available";
  const where = Object.fromEntries(steps.map((step) => [step, at]));
  fillRow({ run, cells, where, local: isLocal ? steps : [] });
  markNow();
}

/** Hours that a forecast can be from now to be outlined; models have one at least every 6 hours. */
const NEAR = 3;

/** The box of the available file whose valid time is the closest to now, of the newest run with one. */
function nearestFile() {
  const away = (cell) => Math.abs(validTime(cell.dataset.run, Number(cell.dataset.step)).getTime() - Date.now());
  const all = /** @type {HTMLElement[]} */ ([...scroller.querySelectorAll("td.available")]);
  return all.reduce((/** @type {HTMLElement | null} */ best, cell) => {
    const more = best ? away(cell) - away(best) : -1;
    return more < 0 || (more === 0 && String(cell.dataset.run) > String(best?.dataset.run)) ? cell : best;
  }, null);
}

/** Outline the boxes whose valid time is the closest to now, if the grid has the present. */
function markNow() {
  const boxes = [...state.rows].flatMap(([run, { elements }]) =>
    [...elements].filter(([, box]) => box.classList.contains("cell")).map(([step, box]) => ({ box, valid: validTime(run, step).getTime() })),
  );
  const now = Date.now();
  const away = (time) => Math.abs(time - now);
  // Halfway between two of them, it is the one that has happened.
  const nearest = boxes.reduce((best, { valid }) => (away(valid) < away(best) || (away(valid) === away(best) && valid < best) ? valid : best), Infinity);
  const isNear = away(nearest) <= NEAR * 36e5;
  for (const { box, valid } of boxes) box.classList.toggle("valid-now", isNear && valid === nearest);
  if (isNear) {
    const time = new Date(nearest);
    key.querySelector(".valid-now").nextSibling.textContent = `Closest to now: ${utc(time).slice(11)} UTC; ${fromNow(time)}`;
  }
  fillLegend();
}
// The time goes on while the grid is open.
setInterval(() => files.hidden || !files.isConnected || markNow(), 60_000);

/** Mark the box of the other file that the map needs, such as the analysis. */
function markOther() {
  const { other } = state;
  const box = other && state.rows.get(other.run)?.elements.get(other.step);
  for (const cell of scroller.querySelectorAll("td.other")) if (cell !== box) cell.classList.remove("other");
  box?.classList.add("other");
  if (other) key.querySelector(".other").nextSibling.textContent = `${other.name} on the map`;
  key.querySelector(".other").parentElement.hidden = !box;
}

/** Highlight the selected box, and the others that are used with it. */
function markCells(chosen) {
  const isOne = !hasGrid || state.stage === "one";
  const all = new Set(isOne ? [] : framesOf().map((item) => `${item.run}|${item.step}`));
  for (const [name, { elements }] of state.rows) {
    for (const [hours, cell] of elements) {
      cell.classList.toggle("chosen", cell === chosen || all.has(`${name}|${hours}`));
      cell.classList.toggle("now", !isOne && cell === chosen);
    }
  }
  markOther();
  fillLegend();
}

function validTime(run, step) {
  // Some models have files for the minutes after a lead time.
  const late = model()?.hasMinutes ? Number(options().minute) || 0 : 0;
  return new Date(Date.parse(`${run.replace(" ", "T")}Z`) + step * 36e5 + late * 6e4);
}

/** Write a time as "2026-12-24 06:00". */
const utc = (time) => time.toISOString().slice(0, 16).replace("T", " ");

/** How far a time is from now, such as "95 minutes from now" or "27 days ago". */
function fromNow(time) {
  const minutes = Math.round((time.getTime() - Date.now()) / 6e4);
  if (minutes === 0) return "right now";
  const size = Math.abs(minutes);
  const [count, unit] =
    size < 120
      ? [size, "minute"]
      : size < 48 * 60
        ? [Math.round(size / 60), "hour"]
        : [Math.round(size / 1440), "day"];
  const text = `${count.toLocaleString()} ${unit}${count === 1 ? "" : "s"}`;
  return minutes > 0 ? `${text} from now` : `${text} ago`;
}

/** Write the text for a box of the grid; again when it is looked at, as time goes on. */
function describeCell(cell) {
  const { run, step, about } = cell?.dataset ?? {};
  if (!about) return;
  const valid = validTime(run, Number(step));
  cell.title =
    `Initialized ${run} UTC, F${pad(Number(step))}\n` +
    `Valid ${utc(valid)} UTC (${fromNow(valid)})\n${about}`;
  const there = isStorms && stormAt(valid.getTime());
  if (there) cell.title += `\n${describeStorm(there)}`;
  cell.setAttribute("aria-label", cell.title.replaceAll("\n", ". "));
  if (cell.classList.contains("available")) {
    // Not for the mean, which is made of the files of all members.
    const menu = { webviewSection: "file", canDownload: !isStamps, app: state.view, run, step: Number(step), preventDefaultContextMenuItems: true };
    cell.dataset.vscodeContext = JSON.stringify(menu);
  } else delete cell.dataset.vscodeContext;
}

function moveInGrid(event) {
  const cell = event.target.closest("td");
  if (!cell) return;
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    pick(cell);
    return;
  }
  const moves = { ArrowLeft: [0, -1], ArrowRight: [0, 1], ArrowUp: [-1, 0], ArrowDown: [1, 0] };
  const move = moves[event.key];
  if (!move) return;
  event.preventDefault();
  let row = cell.parentElement;
  let column = cell.cellIndex;
  // Pass over places where the model has no lead time.
  for (;;) {
    if (move[0]) row = move[0] > 0 ? row.nextElementSibling : row.previousElementSibling;
    column += move[1];
    const next = row?.cells[column];
    if (!next || next.tagName !== "TD") return;
    if (next.classList.contains("cell")) {
      cell.tabIndex = -1;
      next.tabIndex = 0;
      next.focus();
      return;
    }
  }
}

function mark(cell) {
  scroller.querySelector('td[tabindex="0"]')?.setAttribute("tabindex", "-1");
  markCells(cell);
  cell.tabIndex = 0;
}

/**
 * Find the nearest available file to the left or right of another in the grid (the
 * lead time), or above or below it (the run). In both directions at once, it is the
 * nearest run with a forecast for the same valid time, whatever the hours between runs.
 */
function neighbor({ run, step }, right, down) {
  const runs = [...state.rows.keys()];
  const steps = [...(state.rows.get(run)?.elements.keys() ?? [])];
  let [row, column] = [runs.indexOf(run), steps.indexOf(step)];
  if (row < 0 || column < 0) return null;
  if (right && down) {
    const valid = validTime(run, step).getTime();
    while ((row += down) in runs) {
      const next = { run: runs[row], step: (valid - validTime(runs[row], 0).getTime()) / 36e5 };
      if (state.rows.get(next.run)?.cells?.[next.step] === "available") return next;
    }
    return null;
  }
  for (;;) {
    row += down;
    column += right;
    if (!(row in runs && column in steps)) return null;
    const next = { run: runs[row], step: steps[column] };
    if (state.rows.get(next.run)?.cells?.[next.step] === "available") return next;
  }
}

/** Read a time such as "5-6 hour acc fcst": the first and the last hour, and the kind. */
function period(time) {
  const found = /^(\d+)-(\d+) (min|hour|day)\w* (\w+)/.exec(time);
  if (!found) return null;
  const hours = { min: 1 / 60, hour: 1, day: 24 }[found[3]] ?? 1;
  return { from: found[1] * hours, length: (found[2] - found[1]) * hours, kind: found[4] };
}

/**
 * Find the same field in a file for another time. The total since the start stays the
 * total, and the amount of one hour stays that of one hour.
 */
function sameField(list, field) {
  const same = list.filter((item) => item.variable === field.variable && item.level === field.level);
  const exact = same.filter((item) => item.extra === field.extra);
  const wanted = period(field.time);
  const distance = (item) => {
    if (item.lead !== field.lead) return 1e7 + Math.abs((item.lead ?? 0) - (field.lead ?? 0));
    const is = period(item.time);
    if (!wanted || !is) return !wanted && !is ? 0 : 1e6;
    return (
      (is.kind === wanted.kind ? 0 : 1e5) +
      ((is.from === 0) === (wanted.from === 0) ? 0 : 1e4) +
      (wanted.from === 0 ? 0 : Math.abs(is.length - wanted.length))
    );
  };
  return exact.sort((a, b) => distance(a) - distance(b))[0]; // Keeps the order of equal ones.
}

/** What `sameField` looks at: with the same key, it finds the same field in every file. */
function fieldKey({ variable, level, extra, lead, time, special, limits, sub }) {
  const is = period(time ?? "");
  const total = is && [is.kind, is.from === 0 || is.length];
  return [variable, level, extra, lead, total, special, limits, sub];
}

/** Whether the grid was used last, and not the maps below it. */
let gridFirst = false;
for (const type of ["pointerdown", "keydown"]) detail.addEventListener(type, () => (gridFirst = false));

function pick(cell) {
  if (!cell?.classList.contains("cell")) return;
  gridFirst = true;
  if (!hasGrid) {
    // The view of the application decides what a click means.
    if (!cell.classList.contains("missing")) pickRun(cell.dataset.run, Number(cell.dataset.step));
    return;
  }
  const here = { run: cell.dataset.run, step: Number(cell.dataset.step) };
  const isReady = guide.movie || detail.querySelector(".status.busy");
  if (state.anchor && sameFile(state.anchor, here) && state.chosen && isReady) {
    // One file, its run, its valid time, its lead time, and one file again; without those that have no others.
    setStage(nextStage());
    return;
  }
  Object.assign(state, { anchor: here, stage: "one" });
  mark(cell);
  showDetail(fileOf(here.run, here.step), cell);
}

// --- One file --------------------------------------------------------------

function megabytes(size) {
  return size === null ? "" : `${(size / 1e6).toLocaleString(undefined, { maximumFractionDigits: 1 })} MB`;
}

/**
 * Show the variables of a file, to choose one for the map.
 * @param {any} file
 * @param {any} cell its box in the grid
 * @param {any} ready if the preview moved here: its place, and what it has already loaded
 */
async function showDetail(file, cell, ready = null) {
  /** What is on the map now; a movie changes it without making this part of the page again. */
  const chosen = (state.chosen = { file, tell: () => tellTime(), ...(ready ?? {}) });
  if (!ready) state.other = null;
  if (!ready) {
    guide.movie = null;
    // The page does not move while this is empty, so that the next click finds the same boxes.
    detail.style.minHeight = `${Math.max(0, window.innerHeight - detail.getBoundingClientRect().top)}px`;
  }
  tellUsed();
  const current = () => state.chosen === chosen;
  const available = cell.classList.contains("available");
  const fields = el("div", { className: "fields" });
  const map = ready?.map ?? el("div", { className: "map" });
  const download = () => vscode.postMessage({ type: "download", file: chosen.file });
  const title = el("h2");
  const tellTime = () => {
    const { run, step } = chosen.at ?? chosen.file;
    if (chosen.list?.some(({ lead }) => lead !== undefined)) {
      title.replaceChildren(`${chosen.file.model}  ${run} UTC `, el("span", { className: "dim" }, "all lead times in one file"));
      return;
    }
    const valid = validTime(run, step);
    title.replaceChildren(
      `${chosen.file.model}  ${run} UTC  F${pad(step)} `,
      el("span", { className: "dim" }, `valid ${utc(valid)} UTC (${fromNow(valid)})${chosen.at ? ", no data" : ""}`),
    );
  };
  tellTime();
  const viewIndex = () => vscode.postMessage({ type: "indexTable", file: chosen.file });
  const about = "A table of what is in this file, to search and sort. A right click on its box also has the raw index.";
  const heading = el(
    "div",
    { className: "heading" },
    title,
    el("button", { disabled: !available, onclick: viewIndex, title: about }, "View Index Table"),
    isStamps ? "" : el("button", { disabled: !available, onclick: download, title: "To download only one variable, right-click it in the menu of variables" }, "Download Whole File"),
  );
  if (ready && map.parentElement === detail) {
    // The map stays on the page, so that its buttons keep the keyboard and the pointer.
    detail.children[0].replaceWith(heading);
    detail.children[1].replaceWith(fields);
  } else detail.replaceChildren(heading, fields, map);
  if (drawer.isConnected && !drawer.hidden) fillDrawer();
  if (ready) {
    showFields(fields, map, ready, chosen, current, fieldIn(active, ready), false);
    return;
  }
  if (!available) {
    const at = file.provider === "any" ? "at any provider" : `at ${file.provider}`;
    const words = cell.classList.contains("unknown")
      ? `Could not check if this file is available ${at}. `
      : `This file is not available ${at}. `;
    fields.append(el("p", {}, words, link("See all sources", () => openDrawer("info"))));
    return;
  }

  fields.append(el("p", { className: "status busy" }, "Reading the list of variables…"));
  try {
    const { fields: list, winds, specials, steps } = await ask("inventory", file);
    if (steps) correctRow(file.run, steps);
    if (!current()) return;
    Object.assign(chosen, { list, winds, specials });
    tellTime();
    showFields(fields, map, { list, winds, specials }, chosen, current);
  } catch (error) {
    if (current()) fields.replaceChildren(el("p", { className: "error" }, error.message));
  }
}

// --- Where the data is, and what it is --------------------------------------

/** Pages that explain the variables. */
const REFERENCES = {
  "Variables of NOAA models (GRIB2 table 4.2)":
    "https://www.nco.ncep.noaa.gov/pmb/docs/grib2/grib2_doc/grib2_table4-2.shtml",
  "Variables of ECMWF models (parameter database)": "https://codes.ecmwf.int/grib/param-db/",
  "About GRIB files, in the Herbie documentation":
    "https://herbie.readthedocs.io/en/stable/grib_reference/index.html",
};

const drawer = el("aside", { id: "drawer", className: "drawer", hidden: true });
/** What the panel on the right has. */
/** @type {"info" | "places"} */ let drawerKind = "info";
/** Counts what the drawer has shown, so that late answers for another file are left out. */
let drawn = 0;
/** @type {any} */ let opener = null;

/** A button in the banner that opens and closes the panel on the right. */
function drawerButton(kind, picture, text, title) {
  const button = el("button", { className: `opens-drawer ${kind}`, onclick: () => toggleDrawer(kind), title }, icon(picture), text);
  button.dataset.drawer = kind;
  button.setAttribute("aria-controls", "drawer");
  button.setAttribute("aria-expanded", String(!drawer.hidden && drawerKind === kind));
  return button;
}

function infoButton() {
  const button = drawerButton("info", "M8 1.5a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13zM8 7.2v4M8 4.6v.4", "", "Sources & Info: where the data is, and what it is about");
  button.setAttribute("aria-label", "Sources & Info");
  return button;
}

function setDrawer(open) {
  drawer.hidden = !open;
  drawer.setAttribute("aria-label", drawerKind === "places" ? "Places" : "Sources and info");
  for (const button of tools.querySelectorAll("button")) button.setAttribute("aria-expanded", String(open && button.dataset.drawer === drawerKind));
}

function openDrawer(/** @type {"info" | "places"} */ kind) {
  // From one to the other, the way back is still the first button.
  if (drawer.hidden) opener = document.activeElement;
  drawerKind = kind;
  setDrawer(true);
  if (kind === "places") fillPlaces();
  else fillDrawer();
  drawer.scrollTop = 0;
  drawer.querySelector("button")?.focus();
}

function closeDrawer() {
  setDrawer(false);
  drawn += 1;
  // The page around the map is made again for each file, and its button too.
  const button = opener?.isConnected && opener !== document.body ? opener : tools.querySelector(`.${drawerKind}`);
  /** @type {HTMLElement | null} */ (button)?.focus({ preventScroll: true });
}

function toggleDrawer(kind) {
  if (drawer.hidden || drawerKind !== kind) openDrawer(kind);
  else closeDrawer();
}

window.addEventListener("keydown", (event) => {
  if (event.key !== "Escape") return;
  if (drawer.isConnected && !drawer.hidden) closeDrawer();
  else if (!files.hidden) closeFiles();
});

function website(text, url) {
  return el("li", {}, link(text, () => vscode.postMessage({ type: "open", text: url }), url));
}

/** Show the sources and info, unless the panel has something else. */
function fillDrawer() {
  if (drawerKind !== "info") return;
  const mine = ++drawn;
  const current = () => mine === drawn;
  const { name, description, about: paragraphs, websites } = model();
  const place = el("div");
  const scrolled = drawer.scrollTop;
  const focused = drawer.contains(document.activeElement);
  const close = el("button", { onclick: closeDrawer, title: "Close (Escape)" }, "✕");
  close.setAttribute("aria-label", "Close");
  drawer.replaceChildren(
    el("div", { className: "heading" }, el("h2", {}, name), close),
    ...(paragraphs.length ? paragraphs : [description]).map((text) => el("p", {}, text)),
    el("ul", {}, ...Object.entries(websites).map(([text, url]) => website(text, url))),
    el("h3", {}, "What the variables mean"),
    el("ul", {}, ...Object.entries(REFERENCES).map(([text, url]) => website(text, url))),
    el("h3", {}, "Where this file is"),
    place,
  );
  drawer.scrollTop = scrolled;
  if (focused) close.focus({ preventScroll: true });
  if (state.chosen) showSources(place, state.chosen.file, current);
  else place.append(el("p", { className: "dim" }, "Click a box of the grid to see the addresses of its file."));
}

async function showSources(place, file, current) {
  const sources = el("div", { className: "sources" });
  const copy = () => vscode.postMessage({ type: "copyCommand", file });
  place.append(
    el("p", { className: "dim" }, `${file.run} UTC, F${pad(file.step)}`),
    sources,
    el("button", { onclick: copy, title: "Copy the herbie command that downloads this file" }, "Copy Download Command"),
  );
  try {
    const info = await ask("describe", file);
    if (!current()) return;
    sources.append(...info.sources.map((source) => sourceItem(source, file, current)));
    if (info.isLocal) {
      sources.append(
        el("div", {}, el("strong", {}, "Downloaded"), ...info.localPath.split("\n").map((path) => el("div", { className: "url" }, path))),
      );
    }
  } catch (error) {
    if (current()) sources.replaceChildren(el("p", { className: "error" }, error.message));
  }
}

/** The index of a file at one source, which is crossed out if there is none. */
function indexItem(source, file, current) {
  const name = el("span", {}, "Index");
  const result = el("span", {}, "…");
  const row = el("div", { className: "source index" }, name, result);
  const find = async () => {
    let unsure = "";
    for (const url of source.indexes) {
      const { exists, size, detail: why } = await ask("check", { url });
      if (exists) return { url, size };
      if (exists === null) unsure ||= why;
    }
    return { unsure };
  };
  const tell = ({ url = "", size = null, unsure = "" }) => {
    if (!current()) return;
    result.className = url ? "yes" : "no";
    result.textContent = url ? `✓ ${size === null ? "" : `${Math.ceil(size / 1e3).toLocaleString()} kB`}` : unsure ? "? could not check" : "no index file";
    result.title = unsure;
    row.classList.toggle("none", !url && !unsure);
    if (!url) return;
    row.title = url;
    row.append(
      link("Copy", () => vscode.postMessage({ type: "copy", text: url }), "Copy the URL of the index"),
      link("Open", () => vscode.postMessage({ type: "openIndex", file: { ...file, provider: source.name } }), "Open the index in the editor"),
    );
  };
  find().then(tell, (error) => tell({ unsure: error.message }));
  return row;
}

function sourceItem(source, file, current) {
  const result = el("span", {}, "…");
  const copy = () => vscode.postMessage({ type: "copy", text: source.url });
  const open = () => vscode.postMessage({ type: "open", text: source.url });
  ask("check", { url: source.url }).then(
    ({ exists, size, detail: why }) => {
      if (!current()) return;
      result.textContent = exists
        ? `✓ ${megabytes(size)}`
        : exists === false
          ? "✗ not available"
          : "? could not check";
      result.title = why;
      result.className = exists ? "yes" : "no";
    },
    (error) => (result.textContent = error.message),
  );
  if (source.product) file = { ...file, options: { ...file.options, product: source.product } };
  const used = source.name === file.provider;
  return el(
    "div",
    {},
    el(
      "div",
      { className: "source" },
      el("strong", {}, source.name),
      source.product ? el("span", { className: "chosen-option" }, source.product) : null,
      result,
      used ? el("span", { className: "dim" }, "used here") : null,
      link("Copy", copy, "Copy the URL"),
      link("Open", open, "Open the URL in the browser"),
    ),
    el("div", { className: "url" }, source.url),
    indexItem(source, file, current),
  );
}

/** The lists of variables that were read last, because each panel needs them. */
/** @type {Map<string, Promise<any>>} */ const inventories = new Map();

/** What the buttons on the map need to go to another file of the grid. */
const guide = {
  /**
   * Mark the file of an analysis in the grid, or the one that is subtracted for a difference.
   * @param {{ run: string, step: number } | null} file
   * @param {string} name what it is, such as "Analysis"
   */
  useOther(file, name) {
    state.other = file && { ...file, name };
    markOther();
    tellUsed();
  },
  /** The preview that is shown, if it can go to other files. */
  /** @type {null | { choose: (anchor: { run: string, step: number }) => void, update: () => void }} */ movie: null,
  frames: () => framesOf(),
  stage: () => state.stage,
  isMissing,
  /** Tell that the map shows a time without data. The rest stays with the file before it. */
  showBlank({ run, step }) {
    const cell = state.rows.get(run)?.elements.get(step);
    if (!cell || !state.chosen) return;
    state.chosen.at = { run, step };
    state.chosen.tell();
    mark(cell);
    tellUsed();
  },
  neighbor,
  sameField,
  async load({ run, step }) {
    const file = fileOf(run, step);
    const key = JSON.stringify(file);
    let answer = inventories.get(key);
    if (!answer) {
      answer = ask("inventory", file);
      inventories.set(key, answer);
      answer.catch(() => inventories.delete(key));
      if (inventories.size > 40) inventories.delete([...inventories.keys()][0]);
    }
    const { fields, winds, specials } = await answer;
    return { file, list: fields, winds, specials };
  },
  /**
   * Show the new file around the maps, which stay where they are on the screen, or the grid
   * does if it was used last. A movie is quick: it leaves the list of variables as it is.
   */
  show(next, quick = false) {
    const map = detail.children[2];
    const cell = state.rows.get(next.file.run)?.elements.get(next.file.step);
    if (!cell || !state.chosen) return;
    const here = { run: next.file.run, step: next.file.step };
    // The arrows can leave the files that are chosen; then it is the run or time of this one.
    if (!framesOf().some((item) => sameFile(item, here))) state.anchor = here;
    // Nor is the list made again while somebody types in it.
    if (quick || detail.children[1]?.contains(document.activeElement)) {
      Object.assign(state.chosen, { file: next.file, at: null, list: next.list, winds: next.winds, specials: next.specials });
      state.chosen.tell();
      mark(cell);
      tellUsed();
      return;
    }
    const before = map.getBoundingClientRect().top;
    mark(cell);
    showDetail(next.file, cell, { ...next, map });
    if (!gridFirst) window.scrollBy(0, map.getBoundingClientRect().top - before);
  },
};

/** Names of the thresholds that can be changed, and their units. */
const LIMITS = {
  humidity: ["Humidity at most", "%"],
  wind: ["Wind at least", "mph"],
  cape: ["CAPE at least", "J/kg"],
  shear: ["Shear at least", "kt"],
  start: ["Starts at", "m/s"],
  full: ["Full power at", "m/s"],
  stop: ["Stops at", "m/s"],
  moist: ["Icing from a humidity of", "%"],
  output: ["Output at least", "%"],
};

/** Inputs for the thresholds of a specialized plot. A change is used at once. */
function limitInputs(plot, changed) {
  const own = () => ({ ...plot.limits, ...state.limits[plot.special] });
  return Object.keys(plot.limits ?? {}).map((name) => {
    const [text, units] = LIMITS[name];
    const input = el("input", {
      ...{ type: "number", min: "0", value: String(own()[name]) },
      onchange: () => {
        const mine = (state.limits[plot.special] ??= {});
        const wanted = input.valueAsNumber;
        if (wanted >= 0) mine[name] = wanted;
        else delete mine[name]; // Back to the usual one.
        input.value = String(own()[name]);
        remember();
        changed();
      },
    });
    return el("label", {}, `${text} `, input, ` ${units}`);
  });
}

/** Find the fields that have all words, those with exactly these words first. */
function search(fields, text, textOf) {
  const wanted = text.toLowerCase().split(/\s+/).filter(Boolean);
  const plain = new Map(
    fields.map((field) => [field, ` ${textOf(field)} `.toLowerCase().replace(/[^\p{L}\p{N}.]+/gu, " ")]),
  );
  // Only the start of a word counts, so that "2 m" does not find "925 mb", and it finds
  // "2 m" before "20 mb".
  const exact = (field) => wanted.every((word) => plain.get(field).includes(` ${word} `));
  const found = fields.filter((field) => wanted.every((word) => plain.get(field).includes(` ${word}`)));
  return [...found.filter(exact), ...found.filter((field) => !exact(field))];
}

/**
 * Show the menu of variables for the panel whose tab is open.
 * @param {HTMLElement} place
 * @param {HTMLElement} map the place of the panels
 * @param {any} lists
 * @param {any} chosenFile
 * @param {() => boolean} current
 * @param {any} ready the field that the panel shows already
 * @param {boolean} first whether the panels have to be made
 */
function showFields(place, map, { list, specials }, chosenFile, current, ready = null, first = true) {
  ready ??= fieldIn(active, { list, specials });
  /** The same field in the file that is on the map now, which a movie may have changed. */
  const now = (field) => {
    const other = field.special ? chosenFile.specials : chosenFile.list;
    const same = other.includes(field) ? field : sameField(other, field);
    return same && (field.special ? { ...same, limits: field.limits } : same);
  };
  const items = Object.values(fieldItems(list, specials)).flat();
  const itemOf = (field) => items.find(({ value }) => value === field) ?? null;
  const last = items.find(({ value }) => ["variable", "level", "special"].every((key) => value[key] === state.field?.[key]));
  let picked = itemOf(ready);
  /** A plot with the thresholds of the user. */
  const complete = ({ value }) => (value.special ? { ...value, limits: { ...value.limits, ...state.limits[value.special] } } : value);

  /** What a right click on an item can do. An ensemble has many files, so there it is nothing. */
  const context = (item) =>
    isStamps ? null : { webviewSection: "field", app: state.view, key: item.key, at: items.indexOf(item), preventDefaultContextMenuItems: true };
  const menu = fieldMenu({
    ...{ items: () => items, dialog: "Choose what the map shows", context },
    foot: isStamps ? "" : "Right-click a variable to download only that one.",
    isCurrent: (item) => item === picked,
    choose: (item) => choose(item),
  });
  const about = el("p", { className: "dim" });
  const limits = el("div", { className: "limits" });
  function tell() {
    const text = picked ? [picked.name, picked.words].filter(Boolean).join(", ") : "Choose a Variable";
    menu.fill(text, "What the map shows. Click to choose another variable or a specialized plot");
    if (picked && !isStamps) menu.button.dataset.vscodeContext = JSON.stringify(context(picked));
    const plot = picked?.value.special ? picked.value : null;
    about.textContent = plot?.about ?? "";
    about.hidden = !plot;
    limits.replaceChildren(...(plot ? limitInputs(plot, draw) : []));
  }
  /** Show another variable on the map, and remember it for the next time. */
  function choose(item) {
    picked = item;
    const { variable, level, special } = item.value;
    state.field = { variable, level, special };
    remember();
    tell();
    draw();
  }
  function draw() {
    const wanted = complete(/** @type {any} */ (picked));
    if (chosenFile.at) {
      // The map had no data, so it goes back to the last file that was read.
      chosenFile.at = null;
      chosenFile.tell();
      const { run, step } = chosenFile.file;
      const cell = state.rows.get(run)?.elements.get(step);
      if (cell) mark(cell);
      tellUsed();
    }
    startPanel(active, chosenFile, now(wanted) ?? wanted);
    fillTabs();
  }

  const common = COMMON.map((item) => [item.text, usual(item, list)]).filter(([, field]) => field);
  const tabs = el("div", { className: "panels-of", hidden: hasRivals });
  const fillTabs = () => hasRivals || tabs.replaceChildren(panelTabs());
  place.replaceChildren(
    tabs,
    el("div", { className: "shown" }, el("span", { className: "dim" }, "Variable"), menu.element, limits),
    about,
  );
  tell();
  /** A common variable that no other panel shows. */
  const unused = () => common.find(([text]) => !panels.some((panel) => panel !== active && panel.name === text)) ?? common[0];
  /** Make this again, for the panel whose tab is open now. */
  const again = () => {
    const lists = { list: chosenFile.list, specials: chosenFile.specials };
    showFields(place, map, lists, chosenFile, current, fieldIn(active, lists), false);
  };
  chooser = {
    again,
    add() {
      const item = itemOf(unused()?.[1]) ?? items[0];
      if (item) choose(item);
    },
    /** What the user has chosen in the menu of a right click. */
    act(type, { key, at }) {
      const item = items[at]?.key === key ? items[at] : items.find((other) => other.key === key);
      if (!item) return;
      const wanted = complete(item);
      vscode.postMessage({ type, file: chosenFile.file, field: now(wanted) ?? wanted });
    },
  };
  if (first) openPanels(map);
  // Another box of the grid shows the same as before, without more clicks.
  // The other models and members follow the first one by themselves.
  if (first && !hasRivals) for (const panel of panels) if (panel !== active) continuePanel(panel, chosenFile);
  if (first && (active.field || fieldIn(active, { list, specials }))) {
    continuePanel(active, chosenFile);
  } else if (first) {
    // The first box shows the variable of the last time at once, or a common one.
    // For a storm, the wind tells more than the temperature.
    const windy = state.view === "storms" && common.find(([text]) => text === "Wind");
    const start = last ?? itemOf((windy || unused())?.[1]) ?? items[0];
    if (start) choose(start);
  }
  fillTabs();
}

// --- Messages from the extension -------------------------------------------

function command(name, text, primary = false) {
  const onclick = () => vscode.postMessage({ type: "command", name });
  return el("button", { onclick, className: primary ? "primary" : "" }, text);
}

/** The banner has nothing to choose while Herbie does not run. */
function emptyBanner() {
  fold.hidden = true;
  tools.replaceChildren();
}

function showStarting(text) {
  emptyBanner();
  app.replaceChildren(
    el(
      "div",
      { className: "notice" },
      el("p", { className: "status busy" }, "Starting Herbie…"),
      el("p", { className: "dim" }, text || "The first start downloads Herbie and can take a few minutes."),
    ),
  );
}

function showFailed({ reason, message }) {
  emptyBanner();
  const body = {
    "no-uvx": [
      el("h2", {}, "uv needs to be installed"),
      el("p", {}, "This extension runs Herbie with uvx, which comes with uv. If VS Code is connected to another computer, install uv on that one."),
      command("installUv", "How to Install uv", true),
    ],
    "no-v2": [
      el("p", {}, "This version of Herbie does not have the v2 models that the extension needs."),
      command("useReleased", "Use the Released Herbie", true),
      command("choosePath", "Choose Where Herbie Is…"),
    ],
    "wrong-path": [
      el("p", {}, "Herbie was not found where the setting herbie.path says."),
      command("choosePath", "Choose Where Herbie Is…", true),
      command("useReleased", "Use the Released Herbie"),
    ],
    missing: [
      el("p", {}, "The Python environment does not have everything that the extension needs."),
      command("useReleased", "Use the Released Herbie", true),
      command("choosePath", "Choose Where Herbie Is…"),
    ],
  }[reason] ?? [el("p", {}, "Herbie could not start."), command("choosePath", "Choose Where Herbie Is…")];
  app.replaceChildren(
    el(
      "div",
      { className: "notice" },
      ...body,
      command("restart", "Try Again"),
      command("showLog", "Show Log"),
      el("p", { className: "error" }, message),
    ),
  );
}

window.addEventListener("message", ({ data }) => {
  switch (data.type) {
    case "answer": {
      const item = waiting.get(data.id);
      waiting.delete(data.id);
      if (data.error !== undefined) item?.reject(new Error(data.error));
      else item?.resolve(data.result);
      break;
    }
    case "event":
      waiting.get(data.id)?.onEvent?.(data.event);
      break;
    case "starting":
      showStarting(data.text);
      break;
    case "failed":
      showFailed(data);
      break;
    case "frameRate":
      saveChoice.fps = data.rate;
      break;
    case "hideFrame":
      hideFrame(data.frame, data.hide);
      break;
    case "movieMemory":
      space.most = data.bytes;
      panels[0]?.view?.player.update();
      break;
    case "models":
      saveChoice.fps = data.frameRate ?? saveChoice.fps;
      space.most = data.movieMemory ?? space.most;
      state.models = isEnsemble ? ensemblesOf(data.models) : data.models;
      state.apps = data.apps;
      if (!model()) state.model = isEnsemble ? "GEFS" : state.models[0].name;
      state.provider = "any";
      setDate(state.picked || isStorms ? state.date : "");
      if (data.start) {
        // Only the first time; after a restart of Herbie, the page goes on as it was.
        const { series: plan, stormDay, ...own } = data.own;
        Object.assign(state, own);
        if (!model()) state.model = isEnsemble ? "GEFS" : state.models[0].name;
        if (stormDay) setDate(stormDay);
        Object.assign(state.series, plan);
        if (state.layers) Object.assign(look, state.layers, { overlays: new Set(state.layers.overlays) });
        takeOver(data.start);
        // A fire of the past needs the days when it burned.
        const fire = isFires && !data.start.at && state.points.find(({ last }) => last && last < state.date);
        if (fire) setDate(fire.began);
        remember();
      }
      state.pinned = data.pinned ?? [];
      state.pinnedFields = data.pinnedFields ?? null;
      state.places = data.places ?? [];
      look.units = data.units ?? {};
      gridKey = "";
      series.start = null;
      build();
      break;
    case "handover":
      takeOver(data.start);
      build();
      remember();
      break;
    case "points":
      state.points = data.points;
      pointsChanged();
      break;
    case "places":
      usePlaces(data.places);
      break;
    case "pinned":
      state.pinned = data.names;
      modelBox.fill();
      for (const menu of rivalMenus) menu.fill();
      break;
    case "python":
      askPython(data.image, data.copy);
      break;
    case "data":
      askData(data.image);
      break;
    case "save":
      askSave(data.image);
      break;
    case "fileOf":
      vscode.postMessage({ type: data.then, file: fileOf(data.run, data.step) });
      break;
    case "fieldOf":
      chooser?.act(data.then, data);
      break;
    case "pinnedFields":
      usePins(data.names);
      break;
    case "saveDir":
      if (state.models.length) refresh(); // Other files are downloaded there.
      break;
    case "bulk":
      bulkTold(data.progress);
      break;
    case "downloaded": {
      const { model: name, run, step } = data.file;
      if (data.whole && name === state.model) {
        const cells = state.rows.get(run)?.elements;
        for (const cell of model().packed ? (cells?.values() ?? []) : [cells?.get(step)]) {
          if (!cell?.classList.contains("cell") || cell.classList.contains("local")) continue;
          cell.classList.add("local");
          cell.dataset.about += ", downloaded";
        }
      }
      break;
    }
  }
});

vscode.postMessage({ type: "ready" });
