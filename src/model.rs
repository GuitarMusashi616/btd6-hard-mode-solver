use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use std::collections::HashMap;

pub type Mask = u64;

#[derive(Deserialize)]
struct Tower {
    name: String,
    radius: f64,
    clearance: Option<f64>,
    area_types: Vec<u8>,
}

#[derive(Deserialize, Serialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Site {
    pub x: f64,
    pub z: f64,
    pub clearance: f64,
    pub area_type: u8,
}

pub fn valid_tier(tier: &str) -> bool {
    tier.len() == 3
        && tier.bytes().all(|v| (b'0'..=b'5').contains(&v))
        && tier.contains('0')
        && tier.bytes().filter(|&v| v > b'2').count() <= 1
}

// Both strings have already passed valid_tier.
fn one_step(from: &str, to: &str) -> bool {
    let mut changed = false;
    for (a, b) in from.bytes().zip(to.bytes()) {
        if a != b {
            if changed || b != a + 1 {
                return false;
            }
            changed = true;
        }
    }
    changed
}

#[derive(Deserialize, Serialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Footprint {
    pub x: f64,
    pub z: f64,
    pub radius: f64,
}

impl Footprint {
    fn overlaps(&self, other: &Self) -> bool {
        (self.x - other.x).hypot(self.z - other.z) < self.radius + other.radius
    }
}

#[derive(Deserialize, Serialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Purchase {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub footprint: Option<Footprint>,
    pub tier: String,
    pub id: String,
    pub family: String,
    pub site: String,
    pub cost: u32,
    #[serde(default)]
    pub parent: Option<String>,
    #[serde(default)]
    pub farm_income: u32,
    /// In-game name of the upgrade this purchase buys.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub upgrade: Option<String>,
}

#[derive(Deserialize, Serialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Round {
    pub round: u16,
    pub income: u32,
    pub any_of: Vec<Vec<String>>,
}

#[derive(Deserialize, Serialize, Debug)]
#[serde(deny_unknown_fields)]
pub struct Problem {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub source: Option<serde_json::Value>,
    #[serde(default, skip_serializing_if = "HashMap::is_empty")]
    pub sites: HashMap<String, Site>,
    pub name: String,
    pub starting_cash: u32,
    pub purchases: Vec<Purchase>,
    pub rounds: Vec<Round>,
    /// Combat models, tracks and ladders. Consumed before compilation.
    #[serde(default, skip_serializing)]
    pub combat: Option<crate::sim::Combat>,
    /// Map drawing data passed through to the report.
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub map: Option<serde_json::Value>,
}

pub struct Model {
    pub problem: Problem,
    pub requirements: Vec<Vec<Mask>>,
    pub farms: Mask,
    pub farm_sets: Vec<Mask>,
    pub conflicts: Vec<Mask>,
    pub ancestors: Vec<Mask>,
    families: Vec<Mask>,
    pub instructions: Vec<String>,
    ids: HashMap<String, usize>,
}

pub fn bits(mut mask: Mask) -> impl Iterator<Item = usize> {
    std::iter::from_fn(move || {
        if mask == 0 {
            return None;
        }
        let i = mask.trailing_zeros() as usize;
        mask &= mask - 1;
        Some(i)
    })
}

/// Percent of the map frame from the left and top edges, if the scenario has one.
pub fn screen(map: Option<&serde_json::Value>, x: f64, z: f64) -> Option<(i64, i64)> {
    let frame = map?.get("frame")?;
    let get = |k: &str| frame.get(k).and_then(serde_json::Value::as_f64);
    let (left, right, top, bottom) = (get("left")?, get("right")?, get("top")?, get("bottom")?);
    if !(right > left && top > bottom) {
        return None;
    }
    let across = ((x - left) / (right - left) * 100.0)
        .round()
        .clamp(0.0, 100.0);
    let down = ((top - z) / (top - bottom) * 100.0)
        .round()
        .clamp(0.0, 100.0);
    Some((across as i64, down as i64))
}

