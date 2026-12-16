"""Offline statistical comparison with the pinned Mod Helper reference export.

Read only the fields needed by the analyst. Never unpack the archive to disk.
"""

import argparse
import hashlib
import json
import math
import tarfile
import urllib.request
from collections import Counter
from pathlib import Path

VERSION = "58.1"
COMMIT = "ecbe17b39eea7218afee4963bc4129abc6da0df2"
URL = f"https://codeload.github.com/Btd6ModHelper/btd6-game-data/tar.gz/{COMMIT}"


def kind(item):
    return item.get("$type", "").split(",")[0].split(".")[-1].removesuffix("Model")


def trajectory(behaviors):
    labels = set()
    for motion in behaviors:
        name = kind(motion)
        if name in ("TravelStrait", "TravelStraight"):
            labels.add("straight")
        elif name == "FollowPath":
            # Non-collinearity is sufficient evidence of a curved or bent path.
            points = [(q["x"], q["y"]) for q in motion.get("path") or []]
            if len(points) < 3:
                labels.add("path")
                continue
            x, y = points[0]
            vectors = [(a - x, b - y) for a, b in points[1:]]
            dx, dy = max(vectors, key=lambda p: math.hypot(*p))
            bent = any(abs(dx * b - dy * a) > 1e-5 for a, b in vectors)
            labels.add("curved" if bent else "collinear-path")
        elif name in ("Instant", "ArriveAtTarget", "Lightning", "FallToGround") or any(
            word in name for word in ("Travel", "Track", "Follow", "Seek", "Orbit", "Bounce")
        ):
            labels.add(name)
    return sorted(labels) or ["unclassified"]


def tower(d):
    attacks = []
    for a in d.get("behaviors") or []:
        for weapon in a.get("weapons") or []:
            projectile = weapon.get("projectile") or {}
            behavior = projectile.get("behaviors") or []
            attacks.append(
                {
                    "range": a.get("range"),
                    "interval": weapon.get("rate"),
                    "emission": kind(weapon.get("emission") or {}),
                    "motion": trajectory(behavior),
                    "pierce": projectile.get("pierce"),
                    "effects": sorted(
                        {
                            kind(q)
                            for q in behavior
                            if any(
                                s in kind(q)
                                for s in (
                                    "Slow",
                                    "Freeze",
                                    "Stun",
                                    "Knockback",
                                    "Cash",
                                    "RemoveBloon",
                                )
                            )
                        }
                    ),
                }
            )
    return {
        "family": d["baseId"],
        "tier": "".join(map(str, d["tiers"] or [])),
        "cost": d["cost"],
        "radius": d["radius"],
        "range": d["range"],
        "area_types": d.get("areaTypes"),
        "global_range": d["isGlobalRange"],
        "ignores_blockers": d["ignoreBlockers"],
        "upgrades": [[u["tower"], u["upgrade"]] for u in d.get("upgrades") or []],
        "attacks": attacks,
    }


def bloon(d):
    if not math.isfinite(d["speed"]) or d["speed"] < 0 or d["speed"] != d["Speed"]:
        raise ValueError(f"Conflicting speed fields for {d['id']}")
    return {
        "base": d["baseId"],
        "speed": d["speed"],
        "health": d["maxHealth"],
        "camo": d["isCamo"],
        "regrow": d["isGrow"],
        "fortified": d["isFortified"],
        "moab": d["isMoab"],
        "boss": d["isBoss"],
        "slow_immune": d["isImmuneToSlow"],
    }


def summarize(stream):
    result = {
        "version": VERSION,
        "commit": COMMIT,
        "towers": {},
        "bloons": {},
        "upgrades": {},
        "schedules": {},
    }
    with tarfile.open(fileobj=stream, mode="r|gz", bufsize=256 * 1024) as archive:
        for item in archive:
            if not item.isfile() or not item.name.endswith(".json"):
                continue
            parts = item.name[:-5].split("/")
            section, key = parts[1], parts[-1]
            if section not in {"Towers", "Bloons", "Upgrades", "Rounds"}:
                continue
            if section == "Rounds" and parts[2] not in {"DefaultRoundSet", "AlternateRoundSet"}:
                continue
            if item.size > 16_000_000:
                raise ValueError(f"Oversize record {key}")
            d = json.loads(archive.extractfile(item).read())
            if section == "Towers":
                result["towers"][d["name"]] = tower(d)
            elif section == "Bloons":
                result["bloons"][d["id"]] = bloon(d)
            elif section == "Upgrades":
                result["upgrades"][d["name"]] = d["cost"]
            elif key.isdigit():
                groups = [[g["bloon"], g["count"], g["start"], g["end"]] for g in d["groups"]]
                result["schedules"].setdefault(parts[2], {})[key] = groups
    for name in ("towers", "bloons", "upgrades", "schedules"):
        if not result[name]:
            raise ValueError(f"Missing {name} in reference")
    return result


