import * as vscode from "vscode";
import { APPS, appOf } from "./apps";
import type { Herbie } from "./herbie";
import { page } from "./page";
import type { Pins } from "./pins";
import { StartError } from "./server";

type Message =
  | { type: "ready" }
  | { type: "open"; model: string }
  | { type: "openApp"; app: string }
  | { type: "pin" | "pinApp"; name: string; pinned: boolean }
  | { type: "command"; name: string };

const COMMANDS = new Set(["installUv", "restart", "showLog", "choosePath", "useReleased"]);

/**
 * The searchable lists of applications and models in the side bar.
 *
 * It is a page because the lists of VS Code cannot have a search box.
 */
export class Sidebar implements vscode.WebviewViewProvider {
  private view?: vscode.WebviewView;
  private loads = 0;

  constructor(
    private readonly media: vscode.Uri,
    private readonly herbie: Herbie,
    private readonly pins: Pins,
    private readonly appPins: Pins,
  ) {
    herbie.onDidChange(() => this.load());
    herbie.onDidStart(() => this.showVersion());
    herbie.onProgress((text) => this.post({ type: "starting", text }));
    pins.onDidChange(() => this.post({ type: "pinned", names: pins.names }));
    appPins.onDidChange(() => this.showApps());
  }

  resolveWebviewView(view: vscode.WebviewView) {
    this.view = view;
    view.webview.options = { enableScripts: true, localResourceRoots: [this.media] };
    view.webview.onDidReceiveMessage((message: Message) => this.receive(message));
    view.onDidDispose(() => {
      if (this.view === view) {
        this.view = undefined;
      }
    });
    view.webview.html = page(view.webview, this.media, {
      style: "sidebar.css",
      scripts: ["el.js", "sidebar.js"],
      body: () => `<main id="app"></main>`,
    });
    this.showVersion();
  }

  /** Show the version of Herbie next to the title of the list. */
  private showVersion() {
    if (this.view && this.herbie.version) {
      this.view.description = `Herbie ${this.herbie.version}`;
    }
  }

  private showApps() {
    this.post({ type: "apps", apps: APPS, pinned: this.appPins.names });
  }

  private post(message: object) {
    void this.view?.webview.postMessage(message);
  }

  private async load() {
    if (!this.view) {
      return; // Herbie starts when the list is shown.
    }
    const load = ++this.loads;
    this.post({ type: "starting", text: "" });
    try {
      const models = await this.herbie.models();
      if (load === this.loads) {
        this.post({ type: "models", models, pinned: this.pins.names });
      }
    } catch (error) {
      this.herbie.log.error(String(error));
      if (load === this.loads) {
        this.post({ type: "failed", noUv: error instanceof StartError && error.reason === "no-uvx" });
      }
    }
  }

  private async receive(message: Message) {
    switch (message.type) {
      case "ready":
        this.showApps(); // Before Herbie has started, which can take a while.
        return this.load();
      case "open":
        await vscode.commands.executeCommand("herbie.open", message.model);
        return;
      case "openApp": {
        const app = appOf(message.app);
        if (app) {
          await vscode.commands.executeCommand(`herbie.${app.command}`);
        }
        return;
      }
      case "pin":
        return this.pins.set(message.name, message.pinned);
      case "pinApp":
        return this.appPins.set(message.name, message.pinned);
      case "command":
        if (COMMANDS.has(message.name)) {
          await vscode.commands.executeCommand(`herbie.${message.name}`);
        }
        return;
    }
  }
}
