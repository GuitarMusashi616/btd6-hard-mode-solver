<img src="assets/icon.svg" width="64" height="64" alt="">

# BTD6 Hard Mode Solver

**[Play Castle Lab on GitHub Pages](https://guitarmusashi616.github.io/btd6-hard-mode-solver/)**

The [hybrid planner](src/search.rs) finds affordable build orders from prices, sites, income and the defenses each round needs. A [combat simulator](src/sim.rs) decides what each round needs by running it. The [inspector](tools/inspect_install.py) reads the local Steam installation without launching or modifying the game. The [project plan](PLAN.md) describes the in-game verification still to come.

**Results are simulated, not verified in game.** The simulator runs the installed round schedule on the installed map routes. Tower and bloon behavior comes from the game's own models, taken from a pinned data export. It answers “Does this defense stop round 28 in the model?” and “Can I afford it by then?” Every report keeps `verified_in_game: false`. Read [Combat simulation](#combat-simulation) for what the model covers and where it can be wrong.

### What the solver checks

1. The inspector reads the installed round schedule, map areas, routes and ordinary tower states. On Steam build 27219645 (58.2), all 78 Standard Hard schedules, 1,728 base cost/range records and 235 bloon speed/flag records agreed with the pinned 58.1 export. All 2,997 candidate one-tier transitions matched reference upgrade links. The tests compare the 27 ordinary tower names against the installed English localization.
2. The [worksheet compiler](tools/prepare.py) screens each site on the selected map, checks tower and upgrade identities, and checks Standard Hard prices. Towers cannot overlap the track, each other, blockers or the wrong terrain. Each tower uses at most two upgrade paths, and only one of them may go above tier 2.
3. The [combat bridge](src/combat.rs) simulates every round with each candidate build order. It keeps the shortest prefix that clears the round without leaks. The [search](src/search.rs) then chooses among those options and Banana Farm dates. It buys prerequisites in order, reserves each site and spends only cash already available.
4. A separate [ledger](src/replay.rs) replays the purchases and rejects conflicts, missed deadlines and negative balances. The simulator then replays each finished plan round by round and reports lives, leaks, pops and the first bloon to leak.

The [Dark Castle example](examples/tutorial.json) covers Standard Hard from round 3. Its sites and build order came from the [ladder search](tools/ladder_search.py). In simulation the plan clears rounds 3–41 without leaking. It stops before round 42, where 10 Camo Pink Bloons still leak (44 lives). The [generator](tools/tutorial.py) uses the installed groups, unmodified Hard prices, the game's own full-pop income and end-of-round bonus, and $80, $120 or $160 per round from each Banana Farm at tier 0, 1 or 2. It assumes no Monkey Knowledge, heroes, powers or discounts.

## Castle Lab in the browser

[Open Castle Lab](https://guitarmusashi616.github.io/btd6-hard-mode-solver/) or run `./run-live.sh` and open [the local site](http://127.0.0.1:8765/). The local launcher accepts a port argument. Everything runs on the client. No Steam install, Python service or GitHub sign-in is needed on the hosted site.

1. Pick a map and Standard Easy, Medium or Hard. The picker follows the installed build's 89 standard maps in Beginner, Intermediate, Advanced and Expert order. Generate a build or choose a saved one. Saved builds stay in this browser for the current map and difficulty.
2. Open **Full build guide** and click any purchase. The gold ring marks the site, the sidebar gives its position, tier change and price, and the balance reflects that step. Back to run restores your position.
3. **Simulator** starts with $650. Click an empty site to buy a tower or an occupied site to upgrade it. Purchases revise the starting defense for the round. Undo only applies to this round. Play or step to simulate, then scrub or watch to the end. Next round carries over the remaining lives and credits pop income and the survival bonus once.
4. **Guided build** highlights the next purchase without making it. **Replay** loads checkpoints from a saved build. Pick a round, make changes and continue with your own defense, or click Load plan to restore the saved checkpoint. Switching map, difficulty or run mode starts a new run.
5. **Density** sums sampled occupancy. **Pop heat** counts actual layer removals between samples. Both scale six-unit cells to the busiest visible cell so far. Combat runs at 60 ticks per second with playback samples every third tick and at the end.

### Analyze placements and build a plan

Open [Analysis](https://guitarmusashi616.github.io/btd6-hard-mode-solver/analysis.html) from the simulator. Selecting a tower and tier highlights its ranked sites. The score uses visible route samples, hidden spans and line-of-sight blockers. Straight shots favor aligned segments, radial attacks favor multiple angles, splash attacks favor balanced lane coverage, and villages count nearby sites. Snipers and tracking attacks use exposed track length within reach. Scores compare sites for the selected tower. They are geometric estimates.

The upgrade table enumerates all 516 reachable states across the 13 modeled families and sums every prerequisite at the selected difficulty. Power per second estimates full-pierce damage under dense conditions. **Test all upgrades** measures actual damage and pops for the selected round in the Rust WebAssembly engine. Each state uses its highest ranked compatible site. Village measurements subtract the output of a nearby 0-2-3 Dart Monkey without the village. Incompatible states remain untested. Unmodeled towers, upgrades and activated abilities are excluded.

**Solve round** starts empty and increases spending limits, testing ranked placements and upgrade packages. It compares damage gained per incremental cost, checks alternate sites and tries removals and cheaper tiers after finding a clear. Independent tests can spend more cash than a campaign would have. The cheapest result found is an upper bound on the true minimum.

**Generate whole plan** does a faster independent search for every round. Click a chart bar to see that round's defense. The planner then tests several continuous orders, favoring sites and tiers that recur in late-round solutions. It also considers a previously researched sequence on Dark Castle. The search buys legal upgrades using available cash, tests every wave, and tries to remove purchases by replaying the affected rounds. **Whole plan** shows cumulative spend. **Save & open replay** transfers the result to the simulator, guide and guided mode. A partial plan stops before its first unresolved round.

The simulator's **Generate build** shortcut runs the continuous search without the independent sweep. If that fails it falls back to the original search that permits survivable leaks. The bundled Dark Castle Hard example retains the CLI planner's defense through round 41 with income recalculated without farms.

Only modeled automatic attacks, fixed sites and available upgrade links are included. Dynamic map changes, special routing, heroes, activated abilities, farms, sales and Monkey Knowledge are outside this browser model. Prices scale from the pinned Medium data. Site positions and damage are estimates. The app does not verify in-game outcomes.

### Rebuild and check the browser app

The static site is in `docs/`. Install the Rust `wasm32-unknown-unknown` target and run `./build-web.sh` after engine changes. Run `node tests/web.mjs` with Node 20+ to check the map catalog, ledger and example replay. To refresh numeric inputs from the matching local inspection, reference and combat caches, run `.venv/bin/python tools/web_data.py` followed by `node tools/web_example.mjs` with a current Dark Castle tutorial report. Run `node tests/analysis.mjs` to verify upgrade costs, round 40 benchmarks, all 78 independent Dark Castle Hard searches and the full linked replay. The original single-map diagnostic server remains available with `python3 tools/live.py` after a release build.

## Run the demo

In this configured WSL workspace, run `./run-demo.sh` from the project directory. With the D-drive Steam install, inspection dependencies and cached reference present, it rebuilds the tutorial from the current map. Without the install or cache it uses the bundled snapshot. It prints the path to the interactive report. Open the HTML file in a browser. To check your Rust setup, run `rustc --version`, `cargo --version` and `cargo test --locked`.

### Manual setup and run

Use stable Rust with Cargo, a C linker, and Python 3.11 or newer. From the repository root in WSL or Linux, use an existing virtual environment or create one with `python3 -m venv .venv`. This workspace already has a local environment. Run the following from the project directory.

```sh
source .venv/bin/activate
python -m pip install -r requirements-planner.txt
mkdir -p out
tools/cargo.sh run --release --locked -- examples/tutorial.json --width 8 --cp-sat python > out/tutorial.json
python tools/report.py out/tutorial.json out/tutorial.html
```

Open `out/tutorial.html` locally. Pick a strategy and use the round slider or Play. For each round the page shows:

- **What to buy.** Steps use in-game names, such as “Upgrade Bomb Shooter at N to 0-3-2 MOAB Mauler: 58% across, 66% down (X 31.3, Z -45.4) · $1080”.
- **Where to put it.** A map draws the track, the hidden forest stretch, water, trees, castle and exit. It marks every tower and its attack range. The tower bought this round is highlighted, and a grid line marks every 10%.
- **The simulated result.** You get leaks, lives left, pops and pop cash.

You can switch the chart between cash, spending, farm and lives metrics. The schema-3 report `out/tutorial.json` contains:

- the ordered `instructions`
- the `actions` IDs
- cash balances
- per-round `combat` results
- the simulator's `assumptions`
- the first round no build order clears (`combat.limit`)

Regenerate old reports with the current solver. Each report embeds its scenario. Keep reports local.

**Screen positions.** “52% across, 62% down” means 52% of the way from the left edge of the map view and 62% of the way down from the top. The scene X/Z coordinates follow in brackets. The view frame is X −190…190 and Z −142.5…142.5, with +Z at the top of the screen. It is an estimate. Most maps' placement areas end near X ±190, and the frame keeps the screen's 4:3 shape. The game's camera settings were not found in the files. Expect a few percent of error, more on ultrawide screens or with the side panels open. Use the map drawing as the main guide and the numbers to fine-tune.

The wrapper runs Cargo from the repository root. Plain `cargo` also works on hosts with a configured toolchain. On Linux x86-64 without a system C compiler, install `ziglang==0.14.1` into `.venv` and use the wrapper. The optional CP-SAT step needs OR-Tools in the Python interpreter passed to `--cp-sat`. Omit the flag and the planner needs only Rust. The current workspace uses the Zig fallback.

### Search controls

| Control | Effect |
| --- | --- |
| `--width 128` | Default beam limit. Preserve one candidate per defense family combination, then additional farm-investment levels, then other candidates in rank order. |
| `--repairs 6` | Default number of local retries after beam pruning. Reconsider windows of two or five rounds, increasing use of the more successful size. Zero disables retries. |
| `--exact` | Explore all reachable purchase sets within the restricted model. Use instead of a width. Equal holdings keep the highest cash balance. |
| `--cp-sat python` | Optimize farm timing for each finalist with a five-second limit per plan. Rust rechecks affordability and prerequisites. An OPTIMAL status applies only to that fixed defense timeline. |
| `RAYON_NUM_THREADS=4` | Set before the command to limit parallel expansion. Small batches run sequentially. |

The hybrid runs a greedy baseline and a diverse beam with a per-round archive inspired by MAP-Elites. It estimates minimum remaining defense cost using the largest of the individual deadline lower bounds. It rejects permanent conflicts with all alternatives at any future deadline. The repair pass revisits earlier defense choices while allowing farm dates to change. A budget-limited search that returns no candidate does not establish infeasibility.

Rank by minimum gross defense spend, then maximum closing cash, then minimum farm spend. Return up to three distinct sets of defense families. This cost objective assumes equal cleared workload. Comparisons across different leak counts or damage totals require future measurements. The optimizer cannot establish that a strategy is cheapest in the game.

## Combat simulation

The simulator advances each round in 1/60-second ticks. Its data comes from two places:

- **The local install:** map routes (Bézier curves through the scene's path nodes, ending at its Leak Point), invulnerable forest stretches, speed zones and line-of-sight blockers, plus the round schedule.
- **The pinned [Mod Helper 58.1 export](https://github.com/Btd6ModHelper/btd6-game-data/tree/ecbe17b39eea7218afee4963bc4129abc6da0df2):** tower attacks, weapons, projectiles, bloon layers and difficulty rules. Run `python tools/combat_data.py --fetch` once to download and normalize it into `out/combat-58.1.json`.

**What it models.** Hard mode moves bloons 25% faster (the game's own speed rule), starts with 100 lives and uses the game's income table (full pop cash until round 50, then 50%, 20% and so on) plus 100 + round each round. Bloon totals match published values, for example:

| Bloon | Red bloon equivalents | Full-pop cash |
| --- | --- | --- |
| Ceramic | 104 | $95 |
| MOAB | 616 | $381 |
| BFB | 3,164 | $1,525 |
| ZOMG | 16,656 | $6,101 |

Towers model:

- **Targeting:** First, Last, Close and Strong, camo detection and camo priority. A tower detects a bloon once the bloon's hitbox touches its range circle.
- **Attacks:** fire rate, multi-shot spreads, pierce, damage, damage-type immunities (lead, black, white, purple and frozen) and tag bonuses such as extra MOAB damage.
- **Projectiles:** straight, curved (boomerangs), homing, bouncing, area and instant projectiles, sub-projectiles and explosions.
- **Effects:** slows, glue, freezing, damage over time, and village range, attack-speed, camo and damage-type buffs.

Walls and trees block line of sight and stop projectiles unless the game data says an attack ignores them. Popped layers carry excess damage into their children. Regrow bloons regrow, and regrown layers pay nothing.

**Coverage.** [combat_data.py](tools/combat_data.py) audits every behavior of all 1,731 ordinary tower states:

- **`exact` (214):** every combat behavior is modeled.
- **`lower_bound` (302):** only behaviors that can help the defense are missing, such as stuns, knockback, abilities, sentries and bonus income. The simulator underestimates these towers.
- **`unsupported` (1,151):** a missing behavior could make the model too optimistic. The planner refuses to use these states.
- **`economy` (64):** Banana Farm, handled by the economic model.

Simulated families include Dart Monkey, Boomerang Monkey, Bomb Shooter, Tack Shooter, Ice Monkey, Glue Gunner, Sniper Monkey, Monkey Sub, Wizard Monkey, Super Monkey, Ninja Monkey, Monkey Village and parts of Engineer Monkey. Alchemist, Druid, Mortar Monkey, Dartling Gunner, Heli Pilot, Monkey Ace, Monkey Buccaneer, Spike Factory, Beast Handler, Mermonkey, Desperado and heroes are not simulated yet.

**Known approximations.** Each report lists these under `combat.assumptions`.

- **Spawning:** bloons in a group spawn evenly across the group's window. Dark Castle's splitter sends successive bloons to its four entrances in turn.
- **Aiming:** projectiles start at the tower's center and aim at the bloon's current position without leading it.
- **Overflow:** excess damage on a non-MOAB layer reaches every child.
- **Leaks:** a leaked bloon costs its full red bloon equivalent in lives.
- **Random spread:** random spreads use a fixed-seed generator, so results repeat exactly but follow one possible roll of the dice.

Small differences in timing and targeting can decide close rounds. Treat a plan that barely clears as uncertain.

**Finding build orders.** `python tools/ladder_search.py --end 45` picks land sites that see the most open track for short, medium and long ranges. It then runs a cash-aware beam search over “place a tower” and “buy one upgrade” steps. A step is legal only if it fits the footprint, terrain and spacing rules and is affordable before the first round the build still fails. The search ignores farms, so it is conservative. Copy the sites and the order into `tools/tutorial.py` or your own scenario, and the planner decides when to buy each step. To check a fixed setup directly, run `target/release/castle-planner simulate CASES.json` with `{"combat": …, "cases": [{"towers": [{"label","spec","x","z"}], "rounds": [3, 4]}]}`.

## Compare local data and rank placement candidates

The inspector defaults to Dark Castle on Standard Hard. Map and mode come from the selected profile throughout the schedule, worksheet, comparison and report. Choose a separate output folder per experiment. Run the following commands from the repository root. The optional planner dependencies are separate from the inspection dependencies.

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/inspect_install.py --list-maps
python tools/inspect_install.py --scan-maps
python tools/inspect_install.py --map "Dark Castle" --mode hard
python tools/reference.py --check-installed
python tools/placement.py --step 5
python tools/catalog.py
```

This checkout has the local reference cache. On a fresh checkout, add `--fetch` to the reference command once to stream the [pinned Mod Helper 58.1 export](https://github.com/Btd6ModHelper/btd6-game-data/tree/ecbe17b39eea7218afee4963bc4129abc6da0df2). Only this explicit flag downloads the reference. The parser retains selected factual fields in the ignored output directory. All subsequent comparisons work offline. The game stays closed and unmodified.

Open `out/catalog.html` to inspect a tower, follow its upgrade links, compare direct-attack ranges and motion labels, and see estimated coverage for candidate sites. The bloon selector shows reference speed, health, flags and first scheduled appearance. The report also lists the source versions. Use `out/comparison.json` for mismatches and `out/maps.json` for scene coverage. The scene list includes special maps. Static routes can share segments, rotate, or depend on runtime conditions.

The eight schedule presets are `easy`, `medium`, `hard`, `abr`, `impoppable`, `chimps`, `half-cash` and `deflation`. These select the [round windows](https://bloon.games/tools/round-cash-calculator/) and local round set. The worksheet compiler checks unmodified Standard Hard costs and excludes fixed farm payouts in CHIMPS and Deflation. Other pricing, speed, availability and mode-specific rules remain unverified. For example, run the following commands to analyze Logs on Medium separately.

```sh
python tools/inspect_install.py --map Logs --mode medium --out out/logs-medium
python tools/reference.py --check-installed --inspection out/logs-medium/inspection.json --out out/logs-medium/comparison.json
python tools/placement.py --inspection out/logs-medium/inspection.json --out out/logs-medium/sites.json
python tools/catalog.py --folder out/logs-medium
```

### Accuracy limits

- The local schedule comparison checks group order, IDs, counts and start/end times against the export at 60 units per second, within 0.01 reference units. Round 86 has a negative start in both sources. No timing correction is applied.
- Only the known model hash for build 27219645 enables numeric file checks. The checker uses empirically identified fields and alignment guards. It compares base speed and six flags for 235 IDs and base cost and tower range for 1,728 ordinary states. It does not validate actual movement per tick, buffed range or hit behavior. Candidate upgrade edges are checked against reference links with price entries. The upgrade prices themselves come from the reference. The compiler estimates unmodified Hard prices at 108% rounded to the nearest $5 and expects $650 starting cash. A mismatch needs investigation before using the plan.
- Direct attack labels reflect declared behaviors. A non-collinear path is classified as curved. Unrecognized behavior stays unclassified. Some towers have multiple attacks, linked subtowers or abilities. Motion is descriptive and does not enter the spatial score.
- The spatial screen uses scene X/Z coordinates, transformed polygons, a projected blocker approximation, control polygons for route curves and a fixed sampling interval. It ranks sites by the shortest exposed route length followed by mean exposed length. It excludes obstructed rays unless the tower ignores blockers. Its grid covers the track envelope, with global-range and indirect models handled separately. Ranking cannot prove legal placement, pierce utilization, survival or a winning build.
- A measured worksheet requires income, pricing and sufficient defense sets. There is no automatic conversion of a coverage estimate into a clear. A different build, map or profile invalidates a worksheet. Old schema-1 inspections lack profile identity and must be regenerated.

## Prepare measurements

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/inspect_install.py
python tools/prepare.py --new out/dark-castle.measurements.json
```

The inspector defaults to `/mnt/d/SteamLibrary/steamapps` in WSL and `D:\SteamLibrary\steamapps` on Windows. Override with `--steamapps PATH`. The local integration test checks the default path. Open `out/waves.html` for the spawn windows. `out/inspection.json` contains the build, hashes, route summary and candidate tier graph. Repeat the inspection after updates.

A blank worksheet already exists in this workspace. The creation command refuses to overwrite it. The worksheet binds measurements to the profile, build and three bundle hashes. For a shorter experiment, retain a consecutive prefix starting at round 3. Fill in explicitly observed quotes and round outcomes before compiling. The tier checker supports the ordinary tower families seen in the local model, with a separate entry for each incremental upgrade. The inspector alone supplies neither prices nor combat outcomes.

```sh
python tools/prepare.py --compile out/dark-castle.measurements.json > out/dark-castle.json &&
tools/cargo.sh run --release --locked -- out/dark-castle.json --cp-sat python > out/candidates.json &&
python tools/report.py out/candidates.json out/candidates.html
```

### Placement and upgrades

Every worksheet needs a `positions` object and the pinned reference (default `out/reference-58.1.json`). Use scene X/Z, never screen pixels (reports convert X/Z to screen percentages for you). For example, the Dark Castle worksheet can include `"positions": {"bridge": {"x": 9, "z": -30}}` with a row such as `{"id":"opening","family":"BoomerangMonkey","tier":"000","site":"bridge","cost":340}`. Each distinct placement must have an entry. Recompile the worksheet whenever a site changes.

- Map compilation checks the current Steam build, scene ID and map hash. It screens each footprint against track polygons and route segments, blockers, forbidden areas, shorelines and the track bounding rectangle. It checks land and water permissions. The grid and compiler use the same distances.
- The [tower table](tools/towers.json) uses reference radii with conservative circular allowances for [non-circular footprints](https://bloons.fandom.com/wiki/Footprint) of Banana Farm, Monkey Ace and Heli Pilot. These reserve 22, 17 and 20 scene units respectively. Changing footprints are unsupported. The bounding rectangle can exclude good positions, and projected obstacles, elevation, map-specific restrictions or moving terrain can still cause errors.
- Rust checks each coordinate, radius and terrain against the compiled site information. It trusts the compiler's distances and prices. Keep the generated scenario intact. For abstract economic tests, omit `source`, `sites` and footprints together. These reports explicitly mark map placement unchecked.
- Each ordinary tower starts at `000`. Each upgrade increments exactly one digit. At most two paths are used, only one may exceed two, and five is the maximum. For example, `220`, `302` and `052` are valid, while `111`, `330` and `600` are rejected. Standard play allows one Tier 5 per family and path. Exceptions from special modes, heroes and Monkey Knowledge are outside the model.

### Scenario contract

Use [the tutorial](examples/tutorial.json) for a compiled scenario or [the economic test fixture](tests/economy.json) for an abstract example.

- Use whole nonnegative cash amounts. A purchase has a unique ID, an ordinary tower family ID, a three-digit tier string, a site and a positive incremental cost. Site names enforce exclusivity. Mapped scenarios also reject overlapping footprints across different names.
- A parent must precede its upgrade in the catalog. Both purchases share a site and family. Prerequisites are automatically included and charged once. Each site allows a single chain. Two sibling upgrades exclude each other. Encode an alternative path as a separate chain if needed.
- With a `combat` section (tracks, bloons, tower models, waves and `ladders`, which are named build orders of purchase IDs), leave every `any_of` empty. The planner simulates each round, fills `any_of` with the shortest clearing prefix of each ladder and stops at the first round no ladder clears. A `map` section (frame, areas, routes, exit) is passed through to the report for drawing and screen percentages. An optional `upgrade` field on a purchase gives the in-game upgrade name.
- Without combat, each round's `any_of` is a list of sufficient purchase sets. For example, `[["a","b"],["c"]]` permits both a and b together, or c alone. An empty outer list rejects missing measurements. Use `[[]]` only for a known unrestricted round. Later purchases preserve earlier capabilities by assumption.
- All purchases occur before the round. Income is credited afterward. A positive `farm_income` for Banana Farm is the incremental fixed payout beginning at the end of the purchase round. Base income excludes farms. Prices, sites and payouts are fixed. The model excludes sales, changing buffs, cooldowns, banks, abilities and other history-dependent effects.
- The exact mode can delay each defense until its first required round because prices are constant and those items produce no income. It checks all farm ownership combinations. It merges states only when holdings and round match. The best objective is exact under these assumptions. Additional results represent distinct families reached through the listed alternatives.
- Each scenario supports up to 64 purchases including up to eight farm purchases, 256 consecutive rounds and two million candidate combinations per expansion. Reduce the catalog or beam width if a batch is too large. A report is an economic replay, never an in-game verification.

## Check the implementation

```sh
tools/cargo.sh test --release --locked
tools/cargo.sh clippy --all-targets -- -D warnings
.venv/bin/python -m unittest discover -s tests -v
tools/cargo.sh run --release --locked -- examples/tutorial.json --exact > out/exact.json
```

Tests compare the bounded solver to exact search across eight beam widths, check worker-count determinism, and compare exact search to independent enumeration on a smaller fixture. Simulator tests check:

- leaks cost red bloon equivalents
- lead immunity
- child layers
- edge-of-hitbox range
- line-of-sight walls
- screen percentages
- that the simulated example survives without leaks

The Python tests cover:

- local inspection
- measurement validation
- the optional farm scheduler
- bloon names such as “Camo Regrow Rainbow Bloon”
- published bloon totals and the Hard income
- the coverage audit
- the `simulate` command

Created in [T3 Code](https://t3.codes).
