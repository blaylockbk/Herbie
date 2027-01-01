// @ts-check
// A map that can be moved and zoomed. It draws the values themselves, in the
// projection of the model, so nothing is loaded from a map service.
"use strict";

const NO_VALUE = 65535;
const NO_WIND = -32768;
/** Land where the values are too low to show; python/maps.py has the same. */
const LAND_COLOR = "#e4e4e4";
/** Pixels between wind barbs, for each density. */
const BARB_SPACING = [72, 52, 38, 28, 21];

function bytes(text) {
  const letters = atob(text);
  const found = new Uint8Array(letters.length); // Much faster than Uint8Array.from.
  for (let i = 0; i < found.length; i++) found[i] = letters.charCodeAt(i);
  return found;
}

/** Color of the night; python/sun.py has the same, and the same heights of the sun. */
const NIGHT_COLOR = [38, 38, 46];
/** Height of the sun when it rises or sets, and at the end of twilight, in degrees. */
const [SUNSET, DARK] = [-0.833, -6];

/**
 * Return the direction from the center of the earth to the sun, as a point on a sphere.
 * It is right to about 0.01 degrees; `direction` in python/sun.py does the same.
 */
function sunAt(time) {
  const days = time.getTime() / 864e5 - 10957.5; // Since 2000-01-01 12:00.
  const [sin, cos] = [Math.sin, Math.cos].map((of) => (degrees) => of((degrees * Math.PI) / 180));
  const anomaly = 357.528 + 0.9856003 * days;
  const along = 280.46 + 0.9856474 * days + 1.915 * sin(anomaly) + 0.02 * sin(2 * anomaly);
  const tilt = 23.439 - 4e-7 * days;
  const turned = 280.46061837 + 360.98564736629 * days; // How far the earth has turned.
  const [x, y, z] = [cos(along), cos(tilt) * sin(along), sin(tilt) * sin(along)];
  return [x * cos(turned) + y * sin(turned), y * cos(turned) - x * sin(turned), z];
}

/** Gray and white squares, which say that there is nothing, like in a program for pictures. */
function checkerboard() {
  const size = 8;
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 2 * size;
  const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
  context.fillStyle = "#fff";
  context.fillRect(0, 0, 2 * size, 2 * size);
  context.fillStyle = "#d4d4d4";
  context.fillRect(0, 0, size, size);
  context.fillRect(size, size, size, size);
  return canvas;
}

/** Pixels around the name of a city, for each density. */
const CITY_SPACE = [44, 24, 12, 5, 1];
/** Views wider than this, in kilometers, only have cities with this many people or more. */
const LEAST_PEOPLE = [[9000, 2e6], [4000, 3e5], [2000, 6e4], [900, 1.5e4], [400, 4000]];

/** How many people a city must have to be on the map; `least` in python/cities.py is the same. */
const leastPeople = (across, density) => (LEAST_PEOPLE.find(([wide]) => across > wide)?.[1] ?? 0) * 4 ** (3 - density);

/** Views with more kilometers than this have no lines of states and counties. */
const WIDE = 15_000;

/** @typedef {{ fine: Path2D, coarse: Path2D, box: number[] }} Tile */

class HerbieMap {
  /**
   * @param {any} data what maps.interactive() in python/maps.py returns
   * @param {(box: number[]) => void} onArea the user has drawn a box
   */
  constructor(data, onArea) {
    this.onArea = onArea;
    this.lines = [];
    /** @type {null | { tiles: Tile[], lines: any[] | null }} */ this.counties = null;
    /** @type {null | { land: Path2D, lakes: Path2D }} */ this.ground = null;
    this.contours = new Map();
    /** @type {any} */ this.wind = null;
    /** The wind of the other run of a difference. */
    /** @type {any} */ this.faintWind = null;
    /** @type {null | { points: any[], now: any, label: string }} */ this.track = null;
    /** @type {null | { name: string, x: number, y: number, people: number, width: number }[]} */ this.cities = null;
    this.cityDensity = 3;
    this.cityOpacity = 0.9;
    this.density = 3;
    this.opacity = 0.8;
    /** @type {Date | null} */ this.valid = null; // The time of the map.
    this.showsNight = false;
    this.nightOpacity = 0.3;
    /** @type {any} */ this.night = null; // Its picture and the line around it, for one time.
    /** @type {string[] | null} */ this.names = null; // Of categories.
    /** @type {null | (null | number[])[]} */ this.line = null; // That of a cross-section.
    /** @type {number[] | null} */ this.marker = null; // A place to mark.
    /** @type {null | ((lat: number, lon: number) => void)} */ this.onPoint = null;
    /** @type {null | (() => void)} */ this.onMove = null; // The user has moved or zoomed the map.
    /** @type {null | ((place: number[] | null) => void)} */ this.onHover = null; // The pointer is there, or gone.
    /** @type {number[] | null} */ this.pointer = null; // Pixels of the mouse on this map.
    /** @type {number[] | null} */ this.pointed = null; // Place of the mouse on another map.

    this.element = document.createElement("div");
    this.element.className = "canvas";
    this.canvas = document.createElement("canvas");
    this.canvas.tabIndex = 0;
    this.canvas.setAttribute("role", "img");
    this.readout = document.createElement("output");
    this.readout.textContent = "Scroll to zoom, drag to move";
    this.cross = document.createElement("div");
    this.cross.className = "cross";
    this.cross.hidden = true;
    this.element.append(this.canvas, this.cross, this.readout);

    // The colored image, one pixel for each value.
    this.image = document.createElement("canvas");
    this.setData(data);

    this.listen();
    this.observer = new ResizeObserver(() => this.resize());
    this.observer.observe(this.canvas);
  }

  dispose() {
    this.observer.disconnect();
  }

