// @ts-check
// The list of models in the side bar. src/sidebar.ts is the other side.
"use strict";

/** @type {any} */
const vscode = /** @type {any} */ (globalThis).acquireVsCodeApi();
const app = /** @type {HTMLElement} */ (document.getElementById("app"));

/** @type {any[]} */
let models = [];
/** @type {string[]} */
let pinned = [];
/** The model that was opened last. */
let current = vscode.getState()?.current ?? "";

const remember = () => vscode.setState({ current, search: input.value });

const input = el("input", {
  ...{ type: "text", placeholder: "Search models", spellcheck: false },
  ...{ "aria-label": "Search models by acronym or name", value: vscode.getState()?.search ?? "" },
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
const list = el("div", { className: "list", onkeydown: move });
app.append(el("div", { className: "search" }, input, clear), note, list);

function icon(path) {
  const space = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(space, "svg");
  svg.setAttribute("viewBox", "0 0 16 16");
  const line = document.createElementNS(space, "path");
  line.setAttribute("d", path);
  svg.append(line);
  return svg;
}

const rows = () => /** @type {HTMLElement[]} */ ([...list.querySelectorAll(".model")]);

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
  const row = event.target.closest("li")?.querySelector(".model");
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
    ["Pinned", found.filter(isPinned)],
    ["Other Models", found.filter((model) => !isPinned(model))],
  ];
  const titles = models.some(isPinned);
  list.replaceChildren(
    ...groups
      .filter(([, items]) => items.length)
      .flatMap(([title, items]) => [
        titles ? el("h2", {}, title) : "",
        el("ul", {}, ...items.map((model) => row(model, isPinned(model)))),
      ]),
  );
  note.textContent = models.length && !found.length ? "No model has this in its acronym or name." : "";
  note.hidden = !note.textContent;
}

function row(model, isPinned) {
  const ended = model.lastRun !== null || model.replacedBy !== "";
  const about = ended ? `${model.description} (ended)` : model.description;
  const pin = isPinned ? `Unpin ${model.name}` : `Pin ${model.name}`;
  const open = () => {
    current = model.name;
    remember();
    for (const item of list.querySelectorAll("li")) {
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
    el(
      "button",
      {
        ...{ className: "icon pin", title: pin, "aria-label": pin, "aria-pressed": String(isPinned) },
        onclick: () => vscode.postMessage({ type: "pin", model: model.name, pinned: !isPinned }),
      },
      icon("M5.5 2h5M6.5 2v4.5L4.5 9.5h7l-2-3V2M8 9.5V14"),
    ),
  );
  item.dataset.model = model.name;
  item.classList.toggle("current", model.name === current);
  return item;
}

// --- Messages --------------------------------------------------------------

window.addEventListener("message", ({ data }) => {
  switch (data.type) {
    case "starting":
      if (!models.length) {
        list.replaceChildren();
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
      list.replaceChildren(
        el(
          "div",
          { className: "failed" },
          data.noUv ? button("Install uv", "installUv") : null,
          button("Try Again", "restart"),
          button("Show Log", "showLog"),
          data.noUv ? null : button("Use a Local Herbie Folder", "useLocalHerbie"),
        ),
      );
      break;
    }
  }
});

clear.hidden = !input.value;
note.hidden = true;
vscode.postMessage({ type: "ready" });
