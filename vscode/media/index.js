// @ts-check
/* global el, dataTable */
// The table of what is in one file, in a tab of its own. extension.ts sends it with one message.
"use strict";

{
  const vscode = /** @type {any} */ (globalThis).acquireVsCodeApi();
  const app = /** @type {HTMLElement} */ (document.getElementById("app"));

  const size = (bytes) => {
    if (bytes === null) return "";
    if (bytes < 1e6) return `${Math.ceil(bytes / 1e3).toLocaleString()} kB`;
    return bytes < 1e9 ? `${(bytes / 1e6).toFixed(1)} MB` : `${(bytes / 1e9).toFixed(1)} GB`;
  };

  /** Show the fields of a file. A column that would be empty is left out. */
  function show({ title, name, place, made, rows }) {
    const column = (head, key, more = {}) => ({ head, value: (row) => row[key] ?? null, cell: (row) => String(row[key] ?? ""), ...more });
    const number = (row) => (row.sub > 1 ? `${row.value}.${row.sub}` : String(row.value));
    const columns = [
      { head: "Message", value: (row) => (typeof row.value === "number" ? row.value + row.sub / 1000 : row.value), cell: number },
      column("Variable", "variable"),
      column("Name", "name"),
      column("Units", "units"),
      column("Level", "level"),
      column("Time", "time"),
      column("Details", "extra"),
      column("Start (byte)", "start", { cell: ({ start }) => (start === null ? "" : start.toLocaleString()) }),
      column("Size", "size", { down: true, cell: (row) => size(row.size) }),
    ].filter(({ cell }) => rows.some((row) => cell(row)));
    const whole = rows.every((row) => row.size !== null) ? rows.reduce((sum, row) => sum + row.size, 0) : null;
    const about = [`${rows.length.toLocaleString()} fields`, whole ? size(whole) : ""].filter(Boolean).join(" · ");
    app.replaceChildren(
      el("div", { className: "heading" },
        el("h2", {}, title, " ", el("span", { className: "dim" }, about)),
        el("button", { onclick: () => vscode.postMessage({ type: "raw" }) }, "View Raw Index")),
      el("p", { className: "dim place" }, made ? "This file has no index. Herbie read this list from the file: " : "", place || name),
      dataTable({
        ...{ items: rows, columns, what: "fields", by: "variable, name or level, such as TMP 2 m", choice: {}, most: 3000 },
        words: (row) => [row.value, row.variable, row.name, row.units, row.level, row.time, row.extra].join(" "),
      }),
    );
    app.querySelector("input")?.focus();
  }

  window.addEventListener("message", ({ data }) => {
    if (data.type === "index") show(data.index);
  });
  vscode.postMessage({ type: "ready" });
}