  /** Take other values. The view stays if the area is the same; else this returns true. */
  setData(data) {
    const moved = this.data !== undefined && this.data.key !== data.key;
    this.data = data;
    if (this.blank) this.readout.textContent = "";
    this.blank = "";
    // Those of a movie are bytes already.
    this.values = new Uint16Array((typeof data.values === "string" ? bytes(data.values) : data.values).buffer);
    this.sphere = new Float32Array(bytes(data.sphere).buffer);
    this.inside = data.regridded ? this.cells() : null;
    this.image.width = data.columns;
    this.image.height = data.rows;
    this.canvas.setAttribute(
      "aria-label",
      `Interactive map: ${data.title}. Arrow keys move it, plus and minus zoom.`,
    );
    if (moved) {
      this.lines = [];
      this.counties = null;
      this.cities = null;
      this.ground = null;
      this.contours.clear();
      this.wind = null;
      this.faintWind = null;
      this.track = null;
      this.first = null;
      this.reset();
    }
    return moved;
  }

  /** A white picture of the cells that have values, for models whose area is not a rectangle. */
  cells() {
    const { rows, columns } = this.data;
    const canvas = document.createElement("canvas");
    canvas.width = columns;
    canvas.height = rows;
    const context = /** @type {CanvasRenderingContext2D} */ (canvas.getContext("2d"));
    const picture = context.createImageData(columns, rows);
    const pixels = new Uint32Array(picture.data.buffer);
    for (let row = 0; row < rows; row++) {
      const from = (rows - 1 - row) * columns; // The first row is the southernmost.
      for (let i = 0; i < columns; i++) if (this.values[from + i] !== NO_VALUE) pixels[row * columns + i] = 0xffffffff;
    }
    context.putImageData(picture, 0, 0);
    return canvas;
  }

  /** Say that there is no data for this time, instead of showing the values of another one. */
  setBlank(reason) {
    this.blank = reason;
    this.readout.textContent = "No data";
    this.canvas.setAttribute("aria-label", `Interactive map without data. ${reason}`);
    this.draw();
  }

  // --- What is drawn --------------------------------------------------------

  /**
   * Color the values.
   * @param {Uint8Array} colors red, green and blue of 256 colors
   * @param {(value: number) => number} partOf place of a value among them, 0 to 1
   * @param {boolean} reverse
   * @param {string | null} hidden color of values that are too low to show, "#rrggbb"
   */
  setColors(colors, partOf, reverse, hidden) {
    const { rows, columns, low, scale, hideBelow } = this.data;
    // Look every possible code up once, instead of every value.
    const table = new Uint32Array(NO_VALUE + 1);
    const [red, green, blue] = (hidden?.match(/\w\w/g) ?? []).map((part) => parseInt(part, 16));
    const sea = hidden ? ((255 << 24) | (blue << 16) | (green << 8) | red) >>> 0 : 0;
    for (let code = 0; code < NO_VALUE; code++) {
      const value = low + code * scale;
      if (hideBelow !== null && value < hideBelow) {
        table[code] = sea;
        continue;
      }
      const part = partOf(value);
      const i = 3 * Math.round(255 * (reverse ? 1 - part : part));
      table[code] = (255 << 24) | (colors[i + 2] << 16) | (colors[i + 1] << 8) | colors[i];
    }
    const context = /** @type {CanvasRenderingContext2D} */ (this.image.getContext("2d"));
    const picture = context.createImageData(columns, rows);
    const pixels = new Uint32Array(picture.data.buffer);
    for (let row = 0; row < rows; row++) {
      const from = (rows - 1 - row) * columns; // The first row is the southernmost.
      for (let i = 0; i < columns; i++) pixels[row * columns + i] = table[this.values[from + i]];
    }
    context.putImageData(picture, 0, 0);
    this.draw();
  }

  /** Numbers of the categories that are on the map. */
  categories() {
    const { low, scale } = this.data;
    const codes = [...new Set(this.values)].filter((code) => code !== NO_VALUE);
    const numbers = new Set(codes.map((code) => Math.round(low + code * scale)));
    return [...numbers].filter((number) => this.names?.[number - 1]).sort((a, b) => a - b);
  }

  static path(points) {
    const path = new Path2D();
    path.moveTo(points[0], points[1]);
    for (let i = 2; i < points.length; i += 2) path.lineTo(points[i], points[i + 1]);
    return path;
  }

  /**
   * Put lines in tiles, so that only those in view are drawn, and simpler ones from far away.
   * @returns {Tile[]}
   */
  tiles(parts) {
    const [x0, x1, y0, y1] = this.data.box;
    const size = Math.max(x1 - x0, y1 - y0) / 16;
    const tiles = new Map();
    const most = 200; // Numbers of one piece of a long line, such as a coast.
    for (const line of parts) {
      for (let start = 0; start < line.length - 2; start += most) {
        const part = line.slice(start, start + most + 2); // The next one begins at the last point.
        const key = `${Math.floor(part[0] / size)} ${Math.floor(part[1] / size)}`;
        let tile = tiles.get(key);
        if (!tile) {
          tile = { fine: new Path2D(), coarse: new Path2D(), box: [Infinity, -Infinity, Infinity, -Infinity] };
          tiles.set(key, tile);
        }
        const { box } = tile;
        const few = part.slice(0, 2);
        for (let i = 0; i < part.length; i += 2) {
          const [x, y] = [part[i], part[i + 1]];
          box[0] = Math.min(box[0], x);
          box[1] = Math.max(box[1], x);
          box[2] = Math.min(box[2], y);
          box[3] = Math.max(box[3], y);
          const far = Math.hypot(x - few[few.length - 2], y - few[few.length - 1]) > this.gap();
          if (far || i === part.length - 2) few.push(x, y);
        }
        tile.fine.addPath(HerbieMap.path(part));
        tile.coarse.addPath(HerbieMap.path(few));
      }
    }
    return [...tiles.values()];
  }

  /** The smallest detail of simple lines: less than a pixel or two on a map of everything. */
  gap() {
    const [x0, x1, y0, y1] = this.data.box;
    return Math.max(x1 - x0, y1 - y0) / 1280;
  }

  /** Draw the lines that are in view. The canvas has the coordinates of the map. */
  paintTiles(context, tiles) {
    const [w, h] = [this.canvas.clientWidth / this.zoom / 2, this.canvas.clientHeight / this.zoom / 2];
    const far = this.gap() * this.zoom < 1.5;
    for (const { fine, coarse, box } of tiles) {
      const seen = box[0] < this.x + w && box[1] > this.x - w && box[2] < this.y + h && box[3] > this.y - h;
      if (seen) context.stroke(far ? coarse : fine);
    }
  }

