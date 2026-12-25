import { type ChildProcessWithoutNullStreams, spawn } from "node:child_process";
import { homedir } from "node:os";
import { createInterface } from "node:readline";
import type { LogOutputChannel } from "vscode";

/** A problem the user can solve, with a word that says which one it is. */
export class StartError extends Error {
  constructor(
    readonly reason: "no-uvx" | "no-v2" | "wrong-path" | "missing" | "stopped",
    message: string,
  ) {
    super(message);
  }
}

interface Waiting {
  resolve(value: unknown): void;
  reject(error: Error): void;
  onEvent?(event: unknown): void;
}

/** The Python process that knows about Herbie. */
export class Server {
  private readonly waiting = new Map<number, Waiting>();
  private lastNumber = 0;
  private ended = false;

  private constructor(private readonly process: ChildProcessWithoutNullStreams) {}

  /** Start the process; `onProgress` gets what uvx says, such as "Downloading numpy". */
  static start(
    program: string,
    words: string[],
    env: NodeJS.ProcessEnv,
    log: LogOutputChannel,
    onProgress: (text: string) => void,
    onEnd: () => void,
  ): Promise<Server> {
    log.info(`Starting ${program} ${words.join(" ")}`);
    const child = spawn(program, words, {
      cwd: homedir(),
      env: { ...env, PYTHONUNBUFFERED: "1" },
      windowsHide: true,
    });
    const server = new Server(child);
    return new Promise((resolve, reject) => {
      let ready = false;
      let said = "";
      const end = (why: string) => {
        if (server.ended) {
          return;
        }
        server.ended = true;
        log.info(why);
        for (const item of server.waiting.values()) {
          item.reject(new Error("Herbie has stopped."));
        }
        server.waiting.clear();
        if (ready) {
          onEnd();
        } else {
          reject(new StartError("stopped", said || why));
        }
      };
      child.on("error", (error) => end(error.message));
      child.on("close", (code) => end(`Herbie ended with code ${code}.`));
      child.stdin.on("error", (error) => log.warn(error.message));

      createInterface({ input: child.stderr }).on("line", (line) => {
        log.info(line);
        if (!ready && line.trim()) {
          said = line.trim();
          onProgress(said);
        }
      });
      createInterface({ input: child.stdout }).on("line", (line) => {
        let message;
        try {
          message = JSON.parse(line);
        } catch {
          log.info(line);
          return;
        }
        if (message.event === "ready") {
          ready = true;
          log.info(`Herbie ${message.version} is ready.`);
          resolve(server);
        } else if (message.event === "failed") {
          server.ended = true;
          log.error(message.message);
          reject(new StartError(message.reason, message.message));
        } else {
          server.receive(message);
        }
      });
    });
  }

  private receive(message: { id: number; event?: unknown; error?: string; result?: unknown }) {
    const item = this.waiting.get(message.id);
    if (item === undefined) {
      return;
    }
    if (message.event !== undefined) {
      item.onEvent?.(message.event);
      return;
    }
    this.waiting.delete(message.id);
    if (message.error !== undefined) {
      item.reject(new Error(message.error));
    } else {
      item.resolve(message.result);
    }
  }

  ask<T>(method: string, params: object = {}, onEvent?: (event: unknown) => void): Promise<T> {
    if (this.ended) {
      return Promise.reject(new Error("Herbie has stopped."));
    }
    const id = ++this.lastNumber;
    return new Promise<T>((resolve, reject) => {
      this.waiting.set(id, { resolve: resolve as (value: unknown) => void, reject, onEvent });
      this.process.stdin.write(`${JSON.stringify({ id, method, params })}\n`);
    });
  }

  stop() {
    this.process.stdin.end();
    this.process.kill();
  }
}
