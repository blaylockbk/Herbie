// @ts-check
/* global fieldItems, isPinnedField, pinField, onPins */
/* global search, ask, el, group, labeled, link, vscode, state, pad, options, datePicker, firstDay, lastDay, useFiles */
// Download many files: a range of dates, some lead times, and some variables or whole files.
"use strict";

/** What the user has chosen; the dates stay when another model is chosen, the rest does not. */
const bulk = {
  key: "",
  first: "",
  last: "",
  /** The user has chosen the dates. Else they are the newest day with files, once it is `found`. */
  hasDates: false,
  found: false,
  /** @type {Set<string> | null} Initialization times such as 06:00; null for all. */ times: null,
  /** Such as 0-48/3; empty for the first lead time, and "all" for every one. */
  steps: "",
  whole: false,
  /** @type {Map<string, any>} The chosen variables, by the search that finds them. */ fields: new Map(),
  filter: "",
  code: "",
  token: 0,
  /** @type {any} */ plan: null,
  /** @type {any} The variables of one of the files. */ example: null,
  exampleKey: "",
  /** @type {any} */ progress: null,
};
/** Draws the progress again, while the view is open. */
let bulkProgress = () => {};

const count = (number, word) => `${number.toLocaleString()} ${word}${number === 1 ? "" : "s"}`;

/** Write a size in bytes. */
function amount(size) {
  const [unit, by] = size >= 1e12 ? ["TB", 1e12] : size >= 1e9 ? ["GB", 1e9] : ["MB", 1e6];
  return `${Number((size / by).toPrecision(size / by >= 100 ? 3 : 2)).toLocaleString()} ${unit}`;
}

/** Write lead times shortly: 0, 1, 2, 3, 6 becomes 0-3, 6. */
function stepsText(numbers) {
  const parts = [];
  for (let i = 0; i < numbers.length; i++) {
    const start = i;
    while (numbers[i + 1] === numbers[i] + 1) i++;
    parts.push(i > start ? `${numbers[start]}-${numbers[i]}` : `${numbers[i]}`);
  }
  return parts.join(", ");
}

/**
 * Buttons that are on or off. Shift and a click change all from the last one clicked.
 * @param {{ key: any, text: string }[]} items
 * @param {Set<any>} on
 * @param {(on: Set<any>) => void} onchange
 */
function toggles(items, on, onchange) {
  let last = -1;
  const box = el("div", { className: "toggles", role: "group" });
  const buttons = items.map(({ key, text }, i) => {
    const button = el("button", {}, text);
    button.setAttribute("aria-pressed", String(on.has(key)));
    button.addEventListener("click", (event) => {
      const value = !on.has(key);
      const [from, to] = event.shiftKey && last >= 0 ? [Math.min(last, i), Math.max(last, i)] : [i, i];
      for (let n = from; n <= to; n++) {
        if (value) on.add(items[n].key);
        else on.delete(items[n].key);
        buttons[n].setAttribute("aria-pressed", String(value));
      }
      last = i;
      onchange(on);
    });
    return button;
  });
  box.append(...buttons);
  return box;
}

