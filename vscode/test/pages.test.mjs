// Opens every app in Chrome or Edge, to see that the pages work: npm run test:pages
//
// It uses the real pages with their content security policy. The answers of Herbie are made up
// and as small as possible, so it needs no network. test/suite.ts tests the real ones.
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { extname, join } from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import esbuild from "esbuild";
import { chromium } from "playwright-core";
import { copyLogos } from "../logos.mjs";

const root = fileURLToPath(new URL("..", import.meta.url));
const ORIGIN = "https://herbie.test";
const RUN = "2026-12-20 00:00";
const BEFORE = "2026-12-19 18:00";

// --- Made-up answers of Herbie ---------------------------------------------

const field = {
  ...{ column: "grib_message", variable: "TMP", level: "2 m above ground", name: "Temperature", units: "K" },
  ...{ time: "6 hour fcst", extra: "", value: 1, sub: 1, size: 1000 },
};
const model = (name, ensemble = null) => ({
  ...{ name, description: name, about: [name], options: [], websites: {}, ensemble },
  ...{ origin: name === "GEFS" ? "NOAA" : "", originName: name === "GEFS" ? "National Oceanic" : "", types: [] },
  ...{ rowsPerDay: 4, runsPerDay: 4, firstRun: null, lastRun: null, replacedBy: "" },
});
const MODELS = [model("GFS"), model("GEFS", { members: [0, 1, 2], options: {}, products: null, together: false })];
MODELS[1].options = [{ name: "product", default: "a", values: ["a", "b"], descriptions: { a: "First", b: "Second" }, help: "" }];

/** A map of 36 × 19 cells that get warmer to the east. */
function values() {
  const [columns, rows, places] = [36, 19, 129];
  const codes = Uint16Array.from({ length: columns * rows }, (_, i) => ((i % columns) * 65534) / (columns - 1));
  const sphere = new Float32Array(places * places * 3);
  for (let i = 0; i < places * places; i++) {
    const lon = ((i % places) / (places - 1)) * 2 * Math.PI - Math.PI;
    const lat = (Math.floor(i / places) / (places - 1)) * Math.PI - Math.PI / 2;
    sphere.set([Math.cos(lat) * Math.cos(lon), Math.cos(lat) * Math.sin(lon), Math.sin(lat)], i * 3);
  }
  return {
    ...{ key: "world", box: [-180, 180, -90, 90], regridded: false, rows, columns, low: 0, scale: 30 / 65534 },
    ...{ values: Buffer.from(codes.buffer).toString("base64"), sphere: Buffer.from(sphere.buffer).toString("base64") },
    ...{ units: "°C", choices: { "°C": [1, 0] }, kind: "temperature", cmap: "test", suggested: ["test"], vmin: 0, vmax: 30 },
    ...{ hideBelow: null, least: {}, showsLand: false, title: "GFS  Temperature\nTest" },
  };
}

const colors = Buffer.from(Array.from({ length: 256 }, (_, i) => [i, 60, 255 - i]).flat()).toString("base64");
/** A specialized plot, with a threshold. */
const plot = {
  ...{ special: "hot", variable: "Hot places", level: "", time: "6 hour fcst", extra: "", units: "", size: 1000 },
  ...{ group: "Test", about: "Where it is hot.", limits: { wind: 25 } },
};
const variables = { fields: [field], winds: [], specials: [plot] };
/** A wind of 5 m/s from the west. */
const WIND = Buffer.from(new Int16Array(36 * 19).fill(50).buffer).toString("base64");
const CALM = Buffer.from(new Int16Array(36 * 19).buffer).toString("base64");
const ANSWERS = {
  barbs: { u: WIND, v: CALM, rows: 19, columns: 36, box: [-180, 180, -90, 90], of: "" },
  grid: { stopped: false },
  inventory: variables,
  windLevel: { level: "" },
  values: values(),
  base: { coast: [], borders: [], states: [] },
  contours: { label: "", color: "#000", dashed: false, width: 1, lines: [], of: "2026-01-02 18:00 UTC F000" },
  colorMaps: { kinds: { Test: { test: colors } }, paints: {} },
  begin: { ...variables, run: RUN, step: 0, steps: [0, 6], times: ["00:00"] },
  plan: { files: 2, runs: [RUN], steps: [[RUN, [0, 6]]] },
  dataPlan: {
    ...{ files: 2, fields: ["TMP 2 m above ground"], size: 2000, left: 0, name: "GFS_map.grib2" },
    separate: { words: [["download"]], python: "separate", command: "herbie download" },
    joined: { words: null, python: "joined", command: "" },
  },
  heat: { stopped: false },
  sectionPlan: {
    ...{ barbs: false, fields: 1, levels: 1, size: 1000, shade: "t", lines: "" },
    choices: [{ key: "t", variable: "Temperature", about: "", group: "Test", lines: true }],
  },
  fires: {
    ...{ years: [2026], least: 100 },
    fires: [{ name: "Test", state: "UT", acres: 500, began: "2026-12-01", ended: null, contained: 10, lat: 40, lon: -111 }],
  },
  storm: { points: [{ time: "2026-09-02 00:00", lat: 20, lon: -60, wind: 70, category: 1, strength: "Category 1", color: "#ffffcc" }] },
  stormYears: { years: [2026], stored: [2026] },
  storms: {
    storms: [
      {
        ...{ id: "1", atcf: "AL012026", code: "01l", name: "Test", basin: "North Atlantic", category: 1, strength: "Category 1" },
        ...{ color: "#ffffcc", first: "2026-09-01", last: "2026-09-05", lon: -60, pressure: 980, wind: 70, provisional: false },
      },
    ],
  },
  bulkFields: {
    ...{ run: RUN, step: 0, size: 1000 },
    fields: [{ variable: "TMP", level: "2 m above ground", name: "Temperature", search: ":TMP:2 m", messages: { 1: 1000 } }],
  },
  bulkPlan: { files: 1, runs: 1, steps: [0], times: ["00:00"], chosen: [0], words: ["download"], python: "", command: "" },
};
/** One white pixel instead of a figure. */
const PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGP4DwABAQEAG7buVgAAAABJRU5ErkJggg==";
ANSWERS.figure = { image: PIXEL, title: "GFS  Temperature\nTest", frame: [0.1, 0.9, 0.1, 0.9], box: [-180, 180, -90, 90], whole: false };
ANSWERS.moment = { ...values(), field: variables.fields?.[0] ?? {}, wind: null, winds: [], place: null, way: null };
ANSWERS.section = {
  ...{ image: "", title: "Test", units: "K", kind: "", cmap: "test", choices: [], suggested: [], frame: [0.1, 0.9, 0.1, 0.9] },
  ...{ lat: [40, 41, 42], lon: [-110, -109, -108], distance: [0, 50, 100], pressures: [900, 800], values: [[1, 2], [3, 4]] },
  steady: { limits: [0, 1], bottom: 1000, crop: [0, 0, 1, 1] },
};
/** What a table shows: a value, or why there is none. */
const read = (value, note = "") => ({
  ...{ values: [value], units: "K", kind: "", choices: {}, cmap: "test", limits: [0, 10], centered: false, hideBelow: null, least: {} },
  ...{ file: { run: RUN, step: 0 }, note },
});
const EVENTS = {
  heat: [
    ...[0, 1, 2, 3].map((cell) => ({ cell })),
    { cell: 0, fields: [read(0)] },
    { cell: 1, fields: [read(10, "Another hour.")] },
    { cell: 2, fields: [{ error: "This file is not available (yet).", again: true }] },
    { cell: 3, fields: [{ error: "It has no such variable.", again: false }] },
  ],
  grid: [
    { provider: "any", providers: ["aws"], runs: [RUN, BEFORE], steps: [0, 6], stepsUnknown: false, thinned: false },
    { run: RUN, cells: { 0: "available", 6: "available" }, where: {}, local: [] },
    { run: BEFORE, cells: { 0: "available", 6: "available" }, where: {}, local: [] },
  ],
};

