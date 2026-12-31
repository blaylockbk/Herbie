// Runs inside VS Code, with real data. Started by run.mjs.
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import * as vscode from "vscode";
import type { Herbie } from "../src/herbie";
import type { Field, FileChoice, Model } from "../src/protocol";
import { indexUri } from "../src/indexes";
import type { Pins } from "../src/pins";
import type { Places } from "../src/places";
import { Store } from "../src/store";
import { commandArguments, commandLine, downloadArguments, findUvx, herbieSource, serverArguments, shellLine } from "../src/uvx";

/** Pages save things at any moment, which must not undo what is saved at the same time. */
async function nothingIsUndone() {
  const wait = (time: number) => new Promise((resolve) => setTimeout(resolve, time));
  // Like VS Code: it sends all values away a moment later, and then uses what comes back.
  let values: Record<string, unknown> = {};
  const state = {
    keys: () => Object.keys(values),
    get: (key: string) => values[key],
    update: async (key: string, value: unknown) => {
      values[key] = value;
      await wait(100);
      const sent = { ...values };
      await wait(100);
      values = sent;
    },
  } as vscode.Memento;
  const store = new Store(state);
  const first = store.update("day", 1);
  await wait(150);
  const second = store.update("places", ["Alta"]);
  assert.deepEqual(store.get("places"), ["Alta"], "it is there at once");
  await Promise.all([first, second]);
  assert.deepEqual([state.get("day"), state.get("places")], [1, ["Alta"]], "both are kept");
}

async function lateCopiesAreHarmless() {
  const wait = (time: number) => new Promise((resolve) => setTimeout(resolve, time));
  // Like VS Code: a copy of all values also comes back from its main process, some time after
  // the write was confirmed, and replaces what has been saved since.
  let values: Record<string, unknown> = {};
  const state = {
    keys: () => Object.keys(values),
    get: (key: string) => values[key],
    update: async (key: string, value: unknown) => {
      values[key] = value;
      await wait(0);
      const sent = { ...values };
      setTimeout(() => (values = sent), 200);
    },
  } as vscode.Memento;
  const store = new Store(state, 400);
  await store.update("models", []);
  await wait(100);
  await store.update("fields", []);
  await wait(150);
  assert.equal(state.get("fields"), undefined, "the copy from before has replaced it");
  assert.deepEqual(store.get("fields"), [], "a saved value stays");
  await store.update("places", ["Alta"]);
  await wait(300);
  assert.deepEqual(values, { models: [], fields: [], places: ["Alta"] }, "the next write does not lose it");
  await wait(300);
  values = { ...values, fields: ["TMP"] };
  assert.deepEqual(store.get("fields"), ["TMP"], "a later change in another window counts");
}

