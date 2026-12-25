// @ts-check
/* global HerbieMap, WIDE, bytes, ask, el, group, labeled, vscode, state, pad, addPoint, openApp */
/* global isStorms, trackLegend, placeTrack, trackBox, stormAt, describeStorm, validTime */
// The preview of one field: a finished figure, or an interactive map.
"use strict";

const OVERLAYS = {
  mslp: "Sea level pressure",
  z500: "500 mb height",
  centers: "Highs and lows",
};

/** What the user chose. It stays for the next field and the next file. */
const look = {
  tab: "map",
  overlays: new Set(),
  /** Whether to show the borders of US counties. */
  counties: false,
  /** Whether to show the best track, in Hurricanes & Typhoons. */
  track: true,
  /** Level of the wind barbs, or empty. */
  barbs: "",
  density: 3,
  opacity: 80,
  /** @type {null | { key: string, box: number[] }} */ area: null,
  cmap: "",
  reverse: false,
  vmin: "",
  vmax: "",
  /** The unit for each kind of quantity, such as "°F" for "temperature". */
  units: /** @type {Record<string, string>} */ ({}),
  colorsOpen: false,
  /** Whether to show the change since the run before instead of the forecast. */
  change: false,
  /** Colors belong to a variable, so another one starts with its own. */
  variable: "",
};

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
 * Show a field in `place`. Returns when the first picture is there.
 * @param {HTMLElement} place
 * @param {any} file
 * @param {any} field
 * @param {{ level: string, u: any, v: any }[]} winds where the file has wind
 * @param {any} guide finds and loads the files for other times
 * @param {() => boolean} current false once the user has chosen something else
 */
