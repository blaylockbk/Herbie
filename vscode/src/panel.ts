import * as vscode from "vscode";
import { APPS, appOf, type App, type AppId, type Point, type Shared, type Start } from "./apps";
import type { Herbie } from "./herbie";
import type { Indexes } from "./indexes";
import { appPage } from "./page";
import type { Pins } from "./pins";
import type { Places } from "./places";
import { type Field, type FileChoice, METHODS } from "./protocol";
import { StartError } from "./server";

type Message =
  | { type: "ready" }
  | { type: "ask"; id: number; method: string; params: object }
  | { type: "download" | "copyCommand"; file: FileChoice; field?: Field }
  | { type: "copy" | "open"; text: string }
  | { type: "bulk"; params: object; files: number; size: number | null }
  | { type: "stopBulk" }
  | { type: "command"; name: string }
  | { type: "remember"; shared: Shared; own: object }
  | ({ type: "openApp"; app: string } & Start)
  | { type: "pin"; name: string; pinned: boolean }
  | { type: "pinFields"; names: string[] }
  | { type: "savePlace" | "forgetPlace"; place: Point }
  | { type: "units"; units: Record<string, string> }
  | { type: "saveFigure"; params: object; name: string; method?: string }
  | { type: "openIndex"; file: FileChoice }
  | { type: "python"; params: object; copy: boolean; wrong: string }
  | { type: "saveText"; text: string; name: string };

/** What the page tells VS Code about an image, for the menu of a right click. */
export interface ImageMenu {
  app: AppId;
  image: string;
  /** The value under the mouse, and its latitude and longitude. */
  value?: string;
  place?: string;
}

/** What the page tells VS Code about a box of the grid. */
export interface FileMenu {
  app: AppId;
  run: string;
  step: number;
}

interface BulkResult {
  saved: number;
  total: number;
  failures: number;
  folder: string;
}

/** What draws a figure that can be saved. */
const FIGURES = new Set(["figure", "seriesFigure", "sounding", "section"]);
const COMMANDS = new Set(["chooseSaveDirectory", "choosePath", "useReleased", "installUv", "restart", "showLog"]);

/** Key of the units that the user has chosen, which are kept between sessions. */
export const UNITS = "units";

/** Keys of what the applications have in common, and of what each one keeps for itself. */
const SHARED = "shared";
const own = (id: AppId) => `app.${id}`;

/** The page of one application. */
export class Panel {
  private static readonly open = new Map<AppId, Panel>();
  private static shared?: Shared;
  private static readonly changed = new vscode.EventEmitter<void>();
  /** An application was opened, closed, or brought to the front. */
  static readonly onDidChangeOpen = Panel.changed.event;

  /** The applications with a tab, and the one in front, if the user is not in another tab. */
  static get tabs(): { open: AppId[]; active?: AppId } {
    const panels = [...Panel.open.values()];
    return {
      open: panels.map((panel) => panel.app.id),
      active: panels.find((panel) => panel.panel.active)?.app.id,
    };
  }

  private readonly disposables: vscode.Disposable[] = [];
  private loads = 0;
  /** What the page begins with; it goes there with the first list of models. */
  private start?: Start;
  /** What this page shows of the things that the applications have in common. */
  private mine: Shared = {};

  /** Show an application, with something from another one if there is a `start`. */
  static show(context: vscode.ExtensionContext, herbie: Herbie, pins: Pins, fieldPins: Pins, places: Places, app: App, start?: Start) {
    Panel.shared ??= context.globalState.get<Shared>(SHARED, {});
    const panel = Panel.open.get(app.id);
    if (!panel) {
      const shared = { ...Panel.shared, ...start?.shared };
      Panel.open.set(app.id, new Panel(context, herbie, pins, fieldPins, places, app, { ...start, shared }));
      Panel.changed.fire();
      return;
    }
    panel.panel.reveal();
    if (!start) {
      return; // It stays as the user has left it.
    }
    if (panel.start) {
      panel.start = { ...start, shared: { ...panel.start.shared, ...start.shared } };
    } else {
      panel.post({ type: "handover", start });
    }
  }

  /** Ask the page what is on an image, to write the Python code for it. */
  static python(menu: ImageMenu | undefined, copy: boolean) {
    if (menu) {
      Panel.open.get(menu.app)?.post({ type: "python", image: menu.image, copy });
    }
  }

