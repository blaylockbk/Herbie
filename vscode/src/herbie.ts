import { type ChildProcess, spawn } from "node:child_process";
import { readdir, rm, stat } from "node:fs/promises";
import { homedir } from "node:os";
import { basename, dirname, join } from "node:path";
import { createInterface } from "node:readline";
import * as vscode from "vscode";
import type { Field, FileChoice, Model } from "./protocol";
import { Server, StartError } from "./server";
import {
  commandLine,
  downloadArguments,
  findUvx,
  herbiePackage,
  serverArguments,
} from "./uvx";

const settings = () => vscode.workspace.getConfiguration("herbie");

/** Stop uvx and the program it started. */
function stopAll(child: ChildProcess) {
  if (process.platform === "win32" && child.pid !== undefined) {
    // Windows does not end the programs that a program started.
    const taskkill = join(process.env.SystemRoot ?? "C:\\Windows", "System32", "taskkill.exe");
    spawn(taskkill, ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" })
      .on("error", () => child.kill());
  } else {
    child.kill(); // uvx passes this on.
  }
}

/** Remove what a cancelled download left of `path`, if it is not older than `since`. */
async function removeParts(path: string, since: number) {
  for (const name of await readdir(dirname(path))) {
    const part = join(dirname(path), name);
    if (name.startsWith(basename(path)) && name.endsWith(".part") && (await stat(part)).birthtimeMs >= since) {
      await rm(part, { maxRetries: 5, retryDelay: 200 });
    }
  }
}

/** Everything the extension does with Herbie, always through uvx. */
export class Herbie implements vscode.Disposable {
  private server?: Promise<Server>;
  private readonly changed = new vscode.EventEmitter<void>();
  private readonly progress = new vscode.EventEmitter<string>();
  /** Herbie was stopped or has to start again. */
  readonly onDidChange = this.changed.event;
  /** What happens while Herbie starts. */
  readonly onProgress = this.progress.event;
  private defaultSaveDir = "";

  constructor(
    private readonly folder: vscode.Uri,
    readonly log: vscode.LogOutputChannel,
  ) {}

  private uvx(): string {
    const path = settings().get("uvxPath", "");
    const uvx = findUvx(path);
    if (uvx === undefined) {
      // The extension runs where the workspace is, which can be another computer.
      const where = vscode.env.remoteName ? `the remote host (${vscode.env.remoteName})` : "this computer";
      const message = path
        ? `uvx was not found at ${path}, the path in the setting herbie.uvxPath.`
        : `Herbie Data needs uv, which was not found on ${where}. Install uv there, then try again.`;
      void this.warn(message, Boolean(path));
      throw new StartError("no-uvx", message);
    }
    return uvx;
  }

  private warning = false;

  /** Say that uv is missing; once, although the side bar and the page both ask for Herbie. */
  private async warn(message: string, wrongPath: boolean) {
    if (this.warning) {
      return;
    }
    this.warning = true;
    const [install, change, again] = ["Install uv", "Open Setting", "Try Again"];
    const choice = await vscode.window.showWarningMessage(message, wrongPath ? change : install, again);
    this.warning = false;
    if (choice === install) {
      await vscode.commands.executeCommand("herbie.installUv");
    } else if (choice === change) {
      await vscode.commands.executeCommand("workbench.action.openSettings", "herbie.uvxPath");
    } else if (choice === again) {
      this.restart();
    }
  }

  private connect(): Promise<Server> {
    if (this.server === undefined) {
      const start = async () => {
        const herbie = herbiePackage(settings().get("package", ""));
        const script = join(this.folder.fsPath, "python", "server.py");
        return Server.start(
          this.uvx(),
          serverArguments(herbie, script),
          this.log,
          (text) => this.progress.fire(text),
          () => {
            if (this.server === started) {
              this.server = undefined;
              this.changed.fire();
            }
          },
        );
      };
      const started: Promise<Server> = start();
      this.server = started;
      started.catch(() => {
        if (this.server === started) {
          this.server = undefined; // The next question tries again.
        }
      });
    }
    return this.server;
  }

  /** Version of Herbie that is running; empty before the first start. */
  version = "";
  private readonly started = new vscode.EventEmitter<string>();
  readonly onDidStart = this.started.event;

  async ask<T>(method: string, params: object = {}, onEvent?: (event: unknown) => void): Promise<T> {
    const server = await this.connect();
    return server.ask<T>(method, { saveDir: this.chosenSaveDir, ...params }, onEvent);
  }

  async models(): Promise<Model[]> {
    const answer = await this.ask<{ models: Model[]; saveDir: string; version: string }>("models");
    this.version = answer.version;
    this.started.fire(answer.version);
    this.defaultSaveDir = answer.saveDir;
    return answer.models;
  }

  private get chosenSaveDir(): string {
    return settings().get("saveDirectory", "").trim().replace(/^~(?=$|[/\\])/, homedir());
  }

  /** The folder for downloads, also if the user has not chosen one. */
  get saveDir(): string {
    return this.chosenSaveDir || this.defaultSaveDir;
  }

  restart() {
    const old = this.server;
    this.server = undefined;
    old?.then((server) => server.stop()).catch(() => undefined);
    this.changed.fire();
  }

  dispose() {
    this.server?.then((server) => server.stop()).catch(() => undefined);
    this.changed.dispose();
    this.progress.dispose();
  }

  private downloadCommand(file: FileChoice, field?: Field): string[] {
    const herbie = herbiePackage(settings().get("package", ""));
    return [
      ...["--from", herbie.spec, "herbie"],
      ...downloadArguments(file, this.chosenSaveDir, field),
    ];
  }

  /** The command a user can paste in a terminal. */
  downloadText(file: FileChoice, field?: Field): string {
    return commandLine(["uvx", ...this.downloadCommand(file, field)]);
  }

  /** Download with the command line tool, and return the path of the file. */
  download(
    file: FileChoice,
    field: Field | undefined,
    token: vscode.CancellationToken,
    onProgress: (text: string) => void,
  ): Promise<string> {
    const words = this.downloadCommand(file, field);
    this.log.info(commandLine(["uvx", ...words]));
    const started = Date.now();
    const child = spawn(this.uvx(), words, {
      cwd: homedir(),
      env: { ...process.env, PYTHONUTF8: "1", COLUMNS: "200" },
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
    });
    return new Promise((resolve, reject) => {
      let path = "";
      let said = "";
      const cancelling = token.onCancellationRequested(() => stopAll(child));
      createInterface({ input: child.stdout }).on("line", (line) => {
        path = line.trim() || path;
      });
      createInterface({ input: child.stderr }).on("line", (line) => {
        this.log.info(line);
        if (line.trim()) {
          said = line.trim();
          onProgress(said);
        }
      });
      child.on("error", reject);
      child.on("close", (code) => {
        cancelling.dispose();
        if (token.isCancellationRequested) {
          this.ask<{ localPath: string }>("describe", file)
            .then(({ localPath }) => removeParts(localPath, started))
            .catch((error) => this.log.warn(`Could not remove the partial file: ${error}`))
            .finally(() => reject(new vscode.CancellationError()));
        } else if (code === 0 && path) {
          resolve(path);
        } else {
          reject(new Error(said.replace(/^herbie: /, "") || `herbie ended with code ${code}`));
        }
      });
    });
  }
}
