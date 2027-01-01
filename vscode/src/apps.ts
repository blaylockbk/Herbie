/** The applications, in the order of the side bar. Each one opens in its own tab. */
export const APPS = [
  {
    id: "explore",
    command: "open",
    title: "Explore & Map",
    about: "Runs, variables, maps and figures",
  },
  {
    id: "compare",
    command: "openCompare",
    title: "Compare Models",
    about: "The same forecast from up to 6 models",
  },
  {
    id: "ensemble",
    command: "openEnsemble",
    title: "Ensemble Maps",
    about: "The mean, the spread and the members",
  },
  {
    id: "plume",
    command: "openPlume",
    title: "Ensemble Time Series",
    about: "All members at your points, and their mean",
  },
  {
    id: "series",
    command: "openSeries",
    title: "Time Series",
    about: "Forecasts at your points, from one or more runs",
  },
  {
    id: "heat",
    command: "openHeat",
    title: "Gridded Point Forecast",
    about: "A table of colors for up to 10 models at a point",
  },
  {
    id: "sounding",
    command: "openSounding",
    title: "Skew-T",
    about: "Soundings at a point",
  },
  {
    id: "section",
    command: "openSection",
    title: "Cross-Section",
    about: "The air between two places, from the ground up",
  },
  {
    id: "fires",
    command: "openFires",
    title: "Wildfires",
    about: "Forecasts at fires of now or of past years",
  },
  {
    id: "storms",
    command: "openStorms",
    title: "Hurricanes & Typhoons",
    about: "Past forecasts and the best track of a storm",
  },
  {
    id: "bulk",
    command: "openBulk",
    title: "Bulk Download",
    about: "Many dates, lead times and variables",
  },
] as const;

export type App = (typeof APPS)[number];
export type AppId = App["id"];

export const appOf = (id: string): App | undefined => APPS.find((app) => app.id === id);

export interface Point {
  name: string;
  lat: number;
  lon: number;
}

/** What the applications have in common, so that it is still there in the next one. */
export interface Shared {
  model?: string;
  options?: Record<string, unknown>;
  /** The options of ensembles, which can have other products with members. */
  ensembleOptions?: Record<string, unknown>;
  /** Empty for the newest day of the model. */
  day?: string;
  points?: Point[];
}

/** What one application gives to another. */
export interface Start {
  shared: Shared;
  /** The file that the user looked at. */
  at?: { run: string; step: number };
  /** The point to show at once. */
  point?: Point;
}
