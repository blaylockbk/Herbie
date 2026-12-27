// @ts-check
/* global el, icon, PIN */
// A list to search, choose and pin: models in the banner, and variables in the applications.
"use strict";

const wordsOf = (text) => text.toLowerCase().split(/\s+/).filter(Boolean);

/** The text, with the words that were searched for marked. */
function markWords(text, wanted) {
  const words = wordsOf(wanted).map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) return [text];
  const parts = text.split(new RegExp(`(${words.join("|")})`, "gi"));
  return parts.map((part, i) => (i % 2 ? el("mark", {}, part) : part));
}

/** A button that pins an item to the top of its list, or takes it away from there. */
function pinButton(name, pinned, onclick) {
  const title = `${pinned ? "Unpin" : "Pin"} ${name}`;
  const button = el("button", { type: "button", className: "pin", title, ariaLabel: title, onclick }, icon(PIN));
  button.setAttribute("aria-pressed", String(pinned));
  return button;
}

/** So many rows are made at once. The others follow when the user scrolls to them. */
const ROWS_AT_ONCE = 120;

/**
 * @typedef {{ key: string, name: string, words: string, short?: string, title?: string, value: any }} PickItem
 *   name is bold and words follow it; short is what the pin says, if it is not the name
 */

/**
 * A search box and a list below it, with the pinned items first.
 * @param {{
 *   label: string,
 *   placeholder: string,
 *   groups: (text: string) => [string, PickItem[]][],
 *   isPinned: (key: string) => boolean,
 *   isCurrent: (item: PickItem) => boolean,
 *   choose: (item: PickItem) => void,
 *   pin: (key: string, pinned: boolean) => void,
 *   nothing: string,
 *   twice?: (item: PickItem) => void,
 *   typed?: (text: string) => void,
 * }} on groups gives those that fit a text, by their titles; twice is for a double click and Enter
 */
function pickList({ label, placeholder, groups, isPinned, isCurrent, choose, pin, nothing, twice, typed }) {
  /** Titles and items that have no row yet. */
  /** @type {(string | PickItem)[]} */ let rest = [];
  const input = el("input", {
    ...{ type: "search", placeholder, spellcheck: false, ariaLabel: label },
    oninput: () => {
      typed?.(input.value);
      fill();
      list.scrollTop = 0;
    },
  });
  const list = el("div", {
    className: "model-list",
    onscroll: () => {
      if (list.scrollTop + list.clientHeight > list.scrollHeight - 200) more();
    },
  });
  const rows = () => /** @type {HTMLElement[]} */ ([...list.querySelectorAll(".model")]);

  function row(item) {
    const pinned = isPinned(item.key);
    const main = el(
      "button",
      { className: "model", title: item.title ?? `${item.name} ${item.words}`.trim(), onclick: () => choose(item) },
      el("strong", {}, ...markWords(item.name, input.value)),
      item.words ? el("span", { className: "dim" }, ...markWords(item.words, input.value)) : "",
    );
    if (twice) {
      main.addEventListener("dblclick", () => twice(item));
      main.addEventListener("keydown", (event) => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        twice(item);
      });
    }
    if (isCurrent(item)) main.setAttribute("aria-current", "true");
    // What is no variable, such as "none", has no key and no pin.
    const line = el("li", {}, ...(item.key ? [pinButton(item.short ?? item.name, pinned, () => pin(item.key, !pinned))] : []), main);
    line.dataset.key = item.key;
    return line;
  }

  function more(count = ROWS_AT_ONCE) {
    for (const item of rest.splice(0, count)) {
      if (typeof item === "string") list.append(...(item ? [el("h3", {}, item)] : []), el("ul"));
      else list.lastElementChild?.append(row(item));
    }
  }

  /** Make the rows again, and keep the place of the list and of the keyboard. */
  function fill() {
    const top = list.scrollTop;
    const { activeElement } = document;
    const held = list.contains(activeElement) ? activeElement?.closest("li")?.dataset.key : undefined;
    const kind = activeElement?.classList.contains("pin") ? ".pin" : ".model";
    const made = list.querySelectorAll("li").length;
    rest = groups(input.value).filter(([, items]) => items.length).flatMap(([title, items]) => [title, ...items]);
    list.replaceChildren();
    if (!rest.length) list.append(el("p", { className: "dim" }, nothing));
    more(Math.max(made, ROWS_AT_ONCE));
    list.scrollTop = top;
    if (held !== undefined) {
      /** @type {any} */ (list.querySelector(`li[data-key="${CSS.escape(held)}"] ${kind}`))?.focus({ preventScroll: true });
    }
  }

  /** Mark another item, without making the rows again. */
  function markCurrent(item) {
    for (const button of rows()) button.removeAttribute("aria-current");
    if (item) list.querySelector(`li[data-key="${CSS.escape(item.key)}"] .model`)?.setAttribute("aria-current", "true");
  }

  /** Scroll to the item that is chosen; only the list moves, not the page. */
  function see() {
    while (rest.length && !list.querySelector("[aria-current]")) more();
    const now = /** @type {HTMLElement | null} */ (list.querySelector("[aria-current]"));
    if (now) list.scrollTop += now.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 3;
  }

  function onkeydown(event) {
    if (event.key === "Enter" && event.target === input) rows()[0]?.click();
    else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const all = rows();
      const now = all.indexOf(/** @type {any} */ (document.activeElement?.closest("li")?.querySelector(".model")));
      const next = now + (event.key === "ArrowDown" ? 1 : -1);
      if (next < 0) input.focus();
      else all[next]?.focus();
    }
  }
  input.addEventListener("keydown", onkeydown);
  list.addEventListener("keydown", onkeydown);
  return { input, list, fill, see, markCurrent };
}

