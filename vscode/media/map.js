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

/** Views with more kilometers than this have no lines of states and counties. */
const WIDE = 15_000;

class HerbieMap {
  /**
   * @param {any} data what maps.interactive() in python/maps.py returns
   * @param {(box: number[]) => void} onArea the user has drawn a box
   */
  constructor(data, onArea) {
    this.onArea = onArea;
    this.lines = [];
    /** @type {null | { fine: Path2D, coarse: Path2D, box: number[] }[]} */ this.counties = null;
    /** @type {null | { land: Path2D, lakes: Path2D }} */ this.ground = null;
    this.contours = new Map();
    /** @type {any} */ this.wind = null;
    /** @type {null | { points: any[], now: any, label: string }} */ this.track = null;
    this.density = 3;
    this.opacity = 0.8;
    this.selecting = false;
    /** @type {string[] | null} */ this.names = null; // Of categories.
    /** @type {number[] | null} */ this.marker = null; // A place to mark.
    /** @type {null | ((lat: number, lon: number) => void)} */ this.onPoint = null;

    this.element = document.createElement("div");
    this.element.className = "canvas";
    this.canvas = document.createElement("canvas");
    this.canvas.tabIndex = 0;
    this.canvas.setAttribute("role", "img");
    this.readout = document.createElement("output");
    this.readout.textContent = "Scroll to zoom, drag to move";
    this.element.append(this.canvas, this.readout);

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
    this.values = new Uint16Array(bytes(data.values).buffer);
    this.sphere = new Float32Array(bytes(data.sphere).buffer);
    this.image.width = data.columns;
    this.image.height = data.rows;
    this.canvas.setAttribute(
      "aria-label",
      `Interactive map: ${data.title}. Arrow keys move it, plus and minus zoom.`,
    );
    if (moved) {
      this.lines = [];
      this.counties = null;
      this.ground = null;
      this.contours.clear();
      this.wind = null;
      this.track = null;
      this.reset();
    }
    return moved;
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

  setLines(lines) {
    const widths = { coast: 1.1, borders: 0.8, states: 0.5 };
    this.lines = Object.entries(lines).map(([name, parts]) => {
      const path = new Path2D();
      for (const part of parts) path.addPath(HerbieMap.path(part));
      return { path, width: widths[name], fine: name === "states" };
    });
    this.draw();
  }

  /** Kilometers from the left to the right of the view, about. */
  across() {
    const [x0, x1, y0, y1] = this.data.box;
    const kilometers = y1 - y0 > 400 ? 0.001 : 111;
    const view = this.zoom ? this.canvas.clientWidth / this.zoom : Infinity; // Not shown yet.
    return Math.min(x1 - x0, view) * kilometers;
  }

  /** Show the borders of counties, or remove them if there are none. */
  setCounties(parts) {
    // There are many, so they are in tiles, and only those in view are drawn.
    const [x0, x1, y0, y1] = this.data.box;
    const size = Math.max(x1 - x0, y1 - y0) / 16;
    const gap = size / 80; // Less than a pixel or two on a map of everything.
    const tiles = new Map();
    for (const part of parts ?? []) {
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
        const far = Math.hypot(x - few[few.length - 2], y - few[few.length - 1]) > gap;
        if (far || i === part.length - 2) few.push(x, y);
      }
      tile.fine.addPath(HerbieMap.path(part));
      tile.coarse.addPath(HerbieMap.path(few));
    }
    this.counties = parts && [...tiles.values()];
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

  /** Show contours, or remove them if there are none. */
  setContours(kind, contours) {
    if (contours) {
      const lines = contours.lines.map(({ level, points }) => ({
        level,
        points,
        path: HerbieMap.path(points),
      }));
      this.contours.set(kind, { ...contours, lines });
    } else {
      this.contours.delete(kind);
    }
    this.draw();
  }

  /** Show the track of a storm and where it is now, or remove it. */
  setTrack(track) {
    this.track = track;
    this.draw();
  }

  /** Show wind barbs, or remove them if there is no wind. */
  setBarbs(wind) {
    this.wind = wind && {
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

  // --- View -----------------------------------------------------------------

  resize() {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    if (!width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    this.canvas.width = Math.round(width * ratio);
    this.canvas.height = Math.round(height * ratio);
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

  /** Start with a part of the map, also if the map does not have its size yet. */
  startAt(box) {
    this.first = box;
    if (this.zoom !== undefined) this.show(box);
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
    const [left, top] = this.place(0, 0);
    const [right, bottom] = this.place(this.canvas.clientWidth, this.canvas.clientHeight);
    return [Math.max(x0, left), Math.min(x1, right), Math.max(y0, bottom), Math.min(y1, top)];
  }

  /** Place on the map of a point on the screen. */
  place(px, py) {
    return [
      this.x + (px - this.canvas.clientWidth / 2) / this.zoom,
      this.y - (py - this.canvas.clientHeight / 2) / this.zoom,
    ];
  }

  zoomAt(factor, px = this.canvas.clientWidth / 2, py = this.canvas.clientHeight / 2) {
    const [x, y] = this.place(px, py);
    const cell = (this.data.box[1] - this.data.box[0]) / this.data.columns;
    const zoom = Math.min(60 / cell, Math.max(this.smallestZoom * 0.8, this.zoom * factor));
    this.x = x - ((x - this.x) * this.zoom) / zoom;
    this.y = y - ((y - this.y) * this.zoom) / zoom;
    this.zoom = zoom;
    this.draw();
  }

  move(dx, dy) {
    const [x0, x1, y0, y1] = this.data.box;
    this.x = Math.min(x1, Math.max(x0, this.x - dx / this.zoom));
    this.y = Math.min(y1, Math.max(y0, this.y + dy / this.zoom));
    this.draw();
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
    context.fillStyle = "#fff";
    context.fillRect(0, 0, width, height);

    const left = width / 2 + (x0 - this.x) * zoom;
    const top = height / 2 - (y1 - this.y) * zoom;
    if (this.ground) {
      context.save();
      context.transform(zoom, 0, 0, -zoom, width / 2 - this.x * zoom, height / 2 + this.y * zoom);
      context.fillStyle = LAND_COLOR;
      context.fill(this.ground.land, "evenodd"); // Rings inside of others are holes.
      context.fillStyle = "#fff";
      context.fill(this.ground.lakes, "evenodd");
      context.restore();
    }
    // Close up, every cell of the model is shown as it is.
    context.imageSmoothingEnabled = ((x1 - x0) * zoom) / this.data.columns < 1.5;
    context.imageSmoothingQuality = "high";
    context.drawImage(this.image, left, top, (x1 - x0) * zoom, (y1 - y0) * zoom);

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
      const [w, h] = [width / zoom / 2, height / zoom / 2];
      for (const { fine, coarse, box } of this.counties) {
        const seen = box[0] < this.x + w && box[1] > this.x - w && box[2] < this.y + h && box[3] > this.y - h;
        if (seen) context.stroke(far ? coarse : fine);
      }
    }
    for (const { path, width: line, fine } of this.lines) {
      if (fine && wide) continue;
      context.lineWidth = line / zoom;
      context.stroke(path);
    }
    for (const { lines, color, dashed } of this.contours.values()) {
      context.strokeStyle = color;
      context.lineWidth = 1.2 / zoom;
      context.setLineDash(dashed ? [5 / zoom, 3 / zoom] : []);
      for (const { path } of lines) context.stroke(path);
    }
    context.restore();
    if (this.wind) this.paintBarbs(context);
    this.paintLabels(context);
    if (this.track) this.paintTrack(context);
    context.restore();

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
  }

  /** Draw wind barbs, as many as there is space for. */
  paintBarbs(context) {
    const { clientWidth: width, clientHeight: height } = this.canvas;
    const { box, rows, columns, u, v } = this.wind;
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
    context.globalAlpha = this.opacity;
    context.lineJoin = context.lineCap = "round";
    context.strokeStyle = "#fff";
    context.lineWidth = 2.8;
    context.stroke(path);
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
    for (const { lines, color } of this.contours.values()) {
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

  tell(px, py) {
    if (this.zoom === undefined) return; // It has no size yet.
    const [x, y] = this.place(px, py);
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
  }

  // --- Mouse and keyboard ---------------------------------------------------

  setSelecting(on) {
    this.selecting = on;
    this.canvas.classList.toggle("selecting", on);
  }

  /** Tell the next place that is clicked, instead of moving the map. */
  setPicking(action) {
    this.onPoint = action;
    this.canvas.classList.toggle("selecting", Boolean(action) || this.selecting);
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
      held = { x: event.offsetX, y: event.offsetY, box: this.selecting || event.shiftKey };
    });
    canvas.addEventListener("pointermove", (event) => {
      const { offsetX: x, offsetY: y } = event;
      this.tell(x, y);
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
        0: () => this.reset(),
      };
      const act = keys[event.key];
      if (!act || event.ctrlKey || event.metaKey) return;
      event.preventDefault();
      act();
    });
  }
}