// --- The pages -------------------------------------------------------------

/** What the extension uses for its pages, without VS Code. */
async function load() {
  const { outputFiles } = await esbuild.build({
    stdin: {
      contents: 'export { APPS } from "./apps"; export * from "./page"; export { METHODS } from "./protocol";',
      resolveDir: join(root, "src"),
    },
    ...{ bundle: true, write: false, format: "esm", platform: "node" },
    plugins: [
      {
        name: "vscode",
        setup(build) {
          build.onResolve({ filter: /^vscode$/ }, () => ({ path: "vscode", namespace: "fake" }));
          build.onLoad({ filter: /.*/, namespace: "fake" }, () => ({
            contents: 'export const Uri = { joinPath: (...parts) => parts.join("/") };',
          }));
        },
      },
    ],
  });
  return import(`data:text/javascript;base64,${Buffer.from(outputFiles[0].contents).toString("base64")}`);
}
const { APPS, METHODS, appPage, indexPage, sidebarPage } = await load();

let browser;
before(async () => {
  copyLogos(); // A new checkout does not have them yet.
  for (const channel of ["chrome", "msedge"]) browser ??= await chromium.launch({ channel }).catch(() => undefined);
  assert(browser, "These tests need Chrome or Edge.");
});
after(() => browser?.close());

/** Open the page of an app, or the side bar, at a time. What goes wrong in it is added to `problems`. */
async function open(app, now = "", other = sidebarPage, changed = {}) {
  const page = await browser.newPage();
  if (now) await page.clock.setFixedTime(now);
  page.setDefaultTimeout(10_000);
  page.setDefaultNavigationTimeout(30_000); // The first page of a slow computer.
  const problems = [];
  const sent = [];
  page.on("pageerror", (error) => problems.push(String(error.stack)));
  page.on("console", (message) => message.type() === "error" && problems.push(message.text()));

  const webview = { cspSource: ORIGIN, asWebviewUri: (uri) => uri };
  const html = app ? appPage(webview, `${ORIGIN}/media`, app) : other(webview, `${ORIGIN}/media`);
  const types = { ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" };
  await page.route("**/*", (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/") return route.fulfill({ contentType: "text/html", body: html });
    const file = join(root, pathname);
    const edit = changed.scripts?.[pathname];
    if (edit) return route.fulfill({ contentType: types[".js"], body: edit(readFileSync(file, "utf8")) });
    if (existsSync(file)) return route.fulfill({ contentType: types[extname(file)], body: readFileSync(file) });
    problems.push(`${pathname} is missing`);
    return route.abort();
  });

  const post = (...messages) => page.evaluate((all) => all.forEach((one) => window.postMessage(one, "*")), messages).catch(() => {});
  await page.exposeFunction("toExtension", (message) => {
    const { type, id, method } = message;
    const error = type === "ask" && changed.errors?.[method]?.(message.params);
    if (error) return post({ type: "answer", id, error });
    sent.push(message);
    if (type === "ask") {
      if (!METHODS.has(method)) problems.push(`"${method}" is not in METHODS`);
      if (!ANSWERS[method]) problems.push(`There is no answer for "${method}" in this file`);
      const events = (changed.events?.[method] ?? EVENTS[method] ?? []).map((event) => ({ type: "event", id, event }));
      return post(...events, { type: "answer", id, result: changed.answers?.[method] ?? ANSWERS[method] });
    }
    if (type !== "ready") return;
    if (!app) return post({ type: "apps", apps: APPS, pinned: [] }, { type: "about", herbie: "1", extension: "2", saveDir: "/data" }, { type: "started" });
    return post({
      ...{ type: "models", models: changed.models ?? MODELS, apps: APPS, own: {}, units: {} },
      ...{ start: { shared: { model: "GFS", points: [{ name: "Test", lat: 40, lon: -111 }] } }, places: [], pinned: [] },
    });
  });
  await page.addInitScript(() => {
    Object.assign(window, { acquireVsCodeApi: () => ({ postMessage: (message) => window.toExtension(message) }) });
  });
  await page.goto(ORIGIN);
  return { page, problems, post, sent };
}

// --- Tests -----------------------------------------------------------------

/** Something that each app shows when it is ready. */
const READY = {
  ...{ explore: "td.available", compare: "td.available", ensemble: "td.available" },
  ...{ plume: "text=Draw Time Series", series: "text=Draw Time Series", sounding: "text=Draw Skew-T" },
  ...{ section: "text=Draw Cross-Section", heat: ".heat td.waiting", fires: ".fires tbody tr", storms: ".storms tbody tr", bulk: ".bulk-list input" },
};

for (const app of APPS) {
  test(`${app.title} opens`, async () => {
    const { page, problems } = await open(app);
    await page.locator(READY[app.id]).first().waitFor().catch((error) => problems.push(error.message));
    assert.deepEqual(problems, []);
    await page.close();
  });
}

test("the side bar lists the apps and marks the open one", async () => {
  const { page, problems, post, sent } = await open();
  await page.locator(".app").nth(APPS.length - 1).waitFor();
  await post({ type: "tabs", open: ["series"], active: "series" });
  await page.locator("[aria-current=page]", { hasText: "Time Series" }).first().waitFor();
  const preview = page.locator("#preview");
  assert.match(await preview.innerText(), /in preview.*Bugs are expected.*welcome/);
  await preview.getByRole("button", { name: "Close" }).click();
  assert.equal(await preview.count(), 0);
  assert(sent.some(({ type }) => type === "closePreview"), "It stays closed.");
  assert.match(await page.locator("footer").innerText(), /Downloads: \/data\s+Herbie 1 · Extension 2\s+GitHub/);
  assert.deepEqual(problems, []);
  await page.close();
});

test("the note about the preview does not come back", async () => {
  const { page, problems } = await open(undefined, "", (webview, media) => sidebarPage(webview, media, false));
  await page.locator(".app").first().waitFor();
  assert.equal(await page.locator("#preview").count(), 0);
  assert.deepEqual(problems, []);
  await page.close();
});

test("a click in the grid draws a map", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"));
  await page.locator("td.available").first().click();
  await page.waitForFunction(() => {
    const map = /** @type {any} */ (document.querySelector("canvas[role=img]"));
    if (!map?.width) return false;
    // Lines and the background are gray, so colors can only come from the values.
    const { data } = map.getContext("2d").getImageData(0, 0, map.width, map.height);
    let colored = 0;
    for (let i = 0; i < data.length; i += 4) if (Math.abs(data[i] - data[i + 1]) + Math.abs(data[i + 1] - data[i + 2]) > 40) colored++;
    return colored > data.length / 4 / 10;
  }).catch((error) => problems.push(error.message));
  assert.deepEqual(problems, []);
  await page.close();
});

