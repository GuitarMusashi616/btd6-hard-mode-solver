import { price, fits } from "./rules.mjs";
export const roles = {
  line: "Straight shots",
  radial: "Radial & freeze",
  splash: "Splash & control",
  support: "Support aura",
  global: "Long-range sight",
  curve: "Tracking & curves",
};
export function role(t) {
  if (t.family === "MonkeyVillage") return "support";
  if (t.family === "SniperMonkey") return "global";
  if (["TackShooter", "IceMonkey"].includes(t.family)) return "radial";
  if (["BombShooter", "GlueGunner"].includes(t.family)) return "splash";
  if (
    ["MonkeySub", "BoomerangMonkey"].includes(t.family) ||
    t.attacks.some((a) => a.weapons.some((w) => w.projectile.track))
  )
    return "curve";
  return "line";
}
// Each state is reached by its cheapest sequence of legal tier transitions.
export function catalog(c) {
  const items = {};
  const depth = (t) => [...t.tier].reduce((n, d) => n + Number(d), 0);
  for (const t of Object.values(c.towers).sort((a, b) => depth(a) - depth(b))) {
    if (!depth(t))
      items[t.id] = {
        id: t.id,
        cost: price(t.cost, c.mode.cost),
        path: [t.id],
      };
    const row = items[t.id];
    if (!row) continue;
    row.role = role(t);
    row.power = power(t);
    for (const [id, , base] of t.links) {
      const cost = row.cost + price(base, c.mode.cost);
      if (!items[id] || items[id].cost > cost)
        items[id] = { id, cost, path: [...row.path, id] };
    }
  }
  return items;
}
// Dense-target ceiling per second. Avoid counting alternate expire/exhaust
// events twice. Actual round scores are calculated separately in WebAssembly.
function power(t) {
  function volley(w) {
    const p = w.projectile;
    const children = (list) => list.reduce((n, x) => n + volley(x), 0);
    return (
      w.emission.count *
      (Math.max(0, p.pierce) *
        (Math.max(0, p.damage?.damage || 0) + children(p.on_contact)) +
        Math.max(children(p.on_exhaust), children(p.on_expire)))
    );
  }
  return t.attacks
    .flatMap((a) => a.weapons)
    .reduce(
      (n, w) => n + volley(w) / Math.max(w.rate, w.rate_min || 0, 1 / 60),
      0,
    );
}
const dist = (a, b) => Math.hypot(a.x - b.x, a.z - b.z);
function crosses(a, b, p, q) {
  const side = (a, b, p) =>
    (b.x - a.x) * (p.z - a.z) - (b.z - a.z) * (p.x - a.x);
  return side(a, b, p) * side(a, b, q) < 0 && side(p, q, a) * side(p, q, b) < 0;
}
function samples(c) {
  const points = [];
  for (const [lane, track] of c.tracks.entries()) {
    let d = 0,
      next = 1;
    for (let i = 1; i < track.points.length && next < track.leak; i++) {
      const [x, z] = track.points[i - 1],
        [u, v] = track.points[i],
        len = Math.hypot(x - u, z - v);
      while (next < d + len && next < track.leak) {
        const f = (next - d) / len;
        const span = track.spans.find((s) => s.start <= next && s.end > next);
        if (!span?.invulnerable)
          points.push({
            x: x + (u - x) * f,
            z: z + (v - z) * f,
            lane,
            weight: 2 / (span?.speed || 1),
          });
        next += 2;
      }
      d += len;
    }
  }
  return points;
}
export function rankings(c, items) {
  const points = samples(c);
  const walls = c.blockers.map((poly) => poly.map(([x, z]) => ({ x, z })));
  const positions = Object.entries(c.sites);
  const rays = positions.map(([key, p]) => ({
    key,
    p,
    points: points.map((q) => ({
      ...q,
      d: dist(p, q),
      angle: Math.atan2(q.z - p.z, q.x - p.x),
      blocked: walls.some((poly) =>
        poly.some((a, i) => crosses(p, q, a, poly[(i + 1) % poly.length])),
      ),
    })),
  }));
  const cache = new Map();
  for (const row of Object.values(items)) {
    const t = c.towers[row.id],
      r = row.role;
    const radius = Math.max(t.range, ...t.attacks.map((a) => a.range));
    const through = t.attacks.some((a) => a.through_walls);
    const key = [r, radius, through, t.family].join("/");
    if (!cache.has(key)) {
      const scores = [];
      for (const { key: site, p, points } of rays) {
        if (!fits(p, t.family)) continue;
        const lanes = c.tracks.map(() => 0),
          angles = new Float64Array(24);
        let total = 0;
        for (const q of points) {
          if (q.d > radius + 8 || (!through && q.blocked)) continue;
          const w = q.weight;
          lanes[q.lane] += w;
          total += w;
          angles[Math.floor(((q.angle + Math.PI) * 12) / Math.PI) % 24] += w;
        }
        const mean = total / lanes.length;
        const line =
          Math.max(...angles.map((v, i) => v + angles[(i + 1) % 24])) /
          lanes.length;
        const spread = angles.filter((v) => v > 0).length;
        const neighbors = positions.filter(
          ([k, b]) => k !== site && dist(p, b) <= radius,
        ).length;
        const score =
          r === "support"
            ? neighbors
            : r === "line"
              ? 0.45 * mean + 0.4 * line + 0.15 * Math.min(...lanes)
              : r === "radial"
                ? mean * (1 + spread / 24)
                : r === "splash"
                  ? mean * 0.6 + 0.4 * Math.min(...lanes)
                  : mean;
        scores.push({ site, score, mean, neighbors, line, spread });
      }
      cache.set(
        key,
        scores.sort((a, b) => b.score - a.score),
      );
    }
    row.sites = cache.get(key);
  }
  return items;
}
