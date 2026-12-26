// @ts-check
/* global wordsOf, pickMenu */
// The menu of models in the banner, with a search box and pins.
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
  const all = `${item.name} ${item.description}`.toLowerCase();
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
 * A button with the chosen model, which opens a list to search, choose and pin.
 * @param {{
 *   models: () => any[],
 *   pinned: () => string[],
 *   current: () => string,
 *   choose: (name: string) => void,
 *   pin: (name: string, pinned: boolean) => void,
 *   text?: string,
 * }} on text is on the button while no model is chosen
 */
function modelMenu({ models, pinned, current, choose, pin, text: empty = "" }) {
  const isPinned = (name) => pinned().includes(name);
  const row = (item) => {
    const ended = item.lastRun !== null || item.replacedBy !== "";
    const words = ended ? `${item.description} (ended)` : item.description;
    return { key: item.name, name: item.name, words, title: `${item.name}: ${words}`, value: item };
  };
  const menu = pickMenu({
    dialog: "Choose a model",
    label: "Search models by acronym or name",
    placeholder: "Search models, such as hrrr or canadian ensemble",
    nothing: "No model has this in its name.",
    groups: (text) => {
      const found = findModels(models(), text).map(row);
      return [
        ["Pinned", found.filter(({ key }) => isPinned(key))],
        ["All models", found.filter(({ key }) => !isPinned(key))],
      ];
    },
    isPinned,
    isCurrent: ({ key }) => key === current(),
    choose: ({ key }) => key !== current() && choose(key),
    pin,
  });
  /** Show the chosen model on the button, and the pins in the list. */
  const fill = () => {
    const item = models().find((one) => one.name === current());
    menu.fill(item?.name ?? empty, item ? `${item.name}: ${item.description}. Click to choose another model` : "Choose a model");
  };
  return { element: menu.element, fill };
}
