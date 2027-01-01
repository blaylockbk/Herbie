import { accessSync, constants, existsSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, delimiter, dirname, isAbsolute, join, resolve } from "node:path";
import type { Field, FileChoice } from "./protocol";

/** What runs if the user has not chosen a package. Set by esbuild.mjs. */
declare const DEFAULT_PACKAGE: string;

/** Return the full path of uvx, or undefined if it is not installed. */
export function findUvx(setting: string): string | undefined {
  const usable = (path: string) => {
    try {
      accessSync(path, constants.X_OK);
      return statSync(path).isFile();
    } catch {
      return false;
    }
  };
  if (setting) {
    const path = setting.replace(/^~(?=[/\\])/, homedir());
    return isAbsolute(path) && usable(path) ? path : undefined;
  }
  // Searched here, not by the system: Windows would also look in the folder the
  // program starts in. Apps on a Mac do not get the PATH of the shell.
  const name = process.platform === "win32" ? "uvx.exe" : "uvx";
  const folders = [
    ...(process.env.PATH ?? "").split(delimiter),
    join(homedir(), ".local", "bin"),
    join(homedir(), ".cargo", "bin"),
    "/opt/homebrew/bin",
    "/usr/local/bin",
  ];
  return folders
    .filter((folder) => isAbsolute(folder))
    .map((folder) => join(folder, name))
    .find(usable);
}

/** Where Herbie comes from. */
export type Source =
  /** For uvx. `local` is a copy of the repository, which may have changed. */
  | { spec: string; local: boolean }
  /** A Python environment that has Herbie. */
  | { python: string };

/** The optional group of `pyproject.toml` with the packages that python/server.py needs. */
const GROUP = "vscode";

/** More packages, until the oldest release of Herbie that the extension works with has them in this group. */
const PACKAGES: string[] = [];

/**
 * Windows blocks the new NumPy 2.6.0 on some computers (an Application Control policy), and then nothing starts.
 * The same limit is in python/metadata.py. Remove both when a later release works.
 */
const LIMITS = ["numpy<2.6"];

/** Return where Herbie comes from: the released version if `setting` is empty. */
export function herbieSource(setting: string): Source {
  const spec = setting.trim() || DEFAULT_PACKAGE;
  const [, path = spec, extras = "[v2]"] = /^(.*?)(\[[^\]]*\])?$/.exec(spec) ?? [];
  if (!/[/\\]|^~/.test(path)) {
    return { spec, local: false };
  }
  const folder = path.replace(/^~(?=$|[/\\])/, homedir());
  if (!isAbsolute(folder)) {
    throw new Error(`The setting herbie.path needs a full path, not ${path}.`);
  }
  if (existsSync(join(folder, "pyproject.toml"))) {
    return { spec: resolve(folder) + extras, local: true };
  }
  const programs = process.platform === "win32" ? ["python.exe", "Scripts/python.exe"] : ["bin/python"];
  const python = programs.map((name) => join(folder, name)).find((name) => existsSync(name));
  if (python === undefined) {
    throw new Error(
      `Herbie was not found in ${folder}. The setting herbie.path needs the folder of a Python ` +
        "environment or of a copy of the Herbie repository. Leave it empty to use the released version.",
    );
  }
  return { python };
}

/**
 * Arguments of uvx that name the package, and versions to avoid. An editable install always has the current files of a
 * copy of the repository; with `--from`, uv may use an old build, even with `--refresh-package`.
 */
function packageArguments({ spec, local }: { spec: string; local: boolean }): string[] {
  return [local ? "--with-editable" : "--from", spec, ...LIMITS.flatMap((limit) => ["--with", limit])];
}

/** Add the group of the extension to a package. The `herbie` command does without it, as it needs much less. */
function withGroup({ spec, local }: { spec: string; local: boolean }) {
  // A folder can have brackets in its name too, but always ends with the groups.
  const [, name, groups = "", version] = (local ? /^(.*)\[([^\]]*)\]()$/ : /^([\w.-]+)(?:\[([^\]]*)\])?(.*)$/).exec(spec) ?? [];
  if (name === undefined) {
    return { spec, local };
  }
  const all = new Set([...groups.split(",").map((group) => group.trim()).filter(Boolean), GROUP]);
  return { spec: `${name}[${[...all].join(",")}]${version}`, local };
}

/** Arguments of uvx, or of Python in an environment, that start the helper. */
export function serverArguments(source: Source, server: string): string[] {
  if ("python" in source) {
    return [server];
  }
  return [
    "--python",
    PYTHON,
    ...packageArguments(withGroup(source)),
    ...PACKAGES.flatMap((name) => ["--with", name]),
    ...["python", server],
  ];
}

/** Models with NetCDF files. `test/test_netcdf.py` checks that this has all of them. */
const NETCDF_MODELS = ["ERA5", "UKMOGlobal", "UKV"];
/** What the `herbie` command needs to read their files, which others do not need. */
const NETCDF_PACKAGES = ["h5netcdf", "h5py"];
/**
 * There is no wheel of h5py for Python 3.15 yet, so uv takes an older Python, and downloads one if there is none.
 * The same limit is in pyproject.toml and python/metadata.py. Remove them when h5py has one.
 */
