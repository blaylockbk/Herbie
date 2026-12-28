// @ts-check
/* global LAYERS, COLORS, look, showPreview, el, state, guide, sameField, usual, COMMON, fieldName, useMovieKeys */
/* global hasRivals, rivals, startRival, clearRivals */
// The panels below the list of variables: up to four maps or figures of the same file, side by side.
// Each has its own variable, layers and colors. The first one leads: it has the movie and the arrows,
// and the others follow its time.
"use strict";

const MOST_PANELS = 4;

/**
 * @typedef {{
 *   id: string,
 *   look: any,
 *   field: any,
 *   lost: any,
 *   name: string,
 *   synced: boolean,
 *   cell: HTMLElement,
 *   toolbar: HTMLElement,
 *   view: any,
 *   mine: any,
 *   rival: string,
 *   member: null | number | "spread",
 *   at: any,
 *   guide: any,
 *   note: string,
 * }} Panel lost is the field from before the model was changed, and view what showPreview gives. In
 *   Compare Models, rival is another model, at the time of the first one that is shown, guide finds
 *   its files; in Ensemble Maps, it is the name of a member. The note says what differs; see media/compare.js.
 */

/** @returns {Panel} */
const newPanel = (choice) => ({
  id: crypto.randomUUID(), // A new figure takes the place of an older one with the same.
  ...{ look: choice, field: null, lost: null, name: "", synced: true, view: null, mine: null },
  ...{ rival: "", member: null, at: null, guide: null, note: "" },
  ...{ cell: el("div", { className: "panel" }), toolbar: el("div") },
});

/** @type {Panel[]} */ const panels = [newPanel(look)];
/** @type {Panel} The one whose tab is open. */ let active = panels[0];

/** What the page has around the panels now. */
const board = {
  /** @type {any} */ place: null,
  grid: el("div"),
  movie: el("div"),
  /** Below the maps, for the switch between the maps and the figures if there are several. */
  foot: el("div"),
  switch: kindSwitch(),
  /** The panels whose figure is being drawn. */
  drawing: new Set(),
};

/** Makes the list of variables again, for another panel; `add` also shows a first variable there. */
/** @type {null | { again: () => void, add: () => void, act: (type: string, item: any) => void }} */ let chooser = null;

/** The choices for a new panel: the layers of another one, and automatic colors. */
function lookLike(other) {
  const own = {
    ...Object.fromEntries([...Object.keys(LAYERS), "track"].map((name) => [name, other[name]])),
    ...{ overlays: new Set(other.overlays), area: other.area, ...COLORS, change: false, variable: "" },
  };
  // These are the same for all panels.
  return Object.defineProperties(own, { units: { get: () => look.units }, kind: { get: () => look.kind } });
}

// Without the first model, there is nothing to compare the others with.
const leader = () => (hasRivals ? panels[0] : (panels.find((panel) => panel.view) ?? panels[0]));
const leads = (panel) => panel === leader();
const followers = () => panels.filter((panel) => !leads(panel));

/** Find the field of a panel in another file, or a similar one after the model has changed. */
function fieldIn(panel, { list, specials }) {
  const find = (field) => sameField(field.special ? specials : list, field) ?? null;
  if (panel.field) return find(panel.field);
  if (!panel.lost) return null;
  const common = COMMON.find(({ text }) => text === panel.name);
  return find(panel.lost) ?? (common ? usual(common, list) : null);
}

/** The model has changed, so the variables have other names. */
function loseFields() {
  for (const panel of panels) Object.assign(panel, { lost: panel.field ?? panel.lost, field: null });
}

// --- The parts of the page --------------------------------------------------

/** Make the places for the maps of another box of the grid. */
function openPanels(place) {
  board.place = place;
  board.grid = el("div");
  board.movie = el("div");
  board.foot = el("div", { className: "under" }, el("span"));
  board.drawing.clear();
  for (const panel of panels) Object.assign(panel, { view: null, mine: null });
  place.replaceChildren(board.grid, board.movie, board.foot);
  for (const panel of panels) putOnPage(panel);
  arrange();
}

