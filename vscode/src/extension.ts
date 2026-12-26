import * as vscode from "vscode";
import { APPS } from "./apps";
import { Herbie } from "./herbie";
import { Panel, UNITS } from "./panel";
import { Pins } from "./pins";
import { Places } from "./places";
import { Sidebar } from "./sidebar";
import { herbieSource } from "./uvx";

/** Where people learn how to install uv. */
const INSTALL_UV = "https://docs.astral.sh/uv/getting-started/installation/";

export function activate(context: vscode.ExtensionContext) {
  const log = vscode.window.createOutputChannel("Herbie", { log: true });
  const herbie = new Herbie(context.extensionUri, log);
  const pins = new Pins(context.globalState);
  const appPins = new Pins(context.globalState, Pins.apps);
  const fieldPins = new Pins(context.globalState, Pins.fields);
  const places = new Places(context.globalState);
  context.globalState.setKeysForSync([Pins.models, Pins.apps, Pins.fields, Places.key, UNITS]);
  const settings = () => vscode.workspace.getConfiguration("herbie");

  const chooseFolder = async (title: string, start?: string) => {
    const [folder] =
      (await vscode.window.showOpenDialog({
        title,
        openLabel: "Use This Folder",
        canSelectFiles: false,
        canSelectFolders: true,
        defaultUri: start ? vscode.Uri.file(start) : undefined,
      })) ?? [];
    return folder?.fsPath;
  };

  const commands: Record<string, (...words: never[]) => unknown> = {
    ...Object.fromEntries(
      APPS.map((app) => [
        app.command,
        (model?: string) => Panel.show(context, herbie, pins, fieldPins, places, app, model ? { shared: { model } } : undefined),
      ]),
    ),
    chooseSaveDirectory: async () => {
      const folder = await chooseFolder("Folder for Downloads", herbie.saveDir);
      if (folder) {
        await settings().update("saveDirectory", folder, vscode.ConfigurationTarget.Global);
      }
    },
    choosePath: async () => {
      const folder = await chooseFolder("Python Environment With Herbie, or Copy of the Herbie Repository");
      if (folder === undefined) {
        return;
      }
      try {
        herbieSource(folder);
      } catch (error) {
        void vscode.window.showErrorMessage((error as Error).message);
        return;
      }
      await settings().update("path", folder, vscode.ConfigurationTarget.Global);
    },
    useReleased: () => settings().update("path", undefined, vscode.ConfigurationTarget.Global),
    installUv: () => vscode.env.openExternal(vscode.Uri.parse(INSTALL_UV)),
    restart: () => herbie.restart(),
    showLog: () => log.show(),
    openGitHub: () => vscode.env.openExternal(vscode.Uri.parse("https://github.com/blaylockbk/Herbie")),
    acknowledgments: () =>
      vscode.commands.executeCommand(
        "markdown.showPreview",
        vscode.Uri.joinPath(context.extensionUri, "ACKNOWLEDGMENTS.md"),
      ),
  };

  const media = vscode.Uri.joinPath(context.extensionUri, "media");
  const sidebar = new Sidebar(media, herbie, appPins);
  context.subscriptions.push(
    log,
    herbie,
    vscode.window.registerWebviewViewProvider("herbie.models", sidebar),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration("herbie.path") || event.affectsConfiguration("herbie.uvxPath")) {
        herbie.restart();
      }
    }),
    ...Object.entries(commands).map(([name, run]) =>
      vscode.commands.registerCommand(`herbie.${name}`, run),
    ),
  );
  return { herbie, pins, fieldPins, places }; // For the test.
}