  /** Shows the index of a file in the editor. */
  static indexes: Indexes;

  /** Ask the page which file a box of its grid is. It answers with the message `then`. */
  static fileOf(menu: FileMenu | undefined, then: "openIndex" | "download") {
    if (menu) {
      Panel.open.get(menu.app)?.post({ type: "fileOf", run: menu.run, step: menu.step, then });
    }
  }

  private readonly panel: vscode.WebviewPanel;
  private readonly version: string;
  private readonly memory: vscode.Memento;

  private constructor(
    private readonly context: vscode.ExtensionContext,
    private readonly herbie: Herbie,
    private readonly pins: Pins,
    private readonly fieldPins: Pins,
    private readonly places: Places,
    private readonly app: App,
    start: Start,
  ) {
    this.start = start;
    this.memory = context.globalState;
    this.version = context.extension.packageJSON.version;
    const media = vscode.Uri.joinPath(context.extensionUri, "media");
    this.panel = vscode.window.createWebviewPanel("herbie", app.title, vscode.ViewColumn.Active, {
      enableScripts: true,
      retainContextWhenHidden: true,
      localResourceRoots: [media],
    });
    this.panel.iconPath = vscode.Uri.joinPath(media, "icon.png");
    this.panel.webview.html = appPage(this.panel.webview, media, app);
    this.disposables.push(
      this.panel.webview.onDidReceiveMessage((message: Message) => this.receive(message)),
      this.panel.onDidDispose(() => this.dispose()),
      this.panel.onDidChangeViewState(() => {
        if (this.panel.active) {
          this.share(this.mine); // The next application begins with what the user looks at now.
        }
        Panel.changed.fire();
      }),
      herbie.onDidChange(() => this.load()),
      herbie.onProgress((text) => this.post({ type: "starting", text })),
      vscode.workspace.onDidChangeConfiguration((event) => {
        if (event.affectsConfiguration("herbie.saveDirectory")) {
          this.post({ type: "saveDir", path: herbie.saveDir });
        }
      }),
      pins.onDidChange(() => this.post({ type: "pinned", names: pins.names })),
      fieldPins.onDidChange(() => this.post({ type: "pinnedFields", names: fieldPins.names })),
      places.onDidChange(() => this.post({ type: "places", places: places.all })),
    );
  }

  private disposed = false;

  private dispose() {
    this.disposed = true;
    Panel.open.delete(this.app.id);
    Panel.changed.fire();
    for (const item of this.disposables) {
      item.dispose();
    }
  }

  private post(message: object) {
    if (!this.disposed) {
      void this.panel.webview.postMessage(message);
    }
  }

  /** Keep something for the next application, and tell the others about new points. */
  private share(shared: Shared) {
    const old = JSON.stringify(Panel.shared?.points ?? []);
    Panel.shared = { ...Panel.shared, ...shared };
    // The day is only for this session.
    void this.memory.update(SHARED, { ...Panel.shared, day: "" });
    const { points } = Panel.shared;
    if (points && JSON.stringify(points) !== old) {
      for (const panel of Panel.open.values()) {
        // Wildfires has its own points, the fires.
        if (panel === this || panel.app.id === "fires") {
          continue;
        }
        if (panel.start) {
          panel.start.shared = { ...panel.start.shared, points };
        } else {
          panel.mine = { ...panel.mine, points };
          panel.post({ type: "points", points });
        }
      }
    }
  }

  private async load() {
    const load = ++this.loads;
    this.post({ type: "starting", text: "" });
    try {
      const models = await this.herbie.models();
      if (load === this.loads) {
        this.post({
          ...{ type: "models", models, saveDir: this.herbie.saveDir },
          ...{ apps: APPS, start: this.start, own: this.memory.get(own(this.app.id), {}) },
          ...{ units: this.memory.get(UNITS, {}), pinnedFields: this.fieldPins.chosen },
          places: this.places.all,
          ...{ pinned: this.pins.names, version: this.herbie.version, extension: this.version },
        });
        this.start = undefined;
      }
    } catch (error) {
      if (load === this.loads) {
        const reason = error instanceof StartError ? error.reason : "stopped";
        this.post({ type: "failed", reason, message: text(error) });
      }
    }
  }

