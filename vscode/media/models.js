// @ts-check
/* global el, wordsOf, pickList, pickMenu */
// The list of models, with a search box, filters and pins: always open in the panel of the banner, or as a menu.
"use strict";

/** Only letters and digits, so that "hrrr-ak" and "gefs bc" find HRRRAK and GEFS_BC. */
const squash = (text) => text.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");

/** How well a model fits: 0 is best, and -1 is not at all. */
function rankModel(item, text) {
  const wanted = squash(text);
  const name = squash(item.name);
  if (wanted && name === wanted) return 0;
  if (wanted && name.startsWith(wanted)) return 1;
  if (wanted && name.includes(wanted)) return 2;
  const all = `${item.name} ${item.description} ${item.origin} ${item.originName} ${item.types.join(" ")}`.toLowerCase();
  return wordsOf(text).every((word) => all.includes(word)) ? 3 : -1;
}

/** From A to Z, whether a name has small letters or not. */
const byName = (a, b) => a.name.localeCompare(b.name, "en");

/** Models that fit, those with a fitting acronym first. */
function findModels(models, text) {
  const sorted = [...models].sort(byName);
  if (!text.trim()) return sorted;
  return sorted
    .map((item) => ({ item, rank: rankModel(item, text) }))
    .filter(({ rank }) => rank >= 0)
    .sort((a, b) => a.rank - b.rank) // Keeps the order of equal ones.
    .map(({ item }) => item);
}

/** The types of models, as in MODEL_TYPES of Herbie. */
const MODEL_TYPES = {
  Global: "For the whole world",
  Regional: "For a part of the world",
  Analysis: "What the weather is or was, not a forecast; also reanalyses",
  Observations: "Made from measurements, such as those of radars and gauges",
  AI: "Made by machine learning",
};
const AREAS = ["Global", "Regional"];

/** Whether a model has the chosen types: one of the chosen areas, and one of the others. So "Regional" and "AI" show regional AI models. */
function hasTypes({ types }, /** @type {Set<string>} */ wanted) {
  const areas = AREAS.filter((type) => wanted.has(type));
  const others = [...wanted].filter((type) => !AREAS.includes(type));
  return [areas, others].every((some) => !some.length || some.some((type) => types.includes(type)));
}

/** Everyone who makes a model; some are made by several. */
const makersOf = ({ origin }) => origin.split(" + ").filter(Boolean);

/**
 * Buttons for the types of models, and a menu of those who make them.
 * @param {() => any[]} models
 * @param {() => void} changed
 */
function modelFilters(models, changed) {
  /** @type {Set<string>} */ const wanted = new Set();
  const types = el("div", { className: "types", role: "group", ariaLabel: "Types of models" });
  for (const [type, title] of Object.entries(MODEL_TYPES)) {
    const button = el("button", { type: "button", title }, type);
    button.dataset.type = type;
    button.setAttribute("aria-pressed", "false");
    button.addEventListener("click", () => {
      if (!wanted.delete(type)) wanted.add(type);
      button.setAttribute("aria-pressed", String(wanted.has(type)));
      changed();
    });
    types.append(button);
  }
  const maker = el("select", { ariaLabel: "Who makes the models", onchange: () => changed() });
  const element = el("div", { className: "model-filters" }, types, maker);

  /** Offer what these models have. An older Herbie does not say their types. */
  function fill() {
    const all = models();
    for (const button of /** @type {NodeListOf<HTMLElement>} */ (types.querySelectorAll("button"))) {
      const type = button.dataset.type ?? "";
      button.hidden = !wanted.has(type) && !all.some((item) => item.types.includes(type));
    }
    const counts = new Map(all.flatMap(makersOf).map((name) => [name, 0]));
    for (const name of all.filter((item) => hasTypes(item, wanted)).flatMap(makersOf)) counts.set(name, (counts.get(name) ?? 0) + 1);
    const chosen = counts.has(maker.value) ? maker.value : "";
    const names = [...counts.keys()].sort((a, b) => a.localeCompare(b, "en"));
    maker.replaceChildren(
      el("option", { value: "" }, "Made by anyone"),
      ...names.map((name) => el("option", { value: name }, `Made by ${name} (${counts.get(name)})`)),
    );
    maker.value = chosen;
    maker.hidden = !names.length;
  }

  return {
    ...{ element, fill },
    isOn: () => wanted.size > 0 || maker.value !== "",
    fits: (item) => hasTypes(item, wanted) && (!maker.value || makersOf(item).includes(maker.value)),
  };
}

