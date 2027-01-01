// @ts-check
/* global icon, HerbieMap, bytes, ask, el, group, labeled, select, vscode, state, look, pad, model, options, remember, today */
/* global fieldItems, fieldMenu, sectionView, heatView, isHeat */
/* global framesOf, sameFile, tellClicks, useRuns, useOne, useFiles, pointView */
/* global dataTable, link */
/* global isPlume, allMembers, memberLines, memberLegend, memberView, togetherText */
/* global saveButton, dataButton, imageMenu, pythonButton */
/* global zoomButtons, OVERLAYS, LAYERS, COLORS, layerMenu, colorMenu, numberOf, MOST_BYTES, space */
/* global placeChooser, refreshPlaces */
/* global openApp, isFires, datePicker, firstDay, lastDay, setDate, validTime, utc, fromNow, period, inUnits, paintMap, scaleParts, pretty, short, colorMaps */
// Time series and soundings at points.
"use strict";

/** The first choices for a new time series, by the names of each center. */
const USUAL = [
  { text: "Temperature", names: ["2t", "TMP", "AirTemp", "temperature_at_screen_level"], level: /^(2 m above ground|screen level)$/ },
  { text: "Humidity", names: ["2r", "RH", "RelativeHumidity", "relative_humidity_at_screen_level"], level: /^(2 m above ground|screen level)$/ },
  { text: "Wind", names: ["10si", "Wind speed", "WIND", "WindSpeed", "wind_speed_at_10m"], level: /^10 m above ground$/ },
  { text: "Gusts", names: ["10fg", "i10fg", "GUST", "WindGust", "wind_gust_at_10m"], level: /^(surface|10 m above ground)$/ },
];

/** What most people look at first on a map; a click shows it. */
const COMMON = [
  ...USUAL,
  { text: "Reflectivity", names: ["REFC"], level: /entire atmosphere/ },
  { text: "Precipitation", names: ["APCP", "tp", "Precip-Accum", "precipitation_accumulation_1h"], level: /^surface$/ },
  { text: "Sea level pressure", names: ["MSLMA", "PRMSL", "MSLET", "msl", "Pressure", "pressure_at_mean_sea_level"], level: /sea level|^surface$/ },
  { text: "Cloud cover", names: ["TCDC", "tcc", "TotalCloudCover", "cloud_amount_of_total_cloud"], level: /entire atmosphere|^surface$|^$/ },
  { text: "CAPE", names: ["CAPE", "mucape", "cape", "CAPE_surface"], level: /^surface$/ },
  { text: "Snow depth", names: ["SNOD", "sde", "sd"], level: /^surface$/ },
];

/** What the page keeps while the user looks at something else. */
const series = {
  /** @type {any} */ start: null,
  /** @type {any[]} */ fields: [],
  /** @type {any} */ mapField: null,
  /** @type {any} */ request: null,
  /** The point whose tab is open. */
  tab: "",
  /** @type {Map<string, any>} */ results: new Map(),
  run: "",
  step: 0,
  /** The run to begin with, if the user comes from a map. */
  wanted: "",
  /**
   * One forecast of each run, that was chosen with more clicks on a box of the grid: those
   * for its valid time, or those with its lead time. Without it, the runs are whole.
   */
  /** @type {null | { kind: "run" | "valid" | "lead", files: [string, number[]][] }} */ picked: null,
  token: 0,
  /** The run that is on its way because its box was clicked, or empty. */
  coming: "",
};

const spot = ({ name, lat, lon }) => `${name || "Point"} (${lat.toFixed(2)}, ${lon.toFixed(2)})`;

/** Name a field for people, such as "Temperature, 2 m above ground". */
function fieldName(field) {
  const time = period(field.time ?? "");
  const hours = time && (time.from === 0 ? "since the start" : `${short(time.length)} h`);
  const kinds = { acc: "total", ave: "average", max: "highest", min: "lowest" };
  const name = field.derived || !field.name ? field.variable : field.name;
  // ECMWF calls every ordinary forecast "fc".
  const extra = field.extra === "fc" ? "" : field.extra;
  return [name, field.level, time && `${kinds[time.kind] ?? time.kind} ${hours}`, extra]
    .filter(Boolean)
    .join(", ");
}

/** What tells a field apart from others, also in a file for another time. */
const sameKey = (field) => {
  const time = period(field.time ?? "");
  return JSON.stringify([
    ...[field.variable, field.level, field.extra, field.special],
    time && [time.kind, time.from === 0 || time.length],
    // Only in files with all lead times, so that the pins of the others keep their names.
    ...(field.lead === undefined ? [] : [field.lead]),
  ]);
};

// --- Points -----------------------------------------------------------------

const samePlace = (a, b) => Math.hypot(a.lat - b.lat, a.lon - b.lon) < 0.005;

/** Use a point too. `show` also makes it the one of the skew-T, and shows it. */
function addPoint(point, show = false) {
  if (!state.points.some((other) => samePlace(other, point))) state.points.push(point);
  if (show) state.sounding.point = state.points.findIndex((other) => samePlace(other, point));
  remember();
  if (show) pointsChanged();
}

/** Do not use a point any more. If it is a saved place, it stays saved. */
function dropPoint(point) {
  const at = state.points.indexOf(point);
  if (at < 0) return;
  state.points.splice(at, 1);
  if (at < state.sounding.point) state.sounding.point--;
  remember();
  pointsChanged();
}

/** Show the points again, after another application has changed them. */
let pointsChanged = () => {};

/** Take the saved places, and give the points their names. */
function usePlaces(places) {
  state.places = places;
  if (isFires) return;
  let renamed = false;
  state.points = state.points.map((point) => {
    const name = places.find((place) => samePlace(place, point))?.name ?? point.name;
    renamed ||= name !== point.name;
    return { ...point, name };
  });
  if (renamed) remember();
  pointsChanged();
  refreshPlaces();
}

/** The points as chips, each with a button to remove it. */
function chipList(empty, changed) {
  const list = el("div", { className: "chips" });
  const fill = () => {
    list.replaceChildren(
      ...state.points.map((point) => {
        const remove = el("button", {
          title: `Remove ${point.name || "this point"}`,
          onclick: () => dropPoint(point),
        }, "✕");
        return el("span", { className: "chip" }, spot(point), remove);
      }),
    );
    if (!state.points.length) list.append(el("span", { className: "dim" }, empty));
  };
  pointsChanged = () => (fill(), changed());
  fill();
  return list;
}

/** Read "40.76, -111.89" or "40.76N 111.89W". */
function readPlace(text) {
  const found = /^\s*(-?\d+(?:\.\d+)?)\s*°?\s*([NS]?)[\s,;]+(-?\d+(?:\.\d+)?)\s*°?\s*([EW]?)\s*$/i.exec(text);
  if (!found) return null;
  const lat = Number(found[1]) * (/s/i.test(found[2]) ? -1 : 1);
  const lon = Number(found[3]) * (/w/i.test(found[4]) ? -1 : 1);
  return Math.abs(lat) <= 90 && Math.abs(lon) <= 360 ? { lat, lon: ((lon + 540) % 360) - 180 } : null;
}

/** The list of points, and the ways to add one. */
function pointList(changed) {
  const hint = "Search a city to begin, or click Pick a Point on a map of Explore & Map.";
  // A skew-T is for one point: the last one that was chosen.
  const places = placeChooser((place) => addPoint(place, true));
  const list = chipList(hint, () => (places.fill(), changed()));
  return el(
    "section",
    {},
    el("h3", {}, "Points"),
    places.element,
    list,
  );
}

/**
 * A tab for each point, if there are several, so that nobody has to scroll through all of them.
 * @param {any[]} points
 * @param {() => number} now which one is open
 * @param {(i: number) => void} go
 */
function pointTabs(points, now, go) {
  const tabs = el("div", { className: "tabs", role: "tablist", ariaLabel: "Points", hidden: points.length < 2 });
  const use = (i) => {
    go(i);
    mark();
  };
  const mark = () =>
    [...tabs.children].forEach((tab, i) => {
      tab.setAttribute("aria-selected", String(i === now()));
      /** @type {HTMLElement} */ (tab).tabIndex = i === now() ? 0 : -1;
    });
  points.forEach((point, i) => {
    const text = point.name || `${point.lat.toFixed(2)}, ${point.lon.toFixed(2)}`;
    tabs.append(el("button", { role: "tab", title: spot(point), onclick: () => use(i) }, text));
  });
  tabs.addEventListener("keydown", (event) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!move) return;
    event.preventDefault();
    use((now() + move + points.length) % points.length);
    /** @type {HTMLElement | undefined} */ (tabs.children[now()])?.focus();
  });
  mark();
  return tabs;
}

/** The table stays while the user chooses another run or model. */
const fireTable = el("div", { className: "fires" });
const fireWarning = el("p", { className: "error", role: "status" });

/** The fires to choose from, and those that are chosen. */
function firePicker(changed) {
  const list = chipList("Choose one or more fires in the table.", () => {
    /** @type {any} */ (fireTable).onchosen?.();
    changed();
  });
  if (!fireTable.childElementCount) fireList(fireTable);
  return el("section", {}, el("h3", {}, "Fires"), fireTable, list, fireWarning);
}

/** What the user has typed and sorted by in the table of fires. */
/** @type {any} */ const fireChoice = {};

