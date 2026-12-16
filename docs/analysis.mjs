import { limits, name, tier } from "./rules.mjs";
import { roles, rankings, catalog } from "./ratings.mjs";
const $ = (id) => document.getElementById(id);
const read = async (path) => {
  const r = await fetch("./" + path + ".json");
  if (!r.ok) throw Error("Cannot load " + path);
  return r.json();
};
const money = (n) => "$" + Math.floor(n).toLocaleString("en-US");
const num = (n) =>
  n == null ? "—" : n.toLocaleString("en-US", { maximumFractionDigits: 1 });
const title = (id) => name(id) + " " + tier(id);
const params = new URLSearchParams(location.search);
const [maps, models] = await Promise.all([read("maps"), read("models")]);
const difficulty = () => $("mode").value;
const round = () => +$("round").value;
const modeLimits = () => limits[difficulty()];
const selectedMap = () => maps.find((m) => m.key === $("map").value);
const workers = [];
let c,
  items,
  focus,
  site,
  mode = "spots",
  plan,
  busy = false,
  generation = 0;
let answers = new Map(),
  tests = new Map();
const measured = () => tests.get(round()) || {};
const result = () =>
  mode === "linked"
    ? plan?.rounds.find((r) => r.round === round())
    : answers.get(round());
function status(text, done, total) {
  $("status").textContent = text;
  $("progress").hidden = !total;
  if (total) {
    $("progress").max = total;
    $("progress").value = done;
  }
}
function lock(value) {
  busy = value;
  for (const id of ["map", "mode", "round", "whole", "solve", "bench"])
    $(id).disabled = value;
  $("cancel").hidden = !value;
}
function terminate() {
  generation++;
  for (const w of workers) w.terminate();
  workers.length = 0;
}
function send(w, payload, update = () => {}) {
  return new Promise((resolve, reject) => {
    w.onmessage = ({ data }) => {
      if (data.update) return update(data.update);
      if (data.error) reject(Error(data.error));
      else resolve(data.result);
    };
    w.onerror = (e) => reject(Error(e.message || "Worker failed"));
    w.postMessage(payload);
  });
}
async function task(start, fn) {
  if (busy) return;
  lock(true);
  $("save").hidden = true;
  status(start);
  const token = generation;
  try {
    if (!workers.length) {
      const w = new Worker("./worker.mjs", { type: "module" });
      workers.push(w);
      await send(w, { init: c });
    }
    await fn(workers[0]);
  } catch (e) {
    if (generation === token) {
      terminate();
      status(e.message);
      lock(false);
    }
  } finally {
    if (generation === token) {
      lock(false);
      render();
    }
  }
}
$("cancel").onclick = () => {
  terminate();
  lock(false);
  status("Stopped. Completed results are still available.");
  render();
};
const metrics = {
  line: "Rewards long visible lanes and multiple targets aligned with a shot.",
  radial: "Rewards close track coverage spread around the tower.",
  splash: "Rewards dense route coverage and access to every lane.",
  support: "Counts other placement sites within the buff radius.",
  global: "Measures exposed track across the map with line of sight.",
  curve: "Measures reachable track length across all entrances.",
};
function filtered() {
  return Object.values(items).filter(
    (row) =>
      (!$("role").value || row.role === $("role").value) &&
      (!$("family").value || c.towers[row.id].family === $("family").value),
  );
}
function table() {
  const sort = $("sort").value,
    m = measured(),
    rows = filtered();
  const unit = (r) =>
    ["damage", "pops"].includes(sort) ? m[r.id]?.[sort] : r.power;
  const ratio = (r) => (unit(r) == null ? null : (unit(r) * 1000) / r.cost);
  const score = (r) =>
    sort === "cost"
      ? -r.cost
      : sort === "power"
        ? r.power
        : (ratio(r) ?? -Infinity);
  rows.sort((a, b) => score(b) - score(a) || a.cost - b.cost);
  $("coverage").textContent =
    rows.length +
    " of " +
    Object.keys(items).length +
    " modeled states · " +
    Object.keys(m).length +
    " tested on R" +
    round() +
    ". A dash means untested or no site.";
  const frag = document.createDocumentFragment();
  for (const r of rows) {
    const tr = document.createElement("tr");
    tr.dataset.id = r.id;
    tr.classList.toggle("selected", r.id === focus);
    tr.innerHTML =
      "<td><button>" +
      title(r.id) +
      "</button></td>" +
      [
        r.sites[0]?.site || "—",
        money(r.cost),
        num(r.power),
        num(ratio(r)),
        num(m[r.id]?.damage),
        num(m[r.id]?.pops),
      ]
        .map((v) => "<td>" + v + "</td>")
        .join("");
    tr.onclick = () => {
      mode = "spots";
      focus = r.id;
      site = r.sites[0]?.site;
      render(false);
    };
    frag.append(tr);
  }
  $("rows").replaceChildren(frag);
}
function filters() {
  const old = $("family").value;
  $("family").replaceChildren(new Option("All towers", ""));
  const families = new Set(
    Object.values(items)
      .filter((r) => !$("role").value || r.role === $("role").value)
      .map((r) => c.towers[r.id].family),
  );
  for (const family of [...families].sort())
    $("family").add(new Option(name(family), family));
  if (families.has(old)) $("family").value = old;
}
function pick() {
  const rows = filtered();
  focus = (rows.find((r) => r.sites.length) || rows[0]).id;
  site = items[focus].sites[0]?.site;
  mode = "spots";
  render();
}
const canvas = document.querySelector("canvas"),
  ctx = canvas.getContext("2d");