/**
 * @typedef {{
 *   models: () => any[],
 *   pinned: () => string[],
 *   current: () => string,
 *   choose: (name: string) => void,
 *   pin: (name: string, pinned: boolean) => void,
 *   text?: string,
 * }} ModelsOn text is on the button of a menu while no model is chosen
 */

/** What the list of models and the menu of models have in common. */
function modelItems(/** @type {ModelsOn} */ { models, pinned, current, choose, pin }) {
  const isPinned = (name) => pinned().includes(name);
  const filters = modelFilters(models, () => changed());
  /** What to do after another filter was chosen; the list is made after this. */
  let changed = () => {};
  const row = (item) => {
    const ended = item.lastRun !== null || item.replacedBy !== "";
    const words = ended ? `${item.description} (ended)` : item.description;
    const from = item.origin ? `Made by: ${item.originName}` : "";
    const types = item.types.length ? `Type: ${item.types.join(", ")}` : "";
    return { key: item.name, name: item.name, words, badge: item.origin, title: [`${item.name}: ${words}`, from, types, optionWords(item)].filter(Boolean).join("\n"), value: item };
  };
  const on = {
    label: "Search models by acronym, name, type or who makes them",
    placeholder: "Search models, such as hrrr or canadian ensemble",
    nothing: "No model fits. Try another search, or fewer filters.",
    groups: (text) => {
      filters.fill();
      const found = findModels(models().filter(filters.fits), text).map(row);
      return /** @type {[string, any[]][]} */ ([
        ["Pinned", found.filter(({ key }) => isPinned(key))],
        [filters.isOn() ? "Models" : "All models", found.filter(({ key }) => !isPinned(key))],
      ]);
    },
    isPinned,
    isCurrent: ({ key }) => key === current(),
    choose: ({ key }) => key !== current() && choose(key),
    pin,
  };
  return { on, filters: filters.element, whenChanged: (/** @type {() => void} */ then) => (changed = then) };
}

/** What a model has to choose from, such as "product: sfc, prs, nat, subh". */
function optionWords(/** @type {any} */ { options }) {
  const words = options.map(({ name, values }) => {
    const text = name.replaceAll("_", " ");
    if (!values) return text;
    const some = values.slice(0, 6).join(", ");
    return `${text}: ${some}${values.length > 6 ? ` and ${values.length - 6} more` : ""}`;
  });
  return words.join(" · ");
}

/** The list of all models. */
function modelList(/** @type {ModelsOn} */ on) {
  const choose = ({ key }) => {
    if (key !== on.current()) on.choose(key);
    if (input.value) show(); // The search is over, and the other models are there again.
  };
  const items = modelItems(on);
  const { input, list, fill } = pickList({ ...items.on, choose, placeholder: "Search models" });
  items.whenChanged(() => {
    fill();
    list.scrollTop = 0;
  });
  /** Begin again, with the chosen model in view. */
  function show() {
    input.value = "";
    fill();
    const row = /** @type {HTMLElement | null} */ (list.querySelector("[aria-current]"));
    if (row) list.scrollTop = Math.max(0, row.offsetTop - list.offsetTop - list.clientHeight / 2);
  }
  return { show, fill, element: el("div", { className: "models" }, input, items.filters, list) };
}

/** A button with the chosen model, which opens such a list. */
function modelMenu(/** @type {ModelsOn} */ on) {
  const items = modelItems(on);
  const menu = pickMenu({ dialog: "Choose a model", ...items.on, above: items.filters });
  items.whenChanged(() => menu.refill());
  /** Show the chosen model on the button, and the pins in the list. */
  const fill = () => {
    const item = on.models().find((one) => one.name === on.current());
    menu.fill(item?.name ?? on.text ?? "", item ? `${item.name}: ${item.description}. Click to choose another model` : "Choose a model");
  };
  return { element: menu.element, fill };
}