/** Put a panel on the page, empty. */
function putOnPage(panel) {
  panel.toolbar = el("div", { className: "toolbar" });
  panel.cell = el("div", { className: "panel" });
  // Whatever is clicked in a panel, its settings are those above.
  for (const type of ["pointerdown", "focusin"]) panel.cell.addEventListener(type, () => activate(panel));
  board.grid.before(panel.toolbar);
  board.grid.append(panel.cell);
}

/** Make the page fit the number of panels, and the one that is active and the one that leads. */
function arrange() {
  const first = leader();
  const many = panels.length > 1;
  board.grid.className = `panels of-${panels.length}${hasRivals ? " models" : ""}${panels.length > 6 ? " many" : ""}`;
  putSwitch(many ? null : first.view?.under());
  panels.forEach((panel, i) => {
    panel.toolbar.hidden = panel !== active;
    panel.cell.classList.toggle("active", many && panel === active);
    if (many) {
      panel.cell.setAttribute("role", "group");
      panel.cell.setAttribute("aria-label", `Panel ${i + 1}: ${panel.name}`);
    } else {
      panel.cell.removeAttribute("role");
      panel.cell.removeAttribute("aria-label");
    }
    panel.view?.lead(panel === first);
    if (panel !== first) panel.view?.player.element.remove();
  });
  const { view } = first;
  guide.movie = view?.movie ?? null;
  if (!view) return;
  useMovieKeys(view.player.step);
  // One movie is for all panels, so it is below them.
  const { element } = view.player;
  const home = many ? null : view.map()?.element;
  if (home?.parentElement) {
    if (home.nextSibling !== element) home.after(element);
  } else if (many && element.parentElement !== board.movie) board.movie.replaceChildren(element);
  view.player.update();
}

/** Two choices in a corner below the maps: the map to work with, or how it looks as a figure. */
function kindSwitch() {
  const choice = (kind, text, title) => {
    const input = el("input", { type: "radio", name: "kind", value: kind, checked: look.kind === kind, onchange: () => setKind(kind) });
    return el("label", { title }, input, el("span", {}, text));
  };
  return el(
    "div",
    { className: "kinds", role: "radiogroup", ariaLabel: "Show as" },
    choice("map", "Interactive Map", "Zoom, move, play, and read the values"),
    choice("figure", "Python Figure", "How the map looks in Python with Matplotlib, which is also how it is saved"),
  );
}

/** Put the switch below the map or the figure of the only panel, or below all of them. */
function putSwitch(place) {
  const home = place ?? board.foot;
  board.switch.hidden = !leader().view;
  if (board.switch.parentElement !== home) home.append(board.switch);
}

/** Change the picture, but if the user has just used the switch, not where that is on the screen. */
function keepSwitch(change) {
  const used = board.switch.contains(document.activeElement);
  const before = board.switch.getBoundingClientRect().top;
  change();
  if (!used) return;
  // It has moved to another place on the page.
  /** @type {HTMLElement} */ (board.switch.querySelector("input:checked")).focus({ preventScroll: true });
  window.scrollBy(0, board.switch.getBoundingClientRect().top - before);
}

/** Show the maps or the figures of all panels. */
function setKind(kind) {
  look.kind = kind;
  for (const input of board.switch.querySelectorAll("input")) input.checked = input.value === kind;
  keepSwitch(() => {
    for (const panel of panels) panel.view?.kindChanged();
    arrange();
  });
}

/** A figure takes a few seconds, so the switch says that it is on its way. */
function tellDrawing(panel, isBusy) {
  if (isBusy) board.drawing.add(panel);
  else board.drawing.delete(panel);
  board.switch.classList.toggle("busy", board.drawing.size > 0);
}