test("the list of models can show one type, or those of one maker", async () => {
  const made = (name, types, origin = "NOAA") => ({ ...MODELS[0], name, description: name, types, origin, originName: origin });
  const models = [
    ...[made("GFS", ["Global"]), made("RTMA", ["Regional", "Analysis"]), made("GraphCastGFS", ["Global", "AI"])],
    ...[made("HRRR", ["Regional"]), made("HRRRCast", ["Regional", "AI"]), made("ICON", ["Global", "Regional"], "DWD")],
    made("NAEFS", ["Global"], "NOAA + ECCC"),
  ];
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"), "", sidebarPage, { models });
  const names = () => page.locator(".models .model strong").allInnerTexts();
  const type = (name) => page.locator(".model-filters button", { hasText: name }).click();
  const maker = page.getByLabel("Who makes the models");
  await page.locator(".models .model").first().waitFor();
  assert.deepEqual(await names(), ["GFS", "GraphCastGFS", "HRRR", "HRRRCast", "ICON", "NAEFS", "RTMA"], "From A to Z.");
  await type("AI");
  assert.deepEqual(await names(), ["GraphCastGFS", "HRRRCast"]);
  await type("Regional");
  assert.deepEqual(await names(), ["HRRRCast"], "AI models among the regional ones.");
  await type("Analysis");
  assert.deepEqual(await names(), ["HRRRCast", "RTMA"], "Regional ones of both kinds.");
  await type("Analysis");
  await type("AI");
  assert.deepEqual(await names(), ["HRRR", "HRRRCast", "ICON", "RTMA"]);
  assert.equal(await page.getByRole("button", { name: "Observations" }).count(), 0, "None of these models has them.");
  await maker.selectOption("DWD");
  assert.deepEqual(await names(), ["ICON"]);
  assert.match(await maker.innerText(), /DWD \(1\)\s+Made by ECCC \(0\)\s+Made by NOAA \(3\)/);
  await type("AI");
  await page.getByText("No model fits.").waitFor();
  await type("AI");
  await type("Regional");
  await maker.selectOption("ECCC");
  assert.deepEqual(await names(), ["NAEFS"], "It is made by both.");
  assert.deepEqual(problems, []);
  await page.close();
});

test("the files are on top of the page until they are closed", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"));
  const files = page.getByRole("dialog", { name: "Model and files" });
  await page.locator("td.available").first().click();
  assert(await files.isVisible(), "It stays open, as more clicks choose more files.");
  assert(await page.locator(".detail").evaluate((part) => /** @type {any} */ (part).inert));
  await page.keyboard.press("Escape");
  assert(!(await files.isVisible()));
  assert(!(await page.locator(".detail").evaluate((part) => /** @type {any} */ (part).inert)));
  await page.locator(".fold").click();
  assert(await files.isVisible());
  await page.locator(".files-shade").click({ position: { x: 3, y: 3 } });
  assert(!(await files.isVisible()));
  // All of the field opens and closes them, also the text about the file.
  const field = page.getByRole("button", { name: `Run ${RUN} UTC` });
  await field.getByText("Choose Data").waitFor();
  await page.locator(".used-text").click();
  assert(await files.isVisible());
  await field.getByText("Done").click();
  assert(!(await files.isVisible()));
  assert.deepEqual(problems, []);
  await page.close();
});

test("the icon in the banner looks like the files in the grid", async () => {
  /** The shapes at first, and after each click on the same box. */
  const shapes = async (id) => {
    const { page, problems } = await open(APPS.find((app) => app.id === id));
    const icon = page.locator(".grid-icon");
    const shape = () => icon.getAttribute("data-shape");
    if (id === "series") {
      await page.locator(".used-text", { hasText: "Run" }).waitFor();
      await page.locator(".fold").click();
    }
    const box = page.locator(`td.available[data-run="${RUN}"]`).first();
    await box.waitFor();
    const all = [await shape()];
    for (let i = 0; i < 4; i++) {
      await box.click();
      await page.waitForTimeout(400);
      all.push(await shape());
    }
    assert.deepEqual(problems, []);
    await page.close();
    return all;
  };
  const [explore, series] = await Promise.all([shapes("explore"), shapes("series")]);
  assert.deepEqual(explore, ["none", "one", "run", "valid", "lead"]);
  assert.deepEqual([series[0], series[1]], ["run", "run"]);
});

test("the boxes that are valid closest to now have an outline", async () => {
  const outlined = async (now) => {
    const { page, problems } = await open(APPS.find(({ id }) => id === "explore"), now);
    await page.locator(".files .status", { hasText: "available" }).waitFor();
    if (now.includes("T04")) await page.getByText("Closest to now: 06:00 UTC; 2 hours from now").waitFor();
    const boxes = await page.locator("td.valid-now").evaluateAll((all) => all.map(({ dataset }) => `${dataset.run} ${dataset.step}`));
    assert.deepEqual(problems, []);
    await page.close();
    return boxes;
  };
  const [midnight, morning] = [[`${RUN} 0`, `${BEFORE} 6`], [`${RUN} 6`]];
  // At 3:00, both are as far away, and midnight has happened.
  const [early, halfway, later, old] = await Promise.all(["01:00", "03:00", "04:00", "23:00"].map((time) => outlined(`2026-12-20T${time}Z`)));
  assert.deepEqual([early, halfway, later, old], [midnight, midnight, morning, []]);
});

test("a model with one lead time has the hours of a day side by side", async () => {
  const runs = ["2026-12-20 01:10", "2026-12-20 01:00", "2026-12-20 00:10", "2026-12-20 00:00", "2026-12-19 23:10"];
  const events = {
    grid: [
      { ...{ provider: "any", providers: ["aws"], runs, steps: [0] }, ...{ stepsUnknown: false, thinned: false } },
      ...runs.map((run) => ({ run, cells: { 0: "available" }, where: {}, local: [] })),
    ],
  };
  // Its only variable is none of the common ones, and still is on the map at once.
  const answers = { inventory: { fields: [{ ...field, variable: "RADAR", level: "500 m", name: "Radar" }], winds: [], specials: [] } };
  const explore = APPS.find(({ id }) => id === "explore");
  const { page, problems } = await open(explore, "2026-12-20T01:12Z", sidebarPage, { events, answers });
  await page.locator("td.available").first().waitFor();
  const rows = await page.locator(".scroller tr").evaluateAll((all) => all.map((/** @type {any} */ row) => [...row.cells].map((cell) => cell.innerText || cell.dataset.run?.slice(11) || "")));
  assert.deepEqual(rows, [
    ["Day \\ Hour (UTC)", "00", "01", "23"],
    ["2026-12-20 :00", "00:00", "01:00", ""],
    ["2026-12-20 :10", "00:10", "01:10", ""],
    ["2026-12-19 :10", "", "", "23:10"],
  ]);
  await page.getByRole("button", { name: "Use the file closest to now" }).click();
  assert.match(await page.locator(".used-text").innerText(), /2026-12-20 01:10/);
  await page.locator("canvas[role=img]").waitFor();
  assert.deepEqual(problems, []);
  await page.close();
});

test("the panel of the banner has the models, their options and the files", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"));
  const models = page.locator(".models .model");
  const all = await models.count();
  assert.deepEqual(await page.locator(".models .badge").allInnerTexts(), ["NOAA"]);
  await page.locator(".models input").fill("national oceanic");
  assert.equal(await models.count(), 1, "Who makes a model can be searched for.");
  await page.locator(".models input").fill("gefs");
  await page.keyboard.press("Enter");
  // The search is over, and the panel is still open for the product and the files.
  assert.equal(await models.count(), all);
  assert.match(await page.locator(".model-text").innerText(), /^GEFS/);
  await page.locator("td.available").first().waitFor();
  const chip = page.locator(".option .kinds label").last();
  await chip.click();
  const chosen = await chip.innerText();
  assert((await page.locator(".chosen-option").allInnerTexts()).includes(chosen));
  assert(sent.some(({ method, params }) => method === "grid" && Object.values(params.options).map(String).includes(chosen)));
  assert.deepEqual(problems, []);
  await page.close();
});

test("a model that runs less often has more days in the grid", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"));
  await page.locator("td.available").first().waitFor();
  const days = () => sent.filter(({ method }) => method === "grid").at(-1).params.days;
  assert.equal(days(), 3); // Runs every six hours.
  await page.getByLabel("Time shown").selectOption("1 day");
  await page.locator(".models .model", { hasText: "GEFS" }).click();
  await page.waitForTimeout(200);
  assert.equal(days(), 1, "The choice of the user stays.");
  assert.deepEqual(problems, []);
  await page.close();
});