async function showPreview(place, file, field, winds, guide, current) {
  const variable = `${field.variable} ${field.units}`;
  if (look.variable !== variable) {
    Object.assign(look, { variable, change: false, cmap: "", reverse: false, vmin: "", vmax: "" });
  }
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
  const number = (text) => (text.trim() === "" ? null : Number(text));
  const chosen = () => ({
    ...request,
    change: look.change,
    overlays: [...look.overlays],
    counties: look.counties,
    track: isStorms && look.track ? storm() : null,
    area: look.area,
    cmap: look.cmap || look.reverse ? colorName() : null,
    vmin: number(look.vmin),
    vmax: number(look.vmax),
    units: look.units,
    barbs: wind() && { ...wind(), density: look.density, opacity: look.opacity / 100 },
  });
  const storm = () => ({ year: state.storm.year, id: state.storm.id, name: state.storm.name });
  const wind = () => winds.find((item) => item.level === look.barbs) ?? null;

  // --- Controls ---

  const tabs = el("div", { className: "tabs", role: "tablist" });
  for (const [name, text] of [["map", "Interactive Map"], ["figure", "Figure"]]) {
    const tab = el("button", { role: "tab", onclick: () => go(name) }, text);
    tab.dataset.tab = name;
    tabs.append(tab);
  }
  const colors = el("select", { onchange: () => ((look.cmap = colors.value), restyle()) });
  const reverse = el("input", {
    type: "checkbox",
    checked: look.reverse,
    onchange: () => ((look.reverse = reverse.checked), restyle()),
  });
  const contents = [["Forecast", false], ["Change since the run before", true]];
  const content = el("select", {
    title: "The change since the newest older run that has a forecast for the same time",
    onchange: () => {
      look.change = contents[content.selectedIndex][1];
      // Other colors suit a change, and other limits.
      Object.assign(look, { cmap: "", reverse: false, vmin: "", vmax: "" });
      reverse.checked = false;
      for (const input of Object.values(limits)) input.value = "";
      frames.clear();
      if (look.tab === "map") drawMap();
      else draw();
    },
  }, ...contents.map(([text]) => el("option", {}, text)));
  content.selectedIndex = look.change ? 1 : 0;
  const units = el("select", { onchange: () => changeUnits(units.value) });
  const unitsLabel = labeled("Units", units);
  unitsLabel.hidden = true;
  /** @type {Record<string, HTMLInputElement>} */ const limits = {};
  const limit = (name, text) => {
    const input = (limits[name] = el("input", {
      type: "number",
      step: "any",
      value: look[name],
      placeholder: "auto",
      onchange: () => ((look[name] = input.value), restyle()),
    }));
    return labeled(text, input);
  };
  const boxes = Object.entries(OVERLAYS).map(([kind, text]) => {
    const input = el("input", {
      type: "checkbox",
      checked: look.overlays.has(kind),
      onchange: () => {
        if (input.checked) look.overlays.add(kind);
        else look.overlays.delete(kind);
        if (look.tab === "figure") draw();
        else overlay(kind);
      },
    });
    return el("label", { className: "check" }, input, text);
  });
  if (isStorms) {
    const best = el("input", {
      type: "checkbox",
      checked: look.track,
      onchange: () => {
        look.track = best.checked;
        if (look.tab === "figure") draw();
        else showTrack();
      },
    });
    boxes.unshift(el("label", { className: "check" }, best, "Best track"));
  }
  const counties = el("input", {
    type: "checkbox",
    checked: look.counties,
    onchange: () => {
      look.counties = counties.checked;
      if (look.tab === "figure") draw();
      else showCounties();
    },
  });
  boxes.push(
    el("label", { className: "check", title: "Downloaded once, about 5 MB" }, counties, "US county lines"),
  );
  const levels = el(
    "select",
    {
      onchange: () => {
        look.barbs = levels.value;
        fillBarbs();
        if (look.tab === "figure") draw();
        else showBarbs();
      },
    },
  );
  const slider = (name, text, min, max, step) => {
    const input = el("input", {
      ...{ type: "range", min, max, step, value: look[name] },
      // The interactive map follows at once; a figure takes too long for that.
      oninput: () => {
        look[name] = Number(input.value);
        if (look.tab === "map") map?.setBarbStyle(look.density, look.opacity / 100);
      },
      onchange: () => {
        if (look.tab === "figure") draw();
      },
    });
    return labeled(text, input);
  };
  const barbStyle = [slider("density", "Density", 1, 5, 1), slider("opacity", "Opacity", 10, 100, 10)];
  function fillBarbs() {
    levels.replaceChildren(
      el("option", { value: "" }, "None"),
      ...winds.map((item) => el("option", { value: item.level }, item.level)),
    );
    levels.value = wind()?.level ?? "";
    for (const item of barbStyle) item.hidden = !wind();
  }
  fillBarbs();
  const select = el(
    "button",
    {
      title: "Click this, then draw a box on the map. Holding Shift while you drag does the same.",
      onclick: () => {
        map?.setSelecting(!map.selecting);
        select.setAttribute("aria-pressed", String(Boolean(map?.selecting)));
      },
    },
    "Figure of an Area",
  );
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
    const at = { run: file.run, step: file.step };
    pointed.replaceChildren(
      `Added ${lat.toFixed(2)}, ${lon.toFixed(2)}. `,
      el("button", { onclick: () => openApp("series", { at }) }, "Time Series"),
      " ",
      el("button", { onclick: () => openApp("sounding", { at, point: place }) }, "Skew-T"),
    );
  }
  const useView = el("button", { onclick: () => useArea(map.view()) }, "Figure of This View");
  const whole = el("button", {
    onclick: () => {
      if (look.tab === "map") {
        map?.reset();
      } else {
        look.area = null;
        draw();
      }
    },
  }, "Whole Map");
  const save = el(
    "button",
    {
      onclick: () => {
        const time = file.run.replace(/\D/g, "").slice(0, 10);
        const what = field.variable.replace(/\W+/g, "-");
        const name = `${file.model}_${time}_F${pad(file.step)}_${what}`;
        vscode.postMessage({ type: "saveFigure", params: chosen(), name });
      },
    },
    "Save Figure…",
  );
  // Most variables have good colors already, so these are out of the way.
  const own = look.cmap || look.reverse || look.vmin || look.vmax;
  const colorBox = el(
    "details",
    { className: "group", open: Boolean(own) || look.colorsOpen, ontoggle: () => (look.colorsOpen = colorBox.open) },
    el("summary", {}, "Colors"),
    el(
      "div",
      { className: "controls" },
      labeled("Color map", colors),
      limit("vmin", "Lowest value"),
      limit("vmax", "Highest value"),
      el("label", { className: "check" }, reverse, "Reverse"),
    ),
  );
  const valuesBox = group("Values", ...(field.categories ? [] : [labeled("Show", content)]), unitsLabel);
  valuesBox.hidden = Boolean(field.categories);
  place.replaceChildren(
    tabs,
    el(
      "div",
      { className: "controls" },
      valuesBox,
      group("Overlays", ...boxes),
      ...(winds.length ? [group("Wind barbs", labeled("Level", levels), ...barbStyle)] : []),
      colorBox,
    ),
    el("div", { className: "buttons" }, point, useView, select, whole, save, pointed),
    status,
    problem,
    stage,
  );

  function fillUnits() {
    const names = Object.keys(shown.choices);
    units.replaceChildren(...names.map((name) => el("option", { value: name }, pretty(name))));
    units.value = shown.units;
    unitsLabel.hidden = names.length < 2;
    valuesBox.hidden = unitsLabel.hidden && Boolean(field.categories);
  }

  /** Show the field in another unit, and all fields of the same kind from now on. */
  function changeUnits(unit) {
    const { kind, choices } = shown;
    const [from, to] = [choices[shown.units], choices[unit]];
    for (const [name, input] of Object.entries(limits)) {
      const value = number(look[name]);
      if (value === null) continue;
      look[name] = input.value = short(((value - from[1]) / from[0]) * to[0] + to[1]);
    }
    look.units[kind] = unit;
    vscode.postMessage({ type: "units", units: look.units });
    if (look.tab === "map") {
      showUnits();
      shown = map.data;
    }
    restyle();
  }

  /** Give the interactive map its values in the chosen unit. */
  function showUnits() {
    map.data = inUnits(map.original);
  }

  function fillColors({ kinds, paints }, automatic) {
    colors.replaceChildren(el("option", { value: "" }, automatic.startsWith("special.") ? "Automatic" : `Automatic (${automatic.replace("_r", "")})`));
    for (const [kind, names] of Object.entries(kinds)) {
      if (kind === "Specialized") continue; // These only suit their own plot.
      const group = el("optgroup", { label: kind });
      for (const name of Object.keys(names)) {
        const text = paints[name] ? `${paints[name].label} (${name})` : name;
        group.append(el("option", { value: name }, text));
      }
      colors.append(group);
    }
    const suggested = shown.suggested.map((name) =>
      el("option", { value: name }, name.replace(/_r$/, ", reversed")),
    );
    if (suggested.length) {
      colors.options[0].after(el("optgroup", { label: "Suggested for this variable" }, ...suggested));
    }
    colors.value = look.cmap;
  }

  /** Name of the color map in Python, where "_r" means reversed. */
  function colorName() {
    const name = look.cmap || shown?.cmap || "";
    if (!name) return null;
    return look.reverse ? (name.endsWith("_r") ? name.slice(0, -2) : `${name}_r`) : name;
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

  function go(tab) {
    look.tab = tab;
    for (const button of tabs.children) {
      button.setAttribute("aria-selected", String(button.dataset.tab === tab));
    }
    select.hidden = point.hidden = pointed.hidden = useView.hidden = tab !== "map";
    save.hidden = tab !== "figure";
    whole.hidden = tab === "figure" && !look.area;
    return tab === "map" ? drawMap() : draw();
  }

  function restyle() {
    if (look.tab === "figure") draw();
    else paint();
  }

  function useArea(box) {
    look.area = { key: map ? map.data.key : shown.key, box };
    go("figure");
  }

  function draw() {
    return work("Drawing the figure…", async (wanted) => {
      const [kinds, result] = await Promise.all([
        colorMapsOf(),
        ask("figure", chosen()),
      ]);
      if (!wanted()) return;
      shown = result;
      fillColors(kinds, result.cmap);
      fillUnits();
      whole.hidden = result.whole;
      const image = el("img", {
        src: `data:image/png;base64,${result.image}`,
        alt: result.title.replace("\n", ", "),
        draggable: false,
      });
      const frame = el("div", { className: "figure" }, image);
      frame.append(...boxOnImage(result));
      stage.replaceChildren(frame, el("p", { className: "dim" }, "Drag a box on the map to zoom in."));
    });
  }

  /** Let the user draw a box on the figure. */
  function boxOnImage({ frame: [left, right, top, bottom], box }) {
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
      look.area = {
        key: shown.key,
        box: [box[0] + x0 * width, box[0] + x1 * width, box[3] - y1 * height, box[3] - y0 * height],
      };
      draw();
    });
    area.addEventListener("pointercancel", () => {
      start = null;
      band.hidden = true;
    });
    return [area];
  }

  function drawMap() {
    if (map && map.change !== look.change) return drawOther();
    if (map) {
      stage.replaceChildren(mapView);
      showUnits(); // They may have been changed for the figure.
      shown = map.data;
      fillUnits();
      busy("");
      problem.textContent = "";
      paint();
      return Promise.all([...Object.keys(OVERLAYS).map(overlay), showBarbs(), showCounties(), showTrack()]);
    }
    return work("Getting the values…", async (wanted) => {
      const [kinds, data] = await Promise.all([
        colorMapsOf(),
        ask("values", { ...request, change: look.change }),
      ]);
      if (!wanted()) return;
      map = new HerbieMap(data, useArea);
      map.original = data;
      map.change = look.change;
      showUnits();
      shown = map.data;
      fillColors(kinds, data.cmap);
      fillUnits();
      const zoomIn = el("button", { onclick: () => map.zoomAt(1.6), title: "Zoom in" }, "+");
      const zoomOut = el("button", { onclick: () => map.zoomAt(1 / 1.6), title: "Zoom out" }, "−");
      map.element.append(el("div", { className: "zoom" }, zoomIn, zoomOut), compass());
      fitShape();
      caption.textContent = data.title;
      mapView = el("div", {}, caption, map.element, storms, parts.scale, parts.legend);
      stage.replaceChildren(mapView);
      if (look.area?.key === data.key) map.show(look.area.box);
      await paint();
      showLines();
      for (const kind of Object.keys(OVERLAYS)) overlay(kind);
      showBarbs();
    });
  }

  /** Show the change instead of the forecast on the same map, or the other way round. */
  function drawOther() {
    const change = look.change;
    const text = change ? "Comparing with the run before…" : "Getting the values…";
    return work(text, async (wanted) => {
      const [colorMaps, data] = await Promise.all([colorMapsOf(), ask("values", { ...request, change })]);
      if (!wanted()) return;
      map.original = data;
      map.change = change;
      map.setData(data);
      caption.textContent = data.title;
      fillColors(colorMaps, data.cmap);
      await drawMap();
    });
  }

  function fitShape() {
    const [x0, x1, y0, y1] = map.data.box;
    map.canvas.style.aspectRatio = String(Math.min(2.4, Math.max(0.9, (x1 - x0) / (y1 - y0))));
  }

  function showLines() {
    const { key, showsLand } = map.data;
    const wrong = (error) => (problem.textContent = error.message);
    ask("base", request).then((lines) => key === map.data.key && map.setLines(lines), wrong);
    if (showsLand) ask("land", request).then((land) => key === map.data.key && map.setLand(land), wrong);
    showCounties();
    showTrack();
  }

  const storms = trackLegend();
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
        else if (!look.area) map.startAt(box);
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
      if (!lines.length) status.textContent = "There are no US counties on this map.";
      else if (map.across() > WIDE) status.textContent = "Zoom in to see the county lines.";
    } catch (error) {
      if (key !== map.data.key || !current()) return;
      busy("");
      problem.textContent = error.message;
    }
  }

  // --- Other times ---

  /** The field that was chosen, which decides what is the same one in other files. */
  const wanted = field;
  /** Where the user wants to go; the map follows when it has the data. */
  let goal = { run: file.run, step: file.step };
  let travels = 0;
  /** @type {Map<string, Promise<any>>} */ const frames = new Map();
  const now = el("span", { className: "now" });
  /** @type {{ button: any, right: number, down: number, words: string }[]} */ let arrows = [];

  /** Buttons to go to other lead times and runs, in the directions of the grid. */
  function compass() {
    const arrow = (name, sign, right, down, words) => {
      const button = el("button", { className: name, onclick: () => travel(right, down) }, sign);
      arrows.push({ button, right, down, words });
      return button;
    };
    const box = el(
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
    );
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", "Lead time and run");
    showGoal();
    return box;
  }

  function showGoal() {
    now.textContent = `${goal.run.slice(11, 13)}Z\nF${pad(goal.step)}`;
    now.title = `Run ${goal.run} UTC, F${pad(goal.step)}`;
    for (const { button, right, down, words } of arrows) {
      const next = guide.neighbor(goal, right, down);
      // Not "disabled", which would take the focus away at the end of the grid.
      button.setAttribute("aria-disabled", String(!next));
      button.title = next
        ? `${words}: ${[down && `${next.run} UTC`, right && `F${pad(next.step)}`].filter(Boolean).join(", ")}`
        : `${words}: no other file in the grid`;
      button.setAttribute("aria-label", button.title);
    }
  }

  const frameKey = ({ run, step }) => JSON.stringify([run, step, look.change, look.barbs, [...look.overlays]]);

  /** Load all that the map shows now for another file. */
  function frame({ run, step }) {
    const barbs = wind();
    const key = frameKey({ run, step });
    const load = async () => {
      const next = await guide.load({ run, step });
      const found = guide.sameField([...next.list, ...next.specials], wanted);
      if (!found) return null;
      const same = wanted.special ? { ...found, limits: wanted.limits } : found;
      const request = { ...next.file, field: same };
      const parts = new Map();
      for (const kind of look.overlays) parts.set(kind, ask("contours", { ...request, kind }));
      const u = barbs && guide.sameField(next.winds.map((item) => item.u), barbs.u);
      const level = next.winds.find((item) => item.u === u)?.level ?? "";
      if (level) {
        const chosen = next.winds.find((item) => item.level === level);
        parts.set(`wind ${level}`, ask("barbs", { ...request, barbs: chosen }));
      }
      // What goes wrong with these is shown after the map is there.
      const [data] = await Promise.all([ask("values", { ...request, change: look.change }), Promise.allSettled(parts.values())]);
      return { ...next, field: same, found, request, parts, level, data };
    };
    let found = frames.get(key);
    if (!found) {
      found = load();
      found.catch(() => frames.delete(key));
    }
    // Keep the last ones, to go back and forth without waiting.
    frames.delete(key);
    frames.set(key, found);
    if (frames.size > 8) frames.delete(frames.keys().next().value);
    return found;
  }

  /** Go to the next file in a direction, and pass over those without the field. */
  async function travel(right, down) {
    const start = { run: file.run, step: file.step };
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
      arrive(found);
      const after = guide.neighbor(goal, right, down);
      if (after) frame(after).catch(() => undefined); // The next click is then faster.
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

  /** Show another file on the same map. */
  function arrive(next) {
    ({ file, field, winds, request } = next);
    look.barbs = next.level;
    loaded = new Map(next.parts);
    const { original } = map;
    const { cmap, vmin, vmax, hideBelow, suggested } = original;
    // With the same colors, the maps can be compared.
    const data = { ...next.data, cmap, vmin, vmax, hideBelow, suggested };
    map.original = data;
    const moved = map.setData(data);
    guide.show({ ...next, field: next.found }, place);
    fillBarbs();
    caption.textContent = data.title;
    if (look.tab !== "map") {
      draw();
      return;
    }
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
  }

  const caption = el("p", { className: "title" });
  /** @type {any} */ let mapView;
  const parts = scaleParts();

  /** Color the interactive map. */
  async function paint() {
    const colorMaps = await colorMapsOf();
    const style = { reverse: look.reverse, vmin: number(look.vmin), vmax: number(look.vmax) };
    try {
      paintMap(map, colorMaps, { cmap: look.cmap || map.data.cmap, ...style }, parts);
      problem.textContent = "";
    } catch (error) {
      problem.textContent = error.message;
    }
  }

  let loaded = new Map();
  /** Show or hide contours; they are only made when somebody asks for them. */
  async function overlay(kind) {
    if (!look.overlays.has(kind)) {
      map.setContours(kind, null);
      return;
    }
    const mine = loaded; // Another file has others.
    if (!mine.has(kind)) mine.set(kind, ask("contours", { ...request, kind }));
    busy(`Getting ${OVERLAYS[kind].toLowerCase()}…`);
    try {
      const contours = await mine.get(kind);
      if (mine !== loaded) return;
      if (look.overlays.has(kind)) map.setContours(kind, contours);
    } catch (error) {
      mine.delete(kind);
      if (mine !== loaded) return;
      map.setContours(kind, null);
      if (current()) problem.textContent = error.message;
    }
    if (current()) busy("");
  }

  /** Show or hide wind barbs on the interactive map. */
  async function showBarbs() {
    const chosen = wind();
    map.setBarbStyle(look.density, look.opacity / 100);
    if (!chosen) {
      map.setBarbs(null);
      return;
    }
    const key = `wind ${chosen.level}`;
    const mine = loaded;
    if (!mine.has(key)) mine.set(key, ask("barbs", { ...request, barbs: chosen }));
    busy("Getting the wind…");
    try {
      const data = await mine.get(key);
      if (mine !== loaded) return;
      if (wind() === chosen) map.setBarbs(data);
    } catch (error) {
      mine.delete(key);
      if (mine !== loaded) return;
      map.setBarbs(null);
      if (current()) problem.textContent = error.message;
    }
    if (current()) busy("");
  }

  await go(look.tab);
}
