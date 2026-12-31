import * as vscode from "vscode";
import { APPS, appOf, type App, type AppId, type Point, type Shared, type Start } from "./apps";
import type { Herbie } from "./herbie";
import type { Indexes } from "./indexes";
import { appPage } from "./page";
import type { Pins } from "./pins";
import type { Places } from "./places";
import { type Field, type FileChoice, METHODS } from "./protocol";
import { StartError } from "./server";
import type { Store } from "./store";
import { productsOf } from "./uvx";

type Message =
  | { type: "ready" }
  | { type: "ask"; id: number; method: string; params: object }
  | { type: "download" | "copyCommand"; file: FileChoice; field?: Field }
  | { type: "copy" | "open" | "terminal"; text: string }
  | { type: "bulk"; params: object; files: number; size: number | null }
  | { type: "stopBulk" | "movieMemory" }
  | { type: "command"; name: string }
  | { type: "remember"; shared: Shared; own: object }
  | ({ type: "openApp"; app: string } & Start)
  | { type: "pin"; name: string; pinned: boolean }
  | { type: "pinFields"; names: string[] }
  | { type: "savePlace" | "forgetPlace"; place: Point }
  | { type: "units"; units: Record<string, string> }
  | { type: "saveFigure"; params: object; name: string; method: string; format: string; dpi: number }
  | ({ type: "saveMovie" } & Movie)
  | { type: "openIndex" | "indexTable"; file: FileChoice }
  | { type: "python"; params: object; copy: boolean; wrong: string }
  | { type: "showCode"; text: string }
  | { type: "fetch"; params: object; joined: boolean; name: string; files: number; size: number | null }
  | { type: "saveText"; text: string; name: string };

/** The images of a movie, as files or as one GIF or MP4. */
interface Movie {
  method: string;
  params: object;
  format: string;
  dpi: number;
  fps: number;
  name: string;
  /** Run, lead time and name of each. */
  frames: [string, number, string][];
}

/** What the page tells VS Code about an image, for the menu of a right click. */
export interface ImageMenu {
  app: AppId;
  image: string;
  /** The value under the mouse, and its latitude and longitude. */
  value?: string;
  place?: string;
}

/** What the page tells VS Code about a box of the grid. */
export interface FieldMenu {
  app: App["id"];
  /** The name of the item for its pin, and its place in the list. */
  key: string;
  at: number;
}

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
/** Images per second of a movie that is saved. The settings can hold anything. */
function frameRate(): number {
  const rate = Number(vscode.workspace.getConfiguration("herbie").get("movieFrameRate"));
  return rate > 0 ? Math.min(30, Math.max(0.5, rate)) : 2;
}

/** How many bytes the loaded maps of a page may take. */
function movieMemory(): number {
  const size = Number(vscode.workspace.getConfiguration("herbie").get("movieMemory"));
  return (size > 0 ? Math.min(32, Math.max(0.5, size)) : 2.5) * 1e9;
}