/** List the wildfires of now or of a year, to choose some as points. */
async function fireList(/** @type {any} */ place) {
  const year = state.fireYear;
  const list = el("div", {}, el("p", { className: "status busy" }, "Getting the list of fires…"));
  // The years are known before the first answer, so that the menu does not jump.
  const now = new Date().getUTCFullYear();
  const years = Array.from({ length: now - FIRST_FIRES + 1 }, (_, i) => now - i);
  const picker = select([["Active now", 0], ...years.map((item) => [`Began in ${item}`, item])], year, (i) => {
    state.fireYear = i ? years[i - 1] : 0;
    remember();
    fireList(place).then(() => /** @type {any} */ (place.querySelector("select"))?.focus());
  });
  place.replaceChildren(el("div", { className: "controls" }, labeled("Show wildfires", picker)), list);
  let answer;
  try {
    answer = await ask("fires", { year: year || null });
  } catch (error) {
    if (year !== state.fireYear) return;
    list.replaceChildren(el("p", { className: "error" }, `${error.message} `, link("Try again", () => fireList(place))));
    return;
  }
  if (year !== state.fireYear) return;
  /** @type {Map<HTMLInputElement, any>} */ const boxes = new Map();
  const chosen = (fire) => state.points.find((point) => point.lat === fire.lat && point.lon === fire.lon);
  const lead = (fire) => {
    const box = el("input", { type: "checkbox", checked: Boolean(chosen(fire)), onchange: () => chooseFire(fire, chosen(fire)) });
    box.setAttribute("aria-label", `${fire.name} Fire`);
    boxes.set(box, fire);
    return box;
  };
  const number = (value, unit = "") => (value === null ? "" : `${Math.round(value).toLocaleString()}${unit}`);
  const text = (head, name) => ({ head, cell: (fire) => fire[name], value: (fire) => fire[name] });
  const contained = year
    ? { ...text("Contained", "ended"), down: true }
    : { head: "Contained", cell: (fire) => number(fire.contained, " %"), value: (fire) => fire.contained, down: true };
  const columns = [
    text("Fire", "name"),
    text("State", "state"),
    { head: "Acres", cell: (fire) => number(fire.acres), value: (fire) => fire.acres, down: true },
    { ...text("Discovered", "began"), down: true },
    contained,
  ];
  // The rows stay, so that the keyboard does not lose its place.
  place.onchosen = () => {
    for (const [box, fire] of boxes) box.checked = Boolean(chosen(fire));
  };
  list.replaceChildren(
    dataTable({
      ...{ items: answer.fires, columns, what: "fires", by: "name, state or date", choice: fireChoice, lead },
      words: (fire) => `${fire.name} ${fire.state} ${fire.began}`,
    }),
    el(
      "p",
      { className: "dim" },
      `${year ? `Wildfires of at least ${answer.least} acres` : "Wildfires that are not reported as out"}, ` +
        "from the National Interagency Fire Center (WFIGS). " +
        `The place is where the fire began. ${year ? "Choosing one goes to the day when it was discovered. " : ""}` +
        "Do not use this for decisions about safety.",
    ),
  );
}

/** The first year with a complete list of fires, as in python/wildfires.py. */
const FIRST_FIRES = 2014;

/** Add a fire to the points or remove it, and go to a day when it burned. */
function chooseFire(fire, point) {
  fireWarning.textContent = "";
  if (point) {
    state.points.splice(state.points.indexOf(point), 1);
    remember();
    pointsChanged();
    return;
  }
  const { name, lat, lon, began, ended } = fire;
  const last = ended || (state.fireYear ? `${state.fireYear}-12-31` : "9999");
  const day = (series.run || state.date).slice(0, 10);
  const burns = day >= began && day <= last;
  if (!burns) {
    // Forecasts for this day say nothing about fires of another time.
    state.points = state.points.filter((other) => other.began && other.began <= began && other.last >= began);
  }
  state.points.push({ name: `${name} Fire`, lat, lon, ...{ began, last } });
  if (burns) {
    remember();
    pointsChanged();
    return;
  }
  setDate(state.fireYear ? began : "");
  remember();
  series.wanted = "";
  if (series.start) series.start.key = "";
  if (state.fireYear && !state.picked) {
    fireWarning.textContent = `${state.model} has no files for ${began}, when this fire began, so this is the newest run. Choose another model, such as the HRRR.`;
  }
  showPoints(pointView);
}

// --- Run ---------------------------------------------------------------------

/** In Ensemble Time Series, the map and the list of variables are those of the mean. */
const ofMean = () => (isPlume ? { member: "mean" } : {});

/** The apps that show all lead times of a run, and not one of them. */
const needsWholeRun = () => ["series", "plume", "heat", "fires"].includes(state.view);

/** Ask for a run, or the newest one, with its lead times and variables. */
async function loadStart(run = "") {
  const mine = ++series.token;
  const file = { model: state.model, options: options(), provider: state.provider, run, ...ofMean() };
  // Without a run, it is the newest one, or that of the day which the user chose.
  if (!run && state.picked) Object.assign(file, { day: state.date });
  // One that is still on its way would leave most of these plots empty.
  if (needsWholeRun()) Object.assign(file, { whole: state.series.steps });
  const asked = (series.coming = state.anchor?.run === run ? run : "");
  let start;
  try {
    start = await ask("begin", file);
  } finally {
    if (mine === series.token) series.coming = "";
  }
  if (mine !== series.token) return null;
  // The same box may have been clicked again in the meantime, for other files.
  if (!asked) series.picked = null;
  series.start = { ...start, key: placeKey() };
  series.run = start.run;
  if (!start.steps.includes(series.step)) series.step = start.step;
  return start;
}

/** Choose the initialization time. */
function runPicker(changed) {
  const { run, times } = series.start;
  const hours = times.map((time) => [`${time} UTC`, time]);
  let day = run.slice(0, 10);
  const hour = select(hours, run.slice(11), () => go());
  const go = () => {
    setDate(day);
    remember();
    changed(`${day} ${hours[hour.selectedIndex][1]}`);
  };
  const onchange = (chosen) => {
    day = chosen;
    go();
  };
  const newest = () => {
    setDate();
    remember();
    changed("");
  };
  return group(
    "Run",
    datePicker({ text: "Initialization date", value: day, min: firstDay(), max: lastDay(), onchange }),
    labeled("Time", hour),
    el("button", { onclick: newest, title: needsWholeRun() ? "Use the newest run that has all its files" : "Use the newest run that has files" }, "Newest Run"),
  );
}

/**
 * Show an application for points.
 * @param {HTMLElement} place
 */
async function showPoints(place) {
  const show = { sounding: soundingView, section: sectionView, heat: heatView }[state.view] ?? seriesView;
  const open = () => place.isConnected;
  const begin = async (run) => {
    place.replaceChildren(el("p", { className: "status busy" }, "Looking for the run…"));
    try {
      const start = await loadStart(run);
      if (!start || !open()) return;
      show(place, begin);
    } catch (error) {
      if (!open()) return;
      useFiles("No run was found.", null);
      place.replaceChildren(
        el("p", { className: "error" }, error.message),
        el(
          "div",
          { className: "controls" },
          datePicker({
            ...{ text: "Date (UTC)", value: state.date, min: firstDay(), max: lastDay() },
            onchange: (day) => {
              setDate(day);
              begin("");
            },
          }),
          el("button", { onclick: () => (setDate(), begin("")) }, "Try the Newest Run"),
        ),
      );
    }
  };
  const asked = series.wanted;
  series.wanted = "";
  if (series.start?.key === placeKey() && (!asked || asked === series.start.run)) {
    show(place, begin);
    return;
  }
  await begin(asked);
}

/** Use the box of the grid that was clicked: its run, and also its lead time if there is only one. */
function pickRun(run, step) {
  const isOne = ["sounding", "section"].includes(state.view);
  if (state.view === "bulk") return;
  const here = { run, step };
  // A box is a run, also if a range of valid times was chosen before.
  const isNew = !isOne && state.series.mode !== "run";
  if (isNew) state.series.mode = "run";
  pointView.style.minHeight = `${pointView.offsetHeight}px`; // So that the page does not move.
  if (!isNew && canPick() && state.anchor && sameFile(state.anchor, here) && (series.coming === run || series.start?.key === placeKey())) {
    // The next of `pickKinds`, and after the last one the first again.
    pickKind(nextPick());
    return;
  }
  state.anchor = here;
  series.picked = null;
  if (isOne) {
    series.step = step;
    state.sounding.now = true;
  }
  setDate(run.slice(0, 10));
  remember();
  series.wanted = run;
  if (series.start) series.start.key = ""; // The view is made again, also for the same run.
  showPoints(pointView);
}

/** Choose the files that go with the box, by a click on it or with a button above the grid. */
function pickKind(kind) {
  if (!state.anchor) return;
  pointView.style.minHeight = `${pointView.offsetHeight}px`;
  series.picked = kind === pickKinds()[0] ? null : { kind, files: pickedFiles(kind) };
  // Otherwise, it is shown as soon as the run is there.
  if (series.coming !== state.anchor.run) showPoints(pointView);
  tellClicks();
}

/** Whether more clicks on a box choose other files, as they do for a movie. */
const canPick = () => ["series", "section", "heat"].includes(state.view) || isFires;

/** What the clicks choose, in this order. A cross-section is of one file, or it is a movie. */
const pickKinds = () => /** @type {("one" | "run" | "valid" | "lead")[]} */ (state.view === "section" ? ["one", "run", "valid", "lead"] : ["run", "valid", "lead"]);

/** One forecast of each run in the grid, for the valid time or the lead time of the box. */
function pickedFiles(kind) {
  const there = framesOf(kind).filter(({ run, step }) => state.rows.get(run)?.cells?.[step] === "available");
  return there.map(({ run, step }) => /** @type {[string, number[]]} */ ([run, [step]])).reverse();
}

/** What the next click on the same box chooses. */
function nextPick() {
  const kinds = pickKinds();
  let next = kinds.indexOf(series.picked?.kind ?? kinds[0]);
  do next = (next + 1) % kinds.length;
  while (next && pickedFiles(kinds[next]).length < 2);
  return kinds[next];
}

const placeKey = () => JSON.stringify([state.model, options(), state.provider, state.date]);

/** The variables that are chosen, as chips, and a menu to add others. `changed` is called with each fill. */
function fieldChooser(fields, every, changed) {
  // The same variables as before, if this model has them.
  const keys = new Set(every.map(sameKey));
  series.fields = series.fields.filter((field) => keys.has(sameKey(field)));
  if (!series.fields.length) {
    // For fires, it is humidity and wind that matter most.
    const first = isFires ? USUAL.slice(1) : USUAL.slice(0, 1);
    series.fields.push(...first.map((item) => usual(item, every)).filter(Boolean));
  }
  const chips = el("div", { className: "chips" });
  const items = Object.values(fieldItems(fields, every.filter((field) => field.special))).flat();
  const indexOf = (field) => series.fields.findIndex((other) => sameKey(other) === sameKey(field));
  const picker = fieldMenu({
    ...{ items: () => items, dialog: "Choose variables", stays: true },
    isCurrent: ({ value }) => indexOf(value) >= 0,
    choose: ({ value }) => {
      const at = indexOf(value);
      if (at < 0) series.fields.push(value);
      else series.fields.splice(at, 1);
      fillFields();
    },
  });
  picker.fill("Add Variables", "Search, choose and pin variables; click one again to remove it");
  function fillChips() {
    chips.replaceChildren(
      ...series.fields.map((field) =>
        el(
          "span",
          { className: "chip" },
          fieldName(field),
          el("button", {
            title: `Remove ${fieldName(field)}`,
            onclick: () => {
              series.fields.splice(series.fields.indexOf(field), 1);
              fillFields();
            },
          }, "✕"),
        ),
      ),
    );
    picker.refill();
  }
  function fillFields() {
    fillChips();
    changed();
  }
  fillChips();
  return { element: el("div", { className: "chosen-fields" }, picker.element, chips), fill: fillFields };
}

