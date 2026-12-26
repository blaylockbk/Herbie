// @ts-check
/* global el */
// The menu of models in the banner, with a search box and pins.
"use strict";

const wordsOf = (text) => text.toLowerCase().split(/\s+/).filter(Boolean);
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

/** The text, with the words that were searched for marked. */
function markWords(text, wanted) {
  const words = wordsOf(wanted).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) return [text];
  const parts = text.split(new RegExp(`(${words.join("|")})`, "gi"));
  return parts.map((part, i) => (i % 2 ? el("mark", {}, part) : part));
}

/**
 * A button with the chosen model, which opens a list to search, choose and pin.
 * @param {{
 *   models: () => any[],
 *   pinned: () => string[],
 *   current: () => string,
 *   choose: (name: string) => void,
 *   pin: (name: string, pinned: boolean) => void,
 * }} on
 */
function modelMenu({ models, pinned, current, choose, pin }) {
  const name = el("strong");
  const about = el("span", { className: "dim" });
  const button = el("button", { className: "model-button", onclick: () => (menu.hidden ? open() : close(true)) }, name, about, el("span", { className: "arrow" }, "▾"));
  button.setAttribute("aria-haspopup", "dialog");
  const input = el("input", {
    ...{ type: "search", placeholder: "Search models, such as hrrr or canadian ensemble", spellcheck: false },
    ariaLabel: "Search models by acronym or name",
    oninput: () => {
      fillList();
      list.scrollTop = 0;
    },
  });
  const list = el("div", { className: "model-list" });
  const menu = el("div", { className: "model-menu", role: "dialog", ariaLabel: "Choose a model", hidden: true }, input, list);
  const element = el("div", { className: "model-picker" }, button, menu);
  const rows = () => /** @type {HTMLElement[]} */ ([...list.querySelectorAll(".model")]);

  function row(item) {
    const isPinned = pinned().includes(item.name);
    const ended = item.lastRun !== null || item.replacedBy !== "";
    const words = ended ? `${item.description} (ended)` : item.description;
    const onclick = () => {
      close(true);
      if (item.name !== current()) choose(item.name);
    };
    const title = isPinned ? `Unpin ${item.name}` : `Pin ${item.name}`;
    const star = el("button", { className: "pin", title, ariaLabel: title, onclick: () => pin(item.name, !isPinned) }, isPinned ? "★" : "☆");
    star.setAttribute("aria-pressed", String(isPinned));
    const main = el(
      "button",
      { className: "model", title: `${item.name}: ${words}`, onclick },
      el("strong", {}, ...markWords(item.name, input.value)),
      el("span", { className: "dim" }, ...markWords(words, input.value)),
    );
    if (item.name === current()) main.setAttribute("aria-current", "true");
    const line = el("li", {}, star, main);
    line.dataset.model = item.name;
    return line;
  }

  function fillList() {
    const found = findModels(models(), input.value);
    const isPinned = (item) => pinned().includes(item.name);
    const groups = [
      ["Pinned", found.filter(isPinned)],
      ["All models", found.filter((item) => !isPinned(item))],
    ];
    list.replaceChildren(
      ...groups
        .filter(([, items]) => items.length)
        .flatMap(([title, items]) => [el("h3", {}, title), el("ul", {}, ...items.map(row))]),
    );
    if (!found.length) list.append(el("p", { className: "dim" }, "No model has this in its name."));
  }

  /** Show the chosen model on the button, and the pins in the list. */
  function fill() {
    const item = models().find((one) => one.name === current());
    name.textContent = item?.name ?? "";
    about.textContent = item?.description ?? "";
    button.title = item ? `${item.name}: ${item.description}. Click to choose another model` : "";
    if (menu.hidden) return;
    const top = list.scrollTop;
    // The rows are new after this; keep the place of the keyboard.
    const { activeElement } = document;
    const held = activeElement?.closest("li")?.dataset.model;
    const kind = activeElement?.classList.contains("pin") ? ".pin" : ".model";
    fillList();
    list.scrollTop = top;
    if (held) /** @type {any} */ (list.querySelector(`li[data-model="${CSS.escape(held)}"] ${kind}`))?.focus({ preventScroll: true });
  }

  function open() {
    input.value = "";
    menu.hidden = false;
    button.setAttribute("aria-expanded", "true");
    fillList();
    list.scrollTop = 0;
    input.focus();
  }

  function close(focus = false) {
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
    if (focus) button.focus();
  }
  close();

  menu.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.stopPropagation();
      close(true);
    } else if (event.key === "Enter" && event.target === input) {
      rows()[0]?.click();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const all = rows();
      const now = all.indexOf(/** @type {any} */ (document.activeElement?.closest("li")?.querySelector(".model")));
      const next = now + (event.key === "ArrowDown" ? 1 : -1);
      if (next < 0) input.focus();
      else all[next]?.focus();
    }
  });
  document.addEventListener("pointerdown", (event) => {
    if (!menu.hidden && !element.contains(/** @type {Node} */ (event.target))) close();
  });
  element.addEventListener("focusout", (event) => {
    const next = /** @type {Node | null} */ (event.relatedTarget);
    if (next && !element.contains(next)) close();
  });
  return { element, fill };
}