  private async receive(message: Message) {
    switch (message.type) {
      case "ready":
        return this.load();
      case "ask": {
        const { id, method, params } = message;
        if (!METHODS.has(method)) {
          return;
        }
        try {
          // Each page has its own jobs, so that they do not stop those of the others.
          const result = await this.herbie.ask(method, { ...params, page: this.app.id }, (event) =>
            this.post({ type: "event", id, event }),
          );
          if (method === "bulkPlan") {
            const plan = result as { words: string[] | null; command?: string };
            plan.command = plan.words ? this.herbie.commandText(plan.words) : "";
          }
          this.post({ type: "answer", id, result });
        } catch (error) {
          this.post({ type: "answer", id, error: text(error) });
        }
        return;
      }
      case "download":
        return this.download(message.file, message.field);
      case "bulk":
        return this.bulk(message.params, message.files, message.size);
      case "stopBulk":
        await this.herbie.ask("stop", { what: "bulk" });
        return;
      case "copyCommand":
        await vscode.env.clipboard.writeText(this.herbie.downloadText(message.file, message.field));
        vscode.window.setStatusBarMessage("Command copied", 2000);
        return;
      case "remember":
        this.mine = message.shared;
        this.share(message.shared);
        await this.memory.update(own(this.app.id), message.own);
        return;
      case "openApp": {
        const { app: id, shared, at, point } = message;
        const app = appOf(id);
        if (app) {
          Panel.show(this.context, this.herbie, this.pins, this.fieldPins, this.places, app, { shared, at, point });
        }
        return;
      }
      case "pin":
        return this.pins.set(message.name, message.pinned);
      case "pinFields":
        return this.fieldPins.replace(message.names);
      case "savePlace": {
        const { place } = message;
        const isNamed = place.name && !/^Point \d+$/.test(place.name);
        const name = isNamed
          ? place.name
          : await vscode.window.showInputBox({
              title: "Save This Place",
              prompt: `Name for ${place.lat.toFixed(2)}, ${place.lon.toFixed(2)}`,
              placeHolder: "Home",
              validateInput: (text) => (text.trim() ? "" : "Enter a name."),
            });
        if (name) {
          await this.places.save({ ...place, name });
        }
        return;
      }
      case "forgetPlace": {
        const { place } = message;
        await this.places.remove(place);
        const answer = await vscode.window.showInformationMessage(
          `Removed ${place.name} from your saved places.`,
          "Undo",
        );
        if (answer) {
          await this.places.save(place);
        }
        return;
      }
      case "units":
        await this.memory.update(UNITS, message.units);
        return;
      case "copy":
        await vscode.env.clipboard.writeText(message.text);
        vscode.window.setStatusBarMessage("Copied", 2000);
        return;
      case "open":
        if (/^https?:\/\//.test(message.text)) {
          await vscode.env.openExternal(vscode.Uri.parse(message.text, true));
        }
        return;
      case "command":
        if (COMMANDS.has(message.name)) {
          await vscode.commands.executeCommand(`herbie.${message.name}`);
        }
        return;
      case "openIndex":
        return Panel.indexes.show(message.file);
      case "python":
        if (message.wrong) {
          void vscode.window.showErrorMessage(`Herbie: ${message.wrong}`);
          return;
        }
        return this.python(message.params, message.copy);
      case "saveText": {
        const target = await vscode.window.showSaveDialog({
          defaultUri: this.placeFor(message.name),
          filters: { "Table of values": ["csv"] },
        });
        if (target) {
          await vscode.workspace.fs.writeFile(target, Buffer.from(message.text, "utf8"));
        }
        return;
      }
      case "saveFigure": {
        const method = message.method ?? "figure";
        if (!FIGURES.has(method)) {
          return;
        }
        const target = await vscode.window.showSaveDialog({
          defaultUri: this.placeFor(`${message.name}.png`),
          filters: { "PNG image": ["png"], "PDF document": ["pdf"], "SVG drawing": ["svg"] },
        });
        if (target) {
          await this.saveFigure(target, method, message.params);
        }
        return;
      }
    }
  }

  private placeFor(name: string): vscode.Uri {
    const folder = vscode.workspace.workspaceFolders?.[0]?.uri ?? vscode.Uri.file(this.herbie.saveDir);
    return vscode.Uri.joinPath(folder, name);
  }

