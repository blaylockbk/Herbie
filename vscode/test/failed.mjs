// Writes the errors in the log of a test as notes on GitHub: node test/failed.mjs pages.log
import { existsSync, readFileSync } from "node:fs";

const file = process.argv[2];
const lines = existsSync(file) ? readFileSync(file, "utf8").replace(/\x1b\[[\d;]*m/g, "").split(/\r?\n/) : [];
const isError = (line) => /^\s*not ok |^\s*✖ |AssertionError|Uncaught|^\s*Error: /.test(line) && !/failing tests:/.test(line);
let last = -1;
let notes = 0;
for (const [i, line] of lines.entries()) {
  // GitHub shows ten notes at most.
  if (i <= last || !isError(line) || notes === 8) continue;
  last = i + 24;
  notes += 1;
  const text = lines.slice(i, last + 1).join("\n").slice(0, 3000);
  console.log(`::error::${text.replaceAll("%", "%25").replaceAll("\n", "%0A")}`);
}
if (!notes) console.log(`::error::${lines.slice(-30).join("%0A").slice(0, 3000)}`);
