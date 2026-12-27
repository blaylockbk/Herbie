import * as vscode from "vscode";
import type { Herbie } from "./herbie";
import type { FileChoice } from "./protocol";

const SCHEME = "herbie-index";

/** The address of an index in the editor. It has all that is needed to read the index again. */
export const indexUri = (file: FileChoice, name: string) =>
  vscode.Uri.from({ scheme: SCHEME, path: `/${name}`, query: JSON.stringify(file) });

/** Shows the index of a GRIB file as text that cannot be changed. */
export class Indexes implements vscode.TextDocumentContentProvider, vscode.Disposable {
  /** Indexes that were read a moment ago, until the editor asks for them. */
  private readonly texts = new Map<string, string>();
  private readonly registration = vscode.workspace.registerTextDocumentContentProvider(SCHEME, this);

  constructor(private readonly herbie: Herbie) {}

  dispose() {
    this.registration.dispose();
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

  private read(file: FileChoice) {
    return this.herbie.ask<{ name: string; text: string }>("indexText", { ...file });
  }
}
