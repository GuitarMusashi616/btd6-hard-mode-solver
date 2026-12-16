# Multi-map solver with Dark Castle as the first test case

## Deliverable and rules

Produce up to three distinct, verified clears of rounds 3–80. Each gets a human-readable build order, a machine-readable action log and an offline report that can scrub through the run. Label results **best found** and publish the search budget, coverage and verification record. A failed or untested run never fills a leaderboard slot.

Start with single-player Standard Hard, $650 and 100 lives. Confirm them at match start. Assume no Monkey Knowledge, powers, instas, Double Cash, continues or paid boosts. Record the actual unlocks. Search each eligible hero separately, including a no-hero choice. Start with purchases between rounds and no required manual abilities. Add timed buys, abilities, retargeting, sales and collection as explicit actions with a tolerance window, and publish a separate low-input ranking. Keep survivable leaks eligible, alongside a no-leak filter. DDT tests belong to an optional extension through round 100.

The optimizer uses the installed game to evaluate combat. Its own model predicts affordability and estimates which candidates deserve evaluation. The viewer replays recorded events and metrics. It needs no game art, recreated levels or playable copy.

## 1. What the local inspection established

The inspector now discovers installed scenes and takes a map and schedule preset. The default Dark Castle case exercises the same code as other scenes. See the [offline checks and limitations](README.md#accuracy-limits). On Steam build 27219645, the 58.1 reference agreed with the empirically located static fields for all 235 bloon IDs and 1,728 ordinary tower states. These are base speed and six flags for bloons and base purchase cost and range for towers. The preliminary screening tool reports estimated visible track length and direct attack categories. The combat simulator predicts round outcomes from the same data. Neither is an in-game certification.

Live observation is deferred at the user's request. The following measurement stages describe future work.

The read-only [inspector](tools/inspect_install.py) ran against Steam app 960090, build 27219645 at `D:\SteamLibrary\steamapps\common\BloonsTD6`. It resolves the hashed Unity bundles under `BloonsTD6_Data/StreamingAssets/aa/StandaloneWindows64/Full`. Keep results local. Record all three SHA-256 hashes in every experiment and invalidate derived caches on changes.

| Input | Observed data | Still to check in a match |
| --- | --- | --- |
| `game_data_assets_all` | `DefaultRoundSet` has 140 entries with scale 1. Entries 3–80 have 240 groups and 6,160 initial spawns. | Effective round set, start ticks, distribution within each group and route assignment |
| `map_darkcastle_scenes_all` | Four untagged entry routes. The two inner routes merge first. All share a final segment. A separate boss-tagged route is excluded. 13 enabled area components, six flagged blockers, four tree removals priced at $1,000 each in the scene. | Legal centers per footprint, water, elevation, line of sight and effective removal prices |
| `game_model_assets_all` | Length-prefixed IDs in `sim_model` suggest 27 families with all 63 standard upgrade suffixes. Including base, each has 64 states with 111 candidate one-tier transitions. | Store availability, hero and special rules, prices, discounts, actual upgrade edges, unique caps and unlocks |

These are catalog observations. ID matching can miss unusual models and include unavailable ones. Never price a tower or infer a win from an identifier. The timeline retains the original group index for ties, sorts by start time, and shows grouped windows in game seconds. An entry with count one and duration two does not establish its exact spawn tick.

### Priority acceptance cases

| Round | Observed schedule | Test |
| --- | --- | --- |
| 3 | Two red groups with a blue group between them | Opening cash, route order and first leak |
| 24 / 28 | One camo green / six leads | Detection and immunity before additional spending |
| 40 / 60 / 80 | Single MOAB / BFB / ZOMG | Check children and remaining lives through the end of the round |
| 59 | 50 camo leads between ceramic groups | Combined coverage under load |
| 63 | 75 leads overlap 40, 40 and 42 ceramics starting at 3.879, 20.083 and 36.417 seconds | Repeated bursts and cooldown recovery |
| 76 | 60 regrow ceramics in 1.777 seconds | Regrowth and inflated pop counters |
| 78 | 75 ceramics near 10 seconds, then 72 camo ceramics near 77.917 seconds | Late detection and ability timing |
| 90 | First three DDTs in the standard schedule | Exclude from the round-80 budget |

## 2. Establish trustworthy measurements before searching

1. Record one baseline attempt in the installed game. Capture the build, rules, unlocks, starting cash, lives, map, mode, round, clock and action outcomes. Start with a manual log if a modded test account is unavailable. A manual log can check accounting but cannot certify unobserved placements or ticks.
2. For instrumented measurements use a separate modding account and isolated game copy. [Ninja Kiwi warns that any mod can flag an account](https://support.ninjakiwi.com/hc/en-us/articles/8174850681745-Account-Flagged-for-Hacking). Keep the normal Steam installation unchanged. Confirm compatibility against the [installation guide](https://github.com/gurrenm3/BTD-Mod-Helper/blob/master/Wiki/Install-Guide.md) and [release notes](https://github.com/gurrenm3/BTD-Mod-Helper/releases). Do not use online events, multiplayer or leaderboards.
3. Use a small C# observer with MelonLoader and BTD Mod Helper. Read the [match-specific model](https://github.com/gurrenm3/BTD-Mod-Helper/blob/master/Wiki/BTD6-Internal-Structure.md) after mode rules apply. Record numerical store quotes and allowed transitions, including farm, support, hero and special cases. Compare each paid amount with the cash delta. Keep incomplete families in a coverage report. Inspect group start and end ticks, entry lanes, collection, lives and per-tower pop counters. Buffer events in memory and flush at round boundaries.
4. Ask the game's placement preview for legal land and water centers using its own coordinate system. Store a table of candidate IDs, coordinates, footprint, obstacle state and visibility samples. Test both merges, the bridge, walls, water edges and each tree configuration. Use a coarse grid, then refine promising and borderline centers to the smallest reproducible input step. Require a legal placement with neighboring tolerance for a human-friendly result. Validate again after each purchase or removal.
5. Compare observed spawns to the local schedule for overlapping groups, simultaneous events, special routes and singleton groups. Convert seconds to ticks only after measuring the clock. Log the actual lane and tick for each initial spawn and distinguish children. Flag unexpected differences and disable reuse of affected predictions. Replay the baseline twice and compare round checkpoints before enabling automated evaluations.

**Feasibility gate.** Measure the cost of a fresh run and check whether supported, repeatable round restarts preserve all relevant state. If they do not, reuse measurements for screening only and validate finalists from round 3 in fresh games. Do not assume that arbitrary state restoration, parallel game instances or accelerated headless matches work. If only manual trials are possible, present a short trial queue, with predictions kept separate from confirmed results.

## 3. Optimize the whole match

**Score.** Maximize useful pops per defense dollar among verified clears. Use the scheduled damage workload cleared, excluding extra regrow cycles and overkill. If this cannot be attributed reliably, compare zero-leak clears by minimum gross defense spend and display observed raw pop counters separately. Never invent an adjusted numerator. Include heroes, support, upgrades and tree removal in defense spend. Include every purchase once even if sold. Report farm capital, farm proceeds, sale proceeds and total purchases separately, along with pops per total dollar. Treat hybrid offensive income towers as defense. Break ties by higher ending liquid cash, then remaining lives and fewer timing-sensitive inputs. Report minimum cash and timing margins.

**Why the search is bounded.** Even a toy grid of 100 sites with 1,728 type/tier choices per occupied site yields 834,336,482,918,400 three-site assignments before filtering, targeting or purchase order. At a hypothetical million checks per second that takes about 26 years. Exhaustively enumerate small fixed cases and individual legal actions. Use a measured search budget for complete runs.

- **Catalog.** Enumerate all observed one-step upgrades and legal placements on the selected grid. Generate affordable sequences within each decision window, including saving, combinations of cheap buys, and explicit prerequisites. Include support pairs that only work together. Check occupancy, discounts, total costs, unlocks and caps after each action. Track coverage by family, tier, area and action.
- **Single-round trials.** From each retained incoming state, measure the cheapest *additional* change that clears the next round. Keep several alternatives including ones preparing for the next threat. Record the unchanged control, incremental cost, leaks, cash, contribution and timing margin. Estimate a support tower's value by comparing otherwise matching trials with and without it. Never add independent tower pop counts together as a prediction of survival.
- **Whole-run search.** Use a diverse beam of viable prefixes. For each prefix expand purchases and the wait action, screen with a fast cash ledger and measured outcomes, then evaluate promising and exploratory candidates. Roll forward through the next major threat. Keep alternatives by defense spend, cash, lives, future income and play style. Only discard a state as strictly dominated when future-relevant state is equivalent and resources are no worse. Preserve cooldowns, targeting, hero XP, farm balances, buffs, persistent objects, obstacle changes and randomness in the state key. If hidden state is unknown, key observations by full action history. Mark all heuristic pruning in the report.
- **Farm timing.** Compare waiting, buying, upgrading, collecting, withdrawing and selling using observed payout times and sale quotes. At each event update cash by actual income and proceeds minus actual purchases. Reject any negative intermediate balance. Reserve enough cash for each upcoming defense deadline, including the cost of lost placement space. Compare against a no-farm control and skip investments that cannot pay back by the finish or fund a cheaper clear. Count sale proceeds only when a sale occurs.
- **Refinement.** Revisit the first failing round and vary earlier purchases, sites and timing. Refine finalists by removing redundant purchases, delaying spending, changing crosspaths and perturbing inputs. Preserve an exploration budget for options the predictor ranks poorly. Widen the beam and tighten the grid until the budget is spent. Compare the result to exhaustive small fixtures to measure missed wins.
- **Top three.** Group by hero, main damage families, key tier choices and farm plan. Ignore tiny coordinate or timing changes when deduplicating. Re-run representatives from scratch, test reasonable placement and timing perturbations, and publish successes over attempts. Give each strategy a cost breakdown, its tightest round and the first divergence if a repeat fails.

## 4. Performance and replay design

Use a **headless Rust CLI** for the cash ledger, placement indexing, candidate generation, search and ranking. Python and UnityPy run once per changed build. C# handles optional observations. Use a local HTML/TypeScript viewer so rendering consumes no search time. Defer an engine dependency until profiling shows a benefit.

Precompute bitsets for site conflicts and visibility by footprint and removal state. Use fixed-point money at the observed precision, integer game ticks, compact IDs, shared immutable arrays and parent-indexed action logs. Parallelize independent screening batches with Rayon and merge scores in stable order. Benchmark 1, 4, 8, 16 and 32 workers on this host. Measure candidates screened per second, trials per hour, peak memory, cache hit rate, false rejections and best verified score over wall time. Benchmark game evaluation separately. Start with 10-minute and 1-hour budgets, fixed seeds and the same baseline. Avoid spending the budget on extra workers when game measurements are the bottleneck.

Each finalist gets a versioned JSON Lines replay, compressed for storage, plus a build order and an offline report. Record:

- **Header** with schema, build and bundle hashes, map and rules, coordinates, time and money units, seed if available, run ID and verification status.
- **Ordered events** with sequence, round, tick, tower ID, action, position, tier change, target, actual payment or payout, cash before and after, and result. Include ability uses, removals, collections and sales.
- **Checkpoints** with end-of-round lives, cash, pop deltas, leaks, defense spend, farm capital and income, tower state, observed cooldowns and a digest of recorded fields. Label missing measurements explicitly.
- **Viewer** with pause, step, speed, round seek, strategy comparison and a synchronized action list. Derive graphs of cash and reserve, life losses, gross defense spend, farm break-even, pop efficiency and per-tower contribution from replay events. Show input spawn windows as context. Seeking from a checkpoint must agree with replay from the start.

Reject stale builds, broken event ordering, mismatched balances or unverified victories. Test log corruption, ties within a tick, sales, discounts, bank withdrawals and paid removals. Compare replay statistics with independent game observations at rounds 24, 40, 63, 76, 78 and 80.

## 5. Current implementation and delivery gates

The first implementation is a Rust economic planner with a greedy baseline, a parallel beam, an archive inspired by MAP-Elites, adaptive window repair, an exact mode for small scenarios and optional CP-SAT farm scheduling. A [tick-based combat simulator](src/sim.rs) now replaces hand-written defense deadlines. It runs the installed rounds and map routes at 60 ticks per second with tower and bloon models from the pinned 58.1 export (see [Combat simulation](README.md#combat-simulation)). For each round, the planner keeps the shortest prefix of each candidate build order that clears it in simulation. It then replays every finished plan through the simulator to report lives, leaks and pops. The Dark Castle tutorial clears rounds 3–41 without leaks in simulation. It stops at round 42, where no supplied build order clears. The viewer draws the map with tower positions as percentages of the screen. Simulated results remain predictions until the in-game stages below confirm them.

| Stage | Exit criterion |
| --- | --- |
| Local discovery — complete | Reproducible schedule, route summary, candidate graph and interactive spawn timeline for build 27219645 |
| Economic planner — prototype complete | Compare the hybrid to exact search on synthetic deadlines and independently replay every reported transaction |
| Combat simulator — prototype complete | Derive requirements from simulated rounds, audit model coverage per tower state and publish engine assumptions with every report |
| First in-game vertical slice | Record rounds 3–10, verify the ledger and replay, then compare every affordable opening on a tiny grid with a hand-checked result |
| First clear | One complete round 3–80 baseline with verified purchases, lives, timing and repeatability |
| Search and farming | Benchmark bounded search against exact small cases and the baseline, then compare farm and no-farm variants |
| Release | Up to three distinct verified logs, build orders, graphs, coverage gaps and benchmark report. Require three verified clears to call the three-strategy goal complete. |
