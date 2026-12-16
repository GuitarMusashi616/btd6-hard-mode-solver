//! Connect the combat simulator to the economic planner.
//!
//! Requirements: for each round and each candidate build order (ladder), find
//! the shortest prefix that clears the round with no leaks. Those prefixes
//! become the round's `any_of` alternatives for the purchase search.
//!
//! Verification: replay every finished strategy round by round with the towers
//! it owns at that point, tracking lives, leaks, pops and pop cash.

use crate::model::{Mask, Model, Problem, bits};
use crate::sim::{ASSUMPTIONS, Combat, Placed, RoundOutcome, World};
use anyhow::{Context, Result, bail, ensure};
use rayon::prelude::*;
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::HashMap;

pub struct Prepared {
    pub combat: Combat,
    pub summary: Value,
}

/// Map owned purchases to the towers standing on the map.
fn placed(problem: &Problem, owned: &[&str]) -> Result<Vec<Placed>> {
    let by_id: HashMap<&str, usize> = problem
        .purchases
        .iter()
        .enumerate()
        .map(|(i, p)| (p.id.as_str(), i))
        .collect();
    // The deepest owned purchase on each site is the current tower state.
    let mut best: HashMap<&str, usize> = HashMap::new();
    for id in owned {
        let i = *by_id
            .get(id)
            .with_context(|| format!("unknown purchase {id}"))?;
        let p = &problem.purchases[i];
        let depth: u32 = p.tier.bytes().map(|b| u32::from(b - b'0')).sum();
        let keep = best.get(p.site.as_str()).is_none_or(|&j| {
            let q = &problem.purchases[j];
            q.tier.bytes().map(|b| u32::from(b - b'0')).sum::<u32>() < depth
        });
        if keep {
            best.insert(p.site.as_str(), i);
        }
    }
    let mut out = vec![];
    let mut sites: Vec<_> = best.into_iter().collect();
    sites.sort();
    for (site, i) in sites {
        let p = &problem.purchases[i];
        if p.family == "BananaFarm" {
            continue;
        }
        let at = problem
            .sites
            .get(site)
            .with_context(|| format!("combat needs a compiled position for {site}"))?;
        out.push(Placed {
            label: p.id.clone(),
            spec: if p.tier == "000" {
                p.family.clone()
            } else {
                format!("{}-{}", p.family, p.tier)
            },
            x: at.x,
            z: at.z,
        });
    }
    Ok(out)
}

#[derive(Serialize)]
struct Requirement {
    round: u16,
    ladder: String,
    steps: usize,
    seconds: f64,
}