  /** Show or copy the Python code that makes the same image. */
  private async python(params: object, copy: boolean) {
    try {
      const { code } = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: "Herbie: writing the Python code" },
        () => this.herbie.ask<{ code: string }>("python", { ...params, page: this.app.id }),
      );
      if (copy) {
        await vscode.env.clipboard.writeText(code);
        vscode.window.setStatusBarMessage("Python code copied", 2000);
        return;
      }
      const document = await vscode.workspace.openTextDocument({ language: "python", content: code });
      await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.Beside, preview: false });
    } catch (error) {
      void vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
    }
  }

  /** Draw a figure again, sharp enough to print, in the format of the file name. */
  private async saveFigure(target: vscode.Uri, method: string, params: object) {
    const format = /\.(png|pdf|svg)$/i.exec(target.path)?.[1]?.toLowerCase() ?? "png";
    try {
      await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: "Herbie: saving the figure" },
        async () => {
          const { image } = await this.herbie.ask<{ image: string }>(method, {
            ...params,
            format,
            dpi: 300,
          });
          await vscode.workspace.fs.writeFile(target, Buffer.from(image, "base64"));
        },
      );
    } catch (error) {
      vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
    }
  }

  /** Download many files. The user can go on with the page, or close it. */
  private async bulk(params: object, files: number, size: number | null) {
    const progress = (now: object | null) => this.post({ type: "bulk", progress: now });
    if (bulkRuns) {
      progress({ ended: true, error: "Another bulk download is still running. Wait for it, or stop it first." });
      return;
    }
    bulkRuns = true;
    try {
      const gigabytes = (size ?? 0) / 1e9;
      if (gigabytes > 10 || files > 2000) {
        const much = size === null ? "" : `, about ${Math.max(1, Math.round(gigabytes)).toLocaleString()} GB`;
        const go = await vscode.window.showWarningMessage(
          `Download ${files.toLocaleString()} files${much}?`,
          { modal: true, detail: `They go to ${this.herbie.saveDir}` },
          "Download",
        );
        if (!go) {
          progress(null);
          return;
        }
      }
      const result = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: "Herbie: bulk download", cancellable: true },
        async (notification, token) => {
          token.onCancellationRequested(() => void this.herbie.ask("stop", { what: "bulk" }).catch(() => undefined));
          let before = 0;
          return this.herbie.ask<BulkResult>("bulk", params, (event) => {
            const { done, total } = event as { done: number; total: number };
            if (done !== before) {
              notification.report({ message: `${done} of ${total} files`, increment: (100 * (done - before)) / total });
              before = done;
            }
            progress(event as object);
          });
        },
      );
      progress({ ended: true, result });
      const missing = result.failures ? `; ${result.failures.toLocaleString()} could not be downloaded` : "";
      const folder = vscode.Uri.file(result.folder || this.herbie.saveDir);
      // Not awaited, so that the next download does not wait for an answer.
      void vscode.window
        .showInformationMessage(
          `Herbie: ${result.saved.toLocaleString()} of ${result.total.toLocaleString()} files are downloaded${missing}.`,
          ...(result.saved ? ["Show in Folder"] : []),
        )
        .then((choice) => choice && vscode.commands.executeCommand("revealFileInOS", folder));
    } catch (error) {
      progress({ ended: true, error: text(error) });
      void vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
    } finally {
      bulkRuns = false;
    }
  }

  private async download(file: FileChoice, field?: Field) {
    const what = field ? `${field.variable} ${field.level}`.trim() : "the whole file";
    const title = `Herbie: ${file.model} ${file.run} F${String(file.step).padStart(3, "0")}, ${what}`;
    try {
      const path = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title, cancellable: true },
        (progress, token) =>
          this.herbie.download(file, field, token, (message) => progress.report({ message })),
      );
      this.post({ type: "downloaded", file, whole: field === undefined });
      const choice = await vscode.window.showInformationMessage(
        `Saved ${path}`,
        "Show in Folder",
        "Copy Path",
      );
      if (choice === "Show in Folder") {
        await vscode.commands.executeCommand("revealFileInOS", vscode.Uri.file(path));
      } else if (choice === "Copy Path") {
        await vscode.env.clipboard.writeText(path);
      }
    } catch (error) {
      if (error instanceof vscode.CancellationError) {
        return;
      }
      const choice = await vscode.window.showErrorMessage(`Herbie: ${text(error)}`, "Show Log");
      if (choice) {
        this.herbie.log.show();
      }
    }
  }
}

/** Whether files are being downloaded in bulk; also if the page was closed meanwhile. */
let bulkRuns = false;

function text(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
