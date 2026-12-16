//! Deterministic 60-tick combat simulation driven by normalized game models.
//!
//! The specs come from `tools/combat_data.py`. Every number used here (ranges,
//! rates, pierce, damage, immunities, speeds, children, cash and leak damage)
//! is read from the model export. The engine-level assumptions that the export
//! does not state are collected in `ASSUMPTIONS` and published with each report.

use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

pub const TICKS: f64 = 60.0;
const DT: f64 = 1.0 / TICKS;
const WHITE: u32 = 4;
const FROZEN: u32 = 16;
/// Stop a round that has not finished after this much game time.
const MAX_ROUND_SECONDS: f64 = 1800.0;

pub const ASSUMPTIONS: &[&str] = &[
    "Bloons in a group spawn evenly from its start to its end time.",
    "The map splitter sends successive spawns to its entrances in round-robin order, restarting each round.",
    "A tower can target a bloon once the bloon's hitbox circle touches its range circle and the line from the tower to the bloon center misses every line-of-sight blocker, unless the attack shoots through walls.",
    "Projectiles that do not ignore blockers vanish when their center enters a blocker, after hitting bloons along that last step.",
    "Projectiles start at the tower center and aim at the target's current position without leading it.",
    "Excess damage carries into every child of a non-MOAB layer. Children inherit the hit memory of their parent.",
    "A bloon that reaches the map's Leak Point is lost and costs its full red bloon equivalent in lives.",
    "Regrown layers pay no cash. Regrow timers start when a layer appears.",
    "Behaviors that can only help the defense, such as knockback, stuns, abilities and bonus damage, are ignored.",
];

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct ModeRules {
    pub speed: f64,
    pub lives: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Income {
    pub thresholds: Vec<(u16, f64)>,
    #[serde(rename = "final")]
    pub last: f64,
}

impl Income {
    pub fn multiplier(&self, round: u16) -> f64 {
        self.thresholds
            .iter()
            .find(|(limit, _)| round <= *limit)
            .map_or(self.last, |(_, m)| *m)
    }
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Span {
    pub start: f64,
    pub end: f64,
    pub invulnerable: bool,
    pub speed: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct TrackSpec {
    pub segments: Vec<String>,
    pub points: Vec<[f64; 2]>,
    pub leak: f64,
    pub length: f64,
    pub spans: Vec<Span>,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Regrow {
    pub rate: f64,
    /// The next layer. None means the layer heals to full health instead.
    pub to: Option<String>,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct BloonSpec {
    pub name: String,
    pub base: String,
    pub health: f64,
    pub speed: f64,
    pub radius: f64,
    pub props: u32,
    pub camo: bool,
    pub fortified: bool,
    pub moab: bool,
    pub boss: bool,
    pub regrow: Option<Regrow>,
    pub children: Vec<String>,
    pub cash: f64,
    pub leak: f64,
    pub carry: bool,
    pub layer: i32,
    pub danger: f64,
    pub tags: Vec<String>,
    pub slow_immune: bool,
    pub rbe: f64,
    pub total_cash: f64,
    pub total_leak: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone, Default)]
pub struct Filter {
    #[serde(default)]
    pub exclude_tags: Vec<String>,
    #[serde(default)]
    pub skip_props: u32,
    #[serde(default)]
    pub moab: Option<String>,
    #[serde(default)]
    pub target_only: bool,
    #[serde(default)]
    pub skip_frozen: bool,
    #[serde(default)]
    pub glue_level: Option<u32>,
    #[serde(default)]
    pub none: bool,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Emission {
    pub kind: String,
    pub count: u32,
    pub angle: f64,
    #[serde(default)]
    pub offset: f64,
    #[serde(default)]
    pub spread: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Damage {
    pub damage: f64,
    pub immune: u32,
    #[serde(default)]
    pub max_damage: f64,
    #[serde(default = "yes")]
    pub carry: bool,
}

fn yes() -> bool {
    true
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct TagMod {
    pub tags: Vec<String>,
    #[serde(default)]
    pub all: bool,
    pub mult: f64,
    pub add: f64,
    #[serde(default)]
    pub ignore: bool,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Motion {
    pub kind: String,
    #[serde(default)]
    pub speed: f64,
    pub lifespan: f64,
    #[serde(default)]
    pub points: Vec<[f64; 2]>,
    #[serde(default)]
    pub time: f64,
    #[serde(default = "yes")]
    pub expire_on_arrival: bool,
    #[serde(default)]
    pub collide_while_moving: bool,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Spawn {
    pub projectile: ProjSpec,
    pub emission: Emission,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct SlowException {
    pub tag: String,
    pub negate: bool,
    pub prevent: bool,
    pub lifespan: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct SlowSpec {
    #[serde(default)]
    pub exceptions: Vec<SlowException>,
    pub multiplier: f64,
    pub lifespan: f64,
    pub layers: i32,
    #[serde(default)]
    pub glue_level: u32,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct FreezeSpec {
    pub lifespan: f64,
    pub layers: i32,
    pub speed: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct DotSpec {
    pub damage: f64,
    pub interval: f64,
    pub immune: u32,
    pub lifespan: f64,
    pub layers: i32,
    #[serde(default)]
    pub immediate: bool,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct TrackTarget {
    pub turn_rate: f64,
    pub distance: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Retarget {
    pub distance: f64,
    pub bounces: f64,
    pub target: String,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct ExtraPierce {
    pub tags: Vec<String>,
    pub amount: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct FreezeTagTime {
    pub tags: Vec<String>,
    pub multiplier: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct ProjSpec {
    #[serde(default)]
    pub id: String,
    pub pierce: f64,
    #[serde(default)]
    pub max_pierce: f64,
    pub radius: f64,
    pub camo: bool,
    #[serde(default)]
    pub filter: Filter,
    pub damage: Option<Damage>,
    #[serde(default)]
    pub tag_mods: Vec<TagMod>,
    pub motion: Motion,
    #[serde(default)]
    pub on_contact: Vec<Spawn>,
    #[serde(default)]
    pub on_exhaust: Vec<Spawn>,
    #[serde(default)]
    pub on_expire: Vec<Spawn>,
    #[serde(default = "yes")]
    pub collide: bool,
    #[serde(default)]
    pub track: Option<TrackTarget>,
    #[serde(default)]
    pub retarget: Option<Retarget>,
    #[serde(default)]
    pub slow: Option<SlowSpec>,
    #[serde(default)]
    pub freeze: Option<FreezeSpec>,
    #[serde(default)]
    pub dot: Option<DotSpec>,
    #[serde(default)]
    pub clear_hits: Option<f64>,
    #[serde(default)]
    pub refresh_pierce: Option<f64>,
    #[serde(default)]
    pub extra_pierce: Vec<ExtraPierce>,
    #[serde(default)]
    pub freeze_tag_time: Vec<FreezeTagTime>,
    #[serde(default)]
    pub linked_range: bool,
    /// Passes through line-of-sight blockers instead of stopping at them.
    #[serde(default)]
    pub ignore_blockers: bool,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct WeaponSpec {
    pub rate: f64,
    pub emission: Emission,
    pub projectile: ProjSpec,
    #[serde(default)]
    pub rate_min: Option<f64>,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct AttackSpec {
    pub range: f64,
    pub weapons: Vec<WeaponSpec>,
    pub camo: bool,
    #[serde(default)]
    pub filter: Filter,
    pub targets: Vec<String>,
    #[serde(default)]
    pub prio_camo: bool,
    #[serde(default)]
    pub fire_without_target: bool,
    #[serde(default)]
    pub min_range: Option<f64>,
    /// Targets bloons behind line-of-sight blockers.
    #[serde(default)]
    pub through_walls: bool,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct SupportSpec {
    pub kind: String,
    #[serde(default)]
    pub multiplier: f64,
    #[serde(default)]
    pub add: f64,
    #[serde(default)]
    pub immune: u32,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct TowerSpec {
    pub id: String,
    pub family: String,
    pub tier: String,
    pub range: f64,
    pub attacks: Vec<AttackSpec>,
    #[serde(default)]
    pub supports: Vec<SupportSpec>,
    pub camo_detection: bool,
    pub status: String,
    #[serde(default)]
    pub omitted: Vec<String>,
    #[serde(default, rename = "unsafe")]
    pub unsafe_: Vec<String>,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Group {
    pub kind: String,
    pub count: u32,
    pub start: f64,
    pub duration: f64,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Wave {
    pub round: u16,
    pub groups: Vec<Group>,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
pub struct Ladder {
    pub name: String,
    pub steps: Vec<String>,
}

#[derive(Deserialize, Serialize, Debug, Clone)]
#[serde(deny_unknown_fields)]
pub struct Combat {
    pub mode: ModeRules,
    pub income: Income,
    pub tracks: Vec<TrackSpec>,
    pub bloons: HashMap<String, BloonSpec>,
    pub towers: HashMap<String, TowerSpec>,
    pub waves: Vec<Wave>,
    #[serde(default)]
    pub ladders: Vec<Ladder>,
    /// Line-of-sight blocker outlines in scene X/Z.
    #[serde(default)]
    pub blockers: Vec<Vec<[f64; 2]>>,
    #[serde(default)]
    pub allow_lower_bound: bool,
}

/// One tower on the map for a round.
#[derive(Clone, Debug, Deserialize)]
pub struct Placed {
    pub label: String,
    pub spec: String,
    pub x: f64,
    pub z: f64,
}

#[derive(Serialize, Debug, Clone, Default, PartialEq)]
pub struct TowerStats {
    pub label: String,
    pub pops: u64,
    pub damage: f64,
}

#[derive(Serialize, Debug, Clone, Default, PartialEq)]
pub struct RoundOutcome {
    pub round: u16,
    pub cleared: bool,
    pub leaked: u32,
    pub lives_lost: f64,
    pub pops: u64,
    pub pop_cash: f64,
    pub seconds: f64,
    pub first_leak: Option<String>,
    pub towers: Vec<TowerStats>,
}

struct Track {
    xy: Vec<[f64; 2]>,
    cum: Vec<f64>,
    leak: f64,
    spans: Vec<Span>,
}

impl Track {
    fn new(spec: &TrackSpec) -> Self {
        let mut cum = vec![0.0];
        for w in spec.points.windows(2) {
            let d = (w[1][0] - w[0][0]).hypot(w[1][1] - w[0][1]);
            cum.push(cum.last().unwrap() + d);
        }
        Self {
            xy: spec.points.clone(),
            cum,
            leak: spec.leak,
            spans: spec.spans.clone(),
        }
    }

    fn at(&self, d: f64) -> [f64; 2] {
        let d = d.clamp(0.0, *self.cum.last().unwrap());
        let i = match self.cum.binary_search_by(|v| v.partial_cmp(&d).unwrap()) {
            Ok(i) => return self.xy[i],
            Err(i) => i.max(1),
        };
        let (a, b) = (self.cum[i - 1], self.cum[i]);
        let t = if b > a { (d - a) / (b - a) } else { 0.0 };
        let (p, q) = (self.xy[i - 1], self.xy[i]);
        [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t]
    }

    fn span(&self, d: f64) -> Option<&Span> {
        self.spans.iter().find(|s| d >= s.start && d < s.end)
    }
}

#[derive(Clone)]
struct Effect<T> {
    spec: T,
    until: f64,
    layers: i32,
}

#[derive(Clone)]
struct DotState {
    spec: DotSpec,
    owner: usize,
    until: f64,
    next: f64,
    layers: i32,
}

#[derive(Clone)]
struct Bloon {
    kind: usize,
    route: usize,
    dist: f64,
    health: f64,
    alive: bool,
    /// Projectile hits this bloon and its ancestors already received.
    hits: Vec<(u32, u32)>,
    regrow_cap: i32,
    regrow_at: f64,
    paid_down_to: i32,
    slow: Option<Effect<f64>>,
    freeze: Option<Effect<()>>,
    glue_level: u32,
    dots: Vec<DotState>,
    pos: [f64; 2],
}

#[derive(Clone, Copy)]
enum Path {
    None,
    Follow {
        ox: f64,
        oz: f64,
        fx: f64,
        fz: f64,
        along: f64,
    },
    Arrive {
        tx: f64,
        tz: f64,
    },
}

struct Proj<'a> {
    spec: &'a ProjSpec,
    owner: usize,
    id: u32,
    generation: u32,
    x: f64,
    z: f64,
    dx: f64,
    dz: f64,
    speed: f64,
    age: f64,
    lifespan: f64,
    pierce: f64,
    radius: f64,
    camo: bool,
    target: Option<usize>,
    path: Path,
    bounces: f64,
    clear_at: f64,
    refresh_at: f64,
    alive: bool,
}

struct TowerRt<'a> {
    spec: &'a TowerSpec,
    x: f64,
    z: f64,
    range_mult: f64,
    rate_mult: f64,
    camo: bool,
    /// Immunities that remain after a damage-type buff, if any.
    immune_mask: Option<u32>,
    cooldown: Vec<Vec<f64>>,
    stats: TowerStats,
}

/// A line-of-sight blocker outline with its bounding box.
struct Blocker {
    points: Vec<[f64; 2]>,
    min: [f64; 2],
    max: [f64; 2],
}

impl Blocker {
    fn new(points: &[[f64; 2]]) -> Self {
        let mut min = [f64::INFINITY; 2];
        let mut max = [f64::NEG_INFINITY; 2];
        for p in points {
            for k in 0..2 {
                min[k] = min[k].min(p[k]);
                max[k] = max[k].max(p[k]);
            }
        }
        Self {
            points: points.to_vec(),
            min,
            max,
        }
    }

    fn contains(&self, x: f64, z: f64) -> bool {
        if x < self.min[0] || x > self.max[0] || z < self.min[1] || z > self.max[1] {
            return false;
        }
        let mut inside = false;
        let n = self.points.len();
        for i in 0..n {
            let [ax, az] = self.points[i];
            let [bx, bz] = self.points[(i + 1) % n];
            if (az > z) != (bz > z) && x < ax + (z - az) / (bz - az) * (bx - ax) {
                inside = !inside;
            }
        }
        inside
    }

    fn crosses(&self, a: [f64; 2], b: [f64; 2]) -> bool {
        if a[0].max(b[0]) < self.min[0]
            || a[0].min(b[0]) > self.max[0]
            || a[1].max(b[1]) < self.min[1]
            || a[1].min(b[1]) > self.max[1]
        {
            return false;
        }
        if self.contains(a[0], a[1]) || self.contains(b[0], b[1]) {
            return true;
        }
        let cross = |o: [f64; 2], p: [f64; 2], q: [f64; 2]| {
            (p[0] - o[0]) * (q[1] - o[1]) - (p[1] - o[1]) * (q[0] - o[0])
        };
        let n = self.points.len();
        (0..n).any(|i| {
            let c = self.points[i];
            let d = self.points[(i + 1) % n];
            cross(a, b, c) * cross(a, b, d) < 0.0 && cross(c, d, a) * cross(c, d, b) < 0.0
        })
    }
}

pub struct World<'a> {
    combat: &'a Combat,
    blockers: Vec<Blocker>,
    tracks: Vec<Track>,
    kinds: Vec<&'a BloonSpec>,
    index: HashMap<&'a str, usize>,
    children: Vec<Vec<usize>>,
    grow_to: Vec<Option<usize>>,
}

impl<'a> World<'a> {
    pub fn new(combat: &'a Combat) -> Result<Self> {
        ensure!(
            !combat.tracks.is_empty(),
            "combat data needs at least one track"
        );
        let mut names: Vec<&String> = combat.bloons.keys().collect();
        names.sort();
        let kinds: Vec<_> = names.iter().map(|k| &combat.bloons[*k]).collect();
        let index: HashMap<&str, usize> = names
            .iter()
            .enumerate()
            .map(|(i, k)| (k.as_str(), i))
            .collect();
        let mut children = vec![];
        let mut grow_to = vec![];
        for b in &kinds {
            let mut list = vec![];
            for c in &b.children {
                list.push(
                    *index
                        .get(c.as_str())
                        .with_context(|| format!("unknown child {c}"))?,
                );
            }
            children.push(list);
            grow_to.push(match b.regrow.as_ref().and_then(|r| r.to.as_ref()) {
                Some(to) => Some(
                    *index
                        .get(to.as_str())
                        .with_context(|| format!("unknown regrow {to}"))?,
                ),
                None => None,
            });
        }
        for w in &combat.waves {
            for g in &w.groups {
                ensure!(
                    index.contains_key(g.kind.as_str()),
                    "unknown bloon {} in round {}",
                    g.kind,
                    w.round
                );
            }
        }
        ensure!(
            combat
                .blockers
                .iter()
                .all(|b| b.len() >= 3 && b.iter().flatten().all(|v| v.is_finite())),
            "invalid line-of-sight blocker"
        );
        Ok(Self {
            combat,
            blockers: combat.blockers.iter().map(|b| Blocker::new(b)).collect(),
            tracks: combat.tracks.iter().map(Track::new).collect(),
            kinds,
            index,
            children,
            grow_to,
        })
    }

    fn blocked(&self, a: [f64; 2], b: [f64; 2]) -> bool {
        self.blockers.iter().any(|w| w.crosses(a, b))
    }

    pub fn tower(&self, id: &str) -> Result<&'a TowerSpec> {
        self.combat
            .towers
            .get(id)
            .with_context(|| format!("no combat model for {id}"))
    }

    /// Simulate one round from an empty screen with the given towers.
    pub fn run_round(
        &self,
        wave: usize,
        towers: &[Placed],
        stop_on_leak: bool,
    ) -> Result<RoundOutcome> {
        self.play(wave, towers, stop_on_leak, None)
    }

    pub fn trace(&self, wave: usize, towers: &[Placed]) -> Result<serde_json::Value> {
        let mut frames = Vec::new();
        let outcome = self.play(wave, towers, false, Some(&mut frames))?;
        Ok(serde_json::json!({"outcome":outcome,"frames":frames}))
    }

    fn play(
        &self,
        wave: usize,
        towers: &[Placed],
        stop_on_leak: bool,
        mut frames: Option<&mut Vec<serde_json::Value>>,
    ) -> Result<RoundOutcome> {
        let wave = self.combat.waves.get(wave).context("unknown wave")?;
        let mut sim = Sim::new(self, wave.round, towers)?;
        if frames.is_some() {
            sim.pop_positions = Some(vec![]);
        }
        // Schedule spawns. Sources sort by start with ties in source order.
        let mut spawns: Vec<(u64, usize)> = vec![];
        for g in &wave.groups {
            let kind = self.index[g.kind.as_str()];
            for i in 0..g.count {
                let t = if g.count > 1 {
                    g.start + g.duration * f64::from(i) / f64::from(g.count - 1)
                } else {
                    g.start
                };
                spawns.push(((t.max(0.0) * TICKS).round() as u64, kind));
            }
        }
        spawns.sort_by_key(|s| s.0);
        let mut next = 0;
        let mut route = 0;
        let limit = (MAX_ROUND_SECONDS * TICKS) as u64;
        let mut tick = 0u64;
        loop {
            while next < spawns.len() && spawns[next].0 <= tick {
                sim.spawn(spawns[next].1, route % self.tracks.len());
                route += 1;
                next += 1;
            }
            sim.step();
            tick += 1;
            if stop_on_leak && sim.outcome.leaked > 0 {
                break;
            }
            let done = next == spawns.len() && sim.bloons.iter().all(|b| !b.alive);
            if let Some(log) = frames.as_mut() {
                if tick % 3 == 0 || done {
                    let bloons: Vec<_> = sim
                        .bloons
                        .iter()
                        .filter(|b| b.alive)
                        .map(|b| (b.pos[0] as f32, b.pos[1] as f32, b.kind))
                        .collect();
                    let shots: Vec<_> =
                        sim.projs.iter().map(|p| (p.x as f32, p.z as f32)).collect();
                    let stats: Vec<_> = sim.towers.iter().map(|t| &t.stats).collect();
                    log.push(serde_json::json!({"t":tick as f64/TICKS,"spawned":next,
                        "bloons":bloons,"shots":shots,"stats":stats,"hits":sim.pop_positions,
                        "pops":sim.outcome.pops,"cash":sim.outcome.pop_cash,
                        "lost":sim.outcome.lives_lost,"leaks":sim.outcome.leaked}));
                    sim.pop_positions.as_mut().unwrap().clear();
                }
            }
            if done {
                break;
            }
            ensure!(
                tick < limit,
                "round {} did not finish with {}",
                wave.round,
                towers
                    .iter()
                    .map(|t| t.label.as_str())
                    .collect::<Vec<_>>()
                    .join(", ")
            );
        }
        let mut out = sim.outcome;
        out.round = wave.round;
        out.seconds = tick as f64 / TICKS;
        out.cleared = out.leaked == 0 && next == spawns.len();
        out.towers = sim.towers.into_iter().map(|t| t.stats).collect();
        Ok(out)
    }
}

struct Sim<'w, 'a> {
    world: &'w World<'a>,
    time: f64,
    round_cash: f64,
    bloons: Vec<Bloon>,
    projs: Vec<Proj<'a>>,
    towers: Vec<TowerRt<'a>>,
    next_proj: u32,
    rng: u64,
    outcome: RoundOutcome,
    pop_positions: Option<Vec<[f32; 2]>>,
}

fn has_tag(b: &BloonSpec, tag: &str) -> bool {
    b.tags.iter().any(|t| t == tag)
}

impl<'w, 'a> Sim<'w, 'a> {
    fn new(world: &'w World<'a>, round: u16, placed: &[Placed]) -> Result<Self> {
        let mut towers = vec![];
        for p in placed {
            let spec = world.tower(&p.spec)?;
            ensure!(
                spec.status != "unsupported" || world.combat.allow_lower_bound,
                "{} uses unsupported behaviors: {}",
                spec.id,
                spec.unsafe_.join(", ")
            );
            towers.push(TowerRt {
                spec,
                x: p.x,
                z: p.z,
                range_mult: 1.0,
                rate_mult: 1.0,
                camo: false,
                immune_mask: None,
                cooldown: spec
                    .attacks
                    .iter()
                    .map(|a| vec![0.0; a.weapons.len()])
                    .collect(),
                stats: TowerStats {
                    label: p.label.clone(),
                    ..Default::default()
                },
            });
        }
        // Support buffs apply to other towers whose center is inside the range.
        // Unique buffs of the same kind do not stack, so keep the strongest.
        let n = towers.len();
        for i in 0..n {
            for s in &towers[i].spec.supports.clone() {
                for j in 0..n {
                    if i == j {
                        continue;
                    }
                    let d = (towers[i].x - towers[j].x).hypot(towers[i].z - towers[j].z);
                    if d > towers[i].spec.range {
                        continue;
                    }
                    match s.kind.as_str() {
                        "range" => {
                            towers[j].range_mult = towers[j].range_mult.max(1.0 + s.multiplier)
                        }
                        "rate" => towers[j].rate_mult = towers[j].rate_mult.min(s.multiplier),
                        "camo" => towers[j].camo = true,
                        "damage_type" => {
                            towers[j].immune_mask =
                                Some(towers[j].immune_mask.unwrap_or(u32::MAX) & s.immune)
                        }
                        _ => {}
                    }
                }
            }
        }
        Ok(Self {
            world,
            time: 0.0,
            round_cash: world.combat.income.multiplier(round),
            bloons: vec![],
            projs: vec![],
            towers,
            next_proj: 0,
            rng: 0x9E37_79B9_7F4A_7C15 ^ u64::from(round),
            outcome: RoundOutcome::default(),
            pop_positions: None,
        })
    }

    fn random(&mut self) -> f64 {
        // xorshift64*: deterministic spread for random emissions.
        self.rng ^= self.rng >> 12;
        self.rng ^= self.rng << 25;
        self.rng ^= self.rng >> 27;
        (self.rng.wrapping_mul(0x2545_F491_4F6C_DD1D) >> 11) as f64 / (1u64 << 53) as f64
    }

    fn spec(&self, b: &Bloon) -> &'a BloonSpec {
        self.world.kinds[b.kind]
    }

    fn new_bloon(&self, kind: usize, route: usize, dist: f64) -> Bloon {
        let spec = self.world.kinds[kind];
        Bloon {
            kind,
            route,
            dist,
            health: spec.health,
            alive: true,
            hits: vec![],
            regrow_cap: spec.layer,
            regrow_at: self.time + spec.regrow.as_ref().map_or(f64::INFINITY, |r| r.rate),
            paid_down_to: spec.layer + 1,
            slow: None,
            freeze: None,
            glue_level: 0,
            dots: vec![],
            pos: self.world.tracks[route].at(dist),
        }
    }

    fn spawn(&mut self, kind: usize, route: usize) {
        let b = self.new_bloon(kind, route, 0.0);
        self.bloons.push(b);
    }

    fn speed_factor(&self, b: &Bloon) -> f64 {
        if b.freeze.is_some() {
            return 0.0;
        }
        let mut f = 1.0;
        if let Some(s) = &b.slow {
            f *= s.spec;
        }
        f
    }

    fn targetable(&self, b: &Bloon) -> bool {
        b.alive
            && self.world.tracks[b.route]
                .span(b.dist)
                .is_none_or(|s| !s.invulnerable)
    }

    fn props(&self, b: &Bloon) -> u32 {
        self.spec(b).props | if b.freeze.is_some() { FROZEN } else { 0 }
    }

    fn step(&mut self) {
        self.time += DT;
        let world = self.world;
        let speed = world.combat.mode.speed;
        // Bloon movement, effect expiry, regrowth and leaks.
        for i in 0..self.bloons.len() {
            if !self.bloons[i].alive {
                continue;
            }
            let now = self.time;
            {
                let b = &mut self.bloons[i];
                if b.slow.as_ref().is_some_and(|s| s.until <= now) {
                    b.slow = None;
                    b.glue_level = 0;
                }
                if b.freeze.as_ref().is_some_and(|s| s.until <= now) {
                    b.freeze = None;
                }
            }
            let spec = self.spec(&self.bloons[i]);
            let track = &world.tracks[self.bloons[i].route];
            let zone = track.span(self.bloons[i].dist).map_or(1.0, |s| s.speed);
            let step = spec.speed * speed * zone * self.speed_factor(&self.bloons[i]) * DT;
            let b = &mut self.bloons[i];
            b.dist += step;
            b.pos = track.at(b.dist);
            if b.dist >= track.leak {
                b.alive = false;
                self.outcome.leaked += 1;
                self.outcome.lives_lost += spec.total_leak;
                if self.outcome.first_leak.is_none() {
                    self.outcome.first_leak = Some(spec.name.clone());
                }
                continue;
            }
            if b.regrow_at <= now && b.freeze.is_none() {
                if let Some(to) = world.grow_to[b.kind] {
                    let target = world.kinds[to];
                    if target.layer <= b.regrow_cap {
                        b.kind = to;
                        b.health = target.health;
                    }
                } else {
                    // A top regrow layer such as a Regrow Ceramic heals itself.
                    b.health = spec.health;
                }
                b.regrow_at = now
                    + world.kinds[b.kind]
                        .regrow
                        .as_ref()
                        .map_or(f64::INFINITY, |r| r.rate);
            }
        }
        self.tick_dots();
        self.fire();
        self.move_projectiles();
        // Keep scans proportional to active bloons on dense rounds. Preserve
        // target identity and stable ordering across the index change.
        if self.bloons.len() >= 64 && self.bloons.iter().filter(|b| !b.alive).take(64).count() == 64
        {
            let mut next = 0;
            let indices: Vec<_> = self
                .bloons
                .iter()
                .map(|b| {
                    if b.alive {
                        next += 1;
                        Some(next - 1)
                    } else {
                        None
                    }
                })
                .collect();
            for p in &mut self.projs {
                p.target = p.target.and_then(|i| indices[i]);
            }
            self.bloons.retain(|b| b.alive);
        }
    }

    fn tick_dots(&mut self) {
        let now = self.time;
        for i in 0..self.bloons.len() {
            if !self.bloons[i].alive || self.bloons[i].dots.is_empty() {
                continue;
            }
            let mut due = vec![];
            {
                let b = &mut self.bloons[i];
                b.dots.retain(|d| d.until > now);
                for d in &mut b.dots {
                    if d.next <= now {
                        d.next += d.spec.interval;
                        due.push((d.owner, d.spec.damage, d.spec.immune));
                    }
                }
            }
            for (owner, damage, immune) in due {
                if self.bloons[i].alive && self.targetable(&self.bloons[i]) {
                    self.damage(i, damage, immune, true, owner, None);
                }
            }
        }
    }

    fn pick(
        &self,
        t: &TowerRt<'a>,
        attack: &AttackSpec,
        x: f64,
        z: f64,
        range: f64,
    ) -> Option<usize> {
        let camo = attack.camo || t.camo;
        let priority = attack.targets.first().map_or("First", String::as_str);
        let mut best: Option<(usize, f64, bool)> = None;
        for (i, b) in self.bloons.iter().enumerate() {
            if !self.targetable(b) {
                continue;
            }
            let spec = self.spec(b);
            if spec.camo && !camo {
                continue;
            }
            if !self.passes(&attack.filter, b, None, i) {
                continue;
            }
            if (b.pos[0] - x).abs() > range + spec.radius
                || (b.pos[1] - z).abs() > range + spec.radius
            {
                continue;
            }
            let d = (b.pos[0] - x).hypot(b.pos[1] - z);
            // Towers detect a bloon once its hitbox touches the range circle.
            if d > range + spec.radius || attack.min_range.is_some_and(|m| d < m) {
                continue;
            }
            if !attack.through_walls && self.world.blocked([x, z], b.pos) {
                continue;
            }
            let remaining = self.world.tracks[b.route].leak - b.dist;
            let score = match priority {
                "Last" => remaining,
                "Close" => -d,
                "Strong" => spec.danger * 1e6 - remaining,
                _ => -remaining,
            };
            let prio = attack.prio_camo && spec.camo;
            if best.is_none_or(|(_, s, p)| (prio, score) > (p, s)) {
                best = Some((i, score, prio));
            }
        }
        best.map(|b| b.0)
    }

    fn passes(&self, f: &Filter, b: &Bloon, target: Option<usize>, index: usize) -> bool {
        let spec = self.spec(b);
        if f.none {
            return false;
        }
        if f.target_only && target != Some(index) {
            return false;
        }
        match f.moab.as_deref() {
            Some("only") if !spec.moab => return false,
            Some("exclude") if spec.moab => return false,
            _ => {}
        }
        if f.exclude_tags.iter().any(|t| has_tag(spec, t)) {
            return false;
        }
        if f.skip_props & self.props(b) != 0 {
            return false;
        }
        if f.skip_frozen && b.freeze.is_some() {
            return false;
        }
        if let Some(level) = f.glue_level
            && b.glue_level >= level
        {
            return false;
        }
        true
    }

    fn fire(&mut self) {
        for t in 0..self.towers.len() {
            let spec = self.towers[t].spec;
            for (a, attack) in spec.attacks.iter().enumerate() {
                let range = attack.range * self.towers[t].range_mult;
                for (w, weapon) in attack.weapons.iter().enumerate() {
                    self.towers[t].cooldown[a][w] -= DT;
                    if self.towers[t].cooldown[a][w] > 1e-9 {
                        continue;
                    }
                    let (x, z) = (self.towers[t].x, self.towers[t].z);
                    let target = self.pick(&self.towers[t], attack, x, z, range);
                    if target.is_none() && !attack.fire_without_target {
                        self.towers[t].cooldown[a][w] = 0.0;
                        continue;
                    }
                    let mut rate = weapon.rate * self.towers[t].rate_mult;
                    if let Some(m) = weapon.rate_min {
                        rate = rate.max(m);
                    }
                    self.towers[t].cooldown[a][w] += rate;
                    let (tx, tz) = target.map_or((x + 1.0, z), |i| {
                        let p = self.bloons[i].pos;
                        (p[0], p[1])
                    });
                    let camo = attack.camo || self.towers[t].camo;
                    self.emit(
                        t,
                        &weapon.projectile,
                        &weapon.emission,
                        (x, z),
                        (tx, tz),
                        target,
                        camo,
                        range,
                    );
                }
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    fn emit(
        &mut self,
        owner: usize,
        spec: &'a ProjSpec,
        emission: &Emission,
        (x, z): (f64, f64),
        (tx, tz): (f64, f64),
        target: Option<usize>,
        camo: bool,
        range: f64,
    ) {
        let aim = (tz - z).atan2(tx - x);
        let count = emission.count.max(1);
        let mut angles = vec![];
        match emission.kind.as_str() {
            "arc" if count > 1 => {
                let spread = emission.angle.to_radians();
                if (emission.angle - 360.0).abs() < 1e-6 {
                    for i in 0..count {
                        angles.push(aim + spread * f64::from(i) / f64::from(count));
                    }
                } else {
                    for i in 0..count {
                        angles.push(
                            aim - spread / 2.0 + spread * f64::from(i) / f64::from(count - 1),
                        );
                    }
                }
            }
            "random" => {
                for _ in 0..count {
                    let r = self.random() - 0.5;
                    angles.push(aim + r * emission.angle.to_radians());
                }
            }
            _ => angles.extend(std::iter::repeat_n(aim, count as usize)),
        }
        let n = angles.len();
        for (k, angle) in angles.into_iter().enumerate() {
            let (dx, dz) = (angle.cos(), angle.sin());
            let (mut px, mut pz) = (x, z);
            if emission.kind == "parallel" && n > 1 {
                let off = emission.spread * (k as f64 / (n - 1) as f64 - 0.5);
                px += -dz * off;
                pz += dx * off;
            }
            let radius = if spec.linked_range {
                range
            } else {
                spec.radius
            };
            let mut p = Proj {
                spec,
                owner,
                id: self.next_proj,
                generation: 0,
                x: px,
                z: pz,
                dx,
                dz,
                speed: spec.motion.speed,
                age: 0.0,
                lifespan: spec.motion.lifespan,
                pierce: spec.pierce,
                radius,
                // A tower's camo detection lets its projectiles hit camo bloons.
                camo: spec.camo || camo,
                target,
                path: Path::None,
                bounces: spec.retarget.as_ref().map_or(0.0, |r| r.bounces),
                clear_at: spec.clear_hits.unwrap_or(f64::INFINITY),
                refresh_at: spec.refresh_pierce.unwrap_or(f64::INFINITY),
                alive: true,
            };
            self.next_proj += 1;
            match spec.motion.kind.as_str() {
                "path" => {
                    p.path = Path::Follow {
                        ox: px,
                        oz: pz,
                        fx: dx,
                        fz: dz,
                        along: 0.0,
                    };
                }
                "instant" => {
                    if let Some(i) = target {
                        p.x = self.bloons[i].pos[0];
                        p.z = self.bloons[i].pos[1];
                    } else {
                        p.x = tx;
                        p.z = tz;
                    }
                }
                "arrive" => {
                    p.path = Path::Arrive { tx, tz };
                    let d = (tx - px).hypot(tz - pz);
                    if spec.motion.time > 0.0 {
                        p.speed = d / spec.motion.time;
                    }
                }
                _ => {}
            }
            self.projs.push(p);
            if spec.motion.kind == "instant" {
                let last = self.projs.len() - 1;
                self.collide(last, None);
            }
        }
    }

    fn move_projectiles(&mut self) {
        let mut i = 0;
        while i < self.projs.len() {
            if !self.projs[i].alive {
                i += 1;
                continue;
            }
            let (x0, z0) = (self.projs[i].x, self.projs[i].z);
            let mut expired = false;
            {
                let now_age = self.projs[i].age + DT;
                let p = &mut self.projs[i];
                p.age = now_age;
                if p.age >= p.clear_at {
                    p.generation += 1;
                    p.clear_at += p.spec.clear_hits.unwrap_or(f64::INFINITY);
                }
                if p.age >= p.refresh_at {
                    p.pierce = p.spec.pierce;
                    p.refresh_at += p.spec.refresh_pierce.unwrap_or(f64::INFINITY);
                }
            }
            // Homing projectiles turn toward a live target.
            let pspec = self.projs[i].spec;
            if let Some(track) = &pspec.track {
                let tgt = self.projs[i]
                    .target
                    .filter(|&t| t < self.bloons.len() && self.targetable(&self.bloons[t]));
                let tgt = tgt.or_else(|| {
                    self.nearest(
                        self.projs[i].x,
                        self.projs[i].z,
                        track.distance,
                        &self.projs[i],
                    )
                });
                self.projs[i].target = tgt;
                if let Some(t) = tgt {
                    let p = &mut self.projs[i];
                    let want = (self.bloons[t].pos[1] - p.z).atan2(self.bloons[t].pos[0] - p.x);
                    let have = p.dz.atan2(p.dx);
                    let mut delta = want - have;
                    while delta > std::f64::consts::PI {
                        delta -= std::f64::consts::TAU;
                    }
                    while delta < -std::f64::consts::PI {
                        delta += std::f64::consts::TAU;
                    }
                    let max = track.turn_rate.to_radians() * DT;
                    let turn = delta.clamp(-max, max);
                    let angle = have + turn;
                    p.dx = angle.cos();
                    p.dz = angle.sin();
                }
            }
            {
                let p = &mut self.projs[i];
                match p.path {
                    Path::Follow {
                        ox,
                        oz,
                        fx,
                        fz,
                        along,
                    } => {
                        let pts = &p.spec.motion.points;
                        let along = along + p.speed * DT;
                        let mut walked = 0.0;
                        let mut pos = None;
                        for w in pts.windows(2) {
                            let seg = (w[1][0] - w[0][0]).hypot(w[1][1] - w[0][1]);
                            if walked + seg >= along {
                                let t = if seg > 0.0 {
                                    (along - walked) / seg
                                } else {
                                    0.0
                                };
                                pos = Some([
                                    w[0][0] + (w[1][0] - w[0][0]) * t,
                                    w[0][1] + (w[1][1] - w[0][1]) * t,
                                ]);
                                break;
                            }
                            walked += seg;
                        }
                        match pos {
                            Some([lx, ly]) => {
                                // Local +y points at the target, local +x to its right.
                                p.x = ox + fx * ly + fz * lx;
                                p.z = oz + fz * ly - fx * lx;
                                p.path = Path::Follow {
                                    ox,
                                    oz,
                                    fx,
                                    fz,
                                    along,
                                };
                            }
                            None => expired = true,
                        }
                    }
                    Path::Arrive { tx, tz } => {
                        let d = (tx - p.x).hypot(tz - p.z);
                        let step = p.speed * DT;
                        if p.speed <= 0.0 || d <= step {
                            p.x = tx;
                            p.z = tz;
                            if p.spec.motion.expire_on_arrival {
                                expired = true;
                            }
                        } else {
                            p.x += (tx - p.x) / d * step;
                            p.z += (tz - p.z) / d * step;
                        }
                    }
                    Path::None => {
                        if p.spec.motion.kind == "straight" {
                            p.x += p.dx * p.speed * DT;
                            p.z += p.dz * p.speed * DT;
                        }
                    }
                }
                if p.age >= p.lifespan {
                    expired = true;
                }
            }
            // Projectiles that cannot pass blockers stop at walls and trees.
            let p = &self.projs[i];
            if !p.spec.ignore_blockers
                && matches!(p.path, Path::None | Path::Follow { .. })
                && p.spec.motion.kind != "static"
                && self.world.blockers.iter().any(|b| b.contains(p.x, p.z))
            {
                self.collide(i, Some((x0, z0)));
                self.projs[i].alive = false;
                i += 1;
                continue;
            }
            let arriving = matches!(self.projs[i].path, Path::Arrive { .. });
            if !arriving || self.projs[i].spec.motion.collide_while_moving || expired {
                self.collide(i, Some((x0, z0)));
            }
            if expired && self.projs[i].alive {
                self.destroy(i, true);
            }
            i += 1;
        }
        self.projs.retain(|p| p.alive);
    }

    fn nearest(&self, x: f64, z: f64, max: f64, p: &Proj<'a>) -> Option<usize> {
        let mut best: Option<(usize, f64)> = None;
        for (i, b) in self.bloons.iter().enumerate() {
            if !self.targetable(b) || (self.spec(b).camo && !p.camo) {
                continue;
            }
            if !self.passes(&p.spec.filter, b, None, i) {
                continue;
            }
            if b.hits.contains(&(p.id, p.generation)) {
                continue;
            }
            let d = (b.pos[0] - x).hypot(b.pos[1] - z);
            if d <= max && best.is_none_or(|(_, e)| d < e) {
                best = Some((i, d));
            }
        }
        best.map(|b| b.0)
    }

    /// Check collisions along the projectile's movement this tick.
    fn collide(&mut self, i: usize, from: Option<(f64, f64)>) {
        let spec = self.projs[i].spec;
        if !spec.collide || spec.filter.none {
            return;
        }
        let (x1, z1) = (self.projs[i].x, self.projs[i].z);
        let (x0, z0) = from.unwrap_or((x1, z1));
        let n = self.bloons.len();
        for j in 0..n {
            if !self.projs[i].alive || self.projs[i].pierce <= 0.0 {
                break;
            }
            let b = &self.bloons[j];
            if !self.targetable(b) {
                continue;
            }
            let bspec = self.spec(b);
            if bspec.camo && !self.projs[i].camo {
                continue;
            }
            let reach = self.projs[i].radius + bspec.radius;
            // Distance from the bloon to the swept segment of the projectile.
            let (vx, vz) = (x1 - x0, z1 - z0);
            let len2 = vx * vx + vz * vz;
            let t = if len2 > 0.0 {
                (((b.pos[0] - x0) * vx + (b.pos[1] - z0) * vz) / len2).clamp(0.0, 1.0)
            } else {
                0.0
            };
            let (cx, cz) = (x0 + vx * t, z0 + vz * t);
            if (b.pos[0] - cx).abs() > reach
                || (b.pos[1] - cz).abs() > reach
                || (b.pos[0] - cx).hypot(b.pos[1] - cz) > reach
            {
                continue;
            }
            let key = (self.projs[i].id, self.projs[i].generation);
            if b.hits.contains(&key) {
                continue;
            }
            if !self.passes(&spec.filter, b, self.projs[i].target, j) {
                continue;
            }
            self.hit(i, j);
        }
    }

    fn hit(&mut self, i: usize, j: usize) {
        let spec = self.projs[i].spec;
        let key = (self.projs[i].id, self.projs[i].generation);
        self.bloons[j].hits.push(key);
        let bspec = self.spec(&self.bloons[j]);
        let mut cost = 1.0;
        for e in &spec.extra_pierce {
            if e.tags.iter().any(|t| has_tag(bspec, t)) {
                cost += e.amount;
            }
        }
        self.projs[i].pierce -= cost;
        let owner = self.projs[i].owner;
        let (bx, bz) = (self.bloons[j].pos[0], self.bloons[j].pos[1]);
        // Slows and DOT attach before damage so they cascade to children.
        if let Some(s) = &spec.slow
            && !bspec.slow_immune
            && !s
                .exceptions
                .iter()
                .any(|e| e.prevent && (has_tag(bspec, &e.tag) != e.negate))
        {
            let duration = s
                .exceptions
                .iter()
                .find(|e| e.lifespan > 0.0 && (has_tag(bspec, &e.tag) != e.negate))
                .map_or(s.lifespan, |e| e.lifespan);
            let b = &mut self.bloons[j];
            b.slow = Some(Effect {
                spec: s.multiplier,
                until: self.time + duration,
                layers: s.layers,
            });
            b.glue_level = b.glue_level.max(s.glue_level.max(1));
        }
        if let Some(d) = &spec.dot {
            let next = self.time + if d.immediate { 0.0 } else { d.interval };
            self.bloons[j].dots.push(DotState {
                spec: d.clone(),
                owner,
                until: self.time + d.lifespan,
                next,
                layers: d.layers,
            });
        }
        let mut survivors = vec![j];
        if let Some(d) = &spec.damage {
            let mut amount = d.damage;
            for m in &spec.tag_mods {
                let matched = if m.all {
                    m.tags.iter().all(|t| has_tag(bspec, t))
                } else {
                    m.tags.iter().any(|t| has_tag(bspec, t))
                };
                if matched != m.ignore {
                    amount = amount * m.mult + m.add;
                }
            }
            survivors = self.damage(j, amount, d.immune, d.carry, owner, Some(key));
        }
        if let Some(f) = &spec.freeze {
            let mut time = f.lifespan;
            for m in &spec.freeze_tag_time {
                if m.tags.iter().any(|t| has_tag(bspec, t)) {
                    time *= m.multiplier;
                }
            }
            // Bloons the damage cannot affect cannot be frozen either; White
            // bloons are freeze-immune when there is no damage model to say otherwise.
            let blocked = spec.damage.as_ref().map_or(WHITE, |d| d.immune)
                & self.towers[owner].immune_mask.unwrap_or(u32::MAX);
            for k in survivors {
                let props = self.props(&self.bloons[k]);
                let b = &mut self.bloons[k];
                if b.alive && !self.world.kinds[b.kind].moab && props & blocked == 0 {
                    b.freeze = Some(Effect {
                        spec: (),
                        until: self.time + time,
                        layers: f.layers,
                    });
                }
            }
        }
        let camo = self.projs[i].camo;
        let range = self.projs[i].radius;
        let (dx, dz) = (self.projs[i].dx, self.projs[i].dz);
        for s in &spec.on_contact {
            self.emit(
                owner,
                &s.projectile,
                &s.emission,
                (bx, bz),
                (bx + dx, bz + dz),
                None,
                camo,
                range,
            );
        }
        if let Some(r) = &spec.retarget
            && self.projs[i].pierce > 0.0
            && self.projs[i].bounces > 0.0
        {
            let p = &self.projs[i];
            if let Some(t) = self.nearest(bx, bz, r.distance, p) {
                let (tx, tz) = (self.bloons[t].pos[0], self.bloons[t].pos[1]);
                let d = (tx - bx).hypot(tz - bz).max(1e-6);
                let p = &mut self.projs[i];
                p.x = bx;
                p.z = bz;
                p.dx = (tx - bx) / d;
                p.dz = (tz - bz) / d;
                p.target = Some(t);
                p.bounces -= 1.0;
                p.path = Path::None;
                p.age = 0.0;
            }
        }
        if self.projs[i].pierce <= 0.0 {
            self.destroy(i, false);
        }
    }

    fn destroy(&mut self, i: usize, expired: bool) {
        if !self.projs[i].alive {
            return;
        }
        self.projs[i].alive = false;
        let spec = self.projs[i].spec;
        let (x, z, dx, dz) = (
            self.projs[i].x,
            self.projs[i].z,
            self.projs[i].dx,
            self.projs[i].dz,
        );
        let owner = self.projs[i].owner;
        let camo = self.projs[i].camo;
        let range = self.projs[i].radius;
        let mut spawns: Vec<&'a Spawn> = spec.on_exhaust.iter().collect();
        if expired {
            spawns.extend(spec.on_expire.iter());
        }
        for s in spawns {
            self.emit(
                owner,
                &s.projectile,
                &s.emission,
                (x, z),
                (x + dx, z + dz),
                None,
                camo,
                range,
            );
        }
    }

    /// Apply damage to a bloon and return the indices of the remaining bloons.
    fn damage(
        &mut self,
        j: usize,
        amount: f64,
        immune: u32,
        carry: bool,
        owner: usize,
        hit: Option<(u32, u32)>,
    ) -> Vec<usize> {
        let immune = immune & self.towers[owner].immune_mask.unwrap_or(u32::MAX);
        if immune & self.props(&self.bloons[j]) != 0 || amount <= 0.0 {
            return vec![j];
        }
        let applied = amount.min(self.bloons[j].health.max(0.0));
        self.towers[owner].stats.damage += applied;
        self.bloons[j].health -= amount;
        if self.bloons[j].health > 1e-9 {
            return vec![j];
        }
        let overflow = -self.bloons[j].health;
        self.pop(j, owner);
        let spec = self.world.kinds[self.bloons[j].kind];
        let parent = self.bloons[j].clone();
        let kids = self.world.children[parent.kind].clone();
        let n = kids.len();
        let mut out = vec![];
        for (k, kind) in kids.into_iter().enumerate() {
            // Spread children slightly along the path around their parent.
            let gap = if spec.moab { spec.radius * 0.5 } else { 2.0 };
            let offset = (k as f64 - (n as f64 - 1.0) / 2.0) * gap;
            let mut child = self.new_bloon(kind, parent.route, (parent.dist + offset).max(0.0));
            child.hits = parent.hits.clone();
            if let Some(h) = hit
                && !child.hits.contains(&h)
            {
                child.hits.push(h);
            }
            child.regrow_cap = if self.world.kinds[kind].regrow.is_some() {
                parent.regrow_cap
            } else {
                child.regrow_cap
            };
            child.paid_down_to = parent.paid_down_to.min(spec.layer);
            if let Some(s) = &parent.slow
                && s.layers > 1
            {
                child.slow = Some(Effect {
                    spec: s.spec,
                    until: s.until,
                    layers: s.layers - 1,
                });
                child.glue_level = parent.glue_level;
            }
            if let Some(f) = &parent.freeze
                && f.layers > 1
            {
                child.freeze = Some(Effect {
                    spec: (),
                    until: f.until,
                    layers: f.layers - 1,
                });
            }
            child.dots = parent
                .dots
                .iter()
                .filter(|d| d.layers > 1)
                .map(|d| DotState {
                    layers: d.layers - 1,
                    ..d.clone()
                })
                .collect();
            self.bloons.push(child);
            let c = self.bloons.len() - 1;
            if carry && spec.carry && overflow > 1e-9 {
                out.extend(self.damage(c, overflow, immune, carry, owner, hit));
            } else {
                out.push(c);
            }
        }
        out
    }

    fn pop(&mut self, j: usize, owner: usize) {
        let b = &mut self.bloons[j];
        b.alive = false;
        let spec = self.world.kinds[b.kind];
        if let Some(points) = &mut self.pop_positions {
            points.push(b.pos.map(|x| x as f32));
        }
        self.outcome.pops += 1;
        self.towers[owner].stats.pops += 1;
        if spec.layer < b.paid_down_to {
            self.outcome.pop_cash += spec.cash * self.round_cash;
        }
    }
}

/// Display names for every bloon type in the combat data.
pub fn bloon_names(c: &Combat) -> HashMap<String, String> {
    c.bloons
        .iter()
        .map(|(k, b)| (k.clone(), b.name.clone()))
        .collect()
}