// --- Time series ------------------------------------------------------------

function seriesView(place, begin) {
  const { fields, specials, run } = series.start;
  const every = [...fields, ...specials.filter((item) => !item.categories && !item.spatial)];
  // The same variables as before, if this model has them.
  const keys = new Set(every.map(sameKey));
  if (series.mapField && !keys.has(sameKey(series.mapField))) series.mapField = null;
  const plan = state.series;
  if (isPlume) Object.assign(plan, { mode: "run", runs: 1 }); // One run has enough lines.
  const again = () => (remember(), tellPlan());

  // --- Times ---
  const times = el("div", { className: "controls" });
  function fillTimes() {
    const modes = [
      ["One or more runs", "run"],
      ["A range of valid times", "valid"],
    ];
    const mode = select(modes, plan.mode, (i) => {
      plan.mode = modes[i][1];
      fillTimes();
      again();
    });
    const input = (name, text, title, more = {}) => {
      const box = el("input", {
        value: String(plan[name] ?? ""),
        ...more,
        onchange: () => {
          plan[name] = more.type === "number" ? Math.max(1, box.valueAsNumber || 1) : box.value.trim();
          if (name === "runs") fillTimes();
          again();
        },
      });
      return labeled(text, box, title);
    };
    if (!plan.start) {
      const last = state.picked ? Date.parse(`${state.date}T12:00Z`) : Date.now();
      const now = Math.floor(last / 36e5) * 36e5;
      plan.start = new Date(now - 24 * 36e5).toISOString().slice(0, 16);
      plan.end = new Date(now + 24 * 36e5).toISOString().slice(0, 16);
    }
    const number = { type: "number", min: "1" };
    if (series.picked) {
      const { kind, files } = series.picked;
      const { run: at, step } = state.anchor;
      const about =
        kind === "valid"
          ? `How the forecast for ${utc(validTime(at, step))} UTC changed over ${files.length} runs.`
          : `F${pad(step)} of ${files.length} runs, over time.`;
      const whole = () => {
        series.picked = null;
        fillTimes();
        again();
      };
      times.replaceChildren(el("p", {}, `${about} `), el("button", { onclick: whole }, "Use a Whole Run"));
      return;
    }
    const leads = group("Lead times", input("steps", "Hours", "For example 0-48/3; empty for all", { placeholder: "all", size: 10 }));
    if (isPlume) {
      times.replaceChildren(runPicker(begin), leads);
      return;
    }
    times.replaceChildren(
      group("Show", mode),
      plan.mode === "run"
        ? runPicker(begin)
        : group(
            "Valid times (UTC)",
            input("start", "From", "", { type: "datetime-local" }),
            input("end", "To", "", { type: "datetime-local" }),
          ),
      group(
        "Compare runs",
        input("runs", "Number of runs", "The newest one and those before it, to compare them", number),
        // Only of use for several runs.
        ...(plan.mode === "valid" || plan.runs > 1
          ? [input("every", "Hours between runs", "For example 6, to leave out the runs in between", number)]
          : []),
      ),
      leads,
    );
  }
  fillTimes();

  const chooser = fieldChooser(fields, every, () => {
    draw.disabled = !series.fields.length || !state.points.length;
    tellPlan();
  });
  const fillFields = chooser.fill;
  // --- Start and stop ---
  const job = isPlume ? "members" : "series";
  const planned = el("span", { className: "dim" });
  const status = el("p", { className: "status", role: "status" });
  const draw = el("button", { className: "primary", onclick: () => load() }, "Draw Time Series");
  const stop = el("button", { hidden: true, onclick: () => ask("stop", { what: job }) }, "Stop");
  const output = el("div", { className: "series" });
  const params = () => ({
    ...{ model: state.model, options: options(), provider: state.provider },
    ...{ ...plan, run, ...ofMean() },
    ...(isPlume ? { members: [...allMembers()] } : {}),
    ...(series.picked ? { picked: series.picked.kind, files: series.picked.files } : {}),
    points: [...state.points],
    fields: [...series.fields],
  });
  async function tellPlan() {
    try {
      const { files, runs, steps } = await ask("plan", params());
      if (!place.contains(planned)) return;
      useRuns(steps);
      tellClicks();
      if (!state.points.length) {
        planned.textContent = isFires ? "Choose a fire first." : "Add a point first.";
        return;
      }
      const members = isPlume ? allMembers().length : 1;
      planned.textContent = isPlume
        ? `${files.toLocaleString()} lead times of ${members} members` + sizeOf(files * members)
        : `${files.toLocaleString()} files of ${runs.length} run${runs.length === 1 ? "" : "s"}` + sizeOf(files);
    } catch (error) {
      if (!place.contains(planned)) return;
      planned.textContent = error.message;
      useFiles("No files fit these times.", null);
    }
  }

  /** About how much there is to download, from the sizes in the first file. */
  function sizeOf(files) {
    const parts = series.fields.flatMap((field) => field.parts ?? [field]);
    const sizes = new Map(parts.map((part) => [JSON.stringify(part.value), part.size]));
    const all = [...sizes.values()];
    if (!all.length || all.some((size) => !size)) return "";
    const total = (files * all.reduce((sum, size) => sum + size, 0)) / 1e6;
    return `, about ${Number(total.toPrecision(2)).toLocaleString()} MB`;
  }

  let loads = 0;
  async function load() {
    const mine = ++loads;
    const wanted = () => mine === loads && output.isConnected;
    const request = (series.request = params());
    const results = (series.results = new Map());
    const show = seriesPlots(output, request, results);
    let total = 0;
    let waiting = false;
    const later = () => {
      if (waiting) return;
      waiting = true;
      setTimeout(() => {
        waiting = false;
        if (wanted()) show();
      }, 150);
    };
    stop.hidden = false;
    status.className = "status busy";
    status.textContent = "Getting the files…";
    try {
      const { stopped } = await ask(job, request, (event) => {
        if (!wanted()) return;
        if (event.files !== undefined) {
          total = event.files;
          const runs = request.files?.map(([name]) => name).sort();
          const ends = request.picked === "valid" ? [runs[0], runs.at(-1)] : event.range;
          request.range = ends.map((time) => validTime(time, 0).getTime());
        }
        else {
          results.set(`${event.run}|${event.step}`, event);
          later();
        }
        status.textContent = `Reading ${isPlume ? "the members for each lead time" : "files"}… ${results.size} of ${total}`;
      });
      if (!wanted()) return;
      status.className = "status";
      status.textContent = summary(results, total, stopped);
    } catch (error) {
      if (!wanted()) return;
      status.className = "status error";
      status.textContent = error.message;
    }
    stop.hidden = true;
    show();
  }

  place.replaceChildren(
    isFires ? firePicker(fillFields) : pointList(fillFields),
    el("section", {}, el("h3", {}, "Times"), times),
    el(
      "section",
      {},
      el("h3", {}, "Variables"),
      chooser.element,
    ),
    el("div", { className: "buttons" }, draw, stop, planned),
    status,
    output,
  );
  fillFields();
  if (series.results.size && series.request?.model === state.model) {
    seriesPlots(output, series.request, series.results)();
  }
}

/** Find one of the usual variables. */
function usual({ names, level }, fields) {
  // The names of ECMWF have the level in them already.
  const fits = (field) => names.includes(field.variable) && (/^i?\d/.test(field.variable) || level.test(field.level));
  const found = fields.filter((field) => fits(field) && !/prob|std|spread|percentile/i.test(field.extra));
  return found.find((field) => !period(field.time)) ?? found[0] ?? null;
}

function summary(results, total, stopped) {
  const all = [...results.values()];
  const missing = all.filter((item) => item.missing === "file").length;
  const wrong = all.filter((item) => item.error);
  const failed = all.reduce((sum, item) => sum + (item.failed ?? 0), 0);
  return [
    `${(all.length - missing - wrong.length).toLocaleString()} of ${total.toLocaleString()} ${isPlume ? "lead times" : "files"} read.`,
    failed && `${failed.toLocaleString()} forecasts of members were left out, because they are missing or damaged.`,
    missing && `${missing.toLocaleString()} are not available${missing > total / 2 ? "" : " (yet)"}.`,
    wrong.length && `${wrong.length.toLocaleString()} could not be read: ${wrong[0].error}`,
    stopped && "Stopped.",
  ]
    .filter(Boolean)
    .join(" ");
}

/**
 * Draw one plot for each point and variable, and the map for the time under the pointer.
 * @returns {() => void} draws them again, with what is there by now
 */
