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
  ...{ firstRun: null, lastRun: null, replacedBy: "" },
});
const MODELS = [model("GFS"), model("GEFS", { members: [0, 1, 2], options: {}, products: null, together: false })];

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
const variables = { fields: [field], winds: [], specials: [] };
const ANSWERS = {
  grid: { stopped: false },
  inventory: variables,
  windLevel: { level: "" },
  values: values(),
  base: { coast: [], borders: [], states: [] },
  colorMaps: { kinds: { Test: { test: colors } }, paints: {} },
  begin: { ...variables, run: RUN, step: 0, steps: [0, 6], times: ["00:00"] },
  plan: { files: 2, runs: [RUN], steps: [[RUN, [0, 6]]] },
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
ANSWERS.moment = { ...values(), field: variables.fields?.[0] ?? {}, wind: null, winds: [], place: null, way: null };
ANSWERS.section = {
  ...{ image: "", title: "Test", units: "K", kind: "", cmap: "test", choices: [], suggested: [], frame: [0.1, 0.9, 0.1, 0.9] },
  ...{ lat: [40, 41, 42], lon: [-110, -109, -108], distance: [0, 50, 100], pressures: [900, 800], values: [[1, 2], [3, 4]] },
  steady: { limits: [0, 1], bottom: 1000, crop: [0, 0, 1, 1] },
};
const EVENTS = {
  grid: [
    { provider: "aws", providers: ["aws"], runs: [RUN, BEFORE], steps: [0, 6], stepsUnknown: false, thinned: false },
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
const { APPS, METHODS, appPage, sidebarPage } = await load();

let browser;
before(async () => {
  for (const channel of ["chrome", "msedge"]) browser ??= await chromium.launch({ channel }).catch(() => undefined);
  assert(browser, "These tests need Chrome or Edge.");
});
after(() => browser?.close());

/** Open the page of an app, or the side bar, at a time. What goes wrong in it is added to `problems`. */
async function open(app, now = "") {
  const page = await browser.newPage();
  if (now) await page.clock.setFixedTime(now);
  page.setDefaultTimeout(10_000);
  const problems = [];
  const sent = [];
  page.on("pageerror", (error) => problems.push(String(error.stack)));
  page.on("console", (message) => message.type() === "error" && problems.push(message.text()));

  const webview = { cspSource: ORIGIN, asWebviewUri: (uri) => uri };
  const html = app ? appPage(webview, `${ORIGIN}/media`, app) : sidebarPage(webview, `${ORIGIN}/media`);
  const types = { ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" };
  await page.route("**/*", (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/") return route.fulfill({ contentType: "text/html", body: html });
    const file = join(root, pathname);
    if (existsSync(file)) return route.fulfill({ contentType: types[extname(file)], body: readFileSync(file) });
    problems.push(`${pathname} is missing`);
    return route.abort();
  });

  const post = (...messages) => page.evaluate((all) => all.forEach((one) => window.postMessage(one, "*")), messages).catch(() => {});
  await page.exposeFunction("toExtension", (message) => {
    const { type, id, method } = message;
    sent.push(message);
    if (type === "ask") {
      if (!METHODS.has(method)) problems.push(`"${method}" is not in METHODS`);
      if (!ANSWERS[method]) problems.push(`There is no answer for "${method}" in this file`);
      const events = (EVENTS[method] ?? []).map((event) => ({ type: "event", id, event }));
      return post(...events, { type: "answer", id, result: ANSWERS[method] });
    }
    if (type !== "ready") return;
    if (!app) return post({ type: "apps", apps: APPS, pinned: [] }, { type: "started" });
    return post({
      ...{ type: "models", models: MODELS, version: "1", extension: "1", saveDir: "", apps: APPS, own: {}, units: {} },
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
  ...{ section: "text=Draw Cross-Section", fires: ".fires tbody tr", storms: ".storms tbody tr", bulk: ".bulk-list input" },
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
  const { page, problems, post } = await open();
  await page.locator(".app").nth(APPS.length - 1).waitFor();
  await post({ type: "tabs", open: ["series"], active: "series" });
  await page.locator("[aria-current=page]", { hasText: "Time Series" }).first().waitFor();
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

test("the files are on top of the page until they are closed", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"));
  const files = page.getByRole("dialog", { name: "Files" });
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
  await field.getByText("Choose Files").waitFor();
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

test("the boxes of a movie are gray until their maps are loaded", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "explore"));
  const box = page.locator("td.available").first();
  await box.click();
  await page.locator("canvas[role=img]").waitFor();
  await box.click(); // The whole run, of two files.
  await page.locator(".frames button").nth(1).waitFor();
  assert.equal(await page.locator(".frames .waiting").count(), 1);
  await page.getByRole("button", { name: "Done" }).click();
  await page.getByRole("button", { name: "Play" }).click();
  await page.waitForFunction(() => !document.querySelector(".frames .waiting")).catch((error) => problems.push(error.message));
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

test("Bulk Download starts on the newest day with files", async () => {
  const { page, problems } = await open(APPS.find(({ id }) => id === "bulk"));
  // Today has none in the made-up answers.
  const dates = page.locator("button.date", { hasText: "Dec 20, 2026" });
  await dates.nth(1).waitFor().catch((error) => problems.push(error.message));
  assert.deepEqual(problems, []);
  await page.close();
});
