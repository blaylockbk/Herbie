// @ts-check
// The list of applications in the side bar. src/sidebar.ts is the other side.
"use strict";

/** @type {any} */
const vscode = /** @type {any} */ (globalThis).acquireVsCodeApi();
const app = /** @type {HTMLElement} */ (document.getElementById("app"));

const folder = /** @type {HTMLElement} */ (document.getElementById("folder"));
const version = /** @type {HTMLElement} */ (document.getElementById("version"));
folder.addEventListener("click", () => vscode.postMessage({ type: "command", name: "chooseSaveDirectory" }));

// The note about the preview is not in the page if the user closed it before.
const preview = document.getElementById("preview");
preview?.querySelector("button")?.addEventListener("click", () => {
  preview.remove();
  /** @type {HTMLElement | null} */ (list.querySelector(".app"))?.focus({ preventScroll: true }); // Its button had the keyboard.
  vscode.postMessage({ type: "closePreview" });
});

/** @type {{ id: string, title: string, about: string }[]} */
let apps = [];
/** @type {string[]} */
let pinned = [];
/** Which applications have a tab, and which one is in front. */
/** @type {{ open: string[], active?: string }} */
let tabs = { open: [] };
let isReady = false;

const list = el("ul", { className: "apps", onkeydown: move });
const note = el("p", { className: "note", role: "status", hidden: true });
const help = el("div", { className: "failed" });
app.append(list, note, help);

/** Pictures of the applications. */
const PICTURES = {
  explore: "M1.5 3.5l4-1.5 5 2 4-1.5v10l-4 1.5-5-2-4 1.5zM5.5 2v10M10.5 4v10",
  compare: "M1.5 2.5h5.5v11H1.5zM9 2.5h5.5v11H9zM1.5 9.5l2-2.5 1.5 1.5 2-2M9 7l2 2 1.5-1 2 2.5",
  ensemble: "M1.5 1.5h7v7h-7zM11 1.5h3.5V5H11zM11 7.5h3.5V11H11zM1.5 11H5v3.5H1.5zM7.5 11H11v3.5H7.5z",
  plume: "M2 2v12h12M4 9c3 0 5-1 10-5.5M4 9c3 0 5 0 10-2M4 9c3 0 5 .5 10 1.5",
  series: "M2 2v12h12M4.5 10.5l2.5-4 3 2.5L14 4",
  heat: "M1.5 2.5h13v11h-13zM1.5 6.2h13M1.5 9.8h13M5.8 2.5v11M10.2 2.5v11M7 8h2M11.5 4.4h2M2.8 11.7h2",
  sounding: "M2 14h12M4 14l8-12M9 14c1-3-3-4-2-7s2-2 1-5",
  section: "M2 2v12h12M2 14l3-3.5 2.5 2 3-4.5 3.5 6M4.5 6c2-2 4 1 6-.5s2-1 3-1",
  fires: "M8 1.5c.5 3 4.5 4.5 4.5 8.5a4.5 4.5 0 0 1-9 0c0-2 1-3 2-4 .3 1.2 .8 1.7 1.5 2C7 6 6.5 4 8 1.5z",
  storms: "M8 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM3.5 9.5C2.5 5 6 2 11.5 2 9.5 2.8 9 4 9.5 5.8M12.5 6.5C13.5 11 10 14 4.5 14c2-.8 2.5-2 2-3.8",
  bulk: "M8 2v8M4.5 6.5L8 10l3.5-3.5M2.5 13.5h11",
};

/** Go through the list with the arrow keys. */
function move(event) {
  const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
  if (!step) return;
  event.preventDefault();
  const all = /** @type {HTMLElement[]} */ ([...list.querySelectorAll(".app")]);
  all[all.indexOf(event.target.closest("li")?.querySelector(".app")) + step]?.focus();
}

/** Show the applications, the pinned ones first. */
function show() {
  const isPinned = (item) => pinned.includes(item.id);
  const sorted = [...apps.filter(isPinned), ...apps.filter((item) => !isPinned(item))];
  // The rows are new after this; keep the place of the keyboard.
  const { activeElement } = document;
  const held = activeElement?.closest("li")?.dataset.app;
  const kind = activeElement?.classList.contains("pin") ? ".pin" : ".app";
  list.replaceChildren(...sorted.map((item) => card(item, isPinned(item))));
  if (held) /** @type {any} */ (list.querySelector(`li[data-app="${held}"] ${kind}`))?.focus();
}

function card(item, isPinned) {
  const title = isPinned ? `Unpin ${item.title}` : `Pin ${item.title}`;
  const onclick = () => vscode.postMessage({ type: "pinApp", name: item.id, pinned: !isPinned });
  const row = el(
    "li",
    {},
    el(
      "button",
      {
        className: "app",
        onclick: () => vscode.postMessage({ type: "openApp", app: item.id }),
      },
      icon(PICTURES[item.id]),
      el("span", {}, el("span", { className: "name" }, item.title), el("span", { className: "about" }, item.about)),
    ),
    el(
      "button",
      { className: "icon pin", title, "aria-label": title, "aria-pressed": String(isPinned), onclick },
      icon(PIN),
    ),
  );
  row.dataset.app = item.id;
  mark(row, item);
  return row;
}

/** Show whether an application has a tab, and whether it is the one in front. */
function mark(row, item) {
  const isOpen = tabs.open.includes(item.id);
  const isActive = tabs.active === item.id;
  row.classList.toggle("open", isOpen);
  row.classList.toggle("active", isActive);
  const button = row.querySelector(".app");
  if (isActive) button.setAttribute("aria-current", "page");
  else button.removeAttribute("aria-current");
  button.title = `${isOpen ? "Go to" : "Open"} ${item.title}${isOpen ? ", which is open" : ""}: ${item.about}`;
}

function tell(text) {
  note.textContent = text;
  note.hidden = !text;
}

window.addEventListener("message", ({ data }) => {
  switch (data.type) {
    case "apps":
      ({ apps, pinned } = data);
      show();
      break;
    case "tabs":
      tabs = { open: data.open, active: data.active };
      for (const item of apps) {
        const row = list.querySelector(`li[data-app="${item.id}"]`);
        if (row) mark(row, item);
      }
      break;
    case "about":
      // Herbie has no version, and no folder of its own, before it has started.
      version.textContent = [data.herbie && `Herbie ${data.herbie}`, `Extension ${data.extension}`].filter(Boolean).join(" · ");
      folder.textContent = `Downloads: ${data.saveDir}`;
      folder.hidden = !data.saveDir;
      break;
    case "starting":
      if (!isReady) tell(data.text || "Starting Herbie…");
      break;
    case "started":
      isReady = true;
      tell("");
      help.replaceChildren();
      break;
    case "failed": {
      isReady = false;
      const button = (text, name) =>
        el("button", { onclick: () => vscode.postMessage({ type: "command", name }) }, text);
      tell(
        data.noUv
          ? "Herbie runs with uv, which was not found. Install uv, then try again."
          : "Herbie could not start.",
      );
      help.replaceChildren(
        ...(data.noUv ? [button("Install uv", "installUv")] : []),
        button("Try Again", "restart"),
        button("Show Log", "showLog"),
        ...(data.noUv ? [] : [button("Choose Where Herbie Is…", "choosePath")]),
      );
      break;
    }
  }
});

vscode.postMessage({ type: "ready" });
