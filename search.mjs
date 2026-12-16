import { buy, choices, compatible, limits, start, settle } from "./rules.mjs";
import { catalog, rankings } from "./ratings.mjs";

// Milestones from local experiments. Purchase dates and affordability are
// recomputed in combat for the selected difficulty, never copied from a replay.
const castle =
  "F:EngineerMonkey I:EngineerMonkey K:EngineerMonkey H:DartMonkey-023 G:BombShooter-102 G:BombShooter-202 G:BombShooter-302 H:DartMonkey-024 G:BombShooter-402 J:BombShooter-032 J:BombShooter-042 A:BoomerangMonkey-402 E:WizardMonkey-402 L:BombShooter-402 M:MonkeyVillage-220 N:WizardMonkey-402 B:DartMonkey-204 C:BombShooter-042 D:BombShooter-042 Q:MonkeyVillage-220"
    .split(" ")
    .map((s) => s.split(":"));
const core = [
  "MonkeySub",
  "DartMonkey",
  "EngineerMonkey",
  "NinjaMonkey",
  "BoomerangMonkey",
  "DartMonkey-003",
  "DartMonkey-023",
  "BombShooter-002",
  "BoomerangMonkey-302",
  "BombShooter-302",
  "BombShooter-032",
  "DartMonkey-024",
  "BombShooter-042",
  "BoomerangMonkey-402",
  "BombShooter-402",
  "WizardMonkey-402",
  "MonkeySub-022",
  "MonkeySub-204",
];
const spent = (items, build) =>
  Object.values(build).reduce((n, id) => n + items[id].cost, 0);
