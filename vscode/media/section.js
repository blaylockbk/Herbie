// @ts-check
/* global el, ask, state, series, group, labeled, select, options, remember, pad, look, utc, validTime, pretty, vscode, useOne */
/* global runPicker, leadTime, momentMap, placeSearch, samePlace, spot, usual, COMMON, COLORS, colorMenu, colorMapsOf */
/* global saveButton, moviePlayer, useMovieKeys, useRuns, isMissing, framesOf, sameFile */
/* global numberOf, fieldMenu, megabytes, searchBox:writable, pointsChanged:writable */
// The air between two places, with a map that shows where the line is.
"use strict";

/** The last cross-section of the page, so that it is still there for another run. */
/** @type {any} */ let drawnSection = null;

/** Sections that are drawn already, by all that they show, so that a movie can repeat. */
/** @type {Map<string, any>} */ const drawnSections = new Map();
const MOST_DRAWN = 200;
/** The colors, the axis and the edges of the first section of a movie, for all others. */
const steady = { key: "", is: null };

const EARTH = 6371;
const toRadians = (degrees) => (degrees * Math.PI) / 180;

/** The distance in km between two places, and the place in the middle of the way. */
function middleOf(a, b) {
  const vector = ({ lat, lon }) => {
    const [y, x] = [toRadians(lat), toRadians(lon)];
    return [Math.cos(y) * Math.cos(x), Math.cos(y) * Math.sin(x), Math.sin(y)];
  };
  const [p, q] = [vector(a), vector(b)];
  const angle = Math.acos(Math.min(1, Math.max(-1, p[0] * q[0] + p[1] * q[1] + p[2] * q[2])));
  const [x, y, z] = p.map((value, i) => value + q[i]);
  return {
    distance: angle * EARTH,
    lat: (Math.atan2(z, Math.hypot(x, y)) * 180) / Math.PI,
    lon: (Math.atan2(y, x) * 180) / Math.PI,
  };
}