const PYTHON = "<3.15";

/** Arguments of the same program that run the `herbie` command, before the `words` that say what it does. */
export function commandArguments(source: Source, words: string[] = []): string[] {
  if ("python" in source) {
    return ["-m", "herbie.cli"];
  }
  const model = words[words.indexOf("-m") + 1] ?? "";
  const more = NETCDF_MODELS.includes(model) ? ["--python", PYTHON, ...NETCDF_PACKAGES.flatMap((name) => ["--with", name])] : [];
  // For uvx, `herbie` is a program of the package herbie-data, which is then the editable copy.
  return [...(source.local ? ["--from", "herbie-data"] : []), ...packageArguments(source), ...more, "herbie"];
}

/** Variables for the program. Conda on Windows needs the folders that activating would add. */
export function environment(source: Source): NodeJS.ProcessEnv {
  const env: NodeJS.ProcessEnv = { ...process.env, PYTHONUTF8: "1" };
  if ("python" in source) {
    const folder = dirname(source.python);
    const more = process.platform === "win32" ? ["Library/bin", "Scripts"].map((name) => join(folder, name)) : [];
    // Windows may call the variable Path, and must not get it twice.
    const name = Object.keys(env).find((key) => key.toUpperCase() === "PATH") ?? "PATH";
    env[name] = [folder, ...more, env[name] ?? ""].join(delimiter);
  }
  return env;
}

/** The products of a file, if several are used together, such as "prs+sfc". */
export function productsOf({ options }: FileChoice): string[] {
  const { product } = options;
  return typeof product === "string" && product.includes("+") ? product.split("+") : [];
}

/**
 * Arguments of `herbie` that choose a field. NetCDF files have a variable on many levels, so there a
 * value is a file and a level, such as `t.nc#500`. Both parts of a wind can need two files, which
 * have a `+` between them. See `python/netcdf.py`.
 */
function fieldArguments({ column, value }: Field): string[] {
  const values = [value].flat().map(String);
  if (column !== "filename" || !values.every((one) => /\.nc(#|$)/.test(one))) {
    return ["--where", `${column}=${values.join(",")}`];
  }
  const parts = values.map((one) => one.split("#"));
  const files = [...new Set(parts.flatMap(([names = ""]) => names.split("+")))];
  const levels = [...new Set(parts.map(([, level]) => level ?? ""))];
  if (levels.length > 1 && levels.includes("")) {
    throw new Error("This needs files with and without levels. Use Download Data… below the map.");
  }
  return ["--where", `filename=${files.join(",")}`, ...(levels[0] ? ["--sel", `level=${levels.join(",")}`] : [])];
}

/** Arguments of `herbie` that download a file, or one field of it. */
export function downloadArguments(file: FileChoice, saveDir: string, field?: Field): string[] {
  if (productsOf(file).length > 0) {
    if (!field?.product) {
      throw new Error("This needs fields of several products. Use Download Data… below the map.");
    }
    file = { ...file, options: { ...file.options, product: field.product } };
  }
  const words = ["download", "-m", file.model, "-d", file.run];
  if (!file.packed) {
    words.push("-f", String(file.step));
  }
  for (const [name, value] of Object.entries(file.options)) {
    if (value !== null && value !== "") {
      words.push(`--${name}=${value}`);
    }
  }
  if (file.provider && file.provider !== "any") {
    words.push("-p", file.provider);
  }
  if (saveDir) {
    words.push("-o", saveDir);
  }
  if (field) {
    words.push(...fieldArguments(field));
  }
  return words;
}

/**
 * Write commands as one line for the shell of a terminal, so that it reads every word as it is. The
 * words can come from the index of a file on a server, so they must never become a command.
 */
export function shellLine(commands: string[][], shell: string): string {
  const name = basename(shell.replaceAll("\\", "/")).toLowerCase().replace(/\.exe$/, "");
  const windows = name === "cmd";
  const power = name === "powershell" || name === "pwsh";
  const quote = (word: string) => {
    // cmd reads these also between quotes, and a new line would end the command.
    if (/[\0-\x1f\x7f]/.test(word) || (windows && /["%!]/.test(word))) {
      throw new Error("This command cannot run in the terminal. Use Download or View Python.");
    }
    if (/^[\w.:=+/-]+$/.test(word) || ((windows || power) && /^[\w.:=+/\\-]+$/.test(word))) {
      return word;
    }
    if (windows) {
      return `"${word}"`;
    }
    // PowerShell also takes curly quotes for the end of the text.
    return `'${power ? word.replace(/['\u2018-\u201b]/g, "$&$&") : word.replaceAll("'", "'\\''")}'`;
  };
  const lines = commands.map((words) => {
    const line = words.map(quote).join(" ");
    return power && line.startsWith("'") ? `& ${line}` : line;
  });
  return lines.join(windows ? " & " : "; ");
}

/** Write a command so that it can be pasted in a terminal. */
export function commandLine(words: string[]): string {
  const quoted = words.map((word) =>
    /^[\w.,:=@%+/\\-]+$/.test(word) ? word : `"${word.replaceAll('"', '\\"')}"`,
  );
  return quoted.join(" ");
}
