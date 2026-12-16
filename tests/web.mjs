import assert from "node:assert/strict";
import fs from "node:fs";
import { buy, start, settle, price } from "../docs/rules.mjs";
const read = (p) => JSON.parse(fs.readFileSync("docs/" + p + ".json"));
const models = read("models");
const maps = read("maps");
assert.equal(maps.length, 89);
assert.equal(new Set(maps.map((m) => m.key)).size, maps.length);
assert.equal(price(350, 1.08), 380);
const c = { ...models, ...read("maps/darkcastle"), mode: models.modes.hard };
const test = start(c.mode, 3);
assert.throws(() => buy(c, test, "F", "EngineerMonkey-001"));
buy(c, test, "F", "EngineerMonkey");
assert.equal(test.cash, 270);
assert.throws(() => buy(c, test, "F", "EngineerMonkey-001"));
assert.throws(() => buy(c, test, "F", "DartMonkey"));
assert.equal(test.cash, 270);
buy(c, test, "F", "EngineerMonkey-010");
assert.equal(test.cash, 0);
assert.equal(settle(test, { pop_cash: 35, lives_lost: 0 }).cash, 138);
assert.equal(settle(test, { pop_cash: 35, lives_lost: 100 }).cash, 35);
// Exercise the same message interface as the site's module worker.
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
for (const m of maps) {
  const map = read("maps/" + m.key);
  assert.ok(map.tracks.length && Object.keys(map.sites).length, m.key);
  await run({ init: { ...c, ...map } });
}
await run({ init: c });
const example = read("example");
let state = start(c.mode, 3);
for (const checkpoint of example.rounds) {
  for (const a of example.steps.filter((s) => s.round === state.round))
    buy(c, state, a.site, a.id);
  assert.deepEqual(state.build, checkpoint.build);
  assert.equal(state.cash, checkpoint.cash);
  const trace = await run({ state });
  assert.equal(trace.outcome.leaked, 0);
  assert.equal(trace.frames.at(-1).pops, trace.outcome.pops);
  state = settle(state, trace.outcome);
}
console.log(
  "89 maps initialized, purchase rules passed, 39 example rounds reproduced.",
);