function sectionView(place, begin) {
  const wish = state.section;
  const { fields, steps, run } = series.start;
  // The points of the other applications are a good beginning.
  const [first, second] = state.points;
  wish.from ??= first ?? null;
  wish.to ??= state.points.find((point) => wish.from && !samePlace(point, wish.from)) ?? second ?? null;

  const status = el("p", { className: "status", role: "status" });
  const output = el("div");
  const hint = el("span", { className: "dim" });
  const draw = el("button", { className: "primary", onclick: () => load() }, "Draw Cross-Section");
  const stop = el("button", { hidden: true, onclick: () => (player.pause(), ask("stop", { what: "section" })) }, "Stop");
  const save = saveButton("cross-section", "Save the cross-section with the map of its line, or all images of the movie as files, a GIF or an MP4.");
  save.hidden = true;

  // --- One time, or many for a movie ---
  const { picked } = series;
  wish.skip ??= 1;
  const chosen = () => {
    const files = picked ? framesOf(picked.kind) : [];
    return files.length ? files.filter((_, i) => i % wish.skip === 0) : [];
  };
  let frames = chosen();
  /** @type {{ run: string, step: number }} */ let now = { run, step: series.step };
  /** Begin with the box that was clicked, or with the one closest to it. */
  function nearest() {
    if (!frames.length) return;
    const all = framesOf(picked?.kind);
    const at = all.findIndex((frame) => sameFile(frame, now));
    now = frames[Math.min(frames.length - 1, Math.round(Math.max(0, at) / wish.skip))];
  }
  nearest();
  const tellFiles = () => {
    if (!frames.length) return useOne(now);
    /** @type {Map<string, number[]>} */ const runs = new Map();
    for (const frame of frames) runs.set(frame.run, [...(runs.get(frame.run) ?? []), frame.step]);
    return useRuns([...runs]);
  };
  const time = el("div", { className: "controls" });
  function fillTime() {
    if (!picked || !frames.length) {
      const use = () => {
        now = { run, step: series.step };
        tellFiles();
        settle();
      };
      time.replaceChildren(runPicker(begin), leadTime(steps, run, use));
      return;
    }
    const all = framesOf(picked.kind);
    const about = {
      run: `All lead times of the run ${run} UTC.`,
      valid: `Every run with a forecast for ${utc(validTime(now.run, now.step))} UTC.`,
      lead: `F${pad(now.step)} of every run.`,
    }[picked.kind];
    const skips = [1, 2, 3, 6, 12].filter((n) => n === 1 || n === wish.skip || all.length / n >= 2);
    const every = select(skips.map((n) => [n === 1 ? "All of them" : `One of ${n}`, n]), wish.skip, (i) => {
      wish.skip = skips[i];
      frames = chosen();
      nearest();
      tellFiles();
      settle();
    });
    const single = () => {
      series.picked = null;
      sectionView(place, begin);
    };
    time.replaceChildren(el("p", {}, about), labeled("Files", every, "Fewer files need less to download"), el("button", { onclick: single }, "Use Only One File"));
  }

  // --- The line ---
  const ends = { from: el("div", { className: "end" }), to: el("div", { className: "end" }) };
  /** @type {{ refresh: () => void }[]} */ let boxes = [];
  function setEnd(name, point) {
    wish[name] = { name: point.name, lat: point.lat, lon: point.lon };
    remember();
    fillEnds();
    changed();
  }
  function fillEnds() {
    boxes = [];
    for (const [name, letter, text] of [["from", "A", "From"], ["to", "B", "To"]]) {
      const now = wish[name];
      const box = placeSearch((point) => setEnd(name, point));
      boxes.push(box);
      // Saved places and points, without those that are the same.
      const known = [...state.places, ...state.points].filter(
        (item, i, all) => all.findIndex((other) => samePlace(other, item)) === i,
      );
      const choices = [["Your places…", null], ...known.map((item) => [item.name || spot(item), item])];
      const saved = select(choices, null, (i) => i && setEnd(name, choices[i][1]));
      saved.setAttribute("aria-label", `${text}: one of your places`);
      ends[name].replaceChildren(
        el("div", { className: "end-name" }, el("b", {}, letter), el("span", { className: "dim" }, text), el("strong", {}, now ? spot(now) : "Search a city below")),
        el("div", { className: "end-choice" }, box.element, ...(known.length ? [saved] : [])),
      );
    }
    swap.disabled = !wish.from || !wish.to;
  }
  const swap = el("button", {
    title: "Swap A and B",
    ariaLabel: "Swap A and B",
    onclick: () => {
      [wish.from, wish.to] = [wish.to, wish.from];
      remember();
      fillEnds();
      changed();
    },
  }, "⇄");
  searchBox = { element: el("div"), refresh: () => boxes.forEach((box) => box.refresh()) };
  pointsChanged = fillEnds;

  // --- What to show ---
  /** @type {any} */ let plan = null;
  const quantities = () =>
    (plan?.choices ?? []).map((item) => ({
      ...{ key: item.key.startsWith("field:") ? item.key : `section:${item.key}`, name: item.variable, words: "" },
      ...{ short: item.variable, title: item.about || item.variable, value: item.key, group: item.group },
      find: `${item.variable} ${item.key} ${item.about}`,
    }));
  const shade = fieldMenu({
    ...{ items: quantities, dialog: "Choose what the colors show" },
    isCurrent: ({ value }) => value === wish.shade,
    choose: ({ value }) => {
      wish.shade = value;
      Object.assign(tint, COLORS);
      palette.reset();
      settle();
    },
  });
  shade.fill("Loading…", "What the colors show");
  const about = el("p", { className: "dim about-shade" });
  const lines = el("span");
  const check = (name, text, title) => {
    const box = el("input", { type: "checkbox", checked: wish[name], onchange: () => ((wish[name] = box.checked), settle()) });
    return el("label", { className: "check", title }, box, text);
  };
  const barbs = check("barbs", "Wind barbs", "North is up, as on a map; a full barb is 10 knots");
  const freezing = check("freezing", "0 °C line", "A blue line where the temperature is 0 °C");
  const tops = [100, 150, 200, 300, 400, 500, 700];
  const top = select(tops.map((level) => [`${level} hPa`, level]), wish.top, (i) => ((wish.top = tops[i]), settle()));
  const kinds = [["Every 50 hPa (faster)", 50], ["All levels", 0]];
  const levels = select(kinds, wish.every, (i) => ((wish.every = kinds[i][1]), settle()));
  function fillChoices() {
    const item = plan.choices.find(({ key }) => key === wish.shade);
    shade.fill(item?.variable ?? "", "What the colors show. Click to choose another variable");
    about.textContent = item?.about ?? "";
    const choices = [["None", ""], ...plan.choices.filter((one) => one.lines).map((one) => [one.variable, one.key])];
    const list = select(choices, wish.lines, (i) => ((wish.lines = choices[i][1]), settle()));
    list.setAttribute("aria-label", "Lines");
    lines.replaceChildren(list);
    /** @type {any} */ (barbs.firstElementChild).disabled = !plan.barbs;
  }

  // --- Colors ---
  const tint = { ...COLORS };
  const palette = colorMenu(tint, { restyled: () => load(), unitChanged: () => load() });

  /** The name of the color map; empty for the automatic one. */
  const colorsNow = () => {
    const name = tint.cmap || (tint.reverse ? (drawnSection?.result.cmap ?? "") : "");
    if (!tint.reverse || !name) return name;
    return name.endsWith("_r") ? name.slice(0, -2) : `${name}_r`;
  };
  const params = (at = now) => ({
    ...{ model: state.model, options: options(), provider: state.provider, run: at.run, step: at.step },
    ...{ from: wish.from, to: wish.to, shade: wish.shade, lines: wish.lines, barbs: wish.barbs, freezing: wish.freezing },
    ...{ top: wish.top, every: wish.every, units: look.units },
    ...{ cmap: colorsNow(), vmin: numberOf(tint.vmin), vmax: numberOf(tint.vmax) },
  });

  /** All that a section shows, but its time. */
  const lookKey = () => JSON.stringify({ ...params(), run: "", step: 0 });
  const keyOf = (at) => JSON.stringify([at.run, at.step, lookKey()]);

  let plans = 0;
  /** Ask what this file can show, and how much there is to download. */
  async function readPlan() {
    const mine = ++plans;
    hint.className = "dim";
    hint.textContent = "Looking for the levels…";
    draw.disabled = true;
    try {
      const answer = await ask("sectionPlan", params());
      if (mine !== plans || !place.contains(hint)) return false;
      plan = answer;
      Object.assign(wish, { shade: plan.shade, lines: plan.lines });
      remember();
      fillChoices();
      const size = plan.size ? `, about ${megabytes(plan.size)}` : "";
      const there = frames.filter((frame) => !isMissing(frame)).length;
      const all = plan.size ? ` All ${there} files are about ${megabytes(plan.size * there)}; they are downloaded while the movie plays.` : "";
      const ready = wish.from && wish.to;
      draw.disabled = !ready;
      hint.textContent = `${ready ? "" : "Choose both places first. "}${plan.levels} levels, ${plan.fields} fields${size} to download${frames.length > 1 ? ` for each file.${all}` : ""}`;
      return Boolean(ready);
    } catch (error) {
      if (mine !== plans || !place.contains(hint)) return false;
      hint.className = "error";
      hint.textContent = error.message;
      return false;
    }
  }
  /** After a choice: the first drawing waits for the button, and the next ones do not. */
  const settle = async () => {
    remember();
    forget();
    const ready = await readPlan();
    if (ready && drawnSection) load();
  };
  const changed = () => settle();

  // --- Loading: one section after the other, as each needs many fields ---
  /** @typedef {{ key: string, at: any, promise: Promise<void>, finish: (value?: any) => void }} Item */
  /** @type {Map<string, Item>} */ const waiting = new Map();
  /** Why a section could not be drawn. @type {Map<string, string>} */ const failed = new Map();
  /** @type {Item | null} */ let running = null;

  /** Get a section, unless it is here. What goes wrong is told when it is shown. */
  function get(at) {
    const key = keyOf(at);
    if (drawnSections.has(key) || failed.has(key) || isMissing(at)) return Promise.resolve();
    let item = waiting.get(key);
    if (!item) {
      let finish = () => {};
      const promise = /** @type {Promise<void>} */ (new Promise((resolve) => (finish = resolve)));
      item = { key, at, promise, finish };
      waiting.set(key, item);
      if (!running) work();
    }
    return item.promise;
  }

  /** Leave out what nobody waits for now. */
  function drop() {
    for (const item of waiting.values()) {
      if (item === running) continue;
      waiting.delete(item.key);
      item.finish();
    }
  }

  /** After another choice, nothing that is on its way is of use. */
  function forget() {
    failed.clear();
    player.pause();
    drop();
    if (running) ask("stop", { what: "section" });
  }

  async function work() {
    const far = ({ at }) => {
      const place = (one) => frames.findIndex((frame) => sameFile(frame, one));
      return (place(at) - place(now) + frames.length) % (frames.length || 1);
    };
    running = [...waiting.values()][0];
    await null; // All that is asked for at once is here then, and the next of the movie goes first.
    while (waiting.size && place.contains(draw)) {
      const item = [...waiting.values()].reduce((best, one) => (far(one) < far(best) ? one : best));
      running = item;
      player.update();
      const look = lookKey();
      const request = params(item.at);
      const same = steady.key === look ? steady.is : null;
      try {
        const result = await ask("section", { ...request, steady: same }, (data) => item.key === keyOf(now) && tellRead(data));
        if (!result.stopped) {
          if (steady.key !== look) Object.assign(steady, { key: look, is: result.steady });
          drawnSections.set(item.key, { result, request: { ...request, steady: result.steady } });
          if (drawnSections.size > MOST_DRAWN) drawnSections.delete(drawnSections.keys().next().value);
        }
      } catch (error) {
        failed.set(item.key, error.message);
      }
      waiting.delete(item.key);
      item.finish();
      player.update();
    }
    running = null;
    drop();
    player.update();
  }

  function tellRead({ done, total, read, size }) {
    const much = size ? `, ${megabytes(read)} of ${megabytes(size)}` : "";
    status.textContent = `Reading the levels… ${done} of ${total} fields${much}`;
  }

  let loads = 0;
  /** Show the section of the time that is chosen now. */
  async function load() {
    if (!wish.from || !wish.to) return;
    const mine = ++loads;
    const wanted = () => mine === loads && place.contains(output);
    const at = now;
    const key = keyOf(at);
    player.update();
    if (!drawnSections.has(key) && !isMissing(at)) {
      if (!player.playing()) failed.delete(key);
      status.className = "status busy";
      status.textContent = "Looking for the levels…";
      stop.hidden = false;
      await get(at);
      if (!wanted()) return;
      stop.hidden = true;
    }
    const drawn = drawnSections.get(key);
    status.className = drawn || !(failed.has(key) || isMissing(at)) ? "status" : "status error";
    status.textContent = drawn ? "" : isMissing(at) ? "This file is not available." : (failed.get(key) ?? "Stopped.");
    if (drawn) await show(drawn);
    else if (picture.firstChild) {
      // The picture of another time would be wrong here.
      picture.style.minHeight = `${picture.offsetHeight}px`;
      picture.replaceChildren(el("p", { className: "dim" }, `Run ${at.run} UTC · F${pad(at.step)} · No data`));
      showMap();
    }
    player.update();
  }

  // --- The figure and the map ---
  const picture = el("div", { className: "section-figure" });
  const there = () => frames.filter((frame) => !isMissing(frame));
  imageMenu(picture, "cross-section", () => ({ ...params(), plot: "section" }), { method: "section", name: named, params: () => savedAs() }, there, "data");
  const data = dataButton("cross-section");
  data.hidden = true;
  const side = el("div", { className: "side" });
  /** @type {any} */ let map = null;
  let mapLine = "";
  const onMap = (frame) => ({ run: frame.run, step: frame.step, missing: isMissing(frame), point: 0, field: 0 });
  const player = moviePlayer({
    frames: () => frames,
    now: () => now,
    byRun: () => Boolean(picked) && picked?.kind !== "run",
    isMissing: (frame) => isMissing(frame) || failed.has(keyOf(frame)),
    isReady: (frame) => drawnSections.has(keyOf(frame)),
    // The others wait for this one.
    isLoading: (frame) => running?.key === keyOf(frame),
    load: async (frame) => {
      await Promise.all([get(frame), map?.load(onMap(frame))]);
    },
    show: (frame) => {
      now = { run: frame.run, step: frame.step };
      return load();
    },
    paused: drop,
  });
  useMovieKeys(player.step);
  const view = el(
    "div",
    { className: "series" },
    el("div", {}, el("div", { className: "toolbar" }, palette.element), picture, player.element),
    side,
  );

  async function show(drawn) {
    const { result } = (drawnSection = drawn);
    if (!view.isConnected) output.replaceChildren(view);
    save.hidden = data.hidden = false;
    palette.fillUnits(result);
    colorMapsOf().then((maps) => palette.fillColors(maps, result.cmap, result.suggested));
    picture.replaceChildren(sectionFigure(result, (at) => map?.point(at)));
    showMap();
  }

  function showMap() {
    const line = [wish.from, wish.to].map(({ lat, lon }) => ({ lat, lon }));
    const key = JSON.stringify(line);
    if (!map || key !== mapLine) {
      mapLine = key;
      const middle = middleOf(line[0], line[1]);
      const around = { lat: middle.lat, lon: middle.lon, reach: Math.max(80, 0.62 * middle.distance) };
      series.mapField ??= COMMON.map((item) => usual(item, fields)).find(Boolean) ?? fields[0];
      const request = { model: state.model, options: options(), provider: state.provider, points: [middle], fields: [series.mapField] };
      // The buttons of the movie are below the section, and the map follows them.
      map = momentMap(side, request, el("span"), () => map.repaint(), {
        ...{ around, line },
        note: "The red line is the cross-section. Point at the figure to see the place here.",
      });
    }
    map.goThrough(there);
    map(onMap(now));
  }

  /** What a saved figure shows: the section, and the map with its line. */
  function savedAs() {
    const { request } = drawnSection;
    const { distance, ...middle } = middleOf(request.from, request.to);
    return { ...request, map: { field: series.mapField, around: { ...middle, reach: Math.max(80, 0.62 * distance) } } };
  }
  function named(times) {
    const { request } = drawnSection;
    const names = [request.from, request.to].map(({ name }) => name.replace(/\W+/g, "-")).join("_to_");
    return `${state.model}_${times}_section_${names}`;
  }

  fillEnds();
  fillTime();
  place.replaceChildren(
    el("section", {}, el("h3", {}, "Line"), el("div", { className: "ends" }, ends.from, swap, ends.to)),
    el("section", {}, el("h3", {}, "Time"), time),
    el(
      "section",
      {},
      el("h3", {}, "What to show"),
      el(
        "div",
        { className: "controls" },
        group("Colors", shade.element),
        group("On top", labeled("Lines", lines), barbs, freezing),
        group("Levels", labeled("Up to", top), levels),
      ),
      about,
    ),
    el("div", { className: "buttons" }, draw, stop, save, data, hint),
    status,
    output,
  );
  levels.setAttribute("aria-label", "Which levels");
  tellFiles();
  readPlan().then((ready) => ready && drawnSection && load());
}

