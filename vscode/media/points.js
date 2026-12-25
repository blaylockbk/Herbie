// @ts-check
/* global HerbieMap, bytes, ask, el, group, labeled, select, vscode, state, look, pad, model, options, remember, today */
/* global openApp, isFires, datePicker, firstDay, lastDay, setDate, validTime, utc, fromNow, period, inUnits, paintMap, scaleParts, pretty, short, colorMaps */
// Time series and soundings at points.
"use strict";

/** The first choices for a new time series, by the names of each center. */
const USUAL = [
  { text: "Temperature", names: ["2t", "TMP", "AirTemp"], level: /^2 m above ground$/ },
  { text: "Humidity", names: ["2r", "RH", "RelativeHumidity"], level: /^2 m above ground$/ },
  { text: "Wind", names: ["10si", "Wind speed", "WIND", "WindSpeed"], level: /^10 m above ground$/ },
  { text: "Gusts", names: ["10fg", "i10fg", "GUST", "WindGust"], level: /^(surface|10 m above ground)$/ },
];

/** What most people look at first on a map; a click shows it. */
const COMMON = [
  ...USUAL,
  { text: "Reflectivity", names: ["REFC"], level: /entire atmosphere/ },
  { text: "Precipitation", names: ["APCP", "tp", "Precip-Accum"], level: /^surface$/ },
  { text: "Sea level pressure", names: ["MSLMA", "PRMSL", "MSLET", "msl", "Pressure"], level: /sea level|^surface$/ },
  { text: "Cloud cover", names: ["TCDC", "tcc", "TotalCloudCover"], level: /entire atmosphere|^surface$/ },
  { text: "CAPE", names: ["CAPE", "mucape"], level: /^surface$/ },
  { text: "Snow depth", names: ["SNOD", "sde", "sd"], level: /^surface$/ },
];

/** What the page keeps while the user looks at something else. */
const series = {
  /** @type {any} */ start: null,
  /** @type {any[]} */ fields: [],
  /** @type {any} */ mapField: null,
  /** @type {any} */ request: null,
  /** @type {Map<string, any>} */ results: new Map(),
  run: "",
  step: 0,
  /** The run to begin with, if the user comes from a map. */
  wanted: "",
  token: 0,
};

const spot = ({ name, lat, lon }) => `${name || "Point"} (${lat.toFixed(2)}, ${lon.toFixed(2)})`;

/** Name a field for people, such as "Temperature, 2 m above ground". */
function fieldName(field) {
  const time = period(field.time ?? "");
  const hours = time && (time.from === 0 ? "since the start" : `${short(time.length)} h`);
  const kinds = { acc: "total", ave: "average", max: "highest", min: "lowest" };
  const name = field.derived || !field.name ? field.variable : field.name;
  return [name, field.level, time && `${kinds[time.kind] ?? time.kind} ${hours}`, field.extra]
    .filter(Boolean)
    .join(", ");
}

/** What tells a field apart from others, also in a file for another time. */
const sameKey = (field) => {
  const time = period(field.time ?? "");
  return JSON.stringify([
    ...[field.variable, field.level, field.extra, field.special],
    time && [time.kind, time.from === 0 || time.length],
  ]);
};

// --- Points -----------------------------------------------------------------

const samePlace = (a, b) => Math.hypot(a.lat - b.lat, a.lon - b.lon) < 0.005;

function addPoint(point) {
  if (!state.points.some((other) => samePlace(other, point))) state.points.push(point);
  remember();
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
}

/** A button that saves a point as a place, or removes it from the saved ones. */
function star(point) {
  const saved = state.places.find((place) => samePlace(place, point));
  const name = point.name || "this point";
  const title = saved ? `Remove ${saved.name} from your saved places` : `Save ${name} for later`;
  const button = el("button", {
    ...{ className: "star", title, ariaLabel: title },
    onclick: () => vscode.postMessage({ type: saved ? "forgetPlace" : "savePlace", place: saved ?? point }),
  }, saved ? "★" : "☆");
  button.setAttribute("aria-pressed", String(Boolean(saved)));
  return button;
}

