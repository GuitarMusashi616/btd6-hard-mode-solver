import {
  limits,
  choices,
  start as initial,
  buy,
  settle,
  name,
  tier,
} from "./rules.mjs";
const $ = (id) => document.getElementById(id);
const canvas = document.querySelector("canvas"),
  ctx = canvas.getContext("2d");

const read = async (path) => {
  const res = await fetch(path);
  if (!res.ok) throw Error("Unable to load " + path);
  return res.json();
};
const [models, maps] = await Promise.all([
  read("./models.json"),
  read("./maps.json"),
]);
let c,
  data,
  sites,
  worker,
  state,
  plans = [],
  mode = "sim",
  step = 0,
  history = [],
  guideReturn,
  branched = false;
const plan = () => plans[+$("planSelect").value];
const difficulty = () => $("difficulty").value;
const key = () => "castle-v1-" + $("map").value + "-" + difficulty();
const kinds = Object.keys(models.bloons)
  .sort()
  .map((k) => models.bloons[k]);
const colors = {
  SuperMonkey: "#58baff",
  MonkeyVillage: "#ffdaa3",
  DartMonkey: "#caa37c",
  BoomerangMonkey: "#f39c67",
  IceMonkey: "#a8e9ff",
  TackShooter: "#ec95db",
  WizardMonkey: "#c7a9fc",
  MonkeySub: "#74bfff",
  SniperMonkey: "#95bb89",
  EngineerMonkey: "#ffc672",
  BombShooter: "#a6b4d0",
  GlueGunner: "#b8e479",
  NinjaMonkey: "#f58b9b",
};
const label = (id) => name(id) + " " + tier(id);
let build = {},
  selected = "",
  hover = "",
  layer = "Track",
  trace = null,
  index = 0,
  playing = false,
  busy = false,
  elapsed = 0;
const wave = () => c.waves[state.round - 1];
const frame = () => trace?.frames[index - 1];
const metric = (k, v) => '<div class="metric">' + k + "<b>" + v + "</b></div>";
function forecast() {
  const groups = wave().groups,
    arrivals = [];
  let rbe = 0;
  for (const g of groups) {
    rbe += g.count * c.bloons[g.kind].rbe;
    for (let i = 0; i < g.count; i++)
      arrivals.push(
        Math.round(
          60 * (g.start + (i * g.duration) / Math.max(1, g.count - 1)),
        ),
      );
  }
  arrivals.sort((a, b) => a - b);
  let peak = 0,
    j = 0;
  arrivals.forEach((t, i) => {
    while (t - arrivals[j] >= 60) j++;
    peak = Math.max(peak, i - j + 1);
  });
  const duration = arrivals.at(-1) / 60;
  $("forecast").innerHTML =
    metric("Scheduled bloons", arrivals.length) +
    metric("Total RBE", rbe) +
    metric("Incoming RBE/s", duration ? (rbe / duration).toFixed(1) : "Burst") +
    metric("Peak arrivals / 1s", peak);
  $("summary").textContent =
    groups.length + " groups · last spawn at " + duration.toFixed(2) + "s";
  $("groups").innerHTML = groups
    .map(
      (g) =>
        "<p>" +
        g.start.toFixed(2) +
        "s · " +
        g.count +
        " × " +
        c.bloons[g.kind].name +
        "</p>",
    )
    .join("");
}
function path(points) {
  ctx.beginPath();
  for (const [x, z] of points) ctx.lineTo(x, -z);
}
function dot(x, z, r, fill, stroke, width = 0.7) {
  ctx.beginPath();
  ctx.arc(x, -z, r, 0, Math.PI * 2);
  ctx.fillStyle = fill;
  ctx.fill();
  if (stroke) {
    ctx.lineWidth = width;
    ctx.strokeStyle = stroke;
    ctx.stroke();
  }
}
function text(str, x, z, color, size = 5) {
  ctx.fillStyle = color;
  ctx.font = "bold " + size + "px system-ui";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(str, x, -z);
}
const base = document.createElement("canvas");
function background() {
  base.width = canvas.width;
  base.height = canvas.height;
  ctx.setTransform(4, 0, 0, 4, 760, 570);
  ctx.fillStyle = "#1d3b3a";
  ctx.fillRect(-190, -143, 380, 286);
  for (let x = -190; x < 190; x += 10)
    for (let z = -140; z < 143; z += 10) dot(x, z, 0.45, "#355350");
  for (const a of data.map.areas) {
    path(a.points);
    ctx.closePath();
    ctx.fillStyle = {
      land: "#24413e",
      blocked: "#283444",
      trees: "#102c2a",
      castle: "#444e63",
      water: "#194c69",
      track: "#5b5548",
    }[a.kind];
    ctx.fill();
    ctx.strokeStyle = "#ffffff18";
    ctx.lineWidth = 0.6;
    ctx.stroke();
  }
  for (const route of data.map.routes)
    for (const segment of route) {
      path(segment.points);
      ctx.lineCap = "round";
      ctx.strokeStyle = segment.hidden ? "#536762" : "#ae946e";
      ctx.lineWidth = 6;
      ctx.stroke();
      ctx.setLineDash(segment.hidden ? [2, 4] : []);
      ctx.lineWidth = 0.8;
      ctx.strokeStyle = "#ffe3ae";
      ctx.stroke();
      ctx.setLineDash([]);
    }
  const [lx, lz] = data.map.leak;
  dot(lx, lz, 4, "#ff856f");
  text("EXIT", lx, lz - 10, "#ffac9d");
  base.getContext("2d").drawImage(canvas, 0, 0);
}
const palette = {
  Red: "#ff5557",
  Blue: "#529aff",
  Green: "#68da78",
  Yellow: "#ffe053",
  Pink: "#ff8acc",
  Black: "#222",
  White: "#fff",
  Lead: "#8995a5",
  Purple: "#b879fe",
  Ceramic: "#bf7040",
  Rainbow: "#f6ce99",
  Zebra: "#ddd",
};
let heatLayer,
  heatTrace,
  sampled = 0;
