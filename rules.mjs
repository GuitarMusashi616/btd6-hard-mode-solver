export const limits = { easy: [1, 40], medium: [1, 60], hard: [3, 80] };
export function price(base, multiplier) {
  const units = Math.round(base * multiplier * 100),
    low = Math.floor(units / 500);
  return (
    5 *
    (low + Number(units % 500 > 250 || (units % 500 === 250 && low % 2 === 1)))
  );
}
export const name = (id) =>
  id.split("-")[0].replace(/([a-z])([A-Z])/g, "$1 $2");
export const tier = (id) => (id.split("-")[1] || "000").split("").join("-");
export function start(mode, first) {
  return {
    round: first,
    cash: mode.cash,
    lives: mode.lives,
    spent: 0,
    earned: 0,
    build: {},
  };
}
export function fits(position, family) {
  const large = family === "SuperMonkey" || family === "MonkeyVillage";
  return (
    !!position.water === (family === "MonkeySub") &&
    (!large || position.clearance >= 11)
  );
}
export function compatible(c, build, site, id) {
  const { family, tier } = c.towers[id];
  const p = c.sites[site];
  if (!fits(p, family)) return false;
  const large = (f) => f === "SuperMonkey" || f === "MonkeyVillage";
  const path = tier.indexOf("5");
  return Object.entries(build).every(([k, other]) => {
    if (k === site) return true;
    const t = c.towers[other];
    if (path >= 0 && t.family === family && t.tier[path] === "5") return false;
    if (!large(t.family) || !large(family)) return true;
    const q = c.sites[k];
    return Math.hypot(p.x - q.x, p.z - q.z) >= 22;
  });
}
export function choices(c, state, site) {
  const from = state.build[site];
  const links = from
    ? c.towers[from].links
    : Object.keys(c.towers)
        .filter((id) => !id.includes("-") && fits(c.sites[site], id))
        .map((id) => [id, name(id), c.towers[id].cost]);
  return links
    .filter(([id]) => compatible(c, state.build, site, id))
    .map(([id, title, base]) => ({
      round: state.round,
      site,
      id,
      title,
      from,
      cost: price(base, c.mode.cost),
    }));
}
export function buy(c, state, site, id) {
  const action = choices(c, state, site).find((a) => a.id === id);
  if (!action || state.cash < action.cost)
    throw Error("Unavailable or unaffordable purchase");
  state.cash -= action.cost;
  state.spent += action.cost;
  state.build[site] = id;
  return action;
}
export function settle(state, outcome) {
  const lives = Math.max(0, state.lives - outcome.lives_lost);
  const income = outcome.pop_cash + (lives > 0 ? 100 + state.round : 0);
  return {
    ...state,
    round: state.round + 1,
    build: { ...state.build },
    lives,
    cash: state.cash + income,
    earned: state.earned + income,
  };
}
