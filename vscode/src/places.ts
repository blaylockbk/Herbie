import * as vscode from "vscode";
import type { Point } from "./apps";
import type { Store } from "./store";

const same = (a: Point, b: Point) => Math.hypot(a.lat - b.lat, a.lon - b.lon) < 0.005;

/** The places that the user has saved by name, which are kept between sessions. */
export class Places {
  static readonly key = "places";
  private readonly changed = new vscode.EventEmitter<void>();
  readonly onDidChange = this.changed.event;

  constructor(private readonly state: Store) {}

  /** All places, by name. */
  get all(): Point[] {
    return this.state.get<Point[]>(Places.key, []);
  }

  /** Save a place, or give a new name to one that is saved. */
  async save({ name, lat, lon }: Point) {
    const place = { name: name.trim(), lat, lon };
    const others = this.all.filter((other) => !same(other, place));
    const places = [...others, place].sort((a, b) => a.name.localeCompare(b.name));
    await this.state.update(Places.key, places);
    this.changed.fire();
  }

  async remove(place: Point) {
    await this.state.update(Places.key, this.all.filter((other) => !same(other, place)));
    this.changed.fire();
  }
}