const cells = new Map();
function draw() {
  ctx.drawImage(base, -190, -142.5, 380, 285);
  const f = frame(),
    focus = target()?.site || hover || selected;
  if (focus) {
    const { x, z } = data.sites[focus],
      t = c.towers[build[focus] || target()?.id || "DartMonkey"];
    dot(x, z, t.range, "#78e2c61c", "#8bedd3", 0.5);
  }
  if (layer !== "Track" && index) {
    if (heatLayer !== layer || trace !== heatTrace || index < sampled) {
      cells.clear();
      sampled = 0;
      heatLayer = layer;
      heatTrace = trace;
    }
    for (let i = sampled; i < index; i++) {
      for (const [x, z] of trace.frames[i][
        layer === "Density" ? "bloons" : "hits"
      ]) {
        if (Math.abs(x) > 190 || Math.abs(z) > 142.5) continue;
        const a = Math.round(x / 6),
          b = Math.round(z / 6),
          key = a + "," + b;
        if (!cells.has(key)) cells.set(key, { x: a * 6, z: b * 6, n: 0 });
        cells.get(key).n++;
      }
    }
    sampled = index;
    const peak = Math.max(1, ...Array.from(cells.values(), (v) => v.n));
    for (const { x, z, n } of cells.values()) {
      const v = Math.sqrt(n / peak),
        g = ctx.createRadialGradient(x, -z, 0, x, -z, 11);
      g.addColorStop(
        0,
        "hsla(" + (58 - 57 * v) + ",100%,57%," + (0.27 + 0.7 * v) + ")",
      );
      g.addColorStop(1, "#ff8d0000");
      dot(x, z, 11, g);
    }
  }
  for (const [k, { x, z }] of sites) {
    const tower = c.towers[build[k]];
    if (target()?.site === k) {
      dot(x, z, 10, "#ffcb5833", "#ffca61", 1.5);
      path([
        [x - 4, z + 17],
        [x + 4, z + 17],
        [x, z + 11],
      ]);
      ctx.fillStyle = "#ffce81";
      ctx.fill();
    }
    dot(
      x,
      z,
      6.3,
      tower ? colors[tower.family] : "#10212d",
      k === focus ? "#fff" : tower ? "#172333" : "#83c6ba",
      k === focus ? 1.3 : 0.7,
    );
    text(k, x, z, tower ? "#10212d" : "#c4ebe3", 6);
  }
  if (!f) return;
  for (const [x, z, i] of f.bloons) {
    const b = kinds[i],
      r = b.moab ? 7 : 3.4;
    dot(
      x,
      z,
      r,
      palette[b.base] || "#80cdea",
      b.camo ? "#b7ff5c" : "#17202d",
      b.camo ? 1.1 : 0.5,
    );
    dot(x - 1, z + 1, 0.75, "#ffffffac");
  }
  for (const [x, z] of f.shots) dot(x, z, 1, "#f9edbd");
  for (const [x, z] of f.hits) text("✦", x, z, "#fff", 9);
}
function render() {
  const f = frame(),
    t = f?.t || 0,
    end = trace && index === trace.frames.length;
  const rows =
    f?.stats ||
    Object.keys(build)
      .sort()
      .map((label) => ({ label, damage: 0, pops: 0 }));
  const damage = rows.reduce((s, r) => s + r.damage, 0);
  $("stats").innerHTML =
    metric(
      "Spawned / active",
      (f?.spawned || 0) + " / " + (f?.bloons.length || 0),
    ) +
    metric("Leaks / lives lost", (f?.leaks || 0) + " / " + (f?.lost || 0)) +
    metric("Pops", f?.pops || 0) +
    metric("Pop cash", "$" + (f?.cash || 0).toFixed(2)) +
    metric("Pops / s", t ? (f.pops / t).toFixed(1) : "—") +
    metric("Damage / s", t ? (damage / t).toFixed(1) : "—");
  $("results").innerHTML =
    "<table><tr><th>Site · tower</th><th>Pops</th><th>Damage</th></tr>" +
    rows
      .map(
        (r) =>
          '<tr><td style="color:' +
          colors[c.towers[build[r.label]].family] +
          '">' +
          r.label +
          " · " +
          label(build[r.label]) +
          "</td><td>" +
          r.pops +
          "</td><td>" +
          r.damage.toFixed(1) +
          "</td></tr>",
      )
      .join("") +
    "</table>";
  $("play").textContent = playing ? "Ⅱ Pause" : end ? "↻ Replay" : "▶ Play";
  $("status").textContent =
    "Round " +
    wave().round +
    " · " +
    (busy
      ? "Simulating…"
      : end
        ? f.leaks
          ? "Leaked"
          : "Cleared"
        : playing
          ? "Playing"
          : index
            ? "Paused"
            : "Ready");
  $("seek").max = trace?.frames.length || 0;
  $("seek").value = index;
  $("time").textContent =
    t.toFixed(2) +
    "s" +
    (trace ? " / " + trace.outcome.seconds.toFixed(2) + "s" : "");

  controls(f, end);
  $("step").disabled = busy || !!end;
  $("seek").disabled = busy || !trace;
  $("legend").textContent =
    mode === "guide"
      ? "Gold ring = current step · Filled circles = towers already placed"
      : layer === "Track"
        ? "Dashed track = hidden  ·  Lime rim = camo  ·  Hover for range  ·  Spawns enter from off-map"
        : "Yellow → red · " +
          (layer === "Density"
            ? "Cumulative bloon occupancy"
            : "Cumulative layer pops") +
          " relative to the busiest cell so far";
  draw();
}
function rewind() {
  index = elapsed = 0;
  playing = false;
  render();
}
function change() {
  trace = null;
  forecast();
  rewind();
}
$("reset").onclick = rewind;
for (const btn of $("layers").children)
  btn.onclick = () => {
    layer = btn.textContent;
    for (const b of $("layers").children)
      b.classList.toggle("active", btn === b);
    render();
  };
