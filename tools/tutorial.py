"""Rebuild the Dark Castle example with simulated defense requirements.

The sites and build orders below came from tools/ladder_search.py. Each round's
defense requirement is not written here. The planner simulates every round
with each build order and keeps the shortest prefix that clears it.
"""

import json
from pathlib import Path

if __package__:
    from .combat_scenario import combat_section, load_combat, map_section, round_income
    from .inspect_install import DEFAULT_STEAMAPPS, inspect_install, installation
    from .placement import load_geometry
    from .prepare import compile_scenario, hard_price, worksheet
else:
    from combat_scenario import combat_section, load_combat, map_section, round_income
    from inspect_install import DEFAULT_STEAMAPPS, inspect_install, installation
    from placement import load_geometry
    from prepare import compile_scenario, hard_price, worksheet

LAST_ROUND = 45  # The planner stops at the first round no build order clears.

SITES = {
    "A": {"x": -49.7, "z": -18.4},
    "B": {"x": -91.7, "z": 11.6},
    "C": {"x": -94.7, "z": -18.4},
    "D": {"x": -67.7, "z": 59.6},
    "E": {"x": 25.3, "z": -30.4},
    "F": {"x": 10.3, "z": -30.4},
    "G": {"x": -4.7, "z": -30.4},
    "H": {"x": 28.3, "z": 23.6},
    "I": {"x": 10.3, "z": 23.6},
    "J": {"x": -4.7, "z": 23.6},
    "K": {"x": -19.7, "z": 23.6},
    "L": {"x": -52.7, "z": 14.6},
    "N": {"x": 31.3, "z": -45.4},
}

LADDERS = {
    "Searched build": [
        "EngineerMonkey@F",
        "EngineerMonkey@I",
        "EngineerMonkey@K",
        "NinjaMonkey@E",
        "EngineerMonkey@G",
        "EngineerMonkey@L",
        "EngineerMonkey@H",
        "BombShooter@A",
        "BombShooter@J",
        "NinjaMonkey@C",
        "NinjaMonkey-100@E",
        "NinjaMonkey@B",
        "GlueGunner@D",
        "EngineerMonkey-001@G",
        "BombShooter@N",
        "BombShooter-001@N",
        "BombShooter-002@N",
        "NinjaMonkey-200@E",
        "BombShooter-001@J",
        "NinjaMonkey-100@C",
        "BombShooter-002@J",
        "NinjaMonkey-100@B",
        "NinjaMonkey-210@E",
        "NinjaMonkey-220@E",
        "BombShooter-012@N",
        "BombShooter-022@N",
        "BombShooter-032@N",
        "GlueGunner-100@D",
        "GlueGunner-200@D",
        "GlueGunner-201@D",
        "GlueGunner-202@D",
        "NinjaMonkey-110@C",
        "NinjaMonkey-120@C",
        "NinjaMonkey-220@C",
    ],
}

# Banana Farm sites and per-round income: 4, 6 and 8 bananas at $20 each.
FARMS = {"Farm 1": {"x": 0, "z": 52}, "Farm 2": {"x": 0, "z": -60}}
FARM_STEPS = [("000", 80), ("100", 40), ("200", 40)]


def parse(step):
    state, site = step.split("@")
    family, _, tier = state.partition("-")
    return family, tier or "000", site


def state_id(family, tier):
    return family if tier == "000" else f"{family}-{tier}"


def tutorial(report, reference, data, geometry, steamapps=DEFAULT_STEAMAPPS):
    if (report["map"]["id"], report["profile"]["id"]) != ("DarkCastle", "hard"):
        raise ValueError("Inspect Dark Castle on Standard Hard first")
    sheet = worksheet(report)
    sheet["starting_cash"] = 650
    sheet["positions"] = {**SITES, **FARMS}
    purchases = {}

    def buy(family, tier, site, parent, farm_income=0):
        state = state_id(family, tier)
        key = f"{state}@{site}"
        if key in purchases:
            return key
        if parent is None:
            price = reference["towers"][state]["cost"]
            row = {}
        else:
            parent_state = purchases[parent]["state"]
            upgrade = dict(reference["towers"][parent_state]["upgrades"])[state]
            price = reference["upgrades"][upgrade]
            row = {"parent": parent, "upgrade": data["upgrade_names"].get(upgrade, upgrade)}
        row.update(id=key, family=family, tier=tier, site=site, cost=hard_price(price))
        if farm_income:
            row["farm_income"] = farm_income
        purchases[key] = dict(row, state=state)
        return key

    ladders = []
    for name, steps in LADDERS.items():
        last = {}
        ids = []
        for step in steps:
            family, tier, site = parse(step)
            key = buy(family, tier, site, last.get(site))
            last[site] = key
            ids.append(key)
        ladders.append({"name": name, "steps": ids})
    for site in FARMS:
        parent = None
        for tier, income in FARM_STEPS:
            parent = buy("BananaFarm", tier, site, parent, income)
    sheet["purchases"] = [{k: v for k, v in p.items() if k != "state"} for p in purchases.values()]
    rows = [w for w in report["waves"] if w["round"] <= LAST_ROUND]
    sheet["rounds"] = [
        {"round": w["round"], "income": round_income(data, w), "any_of": []} for w in rows
    ]
    example = compile_scenario(report, sheet, reference, steamapps, simulated=True)
    states = {p["state"] for p in purchases.values() if p["family"] != "BananaFarm"}
    example["combat"] = combat_section(
        report, data, geometry, states, ladders, {w["round"] for w in rows}
    )
    example["map"] = map_section(geometry)
    example["name"] = (
        f"Dark Castle · Standard Hard · Rounds 3–{LAST_ROUND} · Simulated defenses"
    )
    return example


if __name__ == "__main__":
    report = inspect_install(DEFAULT_STEAMAPPS)
    example = tutorial(
        report,
        json.loads(Path("out/reference-58.1.json").read_bytes()),
        load_combat(),
        load_geometry(report, installation(DEFAULT_STEAMAPPS)[1]),
    )
    print(json.dumps(example, indent=2, allow_nan=False, ensure_ascii=False))