test("the grid can show some hours, until now or until an hour of the date", async () => {
  // One app with its own grid, and one that finds its files itself.
  for (const id of ["explore", "series"]) {
    const models = [{ ...model("GFS"), rowsPerDay: 24, runsPerDay: 720 }, model("GEFS")];
    const { page, problems, sent } = await open(APPS.find((app) => app.id === id), "2026-12-20T15:12Z", sidebarPage, { models });
    if (!(await page.locator(".files").isVisible())) await page.locator(".fold").click();
    await page.locator("td.available").first().waitFor();
    /** Wait until the grid is asked for these hours. */
    const asked = async (hours, end) => {
      const last = () => sent.filter(({ method }) => method === "grid").at(-1).params;
      for (let i = 0; i < 50 && (last().hours !== hours || last().end !== end); i++) await page.waitForTimeout(50);
      assert.deepEqual([last().hours, last().end], [hours, end], id);
    };
    const until = page.getByLabel("Until (UTC)");
    assert(!(await until.isVisible()), "Whole days end by themselves.");
    await page.getByLabel("Time shown").selectOption("12 hours");
    await asked(12, "");
    const names = await until.locator("option").allInnerTexts();
    assert.deepEqual([names[0], names[1], names.length], ["Now", "15:00", 16]);
    await until.selectOption("06:00");
    await asked(12, "2026-12-20 06:00");
    await page.locator(".files").getByRole("button", { name: "The day before" }).click();
    await asked(12, "2026-12-19 06:00");
    assert.equal(await until.locator("option").first().innerText(), "End of day");
    if (id === "explore") {
      await page.locator(".models .model", { hasText: "GEFS" }).click();
      await asked(12, "2026-12-19 06:00");
      const spans = await page.getByLabel("Time shown").locator("optgroup").first().locator("option").allInnerTexts();
      assert.deepEqual(spans, ["6 hours", "12 hours", "24 hours", "36 hours", "48 hours"], "It runs every six hours.");
      await page.getByLabel("Time shown").selectOption("1 day");
      await asked(undefined, undefined);
      assert(!(await until.isVisible()));
    }
    assert.deepEqual(problems, []);
    await page.close();
  }
});

test("Enter in the menu of variables closes it", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"));
  await page.locator("td.available").first().click();
  await page.keyboard.press("Escape");
  await page.locator(".shown .model-button").click();
  await page.keyboard.press("Enter");
  await page.waitForTimeout(200);
  assert.equal(await page.locator(".shown .model-menu").isVisible(), false);
  assert.deepEqual(problems, []);
  await page.close();
});

test("a click in the grid does not scroll the page", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"));
  await page.setViewportSize({ width: 900, height: 420 });
  const place = () => page.evaluate(() => window.scrollY);
  const boxes = page.locator("td.available");
  await boxes.first().click();
  await page.locator("canvas[role=img]").waitFor();
  assert.equal(await place(), 0);
  await page.evaluate(() => window.scrollTo(0, 60));
  assert.equal(await place(), 60);
  // Another box, and the same one again for its whole run.
  for (let i = 0; i < 2; i++) {
    await boxes.nth(1).evaluate((box) => box.click());
    await page.waitForTimeout(300);
    assert.equal(await place(), 60);
  }
  assert.deepEqual(problems, []);
  await page.close();
});

test("buttons say which files are selected, and choose others", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"));
  const button = (name) => page.locator(".stages").getByRole("radio", { name });
  assert(await button("Same run").isDisabled());
  const box = page.locator("td.available").first();
  await box.click();
  await page.locator("canvas[role=img]").waitFor({ state: "attached" });
  assert(await button("Single file").isChecked());
  await box.click();
  assert(await button("Same run").isChecked());
  assert.match(await page.locator(".files-told .hint strong").textContent(), /^every lead time of run /);
  await button("Same lead time").check();
  assert.match(await page.locator(".files-told .hint strong").textContent(), /of every run/);
  assert.deepEqual(problems, []);
  await page.close();
});

test("one menu has the variables and the specialized plots", async () => {
  const { page, problems, post, sent } = await open(APPS.find(({ id }) => id === "explore"));
  await page.locator("td.available").first().click();
  await page.getByRole("button", { name: "Done" }).click();
  const button = page.locator(".shown .model-button");
  const rows = page.locator(".shown .model-list li");
  await button.filter({ hasText: "Temperature, 2 m above ground" }).click();
  assert.equal(await rows.count(), 2);
  await page.getByRole("radio", { name: "Specialized Plots (1)" }).check();
  assert.equal(await rows.count(), 1);
  // The menu of a right click is made by VS Code, which sends this back.
  const { webviewSection, app, key, at } = JSON.parse((await rows.first().getAttribute("data-vscode-context")) ?? "{}");
  assert.deepEqual([webviewSection, app], ["field", "explore"]);
  await post({ type: "fieldOf", key, at, then: "download" });
  // One click shows it, and a new threshold too.
  const drawn = () => sent.filter(({ method, params }) => method === "values" && params.field.special === "hot").map(({ params }) => params.field.limits.wind);
  const until = async (count) => {
    for (let i = 0; i < 100 && drawn().length < count; i++) await page.waitForTimeout(50);
  };
  await rows.first().locator(".model").click();
  assert(!(await rows.first().isVisible()));
  await button.filter({ hasText: "Hot places" }).waitFor();
  await until(1);
  const limit = page.getByLabel("Wind at least");
  await limit.fill("40");
  await limit.press("Tab");
  await until(2);
  assert.deepEqual(drawn(), [25, 40]);
  assert.deepEqual(sent.filter(({ type }) => type === "download").map((message) => message.field.special), ["hot"]);
  assert.deepEqual(problems, []);
  await page.close();
});

test("the menu of a box in the grid knows its file", async () => {
  const { page, problems, post, sent } = await open(APPS.find(({ id }) => id === "explore"));
  const box = page.locator("td.available").nth(1);
  await box.hover();
  const { webviewSection, canDownload, app, run, step } = JSON.parse((await box.getAttribute("data-vscode-context")) ?? "{}");
  assert.deepEqual([webviewSection, canDownload, app, run, step], ["file", true, "explore", RUN, 6]);
  await post({ type: "fileOf", run, step, then: "openIndex" }, { type: "fileOf", run, step, then: "download" });
  await page.waitForTimeout(300);
  const files = sent.filter(({ type }) => ["openIndex", "download"].includes(type));
  assert.deepEqual(files.map(({ type, file }) => [type, file.model, file.run, file.step]), [["openIndex", "GFS", RUN, 6], ["download", "GFS", RUN, 6]]);
  assert.deepEqual(problems, []);
  await page.close();
});

/** A run of 12 files, and wind barbs on their maps. */
const LONG = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11];
const LONG_GRID = [
  { provider: "any", providers: ["aws"], runs: [RUN], steps: LONG, stepsUnknown: false, thinned: false },
  { run: RUN, cells: Object.fromEntries(LONG.map((step) => [step, "available"])), where: {}, local: [] },
];

test("a movie that does not fit into the memory is loaded only once", async () => {
  const level = "10 m above ground";
  const [u, v] = ["UGRD", "VGRD"].map((variable) => ({ ...field, variable, level, name: variable, units: "m s-1" }));
  const inventory = { fields: [field, u, v], winds: [{ level, u, v }], specials: [] };
  const explore = APPS.find(({ id }) => id === "explore");
  // There is space for about three maps.
  const scripts = { "/media/preview.js": (text) => text.replace("MOST_BYTES = 400e6", "MOST_BYTES = 5000") };
  const { page, problems, post, sent } = await open(explore, "", sidebarPage, { events: { grid: LONG_GRID }, answers: { inventory }, scripts });
  await page.evaluate((chosen) => void (look.barbs = chosen), level);
  await page.locator("td.available").first().click();
  await page.locator("canvas[role=img]").first().waitFor();
  await page.locator("td.available").first().click(); // The whole run.
  await page.getByRole("button", { name: "Done" }).click();
  await page.waitForFunction((count) => document.querySelectorAll(".frames button").length === count, LONG.length);
  await page.waitForFunction(() => !document.querySelector(".frames .waiting, .frames .loading"));
  const asked = () => ["values", "barbs"].map((name) => sent.filter(({ method }) => method === name).length);
  const before = asked();
  const back = () => page.evaluate(() => [...frames.values()].filter((entry) => entry.back).length);
  assert((await back()) >= LONG.length - 5, "Most maps are not in the memory.");
  // Go through the whole movie twice.
  for (let i = 0; i < 2 * LONG.length; i++) {
    const step = LONG[(i + 1) % LONG.length];
    await page.locator(".frames button").nth(step).click();
    await page.waitForFunction((at) => document.querySelector(".frames .now")?.getAttribute("data-at") === String(at), step);
    assert.equal(await page.locator(".frames .waiting").count(), 0, "A map was lost.");
  }
  assert.deepEqual(asked(), before, "A map was loaded again.");
  assert((await back()) >= LONG.length - 5);
  // A lower limit, in which only some of the maps fit.
  assert.match(await page.locator(".space:not(.hidden-files)").innerText(), /0\.0 of 2\.5 GB/);
  await post({ type: "movieMemory", bytes: 25_000 });
  await page.getByText("Only about 4 of 12 fit").waitFor();
  await page.locator(".space:not(.hidden-files)").click();
  assert(sent.some(({ type }) => type === "movieMemory"));
  assert.deepEqual(problems, []);
  await page.close();
});