function locate(e) {
  const r = canvas.getBoundingClientRect(),
    x = ((e.clientX - r.left) * 380) / r.width - 190,
    z = 142.5 - ((e.clientY - r.top) * 285) / r.height;
  return sites.find(([, s]) => Math.hypot(x - s.x, z - s.z) < 7)?.[0] || "";
}
canvas.onpointermove = (e) => {
  const k = locate(e);
  if (k !== hover) {
    hover = k;
    draw();
  }
};
canvas.onpointerleave = () => {
  hover = "";
  draw();
};

canvas.onclick = (e) => {
  const k = locate(e);
  if (!k || busy || mode === "guide") return;
  selected = k;
  shop();
  draw();
};
let previous = 0;
async function start(single) {
  if (playing) {
    playing = false;
    if (!single) return render();
  }
  if (!trace) {
    lock(true);
    render();

    try {
      trace = await request({ state });
    } catch (error) {
      lock(false);
      render();
      shop();
      $("message").textContent = error.message;
      return;
    }
    lock(false);
    shop();
  }
  if (index === trace.frames.length) rewind();
  if (single) {
    index++;
    elapsed = frame().t;
  } else {
    previous = performance.now();
    playing = true;
  }
  render();
}
$("play").onclick = () => start(false);
$("step").onclick = () => start(true);
$("seek").oninput = (e) => {
  playing = false;
  index = +e.target.value;
  elapsed = frame()?.t || 0;
  render();
};
function tick(now) {
  if (playing) {
    elapsed += ((now - previous) / 1000) * +$("speed").value;
    previous = now;
    const before = index;
    while (index < trace.frames.length && trace.frames[index].t <= elapsed)
      index++;
    if (index === trace.frames.length) playing = false;
    if (index !== before) render();
  }
  requestAnimationFrame(tick);
}