  layered(lines) {
    const widths = { coast: 1.1, borders: 0.8, states: 0.5 };
    return Object.entries(lines).map(([name, parts]) => ({
      ...{ tiles: this.tiles(parts), width: widths[name], fine: name === "states" },
    }));
  }

  setLines(lines) {
    this.lines = this.layered(lines);
    this.draw();
  }

  /** Kilometers from the left to the right of the view, about. */
  across() {
    const [x0, x1, y0, y1] = this.data.box;
    const kilometers = y1 - y0 > 400 ? 0.001 : 111;
    const view = this.zoom ? this.canvas.clientWidth / this.zoom : Infinity; // Not shown yet.
    return Math.min(x1 - x0, view) * kilometers;
  }

  /**
   * Show the borders of counties, or remove them if there are none. The other lines are
   * then those that fit them.
   * @param {null | { counties: number[][], base: any }} found
   */
  setCounties(found) {
    this.counties = found && {
      tiles: this.tiles(found.counties),
      lines: found.base && this.layered(found.base),
    };
    this.draw();
  }

  /** Show the names of cities, the largest first, or remove them if there are none. */
  setCities(found) {
    this.cities =
      found && found.names.map((name, i) => ({ name, x: found.x[i], y: found.y[i], people: found.people[i], width: 0 }));
    this.draw();
  }

  setCityStyle(density, opacity) {
    this.cityDensity = density;
    this.cityOpacity = opacity;
    this.draw();
  }

  /** Show land below the values, from rings of the land and of its lakes. */
  setLand({ land, lakes }) {
    const join = (rings) => {
      const path = new Path2D();
      for (const ring of rings) path.addPath(HerbieMap.path(ring));
      return path;
    };
    this.ground = { land: join(land), lakes: join(lakes) };
    this.draw();
  }

  /** Show contours, or remove them if there are none. Those with `faint` are of the other run of a difference. */
  setContours(kind, contours) {
    if (contours) {
      const lines = contours.lines.map(({ level, points, dashed }) => ({
        ...{ level, points, dashed },
        path: HerbieMap.path(points),
      }));
      this.contours.set(kind, { ...contours, lines });
    } else {
      this.contours.delete(kind);
    }
    this.draw();
  }

  /** Show the line of a cross-section from A to B, or remove it. */
  setLine(line) {
    this.line = line ?? null;
    this.draw();
  }

  /** Show the track of a storm and where it is now, or remove it. */
  setTrack(track) {
    this.track = track;
    this.draw();
  }

  /** Show wind barbs, or remove them if there is no wind. The faint ones are of the other run of a difference. */
  setBarbs(wind, faint = false) {
    this[faint ? "faintWind" : "wind"] = wind && {
      ...wind,
      u: new Int16Array(bytes(wind.u).buffer),
      v: new Int16Array(bytes(wind.v).buffer),
    };
    this.draw();
  }

  setBarbStyle(density, opacity) {
    this.density = density;
    this.opacity = opacity;
    this.draw();
  }

  setNight(on, opacity) {
    this.showsNight = on;
    this.nightOpacity = opacity;
    this.draw();
  }