const base = document.createElement("canvas");
base.width = canvas.width;
base.height = canvas.height;
function line(points) {
  ctx.beginPath();
  for (const [x, z] of points) ctx.lineTo(x, -z);
}
function dot(p, r, color, border, width = 0.7) {
  ctx.beginPath();
  ctx.arc(p.x, -p.z, r, 0, 2 * Math.PI);
  ctx.fillStyle = color;
  ctx.fill();
  if (border) {
    ctx.strokeStyle = border;
    ctx.lineWidth = width;
    ctx.stroke();
  }
}
function backdrop() {
  ctx.setTransform(4, 0, 0, 4, 760, 570);
  ctx.fillStyle = "#1a3738";
  ctx.fillRect(-190, -143, 380, 286);
  for (const a of c.map.areas) {
    line(a.points);
    ctx.fillStyle =
      {
        land: "#1e3f3e",
        water: "#174f70",
        trees: "#102a2c",
        castle: "#495369",
        track: "#585345",
      }[a.kind] || "#253444";
    ctx.fill();
  }
  for (const path of c.map.routes)
    for (const part of path) {
      line(part.points);
      ctx.lineCap = "round";
      ctx.strokeStyle = part.hidden ? "#67807c" : "#b59570";
      ctx.lineWidth = 5;
      ctx.stroke();
      ctx.setLineDash(part.hidden ? [2, 4] : []);
      ctx.strokeStyle = "#fae1bb";
      ctx.lineWidth = 0.7;
      ctx.stroke();
      ctx.setLineDash([]);
    }
  const [x, z] = c.map.leak;
  dot({ x, z }, 3.4, "#ff856e");
  base.getContext("2d").drawImage(canvas, 0, 0);
}
function draw() {
  ctx.drawImage(base, -190, -142.5, 380, 285);
  const r = items[focus],
    placed = mode === "spots" ? null : result()?.build;
  const t = c.towers[focus];
  const radius = Math.max(t.range, ...t.attacks.map((a) => a.range));
  if (site) dot(c.sites[site], Math.min(540, radius), "#78e2c616", "#78e2c6");
  for (const [k, p] of Object.entries(c.sites)) {
    const rank = r.sites.findIndex((s) => s.site === k);
    const active = placed ? !!placed[k] : rank >= 0;
    const v = (r.sites[rank]?.score || 0) / (r.sites[0]?.score || 1);
    if (!active && placed) continue;
    const highlight = site === k;
    if (highlight) dot(p, 9.4, "#ffce8124", "#ffce81", 1);
    dot(
      p,
      6.2,
      !active
        ? "#223341"
        : highlight
          ? "#ffce81"
          : placed
            ? "#78e2c6"
            : "hsl(" + (208 - 53 * v) + " 59% " + (27 + 42 * v) + "%)",
      active ? "#142233" : "#536075",
    );
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.font = "bold 5.8px system-ui";
    ctx.fillStyle =
      active && (placed || highlight || v > 0.55) ? "#0d2028" : "#cfdae4";
    ctx.fillText(k, p.x, -p.z);
  }
}
function selectSite(k) {
  if (mode !== "spots") {
    const id = result()?.build[k];
    if (!id) return;
    focus = id;
  } else if (!items[focus].sites.some((s) => s.site === k)) return;
  site = k;
  render(false);
}
canvas.onclick = (e) => {
  const rect = canvas.getBoundingClientRect(),
    x = ((e.clientX - rect.left) * 380) / rect.width - 190,
    z = 142.5 - ((e.clientY - rect.top) * 285) / rect.height;
  const hit = Object.keys(c.sites).find(
    (k) => Math.hypot(c.sites[k].x - x, c.sites[k].z - z) < 7,
  );
  if (hit) selectSite(hit);
};
function view(next) {
  mode = next;
  const row = result();
  if (mode !== "spots" && row) {
    site = Object.keys(row.build)[0];
    focus = row.build[site];
  } else {
    mode = "spots";
    site = items[focus].sites[0]?.site;
  }
  render(false);
}
function render(refresh = true) {
  const r = items[focus],
    m = measured()[focus],
    s = r.sites.find((x) => x.site === site),
    row = result();
  $("mapTitle").textContent = selectedMap().name + " · R" + round();
  for (const id of ["spots", "single", "linked"])
    $(id).classList.toggle("on", mode === id);
  $("single").disabled = !answers.has(round());
  $("linked").disabled = !plan?.rounds.some((r) => r.round === round());
  $("save").hidden = !plan?.rounds.length || busy;
  $("leaders").replaceChildren();
  $("defense").replaceChildren();
  $("label").textContent =
    title(focus) + " · " + roles[r.role] + (site ? " · " + site : "");
  if (mode === "spots") {
    $("explain").textContent = s
      ? metrics[r.role] +
        " " +
        (r.role === "support"
          ? s.neighbors + " sites in range."
          : num(s.mean) + " weighted track units per lane.") +
        " Brighter sites rank higher."
      : "No compatible site on this map.";
    for (const v of r.sites.slice(0, 6)) {
      const b = document.createElement("button");
      b.innerHTML = "<b>" + v.site + "</b>" + num(v.score);
      b.onclick = () => selectSite(v.site);
      $("leaders").append(b);
    }
  } else {
    $("explain").textContent =
      mode === "linked"
        ? money(row.spent) +
          " spent · " +
          money(row.cash) +
          " left before round · " +
          row.lives +
          " lives"
        : money(row.cost) +
          " · " +
          (row.clear ? "No leaks" : row.leaks + " leaked • closest attempt") +
          " · " +
          row.checks +
          " simulated defenses";
    for (const [k, id] of Object.entries(row.build)) {
      const b = document.createElement("button");
      b.textContent = k + " · " + title(id);
      b.classList.toggle("chosen", k === site);
      b.onclick = () => selectSite(k);
      $("defense").append(b);
    }
  }
  const tiles = [
    ["Full cost", money(r.cost)],
    ["Power / s", num(r.power)],
    ["Damage / $1k", num(m ? (m.damage * 1000) / r.cost : null)],
  ];
  $("summary").innerHTML = tiles
    .map(
      ([k, v]) => '<div class="tile">' + k + "<strong>" + v + "</strong></div>",
    )
    .join("");
  $("detail").textContent = m
    ? "R" +
      round() +
      " at " +
      m.site +
      (m.partner ? " · Extra output with Dart at " + m.partner : "") +
      " · " +
      num(m.damage) +
      " damage · " +
      num(m.pops) +
      " pops · " +
      num(m.lost) +
      " lives lost"
    : "Choose Test all upgrades for actual round damage and pops.";
  $("summary").title = m
    ? "Tested at " +
      m.site +
      (m.partner ? " with Dart at " + m.partner : "") +
      " · " +
      m.lost +
      " lives lost"
    : "Run Test all upgrades for measured damage";
  if (refresh) table();
  else
    for (const tr of $("rows").children)
      tr.classList.toggle("selected", tr.dataset.id === focus);
  draw();
  timeline();
}
function timeline() {
  const [start, end] = modeLimits();
  const strip = $("strip");
  strip.replaceChildren();
  const linked = mode === "linked";
  const data = linked ? plan.rounds : [...answers.values()];
  const max = Math.max(1, ...data.map((r) => r.spent ?? r.cost));
  for (let i = start; i <= end; i++) {
    const row = linked ? plan.rounds[i - start] : answers.get(i);
    const btn = document.createElement("button");
    btn.style.height = row
      ? Math.max(8, (72 * (row.spent ?? row.cost)) / max) + "px"
      : "4px";
    btn.disabled = !row || busy;
    btn.title =
      "Round " + i + (row ? " · " + money(row.spent ?? row.cost) : "");
    btn.setAttribute("aria-label", btn.title);
    btn.classList.toggle("current", i === round());
    btn.classList.toggle("miss", row?.clear === false);
    btn.onclick = () => {
      $("round").value = i;
      view(linked ? "linked" : "single");
      table();
    };
    strip.append(btn);
  }
  $("result").textContent = plan
    ? (plan.complete
        ? "No leaks through R" + end
        : "Plan stopped before R" + plan.stopped) +
      " · " +
      money(plan.spent) +
      " spent · " +
      plan.steps.length +
      " steps"
    : answers.size
      ? [...answers.values()].filter((r) => r.clear).length +
        " of " +
        answers.size +
        " independent rounds cleared"
      : "No rounds tested yet";
  $("caption").textContent =
    (linked
      ? "Cumulative spending in the continuous plan."
      : "Independent defense cost, with failed searches in red.") +
    " Select a bar to inspect a round. Gold marks your selection. Independent budgets can exceed campaign cash.";
}
async function configure() {
  terminate();
  lock(true);
  $("cancel").hidden = true;
  status("Loading map…");
  try {
    const key = $("map").value,
      d = difficulty();
    c = {
      ...models,
      ...(await read("maps/" + key)),
      key,
      mode: models.modes[d],
    };
    items = rankings(c, catalog(c));
    plan = null;
    answers.clear();
    tests.clear();
    mode = "spots";
    $("home").href = "./?map=" + key + "&mode=" + d;
    const [first, last] = modeLimits();
    const old = +$("round").value || 40;
    $("round").replaceChildren();
    for (let i = first; i <= last; i++)
      $("round").add(new Option("Round " + i, i));
    $("round").value = Math.min(last, Math.max(first, old));
    $("notes").textContent = c.notes.join(" · ");
    $("role").value = "";
    $("family").value = "";
    $("sort").value = "value";
    focus = "DartMonkey-023";
    site = items[focus].sites[0]?.site;
    filters();
    backdrop();
    render();
    status("Choose a tier to see its best sites.");
  } catch (e) {
    status(e.message);
  } finally {
    lock(false);
  }
}
function solve(w, n, deep) {
  const best = Object.values(tests.get(n) || {})
    .sort((a, b) => b.damage / items[b.id].cost - a.damage / items[a.id].cost)
    .slice(0, 8)
    .map((x) => x.id);
  return send(w, { job: "solve", args: [n, deep, best] }, (u) =>
    status(
      "R" + n + " · Budget " + money(u.budget) + " · " + u.checks + " tests",
    ),
  );
}
$("solve").onclick = () =>
  task("Increasing the budget…", async (w) => {
    const n = round(),
      r = await solve(w, n, true),
      old = answers.get(n);
    if (
      !old ||
      (r.clear && (!old.clear || r.cost < old.cost)) ||
      (!old.clear && r.lost < old.lost)
    )
      answers.set(n, r);
    view("single");
    const best = answers.get(n);
    status(
      best.clear
        ? "No leaks · Best found " + money(best.cost)
        : "Search limit reached · " + best.lost + " lives lost",
    );
  });