test("a file can be hidden in a movie", async () => {
  const { page, problems, post, sent } = await open(APPS.find(({ id }) => id === "explore"), "", sidebarPage, { events: { grid: LONG_GRID } });
  await page.locator("td.available").first().click();
  await page.locator("canvas[role=img]").first().waitFor();
  await page.locator("td.available").first().click(); // The whole run.
  await page.getByRole("button", { name: "Done" }).click();
  const boxes = page.locator(".frames button");
  await boxes.nth(LONG.length - 1).waitFor();
  const menu = async (i) => JSON.parse((await boxes.nth(i).getAttribute("data-vscode-context")) ?? "{}");
  const { webviewSection, run, step } = await menu(1);
  assert.deepEqual([webviewSection, run, step], ["frame", RUN, 1]);
  assert.equal((await menu(0)).someHidden, false);
  await post({ type: "hideFrame", frame: { run, step }, hide: true });
  await page.locator(".frames .hidden svg").waitFor();
  assert.equal((await menu(1)).webviewSection, "hiddenFrame");
  assert.equal((await menu(0)).someHidden, true, "the menu of every box can show all again");
  await page.getByText("1 hidden").waitFor();
  // The arrow keys and the movie pass over it, and a saved movie does not have it.
  await boxes.first().click();
  await page.mouse.move(0, 0); // A pointer that rests on a box chooses it.
  await boxes.first().press("ArrowRight");
  await page.waitForFunction(() => document.querySelector(".frames .now")?.getAttribute("data-at") === "2");
  assert.equal(await page.evaluate(() => [...codeOf].find(([name]) => name.startsWith("panel"))[1].frames().length), LONG.length - 1);
  await page.evaluate(() => {
    const seen = Object.assign(window, { seen: new Set() }).seen;
    new MutationObserver(() => seen.add(document.querySelector(".frames .now")?.getAttribute("data-at"))).observe(document.body, { subtree: true, attributes: true });
  });
  await boxes.first().click();
  await page.locator(".player .play").click();
  await page.waitForFunction(() => window.seen.has("4"));
  await page.locator(".player .play").click();
  assert.equal(await page.evaluate(() => window.seen.has("1")), false);
  // The keyboard can do it too, and a button shows all of them again.
  await boxes.nth(3).focus();
  await page.keyboard.press("h");
  await page.getByText("2 hidden").click();
  assert.equal(await page.locator(".frames .hidden").count(), 0);
  // So does the menu of any box.
  await post({ type: "hideFrame", frame: { run, step }, hide: true });
  await page.getByText("1 hidden").waitFor();
  await post({ type: "hideFrame", frame: null, hide: false });
  await page.locator(".frames .hidden").waitFor({ state: "detached" });
  assert.equal((await menu(0)).someHidden, false);
  assert.deepEqual(problems, []);
  await page.close();
});

test("products that fit together are used together", async () => {
  const words = { a: "Pressure levels", b: "Surface", c: "Another grid" };
  const product = { name: "product", default: "a+b", single: "b", joins: [["a", "b"]], values: ["a", "b", "c"], descriptions: words, help: "" };
  const joinedModels = [{ ...MODELS[0], options: [product] }];
  const inventory = { ...variables, fields: [{ ...field, product: "b" }] };
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"), "", sidebarPage, { events: {}, answers: { inventory }, models: joinedModels });
  const chip = (name) => page.getByRole("checkbox", { name, exact: true });
  const used = async () => Promise.all(["a", "b", "c"].map((name) => chip(name).isChecked()));
  if (!(await page.locator(".files").isVisible())) await page.locator(".fold").click();
  // Both are used at first, and each request says so.
  assert.deepEqual(await used(), [true, true, false]);
  assert.equal(await page.locator(".model-text .chosen-option").count(), 1, "both share a badge");
  assert.equal(await page.locator(".model-text .chosen-option svg").count(), 1);
  assert.equal(sent.filter(({ method }) => method === "grid").at(-1).params.options.product, "a+b");
  await chip("a").click();
  assert.deepEqual(await used(), [false, true, false]);
  await chip("b").click(); // One is always used.
  assert.deepEqual(await used(), [false, true, false]);
  await chip("c").click(); // It has another grid, so it is alone.
  assert.deepEqual(await used(), [false, false, true]);
  await chip("a").click();
  await chip("b").click();
  assert.deepEqual(await used(), [true, true, false]);
  await page.locator("td.available").first().click();
  await page.locator("canvas[role=img]").waitFor();
  assert.equal(sent.filter(({ method }) => method === "values").at(-1).params.field.product, "b");
  assert.deepEqual(problems, []);
  await page.close();
});

test("the table of an index can be searched and sorted", async () => {
  const { page, problems, post, sent } = await open(null, "", indexPage);
  const row = (value, variable, size) => ({ ...field, value, variable, size, start: value * 1000 });
  const index = { title: "GFS", name: "a.idx", place: "https://herbie.test/a.idx", made: false, rows: [row(1, "TMP", 10), row(2, "UGRD", 5000)] };
  await post({ type: "index", index });
  const cells = page.locator("tbody td:nth-child(2)");
  await cells.first().waitFor();
  await page.getByRole("button", { name: "Size" }).click();
  assert.deepEqual(await cells.allTextContents(), ["UGRD", "TMP"]);
  await page.getByRole("searchbox").fill("tmp 2 m");
  assert.deepEqual(await cells.allTextContents(), ["TMP"]);
  await page.getByRole("button", { name: "View Raw Index" }).click();
  await page.waitForTimeout(100);
  assert(sent.some(({ type }) => type === "raw"));
  assert.deepEqual(problems, []);
  await page.close();
});

test("a bulk download lists its files", async () => {
  const { page, problems, post } = await open(APPS.find(({ id }) => id === "bulk"));
  await page.locator(".bulk-list input").first().waitFor();
  const tell = (done, failed, file) => ({ type: "bulk", progress: { done, total: 3, failed, file } });
  await post(
    tell(1, 0, { name: "one", state: "done", size: 2e6, path: "/data/one.grib2" }),
    tell(2, 1, { name: "two", state: "failed", error: "No file." }),
    tell(2, 1, { name: "three", state: "now", size: 1e6, whole: 4e6 }),
  );
  await page.locator(".load-now li", { hasText: "25% of 4 MB" }).waitFor({ timeout: 3000 }).catch((error) => problems.push(error.message));
  assert.match(await page.locator(".load-ready li").innerText(), /one[^]*\/data\/one\.grib2/);
  assert.match(await page.locator(".load-error li").innerText(), /two[^]*No file\./);
  const result = { saved: 1, total: 3, size: 2e6, folder: "/data", failed: [], failures: 1, stopped: true };
  await post({ type: "bulk", progress: { ended: true, result } });
  await page.locator(".bulk-progress", { hasText: "Stopped." }).waitFor({ timeout: 3000 }).catch((error) => problems.push(error.message));
  assert.equal(await page.locator(".load-now").count(), 0);
  assert.equal(await page.locator(".load-error li").count(), 1);
  assert.deepEqual(problems, []);
  await page.close();
});