function request(payload) {
  return new Promise((resolve, reject) => {
    worker.onmessage = ({ data }) => {
      if (data.update) {
        $("info").textContent =
          "Checking continuous build · Round " + data.update.round;
        return;
      }
      if (data.progress) {
        $("info").textContent =
          "Testing round " +
          data.progress +
          " of " +
          limits[difficulty()][1] +
          "…";
        return;
      }
      data.error ? reject(Error(data.error)) : resolve(data.result);
    };
    worker.onerror = (e) => reject(Error(e.message));
    worker.postMessage(payload);
  });
}
function makeWorker() {
  worker?.terminate();
  worker = new Worker("./worker.mjs", { type: "module" });
  return request({ init: c });
}
function lock(value) {
  busy = value;
  for (const el of document.querySelectorAll("button,select,input"))
    if (el.id !== "cancel") el.disabled = value;
}
function populate() {
  $("planSelect").replaceChildren();
  if (!plans.length) $("planSelect").add(new Option("No saved builds", ""));
  plans.forEach((p, i) =>
    $("planSelect").add(
      new Option(
        p.example
          ? "Searched defense · R3–41"
          : "Build " +
              p.number +
              " · " +
              (p.complete
                ? "Completed"
                : "Stopped at R" + p.rounds.at(-1).round) +
              " · " +
              p.steps.length +
              " steps",
        i,
      ),
    ),
  );
  $("planSelect").selectedIndex = Math.max(0, plans.length - 1);
}
function save() {
  try {
    localStorage.setItem(key(), JSON.stringify(plans));
  } catch {
    $("info").textContent =
      "Storage full. This build is only available until reload.";
  }
}
async function configure() {
  playing = false;
  lock(true);
  $("info").textContent = "Loading map…";
  try {
    data = await read("./maps/" + $("map").value + ".json");
    c = {
      ...models,
      ...data,
      key: $("map").value,
      mode: models.modes[difficulty()],
    };
    sites = Object.entries(c.sites);
    await makeWorker();
    const saved = localStorage.getItem(key());
    plans = saved
      ? JSON.parse(saved)
      : key() === "castle-v1-darkcastle-hard"
        ? [await read("./example.json")]
        : [];
    populate();
    background();
    $("notes").textContent =
      (data.notes.length
        ? "Route assumptions · " + data.notes.join(" · ")
        : "") + "  Multiple lanes use round-robin spawns.";
    $("info").textContent = "";
    lock(false);
    switchMode("sim");
  } catch (e) {
    $("info").textContent = e.message;
    $("map").disabled = false;
    $("difficulty").disabled = false;
  }
}
async function generate() {
  playing = false;
  lock(true);
  $("cancel").hidden = false;
  $("info").textContent = "Searching affordable placements and upgrades…";
  try {
    const number = (plans.at(-1)?.number || 0) + 1;
    let p = await request({ job: "link", args: [difficulty(), []] });
    if (!p.complete)
      p = await request({ generate: difficulty(), variant: number - 1 });
    const duplicate = plans.findIndex(
      (q) => JSON.stringify(q.steps) === JSON.stringify(p.steps),
    );
    if (duplicate >= 0) {
      lock(false);
      populate();
      $("planSelect").selectedIndex = duplicate;
      $("info").textContent =
        "This search matched a saved build. Opening it now.";
      switchMode("sim");
      switchMode(p.steps.length ? "guide" : "replay");
      $("cancel").hidden = true;
      return;
    }
    p.number = number;
    plans.push(p);
    $("info").textContent = p.complete
      ? "All rounds survived in simulation."
      : "Partial build · Lives ran out on round " +
        p.rounds.at(-1).round +
        ". Try another build or branch in replay.";
    save();
    populate();
    lock(false);
    switchMode("sim");
    switchMode(p.steps.length ? "guide" : "replay");
  } catch (e) {
    lock(false);
    $("info").textContent = e.message;
    render();
    shop();
  }
  $("cancel").hidden = true;
}
$("cancel").onclick = async () => {
  $("cancel").hidden = true;
  await makeWorker();
  lock(false);
  $("info").textContent = "Search canceled.";
  render();
  shop();
};
function target() {
  if (mode === "guide") return plan().steps[step];
  if (mode !== "guided") return;
  return plan().steps.find(
    (a) =>
      a.round <= state.round &&
      (!build[a.site] ||
        name(build[a.site]) !== name(a.id) ||
        c.towers[a.id].tier
          .split("")
          .some((v, i) => v > c.towers[build[a.site]].tier[i])),
  );
}
function instruction(a) {
  const p = c.sites[a.site];
  const task = a.from
    ? "Upgrade " +
      name(a.id) +
      " at " +
      a.site +
      " · " +
      a.title +
      " (" +
      tier(a.from) +
      " → " +
      tier(a.id) +
      ")"
    : "Place " + name(a.id) + " at " + a.site;
  return (
    "Round " +
    a.round +
    "  /  $" +
    a.cost +
    "<br><strong>" +
    task +
    "</strong><br>" +
    Math.round((p.x + 190) / 3.8) +
    "% across · " +
    Math.round((142.5 - p.z) / 2.85) +
    "% down"
  );
}
function showStep(i) {
  step = i;
  const p = plan(),
    a = p.steps[i];
  const row = p.rounds.find((r) => r.round === a.round);
  state = { ...row, build: {} };
  for (const s of p.steps.slice(0, i + 1)) state.build[s.site] = s.id;
  for (const s of p.steps.slice(i + 1))
    if (s.round === a.round) {
      state.spent -= s.cost;
      state.cash += s.cost;
    }
  build = state.build;
  $("instruction").innerHTML = instruction(a);
  $("stepTitle").textContent = "Step " + (i + 1) + " of " + p.steps.length;
  $("prev").disabled = !i;
  $("forward").disabled = i === p.steps.length - 1;
  for (const [n, b] of [...$("steps").children].entries())
    b.classList.toggle("active", i === n);
  const b = $("steps").children[i];
  $("steps").scrollTop = b.offsetTop - $("steps").firstChild.offsetTop - 105;
  change();
}
function guide() {
  $("steps").replaceChildren();
  plan().steps.forEach((a, i) => {
    const b = document.createElement("button");
    b.textContent =
      i +
      1 +
      ". R" +
      a.round +
      " · " +
      a.site +
      " · " +
      (a.from ? a.title + " → " + tier(a.id) : "Place " + name(a.id)) +
      " · $" +
      a.cost;
    b.onclick = () => showStep(i);
    $("steps").append(b);
  });
  const i = plan().steps.findIndex((a) => a.round >= state.round);
  showStep(i < 0 ? plan().steps.length - 1 : i);
}
function setRun(newState) {
  state = newState;
  build = state.build;
  selected = hover = "";
  history = [];
  change();
  shop();
}
function loadPlan() {
  branched = false;
  const row = plan().rounds.find((r) => r.round === +$("wave").value);
  setRun(structuredClone(row));
}
function switchMode(next, restore = false) {
  playing = false;
  if (next === "guide" && mode !== "guide")
    guideReturn = { mode, state, trace, index, elapsed, history, selected };
  mode = next;
  const isGuide = mode === "guide",
    replay = mode === "replay";
  $("guidePanel").hidden = $("guideNav").hidden = !isGuide;
  $("runPanel").hidden = document.querySelector("footer").hidden = isGuide;
  $("wave").hidden = $("plan").hidden = !replay;
  $("restart").hidden = $("next").hidden = isGuide;
  for (const b of $("modes").children)
    b.classList.toggle("active", b.id === mode);
  $("layers").hidden = isGuide;
  if (isGuide) {
    layer = "Track";
    for (const b of $("layers").children)
      b.classList.toggle("active", b.textContent === layer);
    return guide();
  }
  if (replay) {
    $("wave").replaceChildren();
    for (const r of plan().rounds)
      $("wave").add(
        new Option(
          "Round " + r.round + (r.lost ? " · −" + r.lost + " lives" : ""),
          r.round,
        ),
      );
  }
  if (restore) {
    ({ state, trace, index, elapsed, history, selected } = guideReturn);
    build = state.build;
    if (replay) $("wave").value = state.round;
    forecast();
    render();
    shop();
    return;
  }
  if (replay) loadPlan();
  else setRun(initial(c.mode, limits[difficulty()][0]));
}
function shop() {
  if (mode === "guide") return;
  const a = target();
  $("hint").hidden = mode !== "guided";
  if (mode === "guided") {
    const upcoming = plan().steps.find((s) => s.round > state.round);
    $("hint").innerHTML = a
      ? instruction(a) +
        "<br>Click the gold site, then choose the highlighted purchase."
      : upcoming
        ? "Ready to play. Next purchase on round " + upcoming.round + "."
        : "All planned purchases made.";
    if (a && build[a.site] !== a.from)
      $("hint").textContent =
        "Build diverged at " +
        a.site +
        ". Undo the purchase or restart to follow the guide.";
  }
  $("shop").replaceChildren();
  $("undo").disabled = !history.length || busy;
  $("shopTitle").textContent = selected
    ? "Site " +
      selected +
      (build[selected] ? " · " + label(build[selected]) : " · Place a tower")
    : "Choose a site";
  $("sites").textContent = selected
    ? build[selected]
      ? "Range " + c.towers[build[selected]].range + " · Choose an upgrade"
      : "Choose a tower for this site."
    : "Click an empty circle to place a tower or a filled one to upgrade.";
  if (!selected) return;
  const options = choices(c, state, selected);
  if (!options.length) $("sites").textContent = "No further modeled upgrades.";
  for (const option of options) {
    const b = document.createElement("button");
    b.innerHTML =
      "<span>$" +
      option.cost +
      "</span>" +
      option.title +
      (option.from ? " · " + tier(option.id) : "");
    b.disabled = busy || option.cost > state.cash;
    b.classList.toggle("suggest", a?.site === selected && a.id === option.id);
    b.onclick = () => {
      if (busy) return;
      history.push(structuredClone(state));
      buy(c, state, selected, option.id);
      change();
      shop();
    };
    $("shop").append(b);
  }
}
function controls(f, end) {
  const dead = end && f.lost >= state.lives;
  const income = (f?.cash || 0) + (end && !dead ? 100 + state.round : 0);
  $("account").innerHTML = [
    ["Cash", "$" + Math.floor(state.cash + income)],
    ["Lives", Math.max(0, state.lives - (f?.lost || 0))],
    ["Earned", "$" + Math.floor(state.earned + income)],
    ["Spent", "$" + state.spent],
  ]
    .map(([k, v]) => "<span>" + k + " <strong>" + v + "</strong></span>")
    .join("");
  $("heading").textContent =
    $("map").selectedOptions[0].text +
    " · " +
    $("difficulty").selectedOptions[0].text +
    " · Round " +
    state.round;
  $("message").textContent = dead
    ? "Out of lives. Revise the defense or restart."
    : end
      ? "Round complete · Earned $" +
        income.toFixed(2) +
        " including $" +
        (100 + state.round) +
        " bonus"
      : !Object.keys(build).length
        ? "No towers placed. Select a site before playing."
        : "Purchases revise the starting defense and rewind this round.";
  for (const id of [
    "play",
    "reset",
    "plan",
    "wave",
    "restart",
    "generate",
    "map",
    "difficulty",
    "planSelect",
    "sim",
  ])
    $(id).disabled = busy;
  for (const id of ["guide", "guided", "replay", "delete"])
    $(id).disabled =
      busy ||
      !plan() ||
      (["guide", "guided"].includes(id) && !plan()?.steps.length);
  $("next").disabled =
    busy || !end || dead || state.round >= limits[difficulty()][1];
  if (mode === "replay" && !busy) {
    const canLoad = plan().rounds.some((r) => r.round === state.round);
    if (!canLoad) $("wave").selectedIndex = -1;
    $("plan").disabled = !$("wave").value;
    if (branched || history.length || !canLoad)
      $("message").textContent += " · Custom defense";
  }
  if (f?.leaks)
    $("message").textContent +=
      " · First leak " +
      trace.outcome.first_leak +
      " at " +
      trace.frames.find((f) => f.leaks).t.toFixed(2) +
      "s";
  $("status").textContent =
    mode === "guide"
      ? "Build guide · Round " + state.round
      : $("status").textContent;
}
$("undo").onclick = () => {
  if (busy || !history.length) return;
  state = history.pop();
  build = state.build;
  change();
  shop();
};
$("next").onclick = () => {
  const newState = settle(state, trace.outcome);
  if (mode === "replay") branched = branched || history.length > 0;
  if (
    mode === "replay" &&
    plan().rounds.some((r) => r.round === newState.round)
  ) {
    $("wave").value = newState.round;
    if (!branched) return loadPlan();
  }
  setRun(newState);
};
$("prev").onclick = () => showStep(step - 1);
$("forward").onclick = () => showStep(step + 1);
$("back").onclick = () => switchMode(guideReturn.mode, true);
$("plan").onclick = loadPlan;
$("wave").onchange = loadPlan;
$("restart").onclick = () => switchMode(mode);
$("planSelect").onchange = () => {
  switchMode("sim");
  switchMode(plan().steps.length ? "guide" : "replay");
};
$("delete").onclick = () => {
  if (!confirm("Delete this saved build?")) return;
  plans.splice(+$("planSelect").value, 1);
  save();
  populate();
  switchMode("sim");
};
for (const b of $("modes").children)
  b.onclick = () => {
    if (mode !== b.id) switchMode(b.id);
  };
$("generate").onclick = generate;
for (const [group, text] of [
  "Beginner",
  "Intermediate",
  "Advanced",
  "Expert",
].entries()) {
  const opt = document.createElement("optgroup");
  opt.label = text;
  for (const m of maps.filter((m) => m.group === group)) {
    const item = new Option(m.name, m.key);
    item.disabled = !!m.disabled;
    opt.append(item);
  }
  $("map").append(opt);
}
const params = new URLSearchParams(location.search);
$("map").value = maps.some((m) => m.key === params.get("map"))
  ? params.get("map")
  : "darkcastle";
if (Object.hasOwn(limits, params.get("mode")))
  $("difficulty").value = params.get("mode");
$("analysis").onclick = () =>
  (location.href =
    "./analysis.html?map=" + $("map").value + "&mode=" + difficulty());
$("map").onchange = $("difficulty").onchange = configure;
await configure();
if (params.has("replay") && plan()) switchMode("replay");
requestAnimationFrame(tick);
