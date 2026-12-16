use crate::model::{Mask, Model, bits};
use anyhow::{Result, ensure};
use rayon::prelude::*;
use serde::Serialize;
use std::{cmp::Reverse, collections::HashSet};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Plan {
    pub cash: u64,
    pub owned: Mask,
    pub steps: Vec<Mask>,
}

#[derive(Clone, Copy, Debug)]
struct Candidate {
    owned: Mask,
    cash: u64,
    source: usize,
    min_defense: u64,
}

#[derive(Default, Serialize)]
pub struct Stats {
    pub combinations: u64,
    pub pruned_by_width: usize,
    pub blocked_future: usize,
    pub completed_rounds: usize,
    pub greedy_completed_rounds: usize,
    pub repair_attempts: usize,
    pub improvements: usize,
}

#[derive(Clone, Copy)]
enum Policy {
    Greedy,
    Beam(usize),
    Exact,
}

const MAX_BATCH: usize = 2_000_000;

fn expand(
    m: &Model,
    r: usize,
    parent: &Plan,
    source: usize,
    choices: &[Mask],
    out: &mut Vec<Candidate>,
) {
    let income = u64::from(m.problem.rounds[r].income);
    for target in choices {
        // All prices are fixed and defenses yield no cash. Buying a defense
        // before its first deadline cannot improve a feasible schedule here.
        let defense = (parent.owned & !m.farms) | target;
        for &farms in &m.farm_sets {
            let owned = defense | farms;
            if (parent.owned & !owned) != 0 || !m.valid(owned) {
                continue;
            }
            let Some(left) = parent.cash.checked_sub(m.cost(owned & !parent.owned)) else {
                continue;
            };
            out.push(Candidate {
                owned,
                cash: left + income + m.yield_per_round(owned),
                source,
                min_defense: 0,
            });
        }
    }
}

fn select(
    m: &Model,
    mut pool: Vec<Candidate>,
    policy: Policy,
    future: &[Vec<Mask>],
    stats: &mut Stats,
) -> Vec<Candidate> {
    // Identical purchases give identical future options in this fixed-price
    // model. Keep the highest cash balance, breaking ties in source order.
    pool.sort_unstable_by_key(|c| (c.owned, Reverse(c.cash), c.source));
    pool.dedup_by_key(|c| c.owned);
    if !matches!(policy, Policy::Exact) {
        // Purchases are permanent. Each future deadline must still have
        // at least one compatible defense, even if its cost is unknown here.
        let n = pool.len();
        pool.retain_mut(|c| {
            let banned = bits(c.owned).fold(0, |mask, i| mask | m.conflicts[i]);
            // A single purchase can satisfy several deadlines. The maximum
            // of their individual minimum costs is a lower bound, unlike the sum.
            let mut extra = 0;
            for options in future {
                let Some(cheapest) = options
                    .iter()
                    .filter(|&&t| t & banned == 0)
                    .map(|t| m.cost(t & !c.owned))
                    .min()
                else {
                    return false;
                };
                extra = extra.max(cheapest);
            }
            c.min_defense = m.cost(c.owned & !m.farms) + extra;
            true
        });
        stats.blocked_future += n - pool.len();
    }
    let remaining = future.len() as u64;
    match policy {
        Policy::Exact => pool,
        Policy::Greedy => {
            pool.sort_unstable_by_key(|c| (m.cost(c.owned), Reverse(c.cash), c.owned));
            pool.truncate(1);
            pool
        }
        Policy::Beam(width) => {
            pool.sort_by_cached_key(|c| {
                (
                    c.min_defense,
                    m.cost(c.owned & !m.farms),
                    Reverse(c.cash + m.yield_per_round(c.owned) * remaining),
                    Reverse(c.cash),
                    c.owned,
                )
            });
            if pool.len() <= width {
                return pool;
            }
            stats.pruned_by_width += pool.len() - width;
            // MAP-Elites style archive at this depth. Preserve different
            // defense families and levels of investment before filling by rank.
            let mut families = HashSet::new();
            let mut cells = HashSet::new();
            let mut variants = Vec::new();
            let mut elites = Vec::new();
            let mut rest = Vec::new();
            for c in pool {
                let key = (m.family_key(c.owned), (c.owned & m.farms).count_ones());
                if families.insert(key.0) {
                    cells.insert(key);
                    elites.push(c);
                    if elites.len() == width {
                        return elites;
                    }
                } else if cells.insert(key) {
                    variants.push(c);
                } else {
                    rest.push(c);
                }
            }
            elites.extend(variants.into_iter().chain(rest).take(width - elites.len()));
            elites
        }
    }
}

