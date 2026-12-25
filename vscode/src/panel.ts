import * as vscode from "vscode";
import type { Herbie } from "./herbie";
import { page } from "./page";
import type { Pins } from "./pins";
import type { Field, FileChoice } from "./protocol";
import { StartError } from "./server";

type Message =
  | { type: "ready" }
  | { type: "ask"; id: number; method: string; params: object }
  | { type: "download" | "copyCommand"; file: FileChoice; field?: Field }
  | { type: "copy" | "open"; text: string }
  | { type: "command"; name: string }
  | { type: "units"; units: Record<string, string> }
  | { type: "saveFigure"; params: object; name: string; method?: string }
  | { type: "saveText"; text: string; name: string };

/** What the page may ask of Herbie. */
const METHODS = new Set([
  ...["grid", "describe", "check", "inventory"],
  ...["figure", "values", "base", "land", "contours", "barbs", "colorMaps"],
  ...["begin", "plan", "series", "moment", "sounding", "fires", "stop"],
]);
/** What draws a figure that can be saved. */
const FIGURES = new Set(["figure", "seriesFigure", "sounding"]);
const COMMANDS = new Set(["chooseSaveDirectory", "useLocalHerbie", "installUv", "restart", "showLog"]);

/** Key of the units that the user has chosen, which are kept between sessions. */
export const UNITS = "units";

/** The page with the grid of runs and lead times. */
export class Panel {
  private static current?: Panel;
  private readonly disposables: vscode.Disposable[] = [];
  private loads = 0;

  static show(context: vscode.ExtensionContext, herbie: Herbie, pins: Pins, model?: string): Panel {
    if (Panel.current) {
      Panel.current.panel.reveal();
      if (model) {
        Panel.current.post({ type: "select", model });
      }
    } else {
      Panel.current = new Panel(context, herbie, pins, model);
    }
    return Panel.current;
  }

  private readonly panel: vscode.WebviewPanel;
  private readonly version: string;
  private readonly memory: vscode.Memento;

  private constructor(
    context: vscode.ExtensionContext,
    private readonly herbie: Herbie,
    private readonly pins: Pins,
    private model?: string,
  ) {
    this.memory = context.globalState;
    this.version = context.extension.packageJSON.version;
    const media = vscode.Uri.joinPath(context.extensionUri, "media");
    this.panel = vscode.window.createWebviewPanel("herbie", "Herbie", vscode.ViewColumn.Active, {
      enableScripts: true,
      retainContextWhenHidden: true,
      localResourceRoots: [media],
    });
    this.panel.iconPath = vscode.Uri.joinPath(media, "icon.png");
    this.panel.webview.html = page(this.panel.webview, media, {
      style: "style.css",
      scripts: ["el.js", "map.js", "preview.js", "points.js", "main.js"],
      body: (uri) => `<header>
  <img class="logo on-dark" src="${uri("logo", "herbie-dark-mode.svg")}" alt="Herbie">
  <img class="logo on-light" src="${uri("logo", "herbie-light-mode.svg")}" alt="Herbie">
  <div class="versions">
    <button id="folder" class="link" title="Choose the download folder"></button>
    <span id="version" class="dim"></span>
  </div>
</header>
<main id="app"></main>`,
    });
    this.disposables.push(
      this.panel.webview.onDidReceiveMessage((message: Message) => this.receive(message)),
      this.panel.onDidDispose(() => this.dispose()),
      herbie.onDidChange(() => this.load()),
      herbie.onProgress((text) => this.post({ type: "starting", text })),
      vscode.workspace.onDidChangeConfiguration((event) => {
        if (event.affectsConfiguration("herbie.saveDirectory")) {
          this.post({ type: "saveDir", path: herbie.saveDir });
        }
      }),
      pins.onDidChange(() => this.post({ type: "pinned", names: pins.names })),
    );
  }

  private dispose() {
    Panel.current = undefined;
    for (const item of this.disposables) {
      item.dispose();
    }
  }

  private post(message: object) {
    void this.panel.webview.postMessage(message);
  }

  private async load() {
    const load = ++this.loads;
    this.post({ type: "starting", text: "" });
    try {
      const models = await this.herbie.models();
      if (load === this.loads) {
        this.post({
          ...{ type: "models", models, selected: this.model, saveDir: this.herbie.saveDir },
          units: this.memory.get(UNITS, {}),
          ...{ pinned: this.pins.names, version: this.herbie.version, extension: this.version },
        });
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
          const result = await this.herbie.ask(method, params, (event) =>
            this.post({ type: "event", id, event }),
          );
          this.post({ type: "answer", id, result });
        } catch (error) {
          this.post({ type: "answer", id, error: text(error) });
        }
        return;
      }
      case "download":
        return this.download(message.file, message.field);
      case "copyCommand":
        await vscode.env.clipboard.writeText(this.herbie.downloadText(message.file, message.field));
        vscode.window.setStatusBarMessage("Command copied", 2000);
        return;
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

function text(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
