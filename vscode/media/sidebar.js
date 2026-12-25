// @ts-check
// The lists of applications and models in the side bar. src/sidebar.ts is the other side.
"use strict";

/** @type {any} */
const vscode = /** @type {any} */ (globalThis).acquireVsCodeApi();
const app = /** @type {HTMLElement} */ (document.getElementById("app"));

/** @type {{ id: string, title: string, about: string }[]} */
let apps = [];
/** @type {string[]} */
let pinnedApps = [];
/** @type {any[]} */
let models = [];
/** @type {string[]} */
let pinned = [];
/** The model that was opened last. */
let current = vscode.getState()?.current ?? "";

const remember = () => vscode.setState({ current, search: input.value });

const input = el("input", {
  ...{ type: "text", placeholder: "Search apps and models", spellcheck: false },
  ...{ "aria-label": "Search apps, and models by acronym or name", value: vscode.getState()?.search ?? "" },
  oninput: () => search(input.value),
  onkeydown: (event) => {
    if (event.key === "Escape") search("");
    else if (event.key === "Enter") rows()[0]?.click();
  },
});
const clear = el(
  "button",
  { className: "icon", title: "Clear", "aria-label": "Clear the search", onclick: () => search("") },
  icon("M4 4l8 8M12 4l-8 8"),
);
const note = el("p", { className: "note", role: "status" });
const appList = el("section", {});
const modelList = el("section", {});
const list = el("div", { className: "list", onkeydown: move }, appList, note, modelList);
app.append(el("div", { className: "search" }, input, clear), list);

/** Pictures of the applications. */
const PICTURES = {
  explore: "M1.5 3.5l4-1.5 5 2 4-1.5v10l-4 1.5-5-2-4 1.5zM5.5 2v10M10.5 4v10",
  series: "M2 2v12h12M4.5 10.5l2.5-4 3 2.5L14 4",
  sounding: "M2 14h12M4 14l8-12M9 14c1-3-3-4-2-7s2-2 1-5",
  fires: "M8 1.5c.5 3 4.5 4.5 4.5 8.5a4.5 4.5 0 0 1-9 0c0-2 1-3 2-4 .3 1.2 .8 1.7 1.5 2C7 6 6.5 4 8 1.5z",
  storms: "M8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM3.5 9.5C2.5 5 6 2 11.5 2 9.5 2.8 9 4 9.5 5.8M12.5 6.5C13.5 11 10 14 4.5 14c2-.8 2.5-2 2-3.8",
  bulk: "M8 2v8M4.5 6.5L8 10l3.5-3.5M2.5 13.5h11",
};

function icon(path) {
  const space = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(space, "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  const line = document.createElementNS(space, "path");
  line.setAttribute("d", path);
  svg.append(line);
  return svg;
}

const rows = () => /** @type {HTMLElement[]} */ ([...list.querySelectorAll(".model, .app")]);

function search(text) {
  if (input.value !== text) {
    input.value = text;
    input.focus();
  }
  remember();
  show();
  list.scrollTop = 0;
}

/** Go through the list with the arrow keys, from the search box and back. */
function move(event) {
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (!step) return;
  event.preventDefault();
  const all = rows();
  const row = event.target.closest("li")?.querySelector(".model, .app");
  const next = all.indexOf(row) + step;
  if (next < 0) input.focus();
  else all[next]?.focus();
}
input.addEventListener("keydown", (event) => {
  if (event.key === "ArrowDown") move(event);
});

// --- Search ----------------------------------------------------------------

const wordsOf = (text) => text.toLowerCase().split(/\s+/).filter(Boolean);
/** Only letters and digits, so that "hrrr-ak" and "gefs bc" find HRRRAK and GEFS_BC. */
const squash = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

/** How well a model fits: 0 is best, and -1 is not at all. */
function rank(model, text) {
  const wanted = squash(text);
  const name = squash(model.name);
  if (wanted && name === wanted) return 0;
  if (wanted && name.startsWith(wanted)) return 1;
  if (wanted && name.includes(wanted)) return 2;
  const all = `${model.name} ${model.description}`.toLowerCase();
  return wordsOf(text).every((word) => all.includes(word)) ? 3 : -1;
}

/** Models that fit, those with a fitting acronym first. */
function find(text) {
  if (!text.trim()) return models;
  return models
    .map((model) => ({ model, rank: rank(model, text) }))
    .filter((item) => item.rank >= 0)
    .sort((a, b) => a.rank - b.rank) // Keeps the order of equal ones.
    .map((item) => item.model);
}

/** The text, with the words that were searched for marked. */
function marked(text) {
  const words = wordsOf(input.value).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) return [text];
  const parts = text.split(new RegExp(`(${words.join("|")})`, "gi"));
  return parts.map((part, i) => (i % 2 ? el("mark", {}, part) : part));
}

// --- List ------------------------------------------------------------------