function seriesPlots(output, request, results) {
  const charts = el("div", { className: "charts" });
  const side = el("div", { className: "side" });
  const frames = () =>
    [...results.values()]
      .filter((item) => request.picked || item.run === active?.run)
      // Those without data are shown as such, so that the movie leaves nothing out.
      .map(({ run, step, missing }) => ({ run, step, missing: missing === "file" }))
      .sort((a, b) => (a.run === b.run ? a.step - b.step : a.run < b.run ? -1 : 1));
  const player = moviePlayer({
    frames,
    byRun: () => Boolean(request.picked),
    now: () => active,
    isMissing: ({ run, step }) => [...results.values()].some((item) => item.run === run && item.step === step && item.missing === "file"),
    isReady: (frame) => Boolean(active) && follow.has({ ...active, ...frame }),
    isLoading: (frame) => Boolean(active) && follow.isLoading({ ...active, ...frame }),
    load: (frame) => follow.load({ ...active, ...frame }),
    // The plots have read the same files.
    ahead: isPlume ? undefined : { room: () => follow.room(), lanes: () => 2, keyOf: (frame) => follow.keyOf({ ...active, ...frame }) },
    show: (frame) => {
      hold(false);
      return activate({ ...active, ...frame });
    },
  });
  const follow = momentMap(side, request, player.element, () => unitsNew());
  follow.goThrough(() => frames().filter((frame) => !frame.missing));
  const save = () => {
    const what = request.fields.map((field) => field.variable.replace(/\W+/g, "-")).join("_").slice(0, 60);
    return `${request.model}_${isPlume ? "ensemble" : "series"}_${what}`;
  };
  const [first] = request.files ?? [];
  const chosen = first && { valid: `forecasts for ${utc(validTime(first[0], first[1][0]))} UTC`, lead: `forecasts, F${pad(first[1][0])} of each run` }[request.picked];
  const title = `${request.model} ${isPlume ? `ensemble, run ${request.run} UTC` : (chosen ?? "forecasts")}`;
  /** For one valid time, the axis is the time at which the runs began. */
  const axis = request.picked === "valid" ? "Initialization time (UTC)" : "";
  imageMenu(charts, "time series", () => {
    const files = {};
    for (const { run, step, fields } of results.values()) if (fields) (files[run] ??= []).push(step);
    const all = plots();
    return {
      ...{ ...request, plot: "series", title, files, point: shown, names: all.map(({ name }) => name) },
      ...{ units: all.map(({ units }) => units), dots: all.map(({ dots }) => dots) },
      ...{ barbs: state.series.lineBarbs !== false, view: state.series.members ?? "both" },
    };
  }, { method: "seriesFigure", name: save, params: () => ({ title, axis, plots: plots() }) });
  const buttons = el(
    "div",
    { className: "buttons" },
    saveButton("time series", "Save these plots. To save the map beside them, or its movie, click it with the right mouse button."),
    pythonButton("time series"),
    dataButton("time series"),
    el("button", {
      onclick: () => vscode.postMessage({ type: "saveText", name: `${save()}.csv`, text: table() }),
    }, "Save Values…"),
  );
  const keyOf = ({ lat, lon }) => `${lat},${lon}`;
  let shown = Math.max(0, request.points.findIndex((point) => keyOf(point) === series.tab));
  const tabs = pointTabs(request.points, () => shown, (i) => {
    shown = i;
    series.tab = keyOf(request.points[i]);
    draw();
    // The map goes along, and shows the same time.
    if (active) activate({ ...active, point: i });
  });
  if (isPlume) buttons.prepend(memberView(() => draw()));
  output.replaceChildren(el("div", {}, tabs, charts, buttons), side);
  /** @type {null | { run: string, step: number, point: number, field: number }} */ let active = null;
  let held = false;
  /** @type {(() => void)[]} */ let marks = [];

  /** The lines of one plot, the oldest run first, in the units that the user has chosen. */
  function linesOf(field, point) {
    if (isPlume) return memberLines(results, request, field, point, isDirection(request.fields[field]));
    const runs = new Map();
    let about = null;
    for (const item of results.values()) {
      const found = item.fields?.[field];
      if (!found) continue;
      if (!about && found.units) about = found;
      const value = found.values[point];
      const wind = found.wind?.[point];
      // One forecast of each run makes one line, not one for each.
      const line = request.picked ? "" : item.run;
      if (!runs.has(line)) runs.set(line, []);
      const time = validTime(item.run, request.picked === "valid" ? 0 : item.step).getTime();
      runs.get(line).push({ run: item.run, step: item.step, value, wind, time });
    }
    const unit = look.units[about?.kind];
    const [factor, offset] = about?.choices?.[unit] ?? [1, 0];
    const lines = [...runs.entries()].sort(([a], [b]) => (a < b ? -1 : 1));
    for (const [, line] of lines) {
      line.sort((a, b) => a.time - b.time);
      for (const item of line) if (item.value !== null) item.value = item.value * factor + offset;
    }
    const units = factor === 1 && offset === 0 ? (about?.units ?? "") : unit;
    /** @type {any[]} */ const all = lines.map(([run, items]) => ({ run, items }));
    return { lines: all, bands: [], members: all, units, about };
  }

  const isDirection = (field) => /direction/i.test(`${field.variable} ${field.name}`);

  /** The plots of the tab that is open, for a figure. */
  function plots() {
    return [shown].flatMap((i) =>
      request.fields.map((field, k) => {
        const point = request.points[i];
        const { lines, bands, units } = linesOf(k, i);
        const wind = state.series.lineBarbs === false ? [] : windOf(lines);
        return {
          barbs: wind.map((item) => ({ time: utc(new Date(item.time)), wind: item.wind })),
          south: point.lat < 0,
          name: `${spot(point)}  ${fieldName(field)}`,
          units,
          dots: isDirection(field),
          bands: bands.map((items) => ({
            times: items.map((item) => utc(new Date(item.time))),
            ...{ low: items.map((item) => item.low), high: items.map((item) => item.high) },
          })),
          lines: lines.map(({ run, items, member }) => ({
            ...{ run, member },
            times: items.map((item) => utc(new Date(item.time))),
            values: items.map((item) => item.value),
          })),
        };
      }),
    );
  }

  /** The wind of the newest run, if this is a plot of its speed. */
  const windOf = (lines) => (lines.at(-1)?.items ?? []).filter((item) => item.wind);

  function table() {
    const quote = (text) => `"${String(text).replaceAll('"', '""')}"`;
    const rows = [`point,latitude,longitude,variable,units,run_utc,lead_time_h,valid_time_utc,${isPlume ? "member," : ""}value`];
    request.points.forEach((point, i) => {
      request.fields.forEach((field, k) => {
        const { members, units } = linesOf(k, i);
        for (const { run, items, member } of members) {
          for (const item of items) {
            if (item.value === null) continue;
            rows.push([
              ...[quote(point.name), point.lat, point.lon, quote(fieldName(field)), quote(units), run, item.step],
              ...[utc(new Date(item.time)), ...(isPlume ? [member] : []), Number(item.value.toPrecision(6))],
            ].join(","));
          }
        }
      });
    });
    return `${rows.join("\n")}\n`;
  }

  function activate(next) {
    active = next;
    for (const mark of marks) mark();
    player.update();
    return next ? follow(next) : undefined;
  }
  const hold = (on) => {
    held = on;
    charts.classList.toggle("held", held);
  };

  function draw() {
    marks = [];
    const width = Math.max(320, charts.clientWidth || 700);
    // All plots have the same times, so that they can be compared.
    if (!results.size) {
      charts.replaceChildren();
      return;
    }
    const range = [...request.range];
    if (range[0] === range[1]) range[1] += 36e5;
    charts.replaceChildren(
      ...[shown].flatMap((i) => [
        el("h3", {}, spot(request.points[i])),
        ...request.fields.map((field, k) => {
          const point = request.points[i];
          const { lines, bands, units, about } = linesOf(k, i);
          if (!lines.some(({ items }) => items.some((item) => item.value !== null))) {
            const outside = lines.length && lines.every(({ items }) => items.every((item) => item.value === null));
            const text = outside ? "no values here. The point may be outside of the model's area." : "no values yet.";
            return el("p", { className: "dim" }, `${fieldName(field)}: ${text}`);
          }
          const wind = windOf(lines);
          const chart = lineChart({
            wind: state.series.lineBarbs === false ? [] : wind,
            south: point.lat < 0,
            ...{ lines, bands, width, range, dots: isDirection(field) },
            label: `${fieldName(field)} at ${spot(point)}`,
            place: `${point.lat}, ${point.lon}`,
            units,
            onPick: (item) => !held && !player.playing() && activate({ ...item, point: i, field: k }),
            onHold: (item) => {
              hold(player.playing() || !held); // A click stops the movie at that time.
              player.pause();
              activate({ ...item, point: i, field: k });
            },
          });
          marks.push(() => chart.mark(active, active?.point === i && active.field === k));
          return el(
            "div",
            { className: "chart" },
            el("div", { className: "chart-title" }, fieldName(field), " ", unitPicker(about, units, unitsNew), wind.length ? barbBox() : ""),
            chart.element,
          );
        }),
      ]),
      isPlume ? memberLegend(request, request.run) : request.picked ? el("p", { className: "dim" }, `${title}. ${axis ? "The times below the plot are those of the runs." : ""}`) : seriesLegend(results),
    );
    for (const mark of marks) mark();
    player.update();
    if (!active) {
      // The first map shows the newest run, so that there is something to see.
      const last = [...results.values()]
        .filter((item) => item.fields)
        .sort((a, b) => (a.run === b.run ? a.step - b.step : a.run < b.run ? 1 : -1))[0];
      if (last) activate({ run: last.run, step: last.step, point: shown, field: 0, ...ofMean() });
    }
  }
  /** The plots and the map have the same units. */
  function unitsNew() {
    draw();
    follow.repaint();
  }

  /** Turns the wind barbs above the lines on and off, in all plots. */
  function barbBox() {
    const box = el("input", {
      type: "checkbox",
      checked: state.series.lineBarbs !== false,
      onchange: () => {
        state.series.lineBarbs = box.checked;
        remember();
        draw();
      },
    });
    return el("label", { className: "check", title: "Wind of the newest run; a half barb is 5 knots" }, box, "Wind barbs");
  }
  let width = 0;
  new ResizeObserver(() => {
    if (Math.abs(charts.clientWidth - width) < 4) return;
    width = charts.clientWidth;
    draw();
  }).observe(charts);
  return draw;
}

function unitPicker(about, units, changed) {
  const names = Object.keys(about?.choices ?? {});
  if (names.length < 2) return el("span", { className: "dim" }, pretty(units));
  const list = select(names.map((name) => [pretty(name), name]), units, (i) => {
    look.units[about.kind] = names[i];
    vscode.postMessage({ type: "units", units: look.units });
    changed();
  });
  list.setAttribute("aria-label", "Units");
  return list;
}

const isLight = () => document.body.classList.contains("vscode-light") || document.body.classList.contains("vscode-high-contrast-light");

/** The color of a run: from pale to blue, and red for the newest; as in python/points.py. */
function runColor(place, count) {
  const light = isLight();
  if (place === count - 1) return light ? "#e2192a" : "#ff5f66";
  const [from, to] = light ? [[201, 211, 223], [29, 106, 203]] : [[72, 84, 101], [106, 174, 255]];
  const part = count === 2 ? 1 : place / Math.max(1, count - 2);
  return `rgb(${from.map((value, i) => Math.round(value + (to[i] - value) * part)).join(" ")})`;
}

function seriesLegend(results) {
  const runs = [...new Set([...results.values()].filter((item) => item.fields).map((item) => item.run))].sort();
  if (runs.length < 2) return el("p", { className: "dim" }, runs[0] ? `Run ${runs[0]} UTC` : "");
  const item = (text, i) => {
    const line = el("i");
    line.style.background = runColor(i, runs.length);
    return el("span", {}, line, text);
  };
  return el(
    "p",
    { className: "legend lines" },
    item(`Newest run: ${runs.at(-1)} UTC`, runs.length - 1),
    ...(runs.length > 2 ? [item(`Run before: ${runs.at(-2)} UTC`, runs.length - 2)] : []),
    item(`Oldest run: ${runs[0]} UTC`, 0),
  );
}

/** Steps of 1, 2 or 5 that divide a range into about `count` parts. */
function niceStep(range, count) {
  const rough = range / count;
  const size = 10 ** Math.floor(Math.log10(rough));
  return size * ([1, 2, 5, 10].find((step) => step * size >= rough * 0.999) ?? 10);
}

