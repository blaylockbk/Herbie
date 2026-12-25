// Makes the VSIX file: herbie-data-<version>.vsix, or with --local
// herbie-data-<version>-local.vsix. The version is the one in package.json.
import { readFileSync } from "node:fs";
import { createVSIX } from "@vscode/vsce";

const { name, version } = JSON.parse(readFileSync("package.json", "utf8"));
const local = process.argv.includes("--local") ? "-local" : "";
await createVSIX({
  packagePath: `${name}-${version}${local}.vsix`,
  dependencies: false,
  // VS Code only shows pictures of a README that are on the web, not those in the VSIX.
  baseContentUrl: "https://github.com/blaylockbk/Herbie/blob/main/vscode",
  baseImagesUrl: "https://raw.githubusercontent.com/blaylockbk/Herbie/main/vscode",
});
