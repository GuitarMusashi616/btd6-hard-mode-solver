// Retain the planner's defense purchases. Recompute balances without farms.
import fs from "node:fs";
import { buy, start, settle } from "../docs/rules.mjs";
const read = (file) => JSON.parse(fs.readFileSync(file));
const models = read("docs/models.json");
const c = {
  ...models,
  ...read("docs/maps/darkcastle.json"),
  mode: models.modes.hard,
};
const strategy = read("out/tutorial.json").strategies[0];
let state = start(c.mode, 3);
const steps = [],
  rounds = [];
for (const row of strategy.replay.ledger) {
  for (const action of row.actions) {
    const [id, site] = action.split("@");
    if (!id.startsWith("BananaFarm")) steps.push(buy(c, state, site, id));
  }
  const result = strategy.combat.rounds.find((r) => r.round === state.round);
  rounds.push({ ...state, leaks: result.leaked, lost: result.lives_lost });
  state = settle(state, result);
}
fs.writeFileSync(
  "docs/example.json",
  JSON.stringify({ steps, rounds, example: true, number: 0 }),
);
