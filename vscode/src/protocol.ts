/** Shapes shared with python/server.py and media/main.js. */

export type Value = string | number | boolean | null;

export interface ModelOption {
  name: string;
  default: Value;
  values: Value[] | null;
  descriptions: Record<string, string>;
  help: string;
  /** Products that can be used together, as "prs+sfc", and the one that Herbie uses alone. */
  joins?: string[][];
  single?: Value;
}

export interface Model {
  name: string;
  description: string;
  options: ModelOption[];
  websites: Record<string, string>;
  firstRun: string | null;
  lastRun: string | null;
  replacedBy: string;
  /** A file has all lead times of its run. */
  packed: boolean;
}

/** One file, as the user chose it. */
export interface FileChoice {
  model: string;
  options: Record<string, Value>;
  provider: string;
  run: string;
  step: number;
  /** The file has all lead times of its run. */
  packed?: boolean;
}

export interface Field {
  column: string;
  /** Several for a field that is derived from others, such as the wind speed. */
  value: string | number | (string | number)[];
  variable: string;
  /** Empty for a specialized plot. */
  level: string;
  /** Where it is, if several products are used together. */
  product?: string;
}

/** What the page may ask of Herbie. */
export const METHODS = new Set([
  ...["grid", "describe", "check", "inventory", "indexText", "indexTable"],
  ...["figure", "python", "dataPlan", "values", "base", "counties", "cities", "land", "contours", "barbs", "windLevel", "colorMaps", "match"],
  ...["bulkPlan", "bulkFields"],
  ...["begin", "plan", "series", "heat", "members", "moment", "sounding", "sectionPlan", "section", "fires", "stop", "findPlaces"],
  ...["stormYears", "storms", "storm", "track"],
]);