test("more clicks on a box choose other files for a time series", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "series"));
  const plans = () => sent.filter(({ method }) => method === "plan").map(({ params }) => params);
  const box = page.locator(`td.available[data-run="${RUN}"]`).first();
  await page.locator(".fold").click();
  const chosen = [];
  for (let i = 0; i < 4; i++) {
    await box.click();
    await page.waitForTimeout(400);
    const { picked, files } = plans().at(-1);
    chosen.push([picked, files]);
  }
  assert.deepEqual(chosen, [
    [undefined, undefined],
    ["valid", [[RUN, [0]], [BEFORE, [6]]]],
    ["lead", [[RUN, [0]], [BEFORE, [0]]]],
    [undefined, undefined],
  ]);
  assert.deepEqual(problems, []);
  await page.close();
});

test("a click in the grid of Wildfires works after a range of times, and while a run loads", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "fires"));
  await page.evaluate("state.series.mode = 'valid'");
  await page.locator(".fold").click();
  const box = page.locator(`td.available[data-run="${BEFORE}"]`).nth(1);
  // The second click comes before the first one has an answer.
  await box.evaluate((cell) => (cell.click(), cell.click()));
  await page.waitForTimeout(400);
  const last = sent.filter(({ method }) => method === "plan").at(-1).params;
  assert.deepEqual([last.mode, last.picked, last.files], ["run", "valid", [[RUN, [0]], [BEFORE, [6]]]]);
  assert.equal(await page.locator("td.available").count(), 4); // The grid is still the same.
  assert.deepEqual(problems, []);
  await page.close();
});

test("the data of a movie can be downloaded", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"));
  const box = page.locator("td.available").first();
  await box.click();
  await page.locator("canvas[role=img]").waitFor();
  await box.click(); // The whole run, of two files.
  await page.getByRole("button", { name: "Done" }).click();
  await page.getByRole("button", { name: "Download Data…" }).click();
  const dialog = page.getByRole("dialog", { name: "Download Data" });
  await dialog.locator("pre").waitFor();
  assert.equal(await dialog.locator("pre").innerText(), "herbie download");
  assert.equal(await dialog.getByRole("button", { name: "Run in Terminal" }).isDisabled(), false);
  await dialog.getByText("One GRIB file").click();
  assert.equal(await dialog.getByRole("button", { name: "Run in Terminal" }).isDisabled(), true);
  assert.equal(await dialog.getByRole("button", { name: "Copy Command" }).isDisabled(), true);
  await dialog.getByRole("button", { name: "Download" }).click();
  await dialog.waitFor({ state: "detached" });
  const { params, joined } = sent.find(({ type }) => type === "fetch");
  assert.equal(joined, true);
  assert.deepEqual(params.frames, [[RUN, 0], [RUN, 6]]);
  assert.deepEqual(problems, []);
  await page.close();
});

test("a movie can be saved", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"));
  const box = page.locator("td.available").first();
  await box.click();
  await page.locator("canvas[role=img]").waitFor();
  await box.click(); // The whole run, of two files.
  await page.getByRole("button", { name: "Done" }).click();
  await page.evaluate("saveChoice.fps = 4"); // The setting of the user.
  const dialog = page.getByRole("dialog", { name: "Save Figure" });
  const save = async (/** @type {string} */ what) => {
    await page.getByRole("button", { name: "Save Figure…" }).click();
    await dialog.getByText(what, { exact: true }).click();
    if (what === "MP4") assert.equal(await dialog.getByLabel("Speed").locator("option:checked").innerText(), "4 images per second");
    await dialog.getByRole("button", { name: "Save…" }).click();
    await dialog.waitFor({ state: "detached" });
  };
  await save("MP4");
  await save("All 2 images");
  await save("Only this one");
  await page.waitForTimeout(100);
  const [video, files] = sent.filter(({ type }) => type === "saveMovie");
  assert.deepEqual([video.format, video.fps, files.format], ["mp4", 4, "png"]);
  assert.deepEqual(video.frames.map(([run, step]) => [run, step]), [[RUN, 0], [RUN, 6]]);
  assert.notEqual(video.frames[0][2], video.frames[1][2]);
  const one = sent.find(({ type }) => type === "saveFigure");
  assert.deepEqual([one.method, one.format, one.dpi], ["figure", "png", 300]);
  assert.deepEqual(problems, []);
  await page.close();
});

test("the table of models at a point has colors, and circles while it loads", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "heat"));
  await page.locator(".heat td.waiting").first().waitFor();
  assert.equal(await page.locator(".heat tbody tr").count(), 1); // There is no other model yet.
  await page.evaluate("modelsChanged(['GEFS'])");
  await page.evaluate(() => {
    const look = () => document.querySelector(".heat td.loading") && Object.assign(window, { sawLoading: true });
    new MutationObserver(look).observe(document.body, { subtree: true, attributes: true, childList: true });
  });
  // All answers come at once here, so show each of them.
  await page.evaluate("window.addEventListener('message', () => heat.show())");
  await page.getByRole("button", { name: "Get Forecasts" }).click();
  await page.locator(".heat td.none").nth(1).waitFor();
  const boxes = await page.locator(".heat td").evaluateAll((all) => all.map((/** @type {any} */ td) => [td.className, td.innerText.trim(), td.style.background]));
  assert.deepEqual(boxes.map(([name]) => name), ["dark", "none", "dark", "none"]);
  assert.deepEqual([boxes[0][1], boxes[2][1]], ["0.0", "10.0*"]);
  assert.notEqual(boxes[0][2], boxes[2][2]);
  assert.equal(await page.evaluate("window.sawLoading"), true);
  // Only the file that may come later is asked for again.
  EVENTS.heat = [];
  await page.getByRole("button", { name: "Get What Is Missing" }).click();
  await page.waitForTimeout(200);
  const asked = sent.filter(({ method }) => method === "heat").map(({ params }) => params);
  assert.deepEqual(asked.map(({ cells }) => cells.length), [4, 1]);
  assert.deepEqual(asked[0].models.map(({ model: name }) => name), ["GFS", "GEFS"]);
  assert.deepEqual(problems, []);
  await page.close();
});

test("a cross-section has movies", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "section"));
  const box = page.locator(`td.available[data-run="${RUN}"]`).first();
  await page.locator(".fold").click();
  const counts = [];
  for (let i = 0; i < 5; i++) {
    await box.click();
    await page.waitForTimeout(400);
    counts.push(await page.locator("td.chosen").count());
  }
  assert.deepEqual(counts, [1, 2, 2, 2, 1]);
  await box.click(); // The whole run, of two files.
  await page.getByRole("button", { name: "Done" }).click();
  for (const place of ["40, -110", "42, -108"]) {
    const search = page.locator(".ends input").nth(place.startsWith("40") ? 0 : 1);
    await search.fill(place);
    await search.press("Enter");
  }
  await page.getByRole("button", { name: "Draw Cross-Section" }).click();
  await page.locator(".frames button").nth(1).waitFor();
  await page.getByRole("button", { name: "Play" }).click();
  await page.waitForFunction(() => !document.querySelector(".frames .waiting"));
  const drawn = sent.filter(({ method }) => method === "section").map(({ params }) => [params.step, Boolean(params.steady)]);
  assert.deepEqual(drawn, [[0, false], [6, true]]);
  assert.deepEqual(problems, []);
  await page.close();
});

