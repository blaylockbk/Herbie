// @ts-check
/* global el */
// A button that shows a date and opens a calendar. Every date is text such as 2026-12-25, in UTC.
"use strict";

const DAY = 864e5;
const MONTHS = Array.from({ length: 12 }, (_, i) =>
  new Date(Date.UTC(2000, i)).toLocaleDateString("en-US", { month: "short", timeZone: "UTC" }),
);

const dayText = (time) => new Date(time).toISOString().slice(0, 10);
const moveDay = (day, count) => dayText(Date.parse(day) + count * DAY);
const within = (day, min, max) => (day < min ? min : day > max ? max : day);

/** Go some months on, but stay in the month if it is shorter: January 31 becomes February 28. */
function moveMonth(day, count) {
  const [year, month, date] = day.split("-").map(Number);
  const last = new Date(Date.UTC(year, month + count, 0)).getUTCDate();
  return dayText(Date.UTC(year, month - 1 + count, Math.min(date, last)));
}

/**
 * Make the button and its calendar.
 * @param {{ text: string, value: string, min: string, max: string, onchange: (day: string) => void, range?: () => string[] }} options
 * `range` gives the first and the last day of a range to mark.
 */
function datePicker({ text, value, min, max, onchange, range = () => [] }) {
  let day = within(value, min, max);
  /** The day that has the focus; its month is the one on display. */
  let shown = day;

  const long = (date) =>
    new Date(date).toLocaleDateString("en-US", {
      ...{ weekday: "long", year: "numeric", month: "long", day: "numeric", timeZone: "UTC" },
    });
  const button = el("button", { className: "date", onclick: () => (popup.hidden ? open() : close()) });
  button.setAttribute("aria-haspopup", "dialog");
  const step = (count, sign, name) =>
    el("button", { onclick: () => choose(moveDay(day, count)), title: name, ariaLabel: name }, sign);
  const before = step(-1, "‹", "The day before");
  const after = step(1, "›", "The day after");
  const popup = el("div", { className: "calendar", hidden: true });
  popup.setAttribute("role", "dialog");
  popup.setAttribute("aria-label", `${text}: choose a date`);
  const root = el(
    "div",
    { className: "field" },
    el("span", {}, text),
    el("div", { className: "date-row" }, before, button, after),
    popup,
  );

  const month = el("select", { ariaLabel: "Month", onchange: () => jump() });
  const year = el("select", { ariaLabel: "Year", onchange: () => jump() });
  for (let y = Number(max.slice(0, 4)); y >= Number(min.slice(0, 4)); y--) {
    year.append(el("option", { value: String(y) }, String(y)));
  }
  const turn = (count, sign, name) =>
    el("button", { onclick: () => show(moveMonth(shown, count)), title: name, ariaLabel: name }, sign);
  const back = turn(-1, "‹", "The month before");
  const next = turn(1, "›", "The month after");
  const days = el("table", { role: "grid" });
  popup.append(
    el("div", { className: "calendar-head" }, back, month, year, next),
    days,
    el(
      "div",
      { className: "calendar-foot" },
      el("button", { className: "link", onclick: () => choose(max) }, `Newest: ${max}`),
      el("span", { className: "dim" }, `Since ${min}`),
    ),
  );

  function label() {
    const parts = { weekday: "short", year: "numeric", month: "short", day: "numeric", timeZone: "UTC" };
    button.textContent = new Date(day).toLocaleDateString("en-US", /** @type {any} */ (parts));
    button.setAttribute("aria-label", `${text}: ${long(day)}`);
    before.disabled = day <= min;
    after.disabled = day >= max;
  }

  function choose(date) {
    close();
    const chosen = within(date, min, max);
    if (chosen === day) return;
    day = chosen;
    label();
    onchange(day);
  }

  function jump() {
    const count = (Number(year.value) - Number(shown.slice(0, 4))) * 12 + month.selectedIndex + 1;
    show(moveMonth(shown, count - Number(shown.slice(5, 7))));
  }

  function show(date, focus = false) {
    shown = within(date, min, max);
    const first = `${shown.slice(0, 7)}-01`;
    year.value = shown.slice(0, 4);
    month.replaceChildren(
      ...MONTHS.map((name, i) => {
        const key = `${year.value}-${String(i + 1).padStart(2, "0")}`;
        return el("option", { disabled: key < min.slice(0, 7) || key > max.slice(0, 7) }, name);
      }),
    );
    month.selectedIndex = Number(shown.slice(5, 7)) - 1;
    back.disabled = first <= min;
    next.disabled = shown.slice(0, 7) >= max.slice(0, 7);

    const head = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"].map((name) => el("th", { scope: "col" }, name));
    const [from = "", to = ""] = range();
    const body = el("tbody");
    let cell = moveDay(first, -new Date(first).getUTCDay());
    // Always six weeks, so that the calendar does not jump.
    for (let week = 0; week < 6; week++) {
      const row = el("tr");
      for (let i = 0; i < 7; i++, cell = moveDay(cell, 1)) {
        const item = el("button", { disabled: cell < min || cell > max }, String(Number(cell.slice(8))));
        item.dataset.day = cell;
        item.tabIndex = cell === shown ? 0 : -1;
        item.setAttribute("aria-label", long(cell));
        if (cell === day) item.setAttribute("aria-current", "date");
        if (cell >= from && cell <= to) item.classList.add("between");
        if (cell.slice(0, 7) !== first.slice(0, 7)) item.classList.add("other");
        row.append(el("td", {}, item));
      }
      body.append(row);
    }
    days.replaceChildren(el("thead", {}, el("tr", {}, ...head)), body);
    if (focus) days.querySelector('[tabindex="0"]')?.focus();
  }

  days.addEventListener("click", ({ target }) => target.dataset.day && choose(target.dataset.day));
  days.addEventListener("keydown", (event) => {
    const weekday = new Date(shown).getUTCDay();
    const to = {
      ArrowLeft: () => moveDay(shown, -1),
      ArrowRight: () => moveDay(shown, 1),
      ArrowUp: () => moveDay(shown, -7),
      ArrowDown: () => moveDay(shown, 7),
      Home: () => moveDay(shown, -weekday),
      End: () => moveDay(shown, 6 - weekday),
      PageUp: () => moveMonth(shown, event.shiftKey ? -12 : -1),
      PageDown: () => moveMonth(shown, event.shiftKey ? 12 : 1),
    }[event.key];
    if (!to) return;
    event.preventDefault();
    show(to(), true);
  });
  root.addEventListener("keydown", (event) => {
    if (event.key !== "Escape" || popup.hidden) return;
    event.stopPropagation();
    close();
  });

  const outside = (event) => {
    if (!root.isConnected || !root.contains(event.target)) close(false);
  };

  function open() {
    popup.hidden = false;
    button.setAttribute("aria-expanded", "true");
    show(day, true);
    // Keep it on the page if the button is close to the right edge.
    popup.style.left = "0";
    const over = popup.getBoundingClientRect().right - document.documentElement.clientWidth + 8;
    if (over > 0) popup.style.left = `${-over}px`;
    document.addEventListener("pointerdown", outside);
  }

  function close(focus = true) {
    if (popup.hidden) return;
    popup.hidden = true;
    button.setAttribute("aria-expanded", "false");
    document.removeEventListener("pointerdown", outside);
    if (focus) button.focus();
  }

  label();
  button.setAttribute("aria-expanded", "false");
  return root;
}
