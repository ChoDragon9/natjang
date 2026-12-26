// natjang-player: plays the sheets listed in natjang's manifest.json on a 2D canvas.
// No dependencies. Criteria and sources: docs/player.md

const SCHEMA = 1;

const bad = (what) => new Error(`natjang-player: ${what}`);
const finite = (v) => typeof v === "number" && Number.isFinite(v);

/** manifest.json (already parsed) -> Map from sheet file name to sheet. Throws on anything else. */
export function parseManifest(data) {
  if (!data || data.generator !== "natjang" || data.schema !== SCHEMA || !Array.isArray(data.sheets)
      || !data.sheets.length) {
    throw bad(`not a natjang manifest of schema ${SCHEMA}`);
  }
  return new Map(data.sheets.map((entry) => {
    if (typeof entry?.file !== "string" || !finite(entry.fps) || entry.fps <= 0 || !Array.isArray(entry.frames)
        || !entry.frames.length) {
      throw bad("a sheet lacks file, fps or frames");
    }
    // natjang 0.1.0 wrote no baseline_align; this is what it did
    const baselineAlign = entry.baseline_align ?? (["walk", "idle"].includes(entry.motion) ? "bottom" : "row");
    if (!["bottom", "row", "center"].includes(baselineAlign)) throw bad(`${entry.file}: unknown baseline_align`);
    const rows = new Map();
    for (const f of entry.frames) {
      if (!f || ![f.col, f.x, f.y, f.w, f.h, f.ax, f.by, f.bounce].every(finite) || typeof f.direction !== "string") {
        throw bad(`${entry.file}: a frame lacks a value`);
      }
      if (!rows.has(f.direction)) rows.set(f.direction, []);
      rows.get(f.direction).push(f);
    }
    for (const frames of rows.values()) frames.sort((a, b) => a.col - b.col);
    return [entry.file, {
      file: entry.file, fps: entry.fps, motion: entry.motion, baselineAlign,
      directions: [...rows.keys()], rows,
    }];
  }));
}

/** Which frame shows ms after the start. Decided by time alone, so the screen's refresh rate does not matter. */
export function frameAt(ms, fps, count, loop = true) {
  if (!(count > 0)) return -1;
  const step = Math.floor(Math.max(0, ms) * fps / 1000 + 1e-9);
  return loop ? step % count : Math.min(step, count - 1);
}

/**
 * The drawImage rectangles that put the frame's anchor on (x, y). The anchor is the foot for
 * baseline_align "bottom", the row's ground line and the cell's middle for "row", and the middle of the
 * artwork for "center".
 * bounce: natjang records how far each frame stood above its row's ground line. With bottom and center
 * it moved that difference out of the pixels, because in a walk or idle sheet it is usually unwanted
 * wobble; true puts it back. With "row" it is still in the pixels and is never added again.
 */
export function placeFrame(sheet, frame, x, y, { scale = 1, bounce = false } = {}) {
  const lift = bounce && sheet.baselineAlign !== "row" ? frame.bounce : 0;
  return {
    sx: frame.x, sy: frame.y, sw: frame.w, sh: frame.h,
    dx: x - frame.ax * scale, dy: y - (frame.by - lift) * scale, dw: frame.w * scale, dh: frame.h * scale,
  };
}

/** One animated figure: call update(ms since the last call), then draw. */
export class Player {
  constructor(sheet, image, { direction = sheet.directions[0], loop = true, speed = 1 } = {}) {
    this.sheet = sheet;
    this.image = image;
    this.loop = loop;
    this.speed = speed;
    this.paused = false;
    this.time = 0;
    this.setDirection(direction);
  }

  setDirection(direction) {
    if (!this.sheet.rows.has(direction)) {
      throw bad(`${this.sheet.file} has no direction ${direction}: ${this.sheet.directions.join(", ")}`);
    }
    this.direction = direction;
  }

  restart() { this.time = 0; }

  update(ms) {
    if (!this.paused && ms > 0) this.time += ms * this.speed;
  }

  get index() { return frameAt(this.time, this.sheet.fps, this.sheet.rows.get(this.direction).length, this.loop); }

  get done() {
    return !this.loop && this.time * this.sheet.fps / 1000 >= this.sheet.rows.get(this.direction).length;
  }

  /** smooth: false keeps pixel art sharp when it is scaled. */
  draw(context, x, y, { scale = 1, bounce = false, smooth = true } = {}) {
    const frame = this.sheet.rows.get(this.direction)[this.index];
    const r = placeFrame(this.sheet, frame, x, y, { scale, bounce });
    context.imageSmoothingEnabled = smooth;
    context.drawImage(this.image, r.sx, r.sy, r.sw, r.sh, r.dx, r.dy, r.dw, r.dh);
  }
}

/** Calls render(ms since the previous call) once per screen refresh. Returns a function that stops it. */
export function run(render, request = globalThis.requestAnimationFrame?.bind(globalThis),
  cancel = globalThis.cancelAnimationFrame?.bind(globalThis)) {
  let previous;
  let handle = request(function step(now) {
    handle = request(step);  // before render, so that render may stop the loop
    try {
      render(previous === undefined ? 0 : now - previous);
    } catch (error) {
      cancel(handle);  // otherwise the same error comes back on every refresh
      throw error;
    }
    previous = now;
  });
  return () => cancel(handle);
}

/** Fetch a manifest and its sheet images (browser). -> Map from file name to { sheet, image } */
export async function load(url) {
  const base = new URL(url, globalThis.location?.href);
  const response = await fetch(base);
  if (!response.ok) throw bad(`${base} answered ${response.status}`);
  const sheets = parseManifest(await response.json());
  return new Map(await Promise.all([...sheets].map(async ([file, sheet]) => {
    const image = new Image();
    image.crossOrigin = "anonymous";  // so that a sheet from another host does not taint the canvas
    image.src = new URL(encodeURIComponent(file), base);
    await image.decode().catch(() => { throw bad(`${image.src} could not be loaded`); });
    return [file, { sheet, image }];
  })));
}
