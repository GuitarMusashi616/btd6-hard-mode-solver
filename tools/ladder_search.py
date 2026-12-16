"""Search for simulated build orders (ladders) with a cash-aware beam search.

Each search state is a set of towers on named sites. A state can buy one
tower or one legal upgrade that it can afford before the first round it still
fails, counting full-pop income from every earlier round. States are ranked by
the first round they fail, then by lives lost there, then by money spent.
Farms and selling are not considered, so these orders are a starting point for
the planner, which then decides when to buy each step.
"""

import argparse
import json
import math
import sys
from pathlib import Path

if __package__:
    from .combat_scenario import combat_section, load_combat, round_income, simulate, waves
    from .inspect_install import DEFAULT_STEAMAPPS, installation
    from .placement import check_positions, grid, load_geometry, shortlist
    from .prepare import hard_price
    from .towers import TOWERS
else:
    from combat_scenario import combat_section, load_combat, round_income, simulate, waves
    from inspect_install import DEFAULT_STEAMAPPS, installation
    from placement import check_positions, grid, load_geometry, shortlist
    from prepare import hard_price
    from towers import TOWERS

DEFENSES = (
    "DartMonkey",
    "BoomerangMonkey",
    "BombShooter",
    "TackShooter",
    "IceMonkey",
    "GlueGunner",
    "SniperMonkey",
    "WizardMonkey",
    "SuperMonkey",
    "NinjaMonkey",
    "EngineerMonkey",
    "MonkeyVillage",
)


def pick_sites(geometry, per_range=3, step=3, spacing=12):
    """Land sites that see the most track for short, medium and long range."""
    table = grid(geometry["lines"], geometry["areas"], step)
    found = []
    for attack_range in (20, 32, 40, 46):
        taken = 0
        for s in shortlist(table, 7, [2], attack_range, False, limit=12):
            if taken < per_range and all(
                (s["x"] - x) ** 2 + (s["z"] - z) ** 2 > spacing**2 for x, z in found
            ):
                found.append((s["x"], s["z"]))
                taken += 1
    return {chr(ord("A") + i): {"x": x, "z": z} for i, (x, z) in enumerate(found)}


