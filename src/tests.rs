use super::*;
use crate::replay::replay;
use crate::search::solve;

fn fixture() -> Problem {
    serde_json::from_str(include_str!("../tests/economy.json")).unwrap()
}

#[test]
fn compare_search_modes() {
    let m = Model::compile(fixture()).unwrap();
    let (exact, _) = solve(&m, 0, 0).unwrap();
    let scores = |plans: &[search::Plan]| {
        plans
            .iter()
            .map(|p| (m.cost(p.owned & !m.farms), p.cash))
            .collect::<Vec<_>>()
    };
    assert_eq!(scores(&exact), vec![(1540, 867), (1560, 757), (1575, 612)]);
    for width in [3, 4, 6, 8, 10, 16, 32, 128] {
        let (plans, stats) = solve(&m, width, 6).unwrap();
        assert_eq!(scores(&plans), scores(&exact), "width {width}");
        assert_eq!(stats.greedy_completed_rounds, 7);
        assert!(stats.blocked_future > 0);
        if width == 3 {
            assert!(stats.repair_attempts > 0);
        }
        for p in plans {
            assert_eq!(replay(&m, &p.steps).unwrap().0, p);
        }
    }
}

#[test]
fn deterministic_across_worker_counts() {
    let m = Model::compile(fixture()).unwrap();
    let run = |n| {
        rayon::ThreadPoolBuilder::new()
            .num_threads(n)
            .build()
            .unwrap()
            .install(|| solve(&m, 128, 0).unwrap().0)
    };
    assert_eq!(run(1), run(4));
}

#[test]
fn site_exclusion_and_upgrade_chains() {
    let m = Model::compile(fixture()).unwrap();
    let valid = |names: &str| {
        m.valid(
            m.mask(
                &names
                    .split_whitespace()
                    .map(str::to_owned)
                    .collect::<Vec<_>>(),
            )
            .unwrap(),
        )
    };
    assert!(valid(
        "BoomerangMonkey-west BoomerangMonkey-100 BananaFarm-north BananaFarm-north-100"
    ));
    assert!(!valid("BoomerangMonkey-west WizardMonkey-west"));
    assert!(!valid(
        "BoomerangMonkey-west BoomerangMonkey-010 BoomerangMonkey-100"
    ));
    assert!(!valid("BananaFarm-north-100"));
    assert!(!valid("BananaFarm-east NinjaMonkey-east"));
}

#[test]
fn malformed_data_and_replay_tampering() {
    let mut p = fixture();
    p.rounds[2].any_of.clear();
    assert!(Model::compile(p).is_err());
    let mut p = fixture();
    p.purchases[1].site = "other".into();
    assert!(Model::compile(p).is_err());
    let m = Model::compile(fixture()).unwrap();
    let (plans, _) = solve(&m, 0, 0).unwrap();
    let steps = &plans[0].steps;
    assert!(replay(&m, &steps[1..]).is_err());
    for value in [0, 1 << 63, steps[0], 1 << 3] {
        let mut broken = steps.clone();
        if value == steps[0] {
            broken[1] = value;
        } else {
            broken[0] = value;
        }
        assert!(replay(&m, &broken).is_err());
    }
}

#[test]
fn cannot_spend_future_income() {
    let mut p = fixture();
    p.starting_cash = 224;
    p.rounds[0].income = 2000;
    let m = Model::compile(p).unwrap();
    for width in [0, 32] {
        assert!(solve(&m, width, 0).unwrap().0.is_empty());
    }
}

// Enumerate every purchase date, including "never", independently of the
// search's just-in-time expansion and state merging.
#[test]
fn exact_agrees_with_brute_force() {
    let mut p = fixture();
    p.purchases.retain(|b| {
        matches!(
            b.id.as_str(),
            "BoomerangMonkey-west"
                | "BoomerangMonkey-100"
                | "WizardMonkey-west"
                | "BananaFarm-north"
        )
    });
    p.rounds.truncate(4);
    for (i, r) in p.rounds.iter_mut().enumerate() {
        let target = if i < 2 {
            "BoomerangMonkey-west"
        } else {
            "BoomerangMonkey-100"
        };
        r.any_of = vec![vec![target.into()], vec!["WizardMonkey-west".into()]];
    }
    for cash in [200, 300, 350, 500, 700] {
        p.starting_cash = cash;
        let m = Model::compile(serde_json::from_value(serde_json::to_value(&p).unwrap()).unwrap())
            .unwrap();
        let mut best = None;
        for mut n in 0..5usize.pow(4) {
            let mut steps = [0; 4];
            for i in 0..4 {
                let date = n % 5;
                if date < 4 {
                    steps[date] |= 1 << i;
                }
                n /= 5;
            }
            if let Ok((plan, _)) = replay(&m, &steps) {
                let key = search::score(&m, &plan);
                best = Some(best.map_or(key, |old| key.min(old)));
            }
        }
        let result = solve(&m, 0, 0).unwrap().0;
        assert_eq!(result.first().map(|p| search::score(&m, p)), best);
    }
}

