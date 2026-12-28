import * as vscode from "vscode";
import type { Herbie } from "./herbie";
import { indexPage } from "./page";
import type { FileChoice } from "./protocol";

const SCHEME = "herbie-index";

/** The address of an index in the editor. It has all that is needed to read the index again. */
export const indexUri = (file: FileChoice, name: string) =>
  vscode.Uri.from({ scheme: SCHEME, path: `/${name}`, query: JSON.stringify(file) });

/** Shows the index of a GRIB file, as text that cannot be changed or as a table. */
export class Indexes implements vscode.TextDocumentContentProvider, vscode.Disposable {
  /** Indexes that were read a moment ago, until the editor asks for them. */
  private readonly texts = new Map<string, string>();
  private readonly registration = vscode.workspace.registerTextDocumentContentProvider(SCHEME, this);

  /** The tables that are open, by their file. */
  private readonly tables = new Map<string, vscode.WebviewPanel>();

  constructor(
    private readonly herbie: Herbie,
    private readonly media: vscode.Uri,
  ) {}

  dispose() {
    this.registration.dispose();
    for (const table of this.tables.values()) {
      table.dispose();
    }
  }

  async provideTextDocumentContent(uri: vscode.Uri): Promise<string> {
    const key = uri.toString();
    const text = this.texts.get(key) ?? (await this.read(JSON.parse(uri.query))).text;
    this.texts.delete(key);
    return text;
  }

  async show(file: FileChoice) {
    try {
      const { name, text } = await vscode.window.withProgress(
        { location: vscode.ProgressLocation.Notification, title: "Herbie: reading the index" },
        () => this.read(file),
      );
      const uri = indexUri(file, name);
      this.texts.set(uri.toString(), text);
      const document = await vscode.workspace.openTextDocument(uri);
      this.texts.delete(uri.toString()); // It was open already.
      await vscode.window.showTextDocument(document, { viewColumn: vscode.ViewColumn.Beside, preview: false });
    } catch (error) {
      void vscode.window.showErrorMessage(`Herbie: ${error instanceof Error ? error.message : String(error)}`);
    }
  }

  /** Show what is in a file in a tab of its own, to search and to sort. */
  async showTable(file: FileChoice) {
    const key = JSON.stringify(file);
    const open = this.tables.get(key);
    if (open) {
      open.reveal();
      return;
    }
    const title = `${file.model} ${file.run} UTC F${String(file.step).padStart(3, "0")}`;
    const panel = vscode.window.createWebviewPanel("herbieIndex", `Index of ${title}`, vscode.ViewColumn.Beside, {
      enableScripts: true,
      retainContextWhenHidden: true,
      localResourceRoots: [this.media],
    });
    this.tables.set(key, panel);
    panel.onDidDispose(() => this.tables.delete(key));
    panel.iconPath = vscode.Uri.joinPath(this.media, "icon.png");
    panel.webview.onDidReceiveMessage(async (message: { type: "ready" | "raw" }) => {
      if (message.type === "raw") {
        return this.show(file);
      }
      try {
        const index = await this.herbie.ask<object>("indexTable", { ...file });
        await panel.webview.postMessage({ type: "index", index: { title, ...index } });
      } catch (error) {
        panel.dispose();
        void vscode.window.showErrorMessage(`Herbie: ${error instanceof Error ? error.message : String(error)}`);
      }
    });
    panel.webview.html = indexPage(panel.webview, this.media);
  }

  private read(file: FileChoice) {
    return this.herbie.ask<{ name: string; text: string }>("indexText", { ...file });
  }
}