/** The tabs above the list of variables: one for each panel, and one to add another. */
function panelTabs() {
  const list = el("div", { className: "tabs", role: "tablist", ariaLabel: "Panels" });
  panels.forEach((panel, i) => {
    const isActive = panel === active;
    const text = panel.name || "Variable";
    const tab = el(
      "button",
      {
        ...{ role: "tab", title: `Panel ${i + 1}: ${text}`, tabIndex: isActive ? 0 : -1 },
        onclick: () => {
          activate(panel);
          focusTab();
        },
        onkeydown: (event) => {
          const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
          if (!by || panels.length < 2) return;
          event.preventDefault();
          activate(panels[(i + by + panels.length) % panels.length]);
          focusTab();
        },
      },
      ...(panels.length > 1 ? [el("b", {}, String(i + 1)), " "] : []),
      text,
    );
    tab.setAttribute("aria-selected", String(isActive));
    list.append(tab);
    if (panels.length > 1 && isActive) {
      const close = el("button", { className: "close", title: `Remove panel ${i + 1}`, onclick: () => removePanel(panel) }, "×");
      close.setAttribute("aria-label", close.title);
      tab.after(close);
    }
  });
  if (panels.length < MOST_PANELS) {
    const title = "Show another variable beside this one, with its own layers and colors";
    list.append(el("button", { className: "add", title, onclick: addPanel }, "+ Add Panel"));
  }
  return el("div", { className: "panel-tabs" }, list);
}

const focusTab = () =>
  /** @type {HTMLElement | null} */ (document.querySelector('.panel-tabs [aria-selected="true"]'))?.focus({ preventScroll: true });

/** Change the page above the maps, but not where they are on the screen. */
function holdStill(change) {
  const before = board.grid.getBoundingClientRect().top;
  change();
  window.scrollBy(0, board.grid.getBoundingClientRect().top - before);
}

// --- What the user can do ----------------------------------------------------

/** Open the tab of a panel. */
function activate(panel) {
  if (hasRivals || panel === active || !panels.includes(panel)) return; // The settings are for all models.
  active = panel;
  holdStill(() => {
    chooser?.again();
    arrange();
  });
}

function addPanel() {
  if (panels.length >= MOST_PANELS) return;
  const panel = newPanel(lookLike(active.look));
  panels.push(panel);
  active = panel;
  putOnPage(panel);
  arrange();
  chooser?.add();
  focusTab();
}

function removePanel(panel) {
  if (panels.length < 2) return;
  const at = panels.indexOf(panel);
  panel.view?.player.pause();
  panels.splice(at, 1);
  panel.mine = null;
  tellDrawing(panel, false);
  panel.cell.remove();
  panel.toolbar.remove();
  if (panel === active) active = panels[Math.min(at, panels.length - 1)];
  holdStill(() => {
    chooser?.again();
    arrange();
  });
  focusTab();
}

// --- What the panels show ----------------------------------------------------

/**
 * Show a field in a panel. Returns when the first picture is there.
 * @param {Panel} panel
 * @param {{ file: any, winds: any[], list: any[] }} chosen
 * @param {any} field
 */
async function startPanel(panel, { file, winds, list }, field) {
  const time = { run: file.run, step: file.step };
  leader().view?.player.pause();
  const mine = {};
  const common = COMMON.find((item) => usual(item, list) === field);
  Object.assign(panel, { mine, field, lost: null, view: null, name: common?.text ?? fieldName(field) });
  const open = () => panel.mine === mine && panel.cell.isConnected;
  const shown = showPreview(panel, file, field, winds, guide, open);
  arrange();
  if (hasRivals) {
    for (const other of rivals()) startRival(other, time);
    await shown;
    return open();
  }
  // The others may be at a time without data, or in the middle of a movie.
  for (const other of panels) {
    const goal = other !== panel && other.view?.goal();
    if (goal && (goal.run !== file.run || goal.step !== file.step)) other.view.visit(file);
  }
  await shown;
  return open();
}

/** Show the same as before in a panel, of another file. */
function continuePanel(panel, chosen) {
  const found = fieldIn(panel, chosen);
  const { special, limits } = panel.field ?? panel.lost ?? {};
  if (found) return startPanel(panel, chosen, special ? { ...found, limits } : found);
  panel.view = null;
  panel.toolbar.replaceChildren();
  const text = `${panel.name || "This variable"} is not in this file. Choose another variable for this panel.`;
  panel.cell.replaceChildren(el("p", {}, text));
  if (hasRivals) clearRivals();
  arrange();
  return Promise.resolve(true);
}

