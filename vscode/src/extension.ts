import * as vscode from "vscode";
import { APPS } from "./apps";
import { Herbie } from "./herbie";
import { Indexes } from "./indexes";
import { type FieldMenu, type FileMenu, type ImageMenu, Panel, UNITS } from "./panel";
import { Pins } from "./pins";
import { Places } from "./places";
import { Sidebar } from "./sidebar";
import { Store } from "./store";
import { herbieSource } from "./uvx";

/** Where people learn how to install uv. */
const INSTALL_UV = "https://docs.astral.sh/uv/getting-started/installation/";

/** Show a text file of the extension. */
const showPage = (context: vscode.ExtensionContext, name: string) =>
  vscode.commands.executeCommand("markdown.showPreview", vscode.Uri.joinPath(context.extensionUri, name));

export function activate(context: vscode.ExtensionContext) {
  const log = vscode.window.createOutputChannel("Herbie", { log: true });
  const herbie = new Herbie(context.extensionUri, log);
  const store = new Store(context.globalState);
  const pins = new Pins(store);
  const appPins = new Pins(store, Pins.apps);
  const fieldPins = new Pins(store, Pins.fields);
  const places = new Places(store);
  context.globalState.setKeysForSync([Pins.models, Pins.apps, Pins.fields, Places.key, UNITS]);
  const isReady = (is: boolean) => vscode.commands.executeCommand("setContext", "herbie.isReady", is);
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
        (model?: string) => Panel.show(context, store, herbie, pins, fieldPins, places, app, model ? { shared: { model } } : undefined),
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
    // From the menu of an image, which says which one it is.
    viewPython: (image?: ImageMenu) => Panel.python(image, false),
    copyPython: (image?: ImageMenu) => Panel.python(image, true),
    downloadData: (image?: ImageMenu) => Panel.data(image),
    saveFigure: (image?: ImageMenu) => Panel.save(image),
    // What is under the mouse, on a map or a plot.
    copyValue: (image?: ImageMenu) => copy(image?.value),
    copyPlace: (image?: ImageMenu) => copy(image?.place),
    // From the menu of a box in the grid.
    openIndex: (box?: FileMenu) => Panel.fileOf(box, "openIndex"),
    indexTable: (box?: FileMenu) => Panel.fileOf(box, "indexTable"),
    downloadFile: (box?: FileMenu) => Panel.fileOf(box, "download"),
    // From the menu of a box of a movie.
    hideFrame: (box?: FileMenu) => Panel.hideFrame(box, true),
    showFrame: (box?: FileMenu) => Panel.hideFrame(box, false),
    showAllFrames: (box?: FileMenu) => Panel.showAllFrames(box),
    // From the menu of a variable.
    downloadField: (item?: FieldMenu) => Panel.fieldOf(item, "download"),
    copyField: (item?: FieldMenu) => Panel.fieldOf(item, "copyCommand"),
    walkthrough: async () => {
      // VS Code only ticks a step if its condition becomes true while it knows the walkthrough.
      await isReady(false);
      await vscode.commands.executeCommand("workbench.action.openWalkthrough", `${context.extension.id}#start`, false);
      await isReady(Boolean(herbie.version));
    },
    about: () => showPage(context, "ABOUT.md"),
    acknowledgments: () => showPage(context, "ACKNOWLEDGMENTS.md"),
  };

  const media = vscode.Uri.joinPath(context.extensionUri, "media");
  const indexes = new Indexes(herbie, media);
  Panel.indexes = indexes;
  const sidebar = new Sidebar(media, herbie, appPins, store, context.extension.packageJSON.version);
  // The first step of the walkthrough is done when Herbie runs.
  herbie.onDidStart(() => void isReady(true));
  context.subscriptions.push(
    log,
    herbie,
    indexes,
    vscode.window.registerWebviewViewProvider("herbie.models", sidebar),
    vscode.workspace.onDidChangeConfiguration((event) => {
      if (event.affectsConfiguration("herbie.path") || event.affectsConfiguration("herbie.uvxPath")) {
        herbie.restart();
      }
      if (event.affectsConfiguration("herbie.saveDirectory")) {
        sidebar.showAbout();
      }
    }),
    ...Object.entries(commands).map(([name, run]) =>
      vscode.commands.registerCommand(`herbie.${name}`, run),
    ),
  );
  return { herbie, pins, fieldPins, places, tabs: () => Panel.tabs }; // For the test.
}

async function copy(text?: string) {
  if (text) {
    await vscode.env.clipboard.writeText(text);
    vscode.window.setStatusBarMessage(`Copied ${text}`, 3000);
  }
}
