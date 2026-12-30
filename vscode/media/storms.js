// @ts-check
/* global dataTable, el, ask, state, link, labeled, select, refresh, remember, setDate, buildForm, utc, panels, model */
// Hurricanes and typhoons: choose a storm, and show its best track on the maps.
"use strict";

const STRENGTHS = [
  ["Tropical depression", "#5ebaff"],
  ["Tropical storm", "#00e0da"],
  ["1", "#ffffcc"],
  ["2", "#ffe775"],
  ["3", "#ffc140"],
  ["4", "#ff8f20"],
  ["5", "#ff6060"],
  ["Other", "#b8b8b8"],
];

/** The points of the best track, with the time in milliseconds. */
let track = /** @type {any[]} */ ([]);

const swatch = (color) => {
  const mark = el("i", { className: "swatch" });
  mark.style.background = color;
  return mark;
};
const knots = (wind) => (wind === null ? "" : `${Math.round(wind)} kt`);

/** Where the storm was at a time, or null before and after its track. */
function stormAt(time, points = track) {
  const i = points.findIndex((point) => point.ms >= time);
  if (i < 0) return null;
  if (points[i].ms === time) return points[i];
  if (i === 0) return null;
  const [a, b] = [points[i - 1], points[i]];
  const part = (time - a.ms) / (b.ms - a.ms);
  const between = (name) => (a[name] === null || b[name] === null ? null : a[name] + part * (b[name] - a[name]));
  return { ...a, x: between("x"), y: between("y"), wind: between("wind"), broken: b.broken };
}

/** Such as "Harvey: Category 2, 85 kt". */
const describeStorm = (point) =>
  `${state.storm.name}: ${[point.strength, knots(point.wind)].filter(Boolean).join(", ")}`;

/** The numbers of a storm in the names of files, for the models of single storms. */
function stormOption() {
  const { code, name } = state.storm ?? {};
  if (!code) return "";
  return ["HWRF", "HMON"].includes(state.model) ? name.split(" / ")[0].toLowerCase().replace(/\W/g, "") + code : code;
}

const stormPlace = el("section", { className: "storms" });
const strip = el("div", { className: "toggles days" });

/** The user looks for another storm. The one that is shown stays until then. */
let changing = false;

/** What is above the list while there is a storm: its name, and the way back to it. */
function keepStorm() {
  const { storm } = state;
  const back = () => {
    changing = false;
    showStorm(false);
  };
  return el(
    "div",
    { className: "now" },
    el("h2", {}, "Choose a Storm"),
    el("span", { className: "dim" }, `The maps show ${storm.name}, ${storm.first.slice(0, 4)}.`),
    el("button", { onclick: back }, `Keep ${storm.name}`),
  );
}

/** The part of the page above the grid: the list of storms, or the one that is chosen. */
async function showStorms() {
  if (state.storm && !changing) return showStorm();
  stormPlace.replaceChildren(el("p", { className: "status busy" }, "Looking for storms…"));
  try {
    const { years, stored } = await ask("stormYears", {});
    if (state.storm && !changing) return;
    state.stormYear = years.includes(state.stormYear) ? state.stormYear : years[0];
    const list = el("div");
    const name = (year) => `${year}${stored.includes(year) ? "" : " (download 3 MB)"}`;
    const picker = select(years.map((year) => [name(year), year]), state.stormYear, (i) => {
      state.stormYear = years[i];
      remember();
      // The first download waits for the button; later ones are in the text of the menu.
      if (state.stormsOk || stored.includes(state.stormYear)) load();
      else offer();
    });
    const load = async () => {
      const year = state.stormYear;
      list.replaceChildren(el("p", { className: "status busy" }, `Getting the best tracks of ${year}…`));
      try {
        const { storms } = await ask("storms", { year });
        if (year !== state.stormYear) return;
        if (!stored.includes(year)) stored.push(year);
        picker.options[years.indexOf(year)].textContent = name(year);
        stormTable(list, storms);
      } catch (error) {
        if (year !== state.stormYear) return;
        list.replaceChildren(el("p", { className: "error" }, `${error.message} `, link("Try again", load)));
      }
    };
    const offer = () =>
      list.replaceChildren(
        el(
          "div",
          { className: "extra" },
          el(
            "p",
            {},
            "This app needs extra data: the best tracks of storms, from the IBTrACS archive of NOAA. " +
              "Each year is about 3 MB. It is downloaded when you choose the year, and kept on this computer.",
          ),
          el("button", {
            className: "primary",
            onclick: () => {
              state.stormsOk = true;
              remember();
              load();
            },
          }, "Download Best Tracks"),
        ),
      );
    stormPlace.replaceChildren(
      ...(state.storm ? [keepStorm()] : []),
      el("div", { className: "controls" }, labeled("Storms that began in", picker)),
      list,
    );
    if (state.stormsOk || stored.includes(state.stormYear)) load();
    else offer();
  } catch (error) {
    stormPlace.replaceChildren(el("p", { className: "error" }, `${error.message} `, link("Try again", showStorms)));
  }
}