class Search:
    def __init__(
        self, report, data, geometry, reference, sites, families=DEFENSES, starting_cash=650
    ):
        self.starting_cash = starting_cash
        self.report = report
        self.data = data
        self.reference = reference
        self.sites = sites
        self.checks = check_positions(sites, geometry["areas"], geometry["lines"])
        rows = waves(report)
        self.rounds = [w["round"] for w in rows]
        self.income = {w["round"]: round_income(data, w, report["profile"]["id"]) for w in rows}
        self.ok = {
            k
            for k, v in data["towers"].items()
            if v["status"] in ("exact", "lower_bound") and v["family"] in families
        }
        self.families = [f for f in families if f in self.ok]
        self.combat = combat_section(report, data, geometry, self.ok)
        self.hard = report["profile"]["id"] == "hard"

    def price(self, state, parent):
        if parent is None:
            base = self.reference["towers"][state]["cost"]
        else:
            upgrade = dict(self.reference["towers"][parent]["upgrades"])[state]
            base = self.reference["upgrades"][upgrade]
        return hard_price(base) if self.hard else base

    def cash(self, spent, failing):
        return self.starting_cash + sum(self.income[r] for r in self.rounds if r < failing) - spent

    def towers(self, build):
        return [
            {"label": f"{s}@{site}", "spec": s, **self.sites[site]}
            for site, s in sorted(build.items())
        ]

    def fits(self, build, site, family):
        """Terrain, clearance and no overlap with towers already placed."""
        check = self.checks[site]
        radius = TOWERS[family].get("clearance", TOWERS[family]["radius"])
        if check["area_type"] not in TOWERS[family]["area_types"] or check["clearance"] < radius:
            return False
        here = self.sites[site]
        for other, state in build.items():
            there = self.sites[other]
            family_there = self.data["towers"][state]["family"]
            gap = TOWERS[family_there].get("clearance", TOWERS[family_there]["radius"])
            if math.hypot(here["x"] - there["x"], here["z"] - there["z"]) < radius + gap:
                return False
        return True

    def moves(self, build):
        for site in self.sites:
            if site not in build:
                for family in self.families:
                    if self.fits(build, site, family):
                        yield site, family, None
            else:
                current = build[site]
                for nxt in dict(self.reference["towers"][current]["upgrades"]):
                    if nxt in self.ok:
                        yield site, nxt, current

    def judge(self, outcomes):
        for o in outcomes:
            if not o["cleared"]:
                return o["round"], o["lives_lost"]
        return None

    def run(self, start, end, width=12, lookahead=8, log=sys.stderr):
        rounds = [r for r in self.rounds if start <= r <= end]
        first = self.judge(
            simulate(self.combat, [{"towers": [], "rounds": rounds[:1]}])[0]
        ) or (end + 1, 0)
        beam = [((), {}, 0, first)]
        finished = []
        while beam:
            cases, meta = [], []
            for steps, build, spent, (failing, _) in beam:
                budget = self.cash(spent, failing)
                for site, nxt, parent in self.moves(build):
                    cost = self.price(nxt, parent)
                    if cost > budget:
                        continue
                    trial = dict(build, **{site: nxt})
                    window = [r for r in rounds if failing <= r < failing + lookahead]
                    cases.append({"towers": self.towers(trial), "rounds": window})
                    meta.append((steps + (f"{nxt}@{site}",), trial, spent + cost, failing))
            if not cases:
                break
            results = simulate(self.combat, cases)
            scored = {}
            for (steps, trial, spent, failing), out in zip(meta, results):
                verdict = self.judge(out)
                if verdict is None:
                    # Clean through the window. Later rounds are checked below.
                    verdict = (min(failing + lookahead, end + 1), 0)
                key = tuple(sorted(trial.items()))
                rank = (-verdict[0], verdict[1], spent)
                if key not in scored or rank < scored[key][0]:
                    scored[key] = (rank, (steps, trial, spent, verdict))
            ranked = [v for _, v in sorted(scored.values(), key=lambda x: x[0])]
            beam = []
            for steps, trial, spent, verdict in ranked:
                if verdict[0] > end:
                    later = self.judge(
                        simulate(
                            self.combat,
                            [{"towers": self.towers(trial), "rounds": rounds}],
                        )[0]
                    )
                    if later is None:
                        finished.append((steps, spent))
                        continue
                    verdict = later
                if len(beam) < width:
                    beam.append((steps, trial, spent, verdict))
            best = beam[0] if beam else None
            if best:
                print(
                    f"{len(best[0])} steps · fails round {best[3][0]} "
                    f"({best[3][1]:g} lives) · ${best[2]} spent",
                    file=log,
                    flush=True,
                )
            if finished:
                break
        if finished:
            return [list(s) for s, _ in sorted(finished, key=lambda f: f[1])], end
        if not beam:
            return [], start
        reached = beam[0][3][0]
        return [list(b[0]) for b in beam[:3]], reached - 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspection", type=Path, default=Path("out/inspection.json"))
    parser.add_argument("--reference", type=Path, default=Path("out/reference-58.1.json"))
    parser.add_argument("--steamapps", type=Path, default=DEFAULT_STEAMAPPS)
    parser.add_argument("--start", type=int, default=3)
    parser.add_argument("--end", type=int, default=40)
    parser.add_argument("--width", type=int, default=12)
    parser.add_argument("--sites-per-range", type=int, default=3)
    args = parser.parse_args()
    report = json.loads(args.inspection.read_text(encoding="utf-8"))
    reference = json.loads(args.reference.read_bytes())
    geometry = load_geometry(report, installation(args.steamapps)[1])
    sites = pick_sites(geometry, args.sites_per_range)
    search = Search(report, load_combat(), geometry, reference, sites)
    ladders, reached = search.run(args.start, args.end, args.width)
    json.dump({"sites": sites, "ladders": ladders, "clears_through": reached}, sys.stdout, indent=2)
    print()


if __name__ == "__main__":
    main()
