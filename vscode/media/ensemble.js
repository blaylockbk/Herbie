// @ts-check
/* global state, isStamps, isEnsemble, el, panels, board, leader, newPanel, putOnPage, arrange, look, guide, remember, select, labeled, group */
/* global rivals, dropRival, startRival, validTime, sameField, model, runColor, isLight, pretty, short */
// The ensemble apps. In Ensemble Maps, the first panel has the mean, and the others have the spread and the members.
// In Ensemble Time Series, each member is a thin line, and the mean a thick one.
"use strict";

/** Members that are shown at first, beside the mean and the spread. */
const FIRST_MEMBERS = 4;

/** All members of the model, by their numbers; 0 is the control run. */
const allMembers = () => model().ensemble.members;

const memberName = (member) => (member === 0 ? "Control" : `Member ${member}`);

/** Only the models that have members, with the options that the user can choose for them. */
function ensemblesOf(models) {
  return models
    .filter((item) => item.ensemble)
    .map((item) => {
      const { options: fixed, products } = item.ensemble;
      const options = item.options
        .filter(({ name }) => name !== "member")
        .map((option) => ({
          ...option,
          joins: undefined,
          default: fixed[option.name] ?? option.single ?? option.default,
          values: option.name === "product" && products ? products : option.values,
        }));
      return { ...item, options };
    });
}

// --- Maps ---------------------------------------------------------------------

/** The bar with the members, which stays while the maps below it change. */
const memberBar = el("section", { className: "compare members" });

/** The panels have what is in `state.compare`. */
function useMembers() {
  const wish = state.compare;
  const all = allMembers();
  wish.members = (wish.members ?? all.slice(0, FIRST_MEMBERS)).filter((member) => all.includes(member));
  const wanted = [...(wish.spread ? ["spread"] : []), ...wish.members];
  for (const panel of rivals()) if (!wanted.includes(panel.member)) dropRival(panel);
  for (const member of wanted) {
    if (rivals().some((panel) => panel.member === member)) continue;
    const name = member === "spread" ? "Spread" : memberName(member);
    panels.push(Object.assign(newPanel(look), { rival: name, name, member }));
  }
  const place = (panel) => (panel.rival ? wanted.indexOf(panel.member) : -1);
  panels.sort((a, b) => place(a) - place(b));
}

/** The user has chosen other members. The maps that are there already stay. */
function membersChanged(change) {
  Object.assign(state.compare, change);
  remember();
  const before = new Set(rivals());
  useMembers();
  fillMemberBar();
  if (!board.grid.isConnected) return;
  for (const panel of rivals()) {
    if (before.has(panel)) board.grid.append(panel.cell); // In the new order.
    else putOnPage(panel);
  }
  arrange();
  const time = leader().view?.goal();
  if (time) for (const panel of rivals()) if (!before.has(panel)) startRival(panel, time);
}

function fillMemberBar() {
  const { members, spread } = state.compare;
  const all = allMembers();
  const buttons = el("div", { className: "chips numbers", role: "group", ariaLabel: "Members" });
  for (const member of all) {
    const on = members.includes(member);
    const name = member === 0 ? "Control" : String(member);
    const button = el("button", {
      title: `${on ? "Hide" : "Show"} ${member === 0 ? "the control run, which has no perturbation" : `member ${member}`}`,
      onclick: () => {
        membersChanged({ members: on ? members.filter((other) => other !== member) : all.filter((other) => other === member || members.includes(other)) });
        /** @type {any} */ (memberBar.querySelector(".numbers")?.children[all.indexOf(member)])?.focus();
      },
    }, name);
    button.setAttribute("aria-pressed", String(on));
    buttons.append(button);
  }
  const box = el("input", { type: "checkbox", checked: spread, onchange: () => membersChanged({ spread: box.checked }) });
  const some = (text, list, title) => el("button", { title, onclick: () => membersChanged({ members: list }) }, text);
  memberBar.replaceChildren(
    group(
      "Maps beside the mean",
      el("label", { className: "check", title: "The standard deviation of the members: how far they are apart" }, box, "Spread"),
      some(`First ${FIRST_MEMBERS}`, all.slice(0, FIRST_MEMBERS), "Show the first members"),
      some(`All ${all.length}`, [...all], "Show a small map of each member"),
      some("None", [], "Hide all members"),
      buttons,
    ),
  );
}

/** What showPreview needs to find the files of a member. The helper finds the field in them. */
function memberGuide(panel) {
  return {
    ...guide,
    isMissing: () => false, // One member can be there without the other.
    async load(time) {
      const { file, ...found } = await guide.load(time);
      const { field } = leader();
      const same = field && sameField(field.special ? found.specials : found.list, field);
      if (!same) throw new Error("This variable is not in the file for this time.");
      return { ...found, file: { ...file, member: panel.member }, field: field.special ? { ...same, limits: field.limits } : same, note: "" };
    },
  };
}

// --- Time series ----------------------------------------------------------------

/** Ways to show the members, by their name in `state.series.members`. */
const MEMBER_VIEWS = [
  ["Lines and range", "both"],
  ["Lines of the members", "lines"],
  ["Range of the members", "range"],
];

/** The value below which a part of the sorted values is. */
function quantile(sorted, part) {
  const at = part * (sorted.length - 1);
  const low = Math.floor(at);
  return sorted[low] + (at - low) * ((sorted[low + 1] ?? sorted[low]) - sorted[low]);
}