/**
 * Draw lines over time.
 * @param {any} about
 */
function lineChart({ lines, bands, width, range, units, dots, label, place, wind, south, onPick, onHold }) {
  const band = wind.length ? 38 : 0; // Space for wind barbs above the lines.
  const height = (isPlume ? 260 : 190) + band; // Many lines need more room.
  const edge = { left: 46, right: 10, top: 8 + band, bottom: 34 };
  const svg = (tag, attributes = {}, ...children) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
    node.append(...children);
    return node;
  };
  const values = [
    ...lines.flatMap(({ items }) => items.map((item) => item.value)).filter((value) => value !== null),
    ...bands.flatMap((items) => items.flatMap((item) => [item.low, item.high])),
  ];
  let low = values.reduce((a, b) => Math.min(a, b), Infinity);
  let high = values.reduce((a, b) => Math.max(a, b), -Infinity);
  if (high - low < 1e-6) [low, high] = [low - 1, high + 1];
  const step = niceStep(high - low, 4);
  [low, high] = [Math.floor(low / step + 1e-9) * step, Math.ceil(high / step - 1e-9) * step];
  const x = (time) => edge.left + ((time - range[0]) / (range[1] - range[0])) * (width - edge.left - edge.right);
  const y = (value) => height - edge.bottom - ((value - low) / (high - low)) * (height - edge.top - edge.bottom);

  const root = svg("svg", { viewBox: `0 0 ${width} ${height}`, width, height, tabindex: 0, role: "img" });
  root.setAttribute("aria-label", `${label}. The arrow keys go through the times and the runs, Enter holds one.`);
  for (let i = 0; low + i * step <= high + step / 2; i++) {
    const value = low + i * step;
    root.append(
      svg("line", { x1: edge.left, x2: width - edge.right, y1: y(value), y2: y(value), class: "grid-line" }),
      svg("text", { x: edge.left - 7, y: y(value) + 4, "text-anchor": "end" }, Number(value.toPrecision(6)).toLocaleString()),
    );
  }
  // Times at whole days or parts of them, about one for each 80 pixels.
  const hours = (range[1] - range[0]) / 36e5;
  const most = Math.max(2, (width - edge.left - edge.right) / 80);
  const every = [1, 2, 3, 6, 12, 24, 48, 72, 120, 240].find((n) => hours / n <= most) ?? 480;
  for (let time = Math.ceil(range[0] / 36e5 / every) * every * 36e5; time <= range[1]; time += every * 36e5) {
    const date = new Date(time);
    const midnight = date.getUTCHours() === 0;
    const day = date.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
    root.append(svg("line", { x1: x(time), x2: x(time), y1: edge.top, y2: height - edge.bottom, class: midnight ? "grid-line day" : "grid-line" }));
    const text = midnight ? day : `${pad2(date.getUTCHours())}Z`;
    root.append(svg("text", { x: x(time), y: height - edge.bottom + 15, "text-anchor": "middle" }, text));
  }
  const now = Date.now();
  if (now > range[0] && now < range[1]) {
    root.append(
      svg("line", { x1: x(now), x2: x(now), y1: edge.top, y2: height - edge.bottom, class: "now-line" }),
      svg("text", { x: x(now), y: height - 4, "text-anchor": "middle" }, "now"),
    );
  }
  for (const items of bands) {
    const edgeOf = (list, key) => list.map((item) => `${x(item.time).toFixed(1)} ${y(item[key]).toFixed(1)}`).join("L");
    root.append(svg("path", { d: `M${edgeOf(items, "high")}L${edgeOf([...items].reverse(), "low")}Z`, class: "band" }));
  }
  const colorOf = (i) => lines[i].color ?? runColor(i, lines.length);
  /** @type {Map<number, SVGElement>} */ const paths = new Map();
  lines.forEach(({ items, width: thick, faint }, i) => {
    const color = colorOf(i);
    let path = "";
    let pen = false;
    for (const item of items) {
      if (item.value === null) {
        pen = false;
        continue;
      }
      path += `${pen ? "L" : "M"}${x(item.time).toFixed(1)} ${y(item.value).toFixed(1)}`;
      pen = true;
    }
    if (!dots && items.length > 1) {
      const last = i === lines.length - 1;
      const drawn = svg("path", { d: path, fill: "none", stroke: color, "stroke-width": thick ?? (last ? 2.4 : 1.5), "stroke-linejoin": "round", class: faint ? "faint" : "" });
      paths.set(i, drawn);
      root.append(drawn);
    }
    if (dots || items.length === 1) {
      for (const item of items) {
        if (item.value !== null) root.append(svg("circle", { cx: x(item.time), cy: y(item.value), r: faint ? 1.6 : 2.4, fill: color, class: faint ? "faint" : "" }));
      }
    }
  });
  if (band) root.append(barbRow(wind, x, band / 2 + 2, south, svg));
  const cross = svg("line", { y1: edge.top, y2: height - edge.bottom, class: "cross", visibility: "hidden" });
  const dot = svg("circle", { r: 5, class: "dot", visibility: "hidden" });
  root.append(cross, dot);
  const tip = el("div", { className: "tip", hidden: true });

  const all = lines.flatMap(({ items }, line) => items.filter((item) => item.value !== null).map((item) => ({ item, line })));
  let current = all[0];
  const nearest = (event) => {
    const box = root.getBoundingClientRect();
    const [px, py] = [event.clientX - box.left, event.clientY - box.top];
    let best = null;
    let least = Infinity;
    for (const one of all) {
      // The time counts more than the height, so that it goes on from step to step.
      const far = (3 * (x(one.item.time) - px)) ** 2 + (y(one.item.value) - py) ** 2;
      if (far < least) [best, least] = [one, far];
    }
    return best;
  };
  const choose = (one, act) => {
    if (!one) return;
    current = one;
    act({ run: one.item.run, step: one.item.step, member: one.item.member });
  };
  root.addEventListener("pointermove", (event) => choose(nearest(event), onPick));
  root.addEventListener("click", (event) => choose(nearest(event), onHold));
  root.addEventListener("keydown", (event) => {
    const moves = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] };
    if (event.key === "Enter") {
      choose(current, onHold);
      return;
    }
    const move = moves[event.key];
    if (!move) return;
    event.preventDefault();
    const { item, line } = current;
    const rest = all.filter((one) => (move[0] ? one.line === line : one.line === line + move[1]));
    const ahead = move[0] ? rest.filter((one) => (one.item.time - item.time) * move[0] > 0) : rest;
    ahead.sort((a, b) => Math.abs(a.item.time - item.time) - Math.abs(b.item.time - item.time));
    choose(ahead[0], onPick);
  });

  /** Mark a time, and the value of its run. */
  function mark(active, mine) {
    const line = active ? lines.findIndex(({ run, member }) => (run || active.run) === active.run && member === active.member) : -1;
    const item = lines[line]?.items.find((one) => one.step === active.step && (one.run ?? active.run) === active.run);
    const hidden = !item || item.value === null;
    for (const node of [cross, dot]) node.setAttribute("visibility", hidden ? "hidden" : "visible");
    tip.hidden = hidden || !mine;
    for (const [i, path] of paths) path.classList.toggle("near", !hidden && mine && i === line);
    if (hidden) return;
    const [px, py] = [x(item.time), y(item.value)];
    cross.setAttribute("x1", String(px));
    cross.setAttribute("x2", String(px));
    dot.setAttribute("cx", String(px));
    dot.setAttribute("cy", String(py));
    dot.setAttribute("fill", colorOf(line));
    if (!mine) return;
    const text = `${Number(item.value.toPrecision(4))} ${pretty(units)}`.trim();
    root.dataset.vscodeContext = JSON.stringify({ value: text, place }); // For the menu of a right click.
    const valid = validTime(item.run, item.step); // The axis can have the time of the run.
    tip.replaceChildren(
      el("strong", {}, `${lines[line].name ? `${lines[line].name}: ` : ""}${Number(item.value.toPrecision(4)).toLocaleString()} ${pretty(units)}`),
      ...togetherText(item.all, units, item.member === "mean").map((text) => el("div", {}, text)),
      el("div", {}, `Valid ${utc(valid)} UTC (${fromNow(valid)})`),
      el("div", {}, `Run ${item.run} UTC, F${pad(item.step)}`),
    );
    const right = px > width / 2;
    Object.assign(tip.style, { left: right ? "" : `${px + 12}px`, right: right ? `${width - px + 12}px` : "", top: "6px" });
  }
  return { element: el("div", { className: "plot" }, root, tip), mark };
}

/** Draw a row of wind barbs over time, as many as there is space for. */
function barbRow(wind, x, y, south, svg) {
  const size = 18;
  const part = () => {
    let text = "";
    const at = (px, py) => `${px.toFixed(1)} ${py.toFixed(1)}`;
    return {
      moveTo: (px, py) => (text += `M${at(px, py)}`),
      lineTo: (px, py) => (text += `L${at(px, py)}`),
      closePath: () => (text += "Z"),
      // Only used for a whole circle, which means calm.
      arc: (px, py, r) => (text += `M${at(px + r, py)}A${r} ${r} 0 1 1 ${at(px - r, py)}A${r} ${r} 0 1 1 ${at(px + r, py)}`),
      get text() {
        return text;
      },
    };
  };
  const [path, flags] = [part(), part()];
  let last = -Infinity;
  for (const { time, wind: [speed, from] } of wind) {
    const px = x(time);
    if (px - last < size * 1.5) continue;
    last = px;
    const [east, north] = [Math.sin((from * Math.PI) / 180), Math.cos((from * Math.PI) / 180)];
    // The middle of the staff is at the time. It points to where the wind comes from.
    const half = speed < 2.5 ? 0 : size / 2;
    HerbieMap.barb(path, flags, px - east * half, y + north * half, -speed * east, -speed * north, size, south);
  }
  return svg("g", { class: "barbs" }, svg("path", { d: path.text, class: "staff" }), svg("path", { d: flags.text, class: "flag" }));
}

const pad2 = (number) => String(number).padStart(2, "0");

/** Milliseconds for one map of a movie at the normal speed. */
const PACE = 500;
const SPEEDS = [0.5, 1, 2, 4];

