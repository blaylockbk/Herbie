// @ts-check
/* global el, ask, state, series, look, model, options, optionsOf, group, labeled, select, remember, pad, utc, validTime, fromNow, pretty, short, vscode */
/* global runPicker, pointList, fieldChooser, fieldName, sameKey, spot, unitPicker, useRuns, useFiles, tellClicks */
/* global inUnits, colorMapsOf, scaleParts, paintMap, isMissing */
// Gridded Point Forecast: a table for each variable, with a row for each model and a column for each time.
// The files of the model in the banner make the columns, and python/server.py finds what fits them.
"use strict";

/** Most boxes that are asked for at once, as in python/server.py. */
const MOST_BOXES = 1500;

/** What the page keeps while the user looks at something else. */
const heat = {
  /** What was read, by model, time, variable and points. */
  /** @type {Map<string, any>} */ results: new Map(),
  /** Boxes that are being downloaded or read now. */
  /** @type {Set<string>} */ loading: new Set(),
  /** The point whose tab is open. */
  tab: "",
  /** Counts the requests, so that an old one does not end a new one. */
  asked: 0,
  running: false,
  /** Show the newest results, and what the page says about them. */
  show: () => {},
  /** Make the table again, for other models. */
  changed: () => {},
};

/** The rows: the model of the banner, and the others. */
const heatModels = () => [
  { model: state.model, options: options(), provider: state.provider },
  ...(state.compare.models ?? []).map((name) => ({ model: name, options: optionsOf(name) })),
];