/** What the user has typed and sorted by in the table of storms. */
/** @type {any} */ const stormChoice = {};

function stormTable(place, storms) {
  const columns = [
    {
      head: "Storm",
      cell: (storm) => link(storm.name, () => chooseStorm(storm), `Show the forecasts for ${storm.name}`),
      value: (storm) => storm.name,
    },
    { head: "Basin", cell: (storm) => storm.basin, value: (storm) => storm.basin },
    // The names of the categories have no useful order, but the wind has.
    { head: "Strongest", cell: (storm) => [swatch(storm.color), storm.strength], value: (storm) => storm.wind, down: true },
    { head: "Wind", cell: (storm) => knots(storm.wind), value: (storm) => storm.wind, down: true },
    {
      head: "Lowest pressure",
      cell: (storm) => (storm.pressure === null ? "" : `${Math.round(storm.pressure)} hPa`),
      value: (storm) => storm.pressure,
    },
    { head: "Dates", cell: (storm) => `${storm.first} to ${storm.last}`, value: (storm) => storm.first },
  ];
  place.replaceChildren(
    dataTable({
      ...{ items: storms, columns, what: "storms", by: "name, basin or strength", choice: stormChoice },
      words: (storm) => `${storm.name} ${storm.basin} ${storm.strength} ${storm.atcf ?? ""}`,
    }),
    el("p", { className: "dim" }, "Best tracks from IBTrACS (NOAA). Those of recent storms are provisional. Do not use this for decisions about safety."),
  );
}

async function chooseStorm(storm) {
  state.storm = { ...storm, year: state.stormYear };
  track = [];
  changing = false;
  for (const panel of panels) panel.look.area = null; // The maps go to the new storm.
  state.newStorm = true;
  await showStorm();
}

/** Get the track of the chosen storm, then show the days it had and the grid. */
async function showStorm(isNew = true) {
  const { storm } = state;
  const change = async () => {
    changing = true;
    await showStorms();
    /** @type {any} */ (stormPlace.querySelector('input[type="search"]') ?? stormPlace.querySelector("button"))?.focus();
  };
  const other = el("button", { className: "primary", onclick: change, title: "Go to the list of storms" }, "Change Storm");
  const facts = [
    storm.basin,
    `${storm.first} to ${storm.last}`,
    knots(storm.wind) && `up to ${knots(storm.wind)}`,
    storm.provisional && "provisional track",
  ];
  stormPlace.replaceChildren(
    el(
      "div",
      { className: "storm-title" },
      el("h2", {}, swatch(storm.color), storm.name),
      other,
      el("span", { className: "dim" }, [storm.strength, ...facts].filter(Boolean).join(" · ")),
    ),
    strip,
  );
  if (!isNew && track.length) return fillStrip(); // Nothing else has changed.
  strip.replaceChildren();
  try {
    const { points } = await ask("storm", { year: storm.year, id: storm.id });
    if (state.storm !== storm) return;
    track = points.map((point) => ({ ...point, ms: Date.parse(`${point.time.replace(" ", "T")}Z`) }));
  } catch (error) {
    if (state.storm !== storm) return;
    stormPlace.append(el("p", { className: "error" }, `${error.message} `, link("Try again", showStorm)));
    return;
  }
  if (state.newStorm) {
    state.newStorm = false;
    // Begin with the day when it was strongest.
    const best = track.reduce((a, b) => ((b.wind ?? -1) > (a.wind ?? -1) ? b : a));
    setDate(best.time.slice(0, 10));
  } else {
    setDate(state.date);
  }
  buildForm();
  refresh();
}