$("bench").onclick = () =>
  task("Testing each modeled tier…", async (w) => {
    const n = round(),
      ids = Object.values(items)
        .filter((r) => r.sites.length)
        .map((r) => r.id);
    const scores = tests.get(n) || {};
    tests.set(n, scores);
    for (let i = 0; i < ids.length; i += 8) {
      const batch = ids.slice(i, i + 8).filter((id) => !scores[id]);
      if (!batch.length) continue;
      const out = await send(w, { job: "benchmark", args: [n, batch] });
      for (const x of out) scores[x.id] = x;
      status(
        "R" +
          n +
          " · Tested " +
          Object.keys(scores).length +
          " / " +
          ids.length,
        Object.keys(scores).length,
        ids.length,
      );
    }
    $("sort").value = "damage";
    const top = filtered()
      .filter((r) => scores[r.id])
      .sort(
        (a, b) => scores[b.id].damage / b.cost - scores[a.id].damage / a.cost,
      )[0];
    if (top) {
      focus = top.id;
      site = top.sites[0].site;
      mode = "spots";
    }
    status(
      "Tested " +
        ids.length +
        " states · " +
        (Object.keys(items).length - ids.length) +
        " without a compatible site.",
    );
  });
$("whole").onclick = () =>
  task("Searching independent rounds…", async (w) => {
    const [first, last] = modeLimits(),
      count = last - first + 1;
    plan = null;
    for (let n = first; n <= last; n++) {
      status("Independent rounds · " + n + " / " + last, n - first, count);
      if (!answers.get(n)?.clear) answers.set(n, await solve(w, n, false));
      $("round").value = n;
      if (tests.has(n) || tests.has(n - 1) || n === first) table();
      view("single");
    }
    status("Building a continuous purchase order…");
    plan = await send(
      w,
      {
        job: "link",
        args: [
          difficulty(),
          [...answers.values()].sort((a, b) => a.round - b.round),
        ],
      },
      (u) =>
        status(
          (u.phase === "Trimming"
            ? "Checking removable purchases"
            : "Checking purchase order") +
            " · R" +
            u.round,
          u.round - first,
          count,
        ),
    );
    if (plan.rounds.length) {
      $("round").value = plan.rounds.at(-1).round;
      view("linked");
    }
    status(
      plan.complete
        ? "Plan cleared all " + count + " rounds without leaks."
        : "No affordable continuation found at round " + plan.stopped + ".",
    );
  });