test("a long movie of a cross-section is loaded only once", async () => {
  const scripts = { "/media/section.js": (text) => text.replace("MOST_DRAWN = 200", "MOST_DRAWN = 3") };
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "section"), "", sidebarPage, { events: { grid: LONG_GRID }, scripts });
  await page.locator(".fold").click();
  const box = page.locator("td.available").first();
  await box.click();
  await page.waitForTimeout(400);
  await box.click(); // The whole run.
  await page.getByRole("button", { name: "Done" }).click();
  for (const [i, place] of ["40, -110", "42, -108"].entries()) {
    const search = page.locator(".ends input").nth(i);
    await search.fill(place);
    await search.press("Enter");
  }
  await page.getByRole("button", { name: "Draw Cross-Section" }).click();
  await page.waitForFunction((count) => document.querySelectorAll(".frames button").length === count, LONG.length);
  const waiting = () => page.locator(".frames .waiting, .frames .loading").count();
  // The two images: the cross-section, and the map beside it.
  const asked = () => ["section", "moment"].map((name) => sent.filter(({ method }) => method === name).length);
  const visit = async () => {
    for (const i of LONG) {
      await page.locator(".frames button").nth(i).click();
      await page.waitForFunction((at) => document.querySelector(".frames .now")?.getAttribute("data-at") === String(at), i);
      await page.waitForTimeout(60);
    }
  };
  await visit();
  await page.waitForFunction(() => !document.querySelector(".frames .waiting, .frames .loading"));
  const before = asked();
  assert.equal(before[0], LONG.length);
  await visit();
  assert.equal(await waiting(), 0, "An image was lost.");
  assert.deepEqual(asked(), before, "An image was loaded again.");
  assert.deepEqual(problems, []);
  await page.close();
});

test("apps with all lead times begin with a run that is complete", async () => {
  for (const id of ["series", "plume", "heat", "fires", "sounding", "section"]) {
    const { page, sent } = await open(APPS.find((app) => app.id === id));
    await page.locator(READY[id]).first().waitFor();
    const asked = () => sent.find(({ method }) => method === "begin");
    for (let i = 0; i < 50 && !asked(); i++) await page.waitForTimeout(50);
    assert.equal("whole" in asked().params, !["sounding", "section"].includes(id), id);
    await page.close();
  }
});

test("the panel on the right has the saved places", async () => {
  const { page, problems, post, sent } = await open(APPS.find(({ id }) => id === "series"));
  await page.locator("text=Draw Time Series").waitFor();
  const button = page.getByRole("button", { name: "Places", exact: true });
  await button.click();
  assert.equal(await button.getAttribute("aria-expanded"), "true");
  const panel = page.locator("#drawer");
  const last = (type) => sent.filter((message) => message.type === type).at(-1)?.place;
  // A new place is saved, and not used as a point.
  const search = panel.locator(".place-search input");
  await search.fill("50, 10");
  await search.press("Enter");
  await page.waitForTimeout(100);
  assert.deepEqual([last("savePlace").lat, last("savePlace").lon], [50, 10]);
  assert.equal(await page.locator(".points .chips").first().locator(".chip").count(), 1);
  // The extension answers with all saved places.
  const home = { name: "Home", lat: 50, lon: 10 };
  await post({ type: "places", places: [home] });
  const use = panel.getByRole("checkbox", { name: "Use Home here" });
  await use.check();
  await page.locator(".chip", { hasText: "Home" }).waitFor();
  assert.equal(await use.evaluate((box) => box === document.activeElement), true, "The keyboard stays there.");
  await use.uncheck();
  assert.equal(await page.locator(".chip", { hasText: "Home" }).count(), 0);
  // The point of the page is not saved yet.
  await panel.getByRole("button", { name: /^Save/ }).click();
  assert.equal(last("savePlace").name, "Test");
  // Escape takes an old name back, and leaves the panel open.
  const name = panel.getByRole("textbox", { name: "Name of Home" });
  await name.fill("Cabin");
  await name.press("Escape");
  assert.equal(await name.inputValue(), "Home");
  await name.fill("Cabin");
  await name.press("Enter");
  assert.deepEqual(last("savePlace"), { ...home, name: "Cabin" });
  await panel.getByRole("button", { name: /^Remove Home/ }).click();
  assert.equal(last("forgetPlace").lat, 50);
  await page.keyboard.press("Escape");
  assert.equal(await panel.isVisible(), false);
  // The list beside the search box has the same places.
  await page.getByLabel("Saved places", { exact: true }).selectOption({ label: "Home" });
  await page.locator(".chip", { hasText: "Home" }).waitFor();
  assert.deepEqual(problems, []);
  await page.close();
});

test("each app that uses places has the same panel for them", async () => {
  const problems = [];
  for (const app of APPS) {
    const { page, problems: own } = await open(app);
    await page.locator(READY[app.id]).first().waitFor();
    const has = ["series", "plume", "heat", "sounding", "section"].includes(app.id);
    const button = page.getByRole("button", { name: "Places", exact: true });
    assert.equal(await button.count(), has ? 1 : 0, app.title);
    if (has) {
      await button.click();
      await page.locator("#drawer").getByRole("heading", { name: "Saved places" }).waitFor();
      // The other button changes what the panel shows.
      const banner = await page.locator("header").boundingBox();
      assert(banner.x + banner.width <= (await page.locator("#drawer").boundingBox()).x + 1, "The panel is beside the page.");
      await page.getByRole("button", { name: "Sources & Info" }).click();
      assert.equal(await page.locator("#drawer .saved-places").count(), 0, app.title);
      assert.equal(await button.getAttribute("aria-expanded"), "false", app.title);
    }
    problems.push(...own);
    await page.close();
  }
  assert.deepEqual(problems, []);
});

test("another storm can be chosen, or the one that is shown is kept", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "storms"));
  await page.locator(".storms tbody .link").first().click();
  await page.getByRole("button", { name: "Change Storm" }).click();
  await page.locator(".storms tbody tr").first().waitFor();
  await page.getByRole("button", { name: "Keep Test" }).click();
  await page.getByRole("button", { name: "Change Storm" }).waitFor();
  assert.equal(await page.locator(".storm-title h2").innerText(), "Test");
  assert.deepEqual(problems, []);
  await page.close();
});

test("the maps of a movie load by themselves, and stay", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"));
  const box = page.locator("td.available").first();
  await box.click();
  await page.locator("canvas[role=img]").waitFor();
  await box.click(); // The whole run, of two files.
  await page.locator(".frames button").nth(1).waitFor();
  assert.equal(await page.locator(".frames .waiting").count(), 1);
  await page.evaluate(() => {
    const look = () => document.querySelector(".frames .loading") && Object.assign(window, { sawLoading: true });
    new MutationObserver(look).observe(document.body, { subtree: true, attributes: true, childList: true });
  });
  // Nobody has to press Play.
  await page.waitForFunction(() => !document.querySelector(".frames .waiting, .frames .loading")).catch((error) => problems.push(error.message));
  assert.equal(await page.evaluate("window.sawLoading"), true);
  // Another box of the same run has the same maps, which are not loaded again.
  const values = () => sent.filter(({ method }) => method === "values").length;
  const before = values();
  const other = page.locator("td.available").nth(1);
  await other.click();
  await page.locator("canvas[role=img]").waitFor();
  await other.click();
  await page.locator(".frames button").nth(1).waitFor();
  assert.equal(await page.locator(".frames .waiting").count(), 0);
  await page.waitForTimeout(800);
  assert(values() <= before + 1, "Only the first map of the new box is asked for.");
  assert.deepEqual(problems, []);
  await page.close();
});