export async function run() {
  const extension = vscode.extensions.getExtension("brian-blaylock.herbie-data");
  assert(extension);
  const { herbie, pins, fieldPins, places, tabs: apps } = (await extension.activate()) as Record<"pins" | "fieldPins", Pins> & { herbie: Herbie; places: Places; tabs: () => { open: string[]; active?: string } };
  const commands = await vscode.commands.getCommands(true);
  for (const { command } of extension.packageJSON.contributes.commands) {
    assert(commands.includes(command), command);
  }

  const tabs = () => vscode.window.tabGroups.all.flatMap((group) => group.tabs.map((tab) => tab.label));
  const asked: { method: string; model?: string; page?: string; hasData: boolean }[] = [];
  const until = async (what: string, isTrue: () => boolean) => {
    for (let i = 0; i < 400 && !isTrue(); i++) {
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    assert(isTrue(), `${what}; asked: ${JSON.stringify(asked)}; tabs: ${tabs().join(", ")}`);
  };

  await vscode.commands.executeCommand("herbie.about");
  await until("about", () => tabs().some((label) => /Preview.*ABOUT/.test(label)));
  await vscode.commands.executeCommand("herbie.acknowledgments");
  // The tab may come a moment after the command.
  await until("acknowledgments", () => tabs().some((label) => /Preview.*ACKNOWLEDGMENTS/.test(label)));

  assert(findUvx(""));
  assert.equal(findUvx("uvx"), undefined, "a relative path is not used");
  const released = "herbie-data[v2]==2026.12.0";
  assert.deepEqual(herbieSource(released), { spec: released, local: false });
  const herbiePath = mkdtempSync(join(tmpdir(), "herbie-env-"));
  assert.throws(() => herbieSource(herbiePath), /was not found/);
  assert.throws(() => herbieSource("./somewhere"), /full path/);
  const python = join(herbiePath, process.platform === "win32" ? "python.exe" : "bin/python");
  mkdirSync(dirname(python), { recursive: true });
  writeFileSync(python, "");
  assert.deepEqual(herbieSource(herbiePath), { python });
  writeFileSync(join(herbiePath, "pyproject.toml"), "");
  assert.deepEqual(herbieSource(herbiePath), { spec: `${herbiePath}[v2]`, local: true });
  rmSync(herbiePath, { recursive: true });

  const day = new Date(Date.now() - 864e5).toISOString().slice(0, 10);
  const file: FileChoice = {
    model: "HRRR", options: { product: "sfc" }, provider: "aws", run: `${day} 00:00`, step: 1,
  };
  assert.equal(
    commandLine(downloadArguments(file, "")),
    `download -m HRRR -d "${day} 00:00" -f 1 --product=sfc -p aws`,
  );

  // Windows blocks NumPy 2.6.0 on some computers.
  // Several products together: a field is in one of them, and the command names that one.
  const both = { model: "HRRR", options: { product: "prs+sfc" }, provider: "any", run: "2026-12-20 00:00", step: 6 };
  const there = { column: "grib_message", value: 5, variable: "TMP", level: "500 mb", product: "prs" };
  assert(downloadArguments(both, "", there).includes("--product=prs"));
  assert.throws(() => downloadArguments(both, ""), /several products/);
  // NetCDF files have a variable on many levels, and a part of the wind needs two of them.
  const era5 = { model: "ERA5", options: {}, provider: "any", run: "2026-08-23 00:00", step: 0 };
  const wind = { column: "filename", value: "a.nc+b.nc#500", variable: "u", level: "500 hPa" };
  assert.deepEqual(downloadArguments(era5, "", wind).slice(-4), ["--where", "filename=a.nc,b.nc", "--sel", "level=500"]);
  assert(commandArguments({ spec: "herbie-data[v2]", local: false }, downloadArguments(era5, "")).includes("h5netcdf"));
  // The helper gets the packages of the extension too, and the command does not.
  for (const [spec, local, wanted] of [
    ["herbie-data[v2]>=2026.12.0", false, "herbie-data[v2,vscode]>=2026.12.0"],
    ["herbie-data==2026.12.0", false, "herbie-data[vscode]==2026.12.0"],
    ["herbie-data[vscode]", false, "herbie-data[vscode]"],
    ["/a/Herbie [1][v2]", true, "/a/Herbie [1][v2,vscode]"],
  ] as const) {
    const start = serverArguments({ spec, local }, "server.py");
    assert.deepEqual(start, ["--python", "<3.15", local ? "--with-editable" : "--from", wanted, "--with", "numpy<2.6", "python", "server.py"]);
  }
  const command = commandArguments({ spec: "herbie-data[v2]", local: false });
  assert.deepEqual(command, ["--from", "herbie-data[v2]", "--with", "numpy<2.6", "herbie"]);
  assert.deepEqual(
    commandArguments({ spec: "/a/Herbie[v2]", local: true }),
    ["--from", "herbie-data", "--with-editable", "/a/Herbie[v2]", "--with", "numpy<2.6", "herbie"],
  );
  assert.match(shellLine([command], "pwsh"), / 'numpy<2\.6' /);

  // Every shell must read the words as they are, whatever a server has written into an index.
  const risky = [["uvx", ":TMP:|:a'b $(x) `y`:"]];
  assert.equal(shellLine(risky, "/bin/bash"), "uvx ':TMP:|:a'\\''b $(x) `y`:'");
  assert.equal(shellLine(risky, "C:\\Windows\\powershell.exe"), "uvx ':TMP:|:a''b $(x) `y`:'");
  assert.equal(shellLine([["C:\\a b\\uvx.exe", "x"], ["uvx"]], "pwsh"), "& 'C:\\a b\\uvx.exe' x; uvx");
  assert.equal(shellLine([["uvx", "a|b"], ["uvx"]], "C:\\Windows\\cmd.exe"), 'uvx "a|b" & uvx');
  // A click runs it in a terminal, which stays open for the next one.
  const terminals = () => vscode.window.terminals.filter(({ name }) => name === "Herbie").length;
  herbie.runInTerminal([["--help"]]);
  herbie.runInTerminal([["--help"]]);
  await until("a terminal", () => terminals() > 0);
  assert.equal(terminals(), 1);
  assert.throws(() => shellLine([["uvx", 'a"&calc']], "cmd.exe"), /cannot run in the terminal/);
  assert.throws(() => shellLine([["uvx", "a\nb"]], "/bin/bash"), /cannot run in the terminal/);

  // Without uv, there is a warning, and only one.
  const config = vscode.workspace.getConfiguration("herbie");
  const show = vscode.window.showWarningMessage;
  const warnings: unknown[][] = [];
  const answer = (...words: unknown[]) => (warnings.push(words), new Promise(() => undefined));
  await config.update("uvxPath", join(tmpdir(), "no-such-uvx"), vscode.ConfigurationTarget.Global);
  try {
    Object.assign(vscode.window, { showWarningMessage: answer });
    await assert.rejects(herbie.ask("models"), /no-such-uvx/);
    await assert.rejects(herbie.ask("models"), /no-such-uvx/);
    assert.equal(warnings.length, 1);
    assert(commands.includes("herbie.installUv"));
  } finally {
    Object.assign(vscode.window, { showWarningMessage: show });
    await config.update("uvxPath", undefined, vscode.ConfigurationTarget.Global);
  }

  const models: Model[] = await herbie.models();
  assert(models.some((model) => model.name === "GFS"));
  assert.match(herbie.version, /^\d{4}\./);

  // The script of the side bar runs, and Herbie starts with it.
  const getModels = herbie.models;
  await new Promise<void>((resolve, reject) => {
    setTimeout(() => reject(new Error("The side bar did not start Herbie.")), 20_000);
    herbie.models = () => {
      resolve();
      return getModels.call(herbie);
    };
    void vscode.commands.executeCommand("herbie.models.focus");
  });
  herbie.models = getModels;
  // The first time, Explore & Map opens with it.
  await until("the first app", () => apps().open.length > 0);
  assert.deepEqual(apps().open, ["explore"]);
  await vscode.commands.executeCommand("herbie.walkthrough");
  await until("the walkthrough", () => tabs().some((label) => /^(Welcome|Walkthrough|Get Started)/.test(label)));
  for (const { steps } of extension.packageJSON.contributes.walkthroughs) {
    for (const { media, description } of steps) {
      assert(existsSync(join(extension.extensionPath, media.image ?? media.markdown)), JSON.stringify(media));
      for (const [, command] of description.matchAll(/\(command:([\w.]+)\)/g)) {
        assert((await vscode.commands.getCommands(true)).includes(command), command);
      }
    }
  }
  await vscode.commands.executeCommand("workbench.action.closeAllEditors");
  await until("no app is open", () => !apps().open.length);
  await pins.set("GFS", true);
  assert.deepEqual(pins.names, ["GFS"]);
  await pins.set("GFS", false);
  assert.deepEqual(pins.names, []);
  assert.equal(fieldPins.chosen, undefined, "the page has its own first pins");
  await fieldPins.replace([]);
  assert.deepEqual(fieldPins.chosen, [], "no pins are a choice too");
  await nothingIsUndone();
  await lateCopiesAreHarmless();
  await places.save({ name: "Work", lat: 40.76, lon: -111.89 });
  await places.save({ name: "Alta", lat: 40.59, lon: -111.64 });
  await places.save({ name: " Home ", lat: 40.761, lon: -111.891 });
  assert.deepEqual(places.all.map((place) => place.name), ["Alta", "Home"], "the same place gets a new name");
  for (const place of places.all) {
    await places.remove(place);
  }
  assert.deepEqual(places.all, []);
  const { fields } = await herbie.ask<{ fields: (Field & { name: string })[] }>("inventory", file);
  const index = await vscode.workspace.openTextDocument(indexUri(file, "test.idx"));
  assert.match(index.getText(), /^1:0:d=\d{10}:.*:TMP:2 m above ground:/ms);
  const { rows } = await herbie.ask<{ rows: { variable: string; start: number; size: number }[] }>("indexTable", file);
  assert(rows.some(({ variable, start, size }) => variable === "TMP" && start > 0 && size > 0));
  const field = fields.find((item) => item.variable === "TMP" && item.level.startsWith("2 m"));
  assert(field);
  const speed = fields.find((item) => item.variable === "Wind speed" && item.level.startsWith("10 m"));
  assert(speed);
  const overlays = ["mslp", "z500"];
  const start = async (format: string, length: number) => {
    const { image } = await herbie.ask<{ image: string }>("figure", { ...file, field: speed, overlays, format });
    return Buffer.from(image, "base64").subarray(0, length).toString("latin1");
  };
  assert.equal((await start("png", 4)).slice(1), "PNG");
  assert.equal(await start("pdf", 4), "%PDF");
  const fahrenheit = await herbie.ask<{ units: string; cmap: string }>("figure", {
    ...file, field, units: { temperature: "°F" },
  });
  assert.deepEqual([fahrenheit.units, fahrenheit.cmap], ["°F", "nws.tmp"]);
  const { code } = await herbie.ask<{ code: string }>("python", { ...file, field, overlays: ["mslp"] });
  assert.match(code, /from herbie\.v2 import/);
  const about = fields.find((field) => field.variable === "TMP" && field.level === "2 m above ground");
  const results: { run?: string; fields?: { values: number[] }[] }[] = [];
  await herbie.ask(
    "series",
    {
      ...{ ...file, mode: "run", runs: 1, every: 1, steps: "1", fields: [about] },
      points: [{ name: "Salt Lake City", lat: 40.76, lon: -111.89 }],
    },
    (event) => results.push(event as (typeof results)[0]),
  );
  const warmth = results.find((event) => event.run)?.fields?.[0]?.values[0] ?? NaN;
  assert(warmth > -50 && warmth < 60, `a temperature, not ${warmth}`);
  await assert.rejects(herbie.ask("grid", { model: "HAFSA", date: day, days: 1 }), /storm/);

  const folder = mkdtempSync(join(tmpdir(), "herbie test "));
  const settings = vscode.workspace.getConfiguration("herbie");
  try {
    await settings.update("saveDirectory", folder, vscode.ConfigurationTarget.Global);
    const never = new vscode.CancellationTokenSource().token;
    const both = await herbie.download(file, speed, never, () => undefined);
    const path = await herbie.download(file, field, never, () => undefined);
    assert(path.startsWith(folder) && existsSync(path) && statSync(path).size > 100_000, path);
    assert(statSync(both).size > 1.5 * statSync(path).size, "both parts of the wind");

    // Cancelling must stop the program that uvx started, and leave nothing behind.
    const large = { ...file, options: { product: "nat" }, step: 2 };
    const parts = () => readdirSync(folder, { recursive: true }).filter((name) => String(name).includes("wrfnat"));
    const cancel = new vscode.CancellationTokenSource();
    const cancelled = herbie.download(large, undefined, cancel.token, () => undefined);
    const timer = setInterval(() => parts().length > 0 && cancel.cancel(), 50);
    await assert.rejects(cancelled, vscode.CancellationError).finally(() => clearInterval(timer));
    await new Promise((resolve) => setTimeout(resolve, 2000));
    assert.deepEqual(parts(), []);

    const wrong = herbie.download({ ...file, step: 40, run: `${day} 01:00` }, undefined, never, () => undefined);
    await assert.rejects(wrong, /not 40/);
  } finally {
    await settings.update("saveDirectory", undefined, vscode.ConfigurationTarget.Global);
    rmSync(folder, { recursive: true, force: true });
  }

  const plan = await herbie.ask<{ files: number; words: string[]; python: string }>("bulkPlan", {
    ...{ model: "HRRR", options: { product: "sfc" }, provider: "any", first: "2021-06-01", last: "2021-06-02" },
    ...{ times: ["00:00"], steps: "", searches: [":TMP:2 m above ground:"] },
  });
  assert.equal(plan.files, 2);
  assert(plan.python.includes("from herbie.v2 import HRRR"));
  assert(herbie.commandText(plan.words).endsWith('--subset ":TMP:2 m above ground:"'));

  // The page works if its script runs, gets the models and asks for the grid.
  const ask = herbie.ask;
  const events: { cells?: object }[] = [];
  const openPage = () => new Promise<void>((resolve, reject) => {
    setTimeout(() => reject(new Error("The page did not show a grid.")), 40_000);
    herbie.ask = async function <T>(method: string, params: object = {}, onEvent?: (event: unknown) => void) {
      const listen = (event: unknown) => {
        events.push(event as { cells?: object });
        onEvent?.(event);
      };
      const answer = await ask.call(herbie, method, params, listen);
      if (method === "grid") {
        resolve();
      }
      return answer as T;
    };
    void vscode.commands.executeCommand("herbie.open", "HRRR");
  });
  // Twice, because the helper keeps running when the page is closed.
  for (const _ of [1, 2]) {
    events.length = 0;
    await openPage();
    herbie.ask = ask;
    assert(events.filter((event) => event.cells).length >= 24);
    await vscode.commands.executeCommand("workbench.action.closeAllEditors");
  }

  // Each application has its own tab, and begins with the model of the one before it.
  const first: Record<string, string> = {
    openCompare: "grid",
    openEnsemble: "grid",
    openPlume: "begin",
    openSeries: "begin",
    openHeat: "begin",
    openSounding: "begin",
    openSection: "begin",
    openFires: "fires",
    openStorms: "stormYears",
    openBulk: "bulkPlan", // Shortly after midnight UTC, today has no files to list the variables of.
  };
  herbie.ask = async function <T>(method: string, params: object = {}, onEvent?: (event: unknown) => void) {
    const question = { method, ...params, hasData: false };
    asked.push(question);
    // The first files are enough: the grid is complete only after the slowest server has answered.
    const result = await ask.call(herbie, method, params, (event) => {
      question.hasData ||= Boolean((event as { cells?: object }).cells);
      onEvent?.(event);
    });
    question.hasData = true;
    return result as T;
  };
  try {
    await vscode.commands.executeCommand("herbie.open", "GFS");
    await until("a grid of the GFS", () => asked.some((item) => item.hasData && item.method === "grid" && item.model === "GFS"));
    for (const [command, method] of Object.entries(first)) {
      asked.length = 0;
      await vscode.commands.executeCommand(`herbie.${command}`);
      await until(command, () => asked.some((item) => item.hasData && item.method === method));
      const question = asked.find((item) => item.method === method);
      // The GFS has no members, so the ensemble apps begin with the GEFS.
      const model = ["openEnsemble", "openPlume"].includes(command) ? "GEFS" : "GFS";
      assert(["fires", "stormYears"].includes(method) || question?.model === model, `${command} has the model ${question?.model}`);
    }
    const titles = ["Explore & Map", "Compare Models", "Ensemble Maps", "Ensemble Time Series", "Time Series", "Gridded Point Forecast", "Skew-T", "Cross-Section", "Wildfires", "Hurricanes & Typhoons", "Bulk Download"];
    assert.deepEqual(tabs(), titles);
    await vscode.commands.executeCommand("herbie.open");
    assert.deepEqual(tabs(), titles, "an open application is shown again");
    await until("the side bar knows the app in front", () => apps().active === "explore");
    assert.equal(apps().open.length, titles.length);
  } finally {
    herbie.ask = ask;
    await vscode.commands.executeCommand("workbench.action.closeAllEditors");
  }
  console.log("All tests passed.");
}
