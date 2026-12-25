// Builds the extension.
//   --local     run Herbie from a checkout: the folder in the variable
//               HERBIE_LOCAL, or else the repository around this folder
//   --test      also build the test that runs inside VS Code
//   --watch     build again after every change
// Without --local, the extension runs the newest Herbie of PyPI that is not older than
// the variable HERBIE_VERSION. Tests use the checkout if that is not set.
import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import esbuild from "esbuild";

const here = dirname(fileURLToPath(import.meta.url));
const has = (flag) => process.argv.includes(flag);

// The logos stay in one place: the documentation of Herbie.
const logos = resolve(here, "../docs/_static/logo_v2");
mkdirSync(resolve(here, "media/logo"), { recursive: true });
for (const name of ["herbie-dark-mode.svg", "herbie-light-mode.svg"]) {
  copyFileSync(resolve(logos, name), resolve(here, "media/logo", name));
}

const version = process.env.HERBIE_VERSION;
let herbie = `herbie-data[v2]>=${version}`;
if (has("--local") || (!version && (has("--test") || has("--watch")))) {
  const folder = resolve(process.env.HERBIE_LOCAL ?? resolve(here, ".."));
  if (!existsSync(resolve(folder, "src/herbie/v2"))) {
    throw new Error(`${folder} is not a Herbie repository with v2`);
  }
  herbie = `${folder}[v2]`;
} else if (!/^20\d\d\.\d+\.\d+$/.test(version ?? "")) {
  throw new Error(
    "Set HERBIE_VERSION to the oldest Herbie release that the extension works with, such as " +
      "2026.12.0, or use package:local for testing.",
  );
}
console.log(`Herbie comes from: ${herbie}`);

const options = {
  absWorkingDir: here,
  entryPoints: { extension: "src/extension.ts" },
  outdir: "dist",
  bundle: true,
  platform: "node",
  format: "cjs",
  target: "node20",
  external: ["vscode"],
  define: { DEFAULT_PACKAGE: JSON.stringify(herbie) },
  minify: !has("--test") && !has("--watch"),
};
if (has("--watch")) {
  await (await esbuild.context(options)).watch();
} else {
  await esbuild.build(options);
  if (has("--test")) {
    await esbuild.build({ ...options, entryPoints: { suite: "test/suite.ts" }, outdir: "dist-test" });
  }
}