/// The bundled example after combat simulation has filled each round's requirements.
fn tutorial() -> Problem {
    static PREPARED: std::sync::OnceLock<String> = std::sync::OnceLock::new();
    let text = PREPARED.get_or_init(|| {
        let mut p: Problem =
            serde_json::from_str(include_str!("../examples/tutorial.json")).unwrap();
        let data = p.combat.take().expect("example has combat data");
        combat::prepare(&mut p, data).unwrap();
        serde_json::to_string(&p).unwrap()
    });
    serde_json::from_str(text).unwrap()
}

fn index(p: &Problem, id: &str) -> usize {
    p.purchases.iter().position(|b| b.id == id).unwrap()
}

#[test]
fn site_names_cannot_hide_overlap() {
    let mut p = tutorial();
    // A different site name cannot let a farm overlap a future defense.
    let (x, z) = (p.sites["F"].x, p.sites["F"].z);
    let farm = p.sites.get_mut("Farm 1").unwrap();
    (farm.x, farm.z) = (x, z);
    for b in p.purchases.iter_mut().filter(|b| b.site == "Farm 1") {
        let f = b.footprint.as_mut().unwrap();
        (f.x, f.z) = (x, z);
    }
    let model = Model::compile(p).unwrap();
    let one = |a: &str| model.mask(&[a.to_string()]).unwrap();
    assert!(!model.valid(one("EngineerMonkey@F") | one("BananaFarm@Farm 1")));
    assert!(model.valid(one("EngineerMonkey@G") | one("EngineerMonkey-001@G")));
    assert!(model.valid(one("EngineerMonkey@F") | one("NinjaMonkey@E")));
}

#[test]
fn reject_incomplete_or_stale_placements() {
    for mutate in [
        |p: &mut Problem| p.sites.clear(),
        |p: &mut Problem| p.sites.get_mut("F").unwrap().area_type = 1,
        |p: &mut Problem| p.sites.get_mut("F").unwrap().clearance = 6.99,
        |p: &mut Problem| p.purchases[0].footprint.as_mut().unwrap().x = 0.,
        |p: &mut Problem| p.purchases[0].footprint.as_mut().unwrap().radius = 1.,
        |p: &mut Problem| p.purchases[0].footprint = None,
    ] {
        let mut p = tutorial();
        mutate(&mut p);
        assert!(Model::compile(p).is_err());
    }
}

#[test]
fn only_standard_crosspaths_and_single_steps() {
    let states = (0..1000)
        .filter(|n| model::valid_tier(&format!("{n:03}")))
        .count();
    assert_eq!(states, 64);
    for good in ["000", "220", "023", "205", "520", "042", "501"] {
        assert!(model::valid_tier(good));
    }
    for bad in ["111", "221", "033", "430", "0050", "006", "0a0", "5-0-2"] {
        assert!(!model::valid_tier(bad));
    }
    // NinjaMonkey-200@E follows 1-0-0, so only 2-0-0, 1-1-0 and 1-0-1 are one step away.
    for (id, tier) in [
        ("EngineerMonkey@F", "100"),
        ("NinjaMonkey-200@E", "000"),
        ("NinjaMonkey-200@E", "300"),
        ("NinjaMonkey-200@E", "010"),
        ("NinjaMonkey-200@E", "102"),
        ("NinjaMonkey-200@E", "330"),
    ] {
        let mut p = tutorial();
        let i = index(&p, id);
        p.purchases[i].tier = tier.into();
        assert!(Model::compile(p).is_err(), "{id} as {tier}");
    }
}