/** The picture, which tells the values under the pointer. */
function sectionFigure(result, onPlace) {
  const { frame, distance, pressures, values, lat, lon, units } = result;
  const [left, right, upper, lower] = frame;
  const image = el("img", { src: `data:image/png;base64,${result.image}`, alt: `Cross-section: ${result.title}` });
  const cross = el("i", { className: "section-cross", hidden: true });
  const tip = el("div", { className: "tip", hidden: true });
  const box = el("div", { className: "figure section-plot", tabIndex: 0, role: "group" }, image, cross, tip);
  box.setAttribute("aria-label", `${result.title}. The arrow keys go through the values.`);
  const columns = values[0].length;
  const ups = pressures.map((pressure) => -Math.log(pressure));
  const part = (row) => (ups[row] - ups[0]) / (ups[ups.length - 1] - ups[0]);
  /** @type {null | number[]} */ let now = null;

  function tell(row, column) {
    now = [row, column];
    const at = Math.min(column * 2, distance.length - 1);
    const [x, y] = [left + (right - left) * (column / (columns - 1)), lower - (lower - upper) * part(row)];
    Object.assign(cross.style, { left: `${x * 100}%`, top: `${upper * 100}%`, height: `${(lower - upper) * 100}%` });
    const value = values[row][column];
    tip.replaceChildren(
      el("strong", {}, value === null ? "Below the ground, or no value" : `${value.toLocaleString()} ${pretty(units)}`),
      el("div", {}, `${Math.round(pressures[row])} hPa, ${Math.round(distance[at]).toLocaleString()} km from A`),
      el("div", {}, `${lat[at].toFixed(2)}, ${lon[at].toFixed(2)}`),
    );
    // For the menu of a right click.
    const text = value === null ? "" : `${value} ${pretty(units)}`.trim();
    const place = `${lat[at].toFixed(4)}, ${lon[at].toFixed(4)}`;
    box.dataset.vscodeContext = JSON.stringify({ value: text, place, preventDefaultContextMenuItems: true });
    const isRight = x > 0.55;
    Object.assign(tip.style, {
      ...{ left: isRight ? "" : `calc(${x * 100}% + 12px)`, right: isRight ? `calc(${(1 - x) * 100}% + 12px)` : "" },
      top: `${Math.min(y, 0.75) * 100}%`,
    });
    cross.hidden = tip.hidden = false;
    onPlace(at);
  }
  function leave() {
    now = null;
    cross.hidden = tip.hidden = true;
    onPlace(null);
  }
  box.addEventListener("pointermove", (event) => {
    const { left: x0, top: y0, width, height } = image.getBoundingClientRect();
    const x = ((event.clientX - x0) / width - left) / (right - left);
    const y = (lower - (event.clientY - y0) / height) / (lower - upper);
    if (x < 0 || x > 1 || y < 0 || y > 1) {
      leave();
      return;
    }
    let row = 0;
    ups.forEach((_, i) => Math.abs(part(i) - y) < Math.abs(part(row) - y) && (row = i));
    tell(row, Math.round(x * (columns - 1)));
  });
  box.addEventListener("pointerleave", leave);
  box.addEventListener("blur", leave);
  box.addEventListener("keydown", (event) => {
    const move = { ArrowLeft: [0, -2], ArrowRight: [0, 2], ArrowUp: [3, 0], ArrowDown: [-3, 0] }[event.key];
    if (!move) return;
    event.preventDefault();
    const [row, column] = now ?? [Math.floor(values.length / 2), 0];
    const clamp = (value, most) => Math.min(most, Math.max(0, value));
    tell(clamp(row + move[0], values.length - 1), clamp(column + move[1], columns - 1));
  });
  return box;
}