$("save").onclick = async () => {
  try {
    const key = "castle-v1-" + c.key + "-" + difficulty();
    const stored = localStorage.getItem(key);
    const builds = stored
      ? JSON.parse(stored)
      : key === "castle-v1-darkcastle-hard"
        ? [await read("example")]
        : [];
    builds.push({ ...plan, number: (builds.at(-1)?.number || 0) + 1 });
    localStorage.setItem(key, JSON.stringify(builds));
    location.href = $("home").href + "&replay=1";
  } catch (e) {
    status("Could not save this plan. " + e.message);
  }
};
for (const [i, label] of [
  "Beginner",
  "Intermediate",
  "Advanced",
  "Expert",
].entries()) {
  const group = document.createElement("optgroup");
  group.label = label;
  for (const map of maps.filter((m) => m.group === i))
    group.append(new Option(map.name, map.key));
  $("map").append(group);
}
$("role").add(new Option("All attack types", ""));
for (const [k, v] of Object.entries(roles)) $("role").add(new Option(v, k));
$("map").value = maps.some((m) => m.key === params.get("map"))
  ? params.get("map")
  : "darkcastle";
$("mode").value = Object.hasOwn(limits, params.get("mode"))
  ? params.get("mode")
  : "hard";
$("mode").onchange = $("map").onchange = configure;
$("role").onchange = () => {
  $("family").value = "";
  filters();
  pick();
};
$("family").onchange = pick;
$("sort").onchange = table;
$("round").onchange = () => {
  view(
    mode === "linked" ? "linked" : answers.has(round()) ? "single" : "spots",
  );
  table();
  status("Round " + round() + " selected.");
};
for (const id of ["spots", "single", "linked"]) $(id).onclick = () => view(id);
await configure();
