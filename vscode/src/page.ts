import { randomBytes } from "node:crypto";
import * as vscode from "vscode";
import type { App } from "./apps";

/** Return the HTML of a page that may only use files of the folder "media". */
function page(
  webview: vscode.Webview,
  media: vscode.Uri,
  parts: { style: string; scripts: string[]; body: (uri: (...path: string[]) => vscode.Uri) => string },
): string {
  const uri = (...path: string[]) => webview.asWebviewUri(vscode.Uri.joinPath(media, ...path));
  const nonce = randomBytes(16).toString("hex");
  const scripts = parts.scripts.map((name) => `<script nonce="${nonce}" src="${uri(name)}"></script>`);
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${webview.cspSource} data:; style-src ${webview.cspSource}; script-src 'nonce-${nonce}'">
<meta name="viewport" content="width=device-width">
<link rel="stylesheet" href="${uri(parts.style)}">
<title>Herbie</title>
</head>
<body>
${parts.body(uri)}
${scripts.join("\n")}
</body>
</html>`;
}

/** The scripts of the applications, in the order in which they need each other. */
const SCRIPTS = [
  ...["el.js", "calendar.js", "picklist.js", "table.js", "models.js", "variables.js"],
  ...["cities.js", "map.js", "data.js", "save.js", "preview.js", "panels.js", "compare.js", "ensemble.js"],
  ...["points.js", "places.js", "section.js", "heat.js", "bulk.js", "storms.js", "main.js"],
];

/** The page of one application. */
export const appPage = (webview: vscode.Webview, media: vscode.Uri, app: App) =>
  page(webview, media, {
    style: "style.css",
    scripts: SCRIPTS,
    body: (uri) => `<header>
  <img class="logo on-dark" src="${uri("logo", "herbie-dark-mode.svg")}" alt="Herbie">
  <img class="logo on-light" src="${uri("logo", "herbie-light-mode.svg")}" alt="Herbie">
</header>
<main id="app" data-app="${app.id}"></main>`,
  });

/** The table of what is in a file. */
export const indexPage = (webview: vscode.Webview, media: vscode.Uri) =>
  page(webview, media, {
    style: "style.css",
    scripts: ["el.js", "table.js", "index.js"],
    body: () => `<main id="app" class="index-table"><p class="status busy">Reading the index…</p></main>`,
  });

/** What the side bar says until the user closes it. */
const PREVIEW = `<aside id="preview" aria-label="Preview">
  <p><strong>This extension is in preview.</strong> Bugs are expected. <a href="https://github.com/blaylockbk/Herbie/issues" title="Report a bug or suggest something on GitHub">Suggestions</a> and <a href="https://github.com/blaylockbk/Herbie/pulls" title="Open the pull requests on GitHub">pull requests</a> are welcome.</p>
  <button title="Close" aria-label="Close this note"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg></button>
</aside>
`;

/** The list of applications in the side bar. */
export const sidebarPage = (webview: vscode.Webview, media: vscode.Uri, hasPreview = true) =>
  page(webview, media, {
    style: "sidebar.css",
    scripts: ["el.js", "sidebar.js"],
    body: () => `${hasPreview ? PREVIEW : ""}<main id="app"></main>
<footer>
  <button id="folder" title="Choose the download folder" hidden></button>
  <div><span id="version"></span><a href="https://github.com/blaylockbk/Herbie" title="Herbie is open source"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z"/></svg>GitHub</a></div>
</footer>`,
  });