function heatView(place, begin) {
  const { fields, specials, run } = series.start;
  const every = [...fields, ...specials.filter((item) => !item.spatial)];
  const plan = state.series;
  // The clicks in the grid choose several runs, so there is no other way here.
  Object.assign(plan, { mode: "run", runs: 1 });
  /** @type {{ run: string, step: number }[]} */ let frames = [];
  const skip = () => Math.max(1, state.compare.skip ?? 1);

  // --- Times ---
  const times = el("div", { className: "controls" });
  function fillTimes() {
    if (!series.picked) {
      const hours = el("input", {
        ...{ value: plan.steps, placeholder: "all", size: 10 },
        onchange: () => {
          plan.steps = hours.value.trim();
          remember();
          tellPlan();
        },
      });
      times.replaceChildren(runPicker(begin), group("Lead times", labeled("Hours", hours, "For example 0-48/3; empty for all")));
      return;
    }
    const { kind, files } = series.picked;
    const { run: at, step } = /** @type {{ run: string, step: number }} */ (state.anchor);
    const about = kind === "valid" ? `Forecasts for ${utc(validTime(at, step))} UTC from ${files.length} runs.` : `F${pad(step)} of ${files.length} runs.`;
    const skips = [1, 2, 3, 6, 12].filter((n) => n === 1 || n === skip() || files.length / n >= 2);
    const list = select(skips.map((n) => [n === 1 ? "All of them" : `One of ${n}`, n]), skip(), (i) => {
      state.compare.skip = skips[i];
      remember();
      tellPlan();
    });
    const whole = () => {
      series.picked = null;
      fillTimes();
      tellPlan();
    };
    times.replaceChildren(
      el("p", {}, about),
      labeled("Runs", list, "Fewer runs need less to download"),
      el("button", { onclick: whole }, "Use a Whole Run"),
    );
  }

  // --- What there is, and what is missing ---
  /** What tells a box apart from all others. */
  const keyOf = (row, { run: began, step }, field) =>
    JSON.stringify([
      ...[row.model, row.options, began, step, sameKey(field), field.limits],
      // The others depend on the first model too.
      row.model === state.model ? row.provider : [state.model, options(), state.compare.runs, state.compare.closest],
      state.points.map(({ lat, lon }) => [lat, lon]),
    ]);

  /** Whether there is an answer that stays. A file that is missing may come later. */
  const isDone = (key) => heat.results.has(key) && !heat.results.get(key).again;

  /** The boxes that have no value yet, one item for each file. */
  function missing() {
    const rows = heatModels();
    return frames.flatMap((frame) =>
      rows.flatMap((row, i) => {
        const left = series.fields.flatMap((field, k) => (isDone(keyOf(row, frame, field)) ? [] : [k]));
        return left.length ? [{ model: i, ...frame, fields: left, keys: left.map((k) => keyOf(row, frame, series.fields[k])) }] : [];
      }),
    );
  }

  const planned = el("span", { className: "dim" });
  const status = el("p", { className: "status", role: "status" });
  const get = el("button", { className: "primary", onclick: () => load() }, "Get Forecasts");
  const stop = el("button", { hidden: true, onclick: () => ask("stop", { what: "heat" }) }, "Stop");
  const save = el("button", { onclick: () => saveValues() }, "Save Values…");
  const output = el("div", { className: "heat" });

  let plans = 0;
  async function tellPlan() {
    const mine = ++plans;
    const files = series.picked?.files.filter((_, i) => i % skip() === 0);
    try {
      const asked = { model: state.model, options: options(), provider: state.provider, ...plan, run, ...(files ? { files } : { known: true }) };
      const { steps } = await ask("plan", asked);
      if (mine !== plans || !place.contains(output)) return;
      useRuns(steps);
      tellClicks();
      frames = steps
        .flatMap(([began, hours]) => hours.map((step) => ({ run: began, step })))
        .sort((a, b) => (a.run === b.run ? a.step - b.step : a.run < b.run ? -1 : 1));
    } catch (error) {
      if (mine !== plans || !place.contains(output)) return;
      frames = [];
      useFiles("No files fit these times.", null);
      planned.textContent = error.message;
      output.replaceChildren();
      get.disabled = true;
      return;
    }
    layout();
  }

  /** Say what the button would get. */
  function tellMissing() {
    const left = missing().length;
    const all = frames.length * heatModels().length;
    get.disabled = !left || !state.points.length || left > MOST_BOXES;
    get.textContent = left && left < all ? "Get What Is Missing" : "Get Forecasts";
    save.hidden = ![...heat.results.values()].some((item) => item.values);
    planned.textContent = !state.points.length
      ? "Add a point first."
      : !series.fields.length
        ? "Add a variable first."
        : left > MOST_BOXES
          ? `That would need ${left.toLocaleString()} files, and ${MOST_BOXES.toLocaleString()} are the most. Choose fewer times or models.`
          : left
            ? `${left.toLocaleString()} file${left === 1 ? "" : "s"} of ${heatModels().length} model${heatModels().length === 1 ? "" : "s"}, only these variables of each`
            : heat.running ? "" : "Everything is here.";
  }

  async function load() {
    const mine = ++heat.asked;
    const wanted = () => mine === heat.asked;
    const cells = missing();
    heat.loading.clear();
    heat.running = true;
    let [done, failed] = [0, 0];
    let first = "";
    const say = (className, text) => {
      status.className = `status${className}`;
      status.textContent = text;
    };
    say(" busy", "Getting the forecasts…");
    stop.hidden = false;
    let waiting = false;
    const later = () => {
      if (waiting) return;
      waiting = true;
      setTimeout(() => {
        waiting = false;
        heat.show();
      }, 100);
    };
    const request = {
      models: heatModels(),
      cells: cells.map(({ keys: _, ...cell }) => cell),
      ...{ fields: [...series.fields], points: [...state.points] },
      ...{ runs: state.compare.runs, closest: state.compare.closest },
    };
    try {
      const { stopped } = await ask("heat", request, (event) => {
        if (!wanted()) return;
        const { keys } = cells[event.cell];
        if (!event.fields) {
          for (const key of keys) heat.loading.add(key);
        } else {
          keys.forEach((key, i) => {
            heat.loading.delete(key);
            heat.results.set(key, event.fields[i]);
            if (event.fields[i].error) {
              failed++;
              first ||= event.fields[i].error;
            }
          });
          done++;
          say(" busy", `Reading files… ${done.toLocaleString()} of ${cells.length.toLocaleString()}`);
        }
        later();
      });
      if (!wanted()) return;
      say("", [
        `${done.toLocaleString()} of ${cells.length.toLocaleString()} files read.`,
        failed && `${failed.toLocaleString()} boxes have no forecast. Point at one to see why, such as: ${first}`,
        stopped && "Stopped.",
      ].filter(Boolean).join(" "));
    } catch (error) {
      if (!wanted()) return;
      say(" error", error.message);
    }
    heat.running = false;
    heat.loading.clear();
    heat.show();
    stop.hidden = true;
  }

  // --- The tables ---
  /** @type {(() => void)[]} */ let fills = [];
  const pointKey = ({ lat, lon }) => `${lat},${lon}`;
  const shown = () => Math.max(0, state.points.findIndex((point) => pointKey(point) === heat.tab));

  /** The day, the time and what else tells a column apart, by what the columns are. */
  function columnOf({ run: began, step }) {
    const time = validTime(began, series.picked?.kind === "valid" ? 0 : step);
    const day = time.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
    return {
      day,
      hour: `${utc(time).slice(11, 13)}Z`,
      more: series.picked?.kind === "lead" ? `${began.slice(11, 13)}Z run` : `F${pad(step)}`,
      title: `Run ${began} UTC, F${pad(step)}, valid ${utc(validTime(began, step))} UTC (${fromNow(validTime(began, step))})`,
    };
  }

  function head() {
    const columns = frames.map(columnOf);
    const days = el("tr", {}, el("th", { className: "corner", scope: "col", rowSpan: 2 }, series.picked?.kind === "valid" ? "Run (UTC)" : "Valid (UTC)"));
    columns.forEach(({ day }, i) => {
      if (i && columns[i - 1].day === day) return;
      let span = 1;
      while (columns[i + span]?.day === day) span++;
      days.append(el("th", { className: "day", scope: "colgroup", colSpan: span }, el("span", {}, day)));
    });
    const hours = columns.map(({ day, hour, more, title }, i) =>
      el("th", { scope: "col", title, className: i && columns[i - 1].day !== day ? "first" : "" }, hour, el("span", {}, more)));
    return el("thead", {}, days, el("tr", {}, ...hours));
  }

  /** The table of a variable. Its boxes stay, so that nothing jumps while the values come. */
  function tableOf(field) {
    const parts = scaleParts();
    const title = el("div", { className: "chart-title" });
    /** @type {{ box: HTMLElement, row: any, frame: any, key: string }[]} */ const boxes = [];
    const rows = heatModels().map((row) =>
      el(
        "tr",
        {},
        el("th", { scope: "row" }, row.model),
        ...frames.map((frame) => {
          const box = el("td");
          boxes.push({ box, row, frame, key: keyOf(row, frame, field) });
          return box;
        }),
      ));
    const table = el("table", { ariaLabel: `${fieldName(field)}, a row for each model and a column for each time` }, head(), el("tbody", {}, ...rows));
    const scroll = el("div", { className: "heat-scroll", tabIndex: 0, role: "region", ariaLabel: fieldName(field) }, table);
    const remark = el("p", { className: "dim", hidden: true }, "* Not quite the same time or hours, or another definition. Point at the box to see what differs.");

    async function fill() {
      const colorMaps = await colorMapsOf();
      const point = shown();
      const found = boxes.map(({ key }) => heat.results.get(key));
      const numbers = found.map((item) => item?.values?.[point] ?? null);
      const about = found.find((item) => item?.units !== undefined);
      const real = numbers.filter((value) => value !== null);
      /** @type {(value: number) => string} */ let colorOf = () => "";
      let [factor, offset, units, digits] = [1, 0, "", 1];
      /** @type {any} */ let map = null;
      parts.scale.hidden = parts.legend.hidden = true;
      if (about) {
        let [low, high] = about.limits ?? [Math.min(...real), Math.max(...real)];
        if (about.centered && !about.limits) [low, high] = [-Math.max(-low, high), Math.max(-low, high)];
        if (!(low < high)) [low, high] = [low - 0.5, high + 0.5];
        const data = inUnits({ ...about, vmin: low, vmax: high, low: 0, scale: 1 });
        [factor, offset] = about.choices[look.units[about.kind]] ?? [1, 0];
        units = data.units;
        const span = (Math.max(...real) - Math.min(...real)) * Math.abs(factor);
        digits = span >= 40 || ["%", "°"].includes(units) ? 0 : span >= 2 ? 1 : 2;
        const inUnit = (value) => value * factor + offset;
        map = {
          ...{ data, names: null },
          setColors(table, part, flip) {
            colorOf = (value) => {
              if (data.hideBelow !== null && value < data.hideBelow) return "";
              const at = 3 * Math.round(255 * (flip ? 1 - part(value) : part(value)));
              return `${table[at]} ${table[at + 1]} ${table[at + 2]}`;
            };
          },
          categories: () => [...new Set(real.map((value) => Math.round(inUnit(value))))].filter((number) => number > 0).sort((a, b) => a - b),
        };
        paintMap(map, colorMaps, { cmap: about.cmap, reverse: false, vmin: null, vmax: null }, parts);
      }
      title.replaceChildren(el("strong", {}, fieldName(field)), about && !map.names ? unitPicker(about, units, () => heat.show()) : "");
      const place = state.points[point];
      let notes = false;
      boxes.forEach(({ box, row, frame, key }, i) => {
        const item = found[i];
        const value = numbers[i] === null ? null : numbers[i] * factor + offset;
        const text = value === null ? "" : (map.names?.[Math.round(value) - 1] ?? (Object.is(Number(value.toFixed(digits)), -0) ? 0 : value).toFixed(digits));
        const isLoading = heat.loading.has(key);
        const color = value === null ? "" : colorOf(value);
        const [red, green, blue] = color.split(" ").map(Number);
        const isPale = 0.299 * red + 0.587 * green + 0.114 * blue > 140;
        box.className = isLoading ? "loading" : !item ? "waiting" : value === null ? "none" : color ? (isPale ? "pale" : "dark") : "clear";
        box.style.background = color ? `rgb(${color})` : "";
        const file = item?.file ?? frame;
        const what = isLoading
          ? "Loading…"
          : !item
            ? isMissing(frame) && row.model === state.model ? "This file is not available" : "Not loaded yet"
            : value === null
              ? (item.error ?? "No value here. The point may be outside of the model's area.")
              : `${text} ${pretty(map.names ? "" : units)}`.trim();
        const { run: began, step } = file;
        box.title = `${row.model}: ${what}\nRun ${began} UTC, F${pad(step)}\nValid ${utc(validTime(began, step))} UTC (${fromNow(validTime(began, step))})${item?.note ? `\n${item.note}` : ""}`;
        const star = value !== null && item.note;
        notes ||= Boolean(star);
        box.replaceChildren(value === null ? el("span", { className: "hidden-text" }, isLoading ? "loading" : item ? "none" : "not loaded") : text, star ? el("sup", {}, "*") : "");
        if (value === null) delete box.dataset.vscodeContext;
        else box.dataset.vscodeContext = JSON.stringify({ value: what, place: `${place.lat}, ${place.lon}`, preventDefaultContextMenuItems: true });
      });
      remark.hidden = !notes;
    }
    fills.push(fill);
    return el("div", { className: "chart" }, title, scroll, parts.scale, parts.legend, remark);
  }

  /** Make the tables, empty where there are no values yet. */
  function layout() {
    fills = [];
    tellMissing();
    if (!frames.length || !state.points.length || !series.fields.length) {
      output.replaceChildren();
      return;
    }
    const tabs = el("div", { className: "tabs", role: "tablist", ariaLabel: "Points", hidden: state.points.length < 2 });
    const heading = el("h3");
    const mark = () => {
      heading.textContent = spot(state.points[shown()]);
      [...tabs.children].forEach((tab, i) => {
        tab.setAttribute("aria-selected", String(i === shown()));
        /** @type {HTMLElement} */ (tab).tabIndex = i === shown() ? 0 : -1;
      });
    };
    const go = (i) => {
      heat.tab = pointKey(state.points[i]);
      mark();
      heat.show();
    };
    state.points.forEach((point, i) => tabs.append(el("button", { role: "tab", title: spot(point), onclick: () => go(i) }, point.name || pointKey(point))));
    tabs.addEventListener("keydown", (event) => {
      const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (!move) return;
      event.preventDefault();
      go((shown() + move + tabs.children.length) % tabs.children.length);
      /** @type {HTMLElement} */ (tabs.children[shown()]).focus();
    });
    mark();
    output.replaceChildren(tabs, heading, ...series.fields.map(tableOf));
    heat.show();
  }
  heat.show = () => {
    if (!output.isConnected) return;
    tellMissing();
    for (const fill of fills) fill();
  };
  heat.changed = layout;

  /** Save all values that are there as a table, in the units of the page. */
  function saveValues() {
    const quote = (text) => `"${String(text).replaceAll('"', '""')}"`;
    const lines = ["point,latitude,longitude,variable,units,model,run_utc,lead_time_h,valid_time_utc,value,note"];
    state.points.forEach((point, i) => {
      for (const field of series.fields) {
        for (const row of heatModels()) {
          for (const frame of frames) {
            const item = heat.results.get(keyOf(row, frame, field));
            const value = item?.values?.[i] ?? null;
            if (value === null) continue;
            const { run: began, step } = item.file ?? frame;
            const unit = look.units[item.kind];
            const [factor, offset] = item.choices[unit] ?? [1, 0];
            lines.push([
              ...[quote(point.name ?? ""), point.lat, point.lon, quote(fieldName(field)), quote(item.choices[unit] ? unit : item.units)],
              ...[row.model, began, step, utc(validTime(began, step)), Number((value * factor + offset).toPrecision(6)), quote(item.note ?? "")],
            ].join(","));
          }
        }
      }
    });
    vscode.postMessage({ type: "saveText", name: `${state.model}_point_forecast.csv`, text: `${lines.join("\n")}\n` });
  }

  const chooser = fieldChooser(fields, every, layout);
  fillTimes();
  place.replaceChildren(
    pointList(layout),
    el("section", {}, el("h3", {}, "Times"), times),
    el("section", {}, el("h3", {}, "Variables"), chooser.element),
    el("div", { className: "buttons" }, get, stop, save, planned),
    ...[status, output],
  );
  if (heat.running) stop.hidden = false;
  tellPlan();
}
