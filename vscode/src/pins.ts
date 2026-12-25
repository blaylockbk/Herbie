import * as vscode from "vscode";

/** The favorite models or applications of the user, which are kept between sessions. */
export class Pins {
  static readonly models = "pinnedModels";
  static readonly apps = "pinnedApps";
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onDidChange = this.changed.event;

  constructor(
    private readonly state: vscode.Memento,
    private readonly key: string = Pins.models,
  ) {}

  get names(): string[] {
    return this.state.get<string[]>(this.key, []);
  }

  async set(name: string, pinned: boolean) {
    const others = this.names.filter((item) => item !== name);
    await this.state.update(this.key, pinned ? [...others, name] : others);
    this.changed.fire();
  }
}
