// Runs suite.ts in the VS Code of this computer, apart from its own settings. If there is
// none, as on GitHub, it downloads one.
import { spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { downloadAndUnzipVSCode } from "@vscode/test-electron";

const extension = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const code = process.env.CI ? await downloadAndUnzipVSCode() : [
  process.env.VSCODE_PATH,
  join(homedir(), "AppData/Local/Programs/Microsoft VS Code/Code.exe"),
  "/Applications/Visual Studio Code.app/Contents/MacOS/Electron",
  "/usr/share/code/code",
].find((path) => path && existsSync(path)) ?? (await downloadAndUnzipVSCode());
const profile = mkdtempSync(join(tmpdir(), "herbie-vscode-"));
const env = { ...process.env };
delete env.ELECTRON_RUN_AS_NODE;
const { status } = spawnSync(
  code,
  [
    `--extensionDevelopmentPath=${extension}`,
    `--extensionTestsPath=${join(extension, "dist-test", "suite.js")}`,
    `--user-data-dir=${join(profile, "data")}`,
    `--extensions-dir=${join(profile, "extensions")}`,
    "--disable-workspace-trust", "--skip-welcome", "--skip-release-notes", "--disable-gpu", "--no-sandbox",
  ],
  { stdio: "inherit", env, timeout: 900_000 },
);
rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 500 });
process.exit(status ?? 1);