fn run(m: &Model, policy: Policy, targets: &[Vec<Mask>], stats: &mut Stats) -> Result<Vec<Plan>> {
    let mut states = vec![Plan {
        cash: m.problem.starting_cash.into(),
        owned: 0,
        steps: vec![],
    }];
    for (r, choices) in targets.iter().enumerate() {
        let work = states
            .len()
            .saturating_mul(choices.len())
            .saturating_mul(m.farm_sets.len());
        ensure!(
            work <= MAX_BATCH,
            "round {} requires {work} combinations, reduce width or split the scenario",
            m.problem.rounds[r].round
        );
        stats.combinations += work as u64;
        let mut pool = Vec::new();
        if work >= 1024 && states.len() > 1 {
            pool = states
                .par_iter()
                .enumerate()
                .fold(Vec::new, |mut local, (i, s)| {
                    expand(m, r, s, i, choices, &mut local);
                    local
                })
                .reduce(Vec::new, |mut a, mut b| {
                    a.append(&mut b);
                    a
                });
        } else {
            for (i, s) in states.iter().enumerate() {
                expand(m, r, s, i, choices, &mut pool);
            }
        }
        let chosen = select(m, pool, policy, &targets[r + 1..], stats);
        if chosen.is_empty() {
            return Ok(vec![]);
        }
        states = chosen
            .into_iter()
            .map(|c| {
                let parent = &states[c.source];
                let mut steps = parent.steps.clone();
                steps.push(c.owned & !parent.owned);
                Plan {
                    cash: c.cash,
                    owned: c.owned,
                    steps,
                }
            })
            .collect();
        stats.completed_rounds = r + 1;
    }
    Ok(states)
}

pub fn score(m: &Model, p: &Plan) -> (u64, Reverse<u64>, u64, Mask) {
    (
        m.cost(p.owned & !m.farms),
        Reverse(p.cash),
        m.cost(p.owned & m.farms),
        p.owned,
    )
}

fn rank(m: &Model, plans: &mut Vec<Plan>) {
    plans.sort_by_key(|p| score(m, p));
    let mut seen = HashSet::new();
    plans.retain(|p| seen.insert(m.family_key(p.owned)));
    plans.truncate(3);
}

// Fix the original sufficient defense at each deadline outside the window.
// Rebuild the remaining decisions and allow farm dates to move throughout.
fn repair(
    m: &Model,
    base: &Plan,
    start: usize,
    length: usize,
    width: usize,
    stats: &mut Stats,
) -> Result<Vec<Plan>> {
    let mut owned = 0;
    let mut targets = m.requirements.clone();
    for (r, &step) in base.steps.iter().enumerate() {
        owned |= step;
        if !(start..start + length).contains(&r) {
            let target = *targets[r]
                .iter()
                .filter(|&&t| t & !owned == 0)
                .min_by_key(|&&t| m.cost(t))
                .unwrap();
            targets[r] = vec![target];
        }
    }
    let mut local = Stats::default();
    let result = run(m, Policy::Beam(width), &targets, &mut local)?;
    stats.combinations += local.combinations;
    stats.blocked_future += local.blocked_future;
    stats.pruned_by_width += local.pruned_by_width;
    stats.repair_attempts += 1;
    Ok(result)
}

pub fn solve(m: &Model, width: usize, repairs: usize) -> Result<(Vec<Plan>, Stats)> {
    let mut stats = Stats::default();
    if width == 0 {
        let mut plans = run(m, Policy::Exact, &m.requirements, &mut stats)?;
        rank(m, &mut plans);
        return Ok((plans, stats));
    }
    let mut greedy = Stats::default();
    let mut plans = run(m, Policy::Greedy, &m.requirements, &mut greedy)?;
    stats.greedy_completed_rounds = greedy.completed_rounds;
    stats.combinations = greedy.combinations;
    stats.blocked_future = greedy.blocked_future;
    plans.extend(run(m, Policy::Beam(width), &m.requirements, &mut stats)?);
    stats.completed_rounds = stats.completed_rounds.max(greedy.completed_rounds);
    rank(m, &mut plans);
    if plans.is_empty() || stats.pruned_by_width == 0 {
        return Ok((plans, stats));
    }

    // Alternate short and long windows, rewarding operators that improved
    // the archive. Periodically try the less successful operator as well.
    let mut rewards = [0usize; 2];
    let mut offsets = [0, 0];
    for i in 0..repairs {
        let op = if i % 4 < 2 {
            i % 2
        } else {
            usize::from(rewards[1] > rewards[0])
        };
        let length = [2, 5][op].min(m.requirements.len());
        let start = offsets[op] % (m.requirements.len() + 1 - length);
        offsets[op] += 1;
        let before: Vec<_> = plans.iter().map(|p| score(m, p)).collect();
        let new = repair(m, &plans[i % plans.len()], start, length, width, &mut stats)?;
        plans.extend(new);
        rank(m, &mut plans);
        let after: Vec<_> = plans.iter().map(|p| score(m, p)).collect();
        if after.len() > before.len() || after < before {
            rewards[op] += 1;
            stats.improvements += 1;
        }
    }
    Ok((plans, stats))
}
