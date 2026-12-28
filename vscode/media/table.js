// @ts-check
/* global el */
// A table that can be searched and sorted, for lists such as fires and storms.
"use strict";

/**
 * @typedef {{
 *   head: string,
 *   cell: (item: any) => (string | Node | (string | Node)[]),
 *   value: (item: any) => (string | number | null),
 *   down?: boolean,
 * }} Column `value` is what it is sorted by; with `down`, the first click puts the largest first.
 */

/**
 * @param {{
 *   items: any[],
 *   columns: Column[],
 *   what: string,
 *   by: string,
 *   words: (item: any) => string,
 *   choice: { filter?: string, sort?: string, down?: boolean },
 *   lead?: (item: any) => Node,
 *   most?: number,
 * }} options `choice` keeps what the user has typed and clicked; `lead` makes a first cell, such as a check box; `most` is how many rows there can be
 */
function dataTable({ items, columns, what, by, words, choice, lead, most = 200 }) {
  const filter = el("input", {
    type: "search",
    placeholder: `Filter ${items.length.toLocaleString()} ${what} by ${by}`,
    ariaLabel: `Filter the ${what}`,
    value: choice.filter ?? "",
    oninput: () => ((choice.filter = filter.value), fill()),
  });
  const body = el("tbody");
  const count = el("p", { className: "dim", role: "status" });
  const heads = columns.map((column) => {
    const arrow = el("span", { className: "arrow", ariaHidden: "true" });
    const button = el("button", {
      title: `Sort by ${column.head.toLowerCase()}`,
      onclick: () => {
        const again = choice.sort === column.head;
        choice.down = again ? !choice.down : Boolean(column.down);
        choice.sort = column.head;
        fill();
      },
    }, column.head, arrow);
    return { column, arrow, cell: el("th", { scope: "col" }, button) };
  });
  function fill() {
    const typed = filter.value.toLowerCase().split(/\s+/).filter(Boolean);
    const found = items.filter((item) => {
      const text = words(item).toLowerCase();
      return typed.every((word) => text.includes(word));
    });
    const by = columns.find(({ head }) => head === choice.sort);
    if (by) {
      const sign = choice.down ? -1 : 1;
      const none = (value) => value === null || value === "";
      found.sort((one, other) => {
        const [a, b] = [by.value(one), by.value(other)];
        // What is not known is at the end in both directions.
        if (none(a) || none(b)) return Number(none(a)) - Number(none(b));
        return sign * (typeof a === "string" ? a.localeCompare(String(b)) : a - Number(b));
      });
    }
    for (const { column, arrow, cell } of heads) {
      const on = column === by;
      arrow.textContent = on ? (choice.down ? "▼" : "▲") : "";
      if (on) cell.setAttribute("aria-sort", choice.down ? "descending" : "ascending");
      else cell.removeAttribute("aria-sort");
    }
    body.replaceChildren(
      ...found.slice(0, most).map((item) =>
        el("tr", {}, ...(lead ? [el("td", {}, lead(item))] : []), ...columns.map(({ cell }) => el("td", {}, ...[cell(item)].flat()))),
      ),
    );
    if (!found.length) body.append(el("tr", {}, el("td", { colSpan: columns.length + (lead ? 1 : 0) }, `No ${what} fit.`)));
    count.textContent = found.length > most ? `The first ${most.toLocaleString()} of ${found.length.toLocaleString()}. Type to find others, or sort them.` : "";
    count.hidden = !count.textContent;
  }
  fill();
  return el(
    "div",
    {},
    filter,
    el(
      "div",
      { className: "fire-table" },
      el("table", {}, el("thead", {}, el("tr", {}, ...(lead ? [el("th", {}, "")] : []), ...heads.map(({ cell }) => cell))), body),
    ),
    count,
  );
}