/** The files that the user has hidden: the movies of this tab pass over them. */
/** @type {Set<string>} */ const hiddenFrames = new Set();
const hiddenKey = ({ run, step }) => `${state.model} ${run} ${step}`;
const isHidden = (frame) => hiddenFrames.has(hiddenKey(frame));
/** Hide a file in the movies, or show it again. Without a file, show all. */
function hideFrame(frame, hide) {
  if (!frame) hiddenFrames.clear();
  else if (hide) hiddenFrames.add(hiddenKey(frame));
  else hiddenFrames.delete(hiddenKey(frame));
  for (const player of document.querySelectorAll(".player")) player.dispatchEvent(new Event("loaded"));
}

/** Steps the movie that is on the page, for the arrow keys. */
/** @type {null | ((by: number) => boolean)} */ let stepMovie = null;
/** Let the arrow keys go through this movie. */
const useMovieKeys = (step) => (stepMovie = step);

document.addEventListener("keydown", (event) => {
  // Only if no other part of the page has the keyboard.
  if (event.target !== document.body || event.ctrlKey || event.altKey || event.metaKey || event.shiftKey) return;
  const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
  if (by && stepMovie?.(by)) event.preventDefault();
});

/**
 * Buttons that go through many files, like a movie, with a box for each file.
 * @param {{
 *   frames: () => { run: string, step: number }[],
 *   now: () => null | { run: string, step: number },
 *   load: (frame: any) => Promise<void>,
 *   show: (frame: any) => Promise<void> | undefined,
 *   isMissing: (frame: any) => boolean,
 *   isReady: (frame: any) => boolean,
 *   isLoading: (frame: any) => boolean,
 *   byRun?: () => boolean,
 *   paused?: () => void,
 *   space?: () => { used: number, most: number, room: number },
 *   ahead?: { room: () => number, lanes: () => number, keyOf: (frame: any) => string },
 * }} movie space tells how many bytes the loaded maps take and may take, and how many files fit into that; ahead loads all files without waiting for the button: as many as there is room for, some
 *   at once in lanes. Each keyOf is tried once. isReady tells whether a file is loaded, and isLoading whether it is on its way; the
 *   element gets the event "loaded" when that changes. byRun tells whether the files are runs for one valid time or lead time
 */
function moviePlayer({ frames, now, load, show, isMissing, isReady, isLoading, byRun = () => false, paused = () => {}, space, ahead }) {
  let playing = false;
  let plays = 0;
  const sleep = (time) => new Promise((resolve) => setTimeout(resolve, time));
  const button = el("button", { className: "play", onclick: () => (playing ? pause() : play()) });
  /** @type {any} */ let resting;
  const strip = el("div", {
    className: "frames",
    onclick: (event) => {
      const box = event.target.closest("button");
      if (box) choose(Number(box.dataset.at));
    },
    onpointermove: (event) => {
      const box = event.target.closest("button");
      // When the page moves under a pointer that rests, nobody has chosen a box.
      if (playing || !box || !(event.movementX || event.movementY)) return;
      if (box.dataset.at === strip.dataset.over || box.matches(".hidden")) return;
      strip.dataset.over = box.dataset.at;
      clearTimeout(resting);
      // Boxes that the pointer only passes are not downloaded.
      resting = setTimeout(() => !playing && choose(Number(box.dataset.at)), 60);
    },
    onpointerleave: () => {
      clearTimeout(resting);
      delete strip.dataset.over;
    },
    onkeydown: (event) => {
      const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      const frame = frames()[event.target.dataset.at];
      if (event.key === "h" && frame && !event.ctrlKey && !event.altKey && !event.metaKey) return hideFrame(frame, !isHidden(frame));
      if (!by) return;
      event.preventDefault();
      step(by);
      /** @type {HTMLElement | null} */ (strip.querySelector(".now"))?.focus();
    },
  });
  strip.setAttribute("role", "group");
  strip.setAttribute("aria-label", "Files of the movie");
  const time = el("span", { className: "time" });
  const speed = select(SPEEDS.map((value) => [`${value}×`, value]), state.series.speed, (i) => {
    state.series.speed = SPEEDS[i];
    remember();
  });
  speed.title = speed.ariaLabel = "Speed";
  const used = el("span");
  const spaceText = el("span");
  /** How much space the loaded maps take. A click opens the setting for it. */
  const spaceBar = el(
    "button",
    { className: "space", hidden: !space, onclick: () => vscode.postMessage({ type: "movieMemory" }) },
    el("span", { className: "meter", ariaHidden: "true" }, used),
    spaceText,
  );
  const hiddenText = el("span");
  const showAll = el(
    "button",
    { className: "space hidden-files", hidden: true, title: "The movie passes over the hidden files. Click to show them again", onclick: () => hideFrame(null, false) },
    icon(HIDDEN),
    hiddenText,
  );
  const loop = el("input", {
    type: "checkbox",
    checked: state.series.loop,
    onchange: () => {
      state.series.loop = loop.checked;
      remember();
    },
  });
  const element = el(
    "div",
    { className: "player", hidden: true },
    el(
      "div",
      { className: "player-row" },
      ...[button, time, speed],
      el("label", { className: "check", title: "Start again after the last one" }, loop, "Loop"),
      ...[showAll, spaceBar],
    ),
    strip,
  );
  element.setAttribute("role", "group");
  element.setAttribute("aria-label", "Movie of the map");
  element.addEventListener("loaded", () => update());

  const place = (list) => list.findIndex(({ run, step }) => step === now()?.step && run === now()?.run);

  /** Show one file, which stops the movie. */
  function choose(at) {
    const next = frames()[at];
    if (!next) return;
    pause();
    if (at !== place(frames())) show(next);
  }

  function step(by) {
    const list = frames();
    if (list.length < 2 || !element.isConnected) return false;
    let at = place(list);
    // Pass over the hidden ones. If all are hidden, it stays where it is.
    for (let turns = 0; turns < list.length; turns++) {
      at = (at + by + list.length) % list.length;
      if (!isHidden(list[at])) break;
    }
    choose(at);
    return true;
  }

  /** All about one file, for the line above the boxes and for the boxes themselves. */
  function about(frame) {
    const valid = validTime(frame.run, frame.step);
    const parts = [`F${pad(frame.step)}`, `Valid ${utc(valid)} UTC (${fromNow(valid)})`];
    parts.splice(byRun() ? 0 : 2, 0, `Run ${frame.run} UTC`);
    if (isMissing(frame)) parts.push("No data");
    return parts.join(" · ");
  }

  let made = "";
  /** Make the boxes: the lead time, and the hour that is not the same for all of them. */
  function fill(list) {
    const key = JSON.stringify([byRun(), list.map(({ run, step: hours }) => [run, hours])]);
    if (key === made) return;
    made = key;
    const hadFocus = strip.contains(document.activeElement);
    // If the lead time is always the same, the day says more; the line above has both.
    const byDay = byRun() && list.length > 1 && list.every(({ step: hours }) => hours === list[0].step);
    strip.replaceChildren(
      ...list.map((frame, i) => {
        const hour = byRun() ? frame.run.slice(11, 13) : utc(validTime(frame.run, frame.step)).slice(11, 13);
        const box = el("button", {}, el("b", {}, byDay ? frame.run.slice(5, 10) : `F${pad(frame.step)}`), el("span", {}, `${hour}Z`), icon(HIDDEN));
        box.dataset.at = String(i);
        return box;
      }),
    );
    if (hadFocus) /** @type {HTMLElement | null} */ (strip.firstElementChild)?.focus();
  }

  function showSpace(count) {
    if (!space) return;
    const { used: bytesUsed, most, room } = space();
    const isSmall = room < count;
    const gigabytes = (size) => (size / 1e9).toFixed(1);
    const words = `${gigabytes(bytesUsed)} of ${gigabytes(most)} GB`;
    used.style.width = `${Math.min(100, (100 * bytesUsed) / most)}%`;
    spaceBar.classList.toggle("small", isSmall);
    spaceText.textContent = isSmall ? `Only about ${room} of ${count} fit in ${gigabytes(most)} GB` : words;
    spaceBar.title =
      `The loaded maps of this tab take ${words}. ` +
      (isSmall ? "This movie needs more, so some maps are loaded again each time. Allow more memory, or choose fewer files. " : "") +
      "Click to change the limit in the settings";
    spaceBar.setAttribute("aria-label", spaceBar.title);
  }

  function update() {
    const list = frames();
    element.hidden = list.length < 2;
    const shown = list.filter((frame) => !isHidden(frame));
    if (!element.hidden) showSpace(shown.length);
    showAll.hidden = shown.length === list.length;
    hiddenText.textContent = `${list.length - shown.length} hidden`;
    button.disabled = shown.length < 2;
    fill(element.hidden ? [] : list);
    const at = place(list);
    [...strip.children].forEach((child, i) => {
      const box = /** @type {HTMLElement} */ (child);
      box.classList.toggle("now", i === at);
      const missing = isMissing(list[i]);
      const isHere = missing || isReady(list[i]);
      const loading = !isHere && isLoading(list[i]);
      const hides = isHidden(list[i]);
      box.classList.toggle("hidden", hides);
      const { app } = /** @type {HTMLElement} */ (document.getElementById("app")).dataset;
      const menu = { webviewSection: hides ? "hiddenFrame" : "frame", app, run: list[i].run, step: list[i].step, someHidden: !showAll.hidden, preventDefaultContextMenuItems: true };
      box.dataset.vscodeContext = JSON.stringify(menu);
      const waiting = i !== at && !isHere;
      box.classList.toggle("missing", missing);
      box.classList.toggle("waiting", waiting);
      box.classList.toggle("loading", loading);
      box.setAttribute("aria-pressed", String(i === at));
      box.tabIndex = i === Math.max(0, at) ? 0 : -1;
      box.title = about(list[i]) + (loading ? " · Loading…" : waiting ? " · Not loaded yet" : "");
      box.title += hides ? " · Hidden: the movie passes over it. Right-click to show it again" : "";
      box.setAttribute("aria-label", box.title);
    });
    // Long runs have more rows than there is space for. Only the boxes move, not the page.
    const box = /** @type {HTMLElement | undefined} */ (strip.children[at]);
    if (box && !strip.matches(":hover")) {
      const top = box.offsetTop - strip.offsetTop;
      if (top < strip.scrollTop) strip.scrollTop = top;
      const below = top + box.offsetHeight - strip.clientHeight;
      if (below > strip.scrollTop) strip.scrollTop = below;
    }
    time.textContent = now() ? about(now()) : "";
    button.textContent = playing ? "❚❚" : "▶";
    button.title = button.ariaLabel = playing ? "Pause" : "Play";
    if (ahead && !filling && list.length > 1) {
      // Somebody who still clicks through the choices of the grid does not need all of them.
      filling = true;
      setTimeout(() => loadAhead().finally(() => (filling = false)), 500);
    }
  }

  let filling = false;
  /** What was loaded ahead, or could not be; playing or a click tries that again. */
  const tried = new Set();
  /** Load the files of the movie, those that come next first. */
  async function loadAhead() {
    const next = () => {
      const list = element.isConnected ? frames() : [];
      if (list.length < 2) return undefined;
      const at = Math.max(0, place(list));
      const near = list.map((_, i) => list[(at + i) % list.length]).filter((frame) => !isHidden(frame)).slice(0, ahead.room());
      return near.find((frame) => !isMissing(frame) && !isReady(frame) && !isLoading(frame) && !tried.has(ahead.keyOf(frame)));
    };
    const lane = async () => {
      for (let frame = next(); frame; frame = next()) {
        const key = ahead.keyOf(frame);
        tried.add(key);
        await load(frame);
        if (isReady(frame)) tried.delete(key); // It may have to leave for others, and come back.
      }
    };
    await Promise.all(Array.from({ length: ahead.lanes() }, lane));
  }

  function pause() {
    playing = false;
    plays++;
    time.classList.remove("busy");
    update();
    paused();
  }

  async function play() {
    const mine = ++plays;
    const wanted = () => mine === plays && element.isConnected;
    playing = true;
    update();
    let first = true;
    while (wanted()) {
      const list = frames();
      const shown = list.filter((frame) => !isHidden(frame));
      if (shown.length < 2) break;
      // The next one that is not hidden; the one on the map can be hidden itself.
      const later = shown.findIndex((frame) => list.indexOf(frame) > place(list));
      const ended = later < 0;
      // Pressing the button at the end starts from the beginning.
      if (ended && !first && !state.series.loop) break;
      const next = ended ? 0 : later;
      const began = performance.now();
      // The maps after it are loaded too, so that the movie does not have to wait for each.
      for (let more = 1; more <= 3; more++) load(shown[(next + more) % shown.length]);
      const slow = setTimeout(() => wanted() && time.classList.add("busy"), 300);
      await load(shown[next]);
      clearTimeout(slow);
      if (!wanted()) return;
      time.classList.remove("busy");
      // The last map stays longer, so that one sees where the movie ends.
      const stay = first ? 0 : (PACE * (ended ? 3 : 1)) / state.series.speed;
      await sleep(Math.max(0, stay - (performance.now() - began)));
      if (!wanted()) return;
      await show(shown[next]);
      first = false;
    }
    if (mine === plays) pause();
  }

  return { element, update, pause, step, playing: () => playing };
}

