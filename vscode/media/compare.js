// @ts-check
/* global state, isCompare, el, ask, panels, board, leader, newPanel, putOnPage, arrange, look, showPreview, guide, modelMenu, remember, vscode */
/* global isHeat, heat, isStamps, memberGuide */
/* global optionControls, optionsOf, labeled, group, PIN_LIST */
// Compare Models: the first panel has the model of the banner, and each other one shows the same variable of
// another model at the same valid time. The layers, the colors and the area are the same for all of them.
"use strict";

/** Models beside each other, with the one of the banner. */
const mostModels = () => (isHeat ? 10 : 6);
/** Models to begin with, if the user has not chosen any. */
const FIRST_MODELS = ["GFS", "HRRR", "IFS", "RAP", "NBM", "GDPS"];

/** The panels of the other models. */
const rivals = () => panels.filter((panel) => panel.rival);

/** The bar with the models, which stays while the maps below it change. */
const compareBar = el("section", { className: "compare" });
/** @type {{ fill: () => void }[]} */ let rivalMenus = [];

/** The panels have what is in `state.compare`. */
function useModels() {
  const known = (name) => state.models.some((item) => item.name === name);
  state.compare.models ??= FIRST_MODELS.filter((name) => name !== state.model && known(name)).slice(0, isHeat ? 3 : 1);
  state.compare.models = [...new Set(/** @type {string[]} */ (state.compare.models))]
    .filter((name) => known(name) && name !== state.model)
    .slice(0, mostModels() - 1);
  if (isHeat) return;
  for (const panel of rivals()) if (!state.compare.models.includes(panel.rival)) dropRival(panel);
  for (const name of state.compare.models) {
    if (!rivals().some((panel) => panel.rival === name)) panels.push(Object.assign(newPanel(look), { rival: name, name }));
  }
  const place = (panel) => (panel.rival ? state.compare.models.indexOf(panel.rival) : -1);
  panels.sort((a, b) => place(a) - place(b));
}

function dropRival(panel) {
  panel.mine = null;
  panel.cell.remove();
  panel.toolbar.remove();
  panels.splice(panels.indexOf(panel), 1);
}

/** The user has chosen other models. The maps that are there already stay. */
function modelsChanged(names) {
  state.compare.models = names;
  remember();
  const before = new Set(rivals());
  useModels();
  fillCompareBar();
  if (isHeat) heat.changed();
  if (!board.grid.isConnected) return;
  for (const panel of rivals()) {
    if (before.has(panel)) board.grid.append(panel.cell); // In the new order.
    else putOnPage(panel);
  }
  arrange();
  const time = leader().view?.goal();
  if (time) for (const panel of rivals()) if (!before.has(panel)) startRival(panel, time);
}

/** Read the forecasts of the other models again, for another rule or product. */
function startRivals(only = rivals()) {
  if (isHeat) return heat.changed();
  const time = leader().view?.goal();
  if (time) for (const panel of /** @type {any[]} */ (only)) startRival(panel, time);
}

function fillCompareBar() {
  const { models } = state.compare;
  rivalMenus = [];
  const menu = (current, choose, text = "") => {
    const made = modelMenu({
      models: () => state.models.filter(({ name }) => name === current || (name !== state.model && !state.compare.models.includes(name))),
      pinned: () => state.pinned,
      current: () => current,
      choose,
      pin: (name, pinned) => vscode.postMessage({ type: "pin", name, pinned }),
      text,
    });
    made.fill();
    rivalMenus.push(made);
    return made.element;
  };
  const cards = models.map((name) => {
    const item = state.models.find((one) => one.name === name);
    const close = el("button", {
      ...{ className: "close", title: `Remove ${name}`, ariaLabel: `Remove ${name}` },
      onclick: () => {
        modelsChanged(models.filter((other) => other !== name));
        /** @type {any} */ (compareBar.querySelector(".model-button"))?.focus();
      },
    }, "×");
    const change = (option, value) => {
      (state.options[name] ??= {})[option] = value;
      remember();
      startRivals(rivals().filter((panel) => panel.rival === name));
    };
    return el(
      "div",
      { className: "rival choice", role: "group", ariaLabel: name },
      el("div", {}, menu(name, (next) => modelsChanged(models.map((other) => (other === name ? next : other))))),
      ...optionControls(item, change),
      close,
    );
  });
  if (models.length < mostModels() - 1) {
    cards.push(el("div", { className: "add-model" }, menu("", (name) => modelsChanged([...models, name]), "+ Add Model")));
  }
  const rules = [
    ["Same run, or the last one before it", "same"],
    ["Newest run for each time", "newest"],
  ];
  const runs = el("select", {
    onchange: () => {
      state.compare.runs = rules[runs.selectedIndex][1];
      remember();
      startRivals();
    },
  }, ...rules.map(([text]) => el("option", {}, text)));
  runs.selectedIndex = state.compare.runs === "newest" ? 1 : 0;
  const closest = el("input", {
    type: "checkbox",
    checked: state.compare.closest,
    onchange: () => {
      state.compare.closest = closest.checked;
      remember();
      startRivals();
    },
  });
  compareBar.replaceChildren(
    group(`Compare ${state.model} with`, ...cards),
    group(
      isHeat ? "Times of the other models" : "Times",
      labeled("Run of the other models", runs, `The ${isHeat ? "boxes of a column" : "maps"} always have the same valid time`),
      el(
        "label",
        { className: "check", title: "If a model has no forecast for this time, show the one closest to it, at most 3 hours away" },
        closest,
        "Closest time if a model skips one",
      ),
    ),
  );
}

