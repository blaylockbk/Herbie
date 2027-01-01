import type { Memento } from "vscode";

/** How long a saved value counts more than what VS Code has, in milliseconds. */
const LATE = 5_000;

/**
 * The values that the extension keeps between sessions, written one after the other.
 *
 * VS Code keeps all values of an extension as one object. It sends the object back after each
 * write, and once more from its main process, some 100 ms after the write was confirmed. Such
 * a copy replaces everything, also what has been saved since. So a value that was saved a
 * moment ago is remembered here, and written again with the next one.
 *
 * After that, VS Code is right again: the value may have changed in another window.
 */
export class Store {
  private readonly saved = new Map<string, { value: unknown; until: number }>();
  private last: Promise<void> = Promise.resolve();

  constructor(
    private readonly state: Memento,
    private readonly late = LATE,
  ) {}

  get<T>(key: string): T | undefined;
  get<T>(key: string, otherwise: T): T;
  get<T>(key: string, otherwise?: T): T | undefined {
    this.forget();
    const saved = this.saved.get(key);
    const value = saved ? (saved.value as T | undefined) : this.state.get<T>(key);
    return value === undefined ? otherwise : value;
  }

  update(key: string, value: unknown): Promise<void> {
    const mine = { value, until: Infinity };
    this.saved.set(key, mine);
    const write = this.last.then(async () => {
      this.forget();
      try {
        // VS Code sends these together, as one object.
        await Promise.all([...this.saved].map(([name, { value }]) => this.state.update(name, value)));
        mine.until = Date.now() + this.late;
      } catch (error) {
        // A newer value of the same key still waits for its turn.
        if (this.saved.get(key) === mine) {
          this.saved.delete(key);
        }
        throw error;
      }
    });
    this.last = write.catch(() => undefined);
    return write;
  }

  /** Leave the values to VS Code that were saved long enough ago. */
  private forget() {
    for (const [key, { until }] of this.saved) {
      if (until < Date.now()) {
        this.saved.delete(key);
      }
    }
  }
}