/**
 * The map around a point, which follows the time that is looked at.
 * `unitsNew` is called when its menu has changed the units.
 * @param {{ around: any, line: any[], note: string }} [section] for a cross-section: the area and the ends of the line
 */
function momentMap(place, request, player, unitsNew, section) {
  const items = Object.values(fieldItems(series.start.fields, series.start.specials)).flat();
  const every = items.map(({ value }) => value);
  const parts = scaleParts();
  const caption = el("p", { className: "title" });
  const status = el("p", { className: "status", role: "status" });
  const wrong = el("p", { className: "error" });
  const stage = el("div", {});
  /** The file and the field on the map, for its Python code. */
  /** @type {any} */ let shownFile = null;
  /** @type {any} */ let map = null;
  /** @type {any} */ let active = null;
  /** @type {any} */ let colors = null;
  let shown = "";
  /** @type {null | Promise<void>} */ let running = null;
  /** The parts of maps that are here, those used last at the end. Their number has no limit, only their size, so that a long movie with some layers can repeat. */
  const cache = new Map();
  let kept = 0;
  const mostKept = () => Math.min(MOST_BYTES, space.most);
  /** About how many bytes a part takes. The values and the winds are long texts, and the rest is small. */
  const sizeOf = (data) => Object.values(data).reduce((sum, value) => sum + (typeof value === "string" ? value.length : 0), 5e4);
  /** @type {Map<string, Promise<any>>} */ const coming = new Map();

  if (series.mapField) series.mapField = every.find((field) => sameKey(field) === sameKey(series.mapField)) ?? null;
  // At first, the map shows what the plot under the pointer shows.
  const same = { key: "", name: "Variable of the plot", words: "", short: "", value: null };
  const picker = fieldMenu({
    ...{ items: () => items, dialog: "Choose what the map shows" },
    ...(section ? {} : { above: same }),
    isCurrent: ({ value }) => value === series.mapField,
    choose: ({ value }) => {
      series.mapField = value;
      colors = null;
      nameField();
      follow(active);
    },
  });
  const nameField = () => {
    const item = items.find(({ value }) => value === series.mapField) ?? same;
    const hint = section ? item.title : "The map can show another variable than the plots";
    picker.fill(item.short || item.name, `${hint}. Click to choose another`);
  };
  nameField();
  const reaches = [50, 100, 200, 400, 800];
  const reach = select(reaches.map((km) => [`Within ${km} km`, km]), state.series.reach, (i) => {
    state.series.reach = reaches[i];
    remember();
    colors = null;
    follow(active);
  });
  reach.title = reach.ariaLabel = "How far the map goes around the point";
  // The same menus as in Explore & Map.
  const saved = state.series.layers;
  const layers = { ...LAYERS, ...saved, overlays: new Set(saved.overlays) };
  const keep = () => {
    state.series.layers = { ...layers, overlays: [...layers.overlays] };
    remember();
  };
  const changed = () => {
    keep();
    styleLayers();
    follow(active);
  };
  const styleLayers = () => {
    map?.setBarbStyle(layers.density, layers.opacity / 100);
    map?.setCityStyle(layers.cityDensity, layers.cityOpacity / 100);
    map?.setNight(layers.night, layers.nightOpacity / 100);
  };
  /** The times that the map can go through. */
  let moments = () => /** @type {any[]} */ ([]);
  imageMenu(stage, "side map", () => {
    if (!map || !shownFile || map.blank) throw new Error("The map is not there yet.");
    const { vmin, vmax, cmap } = map.data;
    const [least, most] = [numberOf(tint.vmin), numberOf(tint.vmax)];
    const name = tint.cmap || cmap;
    const reversed = name.endsWith("_r") ? name.slice(0, -2) : `${name}_r`;
    const { density, opacity, cityDensity, cityOpacity, nightOpacity } = layers;
    return {
      ...{ ...shownFile, units: look.units, overlays: [...layers.overlays], counties: layers.counties },
      ...{ cmap: tint.reverse ? reversed : name, vmin: least, vmax: most, limits: [vmin, vmax], area: { box: map.view() } },
      cities: layers.cities ? { density: cityDensity, opacity: cityOpacity / 100 } : null,
      night: layers.night ? { opacity: nightOpacity / 100 } : null,
      barbs: shownFile.wind && { ...shownFile.wind, density, opacity: opacity / 100 },
    };
  }, {
    method: "figure",
    name: (times) => [request.model, ...(shownFile.member === undefined ? [] : [shownFile.member]), times, shownFile.field.variable.replace(/\W+/g, "-"), "map"].join("_"),
  }, () => moments());
  const menu = layerMenu(layers, { changed, styled: styleLayers, released: keep });
  const tint = { ...COLORS };
  const palette = colorMenu(tint, { restyled: () => repaint(), unitChanged: unitsNew });
  const sounding = el("button", {
    onclick: () => {
      if (!active) return;
      openApp("sounding", { at: { run: active.run, step: active.step }, point: request.points[active.point] });
    },
  }, "Skew-T for This Time");
  place.replaceChildren(
    el("div", { className: "toolbar" }, menu.element, palette.element, picker.element, ...(section ? [] : isPlume ? [reach] : [reach, sounding])),
    caption,
    stage,
    player,
    parts.scale,
    parts.legend,
    ...[status, wrong],
    el("p", { className: "dim" }, section?.note ?? "The map follows the pointer on the plots. Click a plot to hold a time, and again to let go."),
  );
  parts.scale.hidden = parts.legend.hidden = true;

  const wanted = (item) => {
    const field = series.mapField ?? request.fields[item.field];
    const { lat, lon } = request.points[item.point];
    const around = section?.around ?? { lat, lon, reach: state.series.reach };
    return {
      ...{ model: request.model, options: request.options, provider: request.provider },
      ...{ run: item.run, step: item.step, field, around, ...ofMean() },
      ...(section ? { line: section.line } : {}),
    };
  };
  const keyFor = ({ run, step, field, around }) => JSON.stringify([run, step, sameKey(field), around]);

  const tellPlayer = () => player.dispatchEvent(new Event("loaded"));

  /** Whether all of a map is here, so that it can be shown at once. */
  function has(item) {
    const key = keyFor(wanted(item));
    const answer = cache.get(key);
    return Boolean(answer) && layersOf(answer).every(({ name }) => cache.has(`${name} ${key}`));
  }

  /** Whether a part of a map is on its way. */
  function isLoading(item) {
    const key = keyFor(wanted(item));
    return [...coming.keys()].some((at) => at.endsWith(key));
  }

  /** Ask for a part of a map, unless it is here or on its way. */
  async function get(at, method, params) {
    if (cache.has(at)) {
      const data = cache.get(at);
      cache.delete(at);
      cache.set(at, data);
      return data;
    }
    if (!coming.has(at)) {
      const made = ask(method, params).then((data) => {
        cache.set(at, data);
        kept += sizeOf(data);
        tellPlayer();
      });
      coming.set(at, made.finally(() => {
        coming.delete(at);
        tellPlayer();
      }));
      tellPlayer();
    }
    await coming.get(at);
    const data = cache.get(at);
    for (const [old, part] of cache) {
      if (kept <= mostKept() || old === at) break;
      cache.delete(old);
      kept -= sizeOf(part);
    }
    return data;
  }

  /** What is on top of a map, and how to ask for it. */
  function layersOf({ wind, winds }) {
    const list = [...layers.overlays].map((kind) => ({
      ...{ name: kind, method: "contours", more: { kind } },
      put: (data) => map.setContours(kind, data),
    }));
    const barb = layers.barbs === "same" ? wind : winds.find(({ level }) => level === layers.barbs);
    if (barb) {
      const put = (data) => map.setBarbs(data);
      list.push({ name: `barbs ${barb.level}`, method: "barbs", more: { barbs: barb }, put });
    }
    // They are the same for every time.
    if (layers.counties && !map?.counties) {
      list.push({ name: "counties", method: "counties", more: {}, put: (data) => map.setCounties(data) });
    }
    if (layers.cities && !map?.cities) {
      list.push({ name: "cities", method: "cities", more: {}, put: (data) => map.setCities(data) });
    }
    return list;
  }

  /** Get all of a map before it is shown. What goes wrong is told when it is shown. */
  async function load(item) {
    if (item.missing) return;
    const question = wanted(item);
    const key = keyFor(question);
    try {
      const answer = await get(key, "moment", question);
      const file = { ...question, field: answer.field };
      await Promise.all(layersOf(answer).map(({ name, method, more }) => get(`${name} ${key}`, method, { ...file, ...more })));
    } catch {
      // It is asked for again then.
    }
  }

  /** Load the newest wish, one at a time, because the pointer is faster than the network. */
  function work() {
    running ??= catchUp().finally(() => (running = null));
    return running;
  }

  async function catchUp() {
    for (;;) {
      const question = wanted(active);
      const key = keyFor(question);
      const wish = key + JSON.stringify([[...layers.overlays], layers.counties, layers.cities, layers.barbs]);
      if (wish === shown || !place.isConnected) break;
      status.className = "status busy";
      status.textContent = "Getting the map…";
      try {
        if (active.missing) throw new Error("This file is not available. It may come later, or the provider does not have it.");
        const answer = await get(key, "moment", question);
        shown = wish;
        await show(answer, question);
        const notes = await showLayers(answer, question, key);
        status.className = "status";
        status.textContent = notes.join(" ");
      } catch (error) {
        shown = wish;
        status.className = "status error";
        status.textContent = map ? "" : error.message;
        // The map of another time would be wrong here.
        const { run, step } = question;
        map?.setBlank(error.message);
        caption.textContent = `${request.model}  ${fieldName(question.field)}\nRun ${run} UTC   F${pad(step)}   Valid ${utc(validTime(run, step))} UTC   No data`;
      }
    }
  }

  /** Show what the user wants on top of the map. Returns what there is to say about it. */
  async function showLayers({ wind, winds, field }, question, key) {
    const file = { ...question, field };
    const notes = [];
    menu.fillBarbs(winds, wind?.level ?? "");
    styleLayers();
    const barb = layers.barbs === "same" ? wind : winds.find(({ level }) => level === layers.barbs);
    shownFile = { ...file, wind: barb ?? null };
    const list = layersOf({ wind, winds });
    const on = (name) => list.some((item) => item.name.startsWith(name));
    for (const kind of Object.keys(OVERLAYS)) if (!on(kind)) map.setContours(kind, null);
    if (!on("barbs")) map.setBarbs(null);
    if (!layers.counties) map.setCounties(null);
    if (!layers.cities) map.setCities(null);
    const work = list.map(async ({ name, method, more, put }) => {
      const at = `${name} ${key}`;
      if (!cache.has(at)) {
        put(null); // That of another time would be wrong.
        status.textContent = "Getting the layers…";
      }
      try {
        const data = await get(at, method, { ...file, ...more });
        put(data);
        if (data.note) notes.push(data.note);
        if (name === "counties" && !data.counties.length) notes.push("There are no US counties on this map.");
      } catch (error) {
        notes.push(error.message);
      }
    });
    await Promise.all(work);
    return notes;
  }

  /** Color the map with the choices of the menu. */
  async function repaint() {
    if (!map) return;
    const colorMaps = await colorMapsOf();
    map.data = inUnits(map.original);
    palette.fillUnits(map.data);
    const style = { reverse: tint.reverse, vmin: numberOf(tint.vmin), vmax: numberOf(tint.vmax) };
    wrong.textContent = "";
    try {
      paintMap(map, colorMaps, { cmap: tint.cmap || map.data.cmap, ...style }, parts);
    } catch (error) {
      wrong.textContent = error.message;
    }
  }

  /** The variable that the choice of colors is for. */
  let tinted = "";
  async function show(answer, question) {
    // The same colors for all times of a variable, wide enough for all seen so far.
    const kind = sameKey(question.field);
    if (tinted !== kind) palette.reset(); // Colors belong to a variable.
    tinted = kind;
    if (colors?.kind !== kind) colors = { kind, vmin: answer.vmin, vmax: answer.vmax };
    colors.vmin = Math.min(colors.vmin, answer.vmin);
    colors.vmax = Math.max(colors.vmax, answer.vmax);
    const original = { ...answer, vmin: colors.vmin, vmax: colors.vmax };
    const data = inUnits(original);
    let moved = true;
    if (map) moved = map.setData(data);
    else {
      map = new HerbieMap(data, () => undefined);
      const [x0, x1, y0, y1] = data.box;
      map.canvas.style.aspectRatio = String(Math.min(2, Math.max(0.8, (x1 - x0) / (y1 - y0))));
      map.element.append(zoomButtons(map));
      stage.replaceChildren(map.element);
    }
    map.valid = validTime(question.run, question.step);
    map.original = original;
    map.marker = section ? null : answer.place;
    map.setLine(answer.way);
    caption.textContent = data.title;
    palette.fillColors(await colorMapsOf(), data.cmap, data.suggested);
    await repaint();
    if (!moved) return;
    const { key, showsLand } = data;
    const file = { ...question, field: answer.field };
    ask("base", file).then((lines) => key === map.data.key && map.setLines(lines), () => undefined);
    if (showsLand) ask("land", file).then((land) => key === map.data.key && map.setLand(land), () => undefined);
  }

  function follow(next) {
    if (!next) return undefined;
    active = next;
    tellPlayer(); // Another variable or layer has to be loaded for every time.
    return work();
  }
  /** Mark a place of the cross-section, by its number on the line. */
  function point(at) {
    if (!map?.line) return;
    map.marker = at === null ? null : map.line[at];
    map.draw();
  }
  /** How many maps have space, with their layers. The names of layers are before the keys of maps, which begin with "[". */
  const room = () => {
    const maps = [...cache.keys()].filter((at) => at.startsWith("[")).length;
    return maps ? Math.max(4, Math.floor((0.9 * mostKept() * maps) / kept)) : 4;
  };
  const keyOf = (item) => keyFor(wanted(item)) + JSON.stringify([[...layers.overlays], layers.barbs]);
  return Object.assign(follow, { room, keyOf, load, has, isLoading, repaint, point, goThrough: (list) => (moments = list) });
}

