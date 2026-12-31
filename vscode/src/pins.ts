import * as vscode from "vscode";
import type { Store } from "./store";

/** The favorite models or applications of the user, which are kept between sessions. */
export class Pins {
  static readonly models = "pinnedModels";
  static readonly apps = "pinnedApps";
  /** Variables and specialized plots, as media/variables.js names them. */
  static readonly fields = "pinnedFields";
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onDidChange = this.changed.event;

  constructor(
    private readonly state: Store,
    private readonly key: string = Pins.models,
  ) {}

  get names(): string[] {
    return this.state.get<string[]>(this.key, []);
  }

  async set(name: string, pinned: boolean) {
    const others = this.names.filter((item) => item !== name);
    await this.replace(pinned ? [...others, name] : others);
  }

  /** The names, or undefined if the user has never changed them. */
  get chosen(): string[] | undefined {
    return this.state.get<string[]>(this.key);
  }

  async replace(names: string[]) {
    await this.state.update(this.key, names);
    this.changed.fire();
  }
}