function siteFor(row, build, offset = 0) {
  return row.sites.filter((s) => !build[s.site])[offset]?.site;
}
function anchors(items, votes = {}) {
  const out = [],
    build = {};
  for (const id of [
    "EngineerMonkey",
    "DartMonkey-023",
    "BombShooter-302",
    "DartMonkey-024",
    "BombShooter-402",
    "BoomerangMonkey-402",
    "BombShooter-402",
    "MonkeyVillage-220",
    "WizardMonkey-402",
    "BombShooter-402",
    "WizardMonkey-402",
    "DartMonkey-204",
    "WizardMonkey-402",
    "MonkeySub-204",
    "MonkeySub-204",
    "MonkeySub-204",
  ]) {
    const row = items[id];
    const prev = Object.keys(build).find(
      (k) => row.path.includes(build[k]) && build[k] !== id,
    );
    const score = (s) => s.score + 10 * (votes[s.site + id] || 0);
    const k =
      prev ||
      row.sites
        .filter((s) => !build[s.site])
        .sort((a, b) => score(b) - score(a))[0]?.site;
    if (k) {
      out.push([k, id]);
      build[k] = id;
    }
  }
  return out;
}
export function research(c, simulate, progress) {
  const items = rankings(c, catalog(c));
  const all = Object.values(items).filter((r) => r.sites.length);
  const ladders = () =>
    c.key === "darkcastle" ? [castle, anchors(items)] : [anchors(items)];
  function benchmark(round, ids) {
    const results = [];
    for (const id of ids) {
      const row = items[id],
        site = row.sites[0]?.site;
      if (!site) continue;
      // Aura-only upgrades are measured by the extra damage they enable.
      const build = { [site]: id };
      let baseline = 0,
        basePops = 0,
        partner;
      if (row.role === "support") {
        const p = c.sites[site];
        partner = items["DartMonkey-023"].sites.find(
          ({ site: k }) =>
            k !== site &&
            Math.hypot(c.sites[k].x - p.x, c.sites[k].z - p.z) <=
              c.towers[id].range,
        )?.site;
        if (partner) {
          build[partner] = "DartMonkey-023";
          const out = simulate({ round, build: { [partner]: build[partner] } });
          baseline = out.towers[0].damage;
          basePops = out.pops;
        }
      }
      const out = simulate({ round, build });
      results.push({
        id,
        site,
        partner,
        damage: out.towers.reduce((n, t) => n + t.damage, 0) - baseline,
        pops: out.pops - basePops,
        lost: out.lives_lost,
      });
    }
    return results;
  }
  function solve(round, deep = false, measured = []) {
    const wave = c.waves[round - 1];
    const hasCamo = wave.groups.some((g) => c.bloons[g.kind].camo);
    const moab = wave.groups.some((g) => c.bloons[g.kind].moab);
    const limit = deep ? 160 : 38;
    let best = null,
      near = null,
      checks = 0,
      budget = 0;
    const seen = new Map();
    function probe(build) {
      if (Object.entries(build).some(([k, id]) => !compatible(c, build, k, id)))
        return null;
      const cost = spent(items, build);
      if (best && cost >= best.cost) return null;
      const key = JSON.stringify(Object.entries(build).sort());
      if (seen.has(key)) return seen.get(key);
      budget = Math.max(budget, cost);
      if (deep) progress({ round, budget, checks });
      const out = simulate({ round, build });
      checks++;
      const damage = out.towers.reduce((n, t) => n + t.damage, 0);
      const row = {
        round,
        build,
        cost,
        damage,
        lost: out.lives_lost,
        leaks: out.leaked,
        clear: out.cleared,
      };
      if (out.cleared) best = row;
      if (
        !near ||
        row.lost < near.lost ||
        (row.lost === near.lost && row.damage > near.damage)
      )
        near = row;
      seen.set(key, row);
      return row;
    }
    const value = (r) => r.power / r.cost;
    const ranked = all
      .filter((r) => r.power > 0 && (!hasCamo || c.towers[r.id].camo_detection))
      .sort((a, b) => value(b) - value(a));
    const ids = new Set([
      ...core,
      ...measured,
      ...ranked.slice(0, deep ? 12 : 3).map((r) => r.id),
    ]);
    for (const role of ["line", "radial", "curve", "global", "splash"]) {
      const top = ranked.find((r) => r.role === role);
      if (top) ids.add(top.id);
    }
    const candidates = [...ids]
      .map((id) => items[id])
      .filter((r) => r?.sites.length)
      .sort((a, b) => a.cost - b.cost);
    let current = {},
      base = 0;
    for (const cap of [
      650, 1400, 3200, 6400, 14000, 28000, 56000, 112000, 224000, 448000,
    ]) {
      if (best && cap / 2 >= best.cost) break;
      const existing = spent(items, current);
      let greedy = null;
      for (const r of candidates) {
        if (checks >= limit || r.cost > cap) break;
        if (!deep && round >= 40 && r.cost < 1400) continue;
        if (!deep && moab && r.cost < 2700) continue;
        if (hasCamo && !c.towers[r.id].camo_detection && !moab && !deep)
          continue;
        const site = r.sites[0].site;
        const solo = probe({ [site]: r.id });
        if (best) break;
        if (!solo) continue;
        let trial = solo;
        if (existing) {
          const k =
            Object.keys(current).find(
              (k) =>
                items[r.id].path.includes(current[k]) && current[k] !== r.id,
            ) || siteFor(r, current);
          if (
            !k ||
            existing + r.cost - (items[current[k]]?.cost || 0) > cap ||
            checks >= limit
          )
            continue;
          trial = probe({ ...current, [k]: r.id });
        }
        if (best) break;
        if (!trial || trial.damage <= base) continue;
        const score =
          (trial.damage - base) / Math.pow(trial.cost - existing, 0.65);
        if (!greedy || score > greedy.score) greedy = { ...trial, score };
      }
      if (best || checks >= limit) break;
      if (greedy) {
        current = greedy.build;
        base = greedy.damage;
      }
    }
    // Re-evaluate coordinated packages to escape local optima such as camo
    // waves where an unassisted damage tower cannot score any hits.
    for (const ladder of ladders()) {
      const build = {};
      for (const [site, id] of ladder) {
        build[site] = id;
        if (best && spent(items, build) >= best.cost) break;
        if (!deep && round > 39 && spent(items, build) < 3000) continue;
        if (probe({ ...build })?.clear) break;
      }
    }
    if (!best || deep) {
      let trial = { ...current };
      for (let i = 0; i < 3; i++) {
        for (const id of [
          "BombShooter-402",
          "DartMonkey-024",
          "MonkeyVillage-220",
          "BoomerangMonkey-402",
          "WizardMonkey-402",
          "MonkeySub-204",
        ]) {
          const k = siteFor(items[id], trial);
          if (!k) continue;
          trial[k] = id;
          if (best && spent(items, trial) >= best.cost) break;
          if (probe({ ...trial })?.clear) break;
        }
      }
    }
    if (round <= 5 && (!best || best.cost > c.mode.cash)) {
      const opening = opener(round);
      if (opening) probe(opening);
    }
    // Try alternative lines of fire for the strongest single-tower results.
    if (deep) {
      const contenders = [...seen.values()]
        .filter((v) => Object.keys(v.build).length === 1)
        .sort((a, b) => b.damage / b.cost - a.damage / a.cost)
        .slice(0, 10);
      for (const v of contenders) {
        const id = Object.values(v.build)[0];
        for (const s of items[id].sites.slice(1, 4)) probe({ [s.site]: id });
      }
    }
    if (best) {
      for (const [k, id] of Object.entries(best.build).sort(
        (a, b) => items[b[1]].cost - items[a[1]].cost,
      )) {
        const smaller = { ...best.build };
        delete smaller[k];
        if (Object.keys(smaller).length && probe(smaller)?.clear) continue;
        const path = items[id].path.slice(0, -1);
        for (const prev of deep ? path : path.slice(-1))
          if (probe({ ...best.build, [k]: prev })?.clear) break;
      }
    }
    return { ...(best || near), checks, budget };
  }
  // Search cheap openings as a group. Individual towers can each miss a
  // lane, so the best solo result need not belong to the best combination.
  const openings = new Map();
  function opener(round) {
    if (openings.has(round)) return openings.get(round);
    const candidates = [];
    for (const row of all.filter((r) => r.cost <= c.mode.cash)) {
      for (const { site } of row.sites.slice(0, 8)) {
        const build = { [site]: row.id };
        const result = simulate({ round, build });
        candidates.push({
          site,
          id: row.id,
          cost: row.cost,
          lost: result.lives_lost,
        });
      }
    }
    candidates.sort((a, b) => a.cost - b.cost || a.lost - b.lost);
    let best = candidates.find((a) => a.lost === 0);
    let limit = best?.cost ?? c.mode.cash + 1;
    let winner = best ? { [best.site]: best.id } : null;
    function combine(build, spent, from) {
      for (let i = from; i < candidates.length; i++) {
        const a = candidates[i],
          cost = spent + a.cost;
        if (cost >= limit) break;
        if (build[a.site]) continue;
        const next = { ...build, [a.site]: a.id };
        if (spent && simulate({ round, build: next }, false, true).cleared) {
          winner = next;
          limit = cost;
        } else if (cost + candidates[0].cost < limit)
          combine(next, cost, i + 1);
      }
    }
    combine({}, 0, 0);
    openings.set(round, winner);
    return winner;
  }
  // A crosspath can have multiple equally priced sequences. Preserve a
  // tower even if it took a different route to its current tier.
  function route(from, id) {
    if (!from) return items[id].path;
    if (from === id) return [];
    const a = c.towers[from],
      b = c.towers[id];
    if (a.family !== b.family || [...a.tier].some((v, i) => v > b.tier[i]))
      return null;
    for (const [to] of a.links) {
      const rest = route(to, id);
      if (rest) return [to, ...rest];
    }
    return null;
  }
  // Force legal, sequential purchases even when testing a multi-tier package.
  function extend(state, targets) {
    const next = { ...state, build: { ...state.build } },
      actions = [];
    for (const [site, id] of targets) {
      const from = next.build[site];
      if (from === id) continue;
      if (!compatible(c, next.build, site, id)) return null;
      const path = route(from, id);
      if (!path) return null;
      if (items[id].cost - (items[from]?.cost || 0) > next.cash) return null;
      for (const to of path) actions.push(buy(c, next, site, to));
    }
    return { next, actions };
  }
  // If a lane is missed, try all affordable actions before abandoning a
  // cheap opening. Keep several distinct improvements for a second purchase.
  function repair(state) {
    let beam = [{ next: state, actions: [] }];
    for (let depth = 0; depth < 3; depth++) {
      const options = [],
        seen = new Set();
      for (const partial of beam) {
        const from = partial.next;
        for (const k of Object.keys(c.sites)) {
          for (const a of choices(c, from, k)) {
            if (a.cost > from.cash) continue;
            const trial = extend(from, [[k, a.id]]);
            if (!trial) continue;
            const key = JSON.stringify(Object.entries(trial.next.build).sort());
            if (seen.has(key)) continue;
            seen.add(key);
            const result = simulate(trial.next);
            options.push({
              ...trial,
              actions: [...partial.actions, ...trial.actions],
              result,
            });
          }
        }
      }
      options.sort(
        (a, b) =>
          a.result.lives_lost - b.result.lives_lost ||
          a.next.spent - b.next.spent,
      );
      if (options[0]?.result.cleared) return options[0];
      beam = options.slice(0, 4);
    }
  }
  function sequence(difficulty, solutions, ladder, adaptive) {
    const [first, last] = limits[difficulty];
    let state = start(c.mode, first),
      cursor = 0;
    const rounds = [],
      steps = [];
    for (; state.round <= last;) {
      const round = state.round;
      progress({ phase: "Linking", round, adaptive });
      let out = simulate(state, false, true);
      const options = [];
      if (out.leaked) {
        const test = (targets, end) => {
          const trial = extend(state, targets);
          if (!trial || !trial.actions.length) return;
          const result = simulate(trial.next, false, true);
          if (result.cleared) options.push({ ...trial, result, end });
        };
        const pending = [];
        for (let i = cursor; i < ladder.length; i++) {
          const [k, id] = ladder[i];
          if (!route(state.build[k], id)) continue;
          pending.push([k, id]);
          test(pending, i + 1);
          if (options.length) break;
        }
        if (adaptive || !options.length) {
          for (const row of solutions
            .filter((r) => r.clear && r.round >= round)
            .slice(0, 5)) {
            const targets = Object.entries(row.build).filter(([k, id]) =>
              route(state.build[k], id),
            );
            test(targets, cursor);
          }
          for (const id of core) {
            const k =
              Object.keys(state.build).find(
                (k) => route(state.build[k], id) && state.build[k] !== id,
              ) || siteFor(items[id], state.build);
            if (k) test([[k, id]], cursor);
          }
        }
        if (round === first && !options.length) {
          const opening = opener(round);
          if (opening) test(Object.entries(opening), cursor);
        }
        if (!options.length && round <= 15) {
          const fixed = repair(state);
          if (fixed) options.push({ ...fixed, end: cursor });
        }
        if (!options.length) break;
        const win = options.sort((a, b) => a.next.spent - b.next.spent)[0];
        cursor = win.end;
        state = win.next;
        out = win.result;
        steps.push(...win.actions);
      }
      rounds.push({ ...state, leaks: 0, lost: 0 });
      state = settle(state, out);
    }
    return {
      steps,
      rounds,
      complete: state.round > last,
      remaining: state.lives,
      spent: state.spent,
      stopped: state.round,
    };
  }
  // Work backwards from the final defense. Remove a whole late purchase
  // or the last tier only when every subsequent wave still clears. Rebuild
  // the suffix ledger because regrow and pop cash can change with the build.
  function trim(plan) {
    const done = new Set();
    for (const last of [...plan.steps].reverse()) {
      if (done.has(last.site)) continue;
      done.add(last.site);
      const startIndex = plan.rounds.findIndex((r) => r.round === last.round);
      const suffix = plan.rounds.slice(startIndex);
      const bundle = plan.steps.filter(
        (s) => s.site === last.site && s.round === last.round,
      );
      const remove = bundle.reduce((n, s) => n + s.cost, 0);
      for (const [price, from] of [
        [remove, bundle[0].from],
        [last.cost, last.from],
      ]) {
        progress({ phase: "Trimming", round: last.round });
        let current = structuredClone(suffix[0]);
        current.spent -= price;
        current.cash += price;
        if (from) current.build[last.site] = from;
        else delete current.build[last.site];
        const replacement = [];
        for (const row of suffix) {
          if (row.round !== last.round) {
            const actions = plan.steps.filter((s) => s.round === row.round);
            if (actions.reduce((n, s) => n + s.cost, 0) > current.cash) break;
            for (const a of actions) buy(c, current, a.site, a.id);
          }
          const out = simulate(current, false, true);
          if (!out.cleared) break;
          replacement.push(current);
          current = settle(current, out);
        }
        if (replacement.length === suffix.length) {
          plan.rounds.splice(startIndex, suffix.length, ...replacement);
          plan.steps = plan.steps.filter(
            (a) =>
              a.site !== last.site ||
              a.round !== last.round ||
              (price !== remove && a !== last),
          );
          plan.spent -= price;
          break;
        }
        if (remove === last.cost) break;
      }
    }
    return plan;
  }
  function link(difficulty, solutions) {
    const votes = {};
    for (const row of [...solutions].reverse())
      if (row.clear)
        for (const [site, id] of Object.entries(row.build))
          votes[site + id] = (votes[site + id] || 0) + row.round / 20;
    const trials = [
      sequence(difficulty, solutions, anchors(items, votes), true),
    ];
    for (const ladder of ladders())
      trials.push(sequence(difficulty, solutions, ladder, false));
    const best = trials.sort(
      (a, b) => b.rounds.length - a.rounds.length || a.spent - b.spent,
    )[0];
    return best.complete ? trim(best) : best;
  }
  return { benchmark, solve, link };
}