/** What the members say together about one time. From 350° and 10°, the mean direction is 0°. */
function membersSay(values, isDirection) {
  const there = values.filter((value) => value !== null).sort((a, b) => a - b);
  if (there.length < 2) return null;
  const average = (list) => list.reduce((sum, value) => sum + value, 0) / list.length;
  if (isDirection) {
    const angles = there.map((value) => (value * Math.PI) / 180);
    const mean = (Math.atan2(average(angles.map(Math.sin)), average(angles.map(Math.cos))) * 180) / Math.PI;
    return { count: there.length, mean: (mean + 360) % 360 };
  }
  const mean = average(there);
  return {
    ...{ count: there.length, mean, spread: Math.sqrt(average(there.map((value) => (value - mean) ** 2))) },
    ...{ least: there[0], most: there[there.length - 1] },
    ...{ low: quantile(there, 0.1), high: quantile(there, 0.9), lower: quantile(there, 0.25), upper: quantile(there, 0.75) },
  };
}

const meanColor = () => (isLight() ? "#e2192a" : "#ff5f66");
const memberColor = () => (isLight() ? "#8a9bb0" : "#7f90a8");
const controlColor = () => (isLight() ? "#1d6acb" : "#6aaeff");

/**
 * The lines of one plot: the members, the control run and the mean, which is on top of them.
 * @param {Map<string, any>} results
 * @param {{ members: number[] }} request
 */
function memberLines(results, request, field, point, isDirection) {
  const found = [...results.values()].filter((item) => item.fields?.[field]).sort((a, b) => a.step - b.step);
  const about = found.map((item) => item.fields[field]).find((item) => item.units) ?? null;
  const unit = look.units[about?.kind];
  const [factor, offset] = about?.choices?.[unit] ?? [1, 0];
  const times = found.map((item) => {
    const values = (item.fields[field].values[point] ?? []).map((value) => (value === null ? null : value * factor + offset));
    return {
      ...{ run: item.run, step: item.step, time: validTime(item.run, item.step).getTime() },
      ...{ values, all: membersSay(values, isDirection) },
    };
  });
  const view = state.series.members ?? "both";
  const lineOf = (member, i) => ({
    ...{ run: found[0]?.run, member, name: memberName(member) },
    ...{ color: member === 0 ? controlColor() : memberColor(), width: member === 0 ? 1.6 : 1, faint: member !== 0 },
    items: times.map(({ run, step, time, values, all }) => ({ run, step, time, member, all, value: values[i] ?? null })),
  });
  const members = request.members.map(lineOf);
  // The control run is above the others, or nobody could see it.
  const lines = view === "range" && !isDirection ? [] : [...members.filter(({ member }) => member !== 0), ...members.filter(({ member }) => member === 0)];
  if (times.some(({ all }) => all)) {
    lines.push({
      ...{ run: found[0].run, member: "mean", name: "Mean", color: meanColor(), width: 3 },
      items: times.map(({ run, step, time, all }) => ({ run, step, time, member: "mean", all, value: all?.mean ?? null })),
    });
  }
  const band = (low, high) => times.filter(({ all }) => all && all[low] !== undefined).map(({ time, all }) => ({ time, low: all[low], high: all[high] }));
  const bands = view === "lines" || isDirection ? [] : [band("low", "high"), band("lower", "upper")].filter((items) => items.length > 1);
  return { lines, bands, members, units: factor === 1 && offset === 0 ? (about?.units ?? "") : unit, about };
}

/** What the box beside a line says about all members. */
function togetherText(all, units, isMean) {
  if (!all) return [];
  const text = (value) => Number(value.toPrecision(3)).toLocaleString();
  const spread = all.spread === undefined ? "" : `spread ${text(all.spread)} ${pretty(units)}`;
  // The line of the mean says its value already.
  if (isMean) return [spread ? `S${spread.slice(1)}` : "", `${all.count} members${spread && ` from ${text(all.least)} to ${text(all.most)}`}`].filter(Boolean);
  if (!spread) return [`Mean ${text(all.mean)} ${pretty(units)} of ${all.count} members`];
  return [
    `Mean ${text(all.mean)}, ${spread}`,
    `${all.count} members from ${text(all.least)} to ${text(all.most)}`,
  ];
}

function memberLegend(request, run) {
  const view = state.series.members ?? "both";
  const item = (color, text, wide = false) => {
    const line = el("i", { className: wide ? "wide" : "" });
    line.style.background = color;
    return el("span", {}, line, text);
  };
  return el(
    "p",
    { className: "legend lines" },
    item(meanColor(), "Mean"),
    ...(view === "range"
      ? []
      : [
          ...(request.members[0] === 0 ? [item(controlColor(), "Control run")] : []),
          item(memberColor(), "Members"),
        ]),
    ...(view === "lines" ? [] : [item(isLight() ? "#1d6acb59" : "#6aaeff66", "Middle half of the members", true), item(isLight() ? "#1d6acb29" : "#6aaeff30", "10 to 90 %", true)]),
    el("span", {}, run ? `Run ${run} UTC` : ""),
  );
}

/** Choose how the members are shown. */
function memberView(changed) {
  const list = select(MEMBER_VIEWS, state.series.members ?? "both", (i) => {
    state.series.members = MEMBER_VIEWS[i][1];
    remember();
    changed();
  });
  return labeled("Members", list, "The range has the middle half of the members, and those from 10 to 90 %");
}
