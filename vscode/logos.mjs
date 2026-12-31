// The logos stay in one place, the documentation of Herbie. The pages use copies of them.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));

export function copyLogos() {
  mkdirSync(resolve(here, "media/logo"), { recursive: true });
  for (const name of ["herbie-dark-mode.svg", "herbie-light-mode.svg"]) {
    copyFileSync(resolve(here, "../docs/_static/logo_v2", name), resolve(here, "media/logo", name));
  }
}
