// @ts-check
/* global el, ask, state, readPlace, star, samePlace */
// A search box for places, with the names of cities from GeoNames.
"use strict";

const peopleText = (count) => (count ? `${count.toLocaleString()} people` : "");

/**
 * A search box for a city, or for a latitude and longitude.
 * @param {(place: { name: string, lat: number, lon: number }) => void} choose
 */
function placeSearch(choose) {
  /** @type {any[]} */ let found = [];
  let asked = 0;
  /** Whether Enter was pressed before the answer was there. */
  let hurry = false;
  /** @type {any} */ let timer;
  const input = el("input", {
    ...{ type: "search", placeholder: "Search a city, such as Salt Lake City, or type 40.76, -111.89", spellcheck: false },
    ariaLabel: "Search a place by name, or type its latitude and longitude",
    oninput: () => {
      hurry = false;
      clearTimeout(timer);
      timer = setTimeout(look, 120);
    },
    onfocus: () => found.length && show(),
  });
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-expanded", "false");
  const note = el("p", { className: "dim", role: "status" });
  const list = el("ul");
  const menu = el("div", { className: "place-menu model-list", hidden: true }, note, list);
  const element = el("div", { className: "place-search" }, input, menu);
  const rows = () => /** @type {HTMLElement[]} */ ([...list.querySelectorAll(".model")]);

  function show() {
    menu.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  function close() {
    menu.hidden = true;
    input.setAttribute("aria-expanded", "false");
  }

  function tell(text, isBusy = false) {
    note.textContent = text;
    note.className = isBusy ? "status busy" : "dim";
    note.hidden = !text;
  }

  function take(place) {
    found = [];
    input.value = "";
    hurry = false;
    list.replaceChildren();
    close();
    input.focus();
    choose({ name: place.name, lat: place.lat, lon: place.lon });
  }

  function fill() {
    list.replaceChildren(
      ...found.map((place) => {
        const words = [place.region, peopleText(place.population)].filter(Boolean).join(" · ");
        const isUsed = state.points.some((point) => samePlace(point, place));
        return el(
          "li",
          {},
          star(place),
          el(
            "button",
            { className: "model", title: `${place.lat.toFixed(3)}, ${place.lon.toFixed(3)}`, onclick: () => take(place) },
            el("strong", {}, place.name),
            el("span", { className: "dim" }, isUsed ? `${words} · already a point` : words),
          ),
        );
      }),
    );
  }

  async function look() {
    const mine = ++asked;
    const text = input.value.trim();
    if (!text) {
      found = [];
      close();
      return;
    }
    const typed = readPlace(text);
    if (typed) {
      found = [{ name: `Point ${state.points.length + 1}`, region: `${typed.lat}, ${typed.lon}`, population: 0, ...typed }];
      tell("");
    } else {
      show();
      // Only the first time takes long enough to see this.
      const slow = setTimeout(() => mine === asked && tell("Getting the names of cities, once, about 14 MB…", true), 700);
      try {
        const { places } = await ask("findPlaces", { text });
        if (mine !== asked) return;
        found = places.map((place) => ({
          ...{ name: place.label, lat: place.lat, lon: place.lon, population: place.population },
          region: [place.state, place.country].filter(Boolean).join(", "),
        }));
        tell(found.length ? "" : "No town with 500 people or more has this name. You can type a latitude and longitude instead.");
      } catch (error) {
        if (mine !== asked) return;
        found = [];
        tell(`The names could not be read: ${error.message} You can type a latitude and longitude instead.`);
      } finally {
        clearTimeout(slow);
      }
    }
    fill();
    show();
    if (hurry && found.length) take(found[0]);
  }

  element.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      if (menu.hidden) return;
      event.stopPropagation();
      event.preventDefault();
      close();
      input.focus();
    } else if (event.key === "Enter" && event.target === input) {
      clearTimeout(timer);
      hurry = true;
      look();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      const all = rows();
      const now = all.indexOf(/** @type {any} */ (document.activeElement?.closest("li")?.querySelector(".model")));
      const next = now + (event.key === "ArrowDown" ? 1 : -1);
      if (next < 0) input.focus();
      else all[next]?.focus();
    }
  });
  element.addEventListener("focusout", (event) => {
    const next = /** @type {Node | null} */ (event.relatedTarget);
    if (next && !element.contains(next)) close();
  });
  const outside = (event) => {
    if (!element.isConnected) document.removeEventListener("pointerdown", outside);
    else if (!element.contains(event.target)) close();
  };
  // Later, because the box is not on the page yet.
  setTimeout(() => document.addEventListener("pointerdown", outside));
  /** Show the stars again after a place was saved. */
  const refresh = () => {
    if (menu.hidden) return;
    const all = [...list.querySelectorAll("button")];
    const held = all.indexOf(/** @type {any} */ (document.activeElement));
    fill();
    list.querySelectorAll("button")[held]?.focus();
  };
  return { element, refresh };
}