/** Show the view in a place of the page. */
function showBulk(place) {
  const key = JSON.stringify([state.model, options()]);
  if (bulk.key !== key) {
    Object.assign(bulk, { key, times: null, steps: "", plan: null, example: null, exampleKey: "" });
    bulk.fields = new Map();
    if (!bulk.hasDates) Object.assign(bulk, { first: "", last: "", found: false });
  }
  if (!bulk.last && state.picked) bulk.hasDates = true; // In another app.
  const inside = (day) => (day < firstDay() ? firstDay() : day > lastDay() ? lastDay() : day);
  bulk.last = inside(bulk.last || state.date);
  bulk.first = inside(bulk.first || state.date);

  const dates = el("div", { className: "controls" });
  const times = el("div");
  const steps = el("div");
  const variables = el("div");
  const summary = el("p", { className: "status", role: "status" });
  const progress = el("div", { className: "bulk-progress" });
  const code = el("div");
  const params = () => ({
    ...{ model: state.model, options: options(), provider: "any" },
    ...{ first: bulk.first, last: bulk.last, steps: bulk.steps },
    times: bulk.times && [...bulk.times].sort(),
    searches: bulk.whole ? [] : [...bulk.fields.keys()],
  });
  const heading = (text, ...more) => el("div", { className: "bulk-heading" }, el("h3", {}, text), ...more);

  // --- Dates
  const drawDates = () => {
    const picker = (text, name) =>
      datePicker({
        ...{ text, value: bulk[name], min: firstDay(), max: lastDay() },
        range: () => [bulk.first, bulk.last],
        onchange: (day) => {
          bulk[name] = day;
          bulk.hasDates = true;
          if (bulk.first > bulk.last) bulk.first = bulk.last = day;
          drawDates();
          update();
        },
      });
    dates.replaceChildren(group("Dates (UTC)", picker("First", "first"), picker("Last", "last")));
  };

  // --- Initialization times and lead times
  const drawTimes = () => {
    const all = bulk.plan.times;
    const on = new Set(bulk.times ?? all);
    const set = (chosen) => {
      bulk.times = chosen.size === all.length ? null : chosen;
      update();
    };
    const pick = (chosen) => {
      set(chosen);
      drawTimes();
    };
    times.replaceChildren(
      heading(
        "Initialization times (UTC)",
        link("All", () => pick(new Set(all))),
        link("None", () => pick(new Set())),
      ),
      toggles(all.map((time) => ({ key: time, text: time })), on, set),
    );
  };

  const drawSteps = () => {
    const known = bulk.plan.steps;
    const input = el("input", {
      value: bulk.steps === "all" ? stepsText(known) : bulk.steps || stepsText(bulk.plan.chosen),
      placeholder: "0-48/3",
      ariaLabel: "Lead times in hours",
      onchange: () => pick(input.value.trim()),
    });
    const pick = async (text) => {
      bulk.steps = text;
      if (await update()) drawSteps();
    };
    const first = known[0] ?? bulk.plan.chosen[0] ?? 0;
    const name = first === 0 ? "Analysis Only" : `First Only (F${pad(first)})`;
    steps.replaceChildren(
      heading(
        "Forecast lead times (hours)",
        link(name, () => pick("")),
        known.length > 1 ? link("All", () => pick("all")) : null,
        input,
      ),
    );
    if (known.length > 1) {
      const set = (chosen) => {
        bulk.steps = stepsText([...chosen].sort((a, b) => a - b));
        input.value = bulk.steps;
        // Without any, it would mean the analysis.
        if (chosen.size) update();
        else pick("");
      };
      const items = known.map((step) => ({ key: step, text: step === 0 ? "0 (analysis)" : String(step) }));
      steps.append(toggles(items, new Set(bulk.plan.chosen), set));
    }
  };

  // --- Variables
  const about = (field) => [field.name || field.variable, field.level].filter(Boolean).join(", ");
  const drawVariables = () => {
    const mode = (whole, text) => {
      const radio = el("input", {
        ...{ type: "radio", name: "bulk-mode", checked: bulk.whole === whole },
        onchange: () => {
          bulk.whole = whole;
          drawVariables();
          update();
        },
      });
      return el("label", { className: "check" }, radio, el("span", {}, text));
    };
    variables.replaceChildren(
      heading("Variables", el("div", { className: "checks" }, mode(false, "Chosen variables"), mode(true, "Whole files"))),
    );
    if (bulk.whole) return;
    if (!bulk.example) {
      variables.append(el("p", { className: "status busy" }, "Reading the list of variables…"));
      return;
    }
    if (bulk.example.error) {
      variables.append(el("p", { className: "error" }, bulk.example.error));
      return;
    }
    const chips = el("div", { className: "chips" });
    const list = el("div", { className: "bulk-list" });
    const box = el("input", {
      ...{ type: "search", value: bulk.filter, placeholder: "Search, such as temperature 2 m" },
      ariaLabel: "Search the variables",
      oninput: () => {
        bulk.filter = box.value;
        drawList();
      },
    });
    // Those without a name are for experts, so they come last.
    const sorted = [...bulk.example.fields].sort((a, b) => Number(!a.name) - Number(!b.name));
    // Those that are pinned in the other applications come first.
    const items = fieldItems(sorted.map((field) => ({ time: "", extra: "", ...field })), []).plain;
    const keys = new Map(items.map(({ key, value }) => [value.search, key]));
    const isPinned = (field) => isPinnedField(keys.get(field.search) ?? "");
    const shown = () => {
      const found = search(sorted, bulk.filter, (field) => `${about(field)} ${field.variable}`);
      return [...found.filter(isPinned), ...found.filter((field) => !isPinned(field))];
    };
    const changed = () => {
      drawChips();
      update();
    };
    const drawChips = () => {
      chips.replaceChildren(
        ...[...bulk.fields].map(([key, field]) => {
          const remove = () => {
            bulk.fields.delete(key);
            drawList();
            changed();
          };
          const button = el("button", { onclick: remove, title: "Remove", ariaLabel: `Remove ${about(field)}` }, "✕");
          return el("span", { className: "chip" }, about(field), button);
        }),
      );
      if (bulk.fields.size > 1) {
        chips.append(
          link("Remove all", () => {
            bulk.fields.clear();
            drawList();
            changed();
          }),
        );
      }
    };
    const drawList = () => {
      const found = shown();
      list.replaceChildren(
        ...found.map((field) => {
          const box = el("input", {
            ...{ type: "checkbox", checked: bulk.fields.has(field.search) },
            onchange: () => {
              if (box.checked) bulk.fields.set(field.search, field);
              else bulk.fields.delete(field.search);
              changed();
            },
          });
          const count = Object.keys(field.messages).length;
          const more = count > 1 ? ` · ${count} fields` : "";
          const pinned = isPinned(field);
          const title = `${pinned ? "Unpin" : "Pin"} ${about(field)}`;
          const star = el("button", {
            ...{ type: "button", className: "pin", title, ariaLabel: title },
            onclick: (event) => {
              event.preventDefault(); // It is inside of the label of the box.
              pinField(keys.get(field.search), !pinned);
            },
          }, pinned ? "★" : "☆");
          star.setAttribute("aria-pressed", String(pinned));
          return el("label", {}, star, box, el("span", {}, about(field)), el("span", { className: "dim" }, field.variable + more));
        }),
      );
      if (!found.length) list.append(el("p", { className: "dim" }, "No variable matches."));
    };
    variables.append(
      box,
      list,
      chips,
      el("p", { className: "dim" }, `From the file of ${bulk.example.run} UTC, F${pad(bulk.example.step)}.`),
    );
    drawChips();
    drawList();
    onPins(list, drawList);
  };

  // --- Summary, code and download
  const size = () => {
    if (!bulk.example || bulk.example.error) return null;
    if (bulk.whole) return bulk.example.size;
    const messages = {};
    for (const key of bulk.fields.keys()) {
      Object.assign(messages, bulk.example.fields.find((field) => field.search === key)?.messages);
    }
    const sizes = Object.values(messages);
    return sizes.length && sizes.every((item) => item !== null) ? sizes.reduce((a, b) => a + b, 0) : null;
  };
  const ready = () => Boolean(bulk.plan?.files && (bulk.whole || bulk.fields.size));
  const total = () => {
    const one = size();
    return one === null ? null : one * bulk.plan.files;
  };

  const drawCode = () => {
    code.replaceChildren();
    if (!bulk.code || !ready()) return;
    const text = bulk.code === "python" ? bulk.plan.python : bulk.plan.command;
    const tab = (name, title) => {
      const show = () => {
        bulk.code = name;
        drawCode();
      };
      const button = el("button", { role: "tab", onclick: show }, title);
      button.setAttribute("aria-selected", String(bulk.code === name));
      return button;
    };
    code.append(
      el("div", { className: "tabs", role: "tablist" }, tab("python", "Python"), tab("command", "Command Line")),
      text
        ? el("pre", { className: "code", tabIndex: 0 }, text)
        : el("p", {}, "These are too many runs for one command. Use the Python code."),
    );
    if (text) {
      code.append(el("button", { onclick: () => vscode.postMessage({ type: "copy", text }) }, "Copy Code"));
    }
  };

  const download = el(
    "button",
    {
      className: "primary",
      onclick: () => {
        const { files } = bulk.plan;
        bulk.progress = { done: 0, total: files, failed: 0 };
        drawSummary();
        vscode.postMessage({ type: "bulk", params: params(), files, size: total() });
      },
    },
    "Download",
  );
  const show = el(
    "button",
    {
      onclick: () => {
        bulk.code = bulk.code ? "" : "python";
        drawSummary();
      },
    },
    "Show Code",
  );

  const drawSummary = (problem = "") => {
    const running = bulk.progress && !bulk.progress.ended;
    download.disabled = !ready() || Boolean(running) || Boolean(problem);
    show.disabled = !ready() || Boolean(problem);
    show.textContent = bulk.code ? "Hide Code" : "Show Code";
    summary.className = problem ? "status error" : "status";
    if (problem) {
      summary.textContent = problem;
      code.replaceChildren();
      return;
    }
    if (!bulk.plan) return;
    const { runs, files } = bulk.plan;
    const all = total();
    summary.textContent = !files
      ? "Nothing is chosen. Choose at least one initialization time that is not in the future."
      : `${count(files, "file")} from ${count(runs, "run")}` +
        (all === null ? "" : `, about ${amount(all)}`) +
        (ready() ? "." : ". Choose at least one variable, or whole files.");
    drawCode();
  };

  bulkProgress = () => {
    if (!progress.isConnected) return;
    const now = bulk.progress;
    progress.replaceChildren();
    if (now && !now.ended) {
      progress.append(
        el("progress", { max: now.total, value: now.done, ariaLabel: "Download" }),
        el(
          "span",
          {},
          `${now.done.toLocaleString()} of ${now.total.toLocaleString()} files` +
            (now.failed ? `, ${now.failed.toLocaleString()} not available` : ""),
        ),
        el("button", { onclick: () => vscode.postMessage({ type: "stopBulk" }) }, "Stop"),
      );
    } else if (now?.error) {
      progress.append(el("p", { className: "error" }, now.error));
    } else if (now?.result) {
      const { saved, size: got, folder: where, failed, failures, stopped } = now.result;
      progress.append(
        el(
          "p",
          {},
          `${stopped ? "Stopped. " : ""}${count(saved, "file")} downloaded (${amount(got)})` +
            (where ? `, the first in ${where}.` : "."),
        ),
      );
      if (failures) {
        progress.append(
          el(
            "details",
            {},
            el("summary", {}, `${count(failures, "file")} could not be downloaded`),
            el("pre", { className: "code" }, failed.join("\n") + (failures > failed.length ? "\n…" : "")),
          ),
        );
      }
    }
    drawSummary();
  };

  // --- Asking Herbie
  /** Nobody has chosen a day, and the newest one with files is not known yet. */
  const needsDay = () => !bulk.hasDates && !bulk.found;

  async function loadExample() {
    const { searches: _, ...file } = params();
    const wanted = JSON.stringify(file);
    if (bulk.exampleKey === wanted) return;
    bulk.exampleKey = wanted;
    const newest = needsDay();
    let answer;
    try {
      answer = await ask("bulkFields", { ...file, newest });
    } catch (error) {
      answer = { error: error.message };
    }
    if (bulk.exampleKey !== wanted) return;
    bulk.example = answer;
    if (newest && needsDay() && answer.run) {
      bulk.found = true;
      const day = answer.run.slice(0, 10);
      if (day !== bulk.last) {
        bulk.first = bulk.last = day;
        bulk.exampleKey = JSON.stringify({ ...file, first: day, last: day });
        // The view may have been drawn again since.
        if (!place.contains(variables)) return void (place.isConnected && state.view === "bulk" && showBulk(place));
        drawDates();
        void start();
        return;
      }
    }
    if (!place.contains(variables)) return;
    drawVariables();
    drawSummary();
  }

  /** Tell the banner and the grid which files these are. */
  function showUsed() {
    const { runs, files, chosen } = bulk.plan;
    const { first, last, times: some } = bulk;
    const hours = new Set(chosen);
    const span = Math.round((Date.parse(last) - Date.parse(first)) / 864e5) + 1;
    const days = Math.min(7, span);
    const dates = first === last ? last : `${first} to ${last}`;
    const more = span > days ? `; the grid shows the last ${days} days` : "";
    useFiles(files ? `${count(runs, "run")}, ${dates} · ${count(files, "file")}${more}` : "No files are chosen.", {
      has: (run, step) =>
        run.slice(0, 10) >= first && run.slice(0, 10) <= last && (!some || some.has(run.slice(11))) && hours.has(step),
      ...{ date: last, days },
    });
  }

  /** Count the files again; false if something else was chosen in the meantime. */
  async function update() {
    const mine = ++bulk.token;
    download.disabled = true;
    try {
      const plan = await ask("bulkPlan", params());
      if (mine !== bulk.token || !place.contains(summary)) return false;
      bulk.plan = plan;
      drawSummary();
      showUsed();
      if (plan.files || needsDay()) void loadExample();
      return true;
    } catch (error) {
      if (mine === bulk.token && place.contains(summary)) {
        drawSummary(error.message);
        useFiles("No files are chosen.", null);
      }
      return false;
    }
  }

  async function start() {
    if (!(await update())) return;
    drawTimes();
    drawSteps();
    drawVariables();
  }

  place.replaceChildren(
    dates,
    times,
    steps,
    variables,
    summary,
    el("div", { className: "buttons" }, download, show),
    progress,
    code,
  );
  drawDates();
  summary.textContent = "Counting the files…";
  void start();
  bulkProgress();
}
