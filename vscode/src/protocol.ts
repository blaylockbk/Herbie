/** Shapes shared with python/server.py and media/main.js. */

export type Value = string | number | boolean | null;

export interface ModelOption {
  name: string;
  default: Value;
  values: Value[] | null;
  descriptions: Record<string, string>;
  help: string;
}

export interface Model {
  name: string;
  description: string;
  options: ModelOption[];
  websites: Record<string, string>;
  firstRun: string | null;
  lastRun: string | null;
  replacedBy: string;
}

/** One file, as the user chose it. */
export interface FileChoice {
  model: string;
  options: Record<string, Value>;
  provider: string;
  run: string;
  step: number;
}

export interface Field {
  column: string;
  /** Several for a field that is derived from others, such as the wind speed. */
  value: string | number | (string | number)[];
  variable: string;
  /** Empty for a specialized plot. */
  level: string;
}