/// Replace hypothetical deadlines with simulated ones and truncate at the
/// first round that no ladder clears.
pub fn prepare(problem: &mut Problem, combat: Combat) -> Result<Prepared> {
    ensure!(
        !problem.sites.is_empty(),
        "combat simulation needs a mapped scenario"
    );
    ensure!(
        !combat.ladders.is_empty(),
        "combat simulation needs at least one ladder"
    );
    let world = World::new(&combat)?;
    let rounds: HashMap<u16, usize> = combat
        .waves
        .iter()
        .enumerate()
        .map(|(i, w)| (w.round, i))
        .collect();
    let ids: HashMap<&str, &crate::model::Purchase> = problem
        .purchases
        .iter()
        .map(|p| (p.id.as_str(), p))
        .collect();
    for ladder in &combat.ladders {
        let mut seen: Vec<&str> = vec![];
        for step in &ladder.steps {
            let p = ids
                .get(step.as_str())
                .with_context(|| format!("ladder {} names unknown purchase {step}", ladder.name))?;
            if let Some(parent) = &p.parent {
                ensure!(
                    seen.contains(&parent.as_str()),
                    "ladder {} buys {step} before its parent {parent}",
                    ladder.name
                );
            }
            ensure!(p.family != "BananaFarm", "ladders hold defenses only");
            let spec = if p.tier == "000" {
                p.family.clone()
            } else {
                format!("{}-{}", p.family, p.tier)
            };
            let model = world.tower(&spec)?;
            ensure!(
                model.status == "exact" || model.status == "lower_bound",
                "{spec} has unsupported combat behaviors ({}) and cannot be simulated",
                model.unsafe_.join(", ")
            );
            seen.push(step);
        }
    }
    let tasks: Vec<(usize, usize)> = (0..problem.rounds.len())
        .flat_map(|r| (0..combat.ladders.len()).map(move |l| (r, l)))
        .collect();
    let found: Vec<Result<Option<(usize, RoundOutcome)>>> = tasks
        .par_iter()
        .map(|&(r, l)| {
            let wave = *rounds
                .get(&problem.rounds[r].round)
                .with_context(|| format!("no spawn data for round {}", problem.rounds[r].round))?;
            let steps = &combat.ladders[l].steps;
            for k in 1..=steps.len() {
                let owned: Vec<&str> = steps[..k].iter().map(String::as_str).collect();
                let outcome = world.run_round(wave, &placed(problem, &owned)?, true)?;
                if outcome.cleared {
                    return Ok(Some((k, outcome)));
                }
            }
            Ok(None)
        })
        .collect();
    let mut requirements = vec![];
    let mut limit = None;
    let mut keep = problem.rounds.len();
    for r in 0..problem.rounds.len() {
        let mut options: Vec<Vec<String>> = vec![];
        for l in 0..combat.ladders.len() {
            let result = &found[r * combat.ladders.len() + l];
            match result {
                Ok(Some((k, outcome))) => {
                    options.push(combat.ladders[l].steps[..*k].to_vec());
                    requirements.push(Requirement {
                        round: problem.rounds[r].round,
                        ladder: combat.ladders[l].name.clone(),
                        steps: *k,
                        seconds: outcome.seconds,
                    });
                }
                Ok(None) => {}
                Err(e) => bail!("simulating round {}: {e:#}", problem.rounds[r].round),
            }
        }
        if options.is_empty() {
            // Report how the strongest version of each ladder fails.
            let wave = rounds[&problem.rounds[r].round];
            let mut attempts = vec![];
            for ladder in &combat.ladders {
                let owned: Vec<&str> = ladder.steps.iter().map(String::as_str).collect();
                let o = world.run_round(wave, &placed(problem, &owned)?, false)?;
                attempts.push(json!({"ladder":ladder.name,"leaked":o.leaked,
                    "lives_lost":o.lives_lost,"first_leak":o.first_leak}));
            }
            limit = Some(json!({"round":problem.rounds[r].round,"attempts":attempts}));
            keep = r;
            break;
        }
        options.sort();
        options.dedup();
        problem.rounds[r].any_of = options;
    }
    ensure!(
        keep > 0,
        "no ladder clears the first round {}. See the combat limit for details",
        problem.rounds[0].round
    );
    problem.rounds.truncate(keep);
    let summary = json!({
        "engine": "tick simulation at 60 ticks per second",
        "assumptions": ASSUMPTIONS,
        "ladders": combat.ladders.iter().map(|l| json!({"name":l.name,"steps":l.steps})).collect::<Vec<_>>(),
        "requirements": requirements,
        "limit": limit,
        "lives": combat.mode.lives,
        "speed": combat.mode.speed,
        "tower_status": problem.purchases.iter().filter(|p| p.family != "BananaFarm").map(|p| {
            let spec = if p.tier == "000" { p.family.clone() } else { format!("{}-{}", p.family, p.tier) };
            let t = &combat.towers[&spec];
            (p.id.clone(), json!({"status":t.status,"omitted":t.omitted,"range":t.range,
                "camo":t.camo_detection}))
        }).collect::<HashMap<_,_>>(),
    });
    Ok(Prepared { combat, summary })
}

/// Replay a purchase timeline through the simulator.
pub fn verify(m: &Model, combat: &Combat, steps: &[Mask]) -> Result<Value> {
    let world = World::new(combat)?;
    let waves: HashMap<u16, usize> = combat
        .waves
        .iter()
        .enumerate()
        .map(|(i, w)| (w.round, i))
        .collect();
    let mut owned: Mask = 0;
    let mut lives = combat.mode.lives;
    let mut rows = vec![];
    let mut leaks = 0;
    for (r, &buy) in steps.iter().enumerate() {
        owned |= buy;
        let round = m.problem.rounds[r].round;
        let ids: Vec<&str> = bits(owned)
            .map(|i| m.problem.purchases[i].id.as_str())
            .collect();
        let towers = placed(&m.problem, &ids)?;
        let o = world.run_round(waves[&round], &towers, false)?;
        lives -= o.lives_lost;
        leaks += o.leaked;
        rows.push(json!({"round":round,"cleared":o.cleared,"leaked":o.leaked,
            "lives_lost":o.lives_lost,"lives":lives.max(0.0),"pops":o.pops,
            "pop_cash":(o.pop_cash*100.0).round()/100.0,"seconds":o.seconds,
            "first_leak":o.first_leak,"towers":o.towers}));
        if lives <= 0.0 {
            break;
        }
    }
    Ok(json!({"survived": lives > 0.0 && rows.len() == steps.len(),
        "no_leaks": leaks == 0, "lives": lives.max(0.0), "rounds": rows}))
}