/** What showPreview needs to find the files of another model, by the time of the first one. */
function rivalGuide(panel) {
  /** @type {Map<string, Promise<any>>} */ const known = new Map();
  const { field } = leader();
  const main = { model: state.model, field };
  const { runs, closest } = state.compare;
  const params = { model: panel.rival, options: optionsOf(panel.rival), runs, closest };
  return {
    ...guide,
    // The other model may have what the first one does not.
    isMissing: () => false,
    load({ run, step }) {
      const key = `${run}|${step}`;
      let answer = known.get(key);
      if (!answer) {
        answer = ask("match", { ...params, main: { ...main, run, step } }).then(({ fields, ...found }) => ({ ...found, list: fields }));
        known.set(key, answer);
        answer.catch(() => known.delete(key));
        if (known.size > 60) known.delete([...known.keys()][0]);
      }
      return answer;
    },
  };
}

/** Show the forecast of another model for a time of the first one, given by its run and lead time. */
async function startRival(panel, time) {
  const mine = (panel.mine = {});
  const lead = leader();
  Object.assign(panel, { view: null, at: time, note: "", guide: isStamps ? memberGuide(panel) : rivalGuide(panel) });
  const open = () => panel.mine === mine && panel.cell.isConnected;
  const tell = (className, text) => {
    panel.cell.replaceChildren(el("p", { className: "title" }, panel.rival), el("p", { className }, text));
  };
  tell("status busy", "Looking for the forecast…");
  let next;
  try {
    next = await panel.guide.load(time);
  } catch (error) {
    if (open()) tell("status", error.message);
    return;
  }
  if (!open()) return;
  Object.assign(panel, { field: next.field, note: next.note });
  const shown = showPreview(panel, next.file, next.field, next.winds, panel.guide, open);
  arrange();
  // The first one may have gone on in the meantime.
  const goal = lead.view?.goal();
  if (goal && (goal.run !== time.run || goal.step !== time.step)) panel.view.visit(goal);
  await shown;
}

/** The first model does not have the variable, so there is nothing to compare. */
function clearRivals() {
  for (const panel of rivals()) {
    Object.assign(panel, { view: null, mine: null });
    panel.cell.replaceChildren();
  }
}

// --- The same look -----------------------------------------------------------

/** Do something for the other models after the user has changed it for the first one. */
function alsoRivals(panel, act) {
  if (!panel.rival) for (const { view } of rivals()) if (view) act(view);
}

/** Give the data of another model the colors of the first one, if they have the same unit. */
function sameScale(panel, data) {
  const map = panel.rival && leader().view?.map();
  // One of them may still show the forecast, and the other one its change.
  if (!map || map.data.units !== data.units || map.change !== panel.view.map().change) return data;
  const { cmap, vmin, vmax, hideBelow, suggested } = map.data;
  return { ...data, cmap, vmin, vmax, hideBelow, suggested };
}

/** The button that shows the other models as differences from the first one. */
function differenceButton(changed) {
  const [others, first] = isStamps ? ["members", "the mean"] : ["other models", state.model];
  const button = el("button", {
    title: `Show how much the ${others} differ from ${first}, which stays as it is`,
    onclick: () => {
      state.compare.difference = !state.compare.difference;
      button.setAttribute("aria-pressed", String(state.compare.difference));
      remember();
      changed();
    },
  }, `Difference from ${isStamps ? "Mean" : state.model}`);
  button.setAttribute("aria-pressed", String(Boolean(state.compare.difference)));
  return button;
}

/** Give a difference the widest range of all of them, so that a color means the same on each map. */
function sharedLimits(data) {
  const all = rivals()
    .map(({ view }) => view?.map())
    .filter((map) => map?.change === "minus" && map.own?.units === data.units)
    .map((map) => map.own.vmax);
  const most = Math.max(data.vmax, ...all);
  return { ...data, vmin: -most, vmax: most };
}

/**
 * The maps of the other models are drawn on the projection of the first one, so that the same
 * place is at the same spot on all of them.
 */
async function ontoFirst(panel) {
  if (!panel.rival || isStamps) return {}; // The members have the same grid.
  const { view } = leader();
  await view?.mapped();
  const data = view?.map()?.data;
  return data ? { onto: { key: data.key, box: data.box } } : {};
}