// --- Skew-T ------------------------------------------------------------------

/** Choose one lead time of the run, or go to the one before or after it. */
function leadTime(steps, run, changed) {
  const use = (i) => {
    series.step = steps[i];
    list.selectedIndex = i;
    changed();
  };
  const list = select(steps.map((n) => [`F${pad(n)}  valid ${utc(validTime(run, n))} UTC`, n]), series.step, use);
  const move = (by) => {
    const next = steps.indexOf(series.step) + by;
    if (next in steps) use(next);
  };
  return group(
    "Lead time",
    el("button", { onclick: () => move(-1), title: "Earlier lead time", ariaLabel: "Earlier lead time" }, "◀"),
    list,
    el("button", { onclick: () => move(1), title: "Later lead time", ariaLabel: "Later lead time" }, "▶"),
  );
}

function soundingView(place, begin) {
  const wish = state.sounding;
  const { steps, run } = series.start;
  const status = el("p", { className: "status", role: "status" });
  const output = el("div");
  const points = el("div", { className: "controls" });
  const tabs = el("div");
  const step = leadTime(steps, run, () => load());
  const levels = [
    ["Every 50 hPa (faster)", 50],
    ["All levels", 0],
  ];
  const params = () => ({
    ...{ model: state.model, options: options(), provider: state.provider, run, step: series.step },
    ...{ points: [state.points[wish.point]], every: wish.every },
  });
  const save = saveButton("skew-T", "Save this diagram as PNG, PDF or SVG.");
  save.hidden = true;
  const python = pythonButton("skew-T");
  const data = dataButton("skew-T");
  python.hidden = data.hidden = true;
  /** What the diagram on the page was made with. */
  /** @type {any} */ let made = null;
  imageMenu(output, "skew-T", () => ({ ...made, plot: "sounding" }), {
    method: "sounding",
    name: (times) => `${made.model}_${times}_skewt_${made.points[0].name.replace(/\W+/g, "-")}`,
    params: () => made,
  });
  const draw = el("button", { className: "primary", onclick: () => load() }, "Draw Skew-T");
  const hint = el("span", { className: "dim" });

  let loads = 0;
  /** The point of the diagram that is shown. */
  /** @type {any} */ let drawn = null;
  async function load() {
    drawn = state.points[wish.point];
    useOne({ run, step: series.step });
    if (!state.points.length) return;
    const mine = ++loads;
    const wanted = () => mine === loads && output.isConnected;
    status.className = "status busy";
    status.textContent = "Looking for the levels…";
    output.classList.add("old"); // The diagram that is there is for another point or time.
    try {
      const asked = params();
      const result = await ask("sounding", asked, (event) => {
        if (!wanted()) return;
        const size = event.size ? ` (${Math.round(event.size / 1e6).toLocaleString()} MB)` : "";
        status.textContent = `Downloading ${event.fields} fields${size}…`;
      });
      if (!wanted() || result.stopped) return;
      status.className = "status";
      status.textContent = "";
      save.hidden = python.hidden = data.hidden = false;
      made = asked;
      const image = el("img", { src: `data:image/png;base64,${result.image}`, alt: `Skew-T: ${result.title}` });
      output.replaceChildren(el("div", { className: "figure" }, image));
    } catch (error) {
      if (!wanted()) return;
      status.className = "status error";
      status.textContent = error.message;
      output.replaceChildren();
      save.hidden = python.hidden = data.hidden = true;
    } finally {
      if (wanted()) output.classList.remove("old");
    }
  }
  function fillPoints() {
    wish.point = Math.min(wish.point, Math.max(0, state.points.length - 1));
    draw.disabled = !state.points.length;
    hint.textContent = state.points.length ? "" : "Add a point first.";
    tabs.replaceChildren(pointTabs(state.points, () => wish.point, (i) => {
      wish.point = i;
      load();
    }));
    points.replaceChildren(
      runPicker(begin),
      step,
      group("Levels", select(levels, wish.every, (i) => {
        wish.every = levels[i][1];
        remember();
      })),
    );
  }
  fillPoints();
  const pointsNew = () => {
    fillPoints();
    const next = state.points[wish.point];
    // Another point replaces the diagram that is there.
    if (drawn && next && !samePlace(drawn, next)) load();
  };
  place.replaceChildren(pointList(pointsNew), el("h3", {}, "Time and levels"), points, el("div", { className: "buttons" }, draw, save, python, data, hint), tabs, status, output);
  useOne({ run, step: series.step });
  if (wish.now) {
    wish.now = false;
    load();
  }
}