impl Model {
    pub fn compile(problem: Problem) -> Result<Self> {
        let buys = &problem.purchases;
        ensure!((1..=64).contains(&buys.len()), "expected 1–64 purchases");
        ensure!(
            (1..=256).contains(&problem.rounds.len()),
            "expected 1–256 rounds"
        );
        let towers: HashMap<String, Tower> =
            serde_json::from_str(include_str!("../tools/towers.json"))?;
        let mut instructions = Vec::new();
        let mapped = problem.source.is_some();
        ensure!(
            mapped == !problem.sites.is_empty(),
            "mapped scenarios need compiled site checks"
        );
        let mode = problem
            .source
            .as_ref()
            .and_then(|s| s["profile"]["id"].as_str());
        if mode == Some("hard") {
            ensure!(
                problem.starting_cash == 650,
                "expected $650 for Standard Hard"
            );
        }
        let mut ids = HashMap::new();
        let mut families = Vec::new();
        let mut ancestors = vec![0; buys.len()];
        let mut conflicts = vec![0; buys.len()];
        let mut farms: Mask = 0;
        for (i, p) in buys.iter().enumerate() {
            ensure!(
                !p.id.trim().is_empty()
                    && !p.family.trim().is_empty()
                    && !p.site.trim().is_empty()
                    && p.cost > 0,
                "invalid purchase at index {i}"
            );
            let tower = towers
                .get(&p.family)
                .with_context(|| format!("unknown tower {}", p.family))?;
            ensure!(
                valid_tier(&p.tier),
                "illegal crosspath {} for {}",
                p.tier,
                p.id
            );
            ensure!(
                p.parent.is_some() == (p.tier != "000"),
                "only a 0-0-0 tower can be placed at {}",
                p.id
            );
            ensure!(
                (p.family == "BananaFarm") == (p.farm_income > 0),
                "expected fixed income only for Banana Farm at {}",
                p.id
            );
            ensure!(
                p.farm_income == 0 || !matches!(mode, Some("chimps" | "deflation")),
                "farm income unavailable in this mode"
            );
            ensure!(
                p.footprint.is_some() == mapped,
                "coordinates require compiled map checks for {}",
                p.id
            );
            let tier = p
                .tier
                .chars()
                .map(|v| v.to_string())
                .collect::<Vec<_>>()
                .join("-");
            let mut instruction = match (&p.parent, &p.upgrade) {
                (None, _) => format!("Place {} at {}", tower.name, p.site),
                (Some(_), Some(name)) => {
                    format!("Upgrade {} at {} to {} {}", tower.name, p.site, tier, name)
                }
                (Some(_), None) => format!("Upgrade {} at {} to {}", tower.name, p.site, tier),
            };
            if let Some(point) = &p.footprint {
                let site = problem
                    .sites
                    .get(&p.site)
                    .with_context(|| format!("missing map check for {}", p.site))?;
                ensure!(
                    point.x.is_finite()
                        && point.z.is_finite()
                        && (point.x, point.z) == (site.x, site.z)
                        && point.radius == tower.clearance.unwrap_or(tower.radius)
                        && site.clearance.is_finite()
                        && site.clearance >= point.radius
                        && tower.area_types.contains(&site.area_type),
                    "invalid or stale map placement for {}. Recompile the worksheet",
                    p.id
                );
                if let Some((across, down)) = screen(problem.map.as_ref(), point.x, point.z) {
                    instruction.push_str(&format!(": {across}% across, {down}% down"));
                }
                instruction.push_str(&format!(" (X {}, Z {})", point.x, point.z));
            }
            instructions.push(format!("{instruction} · ${}", p.cost));
            if let Some(parent) = &p.parent {
                let j: usize = *ids
                    .get(parent)
                    .with_context(|| format!("parent {parent} must be listed before {}", p.id))?;
                let base = &buys[j];
                ensure!(
                    base.site == p.site && base.family == p.family && one_step(&base.tier, &p.tier),
                    "incompatible parent for {}",
                    p.id
                );
                if let (Some(point), Some(root)) = (&p.footprint, &base.footprint) {
                    ensure!(
                        (point.x, point.z, point.radius) == (root.x, root.z, root.radius),
                        "fixed-footprint upgrades must retain center and radius for {}",
                        p.id
                    );
                }
                ancestors[i] = ancestors[j] | (1 << j);
            }
            ensure!(
                ids.insert(p.id.clone(), i).is_none(),
                "duplicate purchase {}",
                p.id
            );
            // A site holds one upgrade chain. Sibling branches exclude one another.
            for (j, prior) in buys[..i].iter().enumerate() {
                let overlap = p
                    .footprint
                    .as_ref()
                    .zip(prior.footprint.as_ref())
                    .is_some_and(|(a, b)| a.overlaps(b));
                // Crosspath upgrades on the same Tier 5 keep its unique slot.
                let same_fifth = prior.family == p.family
                    && p.tier
                        .find('5')
                        .is_some_and(|path| prior.tier.find('5') == Some(path));
                if (prior.site == p.site || overlap || same_fifth) && ancestors[i] & (1 << j) == 0 {
                    conflicts[i] |= 1 << j;
                    conflicts[j] |= 1 << i;
                }
            }
            if p.farm_income > 0 {
                farms |= 1 << i;
            }
            let family = buys[..=i]
                .iter()
                .position(|other| other.family == p.family)
                .unwrap();
            families.push(1u64 << family);
        }
        ensure!(
            farms.count_ones() <= 8,
            "at most 8 farm purchases per scenario"
        );
        let mut model = Self {
            problem,
            requirements: vec![],
            farms,
            farm_sets: vec![0],
            conflicts,
            ancestors,
            families,
            instructions,
            ids,
        };
        for i in bits(farms) {
            for j in 0..model.farm_sets.len() {
                let set = model.farm_sets[j] | 1 << i;
                if model.valid(set) {
                    model.farm_sets.push(set);
                }
            }
        }
        for (r, round) in model.problem.rounds.iter().enumerate() {
            ensure!(
                usize::from(round.round) == usize::from(model.problem.rounds[0].round) + r,
                "rounds must be consecutive"
            );
            ensure!(
                !round.any_of.is_empty(),
                "missing defense measurements for round {}",
                round.round
            );
            let mut targets = vec![];
            for alternative in &round.any_of {
                let mut mask = model.mask(alternative)?;
                for i in bits(mask) {
                    mask |= model.ancestors[i];
                }
                ensure!(
                    mask & farms == 0 && model.valid(mask),
                    "invalid defense combination on round {}",
                    round.round
                );
                targets.push(mask);
            }
            targets.sort_unstable();
            targets.dedup();
            model.requirements.push(targets);
        }
        Ok(model)
    }

    pub fn mask(&self, actions: &[String]) -> Result<Mask> {
        let mut mask = 0;
        for id in actions {
            let i = *self
                .ids
                .get(id)
                .with_context(|| format!("unknown purchase {id}"))?;
            ensure!(mask & (1 << i) == 0, "duplicate action {id}");
            mask |= 1 << i;
        }
        Ok(mask)
    }

    pub fn valid(&self, owned: Mask) -> bool {
        bits(owned).all(|i| self.conflicts[i] & owned == 0 && self.ancestors[i] & !owned == 0)
    }

    pub fn cost(&self, mask: Mask) -> u64 {
        bits(mask)
            .map(|i| u64::from(self.problem.purchases[i].cost))
            .sum()
    }

    pub fn yield_per_round(&self, owned: Mask) -> u64 {
        bits(owned & self.farms)
            .map(|i| u64::from(self.problem.purchases[i].farm_income))
            .sum()
    }

    pub fn family_key(&self, owned: Mask) -> Mask {
        bits(owned & !self.farms).fold(0, |k, i| k | self.families[i])
    }

    pub fn names(&self, mask: Mask) -> Vec<String> {
        bits(mask)
            .map(|i| self.problem.purchases[i].id.clone())
            .collect()
    }
}