function show() {
  clear.hidden = !input.value;
  const found = find(input.value);
  const isPinned = (model) => pinned.includes(model.name);
  const groups = [
    ["Pinned Models", found.filter(isPinned)],
    ["Models", found.filter((model) => !isPinned(model))],
  ];
  modelList.replaceChildren(
    ...groups
      .filter(([, items]) => items.length)
      .flatMap(([title, items]) => [
        el("h2", {}, title),
        el("ul", {}, ...items.map((model) => row(model, isPinned(model)))),
      ]),
  );
  const apps = showApps();
  note.textContent = models.length && !found.length && !apps ? "No app or model has this in its name." : "";
  note.hidden = !note.textContent;
}

/** Show the applications that fit, the pinned ones first; return how many. */
function showApps() {
  const words = wordsOf(input.value);
  const isPinned = (item) => pinnedApps.includes(item.id);
  const wanted = squash(input.value); // So that "skewt" finds Skew-T.
  const found = apps.filter((item) => {
    const text = `${item.title} ${item.about}`.toLowerCase();
    return words.every((word) => text.includes(word)) || (wanted && squash(item.title).includes(wanted));
  });
  const sorted = [...found.filter(isPinned), ...found.filter((item) => !isPinned(item))];
  appList.replaceChildren(
    ...(sorted.length ? [el("h2", {}, "Apps"), el("ul", { className: "apps" }, ...sorted.map((item) => card(item, isPinned(item))))] : []),
  );
  return sorted.length;
}

function card(item, isPinned) {
  return el(
    "li",
    {},
    el(
      "button",
      {
        ...{ className: "app", title: `Open ${item.title}: ${item.about}` },
        onclick: () => vscode.postMessage({ type: "openApp", app: item.id }),
      },
      icon(PICTURES[item.id]),
      el("span", {}, el("span", { className: "name" }, ...marked(item.title)), el("span", { className: "about" }, ...marked(item.about))),
    ),
    pinButton(item.title, isPinned, () => vscode.postMessage({ type: "pinApp", name: item.id, pinned: !isPinned })),
  );
}

function pinButton(name, isPinned, onclick) {
  const title = isPinned ? `Unpin ${name}` : `Pin ${name}`;
  return el(
    "button",
    { className: "icon pin", title, "aria-label": title, "aria-pressed": String(isPinned), onclick },
    icon("M5.5 2h5M6.5 2v4.5L4.5 9.5h7l-2-3V2M8 9.5V14"),
  );
}

function row(model, isPinned) {
  const ended = model.lastRun !== null || model.replacedBy !== "";
  const about = ended ? `${model.description} (ended)` : model.description;
  const open = () => {
    current = model.name;
    remember();
    for (const item of modelList.querySelectorAll("li")) {
      item.classList.toggle("current", item.dataset.model === current);
    }
    vscode.postMessage({ type: "open", model: model.name });
  };
  const item = el(
    "li",
    { className: ended ? "ended" : "" },
    el(
      "button",
      { className: "model", title: `${model.name}: ${about}`, onclick: open },
      el("span", { className: "name" }, ...marked(model.name)),
      el("span", { className: "about" }, ...marked(about)),
    ),
    pinButton(model.name, isPinned, () => vscode.postMessage({ type: "pin", name: model.name, pinned: !isPinned })),
  );
  item.dataset.model = model.name;
  item.classList.toggle("current", model.name === current);
  return item;
}

// --- Messages --------------------------------------------------------------

window.addEventListener("message", ({ data }) => {
  switch (data.type) {
    case "apps": {
      ({ apps, pinned: pinnedApps } = data);
      const top = list.scrollTop;
      showApps();
      list.scrollTop = top;
      break;
    }
    case "starting":
      if (!models.length) {
        modelList.replaceChildren();
        note.hidden = false;
        note.textContent = data.text || "Starting Herbie…";
      }
      break;
    case "models":
      ({ models, pinned } = data);
      show();
      break;
    case "pinned": {
      pinned = data.names;
      const top = list.scrollTop;
      show();
      list.scrollTop = top;
      break;
    }
    case "failed": {
      models = [];
      const button = (text, name) =>
        el("button", { onclick: () => vscode.postMessage({ type: "command", name }) }, text);
      note.hidden = false;
      note.textContent = data.noUv
        ? "Herbie runs with uv, which was not found. Install uv, then try again."
        : "Herbie could not start.";
      modelList.replaceChildren(
        el(
          "div",
          { className: "failed" },
          data.noUv ? button("Install uv", "installUv") : null,
          button("Try Again", "restart"),
          button("Show Log", "showLog"),
          data.noUv ? null : button("Choose Where Herbie Is…", "choosePath"),
        ),
      );
      break;
    }
  }
});

clear.hidden = !input.value;
note.hidden = true;
vscode.postMessage({ type: "ready" });
