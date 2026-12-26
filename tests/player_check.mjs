// Run by tests/test_player.py: node player_check.mjs <manifest.json written by natjang>
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { frameAt, parseManifest, placeFrame, Player, run } from "../web/natjang-player.js";

const data = JSON.parse(readFileSync(process.argv[2], "utf8"));
const sheets = parseManifest(data);
const sheet = sheets.get(data.sheets[0].file);
assert.equal(sheet.fps, data.sheets[0].fps);
const frames = sheet.rows.get(sheet.directions[0]);
assert.deepEqual(frames.map((f) => f.col), [0, 1, 2, 3]);

// time, not calls: the same frame at the same moment on any screen
for (const hertz of [30, 60, 144]) {
  const player = new Player(sheet, {});
  for (let i = 0; i < hertz; i++) player.update(1000 / hertz);  // one second
  assert.equal(player.index, frameAt(1000, sheet.fps, 4), `${hertz}Hz`);
}
assert.deepEqual([0, 124, 125, 499, 500].map((ms) => frameAt(ms, 8, 4)), [0, 0, 1, 3, 0]);
assert.equal(frameAt(5000, 8, 4, false), 3);
assert.equal(frameAt(100, 8, 0), -1);

const once = new Player(sheet, {}, { loop: false });
assert.equal(once.done, false);
once.update(10_000);
assert.deepEqual([once.index, once.done], [3, true]);
once.paused = true;
once.restart();
once.update(10_000);
assert.equal(once.index, 0);

// the anchor lands on the same point at any scale, and only the recorded height moves the figure
for (const scale of [1, 2.5]) {
  for (const frame of frames) {
    const r = placeFrame(sheet, frame, 300, 200, { scale, bounce: false });
    assert.ok(Math.abs(r.dx + frame.ax * scale - 300) < 1e-9 && Math.abs(r.dy + frame.by * scale - 200) < 1e-9);
    assert.equal(r.dw, frame.w * scale);
  }
}
const raised = frames[1];
assert.equal(sheet.baselineAlign, "bottom");
assert.ok(raised.bounce < 0, "the test sheet lifts frame 1");
const high = placeFrame(sheet, raised, 0, 0, { bounce: true }), level = placeFrame(sheet, raised, 0, 0);
assert.ok(Math.abs(high.dy - level.dy - raised.bounce) < 1e-9 && high.dy < level.dy);
const asRow = { ...sheet, baselineAlign: "row" };
assert.equal(placeFrame(asRow, raised, 0, 0, { bounce: true }).dy, level.dy);

// real manifests of the other alignments, and one without the field (natjang 0.1.0)
for (const [path, align] of [[process.argv[3], "row"], [process.argv[4], "center"]]) {
  const [one] = parseManifest(JSON.parse(readFileSync(path, "utf8"))).values();
  assert.equal(one.baselineAlign, align);
}
const old = structuredClone(data);
delete old.sheets[0].baseline_align;
assert.equal([...parseManifest(old).values()][0].baselineAlign, "bottom");
old.sheets[0].motion = "attack";
assert.equal([...parseManifest(old).values()][0].baselineAlign, "row");

// drawing passes the cell rectangle and the smoothing choice to the canvas
const calls = [];
const context = { drawImage: (...args) => calls.push(args) };
const player = new Player(sheet, "image");
player.update(130);
player.draw(context, 100, 100, { smooth: false });
assert.equal(context.imageSmoothingEnabled, false);
assert.deepEqual(calls[0].slice(0, 5), ["image", frames[1].x, frames[1].y, frames[1].w, frames[1].h]);
assert.throws(() => player.setDirection("nowhere"), /no direction/);

// the loop hands over elapsed time and can be stopped from inside
const queue = [];
let cancelled = null;
const seen = [];
const stop = run((ms) => seen.push(ms), (cb) => queue.push(cb), (id) => { cancelled = id; });
for (const now of [1000, 1016, 1116]) queue.shift()(now);
stop();
assert.deepEqual(seen, [0, 16, 100]);
assert.notEqual(cancelled, null);
const failing = [];
cancelled = null;
run(() => { throw new Error("boom"); }, (cb) => failing.push(cb), (id) => { cancelled = id; });
assert.throws(() => failing.shift()(0), /boom/);
assert.notEqual(cancelled, null);

// wrong manifests
const broken = (change) => { const copy = structuredClone(data); change(copy); return copy; };
for (const wrong of [null, {}, broken((d) => { d.generator = "other"; }), broken((d) => { d.schema = 2; }),
  broken((d) => { d.sheets[0].fps = 0; }), broken((d) => { delete d.sheets[0].frames[0].ax; }),
  broken((d) => { d.sheets[0].frames[0].x = "0"; }), broken((d) => { d.sheets = []; }),
  broken((d) => { d.sheets[0].frames = []; }), broken((d) => { d.sheets[0].frames = [null]; }),
  broken((d) => { d.sheets[0].baseline_align = "top"; })]) {
  assert.throws(() => parseManifest(wrong), /natjang-player/);
}
console.log("ok");