test("a map has a menu for its Python code", async () => {
  const { page, problems, post, sent } = await open(APPS.find(({ id }) => id === "explore"));
  await page.locator("td.available").first().click();
  await page.locator("canvas[role=img]").waitFor();
  const context = JSON.parse((await page.locator(".stage").getAttribute("data-vscode-context")) ?? "{}");
  assert.equal(context.webviewSection, "image");
  const asked = () => sent.filter(({ type }) => type === "python");
  const wait = async (count) => {
    for (let i = 0; i < 50 && asked().length < count; i++) await page.waitForTimeout(50);
  };
  // VS Code sends this back after a click in the menu.
  await post({ type: "python", image: context.image, copy: true });
  await wait(1);
  await page.getByRole("button", { name: "Done" }).click();
  await page.getByRole("button", { name: "View Python" }).click();
  await wait(2);
  assert.deepEqual(asked().map(({ copy, wrong }) => [copy, wrong]), [[true, ""], [false, ""]]);
  assert.equal(asked()[0].params.field.variable, "TMP");
  assert.equal(asked()[0].params.limits.length, 2);
  assert.deepEqual(problems, []);
  await page.close();
});

test("a map can show the analysis, or how much the forecast differs from it", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"));
  await page.locator("td.available").first().click();
  await page.locator("canvas[role=img]").waitFor();
  await page.getByRole("button", { name: "Done" }).click();
  const list = page.getByLabel("Forecast, analysis or difference");
  assert.equal(await list.inputValue(), "Forecast");
  const asked = () => sent.filter(({ method }) => method === "values").map(({ params }) => params.show);
  assert.ok(asked().every((show) => show === ""), "a map begins with the forecast");
  for (const [name, show] of [["Analysis", "analysis"], ["Difference from analysis", "error"], ["Change since previous run", "change"]]) {
    await list.selectOption(name);
    for (let i = 0; i < 50 && !asked().includes(show); i++) await page.waitForTimeout(50);
    assert.ok(asked().includes(show), name);
  }
  assert.deepEqual(problems, []);
  await page.close();
});

test("the grid marks the analysis that a map needs", async () => {
  const other = { run: RUN, step: 0 };
  const answers = { values: { ...values(), other } };
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"), "", sidebarPage, { answers });
  await page.locator("td.available").nth(2).click();
  await page.locator("canvas[role=img]").waitFor();
  await page.getByRole("button", { name: "Done" }).click();
  const list = page.getByLabel("Forecast, analysis or difference");
  const marked = (count) => page.waitForFunction((n) => document.querySelectorAll("td.other").length === n, count);
  for (const [name, text] of [["Analysis", "Analysis on the map"], ["Change since previous run", "Previous run on the map"]]) {
    await list.selectOption(name);
    await page.waitForFunction((words) => document.querySelector(".legend .other")?.parentElement?.textContent === words, text);
    await marked(1);
  }
  await list.selectOption("Forecast");
  await marked(1 - 1);
  assert.deepEqual(problems, []);
  await page.close();
});

test("a difference has the contours of both runs", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"));
  await page.locator("td.available").first().click();
  await page.locator("canvas[role=img]").waitFor();
  await page.getByRole("button", { name: "Done" }).click();
  await page.locator(".toolbar button", { hasText: "Layers" }).click();
  await page.getByLabel("Sea level pressure", { exact: true }).check();
  await page.keyboard.press("Escape");
  const list = page.getByLabel("Forecast, analysis or difference");
  await list.selectOption("Difference from analysis");
  const note = page.getByText("The faint dashed contours are those of the run 2026-01-02 18:00 UTC F000.");
  await note.waitFor();
  const behind = sent.filter(({ method, params }) => method === "contours" && params.behind);
  assert.ok(behind.length && behind.every(({ params }) => params.show === "error" && params.kind === "mslp"));
  await list.selectOption("Forecast");
  await note.waitFor({ state: "detached" });
  await page.waitForFunction(() => !document.querySelector(".panel .status.busy"));
  assert.deepEqual(problems, []);
  await page.close();
});

test("without an analysis, the map does not show the forecast instead", async () => {
  const answers = { values: ANSWERS.values };
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"), "", sidebarPage, { answers, errors: { values: ({ show }) => (show === "analysis" ? "It is to come." : "") } });
  await page.locator("td.available").first().click();
  await page.locator("canvas[role=img]").waitFor();
  await page.getByRole("button", { name: "Done" }).click();
  const list = page.getByLabel("Forecast, analysis or difference");
  await list.selectOption("Analysis");
  await page.getByLabel("Interactive map without data. It is to come.").waitFor();
  await list.selectOption("Forecast");
  await page.getByLabel("Interactive map without data").waitFor({ state: "detached" });
  assert.deepEqual(problems, []);
  await page.close();
});

test("the figure shows the same part of the earth as the map", async () => {
  const { page, problems, sent } = await open(APPS.find(({ id }) => id === "explore"));
  await page.locator("td.available").first().click();
  await page.getByRole("button", { name: "Done" }).click();
  const map = page.locator("canvas[role=img]");
  await map.waitFor();
  const [asInMap, asFigure] = ["Interactive Map", "Python Figure"].map((name) => page.getByRole("radio", { name }));
  assert(await asInMap.isChecked());
  // It can be saved without a look at the figure.
  await page.getByTitle("Zoom in").click();
  const until = async (find) => {
    for (let i = 0; i < 100 && !find(); i++) await page.waitForTimeout(50);
    return find();
  };
  await page.getByRole("button", { name: "Save Figure…" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Save…" }).click();
  const { params: saved } = await until(() => sent.find(({ type }) => type === "saveFigure"));
  const [x0, x1] = saved.area.box;
  assert(x1 - x0 < 360, "The figure has the part that the map shows.");
  assert.deepEqual(saved.limits, [0, 30]);

  await asFigure.check();
  const image = page.locator(".figure img");
  await image.waitFor();
  assert(!(await map.isVisible()));
  // A message that saves a figure has a method too.
  const figures = () => sent.filter(({ type, method }) => type !== "saveFigure" && method === "figure");
  const { params: drawn } = figures()[0];
  assert.deepEqual([drawn.area, drawn.limits, drawn.cmap], [saved.area, saved.limits, saved.cmap]);
  await page.getByRole("button", { name: "Whole Map" }).click();
  await until(() => figures().length > 1);
  assert.deepEqual(figures()[1].params.area.box, [-180, 180, -90, 90]);

  await asInMap.check();
  await map.waitFor();
  assert.equal(await image.count(), 0);
  assert.deepEqual(problems, []);
  await page.close();
});

test("Bulk Download starts on the newest day with files", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "bulk"));
  // Today has none in the made-up answers.
  const dates = page.locator("button.date", { hasText: "Dec 20, 2026" });
  await dates.nth(1).waitFor().catch((error) => problems.push(error.message));
  assert.deepEqual(problems, []);
  await page.close();
});

test("the grid has the same controls in every app", async () => {
  const problems = [];
  // Hurricanes needs a storm first, and a bulk download has its files on the page.
  for (const app of APPS.filter(({ id }) => !["storms", "bulk"].includes(id))) {
    const { page, problems: own, sent } = await open(app);
    if (!(await page.locator(".files").isVisible())) await page.locator(".fold").click();
    await page.locator("td.available").first().waitFor();
    const names = await page.locator(".files .controls .group > * > span:visible").allInnerTexts();
    assert.deepEqual(names.slice(0, 4), ["Date (UTC)", "Time shown", "Lead times (h)", "Provider"], app.title);
    const used = await page.locator(".used-text").innerText();
    await page.getByLabel("Time shown").selectOption("5 days");
    await page.getByRole("textbox", { name: "Lead times (h)" }).fill("0-6");
    await page.getByRole("textbox", { name: "Lead times (h)" }).press("Enter");
    const last = () => sent.filter(({ method }) => method === "grid").at(-1);
    for (let i = 0; i < 50 && !last().params.steps; i++) await page.waitForTimeout(50);
    const { params } = last();
    assert.deepEqual([params.days, params.steps, params.provider], [5, "0-6", "any"], app.title);
    assert.equal(await page.locator(".used-text").innerText(), used, "The files that are used stay.");
    problems.push(...own);
    await page.close();
  }
  assert.deepEqual(problems, []);
});
