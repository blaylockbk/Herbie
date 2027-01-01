// @ts-check
/* global el, group, select, vscode, pad, codeOf, sameFile, choices, dialogBox */
// Saves an image, or all images of the movie that it belongs to.
"use strict";

/** What was chosen last, for the next image. */
const saveChoice = { what: "one", format: "png", dpi: 300, fps: 2 };

const IMAGES = [
  ["PNG", "An image, for slides, documents and the web", "png"],
  ["PDF", "Sharp at every size, for a paper", "pdf"],
  ["SVG", "A drawing that other programs can change", "svg"],
];
const SHARPNESS = [
  ["For print (300 dpi)", 300],
  ["For the screen (150 dpi)", 150],
];
/** Images of a movie for each second. The setting herbie.movieFrameRate says which one is chosen at first. */
const RATES = [1, 2, 3, 5, 10];

/** The usual rates, and the one of the setting. */
const rates = () => [...new Set([...RATES, saveChoice.fps])].sort((a, b) => a - b);

/** A button that opens the box below. A right click on the image does the same. */
function saveButton(image, title = "Save this image, or all images of its movie as files, a GIF or an MP4.") {
  return el("button", { title, onclick: () => askSave(image) }, "Save Figure…");
}

/** Name of the times in a file name, such as 2026122000_F006, or the first and the last. */
function timesName(frames) {
  const ends = (all) => [...new Set([all[0], all[all.length - 1]])].join("-");
  const runs = frames.map(({ run }) => run.replace(/\D/g, "").slice(0, 10)).sort();
  const steps = frames.map(({ step }) => step).sort((a, b) => a - b).map((step) => `F${pad(step)}`);
  return `${ends(runs)}_${ends(steps)}`;
}

/** Let the user choose how to save an image, or the movie that it belongs to. */
async function askSave(image) {
  const about = el("p", { className: "status", role: "status" });
  const [what, format, more] = [el("div"), el("div"), el("div")];
  const save = el("button", { className: "primary", disabled: true, onclick: () => send() }, "Save…");
  const box = dialogBox("Save Figure", [about, what, format, more], [save]);

  /** @type {any} */ let params = null;
  /** @type {any} */ let figure = null;
  /** @type {{ run: string, step: number }[]} */ let frames = [];
  try {
    const kept = codeOf.get(image);
    if (!kept?.figure) throw new Error("There is no image yet.");
    figure = kept.figure;
    params = await (figure.params ?? kept.params)();
    if (!params) throw new Error("There is no image yet.");
    frames = kept.frames?.() ?? [];
  } catch (error) {
    about.className = "status error";
    about.textContent = error.message;
    return;
  }
  const isMovie = frames.length > 1 && frames.some((frame) => sameFile(frame, params));
  // The last choice, if there is a movie again.
  let chosen = isMovie ? saveChoice.what : "one";
  const nameOf = (list) => figure.name(list.length ? timesName(list) : "");
  const now = params.run === undefined || params.step === undefined ? [] : [{ run: params.run, step: params.step }];

  function fill() {
    const count = frames.length.toLocaleString();
    const isImage = ["one", "all"].includes(chosen);
    if (isMovie) {
      const items = [
        ["Only this one", `Run ${params.run} UTC, F${pad(params.step)}`, "one"],
        [`All ${count} images`, "A file for each time, in a new folder", "all"],
        ["GIF", `All ${count} as a movie that plays everywhere, also in a web page or an e-mail`, "gif"],
        ["MP4", `All ${count} as a video, sharper and smaller than a GIF, for slides`, "mp4"],
      ];
      what.replaceChildren(choices("Save", "save-what", items, chosen, (value) => {
        chosen = saveChoice.what = value;
        fill();
      }));
    }
    format.replaceChildren(
      isImage
        ? choices("Format", "save-format", IMAGES, saveChoice.format, (value) => {
            saveChoice.format = value;
            fill();
          })
        : "",
    );
    const setting = (text, list, value, change) =>
      group(text, select(list, value, (i) => {
        change(list[i][1]);
        fill();
      }));
    more.replaceChildren(
      !isImage
        ? setting("Speed", rates().map((n) => [`${n} image${n === 1 ? "" : "s"} per second`, n]), saveChoice.fps, (value) => (saveChoice.fps = value))
        : saveChoice.format === "png"
          ? setting("Sharpness", SHARPNESS, saveChoice.dpi, (value) => (saveChoice.dpi = value))
          : "",
    );
    const list = more.querySelector("select");
    if (list) list.ariaLabel = isImage ? "Sharpness" : "Speed";
    const seconds = Math.round(frames.length / saveChoice.fps + 1);
    about.textContent =
      chosen === "one"
        ? "The figure has the title, the colors and the sign of Herbie."
        : `${isImage ? "" : `About ${seconds.toLocaleString()} seconds long. `}Each image is drawn with the same settings as this one. Data that is not here yet is downloaded first.` +
          (chosen === "mp4" ? " The first video also downloads a program that writes it (ffmpeg, about 40 MB)." : "");
    save.disabled = false;
  }
  function send() {
    const { format: file, dpi, fps } = saveChoice;
    const common = { params, method: figure.method, dpi };
    if (chosen === "one") vscode.postMessage({ type: "saveFigure", ...common, format: file, name: nameOf(now) });
    else {
      const all = frames.map(({ run, step }) => [run, step, nameOf([{ run, step }])]);
      vscode.postMessage({ type: "saveMovie", ...common, format: chosen === "all" ? file : chosen, fps, name: nameOf(frames), frames: all });
    }
    box.close();
  }
  fill();
  save.focus();
}