  /** Find where it is night at the time of the map. */
  findNight() {
    const { valid, sphere } = this;
    if (!valid) return null;
    if (this.night?.sphere === sphere && this.night.time === valid.getTime()) return this.night;
    const size = 129; // As in latLon.
    const [sx, sy, sz] = sunAt(valid);
    const heights = new Float32Array(size * size); // The sine of the height of the sun.
    for (let i = 0; i < heights.length; i++) heights[i] = sphere[3 * i] * sx + sphere[3 * i + 1] * sy + sphere[3 * i + 2] * sz;
    const [sunset, dark] = [SUNSET, DARK].map((height) => Math.sin((height * Math.PI) / 180));

    // The shade gets darker during twilight.
    const fine = 3;
    const wide = (size - 1) * fine;
    const image = document.createElement("canvas");
    image.width = image.height = wide;
    const context = /** @type {CanvasRenderingContext2D} */ (image.getContext("2d"));
    const picture = context.createImageData(wide, wide);
    const pixels = new Uint32Array(picture.data.buffer);
    const [red, green, blue] = NIGHT_COLOR;
    const color = (blue << 16) | (green << 8) | red;
    for (let row = 0; row < wide; row++) {
      const v = (wide - row - 0.5) / fine; // The first row of the sphere is the southernmost.
      const j = Math.floor(v);
      const b = v - j;
      for (let column = 0; column < wide; column++) {
        const u = (column + 0.5) / fine;
        const i = Math.floor(u);
        const a = u - i;
        const at = j * size + i;
        const height =
          (heights[at] * (1 - a) + heights[at + 1] * a) * (1 - b) + (heights[at + size] * (1 - a) + heights[at + size + 1] * a) * b;
        // Places that are not on the earth have no number, and stay clear.
        const part = Math.min(1, Math.max(0, (sunset - height) / (sunset - dark))) || 0;
        pixels[row * wide + column] = ((Math.round(255 * part) << 24) | color) >>> 0;
      }
    }
    context.putImageData(picture, 0, 0);
    if (this.inside) {
      // Not where the model has no data.
      context.globalCompositeOperation = "destination-in";
      context.drawImage(this.inside, 0, 0, wide, wide);
    }

    // The line of sunrise and sunset crosses the sides of some cells.
    const [x0, x1, y0, y1] = this.data.box;
    const line = new Path2D();
    const x = (i) => x0 + ((x1 - x0) * i) / (size - 1);
    const y = (j) => y0 + ((y1 - y0) * j) / (size - 1);
    for (let j = 0; j < size - 1; j++) {
      for (let i = 0; i < size - 1; i++) {
        const corners = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]];
        const over = corners.map(([p, q]) => heights[q * size + p] - sunset);
        if (over.some(Number.isNaN)) continue;
        const points = [];
        for (let k = 0; k < 4; k++) {
          const next = (k + 1) % 4;
          if (over[k] < 0 === over[next] < 0) continue;
          const part = over[k] / (over[k] - over[next]);
          points.push([0, 1].map((n) => corners[k][n] + part * (corners[next][n] - corners[k][n])));
        }
        for (let k = 0; k + 1 < points.length; k += 2) {
          line.moveTo(x(points[k][0]), y(points[k][1]));
          line.lineTo(x(points[k + 1][0]), y(points[k + 1][1]));
        }
      }
    }
    this.night = { sphere, time: valid.getTime(), image, line };
    return this.night;
  }

  // --- View -----------------------------------------------------------------

  resize() {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    if (!width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    this.canvas.width = Math.round(width * ratio);
    this.canvas.height = Math.round(height * ratio);
    // The view stays the same when the map gets another size.
    if (this.zoom !== undefined && this.width) this.zoom *= width / this.width;
    this.width = width;
    if (this.zoom === undefined) this.show(this.first ?? this.data.box);
    else this.draw();
  }

  get smallestZoom() {
    const [x0, x1, y0, y1] = this.data.box;
    return Math.min(this.canvas.clientWidth / (x1 - x0), this.canvas.clientHeight / (y1 - y0));
  }

  reset() {
    this.show(this.data.box);
  }

  /** Go back to the view that the map had at first. */
  home() {
    this.show(this.first ?? this.data.box);
    this.onMove?.();
  }

  /**
   * Start with a part of the map, also if the map does not have its size yet. With `stay`,
   * it is only the view to go back to.
   */
  startAt(box, stay = false) {
    this.first = box;
    if (this.zoom !== undefined && !stay) this.show(box);
  }

  /** The middle of the view and its width, which another map of the same area can take. */
  getView() {
    // The page may have given it another size just now, for which the zoom does not count yet.
    return [this.x, this.y, (this.width || this.canvas.clientWidth) / this.zoom];
  }

  setView([x, y, across]) {
    if (!this.canvas.clientWidth) return;
    Object.assign(this, { x, y, zoom: this.canvas.clientWidth / across, width: this.canvas.clientWidth });
    this.draw();
  }

  /** Move the map so that a box fills it. */
  show([x0, x1, y0, y1]) {
    this.zoom = Math.min(this.canvas.clientWidth / (x1 - x0), this.canvas.clientHeight / (y1 - y0));
    this.x = (x0 + x1) / 2;
    this.y = (y0 + y1) / 2;
    this.draw();
  }

  /** The part of the data that is visible now. */
  view() {
    const [x0, x1, y0, y1] = this.data.box;
    if (this.zoom === undefined) return this.first ?? this.data.box; // It has no size yet.
    const [left, top] = this.place(0, 0);
    const [right, bottom] = this.place(this.canvas.clientWidth, this.canvas.clientHeight);
    // Less than a pixel from the edge of the data, it is the edge.
    const inside = (value, edge, sign) => ((value - edge) * sign < 1 / this.zoom ? edge : value);
    return [inside(left, x0, 1), inside(right, x1, -1), inside(bottom, y0, 1), inside(top, y1, -1)];
  }

  /** Place on the map of a point on the screen. */
  place(px, py) {
    return [
      this.x + (px - this.canvas.clientWidth / 2) / this.zoom,
      this.y - (py - this.canvas.clientHeight / 2) / this.zoom,
    ];
  }

  zoomAt(factor, px = this.canvas.clientWidth / 2, py = this.canvas.clientHeight / 2) {
    if (this.zoom === undefined) return; // It has no size yet.
    const [x, y] = this.place(px, py);
    const cell = (this.data.box[1] - this.data.box[0]) / this.data.columns;
    const zoom = Math.min(60 / cell, Math.max(this.smallestZoom * 0.8, this.zoom * factor));
    this.x = x - ((x - this.x) * this.zoom) / zoom;
    this.y = y - ((y - this.y) * this.zoom) / zoom;
    this.zoom = zoom;
    this.draw();
    this.onMove?.();
  }

  move(dx, dy) {
    if (this.zoom === undefined) return;
    const [x0, x1, y0, y1] = this.data.box;
    this.x = Math.min(x1, Math.max(x0, this.x - dx / this.zoom));
    this.y = Math.min(y1, Math.max(y0, this.y + dy / this.zoom));
    this.draw();
    this.onMove?.();
  }

  // --- Drawing --------------------------------------------------------------

  draw() {
    if (this.waiting || this.zoom === undefined) return;
    this.waiting = true;
    requestAnimationFrame(() => {
      this.waiting = false;
      this.paint();
    });
  }

  paint() {
    const context = /** @type {CanvasRenderingContext2D} */ (this.canvas.getContext("2d"));
    const ratio = window.devicePixelRatio || 1;
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const [x0, x1, y0, y1] = this.data.box;
    const { zoom } = this;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    const left = width / 2 + (x0 - this.x) * zoom;
    const top = height / 2 - (y1 - this.y) * zoom;
    // The model is white where it has no values, and the rest is a checkerboard.
    context.imageSmoothingEnabled = false;
    context.fillStyle = "#fff";
    if (this.inside) context.drawImage(this.inside, left, top, (x1 - x0) * zoom, (y1 - y0) * zoom);
    else context.fillRect(left, top, (x1 - x0) * zoom, (y1 - y0) * zoom);
    if (this.ground) {
      context.save();
      context.globalCompositeOperation = "source-atop";
      context.transform(zoom, 0, 0, -zoom, width / 2 - this.x * zoom, height / 2 + this.y * zoom);
      context.fillStyle = LAND_COLOR;
      context.fill(this.ground.land, "evenodd"); // Rings inside of others are holes.
      context.fillStyle = "#fff";
      context.fill(this.ground.lakes, "evenodd");
      context.restore();
    }
    context.save();
    context.globalCompositeOperation = "destination-over";
    this.checks ??= /** @type {CanvasPattern} */ (context.createPattern(checkerboard(), "repeat"));
    context.fillStyle = this.checks;
    context.fillRect(0, 0, width, height);
    context.restore();
    // Close up, every cell of the model is shown as it is.
    context.imageSmoothingEnabled = ((x1 - x0) * zoom) / this.data.columns < 1.5;
    context.imageSmoothingQuality = "high";
    if (!this.blank) context.drawImage(this.image, left, top, (x1 - x0) * zoom, (y1 - y0) * zoom);
    const night = this.showsNight && !this.blank ? this.findNight() : null;
    if (night) {
      context.save();
      context.imageSmoothingEnabled = true;
      context.globalAlpha = this.nightOpacity;
      context.drawImage(night.image, left, top, (x1 - x0) * zoom, (y1 - y0) * zoom);
      context.restore();
    }

    context.save();
    context.beginPath();
    context.rect(left, top, (x1 - x0) * zoom, (y1 - y0) * zoom);
    context.clip();
    context.save();
    context.transform(zoom, 0, 0, -zoom, width / 2 - this.x * zoom, height / 2 + this.y * zoom);
    context.lineJoin = "round";
    context.strokeStyle = "#1a1a1a";
    // On a map of the world, the borders of states would hide the colors.
    const across = this.across();
    const wide = across > WIDE;
    if (this.counties && !wide) {
      // Thin on a map of the whole country, where they are close together.
      const far = across > 2500;
      context.lineWidth = (far ? 0.25 : 0.5) / zoom;
      this.paintTiles(context, this.counties.tiles);
    }
    for (const { tiles, width: line, fine } of (!wide && this.counties?.lines) || this.lines) {
      if (fine && wide) continue;
      context.lineWidth = line / zoom;
      this.paintTiles(context, tiles);
    }
    if (night) {
      context.save();
      context.lineCap = "round";
      for (const [color, line] of [["#ffffffb0", 3], [`rgb(${NIGHT_COLOR.join(" ")})`, 1.5]]) {
        context.strokeStyle = /** @type {string} */ (color);
        context.lineWidth = Number(line) / zoom;
        context.stroke(night.line);
      }
      context.restore();
    }
    const contours = this.blank ? [] : [...this.contours.values()];
    // The faint ones are below the others.
    contours.sort((a, b) => Number(Boolean(b.faint)) - Number(Boolean(a.faint)));
    for (const { lines, color, dashed, width: line, halo, faint } of contours) {
      const dash = faint ? [3 / zoom, 3 / zoom] : [5 / zoom, 3 / zoom];
      context.globalAlpha = faint ? 0.55 : 1;
      if (halo) {
        // On dark colors, the line alone would not be seen.
        context.setLineDash([]);
        context.strokeStyle = "#ffffffd0";
        context.lineWidth = (line + 2) / zoom;
        for (const { path } of lines) context.stroke(path);
      }
      context.strokeStyle = color;
      context.lineWidth = line / zoom;
      for (const { path, dashed: mine } of lines) {
        context.setLineDash(dashed || mine || faint ? dash : []);
        context.stroke(path);
      }
    }
    context.restore();
    if (!this.blank) {
      if (this.faintWind) this.paintBarbs(context, this.faintWind, true);
      if (this.wind) this.paintBarbs(context, this.wind);
      this.paintLabels(context);
      if (this.track) this.paintTrack(context);
    }
    context.restore();
    if (this.blank) this.paintBlank(context);
    if (!this.inside) {
      context.strokeStyle = "#555";
      context.lineWidth = 1;
      context.strokeRect(left, top, (x1 - x0) * zoom, (y1 - y0) * zoom);
    }

    if (this.line) this.paintLine(context);
    if (this.marker) {
      const px = width / 2 + (this.marker[0] - this.x) * zoom;
      const py = height / 2 - (this.marker[1] - this.y) * zoom;
      context.beginPath();
      context.arc(px, py, 6, 0, 2 * Math.PI);
      context.strokeStyle = "#fff";
      context.lineWidth = 5;
      context.stroke();
      context.strokeStyle = "#000";
      context.lineWidth = 2;
      context.stroke();
    }
    if (this.drawn) {
      const [ax, ay, bx, by] = this.drawn;
      context.strokeStyle = "#e2192a";
      context.lineWidth = 2;
      context.strokeRect(Math.min(ax, bx), Math.min(ay, by), Math.abs(bx - ax), Math.abs(by - ay));
    }
    // The values or the view may be others now, such as in a movie.
    if (this.pointer) this.hover(this.pointer);
    else if (this.pointed) this.showPointed(this.pointed);
  }

  /** Write on the view that there is no data, and why. */
  paintBlank(context) {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    context.save();
    context.textAlign = "center";
    context.textBaseline = "middle";
    context.font = "13px sans-serif";
    // Long reasons go on in the next line.
    const lines = [""];
    for (const word of this.blank.split(/\s+/)) {
      const longer = `${lines[lines.length - 1]} ${word}`.trim();
      if (context.measureText(longer).width > Math.min(460, width - 60)) lines.push(word);
      else lines[lines.length - 1] = longer;
    }
    const wide = Math.max(150, ...lines.map((line) => context.measureText(line).width)) + 36;
    const high = 58 + 18 * lines.length;
    const top = (height - high) * 0.3; // Above the middle, where the point of a time series is.
    context.fillStyle = "#fffffff0";
    context.strokeStyle = "#888";
    context.fillRect((width - wide) / 2, top, wide, high);
    context.strokeRect((width - wide) / 2, top, wide, high);
    context.fillStyle = "#333";
    lines.forEach((line, i) => context.fillText(line, width / 2, top + 56 + 18 * i));
    context.font = "bold 22px sans-serif";
    context.fillText("No data", width / 2, top + 26);
    context.restore();
  }

  /** Draw wind barbs, as many as there is space for. */
  paintBarbs(context, wind, faint = false) {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const { box, rows, columns, u, v } = wind;
    const cell = (box[1] - box[0]) / columns;
    const wanted = BARB_SPACING[this.density - 1];
    // The distance only changes in steps, and the places are the same wherever the
    // map is moved, so that the barbs do not swim around. The factor is about 1.4.
    const step = Math.max(1, Math.round(2 ** (Math.ceil(2 * Math.log2(wanted / this.zoom / cell)) / 2)));
    const size = Math.min(24, Math.max(13, wanted * 0.6));
    const [x0, , y0] = box;
    const [left, top] = this.place(0, 0);
    const [right, bottom] = this.place(width, height);
    const first = (from, origin) => Math.max(0, Math.floor((from - origin) / cell / step)) * step;
    const path = new Path2D();
    const flags = new Path2D();
    for (let row = first(bottom, y0) + (step >> 1); row < rows; row += step) {
      const y = y0 + (row + 0.5) * cell;
      if (y > top) break;
      for (let column = first(left, x0) + (step >> 1); column < columns; column += step) {
        const x = x0 + (column + 0.5) * cell;
        if (x > right) break;
        const i = row * columns + column;
        if (u[i] === NO_WIND || v[i] === NO_WIND) continue;
        const px = width / 2 + (x - this.x) * this.zoom;
        const py = height / 2 - (y - this.y) * this.zoom;
        HerbieMap.barb(path, flags, px, py, u[i] / 10, v[i] / 10, size, this.latLon(x, y)[0] < 0);
      }
    }
    context.save();
    context.globalAlpha = this.opacity * (faint ? 0.4 : 1);
    context.lineJoin = context.lineCap = "round";
    if (!faint) {
      context.strokeStyle = "#fff";
      context.lineWidth = 2.8;
      context.stroke(path);
    }
    context.strokeStyle = context.fillStyle = "#000";
    context.lineWidth = 1.1;
    context.stroke(path);
    context.fill(flags);
    context.restore();
  }

  /**
   * Add a wind barb to a path. It points to where the wind comes from; a half barb
   * is 5 knots, a full one 10 and a flag 50.
   */
  static barb(path, flags, px, py, u, v, size, south) {
    const speed = Math.hypot(u, v);
    let left = Math.round(speed / 5) * 5;
    if (left === 0) {
      path.moveTo(px + 2, py);
      path.arc(px, py, 2, 0, 2 * Math.PI);
      return;
    }
    // Along the staff, and to the side of the barbs. On the screen, y goes down.
    const [ax, ay] = [-u / speed, v / speed];
    const side = south ? -1 : 1;
    const [bx, by] = [-ay * side, ax * side];
    const at = (along, across) => [px + ax * along + bx * across, py + ay * along + by * across];
    const line = (...points) => {
      path.moveTo(...points[0]);
      for (const point of points.slice(1)) path.lineTo(...point);
    };
    const [gap, long] = [size * 0.15, size * 0.42];
    line([px, py], at(size, 0));
    let place = size;
    for (; left >= 50; left -= 50) {
      const flag = [at(place, 0), at(place, long), at(place - gap * 1.4, 0)];
      line(...flag, flag[0]);
      flags.moveTo(...flag[0]);
      flags.lineTo(...flag[1]);
      flags.lineTo(...flag[2]);
      flags.closePath();
      place -= gap * 1.9;
    }
    for (; left >= 10; left -= 10) {
      line(at(place, 0), at(place + gap * 0.9, long));
      place -= gap;
    }
    if (left) {
      if (place === size) place -= gap; // Not at the end, where it looks like a full one.
      line(at(place, 0), at(place + gap * 0.45, long / 2));
    }
  }

  /** Write the highs and lows, the strongest first, and return the places they take. */
  paintCenters(context) {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const { centers, colors } = this.contours.get("centers") ?? { centers: [] };
    const taken = [];
    context.save();
    for (const { kind, x, y, value } of centers) {
      const px = width / 2 + (x - this.x) * this.zoom;
      const py = height / 2 - (y - this.y) * this.zoom;
      if (px < 14 || px > width - 14 || py < 12 || py > height - 24) continue;
      if (taken.some(([qx, qy]) => Math.abs(px - qx) < 36 && Math.abs(py - qy) < 38)) continue;
      taken.push([px, py], [px, py + 17]);
      context.fillStyle = colors[kind];
      context.lineWidth = 4;
      context.font = "bold 24px sans-serif";
      context.strokeText(kind, px, py);
      context.fillText(kind, px, py);
      context.lineWidth = 3;
      context.font = "bold 12px sans-serif";
      context.strokeText(String(value), px, py + 18);
      context.fillText(String(value), px, py + 18);
    }
    context.restore();
    return taken;
  }

  /** Write the names of cities, the largest first, where there is space, and add their places to `taken`. */
  paintCities(context, taken) {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const least = leastPeople(this.across(), this.cityDensity);
    const space = CITY_SPACE[this.cityDensity - 1];
    const boxes = taken.map(([x, y]) => [x - 14, x + 14, y - 11, y + 11]);
    context.save();
    context.globalAlpha = this.cityOpacity;
    context.font = "12px sans-serif";
    context.textAlign = "left";
    context.lineJoin = "round";
    context.lineWidth = 3;
    const edge = 160; // Those just outside also count, so that names stay while the map moves.
    for (const city of this.cities ?? []) {
      if (city.people < least || boxes.length > 700) break;
      const px = width / 2 + (city.x - this.x) * this.zoom;
      const py = height / 2 - (city.y - this.y) * this.zoom;
      if (px < -edge || px > width + edge || py < -edge || py > height + edge) continue;
      city.width ||= context.measureText(city.name).width;
      const box = [px - 4, px + 7 + city.width, py - 8, py + 8];
      const isTaken = boxes.some(
        ([a, b, c, d]) => box[0] < b + space && box[1] > a - space && box[2] < d + space && box[3] > c - space,
      );
      if (isTaken) continue;
      boxes.push(box);
      taken.push([px + city.width / 2, py]);
      context.beginPath();
      context.arc(px, py, 2.5, 0, 2 * Math.PI);
      context.strokeStyle = "#fff";
      context.stroke();
      context.strokeText(city.name, px + 6, py);
      context.fillStyle = "#000";
      context.fill();
      context.fillText(city.name, px + 6, py);
    }
    context.restore();
  }

  paintLine(context) {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const at = ([x, y]) => [width / 2 + (x - this.x) * this.zoom, height / 2 - (y - this.y) * this.zoom];
    const line = /** @type {(null | number[])[]} */ (this.line);
    const [x0, x1] = this.data.box;
    context.save();
    context.lineJoin = "round";
    context.beginPath();
    /** @type {null | number[]} */ let last = null;
    for (const point of line) {
      if (point) {
        // A jump across the whole map means that the line left on the other side.
        const isBroken = !last || Math.abs(point[0] - last[0]) > (x1 - x0) / 2;
        const [px, py] = at(point);
        if (isBroken) context.moveTo(px, py);
        else context.lineTo(px, py);
      }
      last = point;
    }
    for (const [color, size] of [["#fff", 6], ["#e2192a", 3]]) {
      context.strokeStyle = color;
      context.lineWidth = size;
      context.stroke();
    }
    context.font = "bold 12px sans-serif";
    context.textAlign = "center";
    context.textBaseline = "middle";
    for (const [point, letter] of [[line[0], "A"], [line[line.length - 1], "B"]]) {
      if (!point) continue;
      const [px, py] = at(point);
      context.beginPath();
      context.arc(px, py, 9, 0, 2 * Math.PI);
      context.fillStyle = "#e2192a";
      context.fill();
      context.strokeStyle = "#fff";
      context.lineWidth = 2;
      context.stroke();
      context.fillStyle = "#fff";
      context.fillText(letter, px, py + 0.5);
    }
    context.restore();
  }

  paintTrack(context) {
    const { points, now, label } = /** @type {any} */ (this.track);
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const at = ({ x, y }) => [width / 2 + (x - this.x) * this.zoom, height / 2 - (y - this.y) * this.zoom];
    context.save();
    context.lineJoin = "round";
    context.beginPath();
    for (const point of points) {
      if (point.x === null) continue;
      if (point.broken) context.moveTo(...at(point));
      else context.lineTo(...at(point));
    }
    for (const [color, size] of [["#ffffffd0", 5], ["#1a1a1a", 2]]) {
      context.strokeStyle = color;
      context.lineWidth = size;
      context.stroke();
    }
    context.strokeStyle = "#1a1a1a";
    context.lineWidth = 1;
    /** @type {number[] | null} */ let last = null;
    for (const point of points) {
      if (point.x === null) continue;
      const [px, py] = at(point);
      // Dots that would cover each other are left out.
      if (last && Math.hypot(px - last[0], py - last[1]) < 7) continue;
      last = [px, py];
      context.beginPath();
      context.arc(px, py, 4, 0, 2 * Math.PI);
      context.fillStyle = point.color;
      context.fill();
      context.stroke();
    }
    if (now) {
      const [px, py] = at(now);
      context.beginPath();
      context.arc(px, py, 9, 0, 2 * Math.PI);
      for (const [color, size] of [["#fff", 6], ["#000", 2.5]]) {
        context.strokeStyle = color;
        context.lineWidth = size;
        context.stroke();
      }
      context.font = "bold 12px sans-serif";
      context.textBaseline = "middle";
      // Beside it, on the side with more space.
      const left = px > width * 0.7;
      context.textAlign = left ? "right" : "left";
      const x = px + (left ? -16 : 16);
      context.strokeStyle = "#ffffffe0";
      context.lineWidth = 4;
      context.strokeText(label, x, py);
      context.fillStyle = "#000";
      context.fillText(label, x, py);
    }
    context.restore();
  }

  paintLabels(context) {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    context.font = "11px sans-serif";
    context.textAlign = "center";
    context.textBaseline = "middle";
    context.lineWidth = 3;
    context.strokeStyle = "#ffffffd0";
    const taken = this.paintCenters(context);
    if (this.cities) this.paintCities(context, taken);
    for (const { lines, color, faint } of this.contours.values()) {
      if (faint) continue; // The numbers would hide those of the others.
      context.fillStyle = color;
      for (const { level, points } of lines) {
        // One label on each line, near the middle of the part that is visible.
        const seen = [];
        const every = 2 * Math.max(1, Math.floor(points.length / 400));
        for (let i = 0; i < points.length; i += every) {
          const px = width / 2 + (points[i] - this.x) * this.zoom;
          const py = height / 2 - (points[i + 1] - this.y) * this.zoom;
          if (px > 20 && px < width - 20 && py > 10 && py < height - 10) seen.push([px, py]);
        }
        if (seen.length < 4) continue;
        const xs = seen.map((point) => point[0]);
        const ys = seen.map((point) => point[1]);
        if (Math.max(...xs) - Math.min(...xs) + Math.max(...ys) - Math.min(...ys) < 60) continue;
        const free = ([px, py]) =>
          taken.every(([qx, qy]) => Math.abs(px - qx) > 36 || Math.abs(py - qy) > 15);
        const half = Math.floor(seen.length / 2);
        const spot = [seen[half], seen[Math.floor(half / 2)], seen[Math.floor(half * 1.5)]].find(
          (point) => point && free(point),
        );
        if (!spot) continue;
        taken.push(spot);
        context.strokeText(String(level), spot[0], spot[1]);
        context.fillText(String(level), spot[0], spot[1]);
      }
    }
  }

  // --- Values under the pointer ---------------------------------------------

  latLon(x, y) {
    const [x0, x1, y0, y1] = this.data.box;
    const size = 129;
    const i = ((x - x0) / (x1 - x0)) * (size - 1);
    const j = ((y - y0) / (y1 - y0)) * (size - 1);
    const i0 = Math.min(size - 2, Math.floor(i));
    const j0 = Math.min(size - 2, Math.floor(j));
    const [a, b] = [i - i0, j - j0];
    const at = (row, column, k) => this.sphere[(row * size + column) * 3 + k];
    const [sx, sy, sz] = [0, 1, 2].map(
      (k) =>
        (at(j0, i0, k) * (1 - a) + at(j0, i0 + 1, k) * a) * (1 - b) +
        (at(j0 + 1, i0, k) * (1 - a) + at(j0 + 1, i0 + 1, k) * a) * b,
    );
    const degrees = 180 / Math.PI;
    return [Math.atan2(sz, Math.hypot(sx, sy)) * degrees, Math.atan2(sy, sx) * degrees];
  }

  valueAt(x, y) {
    const { box, rows, columns, low, scale } = this.data;
    const column = Math.floor(((x - box[0]) / (box[1] - box[0])) * columns);
    const row = Math.floor(((y - box[2]) / (box[3] - box[2])) * rows);
    if (column < 0 || row < 0 || column >= columns || row >= rows) return undefined;
    const code = this.values[row * columns + column];
    return code === NO_VALUE ? null : low + code * scale;
  }

  /**
   * The mouse is on this map, or has left it.
   * @param {number[] | null} pointer
   */
  hover(pointer) {
    if (this.zoom === undefined) return; // It has no size yet.
    this.pointer = pointer;
    const place = pointer && this.place(pointer[0], pointer[1]);
    this.tell(place);
    // For the menu of a right click, which VS Code makes from this.
    const [value, where] = this.pointedText ?? [];
    if (where) this.canvas.dataset.vscodeContext = JSON.stringify({ value, place: where });
    else if (pointer) delete this.canvas.dataset.vscodeContext;
    this.onHover?.(place);
  }

  /**
   * Show where the mouse is on another map, and the value there.
   * @param {number[] | null} place
   */
  showPointed(place) {
    if (this.zoom === undefined) return;
    this.pointed = place;
    this.tell(place);
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const px = place ? width / 2 + (place[0] - this.x) * this.zoom : -1;
    const py = place ? height / 2 - (place[1] - this.y) * this.zoom : -1;
    this.cross.hidden = !place || px < 0 || px > width || py < 0 || py > height || this.valueAt(place[0], place[1]) === undefined;
    this.cross.style.transform = `translate(${px}px, ${py}px)`;
  }

  /** Write the value and the coordinates of a place. */
  tell(place) {
    /** @type {null | [string, string]} */ this.pointedText = null;
    if (this.blank) return; // It says that there is no data.
    if (!place) {
      this.readout.textContent = "";
      return;
    }
    const [x, y] = place;
    const value = this.valueAt(x, y);
    if (value === undefined) {
      this.readout.textContent = "";
      return;
    }
    const [lat, lon] = this.latLon(x, y);
    const size = Math.abs(value ?? 0);
    const text =
      value === null
        ? "no value"
        : this.names
          ? (this.names[Math.round(value) - 1] ?? (value < this.data.hideBelow ? "none" : "unknown"))
          : `${size !== 0 && (size < 0.01 || size >= 1e6) ? value.toExponential(2) : value.toFixed(size < 10 ? 2 : 1)} ${pretty(this.data.units)}`;
    const where =
      `${Math.abs(lat).toFixed(2)}°${lat < 0 ? "S" : "N"} ` +
      `${Math.abs(lon).toFixed(2)}°${lon < 0 ? "W" : "E"}`;
    this.readout.textContent = `${text}   ${where}`;
    this.pointedText = [value === null ? "" : text, `${lat.toFixed(4)}, ${lon.toFixed(4)}`];
  }

  // --- Mouse and keyboard ---------------------------------------------------

  /** Tell the next place that is clicked, instead of moving the map. */
  setPicking(action) {
    this.onPoint = action;
    this.canvas.classList.toggle("selecting", Boolean(action));
  }

  listen() {
    const { canvas } = this;
    /** @type {null | { x: number, y: number, box: boolean }} */
    let held = null;
    canvas.addEventListener(
      "wheel",
      (event) => {
        event.preventDefault();
        const lines = event.deltaMode === 1 ? 30 : 1;
        this.zoomAt(Math.exp(-event.deltaY * lines * 0.0018), event.offsetX, event.offsetY);
      },
      { passive: false },
    );
    canvas.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) return;
      if (this.onPoint) {
        const [x, y] = this.place(event.offsetX, event.offsetY);
        const { box } = this.data;
        if (x >= box[0] && x <= box[1] && y >= box[2] && y <= box[3]) this.onPoint(...this.latLon(x, y));
        return;
      }
      canvas.setPointerCapture(event.pointerId);
      held = { x: event.offsetX, y: event.offsetY, box: event.shiftKey };
    });
    canvas.addEventListener("pointermove", (event) => {
      const { offsetX: x, offsetY: y } = event;
      this.hover([x, y]);
      if (!held) return;
      if (held.box) {
        this.drawn = [held.x, held.y, x, y];
        this.draw();
      } else {
        this.move(x - held.x, y - held.y);
        held = { x, y, box: false };
      }
    });
    const release = () => {
      const { drawn } = this;
      held = null;
      this.drawn = undefined;
      this.draw();
      if (!drawn) return;
      const [ax, ay, bx, by] = drawn;
      if (Math.abs(bx - ax) < 8 || Math.abs(by - ay) < 8) return;
      const [x0, y1] = this.place(Math.min(ax, bx), Math.min(ay, by));
      const [x1, y0] = this.place(Math.max(ax, bx), Math.max(ay, by));
      this.onArea([x0, x1, y0, y1]);
    };
    canvas.addEventListener("pointerup", release);
    canvas.addEventListener("pointercancel", () => {
      this.drawn = undefined;
      held = null;
      this.draw();
    });
    canvas.addEventListener("pointerleave", (event) => {
      // A finger is always gone after a touch, and the value should stay.
      if (event.pointerType !== "touch") this.hover(null);
    });
    canvas.addEventListener("dblclick", (event) => this.zoomAt(2, event.offsetX, event.offsetY));
    canvas.addEventListener("keydown", (event) => {
      const keys = {
        ArrowLeft: () => this.move(60, 0),
        ArrowRight: () => this.move(-60, 0),
        ArrowUp: () => this.move(0, 60),
        ArrowDown: () => this.move(0, -60),
        "+": () => this.zoomAt(1.4),
        "=": () => this.zoomAt(1.4),
        "-": () => this.zoomAt(1 / 1.4),
        0: () => {
          this.reset();
          this.onMove?.();
        },
      };
      const act = keys[event.key];
      if (!act || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      act();
    });
  }
}
