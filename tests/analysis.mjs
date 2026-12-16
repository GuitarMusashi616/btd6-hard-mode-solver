import assert from "node:assert/strict";
import fs from "node:fs";
import { catalog, rankings } from "../docs/ratings.mjs";
import { buy, start, settle } from "../docs/rules.mjs";

const read = (k) => JSON.parse(fs.readFileSync("docs/" + k + ".json"));
const models = read("models");
const c = {
  ...models,
  ...read("maps/darkcastle"),
  key: "darkcastle",
  mode: models.modes.hard,
};
const table = rankings(c, catalog(c));
assert.equal(Object.keys(table).length, Object.keys(models.towers).length);
assert.equal(table["BombShooter-402"].cost, 6130);
assert.equal(table["TackShooter-204"].role, "radial");
assert.equal(table["MonkeyVillage-220"].role, "support");
assert.equal(table["SniperMonkey-204"].role, "global");
for (const r of Object.values(table)) {
  assert.ok(Number.isFinite(r.power) && r.power >= 0);
  assert.ok(r.sites.length > 0);
  const state = start(c.mode, 3);
  state.cash = r.cost;
  for (const id of r.path) buy(c, state, r.sites[0].site, id);
  assert.equal(state.cash, 0);
}
assert.throws(() =>
  buy(c, { ...start(c.mode, 3), cash: 5000 }, "F", "MonkeyVillage"),
);
globalThis.self = globalThis;
globalThis.fetch = async () =>
  new Response(fs.readFileSync("docs/engine.wasm"));
let reply;
globalThis.postMessage = (m) => {
  reply = m;
};
await import("../docs/worker.mjs");
async function run(data) {
  await self.onmessage({ data });
  assert.ok(!reply.error, reply.error);
  return reply.result;
}
await run({ init: c });
const tests = await run({ job: "benchmark", args: [40, Object.keys(table)] });
assert.equal(tests.length, 516);
assert.ok(
  tests.every((t) => Number.isFinite(t.damage) && Number.isFinite(t.pops)),
);
// A 4-0-2 stun must not hold a MOAB in place.
const solo = await run({
  state: { round: 40, build: { E: "BombShooter-402" } },
});
assert.ok(solo.outcome.leaked > 0);
const rows = [];
for (let r = 3; r <= 80; r++) {
  const best = await run({ job: "solve", args: [r, r === 40] });
  assert.ok(best.clear, "independent round " + r);
  assert.equal(
    best.cost,
    Object.values(best.build).reduce((v, id) => v + table[id].cost, 0),
  );
  rows.push(best);
}
const plan = await run({ job: "link", args: ["hard", rows] });
assert.ok(plan.complete);
assert.equal(plan.rounds.length, 78);
let state = start(c.mode, 3);
for (const checkpoint of plan.rounds) {
  for (const a of plan.steps.filter((a) => a.round === state.round))
    buy(c, state, a.site, a.id);
  assert.deepEqual(checkpoint.build, state.build);
  assert.ok(state.cash >= 0);
  assert.equal(state.cash, checkpoint.cash);
  const { outcome } = await run({ state });
  assert.equal(outcome.leaked, 0, "linked round " + state.round);
  state = settle(state, outcome);
}
assert.equal(state.lives, 100);
console.log(
  tests.length,
  "states checked, 78 independent clears, 78 linked clears, spend",
  state.spent,
);