#[test]
fn fifth_tiers_are_unique_per_family_and_path() {
    let mut p = fixture();
    p.purchases.clear();
    p.rounds.truncate(1);
    p.rounds[0].any_of = vec![vec![]];
    for (site, family, tiers) in [
        ("a", "DartMonkey", "000 100 200 300 400 500 510 520"),
        ("b", "DartMonkey", "000 100 200 300 400 401 501"),
        ("c", "DartMonkey", "000 010 020 030 040 050"),
        ("d", "BoomerangMonkey", "000 100 200 300 400 500"),
    ] {
        let mut parent = None;
        for tier in tiers.split_whitespace() {
            let id = format!("{site}-{tier}");
            p.purchases.push(
                serde_json::from_value(json!({
                    "id":id,"site":site,"family":family,"tier":tier,"cost":1,"parent":parent
                }))
                .unwrap(),
            );
            parent = Some(id);
        }
    }
    let m = Model::compile(p).unwrap();
    let chain = |id: &str| {
        let bit = m.mask(&[id.to_owned()]).unwrap();
        bit | m.ancestors[bit.trailing_zeros() as usize]
    };
    assert!(m.valid(chain("a-520") | chain("b-401") | chain("c-050") | chain("d-500")));
    assert!(!m.valid(chain("a-520") | chain("b-501")));
    assert!(replay(&m, &[chain("a-520") | chain("b-501")]).is_err());
}

#[test]
fn example_matches_exact_search_and_survives_simulation() {
    let mut p: Problem = serde_json::from_str(include_str!("../examples/tutorial.json")).unwrap();
    let data = p.combat.take().unwrap();
    let prepared = combat::prepare(&mut p, data).unwrap();
    let m = Model::compile(p).unwrap();
    let exact = solve(&m, 0, 0).unwrap().0;
    assert_eq!(solve(&m, 8, 6).unwrap().0, exact);
    assert_eq!(exact.len(), 1);
    let fight = combat::verify(&m, &prepared.combat, &exact[0].steps).unwrap();
    assert_eq!(fight["no_leaks"], json!(true));
    let report = serde_json::to_value(replay(&m, &exact[0].steps).unwrap().1).unwrap();
    let lines = report["ledger"]
        .as_array()
        .unwrap()
        .iter()
        .flat_map(|row| row["instructions"].as_array().unwrap())
        .map(|v| v.as_str().unwrap())
        .collect::<Vec<_>>();
    assert_eq!(
        lines[0],
        "Place Engineer Monkey at F: 53% across, 61% down (X 10.3, Z -30.4) · $380"
    );
    assert!(lines.iter().any(|s| s.starts_with("Place Banana Farm")));
    assert!(lines.iter().any(|s| s.contains("to 0-3-2 MOAB Mauler")));
}

/// A straight 200-unit track along Z = 0 with one Dart Monkey model.
fn arena() -> sim::Combat {
    let bloon = |name: &str, props: u32, children: &[&str], rbe: f64| {
        json!({"name":name,"base":name,"health":1.0,"speed":25.0,"radius":8.0,"props":props,
            "camo":false,"fortified":false,"moab":false,"boss":false,"regrow":null,
            "children":children,"cash":1.0,"leak":1.0,"carry":true,"layer":1,"danger":1.0,
            "tags":[name],"slow_immune":false,"rbe":rbe,"total_cash":rbe,"total_leak":rbe})
    };
    let points: Vec<[f64; 2]> = (0..=200).map(|i| [f64::from(i) - 100.0, 0.0]).collect();
    serde_json::from_value(json!({
        "mode":{"speed":1.0,"lives":100.0},
        "income":{"thresholds":[],"final":1.0},
        "tracks":[{"segments":["Path"],"points":points,"leak":200.0,"length":200.0,"spans":[]}],
        "bloons":{"Red":bloon("Red Bloon",0,&[],1.0),"Blue":bloon("Blue Bloon",0,&["Red"],2.0),
            "Lead":bloon("Lead Bloon",1,&["Blue","Blue"],5.0)},
        "towers":{"DartMonkey":{"id":"DartMonkey","family":"DartMonkey","tier":"000","range":32.0,
            "camo_detection":false,"status":"exact","attacks":[{"range":32.0,"camo":false,
            "targets":["First"],"weapons":[{"rate":0.95,
            "emission":{"kind":"single","count":1,"angle":0.0},
            "projectile":{"pierce":2.0,"radius":2.0,"camo":false,
                "damage":{"damage":1.0,"immune":17},
                "motion":{"kind":"straight","speed":300.0,"lifespan":0.5}}}]}]}},
        "waves":[
            {"round":1,"groups":[{"kind":"Red","count":10,"start":0.0,"duration":9.0}]},
            {"round":2,"groups":[{"kind":"Lead","count":3,"start":0.0,"duration":4.0}]},
            {"round":3,"groups":[{"kind":"Blue","count":4,"start":0.0,"duration":6.0}]}
        ]
    }))
    .unwrap()
}

