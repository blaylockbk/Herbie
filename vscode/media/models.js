// @ts-check
/* global el, wordsOf, pickList, pickMenu */
// The list of models, with a search box and pins: always open in the panel of the banner, or as a menu.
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
  const all = `${item.name} ${item.description} ${item.origin} ${item.originName}`.toLowerCase();
  return wordsOf(text).every((word) => all.includes(word)) ? 3 : -1;
}

/** Models that fit, those with a fitting acronym first. */
function findModels(models, text) {
  if (!text.trim()) return models;
  return models
    .map((item) => ({ item, rank: rankModel(item, text) }))
    .filter(({ rank }) => rank >= 0)
    .sort((a, b) => a.rank - b.rank) // Keeps the order of equal ones.
    .map(({ item }) => item);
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
  const row = (item) => {
    const ended = item.lastRun !== null || item.replacedBy !== "";
    const words = ended ? `${item.description} (ended)` : item.description;
    const from = item.origin ? `Made by: ${item.originName}` : "";
    return { key: item.name, name: item.name, words, badge: item.origin, title: [`${item.name}: ${words}`, from, optionWords(item)].filter(Boolean).join("\n"), value: item };
  };
  return {
    label: "Search models by acronym, name or who makes them",
    placeholder: "Search models, such as hrrr or canadian ensemble",
    nothing: "No model has this in its name, or is made by them.",
    groups: (text) => {
      const found = findModels(models(), text).map(row);
      return /** @type {[string, any[]][]} */ ([
        ["Pinned", found.filter(({ key }) => isPinned(key))],
        ["All models", found.filter(({ key }) => !isPinned(key))],
      ]);
    },
    isPinned,
    isCurrent: ({ key }) => key === current(),
    choose: ({ key }) => key !== current() && choose(key),
    pin,
  };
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
  const { input, list, fill } = pickList({ ...modelItems(on), choose, placeholder: "Search models" });
  /** Begin again, with the chosen model in view. */
  function show() {
    input.value = "";
    fill();
    const row = /** @type {HTMLElement | null} */ (list.querySelector("[aria-current]"));
    if (row) list.scrollTop = Math.max(0, row.offsetTop - list.offsetTop - list.clientHeight / 2);
  }
  return { show, fill, element: el("div", { className: "models" }, input, list) };
}

/** A button with the chosen model, which opens such a list. */
function modelMenu(/** @type {ModelsOn} */ on) {
  const menu = pickMenu({ dialog: "Choose a model", ...modelItems(on) });
  /** Show the chosen model on the button, and the pins in the list. */
  const fill = () => {
    const item = on.models().find((one) => one.name === on.current());
    menu.fill(item?.name ?? on.text ?? "", item ? `${item.name}: ${item.description}. Click to choose another model` : "Choose a model");
  };
  return { element: menu.element, fill };
}