/**
 * A button that opens such a list.
 * @param {any} on as for pickList; with `stays`, the list stays open to choose more
 */
function pickMenu({ choose, stays = false, dialog, ...on }) {
  const name = el("strong");
  const button = el("button", { className: "model-button", onclick: () => (menu.hidden ? open() : close(true)) }, name, el("span", { className: "arrow" }, "▾"));
  button.setAttribute("aria-haspopup", "dialog");
  const inner = pickList({
    ...on,
    choose: (item) => {
      if (!stays) close(true);
      choose(item);
    },
  });
  const menu = el("div", { className: "model-menu", role: "dialog", ariaLabel: dialog, hidden: true }, inner.input, inner.list);
  const element = el("div", { className: "model-picker" }, button, menu);

  /** Show the text on the button, and what has changed in the list. */
  function fill(text, title = "") {
    name.textContent = text;
    button.title = title;
    if (!menu.hidden) inner.fill();
  }

  function open() {
    inner.input.value = "";
    menu.hidden = false;
    // A menu that would leave the page on the right goes to the left.
    menu.classList.remove("to-left");
    menu.classList.toggle("to-left", menu.getBoundingClientRect().right > document.documentElement.clientWidth);
    button.setAttribute("aria-expanded", "true");
    inner.fill();
    inner.list.scrollTop = 0;
    inner.input.focus();
  }

  function close(focus = false) {
    menu.hidden = true;
    button.setAttribute("aria-expanded", "false");
    if (focus) button.focus();
  }
  close();

  menu.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    event.stopPropagation();
    close(true);
  });
  const outside = (event) => {
    if (!menu.hidden && !element.contains(/** @type {Node} */ (event.target))) close();
  };
  document.addEventListener("pointerdown", outside);
  element.addEventListener("focusout", (event) => {
    const next = /** @type {Node | null} */ (event.relatedTarget);
    if (next && !element.contains(next)) close();
  });
  return { element, button, fill, refill: () => !menu.hidden && inner.fill() };
}