def compare(report, ref):
    if (ref["commit"], ref["version"]) != (COMMIT, VERSION):
        raise ValueError("unexpected reference version")
    cats = report["candidates"]
    towers, bloons = ref["towers"], ref["bloons"]
    regular = {
        family if tier == "000" else f"{family}-{tier}"
        for family in cats["families"]
        for tier in cats["next_tiers"]
    }
    missing = sorted(regular - towers.keys())
    motion = Counter()
    wrong_edges = []
    edge_count = 0
    for name in sorted(regular - set(missing)):
        model = towers[name]
        family, tier = model["family"], model["tier"]
        expected = {f"{family}-{t}" for t in cats["next_tiers"].get(tier, [])}
        linked = {dest for dest, upgrade in model["upgrades"] if upgrade in ref["upgrades"]}
        edge_count += len(linked)
        if expected != linked or (family if tier == "000" else f"{family}-{tier}") != name:
            wrong_edges.append(name)
        for attack in model["attacks"]:
            motion.update(attack["motion"])
    waves = report["waves"]
    scheduled = {g["kind"] for w in waves for g in w["groups"]}
    schedule = ref["schedules"][report["profile"]["round_set"]]
    different = []
    for wave in waves:
        groups = sorted(wave["groups"], key=lambda g: g["index"])
        reference = schedule.get(str(wave["round"]), [])
        if len(groups) != len(reference) or any(
            g["kind"] != k
            or g["count"] != n
            or abs(g["start"] * 60 - start) > 0.01
            or abs((g["start"] + g["duration"]) * 60 - end) > 0.01
            for g, (k, n, start, end) in zip(groups, reference)
        ):
            different.append(wave["round"])
    return {
        "install": report["version"],
        "reference": VERSION,
        "commit": COMMIT,
        "map": report["map"]["id"],
        "profile": report["profile"],
        "build": report["build"],
        "sha256": report["sha256"],
        "runtime_verified": False,
        "reference_bloons": len(bloons),
        "installed_bloon_ids": len(cats["bloon_ids"]),
        "missing_bloons": sorted(set(cats["bloon_ids"]) - bloons.keys()),
        "reference_only_bloons": sorted(bloons.keys() - set(cats["bloon_ids"])),
        "scheduled_bloons": len(scheduled),
        "missing_scheduled": sorted(scheduled - bloons.keys()),
        "mismatched_rounds": different,
        "rounds": len(waves),
        "reference_towers": len(towers),
        "ordinary_states": len(regular),
        "missing_ordinary": missing,
        "mismatched_transitions": wrong_edges,
        "referenced_upgrade_edges": edge_count,
        "reference_upgrade_prices": len(ref["upgrades"]),
        "direct_attack_motion": dict(motion),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-installed", action="store_true")
    parser.add_argument("--steamapps", type=Path)
    parser.add_argument(
        "--fetch", action="store_true", help="fetch pinned community reference once"
    )
    parser.add_argument("--reference", type=Path, default=Path("out/reference-58.1.json"))
    parser.add_argument("--inspection", type=Path, default=Path("out/inspection.json"))
    parser.add_argument("--out", type=Path, default=Path("out/comparison.json"))
    args = parser.parse_args()
    if args.fetch:
        with urllib.request.urlopen(URL, timeout=90) as stream:
            ref = summarize(stream)
        args.reference.parent.mkdir(parents=True, exist_ok=True)
        args.reference.write_text(json.dumps(ref, allow_nan=False), encoding="utf-8")
    payload = args.reference.read_bytes()
    report = json.loads(args.inspection.read_bytes())
    ref = json.loads(payload)
    result = compare(report, ref)
    result["other_installed_tower_ids"] = sorted(
        set(report["candidates"]["tower_ids"]) - ref["towers"].keys()
    )
    if args.check_installed:
        if __package__:
            from .inspect_install import DEFAULT_STEAMAPPS
            from .static_checks import check_install
        else:
            from inspect_install import DEFAULT_STEAMAPPS
            from static_checks import check_install
        result["static_checks"] = check_install(args.steamapps or DEFAULT_STEAMAPPS, report, ref)
    result["reference_sha256"] = hashlib.sha256(payload).hexdigest()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(
        f"Compared {result['ordinary_states']} standard tower states and {result['rounds']} rounds. "
        f"See {args.out} for differences. Runtime behavior is unverified."
    )


if __name__ == "__main__":
    main()
