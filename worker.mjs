import { buy, choices, start, settle, limits } from "./rules.mjs";
const encoder = new TextEncoder(),
  decoder = new TextDecoder();
import { research } from "./search.mjs";
let wasm, c, lab;
function call(request, init = false) {
  const bytes = encoder.encode(JSON.stringify(request));
  const ptr = wasm.reserve(bytes.length);
  new Uint8Array(wasm.memory.buffer, ptr, bytes.length).set(bytes);
  const size = wasm.run(init);
  const out = JSON.parse(
    decoder.decode(new Uint8Array(wasm.memory.buffer, wasm.output(), size)),
  );
  if (out.error) throw Error(out.error);
  return out;
}
function simulate(state, trace = false, first_leak = false) {
  const towers = Object.keys(state.build)
    .sort()
    .map((label) => ({ label, spec: state.build[label], ...c.sites[label] }));
  return call({ wave: state.round - 1, towers, trace, first_leak });
}
// Prefer improvements in lives saved. Probe upgrades and new sites in turn.
// Stop as soon as one affordable candidate clears the round.
function generate(difficulty, variant) {
  const [first, last] = limits[difficulty];
  let state = start(c.mode, first);
  const steps = [],
    rounds = [];
  const sites = Object.keys(c.sites);
  const priority = [
    "EngineerMonkey",
    "NinjaMonkey",
    "BoomerangMonkey",
    "DartMonkey",
    "WizardMonkey",
    "BombShooter",
    "SniperMonkey",
    "MonkeySub",
    "TackShooter",
  ];
  const shift = variant % 4;
  priority.unshift(...priority.splice(shift, 1));
  for (; state.round <= last;) {
    postMessage({ progress: state.round });
    let out = simulate(state);
    const actions = [];
    for (let tries = 0; out.leaked && tries < 8; tries++) {
      const available = sites
        .flatMap((k) => choices(c, state, k))
        .filter((a) => a.cost <= state.cash);
      const upgrades = available
        .filter((a) => a.from)
        .sort((a, b) => b.cost - a.cost);
      const empty = sites.filter((k) => !state.build[k]);
      const placements = empty.flatMap((site) =>
        priority
          .map((id) => available.find((a) => a.site === site && a.id === id))
          .filter(Boolean),
      );
      const probes = [];
      for (let i = 0; i < Math.max(upgrades.length, placements.length); i++) {
        if (placements[i]) probes.push(placements[i]);
        if (upgrades[i]) probes.push(upgrades[i]);
      }
      let best = null,
        bestOut = out;
      for (const a of probes.slice(0, 24)) {
        const test = simulate({
          ...state,
          build: { ...state.build, [a.site]: a.id },
        });
        if (
          test.lives_lost < bestOut.lives_lost ||
          (test.lives_lost === bestOut.lives_lost && test.pops > bestOut.pops)
        ) {
          best = a;
          bestOut = test;
        }
        if (!test.leaked) break;
      }
      if (!best) break;
      actions.push(buy(c, state, best.site, best.id));
      out = bestOut;
    }
    steps.push(...actions);
    rounds.push({ ...state, leaks: out.leaked, lost: out.lives_lost });
    state = settle(state, out);
    if (!state.lives) break;
  }
  return { steps, rounds, complete: state.lives > 0, remaining: state.lives };
}
self.onmessage = async ({ data }) => {
  try {
    let result;
    if (data.init) {
      c = data.init;
      lab = null;
      wasm = (
        await WebAssembly.instantiate(
          await (await fetch("./engine.wasm")).arrayBuffer(),
        )
      ).instance.exports;
      const { mode, income, tracks, bloons, towers, waves, blockers } = c;
      result = call(
        { mode, income, tracks, bloons, towers, waves, blockers },
        true,
      );
    } else if (data.job) {
      lab ??= research(c, simulate, (update) => postMessage({ update }));
      result = lab[data.job](...data.args);
    } else if (data.generate) result = generate(data.generate, data.variant);
    else result = simulate(data.state, true);
    postMessage({ result });
  } catch (e) {
    postMessage({ error: e.message });
  }
};