fn dart(x: f64, z: f64) -> sim::Placed {
    sim::Placed {
        label: "dart".into(),
        spec: "DartMonkey".into(),
        x,
        z,
    }
}

#[test]
fn leaks_cost_red_bloon_equivalents() {
    let c = arena();
    let w = sim::World::new(&c).unwrap();
    let red = w.run_round(0, &[], false).unwrap();
    assert_eq!((red.leaked, red.lives_lost, red.cleared), (10, 10.0, false));
    let lead = w.run_round(1, &[], false).unwrap();
    assert_eq!(lead.lives_lost, 15.0);
}

#[test]
fn darts_pop_but_cannot_hurt_lead() {
    let c = arena();
    let w = sim::World::new(&c).unwrap();
    let red = w.run_round(0, &[dart(0.0, 20.0)], false).unwrap();
    assert!(red.cleared, "{red:?}");
    assert_eq!(red.pops, 10);
    let blue = w.run_round(2, &[dart(0.0, 20.0)], false).unwrap();
    assert!(blue.cleared && blue.pops == 8, "{blue:?}");
    let lead = w.run_round(1, &[dart(0.0, 20.0)], false).unwrap();
    assert_eq!((lead.pops, lead.lives_lost), (0, 15.0));
}

#[test]
fn range_reaches_the_bloon_edge() {
    let c = arena();
    let w = sim::World::new(&c).unwrap();
    // Range 32 plus a bloon radius of 8 reaches a track 38 units away but not 41.
    assert!(w.run_round(0, &[dart(0.0, 38.0)], false).unwrap().pops > 0);
    assert_eq!(w.run_round(0, &[dart(0.0, 41.0)], false).unwrap().pops, 0);
}

#[test]
fn walls_block_line_of_sight() {
    let mut c = arena();
    c.blockers = vec![vec![
        [-150.0, 9.0],
        [150.0, 9.0],
        [150.0, 15.0],
        [-150.0, 15.0],
    ]];
    let w = sim::World::new(&c).unwrap();
    let blocked = w.run_round(0, &[dart(0.0, 20.0)], false).unwrap();
    assert_eq!((blocked.pops, blocked.leaked), (0, 10));
}

#[test]
fn screen_percentages_use_the_map_frame() {
    let map = json!({"frame":{"left":-190.0,"right":190.0,"top":142.5,"bottom":-142.5}});
    assert_eq!(model::screen(Some(&map), 0.0, 0.0), Some((50, 50)));
    assert_eq!(model::screen(Some(&map), -190.0, 142.5), Some((0, 0)));
    assert_eq!(model::screen(Some(&map), 10.3, -30.4), Some((53, 61)));
    assert_eq!(model::screen(None, 0.0, 0.0), None);
}

#[test]
fn live_trace_matches_round_and_counts_every_pop() {
    let p: Problem = serde_json::from_str(include_str!("../examples/tutorial.json")).unwrap();
    let combat = p.combat.unwrap();
    let world = sim::World::new(&combat).unwrap();
    let tower = sim::Placed {
        label: "F".into(),
        spec: "EngineerMonkey".into(),
        x: 10.3,
        z: -30.4,
    };
    for towers in [vec![], vec![tower]] {
        let expected = world.run_round(0, &towers, false).unwrap();
        let trace = world.trace(0, &towers).unwrap();
        assert_eq!(trace["outcome"], json!(expected));
        let frames = trace["frames"].as_array().unwrap();
        let last = frames.last().unwrap();
        assert_eq!(last["t"], expected.seconds);
        assert_eq!(last["leaks"], expected.leaked);
        assert_eq!(last["spawned"], 30);
        assert_eq!(last["stats"], json!(expected.towers));
        assert_eq!(
            frames
                .iter()
                .map(|f| f["hits"].as_array().unwrap().len())
                .sum::<usize>(),
            expected.pops as usize
        );
    }
}
