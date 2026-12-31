// @ts-check
/* global el, icon, state, vscode, placeSearch, samePlace, spot, addPoint, dropPoint, openApp, shownNow, isStamps, drawer, closeDrawer, toggleDrawer, openDrawer, drawerButton */
// The saved places: a list beside each search box, and the panel on the right to add, rename and remove them.
// A point is what an app shows now. A saved place is kept until the user removes it.
"use strict";

const MARKER = "M8 14.5C5 11 3.5 8.7 3.5 6.5a4.5 4.5 0 0 1 9 0c0 2.2-1.5 4.5-4.5 8zM8 4.8a1.7 1.7 0 1 0 0 3.4 1.7 1.7 0 0 0 0-3.4z";

/** Only the apps that are about places have the panel. Wildfires has its own points. */
const hasPlaces = () => ["series", "plume", "heat", "sounding", "section"].includes(state.view);

/** Uses a place as an end of the cross-section. @type {null | ((name: "from" | "to", place: any) => void)} */ let useAsEnd = null;

/** Save a place, or give a new name to one that is saved. Without a name, VS Code asks for one. */
const savePlace = ({ name, lat, lon }) => vscode.postMessage({ type: "savePlace", place: { name, lat, lon } });

const placesButton = () => drawerButton("places", MARKER, "Places", "Places: save the places that you look at often");

/**
 * A search box for places, with the saved ones in a list beside it.
 * @param {(place: { name: string, lat: number, lon: number }) => void} choose
 * @param {{ more?: () => any[], label?: string }} [also] more places for the list, and the name of the list for screen readers
 */
function placeChooser(choose, { more = () => [], label = "Saved places" } = {}) {
  /** @type {any[]} */ let known = [];
  const list = el("select", {
    ariaLabel: label,
    onchange: () => {
      const at = list.selectedIndex - 1;
      list.selectedIndex = 0;
      if (at === known.length) openDrawer("places");
      else if (at >= 0) choose({ ...known[at] });
    },
  });
  const fill = () => {
    // Each place once, also if it is saved and in use.
    known = [...state.places, ...more()].filter((item, i, all) => all.findIndex((other) => samePlace(other, item)) === i);
    const last = state.places.length ? "Edit saved places…" : "Save your own places…";
    list.replaceChildren(...["Saved places", ...known.map((item) => item.name || spot(item)), last].map((text) => el("option", {}, text)));
  };
  fill();
  return { element: el("div", { className: "place-chooser" }, placeSearch(choose), list), fill };
}

/** Buttons that open another app for a place, at the time that is on the map. */
function appsFor(place) {
  const open = (id) => {
    const now = shownNow();
    addPoint({ ...place });
    openApp(id, { at: now && { run: now.run, step: now.step }, point: place });
  };
  return [
    el("button", { onclick: () => open(isStamps ? "plume" : "series") }, "Time Series"),
    ...(isStamps ? [] : [el("button", { onclick: () => open("sounding") }, "Skew-T")]),
  ];
}

// --- The panel ---------------------------------------------------------------

const savedList = el("ul", { className: "saved-places" });
const unsavedList = el("ul", { className: "saved-places" });
const unsaved = el("section", {}, el("h3", {}, "Used now, but not saved"), unsavedList);
/** What the lists were made for, so that the keyboard stays in them while nothing changes. */
let placesShown = "";

function fillPlaces() {
  const close = el("button", { onclick: closeDrawer, title: "Close (Escape)", ariaLabel: "Close" }, "✕");
  const uses = state.view === "section" ? "A and B put a place at an end of the line." : "Tick a place to use it here.";
  drawer.replaceChildren(
    el("div", { className: "heading" }, el("h2", {}, "Places"), close),
    el("p", {}, `Save the places that you look at often. Every app that uses places has them. ${uses}`),
    el("h3", {}, "Add a place"),
    placeSearch(savePlace, () => state.places, "already saved"),
    el("h3", {}, "Saved places"),
    savedList,
    unsaved,
  );
  placesShown = "";
  refreshPlaces();
}

/** Show the lists again if a place or a point has changed. */
function refreshPlaces() {
  if (!savedList.isConnected) return;
  const { from, to } = state.section;
  const key = JSON.stringify([state.places, state.points, from, to]);
  if (key === placesShown) return;
  placesShown = key;
  const held = /** @type {HTMLElement | null} */ (document.activeElement);
  const [part, at] = [held?.dataset.part, held?.closest("li")?.dataset.at];
  savedList.replaceChildren(...state.places.map(savedRow));
  if (!state.places.length) savedList.append(el("li", { className: "dim" }, "None yet. Search a city above, or type its latitude and longitude."));
  const others = state.points.filter((point) => !state.places.some((place) => samePlace(place, point)));
  unsaved.hidden = !others.length;
  unsavedList.replaceChildren(...others.map((point) => row(point, el("span", {}, spot(point)), control("save", el("button", { title: `Save ${spot(point)}`, onclick: () => savePlace(point) }, "Save…")))));
  if (part) /** @type {HTMLElement | null} */ (drawer.querySelector(`li[data-at="${at}"] [data-part="${part}"]`))?.focus();
}

const row = ({ lat, lon }, ...parts) => {
  const item = el("li", {}, ...parts);
  item.dataset.at = `${lat},${lon}`;
  return item;
};
/** Give a control a name, to find it again in a new row. */
const control = (name, element) => {
  element.dataset.part = name;
  return element;
};

/** A saved place: whether it is used, its name, where it is, and a button to remove it. */
function savedRow(place) {
  const { name, lat, lon } = place;
  const box = el("input", {
    ...{ value: name, title: "Click to change the name", ariaLabel: `Name of ${name}`, spellcheck: false },
    onchange: () => {
      const text = box.value.trim();
      if (text) savePlace({ ...place, name: text });
      else box.value = name;
    },
    onkeydown: (event) => {
      if (event.key === "Enter") box.blur();
      if (event.key !== "Escape" || box.value === name) return;
      event.stopPropagation(); // It takes the old name back, and the panel stays.
      box.value = name;
    },
  });
  const where = el("span", { className: "dim" }, `${lat.toFixed(2)}, ${lon.toFixed(2)}`);
  const remove = el("button", { className: "close", title: `Remove ${name} from your saved places`, ariaLabel: `Remove ${name} from your saved places`, onclick: () => vscode.postMessage({ type: "forgetPlace", place }) }, "✕");
  return row(place, ...useOf(place), control("name", box), where, control("remove", remove));
}

/** What uses a saved place in this app. */
function useOf(place) {
  if (state.view === "section") {
    const ends = /** @type {const} */ ([["from", "A"], ["to", "B"]]);
    return ends.map(([end, letter]) => {
      const now = state.section[end];
      const title = `Use ${place.name} as ${letter}`;
      const button = el("button", { className: "end-letter", title, ariaLabel: title, onclick: () => useAsEnd?.(end, place) }, letter);
      button.setAttribute("aria-pressed", String(Boolean(now && samePlace(now, place))));
      return control(end, button);
    });
  }
  const point = state.points.find((item) => samePlace(item, place));
  const box = el("input", { type: "checkbox", checked: Boolean(point), title: `Use ${place.name} here`, ariaLabel: `Use ${place.name} here` });
  box.addEventListener("change", () => (point ? dropPoint(point) : addPoint({ ...place }, true)));
  return [control("use", box)];
}
