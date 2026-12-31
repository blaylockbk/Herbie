// Decides whether the version in package.json has to be published, for GitHub Actions.
// It does if the VS Code Marketplace or Open VSX does not have it yet. Writes true or false for
// each of them, and for "publish", which is whether there is anything to do.
import { appendFileSync, readFileSync } from "node:fs";

const { name, publisher, version } = JSON.parse(readFileSync("package.json", "utf8"));
const id = `${publisher}.${name}`;
const answer = await fetch("https://marketplace.visualstudio.com/_apis/public/gallery/extensionquery", {
  method: "POST",
  headers: { "Content-Type": "application/json", Accept: "application/json;api-version=7.2-preview.1" },
  // 7: search for the full name. 1: list the versions.
  body: JSON.stringify({ filters: [{ criteria: [{ filterType: 7, value: id }] }], flags: 1 }),
});
if (!answer.ok) {
  throw new Error(`The Marketplace answered ${answer.status}`);
}
const { results } = await answer.json();
const known = (results[0].extensions[0]?.versions ?? []).map((item) => item.version);
const marketplace = !known.includes(version);
console.log(`${id}: the Marketplace has ${known.join(", ") || "no version"}; this is ${version}.`);

const other = await fetch(`https://open-vsx.org/api/${publisher}/${name}/${version}`);
if (!other.ok && other.status !== 404) {
  throw new Error(`Open VSX answered ${other.status}`);
}
const openvsx = other.status === 404;
console.log(`Open VSX ${openvsx ? "does not have" : "has"} this version.`);

const publish = marketplace || openvsx;
if (publish && !readFileSync("CHANGELOG.md", "utf8").split(/\r?\n/).includes(`## ${version}`)) {
  throw new Error(`CHANGELOG.md has no section "## ${version}"`);
}
console.log(publish ? "It will be published." : "Nothing to publish: raise the version in package.json to publish.");
if (process.env.GITHUB_OUTPUT) {
  appendFileSync(process.env.GITHUB_OUTPUT, `${Object.entries({ publish, marketplace, openvsx, version }).map((pair) => pair.join("=")).join("\n")}\n`);
}
