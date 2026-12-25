import * as vscode from "vscode";

/** The favorite models of the user, which are kept between sessions. */
export class Pins {
  static readonly key = "pinnedModels";
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onDidChange = this.changed.event;

  constructor(private readonly state: vscode.Memento) {}

  get names(): string[] {
    return this.state.get<string[]>(Pins.key, []);
  }

  async set(name: string, pinned: boolean) {
    const others = this.names.filter((item) => item !== name);
    await this.state.update(Pins.key, pinned ? [...others, name] : others);
    this.changed.fire();
  }
}
