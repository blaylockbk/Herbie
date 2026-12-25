import { accessSync, constants, existsSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { delimiter, isAbsolute, join, resolve } from "node:path";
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

export interface Package {
  spec: string;
  /** True for a folder on this computer, which may have changed since last time. */
  local: boolean;
}

/** Return what `uvx --from` should run. */
export function herbiePackage(setting: string): Package {
  const spec = setting.trim() || DEFAULT_PACKAGE;
  const [, path = spec, extras = "[v2]"] = /^(.*?)(\[[^\]]*\])?$/.exec(spec) ?? [];
  const folder = resolve(path.replace(/^~(?=[/\\])/, homedir()));
  const local = /[/\\]/.test(path) && existsSync(join(folder, "pyproject.toml"));
  return local ? { spec: folder + extras, local } : { spec, local };
}

/** Arguments of uvx that start the helper. */
export function serverArguments(herbie: Package, server: string): string[] {
  return [
    ...(herbie.local ? ["--refresh-package", "herbie-data"] : []),
    ...["--from", herbie.spec, "--with", "matplotlib", "--with", "cartopy"],
    ...["--with", "cmcrameri", "--with", "cmocean", "--with", "cmweather", "--with", "metpy"],
    ...["python", server],
  ];
}

/** Arguments of `herbie` that download a file, or one field of it. */
export function downloadArguments(file: FileChoice, saveDir: string, field?: Field): string[] {
  const words = ["download", "-m", file.model, "-d", file.run, "-f", String(file.step)];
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
    words.push("--where", `${field.column}=${[field.value].flat().join(",")}`);
  }
  return words;
}

/** Write a command so that it can be pasted in a terminal. */
export function commandLine(words: string[]): string {
  const quoted = words.map((word) =>
    /^[\w.,:=@%+/\\-]+$/.test(word) ? word : `"${word.replaceAll('"', '\\"')}"`,
  );
  return quoted.join(" ");
}