/** The saved places; a click shows one, or takes it away again. */
function savedPlaces() {
  const chips = el("div", { className: "chips" });
  const box = group("Saved places", chips);
  const fill = () => {
    box.hidden = !state.places.length;
    chips.replaceChildren(
      ...state.places.map((place) => {
        const index = state.points.findIndex((point) => samePlace(point, place));
        const toggle = el("button", {
          title: `${index < 0 ? "Use" : "Do not use"} ${spot(place)}`,
          onclick: () => {
            if (index < 0) {
              state.sounding.point = state.points.push({ ...place }) - 1;
            } else {
              state.points.splice(index, 1);
            }
            remember();
            pointsChanged();
            // The buttons are new now; keep the place of the keyboard.
            /** @type {any} */ (chips.children[state.places.indexOf(place)])?.lastChild.focus();
          },
        }, place.name);
        toggle.setAttribute("aria-pressed", String(index >= 0));
        return el("span", { className: "chip place" }, star(place), toggle);
      }),
    );
  };
  fill();
  return { box, fill };
}

/** The points as chips, each with a button to remove it. */
function chipList(empty, changed) {
  const list = el("div", { className: "chips" });
  const fill = () => {
    list.replaceChildren(
      ...state.points.map((point) => {
        const remove = el("button", {
          title: `Remove ${point.name || "this point"}`,
          onclick: () => {
            state.points.splice(state.points.indexOf(point), 1);
            remember();
            pointsChanged();
          },
        }, "✕");
        // Fires come and go, so only other points can be saved.
        return el("span", { className: "chip" }, isFires ? "" : star(point), spot(point), remove);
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
  const hint = "Add a point to begin: type it here, choose a saved place, or click Pick a Point on a map of Explore & Map.";
  const saved = savedPlaces();
  const list = chipList(hint, () => (saved.fill(), changed()));
  const problem = el("p", { className: "error" });
  const name = el("input", { placeholder: "optional", size: 16 });
  const place = el("input", { placeholder: "40.76, -111.89", size: 18 });
  const add = () => {
    const found = readPlace(place.value);
    problem.textContent = found ? "" : "Write the latitude and the longitude, such as 40.76, -111.89.";
    if (!found) return;
    addPoint({ name: name.value.trim() || `Point ${state.points.length + 1}`, ...found });
    name.value = place.value = "";
    pointsChanged();
  };
  for (const input of [name, place]) {
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") add();
    });
  }
  return el(
    "section",
    {},
    el("h3", {}, "Points"),
    list,
    el(
      "div",
      { className: "controls" },
      group(
        "Add a point",
        labeled("Latitude, longitude", place),
        labeled("Name", name),
        el("button", { onclick: add }, "Add Point"),
      ),
      saved.box,
    ),
    problem,
  );
}

/** The table stays while the user chooses another run or model. */
const fireTable = el("div", { className: "fires" });

/** The fires to choose from, and those that are chosen. */
function firePicker(changed) {
  const list = chipList("Choose one or more fires in the table.", () => {
    fireTable.dispatchEvent(new Event("chosen"));
    changed();
  });
  if (!fireTable.childElementCount) fireList(fireTable);
  return el("section", {}, el("h3", {}, "Fires"), fireTable, list);
}

/** List the wildfires in the United States, to choose some as points. */
async function fireList(place) {
  place.replaceChildren(el("p", { className: "status busy" }, "Getting the list of fires…"));
  let fires;
  try {
    ({ fires } = await ask("fires", {}));
  } catch (error) {
    const again = el("button", { className: "link", onclick: () => fireList(place) }, "Try again");
    place.replaceChildren(el("p", { className: "error" }, `${error.message} `, again));
    return;
  }
  const filter = el("input", {
    type: "search",
    placeholder: `Filter ${fires.length.toLocaleString()} fires by name or state`,
    oninput: () => fill(),
  });
  const body = el("tbody");
  /** @type {Map<HTMLInputElement, any>} */ const boxes = new Map();
  const chosen = (fire) => state.points.find((point) => point.lat === fire.lat && point.lon === fire.lon);
  function fill() {
    const words = filter.value.toLowerCase().split(/\s+/).filter(Boolean);
    const found = fires.filter((fire) => {
      const text = `${fire.name} ${fire.state}`.toLowerCase();
      return words.every((word) => text.includes(word));
    });
    boxes.clear();
    body.replaceChildren(
      ...found.slice(0, 200).map((fire) => {
        const box = el("input", {
          type: "checkbox",
          checked: Boolean(chosen(fire)),
          onchange: () => {
            const point = chosen(fire);
            if (point) state.points.splice(state.points.indexOf(point), 1);
            else addPoint({ name: `${fire.name} Fire`, lat: fire.lat, lon: fire.lon });
            remember();
            pointsChanged();
          },
        });
        box.setAttribute("aria-label", `${fire.name} Fire`);
        boxes.set(box, fire);
        const cells = [
          fire.name,
          fire.state,
          fire.acres === null ? "" : Math.round(fire.acres).toLocaleString(),
          fire.contained === null ? "" : `${fire.contained} %`,
          fire.began,
        ];
        return el("tr", {}, el("td", {}, box), ...cells.map((text) => el("td", {}, text)));
      }),
    );
  }
  fill();
  // The rows stay, so that the keyboard does not lose its place.
  place.addEventListener("chosen", () => {
    for (const [box, fire] of boxes) box.checked = Boolean(chosen(fire));
  });
  const heads = ["", "Fire", "State", "Acres", "Contained", "Discovered"];
  place.replaceChildren(
    filter,
    el(
      "div",
      { className: "fire-table" },
      el("table", {}, el("thead", {}, el("tr", {}, ...heads.map((text) => el("th", {}, text)))), body),
    ),
    el(
      "p",
      { className: "dim" },
      "Wildfires that are not reported as out, from the National Interagency Fire Center (WFIGS). " +
        "The place is where the fire began. Do not use this for decisions about safety.",
    ),
  );
}

// --- Run ---------------------------------------------------------------------

/** Ask for a run, or the newest one, with its lead times and variables. */
async function loadStart(run = "") {
  const mine = ++series.token;
  const file = { model: state.model, options: options(), provider: state.provider, run };
  // Without a run, it is the newest one, or that of the day which the user chose.
  if (!run && state.picked) Object.assign(file, { day: state.date });
  const start = await ask("begin", file);
  if (mine !== series.token) return null;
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
    el("button", { onclick: newest, title: "Use the newest run that has files" }, "Newest Run"),
  );
}

/**
 * Show an application for points.
 * @param {HTMLElement} place
 */
async function showPoints(place) {
  const show = state.view === "sounding" ? soundingView : seriesView;
  const open = () => place.isConnected;
  const begin = async (run) => {
    place.replaceChildren(el("p", { className: "status busy" }, "Looking for the run…"));
    try {
      const start = await loadStart(run);
      if (!start || !open()) return;
      show(place, begin);
    } catch (error) {
      if (!open()) return;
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

const placeKey = () => JSON.stringify([state.model, options(), state.provider, state.date]);

// --- Time series ------------------------------------------------------------

function seriesView(place, begin) {
  const { fields, specials, run } = series.start;
  const every = [...fields, ...specials.filter((item) => !item.categories)];
  // The same variables as before, if this model has them.
  const keys = new Set(every.map(sameKey));
  series.fields = series.fields.filter((field) => keys.has(sameKey(field)));
  if (series.mapField && !keys.has(sameKey(series.mapField))) series.mapField = null;
  if (!series.fields.length) {
    // For fires, it is humidity and wind that matter most.
    const first = isFires ? USUAL.slice(1) : USUAL.slice(0, 1);
    series.fields.push(...first.map((item) => usual(item, every)).filter(Boolean));
  }
  const plan = state.series;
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
      group("Lead times", input("steps", "Hours", "For example 0-48/3; empty for all", { placeholder: "all", size: 10 })),
    );
  }
  fillTimes();

  // --- Variables ---
  const chips = el("div", { className: "chips" });
  const picker = el("select", { className: "wide" });
  picker.setAttribute("aria-label", "Variable to add");
  picker.append(...every.map((field, i) => el("option", { value: String(i) }, fieldName(field))));
  function addField(field) {
    if (field && !series.fields.some((other) => sameKey(other) === sameKey(field))) series.fields.push(field);
    fillFields();
  }
  function fillFields() {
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
    draw.disabled = !series.fields.length || !state.points.length;
    tellPlan();
  }
  const quick = USUAL.map((item) => [item.text, usual(item, every)]).filter(([, field]) => field);

  // --- Start and stop ---
  const planned = el("span", { className: "dim" });
  const status = el("p", { className: "status", role: "status" });
  const draw = el("button", { className: "primary", onclick: () => load() }, "Draw Time Series");
  const stop = el("button", { hidden: true, onclick: () => ask("stop", { what: "series" }) }, "Stop");
  const output = el("div", { className: "series" });
  const params = () => ({
    ...{ model: state.model, options: options(), provider: state.provider },
    ...{ ...plan, run },
    points: [...state.points],
    fields: [...series.fields],
  });
  async function tellPlan() {
    try {
      const { files, runs } = await ask("plan", params());
      if (!state.points.length) {
        planned.textContent = isFires ? "Choose a fire first." : "Add a point first.";
        return;
      }
      planned.textContent =
        `${files.toLocaleString()} files of ${runs.length} run${runs.length === 1 ? "" : "s"}` + sizeOf(files);
    } catch (error) {
      planned.textContent = error.message;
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
      const { stopped } = await ask("series", request, (event) => {
        if (!wanted()) return;
        if (event.files !== undefined) {
          total = event.files;
          request.range = event.range.map((time) => validTime(time, 0).getTime());
        }
        else {
          results.set(`${event.run}|${event.step}`, event);
          later();
        }
        status.textContent = `Reading files… ${results.size} of ${total}`;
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
      chips,
      el(
        "div",
        { className: "controls" },
        ...(quick.length
          ? [group("Common", ...quick.map(([text, field]) => el("button", { onclick: () => addField(field) }, `+ ${text}`)))]
          : []),
        group("All variables", picker, el("button", { onclick: () => addField(every[Number(picker.value)]) }, "Add")),
      ),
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
  return [
    `${(all.length - missing - wrong.length).toLocaleString()} of ${total.toLocaleString()} files read.`,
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
  const follow = momentMap(side, request);
  const save = () => {
    const what = request.fields.map((field) => field.variable.replace(/\W+/g, "-")).join("_").slice(0, 60);
    return `${request.model}_series_${what}`;
  };
  const buttons = el(
    "div",
    { className: "buttons" },
    el("button", {
      onclick: () =>
        vscode.postMessage({
          ...{ type: "saveFigure", method: "seriesFigure", name: save() },
          params: { title: `${request.model} forecasts`, plots: plots() },
        }),
    }, "Save Figure…"),
    el("button", {
      onclick: () => vscode.postMessage({ type: "saveText", name: `${save()}.csv`, text: table() }),
    }, "Save Values…"),
  );
  output.replaceChildren(el("div", {}, charts, buttons), side);
  /** @type {null | { run: string, step: number, point: number, field: number }} */ let active = null;
  let held = false;
  /** @type {(() => void)[]} */ let marks = [];

  /** The lines of one plot, the oldest run first, in the units that the user has chosen. */
  function linesOf(field, point) {
    const runs = new Map();
    let about = null;
    for (const item of results.values()) {
      const found = item.fields?.[field];
      if (!found) continue;
      if (!about && found.units) about = found;
      const value = found.values[point];
      if (!runs.has(item.run)) runs.set(item.run, []);
      runs.get(item.run).push({ run: item.run, step: item.step, value, time: validTime(item.run, item.step).getTime() });
    }
    const unit = look.units[about?.kind];
    const [factor, offset] = about?.choices?.[unit] ?? [1, 0];
    const lines = [...runs.entries()].sort(([a], [b]) => (a < b ? -1 : 1));
    for (const [, line] of lines) {
      line.sort((a, b) => a.step - b.step);
      for (const item of line) if (item.value !== null) item.value = item.value * factor + offset;
    }
    const units = factor === 1 && offset === 0 ? (about?.units ?? "") : unit;
    return { lines: lines.map(([run, items]) => ({ run, items })), units, about };
  }

  const isDirection = (field) => /direction/i.test(`${field.variable} ${field.name}`);

  function plots() {
    return request.points.flatMap((point, i) =>
      request.fields.map((field, k) => {
        const { lines, units } = linesOf(k, i);
        return {
          name: `${spot(point)}  ${fieldName(field)}`,
          units,
          dots: isDirection(field),
          lines: lines.map(({ run, items }) => ({
            run,
            times: items.map((item) => utc(new Date(item.time))),
            values: items.map((item) => item.value),
          })),
        };
      }),
    );
  }

  function table() {
    const quote = (text) => `"${String(text).replaceAll('"', '""')}"`;
    const rows = ["point,latitude,longitude,variable,units,run_utc,lead_time_h,valid_time_utc,value"];
    request.points.forEach((point, i) => {
      request.fields.forEach((field, k) => {
        const { lines, units } = linesOf(k, i);
        for (const { run, items } of lines) {
          for (const item of items) {
            if (item.value === null) continue;
            rows.push([
              ...[quote(point.name), point.lat, point.lon, quote(fieldName(field)), quote(units), run, item.step],
              ...[utc(new Date(item.time)), Number(item.value.toPrecision(6))],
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
    if (next) follow(next);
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
      ...request.points.flatMap((point, i) => [
        el("h3", {}, spot(point)),
        ...request.fields.map((field, k) => {
          const { lines, units, about } = linesOf(k, i);
          if (!lines.some(({ items }) => items.some((item) => item.value !== null))) {
            const outside = lines.length && lines.every(({ items }) => items.every((item) => item.value === null));
            const text = outside ? "no values here. The point may be outside of the model's area." : "no values yet.";
            return el("p", { className: "dim" }, `${fieldName(field)}: ${text}`);
          }
          const chart = lineChart({
            ...{ lines, width, range, dots: isDirection(field) },
            label: `${fieldName(field)} at ${spot(point)}`,
            units,
            onPick: (item) => !held && activate({ ...item, point: i, field: k }),
            onHold: (item) => {
              hold(!held);
              activate({ ...item, point: i, field: k });
            },
          });
          marks.push(() => chart.mark(active, active?.point === i && active.field === k));
          return el(
            "div",
            { className: "chart" },
            el("div", { className: "chart-title" }, fieldName(field), " ", unitPicker(about, units, draw)),
            chart.element,
          );
        }),
      ]),
      seriesLegend(results),
    );
    for (const mark of marks) mark();
    if (!active) {
      // The first map shows the newest run, so that there is something to see.
      const last = [...results.values()]
        .filter((item) => item.fields)
        .sort((a, b) => (a.run === b.run ? a.step - b.step : a.run < b.run ? 1 : -1))[0];
      if (last) activate({ run: last.run, step: last.step, point: 0, field: 0 });
    }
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
function lineChart({ lines, width, range, units, dots, label, onPick, onHold }) {
  const height = 190;
  const edge = { left: 46, right: 10, top: 8, bottom: 34 };
  const svg = (tag, attributes = {}, ...children) => {
    const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
    node.append(...children);
    return node;
  };
  const values = lines.flatMap(({ items }) => items.map((item) => item.value)).filter((value) => value !== null);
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
  lines.forEach(({ items }, i) => {
    const color = runColor(i, lines.length);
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
      root.append(svg("path", { d: path, fill: "none", stroke: color, "stroke-width": last ? 2.4 : 1.5, "stroke-linejoin": "round" }));
    }
    if (dots || items.length === 1) {
      for (const item of items) {
        if (item.value !== null) root.append(svg("circle", { cx: x(item.time), cy: y(item.value), r: 2.4, fill: color }));
      }
    }
  });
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
    act({ run: one.item.run, step: one.item.step });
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
    const line = active ? lines.findIndex(({ run }) => run === active.run) : -1;
    const item = lines[line]?.items.find((one) => one.step === active.step);
    const hidden = !item || item.value === null;
    for (const node of [cross, dot]) node.setAttribute("visibility", hidden ? "hidden" : "visible");
    tip.hidden = hidden || !mine;
    if (hidden) return;
    const [px, py] = [x(item.time), y(item.value)];
    cross.setAttribute("x1", String(px));
    cross.setAttribute("x2", String(px));
    dot.setAttribute("cx", String(px));
    dot.setAttribute("cy", String(py));
    dot.setAttribute("fill", runColor(line, lines.length));
    if (!mine) return;
    tip.replaceChildren(
      el("strong", {}, `${Number(item.value.toPrecision(4)).toLocaleString()} ${pretty(units)}`),
      el("div", {}, `Valid ${utc(new Date(item.time))} UTC (${fromNow(new Date(item.time))})`),
      el("div", {}, `Run ${item.run} UTC, F${pad(item.step)}`),
    );
    const right = px > width / 2;
    Object.assign(tip.style, { left: right ? "" : `${px + 12}px`, right: right ? `${width - px + 12}px` : "", top: "6px" });
  }
  return { element: el("div", { className: "plot" }, root, tip), mark };
}

const pad2 = (number) => String(number).padStart(2, "0");

/**
 * The map around a point, which follows the time that is looked at.
 * @returns {(active: any) => void}
 */
function momentMap(place, request) {
  const every = [...series.start.fields, ...series.start.specials];
  const parts = scaleParts();
  const caption = el("p", { className: "title" });
  const status = el("p", { className: "status", role: "status" });
  const stage = el("div", {});
  /** @type {any} */ let map = null;
  /** @type {any} */ let active = null;
  /** @type {any} */ let colors = null;
  let shown = "";
  let running = false;
  const cache = new Map();

  const picker = el("select", {
    onchange: () => {
      series.mapField = every[Number(picker.value)] ?? null;
      colors = null;
      follow(active);
    },
  });
  picker.append(
    el("option", { value: "" }, "The variable of the plot"),
    ...every.map((field, i) => el("option", { value: String(i) }, fieldName(field))),
  );
  if (series.mapField) picker.value = String(every.findIndex((field) => sameKey(field) === sameKey(series.mapField)));
  const reaches = [50, 100, 200, 400, 800];
  const reach = select(reaches.map((km) => [`${km} km`, km]), state.series.reach, (i) => {
    state.series.reach = reaches[i];
    remember();
    colors = null;
    follow(active);
  });
  const sounding = el("button", {
    onclick: () => {
      if (!active) return;
      openApp("sounding", { at: { run: active.run, step: active.step }, point: request.points[active.point] });
    },
  }, "Skew-T for This Time");
  place.replaceChildren(
    el("div", { className: "controls" }, labeled("Map shows", picker), labeled("Distance", reach), sounding),
    caption,
    stage,
    parts.scale,
    parts.legend,
    status,
    el("p", { className: "dim" }, "The map follows the pointer on the plots. Click a plot to hold a time, and again to let go."),
  );
  parts.scale.hidden = parts.legend.hidden = true;

  const wanted = () => {
    const field = series.mapField ?? request.fields[active.field];
    const { lat, lon } = request.points[active.point];
    const around = { lat, lon, reach: state.series.reach };
    return {
      ...{ model: request.model, options: request.options, provider: request.provider },
      ...{ run: active.run, step: active.step, field, around },
    };
  };

  /** Load the newest wish, one at a time, because the pointer is faster than the network. */
  async function work() {
    if (running) return;
    running = true;
    try {
      for (;;) {
        const question = wanted();
        const key = JSON.stringify([question.run, question.step, sameKey(question.field), question.around]);
        if (key === shown || !place.isConnected) break;
        status.className = "status busy";
        status.textContent = "Getting the map…";
        try {
          if (!cache.has(key)) cache.set(key, await ask("moment", question));
          if (cache.size > 80) cache.delete(cache.keys().next().value);
          shown = key;
          await show(cache.get(key), question);
          status.className = "status";
          status.textContent = "";
        } catch (error) {
          shown = key;
          status.className = "status error";
          status.textContent = error.message;
        }
      }
    } finally {
      running = false;
    }
  }

  async function show(answer, question) {
    // The same colors for all times of a variable, wide enough for all seen so far.
    const kind = sameKey(question.field);
    if (colors?.kind !== kind) colors = { kind, vmin: answer.vmin, vmax: answer.vmax };
    colors.vmin = Math.min(colors.vmin, answer.vmin);
    colors.vmax = Math.max(colors.vmax, answer.vmax);
    const data = inUnits({ ...answer, vmin: colors.vmin, vmax: colors.vmax });
    let moved = true;
    if (map) moved = map.setData(data);
    else {
      map = new HerbieMap(data, () => undefined);
      const [x0, x1, y0, y1] = data.box;
      map.canvas.style.aspectRatio = String(Math.min(2, Math.max(0.8, (x1 - x0) / (y1 - y0))));
      stage.replaceChildren(map.element);
    }
    map.marker = answer.place;
    caption.textContent = data.title;
    paintMap(map, await (colorMapsOf()), { cmap: data.cmap, reverse: false, vmin: null, vmax: null }, parts);
    if (!moved) return;
    const { key, showsLand } = data;
    const file = { ...question, field: answer.field };
    ask("base", file).then((lines) => key === map.data.key && map.setLines(lines), () => undefined);
    if (showsLand) ask("land", file).then((land) => key === map.data.key && map.setLand(land), () => undefined);
  }

  function follow(next) {
    if (!next) return;
    active = next;
    work();
  }
  return follow;
}

// --- Skew-T ------------------------------------------------------------------

function soundingView(place, begin) {
  const wish = state.sounding;
  const { steps, run } = series.start;
  const status = el("p", { className: "status", role: "status" });
  const output = el("div");
  const points = el("div", { className: "controls" });
  const step = select(steps.map((n) => [`F${pad(n)}  valid ${utc(validTime(run, n))} UTC`, n]), series.step, (i) => {
    series.step = steps[i];
    load();
  });
  const levels = [
    ["Every 50 hPa (faster)", 50],
    ["All levels", 0],
  ];
  const move = (by) => {
    const next = steps[steps.indexOf(series.step) + by];
    if (next === undefined) return;
    series.step = next;
    step.selectedIndex = steps.indexOf(next);
    load();
  };
  const params = () => ({
    ...{ model: state.model, options: options(), provider: state.provider, run, step: series.step },
    ...{ points: [state.points[wish.point]], every: wish.every },
  });
  const save = el("button", {
    hidden: true,
    onclick: () => {
      const time = run.replace(/\D/g, "").slice(0, 10);
      const name = state.points[wish.point].name.replace(/\W+/g, "-");
      vscode.postMessage({
        ...{ type: "saveFigure", method: "sounding", params: params() },
        name: `${state.model}_${time}_F${pad(series.step)}_skewt_${name}`,
      });
    },
  }, "Save Figure…");
  const draw = el("button", { className: "primary", onclick: () => load() }, "Draw Skew-T");
  const hint = el("span", { className: "dim" });

  let loads = 0;
  async function load() {
    if (!state.points.length) return;
    const mine = ++loads;
    const wanted = () => mine === loads && output.isConnected;
    status.className = "status busy";
    status.textContent = "Looking for the levels…";
    try {
      const result = await ask("sounding", params(), (event) => {
        if (!wanted()) return;
        const size = event.size ? ` (${Math.round(event.size / 1e6).toLocaleString()} MB)` : "";
        status.textContent = `Downloading ${event.fields} fields${size}…`;
      });
      if (!wanted() || result.stopped) return;
      status.className = "status";
      status.textContent = "";
      save.hidden = false;
      const image = el("img", { src: `data:image/png;base64,${result.image}`, alt: `Skew-T: ${result.title}` });
      output.replaceChildren(el("div", { className: "figure" }, image));
    } catch (error) {
      if (!wanted()) return;
      status.className = "status error";
      status.textContent = error.message;
    }
  }
  function fillPoints() {
    wish.point = Math.min(wish.point, Math.max(0, state.points.length - 1));
    draw.disabled = !state.points.length;
    hint.textContent = state.points.length ? "" : "Add a point first.";
    points.replaceChildren(
      ...(state.points.length < 2 ? [] : [group("Point", select(state.points.map((point, i) => [spot(point), i]), wish.point, (i) => {
        wish.point = i;
        load();
      }))]),
      runPicker(begin),
      group(
        "Lead time",
        el("button", { onclick: () => move(-1), title: "Earlier lead time", ariaLabel: "Earlier lead time" }, "◀"),
        step,
        el("button", { onclick: () => move(1), title: "Later lead time", ariaLabel: "Later lead time" }, "▶"),
      ),
      group("Levels", select(levels, wish.every, (i) => {
        wish.every = levels[i][1];
        remember();
      })),
    );
  }
  fillPoints();
  place.replaceChildren(pointList(fillPoints), el("h3", {}, "Time"), points, el("div", { className: "buttons" }, draw, hint, save), status, output);
  if (wish.now) {
    wish.now = false;
    load();
  }
}