/** One button for each day of the storm, with the color of its strength on that day. */
function fillStrip() {
  const days = new Map();
  for (const point of track) {
    const day = point.time.slice(0, 10);
    const known = days.get(day);
    if (!known || point.category > known.category) days.set(day, point);
  }
  strip.setAttribute("role", "group");
  strip.setAttribute("aria-label", `Days of ${state.storm?.name}`);
  strip.replaceChildren(
    ...[...days].map(([day, point]) => {
      const text = new Date(day).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
      const button = el("button", {
        title: `${day}: ${point.strength}`,
        onclick: () => {
          setDate(day);
          buildForm();
          refresh();
          /** @type {any} */ (strip.children[[...days.keys()].indexOf(day)])?.focus();
        },
      }, swatch(point.color), text);
      button.setAttribute("aria-pressed", String(day === state.date));
      return button;
    }),
  );
}

/** Why the chosen model has nothing for this storm, or an empty text. */
function whyNoFiles() {
  const { firstRun, lastRun, name } = model();
  if (firstRun && firstRun > state.storm.last) return `The archive of ${name} begins on ${firstRun}, after ${state.storm.name}.`;
  if (lastRun && lastRun < state.storm.first) return `${name} ended on ${lastRun}, before ${state.storm.name}.`;
  return "";
}

/** What the colors of the track mean. */
function trackLegend() {
  return el(
    "p",
    { className: "legend track", hidden: true },
    el("strong", {}, "Best track"),
    ...STRENGTHS.map(([text, color]) => el("span", {}, swatch(color), /^\d$/.test(text) ? `Category ${text}` : text)),
  );
}

/** Put the track on a map; the times are those of the chosen storm. */
function placeTrack(map, places) {
  const width = map.data.box[1] - map.data.box[0];
  let last = null;
  return places.map(([x, y], i) => {
    // On a map of the world, a track can leave on one side and return on the other.
    const broken = !last || x === null || last[0] === null || Math.abs(x - last[0]) > width / 2;
    last = [x, y];
    return { ...track[i], x, y, broken };
  });
}

/** The area around the track that is on the map, or null if it does not cross it. *now* is the storm. */
function trackBox(map, points, now) {
  const [x0, x1, y0, y1] = map.data.box;
  let seen = points.filter(({ x, y }) => x !== null && x >= x0 && x <= x1 && y >= y0 && y <= y1);
  if (!seen.length) return null;
  // A track across the date line is on both sides; show the one where the storm is.
  if (points.some((point, i) => i && point.broken && point.x !== null && points[i - 1].x !== null)) {
    const middle = (x0 + x1) / 2;
    const east = (now && now.x !== null ? now : seen[0]).x > middle;
    seen = seen.filter(({ x }) => x > middle === east);
  }
  const xs = seen.map((point) => point.x);
  const ys = seen.map((point) => point.y);
  const margin = y1 - y0 > 400 ? 500_000 : 5; // Meters, or degrees.
  return [
    Math.max(x0, Math.min(...xs) - margin),
    Math.min(x1, Math.max(...xs) + margin),
    Math.max(y0, Math.min(...ys) - margin),
    Math.min(y1, Math.max(...ys) + margin),
  ];
}