/** Formats of an image, and of a movie. */
const IMAGES: Record<string, string> = { png: "PNG image", pdf: "PDF document", svg: "SVG drawing" };
const MOVIES: Record<string, string> = { gif: "GIF movie", mp4: "MP4 video" };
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
  /** The commands that the page has shown, with their words. Only these can run in the terminal. */
  private readonly commands = new Map<string, string[][]>();
  /** What the page begins with; it goes there with the first list of models. */
  private start?: Start;
  /** What this page shows of the things that the applications have in common. */
  private mine: Shared = {};

  /** Show an application, with something from another one if there is a `start`. */
  static show(context: vscode.ExtensionContext, memory: Store, herbie: Herbie, pins: Pins, fieldPins: Pins, places: Places, app: App, start?: Start) {
    Panel.shared ??= memory.get<Shared>(SHARED, {});
    const panel = Panel.open.get(app.id);
    if (!panel) {
      const shared = { ...Panel.shared, ...start?.shared };
      Panel.open.set(app.id, new Panel(context, memory, herbie, pins, fieldPins, places, app, { ...start, shared }));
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

  /** Let the user download what an image is made of. */
  static data(menu: ImageMenu | undefined) {
    if (menu) {
      Panel.open.get(menu.app)?.post({ type: "data", image: menu.image });
    }
  }

  /** Let the user save an image, or the movie that it belongs to. */
  static save(menu: ImageMenu | undefined) {
    if (menu) {
      Panel.open.get(menu.app)?.post({ type: "save", image: menu.image });
    }
  }

  /** Ask the page which variable of its menu that is. It answers with the message `then`. */
  static fieldOf(menu: FieldMenu | undefined, then: "download" | "copyCommand") {
    if (menu) {
      Panel.open.get(menu.app)?.post({ type: "fieldOf", key: menu.key, at: menu.at, then });
    }
  }

  /** Shows the index of a file in the editor. */
  static indexes: Indexes;

  /** Hide a file in the movies of a page, or show it again. */
  static hideFrame(menu: FileMenu | undefined, hide: boolean) {
    if (menu) {
      Panel.open.get(menu.app)?.post({ type: "hideFrame", frame: { run: menu.run, step: menu.step }, hide });
    }
  }

  /** Show all files in the movies of a page again. */
  static showAllFrames(menu: FileMenu | undefined) {
    if (menu) {
      Panel.open.get(menu.app)?.post({ type: "hideFrame", frame: null, hide: false });
    }
  }

  /** Ask the page which file a box of its grid is. It answers with the message `then`. */
  static fileOf(menu: FileMenu | undefined, then: "openIndex" | "indexTable" | "download") {
    if (menu) {
      Panel.open.get(menu.app)?.post({ type: "fileOf", run: menu.run, step: menu.step, then });
    }
  }

  private readonly panel: vscode.WebviewPanel;

  private constructor(
    private readonly context: vscode.ExtensionContext,
    private readonly memory: Store,
    private readonly herbie: Herbie,
    private readonly pins: Pins,
    private readonly fieldPins: Pins,
    private readonly places: Places,
    private readonly app: App,
    start: Start,
  ) {
    this.start = start;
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
          this.post({ type: "saveDir" });
        }
        if (event.affectsConfiguration("herbie.movieFrameRate")) {
          this.post({ type: "frameRate", rate: frameRate() });
        }
        if (event.affectsConfiguration("herbie.movieMemory")) {
          this.post({ type: "movieMemory", bytes: movieMemory() });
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
          ...{ type: "models", models, frameRate: frameRate(), movieMemory: movieMemory() },
          ...{ apps: APPS, start: this.start, own: this.memory.get(own(this.app.id), {}) },
          ...{ units: this.memory.get(UNITS, {}), pinnedFields: this.fieldPins.chosen },
          places: this.places.all,
          ...{ pinned: this.pins.names },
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

  /** Return commands as text, a line for each, and remember them for the terminal. */
  private commandOf(commands: string[][] | null): string {
    const lines = commands?.map((words) => this.herbie.commandText(words)).join("\n") ?? "";
    if (commands && lines) {
      this.commands.set(lines, commands);
    }
    return lines;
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
            plan.command = this.commandOf(plan.words && [plan.words]);
          }
          if (method === "dataPlan") {
            const { separate, joined } = result as DataPlan;
            for (const part of [separate, joined]) {
              part.command = this.commandOf(part.words);
            }
          }
          this.post({ type: "answer", id, result });
        } catch (error) {
          this.post({ type: "answer", id, error: text(error) });
        }
        return;
      }
      case "download": {
        const file = message.field ? message.file : await oneProduct(message.file, "download");
        return file && this.download(file, message.field);
      }
      case "bulk":
        return this.bulk(message.params, message.files, message.size);
      case "stopBulk":
        await this.herbie.ask("stop", { what: "bulk" });
        return;
      case "copyCommand": {
        const file = message.field ? message.file : await oneProduct(message.file, "download");
        if (!file) {
          return;
        }
        try {
          await vscode.env.clipboard.writeText(this.herbie.downloadText(file, message.field));
          vscode.window.setStatusBarMessage("Command copied", 2000);
        } catch (error) {
          void vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
        }
        return;
      }
      case "remember":
        this.mine = message.shared;
        this.share(message.shared);
        await this.memory.update(own(this.app.id), message.own);
        return;
      case "openApp": {
        const { app: id, shared, at, point } = message;
        const app = appOf(id);
        if (app) {
          Panel.show(this.context, this.memory, this.herbie, this.pins, this.fieldPins, this.places, app, { shared, at, point });
        }
        return;
      }
      case "movieMemory":
        await vscode.commands.executeCommand("workbench.action.openSettings", "herbie.movieMemory");
        return;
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
      case "terminal": {
        const commands = this.commands.get(message.text);
        if (commands) {
          try {
            this.herbie.runInTerminal(commands);
          } catch (error) {
            void vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
          }
        }
        return;
      }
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
      case "openIndex": {
        const file = await oneProduct(message.file, "look at");
        return file && Panel.indexes.show(file);
      }
      case "indexTable": {
        const file = await oneProduct(message.file, "look at");
        return file && Panel.indexes.showTable(file);
      }
      case "python":
        if (message.wrong) {
          void vscode.window.showErrorMessage(`Herbie: ${message.wrong}`);
          return;
        }
        return this.python(message.params, message.copy);
      case "showCode":
        return this.showCode(message.text);
      case "fetch":
        return this.fetch(message.params, message.joined, message.name, message.files, message.size);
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
        const { method, format, name, params, dpi } = message;
        const kind = IMAGES[format];
        if (!FIGURES.has(method) || !kind) {
          return;
        }
        const target = await vscode.window.showSaveDialog({
          defaultUri: this.placeFor(`${name}.${format}`),
          filters: { [kind]: [format] },
        });
        if (target) {
          await this.saveFigure(target, method, params, format, dpi);
        }
        return;
      }
      case "saveMovie":
        return this.saveMovie(message);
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
      await this.showCode(code);
    } catch (error) {
      void vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
    }
  }

  /** Open Python code in a new editor tab. */
  private async showCode(content: string) {
    const document = await vscode.workspace.openTextDocument({ language: "python", content });
    await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.Beside, preview: false });
  }

  /** Download the fields of an image or a movie, each file alone or all joined into one. */
  private async fetch(params: object, joined: boolean, name: string, files: number, size: number | null) {
    const target = joined
      ? await vscode.window.showSaveDialog({ defaultUri: this.placeFor(name), filters: { "GRIB2 file": ["grib2"] } })
      : undefined;
    if (joined && !target) {
      return;
    }
    // Each download is a job of its own, so that a new one does not stop it.
    const page = `fetch ${++fetches}`;
    const much = size === null ? "" : `, about ${Math.max(1, Math.round(size / 1e6)).toLocaleString()} MB`;
    try {
      const { saved, total, path } = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: "Herbie: downloading data", cancellable: true },
        (progress, token) => {
          progress.report({ message: `${files.toLocaleString()} ${files === 1 ? "file" : "files"}${much}` });
          token.onCancellationRequested(() => void this.herbie.ask("stop", { what: "fetch", page }).catch(() => undefined));
          let before = 0;
          return this.herbie.ask<FetchResult>("fetch", { ...params, page, target: target?.fsPath }, (event) => {
            const { done, total } = event as { done: number; total: number };
            progress.report({ message: `${done} of ${total} files`, increment: (100 * (done - before)) / total });
            before = done;
          });
        },
      );
      if (!path) {
        return; // It was stopped.
      }
      const said = joined
        ? `Herbie: ${path.split(/[\\/]/).pop()} is saved.`
        : `Herbie: ${saved.toLocaleString()} of ${total.toLocaleString()} files are downloaded.`;
      if (await vscode.window.showInformationMessage(said, "Show in Folder")) {
        await vscode.commands.executeCommand("revealFileInOS", vscode.Uri.file(path));
      }
    } catch (error) {
      void vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
    }
  }

  /** Draw all images of a movie, and save them in a new folder or as one file. */
  private async saveMovie({ method, params, format, dpi, fps, name, frames }: Movie) {
    const isFiles = format in IMAGES;
    const kind = MOVIES[format];
    if (!FIGURES.has(method) || !(isFiles || kind)) {
      return;
    }
    const target = kind
      ? await vscode.window.showSaveDialog({ defaultUri: this.placeFor(`${name}.${format}`), filters: { [kind]: [format] } })
      : (
          await vscode.window.showOpenDialog({
            title: "Choose where the new folder with the images goes",
            openLabel: "Save Here",
            defaultUri: this.placeFor(""),
            ...{ canSelectFiles: false, canSelectFolders: true },
          })
        )?.[0];
    if (!target) {
      return;
    }
    // Each movie is a job of its own, so that a new one does not stop it.
    const page = `movie ${++fetches}`;
    try {
      const { saved, left, path } = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: isFiles ? "Herbie: saving the images" : "Herbie: making the movie", cancellable: true },
        (progress, token) => {
          token.onCancellationRequested(() => void this.herbie.ask("stop", { what: "movie", page }).catch(() => undefined));
          let before = 0;
          const wish = { method, params, format, dpi, fps, name, frames, page, target: target.fsPath };
          return this.herbie.ask<{ saved: number; left: number; path: string }>("movie", wish, (event) => {
            const { done, total, note } = event as { done: number; total: number; note?: string };
            progress.report({ message: note ?? `${done} of ${total} images`, increment: (100 * (done - before)) / total });
            before = done;
          });
        },
      );
      if (path) {
        const missing = left ? ` ${left.toLocaleString()} without data ${left === 1 ? "is" : "are"} left out.` : "";
        await this.offer(vscode.Uri.file(path), isFiles ? "" : format, isFiles ? `${saved.toLocaleString()} images are saved.${missing}` : `${missing}`);
      }
    } catch (error) {
      void vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
    }
  }

  /** Draw a figure again, in the format and as sharp as the user wants it. */
  private async saveFigure(target: vscode.Uri, method: string, params: object, format: string, dpi: number) {
    try {
      await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: "Herbie: saving the figure" },
        async () => {
          const { image } = await this.herbie.ask<{ image: string }>(method, {
            ...params,
            format,
            dpi,
          });
          await vscode.workspace.fs.writeFile(target, Buffer.from(image, "base64"));
        },
      );
      void this.offer(target, format);
    } catch (error) {
      vscode.window.showErrorMessage(`Herbie: ${text(error)}`);
    }
  }

  /** Say where the figure is, and open it if the user wants to see it. */
  private async offer(target: vscode.Uri, format: string, said = "") {
    const [open, folder] = ["Open", "Show in Folder"];
    const name = target.path.split("/").pop();
    // Without a format, it is a folder.
    const words = format ? `${name} is saved.${said}` : said;
    const answer = await vscode.window.showInformationMessage(`Herbie: ${words}`, ...(format ? [open, folder] : [folder]));
    if (answer === folder) {
      await vscode.commands.executeCommand("revealFileInOS", target);
    } else if (answer === open && ["png", "gif", "mp4"].includes(format)) {
      await vscode.commands.executeCommand("vscode.open", target, vscode.ViewColumn.Beside);
    } else if (answer === open) {
      await vscode.env.openExternal(target); // VS Code shows only the text of an SVG, and no PDF.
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

/** Ask which file is meant, if several products are used together. */
async function oneProduct(file: FileChoice, verb: string): Promise<FileChoice | undefined> {
  const products = productsOf(file);
  if (products.length === 0) {
    return file;
  }
  const product = await vscode.window.showQuickPick(products, {
    title: `${file.model} ${file.run} F${String(file.step).padStart(3, "0")}`,
    placeHolder: `Choose the product to ${verb}. Each one is a file of its own.`,
  });
  return product === undefined ? undefined : { ...file, options: { ...file.options, product } };
}

/** How the data of an image can be downloaded: the words of each command, and its text. */
interface DataPlan {
  separate: { words: string[][] | null; command?: string };
  joined: { words: string[][] | null; command?: string };
}

/** What was downloaded, and where the first file is; empty if the user has stopped it. */
interface FetchResult {
  saved: number;
  total: number;
  path: string;
}

/** How many downloads of the data of images there were. */
let fetches = 0;

/** Whether files are being downloaded in bulk; also if the page was closed meanwhile. */
let bulkRuns = false;

function text(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
