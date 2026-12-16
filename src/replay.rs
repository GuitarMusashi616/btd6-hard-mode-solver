use crate::model::{Mask, Model, bits};
use crate::search::{Plan, score};
use anyhow::{Context, Result, ensure};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::io::Write;
use std::process::{Command, Stdio};

#[derive(Debug, Serialize, PartialEq)]
pub struct Entry {
    round: u16,
    actions: Vec<String>,
    instructions: Vec<String>,
    before: u64,
    defense_paid: u64,
    farm_paid: u64,
    after_purchases: u64,
    income: u32,
    farm_income: u64,
    after: u64,
}

#[derive(Debug, Serialize)]
pub struct Replay {
    pub defense_spend: u64,
    pub farm_spend: u64,
    pub farm_income: u64,
    pub final_cash: u64,
    pub ledger: Vec<Entry>,
}

// Independent forward ledger. Reject invalid output from any search backend.
pub fn replay(m: &Model, steps: &[Mask]) -> Result<(Plan, Replay)> {
    ensure!(steps.len() == m.problem.rounds.len(), "incomplete timeline");
    let mut cash = u64::from(m.problem.starting_cash);
    let mut owned = 0;
    let mut farm_total = 0;
    let mut ledger = vec![];
    for (r, (&buy, round)) in steps.iter().zip(&m.problem.rounds).enumerate() {
        ensure!(
            buy.checked_shr(m.problem.purchases.len() as u32)
                .unwrap_or(0)
                == 0,
            "unknown purchase bit"
        );
        ensure!(
            buy & owned == 0,
            "repeated purchase at round {}",
            round.round
        );
        owned |= buy;
        ensure!(
            m.valid(owned),
            "illegal placement or upgrade at round {}",
            round.round
        );
        ensure!(
            m.requirements[r].iter().any(|t| t & !owned == 0),
            "unsatisfied requirement at round {}",
            round.round
        );
        let before = cash;
        let defense_paid = m.cost(buy & !m.farms);
        let farm_paid = m.cost(buy & m.farms);
        let after_purchases = before
            .checked_sub(defense_paid + farm_paid)
            .context("negative purchase balance")?;
        let farm_income = m.yield_per_round(owned);
        farm_total += farm_income;
        cash = after_purchases + u64::from(round.income) + farm_income;
        ledger.push(Entry {
            round: round.round,
            actions: m.names(buy),
            instructions: bits(buy).map(|i| m.instructions[i].clone()).collect(),
            before,
            defense_paid,
            farm_paid,
            after_purchases,
            income: round.income,
            farm_income,
            after: cash,
        });
    }
    let plan = Plan {
        cash,
        owned,
        steps: steps.to_vec(),
    };
    let log = Replay {
        defense_spend: m.cost(owned & !m.farms),
        farm_spend: m.cost(owned & m.farms),
        farm_income: farm_total,
        final_cash: cash,
        ledger,
    };
    Ok((plan, log))
}

#[derive(Deserialize)]
struct Schedule {
    status: String,
    steps: Option<Vec<Mask>>,
}

pub fn refit(m: &Model, plans: &mut [Plan], python: &str) -> Result<Vec<String>> {
    if plans.is_empty() || m.farms == 0 {
        return Ok(vec![]);
    }
    let defenses: Vec<Vec<_>> = plans
        .iter()
        .map(|p| p.steps.iter().map(|s| s & !m.farms).collect())
        .collect();
    let mut child = Command::new(python)
        .args(["-c", include_str!("../tools/farm_schedule.py")])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .context("starting CP-SAT Python")?;
    let payload = json!({"problem":m.problem,"defenses":defenses,"conflicts":m.conflicts});
    child
        .stdin
        .take()
        .unwrap()
        .write_all(serde_json::to_string(&payload)?.as_bytes())?;
    let result = child.wait_with_output()?;
    ensure!(
        result.status.success(),
        "farm scheduler failed, check the ortools installation"
    );
    let answers: Vec<Schedule> = serde_json::from_slice(&result.stdout)?;
    ensure!(answers.len() == plans.len(), "missing CP-SAT results");
    let mut statuses = vec![];
    for ((plan, answer), fixed) in plans.iter_mut().zip(answers).zip(defenses) {
        if let Some(steps) = answer.steps {
            ensure!(
                steps.iter().map(|s| s & !m.farms).eq(fixed),
                "CP-SAT changed defense purchases"
            );
            let (new, _) = replay(m, &steps)?;
            ensure!(
                answer.status != "OPTIMAL" || new.cash >= plan.cash,
                "optimal schedule regressed"
            );
            if score(m, &new) < score(m, plan) {
                *plan = new;
            }
        } else {
            ensure!(
                answer.status == "UNKNOWN",
                "CP-SAT rejected a feasible schedule"
            );
        }
        statuses.push(answer.status);
    }
    Ok(statuses)
}
