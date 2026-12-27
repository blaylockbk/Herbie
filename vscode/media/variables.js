// @ts-check
/* global state, vscode, pickMenu, COMMON, usual, fieldName, sameKey, search, pad */
// Variables and specialized plots that the user can pin. All applications share the pins.
"use strict";

/** Pinned until the user changes it. Each model has its own names for the usual ones. */
const FIRST_PINS = () => [
  ...COMMON.map(({ text }) => `usual:${text}`),
  ...["speed", "t", "rh"].map((key) => `section:${key}`),
];

const pinnedFields = () => state.pinnedFields ?? FIRST_PINS();
const isPinnedField = (key) => pinnedFields().includes(key);

function pinField(key, pinned) {
  const others = pinnedFields().filter((item) => item !== key);
  vscode.postMessage({ type: "pinFields", names: pinned ? [...others, key] : others });
}

/** Tell the lists that are on the page about other pins. */
function usePins(names) {
  state.pinnedFields = names;
  document.dispatchEvent(new Event("pins"));
}

/** Call something when the pins change, as long as an element is on the page. */
function onPins(element, act) {
  const listen = () => {
    if (element.isConnected) act();
    else document.removeEventListener("pins", listen);
  };
  document.addEventListener("pins", listen);
}

/**
 * Describe the variables and specialized plots of a file for a list.
 * @param {any[]} fields
 * @param {any[]} specials
 */
function fieldItems(fields, specials) {
  const names = fields.map((field) => {
    const name = fieldName(field);
    return name.startsWith(field.variable) ? name : `${name} (${field.variable})`;
  });
  const count = new Map();
  for (const name of names) count.set(name, (count.get(name) ?? 0) + 1);
  const common = new Map();
  for (const item of COMMON) {
    const field = usual(item, fields);
    if (field && !common.has(field)) common.set(field, item.text);
  }
  const plain = fields.map((field, i) => {
    // The time of the file is no news, except where a file has several.
    const label = count.get(names[i]) > 1 && field.time ? `${names[i]}, ${field.time}` : names[i];
    const text = common.get(field);
    const key = text ? `usual:${text}` : sameKey(field);
    const [head, ...rest] = label.split(", ");
    return {
      ...{ key, name: head, words: rest.join(", "), title: label, value: field },
      // Several levels of a variable can be pinned, so that the level is needed.
      short: text ?? [field.derived || !field.name ? field.variable : field.name, field.level, field.lead !== undefined && `F${pad(field.lead)}`].filter(Boolean).join(", "),
      ...{ group: "", find: `${label} ${field.name} ${field.time}` },
    };
  });
  const more = (item) => specials.filter((other) => other.special === item.special && other.level === item.level).length > 1;
  const special = specials.map((item) => {
    const words = [item.level, ...(more(item) ? [item.time, item.extra] : [])].filter(Boolean).join(", ");
    return {
      ...{ key: sameKey(item), name: item.variable, words, title: item.about, value: item },
      short: [item.variable, item.level].filter(Boolean).join(", "),
      ...{ group: item.group, find: `${item.variable} ${words} ${item.group} specialized` },
    };
  });
  // Those without a name are for experts.
  return {
    plain: [...plain.filter(({ value }) => value.name), ...plain.filter(({ value }) => !value.name)],
    special,
  };
}

/** The pinned ones, in the order of the pins; two with the same name are both there. */
const pinnedOf = (items) => pinnedFields().flatMap((key) => items.filter((item) => item.key === key));

/** The items that fit a text, by group, with the pinned ones first. */
function fieldGroups(items, text, title) {
  const found = search(items, text, ({ find }) => find);
  const rest = found.filter(({ key }) => !isPinnedField(key));
  const groups = new Map();
  for (const item of rest) {
    const name = item.group || title;
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push(item);
  }
  // Without a search, the pins keep their own order.
  const pinned = text.trim() ? found.filter(({ key }) => isPinnedField(key)) : pinnedOf(items);
  return /** @type {[string, any[]][]} */ ([["Pinned", pinned], ...groups]);
}

const PIN_LIST = {
  isPinned: isPinnedField,
  pin: pinField,
  label: "Search the variables",
  nothing: "No variable has these words. Try fewer, such as temperature.",
};

/**
 * A button that opens the list of variables.
 * @param {{
 *   items: () => any[],
 *   dialog: string,
 *   title?: string,
 *   choose: (item: any) => void,
 *   isCurrent: (item: any) => boolean,
 *   stays?: boolean,
 *   above?: any,
 * }} on above is an item before all others, which cannot be pinned
 */
function fieldMenu({ items, title = "All variables", above = null, ...on }) {
  const count = items().length; // Zero if they come later.
  const menu = pickMenu({
    ...PIN_LIST,
    placeholder: count ? `Search ${count.toLocaleString()} variables, such as temperature 2 m` : "Search, such as humidity",
    groups: (text) => [["", above && !text.trim() ? [above] : []], ...fieldGroups(items(), text, title)],
    ...on,
  });
  onPins(menu.element, menu.refill);
  return menu;
}
