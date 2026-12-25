import { randomBytes } from "node:crypto";
import * as vscode from "vscode";

/** Return the HTML of a page that may only use files of the folder "media". */
export function page(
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
