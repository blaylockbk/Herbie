import type { Memento } from "vscode";

/**
 * The values that the extension keeps between sessions, written one after the other.
 *
 * VS Code keeps all values of an extension as one object, and sends it back after each
 * write. If two writes overlap, what comes back from the first undoes the second.
 */
export class Store {
  private readonly waiting = new Map<string, unknown>();
  private last: Promise<void> = Promise.resolve();

  constructor(private readonly state: Memento) {}

  get<T>(key: string): T | undefined;
  get<T>(key: string, otherwise: T): T;
  get<T>(key: string, otherwise?: T): T | undefined {
    const value = this.waiting.has(key) ? (this.waiting.get(key) as T | undefined) : this.state.get<T>(key);
    return value === undefined ? otherwise : value;
  }

  update(key: string, value: unknown): Promise<void> {
    this.waiting.set(key, value);
    const write = this.last.then(async () => {
      try {
        await this.state.update(key, value);
      } finally {
        // A newer value of the same key still waits for its turn.
        if (this.waiting.get(key) === value) {
          this.waiting.delete(key);
        }
      }
    });
    this.last = write.catch(() => undefined);
    return write;
  }
}
