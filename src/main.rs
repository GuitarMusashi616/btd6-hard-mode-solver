mod combat;
mod model;
mod replay;
mod search;
mod sim;

use anyhow::{Context, Result, bail, ensure};
use model::{Model, Problem};
use serde_json::json;
use std::{env, fs, io};

fn main() -> Result<()> {
    if env::args().nth(1).as_deref() == Some("trace") {
        #[derive(serde::Deserialize)]
        struct Request {
            combat: sim::Combat,
            wave: usize,
            towers: Vec<sim::Placed>,
        }
        let request: Request = serde_json::from_reader(io::stdin().lock())?;
        let world = sim::World::new(&request.combat)?;
        let trace = world.trace(request.wave, &request.towers)?;
        serde_json::to_writer(io::stdout().lock(), &trace)?;
        return Ok(());
    }
    let mut args = env::args().skip(1);
    if env::args().nth(1).as_deref() == Some("simulate") {
        return simulate(&env::args().nth(2).context("expected a simulation file")?);
    }
    let Some(file) = args.next().filter(|p| p != "--help") else {
        println!(
            "castle-planner SCENARIO.json [--width N | --exact] [--repairs N] [--cp-sat PYTHON]\n\
             castle-planner simulate CASES.json\n\
             Writes a planning report (or simulated round outcomes) to stdout. \
             Results are simulated, not verified in game. Set RAYON_NUM_THREADS to limit workers."
        );
        return Ok(());
    };
    let mut width = 128usize;
    let mut repairs = 6usize;
    let mut python = None;
    while let Some(flag) = args.next() {
        match flag.as_str() {
            "--width" => {
                width = args.next().context("expected beam width")?.parse()?;
                ensure!(width > 0, "width must be positive");
            }
            "--exact" => width = 0,
            "--repairs" => repairs = args.next().context("expected repair count")?.parse()?,
            "--cp-sat" => python = Some(args.next().context("expected Python interpreter")?),
            _ => bail!("unknown argument {flag}"),
        }
    }
    let mut problem: Problem =
        serde_json::from_slice(&fs::read(&file).with_context(|| format!("reading {file}"))?)?;
    let prepared = match problem.combat.take() {
        Some(data) => Some(combat::prepare(&mut problem, data)?),
        None => None,
    };
    let m = Model::compile(problem)?;
    let (mut plans, stats) = search::solve(&m, width, repairs)?;
    let statuses = match python {
        None => vec![],
        Some(python) => replay::refit(&m, &mut plans, &python)?,
    };
    let mut results = vec![];
    for (i, plan) in plans.into_iter().enumerate() {
        let (checked, log) = replay::replay(&m, &plan.steps)?;
        ensure!(checked == plan, "ledger disagrees with search");
        let simulated = match &prepared {
            Some(p) => Some(combat::verify(&m, &p.combat, &plan.steps)?),
            None => None,
        };
        results.push((
            search::score(&m, &plan),
            json!({"farm_cp_sat":statuses.get(i),"replay":log,"combat":simulated}),
        ));
    }
    results.sort_by_key(|(key, _)| *key);
    let strategies: Vec<_> = results.into_iter().map(|(_, s)| s).collect();
    let status = if !strategies.is_empty() {
        "candidates"
    } else if width == 0 {
        "infeasible_in_model"
    } else {
        "no_candidate_found"
    };
    let placement = if m.problem.source.is_some() {
        "static_map_screen"
    } else {
        "abstract_sites_only"
    };
    let combat = prepared.map(|p| {
        let mut summary = p.summary;
        summary["bloon_names"] = json!(sim::bloon_names(&p.combat));
        summary
    });
    let output = json!({"schema":3,"placement":placement,"status":status,"verified_in_game":false,
        "combat":combat,
        "mode":if width==0 {"exact"} else {"hybrid"},"width":width,"statistics":stats,
        "scenario":m.problem,"strategies":strategies});
    serde_json::to_writer_pretty(io::stdout().lock(), &output)?;
    println!();
    Ok(())
}

/// Simulate batches of fixed tower sets:
/// {"combat":..,"cases":[{"towers":[{"label","spec","x","z"}],"rounds":[..],"stop_on_leak":false}]}.
fn simulate(file: &str) -> Result<()> {
    use rayon::prelude::*;
    #[derive(serde::Deserialize)]
    struct Tower {
        label: String,
        spec: String,
        x: f64,
        z: f64,
    }
    #[derive(serde::Deserialize)]
    struct Case {
        towers: Vec<Tower>,
        rounds: Vec<u16>,
        #[serde(default)]
        stop_on_leak: bool,
    }
    #[derive(serde::Deserialize)]
    struct Input {
        combat: sim::Combat,
        cases: Vec<Case>,
    }
    let input: Input = serde_json::from_slice(&fs::read(file)?)?;
    let world = sim::World::new(&input.combat)?;
    let waves: std::collections::HashMap<u16, usize> = input
        .combat
        .waves
        .iter()
        .enumerate()
        .map(|(i, w)| (w.round, i))
        .collect();
    let out: Vec<Result<Vec<sim::RoundOutcome>>> = input
        .cases
        .par_iter()
        .map(|case| {
            let towers: Vec<sim::Placed> = case
                .towers
                .iter()
                .map(|t| sim::Placed {
                    label: t.label.clone(),
                    spec: t.spec.clone(),
                    x: t.x,
                    z: t.z,
                })
                .collect();
            case.rounds
                .iter()
                .map(|r| {
                    let wave = *waves
                        .get(r)
                        .with_context(|| format!("no data for round {r}"))?;
                    world.run_round(wave, &towers, case.stop_on_leak)
                })
                .collect()
        })
        .collect();
    let out: Result<Vec<_>> = out.into_iter().collect();
    serde_json::to_writer(io::stdout().lock(), &out?)?;
    println!();
    Ok(())
}

#[cfg(test)]
mod tests;
