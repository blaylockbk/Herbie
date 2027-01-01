// @ts-check
/* global el, ask, group, vscode, state, pad, codeOf, megabytes, sameFile */
// Downloads the data that an image or a movie is made of, or gives the command for it.
"use strict";

/** What was chosen last, for the next image. */
const dataChoice = { joined: false };

/** A button that opens the box below. A right click on the image does the same. */
function dataButton(image) {
  const title = "Download only the fields that this is made of, or copy the command for it. A right click on the image does the same.";
  return el("button", { title, onclick: () => askData(image) }, "Download Data…");
}

/** Buttons of which one is chosen, each with a few words. */
function choices(title, name, items, value, onchange) {
  return group(
    title,
    ...items.map(([text, words, item]) => {
      const input = el("input", { type: "radio", name, checked: item === value, onchange: () => onchange(item) });
      return el("label", { className: "data-choice" }, input, el("span", {}, el("strong", {}, text), el("span", { className: "dim" }, words)));
    }),
  );
}

/** Open a box on top of the page, with some buttons and one that closes it. */
function dialogBox(name, content, buttons) {
  document.querySelector(".data-box")?.remove();
  const before = /** @type {HTMLElement | null} */ (document.activeElement);
  const title = el("h3", { id: "data-title" }, name);
  const box = el(
    "dialog",
    // A click beside the box closes it.
    { className: "data-box", onclose: () => (box.remove(), before?.focus({ preventScroll: true })), onclick: (event) => event.target === box && box.close() },
    el("div", { className: "data-inside" }, title, ...content, el("div", { className: "buttons" }, ...buttons, el("button", { onclick: () => box.close() }, "Close"))),
  );
  box.setAttribute("aria-labelledby", "data-title");
  document.body.append(box);
  box.showModal();
  return box;
}

/** Let the user download the data of an image, or of the movie that it belongs to. */
async function askData(image) {
  const about = el("p", { className: "status busy", role: "status" }, "Looking at the files…");
  const times = el("div");
  const saving = el("div");
  const code = el("div");
  const button = (text, onclick, className = "") => el("button", { className, disabled: true, onclick }, text);
  const download = button("Download", () => fetchData(), "primary");
  const copy = button("Copy Command", () => vscode.postMessage({ type: "copy", text: part().command }));
  const terminal = button("Run in Terminal", () => {
    box.close();
    vscode.postMessage({ type: "terminal", text: part().command });
  });
  const python = button("View Python", () => {
    box.close();
    vscode.postMessage({ type: "showCode", text: part().python });
  });
  const box = dialogBox("Download Data", [about, times, saving, code], [download, terminal, copy, python]);

  /** @type {any} */ let params = null;
  /** @type {{ run: string, step: number }[]} */ let frames = [];
  /** @type {any} */ let plan = null;
  let all = false;
  const isJoined = () => dataChoice.joined && plan.canJoin !== false;
  const part = () => plan[isJoined() ? "joined" : "separate"];
  const asked = () => (all ? { ...params, frames: frames.map(({ run, step }) => [run, step]) } : params);

  function showSaving() {
    const items = [
      ["Separate files", "One for each file they come from, in the download folder", false],
      ...(plan.canJoin === false ? [] : [["One GRIB file", "Everything joined into a single file", true]]),
    ];
    saving.replaceChildren(choices("Save as", "data-saving", items, isJoined(), (value) => {
      dataChoice.joined = value;
      showCode();
    }));
  }
  function showCode() {
    const { command } = part();
    code.replaceChildren(
      command
        ? el("pre", { className: "code", tabIndex: 0 }, command)
        : el("p", { className: "dim" }, "One command cannot do this, because it takes different fields or times of several files. Use Download, or the Python code, which does the same."),
    );
    copy.disabled = terminal.disabled = !command;
  }
  async function look() {
    plan = null;
    for (const one of [download, terminal, copy, python]) one.disabled = true;
    about.className = "status busy";
    about.textContent = "Looking at the files…";
    const wish = asked();
    try {
      const found = await ask("dataPlan", wish);
      if (!box.open || Boolean(wish.frames) !== all) return; // The other choice is on its way.
      plan = found;
    } catch (error) {
      if (!box.open) return;
      about.className = "status error";
      about.textContent = error.message;
      code.replaceChildren();
      return;
    }
    const most = 6;
    const more = plan.fields.length - most;
    const names = plan.fields.slice(0, most).join(", ") + (more > 0 ? ` and ${more.toLocaleString()} more` : "");
    const files = `${plan.files.toLocaleString()} file${plan.files === 1 ? "" : "s"}`;
    about.className = "status";
    about.textContent =
      `Only what the picture needs: ${names}. From ${files}${plan.size ? `, about ${megabytes(plan.size)}` : ""}.` +
      (plan.left ? ` ${plan.left.toLocaleString()} without data ${plan.left === 1 ? "is" : "are"} left out.` : "");
    showSaving();
    showCode();
    download.disabled = python.disabled = false;
  }
  function fetchData() {
    vscode.postMessage({ type: "fetch", params: asked(), joined: isJoined(), name: plan.name, files: plan.files, size: plan.size });
    box.close();
  }

  try {
    const { params: make, frames: movie } = codeOf.get(image) ?? {};
    if (!make) throw new Error("There is no image yet.");
    params = await make();
    frames = movie?.() ?? [];
  } catch (error) {
    about.className = "status error";
    about.textContent = error.message;
    return;
  }
  // Any provider will do for the other files, if the user has not chosen one.
  if (params.model === state.model) params = { ...params, provider: state.provider };
  if (frames.length > 1 && frames.some((frame) => sameFile(frame, params))) {
    all = true;
    const items = [
      [`All ${frames.length.toLocaleString()} files of the movie`, "", true],
      ["Only this one", `Run ${params.run} UTC, F${pad(params.step)}`, false],
    ];
    times.append(choices("Times", "data-times", items, all, (value) => {
      all = value;
      look();
    }));
  }
  await look();
}
