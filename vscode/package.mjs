// Makes the VSIX file: herbie-data-<version>.vsix. The version is the one in package.json.
import { readFileSync } from "node:fs";
import { createVSIX } from "@vscode/vsce";

const { name, version } = JSON.parse(readFileSync("package.json", "utf8"));
// The Marketplace only shows pictures of a README that are on the web, and no SVG files.
for (const [, address] of readFileSync("README.md", "utf8").matchAll(/!\[[^\]]*\]\(([^)\s]+)/g)) {
  if (!address.startsWith("https://") || address.endsWith(".svg")) {
    throw new Error(`README.md: "${address}" must be a full https:// address of a PNG or JPG. See AGENTS.md.`);
  }
}
await createVSIX({
  packagePath: `${name}-${version}.vsix`,
  dependencies: false,
  // For links to other files; the pictures have full addresses already.
  baseContentUrl: "https://github.com/blaylockbk/Herbie/blob/main/vscode",
});
