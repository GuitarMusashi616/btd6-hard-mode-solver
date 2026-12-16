"""Create a local measurement worksheet or validate it against an inspection."""

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from .placement import DEFAULT_STEAMAPPS, inspect_positions
    from .reference import COMMIT, VERSION
    from .towers import TOWERS, radius_for
else:
    from placement import DEFAULT_STEAMAPPS, inspect_positions
    from reference import COMMIT, VERSION
    from towers import TOWERS, radius_for


def identity(report):
    if report["schema"] != 2:
        raise ValueError("Refresh the inspection to include map and mode metadata")
    return {
        "build": report["build"],
        "sha256": dict(report["sha256"]),
        "map": report["map"]["id"],
        "profile": dict(report["profile"]),
    }


def worksheet(report):
    return {
        "source": identity(report),
        "starting_cash": None,
        "positions": {},
        "purchases": [],
        "rounds": [{"round": w["round"], "income": None, "any_of": []} for w in report["waves"]],
    }


def hard_price(base):
    # 108% of the Medium price, rounded to the nearest $5.
    return 5 * round(base * 108 / 500)


def compile_scenario(report, sheet, reference=None, steamapps=DEFAULT_STEAMAPPS, simulated=False):
    """Validate a worksheet. With simulated=True, combat fills each round's any_of."""
    if sheet["source"] != identity(report):
        raise ValueError("check map, mode, build and bundle hashes before reusing measurements")
    numbers = [r["round"] for r in sheet["rounds"]]
    if not numbers or numbers != [w["round"] for w in report["waves"]][: len(numbers)]:
        raise ValueError("expected a consecutive prefix of the inspected rounds")
    if sheet["starting_cash"] is None or not sheet["purchases"]:
        raise ValueError("missing starting cash or purchase quotes")
    source = dict(sheet["source"])
    if not sheet.get("positions"):
        raise ValueError("Supply positions for all sites to check the map")
    if not reference or (reference["commit"], reference["version"]) != (
        COMMIT,
        VERSION,
    ):
        raise ValueError("Supply the pinned tower reference for placement and upgrade checks")
    source["footprint_reference"] = COMMIT
    sites = inspect_positions(report, sheet["positions"], steamapps)
    standard_hard = report["profile"]["id"] == "hard"
    if standard_hard and sheet["starting_cash"] != 650:
        raise ValueError("Expected $650 for Standard Hard without bonuses")
    purchases = {}
    states = {}
    for row in sheet["purchases"]:
        buy = row.copy()
        key = buy["id"]
        tier = buy["tier"]
        family = buy["family"]
        if family not in TOWERS:
            raise ValueError(f"Unknown tower family {family}")
        if key in purchases or family not in report["candidates"]["families"]:
            raise ValueError(f"duplicate ID or unknown family for {key}")
        parent = buy.get("parent")
        if parent is None:
            allowed = ["000"]
        elif parent in purchases:
            allowed = report["candidates"]["next_tiers"][purchases[parent]["tier"]]
        else:
            raise ValueError(f"missing parent for {key}")
        if tier not in allowed:
            raise ValueError(f"invalid tier transition to {key}")
        if family == "BananaFarm" and report["profile"]["id"] in {
            "chimps",
            "deflation",
        }:
            raise ValueError("Fixed farm payouts are unavailable in this profile")
        if parent is not None and (
            purchases[parent]["family"],
            purchases[parent]["site"],
        ) != (
            family,
            buy["site"],
        ):
            raise ValueError(f"Wrong parent family or site for {key}")
        if (family == "BananaFarm") != (buy.get("farm_income", 0) > 0):
            raise ValueError(f"expected fixed incremental payouts only for BananaFarm at {key}")
        state = family if tier == "000" else f"{family}-{tier}"
        model = reference["towers"][state]
        if model["family"] != family or model["tier"] != tier:
            raise ValueError(f"reference tier mismatch for {key}")
        if parent is None:
            price = model["cost"]
        else:
            upgrades = dict(reference["towers"][states[parent]]["upgrades"])
            if state not in upgrades:
                raise ValueError(f"Missing reference upgrade to {key}")
            price = reference["upgrades"][upgrades[state]]
        if standard_hard and buy["cost"] != hard_price(price):
            raise ValueError(f"Expected unmodified Hard cost ${hard_price(price)} for {key}")
        if buy["site"] not in sites:
            raise ValueError(f"Missing position for {key}")
        site = sites[buy["site"]]
        radius = radius_for(family, model)
        if site["area_type"] not in model["area_types"]:
            raise ValueError(f"Wrong land/water terrain for {key} at {buy['site']}")
        if site["clearance"] < radius:
            raise ValueError(
                f"Insufficient clearance for {key} at {buy['site']}. "
                "Check the track, obstacles, shoreline and map bounds"
            )
        buy["footprint"] = {"x": site["x"], "z": site["z"], "radius": radius}
        purchases[key] = buy
        states[key] = state
    for r in sheet["rounds"]:
        if r["income"] is None or not (r["any_of"] or simulated):
            raise ValueError(f"missing income or defense observations at round {r['round']}")
    title = f"{report['map']['id']} · {report['profile']['name']}"
    return {
        "name": f"{title} | build {report['build']} | rounds {numbers[0]}–{numbers[-1]}",
        "starting_cash": sheet["starting_cash"],
        "sites": sites,
        "purchases": list(purchases.values()),
        "rounds": sheet["rounds"],
        "source": source,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspection", type=Path, default=Path("out/inspection.json"))
    parser.add_argument("--steamapps", type=Path, default=DEFAULT_STEAMAPPS)
    parser.add_argument("--reference", type=Path, default=Path("out/reference-58.1.json"))
    command = parser.add_mutually_exclusive_group(required=True)
    command.add_argument("--new", type=Path, help="create a new blank worksheet")
    command.add_argument("--compile", type=Path, help="compile a filled worksheet to stdout")
    args = parser.parse_args()
    try:
        report = json.loads(args.inspection.read_text(encoding="utf-8"))
        if args.new:
            data = worksheet(report)
            with args.new.open("x", encoding="utf-8") as stream:
                json.dump(data, stream, indent=2)
                stream.write("\n")
        else:
            sheet = json.loads(args.compile.read_text(encoding="utf-8"))
            reference = json.loads(args.reference.read_bytes())
            json.dump(
                compile_scenario(report, sheet, reference, args.steamapps),
                sys.stdout,
                indent=2,
                allow_nan=False,
            )
            print()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
