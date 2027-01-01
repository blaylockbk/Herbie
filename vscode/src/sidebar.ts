import * as vscode from "vscode";
import { APPS, appOf } from "./apps";
import type { Herbie } from "./herbie";
import { sidebarPage } from "./page";
import { Panel } from "./panel";
import type { Pins } from "./pins";
import { StartError } from "./server";
import type { Store } from "./store";

type Message =
  | { type: "ready" }
  | { type: "openApp"; app: string }
  | { type: "pinApp"; name: string; pinned: boolean }
  | { type: "closePreview" }
  | { type: "command"; name: string };

const COMMANDS = new Set(["chooseSaveDirectory", "installUv", "restart", "showLog", "choosePath", "useReleased"]);

/** Key that says that the user has been here before. */
const VISITED = "visited";

/** Key that says that the user has closed the note about the preview. */
const PREVIEW_CLOSED = "previewClosed";

/**
 * The list of applications in the side bar.
 *
 * It also starts Herbie, so that it is ready when an application opens.
 */
export class Sidebar implements vscode.WebviewViewProvider {
  private view?: vscode.WebviewView;
  private loads = 0;

  constructor(
    private readonly media: vscode.Uri,
    private readonly herbie: Herbie,
    private readonly appPins: Pins,
    private readonly memory: Store,
    private readonly version: string,
  ) {
    herbie.onDidChange(() => this.load());
    herbie.onDidStart(() => this.showAbout());
    herbie.onProgress((text) => this.post({ type: "starting", text }));
    appPins.onDidChange(() => this.showApps());
    Panel.onDidChangeOpen(() => this.showTabs());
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
    view.webview.html = sidebarPage(view.webview, this.media, !this.memory.get(PREVIEW_CLOSED));
  }

  /** Show the versions and the download folder below the list. */
  showAbout() {
    const { version, saveDir } = this.herbie;
    this.post({ type: "about", herbie: version, extension: this.version, saveDir });
  }

  private showApps() {
    this.post({ type: "apps", apps: APPS, pinned: this.appPins.names });
  }

  /** Mark the applications that have a tab. */
  private showTabs() {
    this.post({ type: "tabs", ...Panel.tabs });
  }

  /** The first time that somebody opens Herbie, show a map and not only the list. */
  private async welcome() {
    if (this.memory.get(VISITED)) {
      return;
    }
    await this.memory.update(VISITED, true);
    if (!Panel.tabs.open.length) {
      await vscode.commands.executeCommand(`herbie.${APPS[0].command}`);
    }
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
      await this.herbie.models();
      if (load === this.loads) {
        this.post({ type: "started" });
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
        this.showTabs();
        this.showAbout();
        void this.welcome();
        return this.load();
      case "openApp": {
        const app = appOf(message.app);
        if (app) {
          await vscode.commands.executeCommand(`herbie.${app.command}`);
        }
        return;
      }
      case "pinApp":
        return this.appPins.set(message.name, message.pinned);
      case "closePreview":
        return this.memory.update(PREVIEW_CLOSED, true);
      case "command":
        if (COMMANDS.has(message.name)) {
          await vscode.commands.executeCommand(`herbie.${message.name}`);
        }
        return;
    }
  }
}