/** Load a file for the panels that follow, so that all change at the same time. */
const prepareFollowers = (time) => Promise.all(followers().map((panel) => panel.view?.prepare(time)));

/** Whether those that have a map also have the one of this time. */
const followersHave = (time) => followers().every(({ view }) => !view?.map() || view.has(time));
/** Whether another panel is still loading its map for a time. */
const followersLoad = (time) => followers().some(({ view }) => view?.map() && view.isLoading(time));

/** Bring the other panels to the time of the first one. */
function follow(time) {
  for (const panel of followers()) {
    if (panel.view?.isReady()) panel.view.visit(time);
    else if (panel.rival) startRival(panel, time);
    else if (panel.field && !guide.isMissing(time)) {
      // It had nothing to show in the file before.
      const mine = (panel.mine = {});
      guide.load(time).then(
        (next) => panel.mine === mine && panels.includes(panel) && continuePanel(panel, next),
        () => undefined, // The first panel tells what is wrong with the file.
      );
    }
  }
}

// --- The same part of the map ------------------------------------------------

/** The panels that move with this one. */
const together = (panel) => (panel.synced ? panels.filter((other) => other.synced) : [panel]);

/** The maps that can show the same part as the one of this panel. */
const mapsWith = (panel) => {
  const map = panel.view?.map();
  const others = together(panel).filter((other) => other !== panel).map((other) => other.view?.map());
  return others.filter((other) => map && other?.data.key === map.data.key && other.zoom !== undefined);
};

/** The user has moved the map of a panel. */
function moveOthers(panel) {
  const map = panel.view?.map();
  for (const other of mapsWith(panel)) other.setView(map.getView());
}

/** The mouse is on the map of a panel, or has left it, so the others show the same place. */
function pointOthers(panel, place) {
  const others = mapsWith(panel);
  // With a hand, it would be hard to see which place the others show.
  panel.view?.map()?.canvas.classList.toggle("pointing", Boolean(place) && others.length > 0);
  for (const other of others) other.showPointed(place);
}

/** Let the map of a panel show what the others show. Returns whether there are any. */
function joinOthers(panel) {
  const [other] = mapsWith(panel);
  if (!other) return false;
  const map = panel.view.map();
  map.first = other.first ?? other.data.box; // Another model can have a smaller area.
  map.setView(other.getView());
  return true;
}

/** The button on a map that ties it to the others. It only shows with several panels. */
function syncButton(panel) {
  const button = el("button", {
    className: "sync",
    onclick: () => {
      panel.synced = !panel.synced;
      for (const { view } of panels) view?.map()?.showPointed(null); // The next move of the mouse tells it again.
      if (panel.synced) joinOthers(panel);
      tell();
    },
  }, "Sync");
  const tell = () => {
    button.setAttribute("aria-pressed", String(panel.synced));
    button.title = panel.synced ? "Moves with the other maps; click to move it alone" : "Moves alone; click to move it with the other maps";
    button.setAttribute("aria-label", "Move and zoom with the other maps");
  };
  tell();
  return button;
}

/** Make figures of an area that the user has drawn. */
function setArea(panel, area) {
  for (const { look: choice } of together(panel)) choice.area = area;
  if (look.kind !== "figure") setKind("figure");
  else for (const { view } of together(panel)) view?.draw();
}

/** Show all of the map, in the figure and on the map. */
function showWhole(panel) {
  for (const { look: choice, view } of together(panel)) {
    choice.area = null;
    view?.map()?.reset();
    view?.draw();
  }
}

/** The user has chosen another unit for a kind of quantity. */
function changeUnitsOfOthers(panel, kind, unit) {
  for (const other of panels) if (other !== panel) other.view?.useUnit(kind, unit);
}
