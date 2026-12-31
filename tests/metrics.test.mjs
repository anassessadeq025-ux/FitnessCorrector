// node --test tests/
import test from "node:test";
import assert from "node:assert/strict";
import { Counter, measure, angle, configs } from "../static/coach/metrics.mjs";

const clocks = new WeakMap();
function play(counter, angles, warning = "", step = 100) {
  let t = clocks.get(counter) ?? 0, last;
  for (const a of angles) for (let i = 0; i < 6; i++) last = counter.update({ angle: a, warning }, t += step);
  clocks.set(counter, t);
  return last;
}
const rep = c => [c.high + 15, (c.high + c.low) / 2, c.low - 20, (c.high + c.low) / 2, c.high + 15];

test("angle droit", () => assert.equal(angle({ x: 0, y: 1 }, { x: 0, y: 0 }, { x: 1, y: 0 }), 90));

for (const name of Object.keys(configs)) {
  test(`${name} : une répétition complète et correcte`, () => {
    const c = new Counter(name);
    play(c, rep(configs[name]));
    assert.deepEqual([c.reps, c.good, c.partial], [1, 1, 0]);
  });
}

test("répétition avec défaut de posture : comptée mais non correcte", () => {
  const c = new Counter("squat");
  play(c, rep(configs.squat), "Buste trop incliné");
  assert.deepEqual([c.reps, c.good], [1, 0]);
});

test("amplitude insuffisante", () => {
  const c = new Counter("squat");
  const result = play(c, [170, 120, 170]);
  assert.deepEqual([c.reps, c.partial], [0, 1]);
  assert.equal(result.state, "warn");
});

test("mouvement trop rapide pour être réel : non compté", () => {
  const c = new Counter("squat");
  play(c, rep(configs.squat), "", 5);
  assert.equal(c.reps, 0);
});

test("brève perte de détection tolérée, longue perte non", () => {
  for (const [lost, expected] of [[3, 1], [20, 0]]) {
    const c = new Counter("curl");
    play(c, [170, 100, 40]);
    for (let i = 0; i < lost; i++) c.update(null);
    play(c, [100, 170]);
    assert.equal(c.reps, expected);
  }
});

const body = points => {
  const all = Array.from({ length: 33 }, () => ({ x: 0, y: 0, visibility: 0 }));
  for (const [i, x, y] of points) all[i] = { x, y, visibility: 0.9 };
  return all;
};

test("pompes refusées debout", () => {
  const standing = body([[11, .5, .2], [13, .55, .35], [15, .5, .5], [23, .5, .55], [27, .5, .95]]);
  assert.equal(measure(standing, "pushup", 640, 480).blocked, true);
});

test("points invisibles : aucune mesure", () => {
  assert.equal(measure(body([]), "squat", 640, 480), null);
  assert.equal(measure(undefined, "curl", 640, 480), null);
});
